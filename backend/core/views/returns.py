"""
Return / refund management views extracted from views_legacy.
"""
import datetime as dt

from django.db.models import Q
from django.utils import timezone
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from core.audit import write_audit_log
from core.models import (
    AgentInventory,
    InventoryTransaction,
    ReturnApprovalConfig,
    ReturnRequest,
    SeasonalSwapRequest,
)
from core.permissions import _role_from_request
from core.serializers import (
    ReturnApprovalConfigSerializer,
    ReturnRequestSerializer,
    SeasonalSwapRequestSerializer,
)
from .base import TenantScopedViewSet, _ensure_admin, _ensure_internal


def _match_return_approval_config(return_request):
    if not return_request:
        return None
    qs = ReturnApprovalConfig.objects.filter(active=True)
    if return_request.channel:
        qs = qs.filter(Q(channel="") | Q(channel=return_request.channel))
    if return_request.reason:
        qs = qs.filter(Q(reason="") | Q(reason=return_request.reason))
    qs = qs.filter(min_amount__lte=return_request.refund_amount, max_amount__gte=return_request.refund_amount)
    return qs.order_by("id").first()


class ReturnRequestViewSet(TenantScopedViewSet):
    queryset = ReturnRequest.objects.select_related("agent").order_by("-id")
    serializer_class = ReturnRequestSerializer

    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_internal(role)
        tenant = getattr(self.request, "tenant", None)
        if serializer.validated_data.get("order_no"):
            qs = ReturnRequest.objects.filter(order_no=serializer.validated_data.get("order_no"))
            if tenant:
                qs = qs.filter(tenant=tenant)
            if qs.exists():
                raise PermissionDenied("duplicate order_no")
        item = self._save_with_tenant(serializer)
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="create",
            target_type="ReturnRequest",
            target_id=item.id,
            detail=f"order_no={item.order_no}",
        )

    def perform_update(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_internal(role)
        instance = self.get_object()
        before = {k: getattr(instance, k) for k in serializer.validated_data.keys()}
        if "status" in serializer.validated_data:
            target = serializer.validated_data.get("status")
            allowed = {
                "pending": {"approved", "rejected"},
                "approved": {"returning", "received", "inspected", "refunded", "closed"},
                "returning": {"received", "inspected"},
                "received": {"inspected", "refunded", "closed"},
                "inspected": {"refunded", "closed"},
                "refunded": {"closed"},
                "rejected": {"closed"},
                "closed": set(),
            }
            if target not in allowed.get(instance.status, set()):
                raise PermissionDenied("invalid status transition")
        if instance.status in {"approved", "rejected"} and serializer.validated_data.get("status") in {"approved", "rejected"}:
            raise PermissionDenied("already approved/rejected")
        if "status" in serializer.validated_data and serializer.validated_data.get("status") in {"approved", "rejected"}:
            cfg = _match_return_approval_config(instance)
            required_role = cfg.required_role if cfg else "admin"
            if role != required_role and role not in {"xinnai", "admin"}:
                raise PermissionDenied("approval role mismatch")
            if cfg and cfg.timeout_hours:
                deadline = instance.created_at + dt.timedelta(hours=cfg.timeout_hours)
                if timezone.now() > deadline:
                    raise PermissionDenied("approval timeout")
            serializer.validated_data["approved_by"] = self.request.user.username if self.request.user.is_authenticated else self.request.headers.get("X-Actor", "")
            serializer.validated_data["approved_at"] = timezone.now()
        if "status" in serializer.validated_data and serializer.validated_data.get("status") == "refunded":
            if instance.refund_status == "done" or instance.refunded_at:
                raise PermissionDenied("already refunded")
            ref_no = serializer.validated_data.get("refund_ref_no") or instance.refund_ref_no
            if not ref_no:
                raise PermissionDenied("refund_ref_no required")
            qs = ReturnRequest.objects.exclude(id=instance.id).filter(refund_ref_no=ref_no).exclude(refund_ref_no="")
            tenant = getattr(self.request, "tenant", None)
            if tenant:
                qs = qs.filter(tenant=tenant)
            if qs.exists():
                raise PermissionDenied("duplicate refund_ref_no")
            serializer.validated_data["refund_status"] = "done"
            serializer.validated_data["refunded_at"] = timezone.now()
        item = serializer.save()
        if "status" in serializer.validated_data and serializer.validated_data.get("status") in {"received", "inspected"}:
            if item.restock_quantity and item.agent and item.restock_name:
                existing_tx = InventoryTransaction.objects.filter(note=f"return_request:{item.id}").first()
                if not existing_tx:
                    InventoryTransaction.objects.create(
                        tenant=item.tenant,
                        agent=item.agent,
                        item_type=item.restock_item_type or "part",
                        name=item.restock_name,
                        model=item.restock_model or "",
                        sn=item.restock_sn or "",
                        quantity=item.restock_quantity,
                        action="return",
                        note=f"return_request:{item.id}",
                    )
                    inv = AgentInventory.objects.filter(
                        agent=item.agent,
                        item_type=item.restock_item_type or "part",
                        name=item.restock_name,
                        model=item.restock_model or "",
                        sn=item.restock_sn or "",
                    ).first()
                    if inv:
                        inv.quantity = max(0, inv.quantity + item.restock_quantity)
                        inv.save(update_fields=["quantity"])
        after = {k: getattr(item, k) for k in serializer.validated_data.keys()}
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="update",
            target_type="ReturnRequest",
            target_id=item.id,
            detail=f"order_no={item.order_no}",
            before=before,
            after=after,
        )

    @action(detail=False, methods=["post"])
    def auto_timeout(self, request):
        role, _ = _role_from_request(request)
        _ensure_admin(role)
        now = timezone.now()
        updated = 0
        qs = ReturnRequest.objects.filter(status="pending")
        tenant = getattr(request, "tenant", None)
        if tenant:
            qs = qs.filter(tenant=tenant)
        for item in qs:
            cfg = _match_return_approval_config(item)
            if not cfg or not cfg.timeout_hours:
                continue
            deadline = item.created_at + dt.timedelta(hours=cfg.timeout_hours)
            if now > deadline:
                item.status = "rejected"
                item.approved_by = request.user.username if request.user.is_authenticated else request.headers.get("X-Actor", "")
                item.approved_at = now
                if item.note:
                    item.note = f"{item.note} | auto timeout"
                else:
                    item.note = "auto timeout"
                item.save(update_fields=["status", "approved_by", "approved_at", "note"])
                write_audit_log(
                    actor=request.headers.get("X-Actor", ""),
                    action="auto_timeout",
                    target_type="ReturnRequest",
                    target_id=item.id,
                    detail=f"order_no={item.order_no}",
                    before={"status": "pending"},
                    after={"status": "rejected"},
                )
                updated += 1
        return Response({"updated": updated})


class ReturnApprovalConfigViewSet(TenantScopedViewSet):
    queryset = ReturnApprovalConfig.objects.order_by("-id")
    serializer_class = ReturnApprovalConfigSerializer

    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        self._save_with_tenant(serializer)

    def perform_update(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        serializer.save()


class SeasonalSwapRequestViewSet(TenantScopedViewSet):
    queryset = SeasonalSwapRequest.objects.order_by("-id")
    serializer_class = SeasonalSwapRequestSerializer

    def perform_create(self, serializer):
        role, agent_id = _role_from_request(self.request)
        _ensure_internal(role)
        if role == "agent" and serializer.validated_data.get("agent_id") and str(serializer.validated_data.get("agent_id")) != str(agent_id):
            raise PermissionDenied("agent scope mismatch")
        self._save_with_tenant(serializer)
