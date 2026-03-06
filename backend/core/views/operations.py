"""
Operations-related views extracted from views_legacy.
"""
import datetime as dt

from django.db import transaction
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action, api_view
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from core.audit import write_audit_log
from core.models import (
    AgentInventory,
    CustomerSatisfaction,
    DeviceLifecycleRecord,
    InventoryTransaction,
    KnowledgeArticle,
    NotificationLog,
)
from core.permissions import _role_from_request
from core.serializers import (
    AgentInventorySerializer,
    CustomerSatisfactionSerializer,
    DeviceLifecycleRecordSerializer,
    InventoryTransactionSerializer,
    KnowledgeArticleSerializer,
    NotificationLogSerializer,
)
from core.views.base import (
    TenantScopedViewSet,
    _ensure_internal,
    _ensure_admin,
    _ensure_agent_scope,
)


class KnowledgeArticleViewSet(TenantScopedViewSet):
    queryset = KnowledgeArticle.objects.order_by("-id")
    serializer_class = KnowledgeArticleSerializer

    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        actor = self.request.headers.get("X-Actor", "")
        item = self._save_with_tenant(serializer)
        write_audit_log(
            actor=actor,
            action="create",
            target_type="KnowledgeArticle",
            target_id=item.id,
            detail=item.title,
        )

    def perform_update(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        instance = self.get_object()
        before = {k: getattr(instance, k) for k in serializer.validated_data.keys()}
        item = serializer.save()
        after = {k: getattr(item, k) for k in serializer.validated_data.keys()}
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="update",
            target_type="KnowledgeArticle",
            target_id=item.id,
            detail=item.title,
            before=before,
            after=after,
        )

    @action(detail=False, methods=["get"])
    def recommend(self, request):
        from django.db.models import Q

        query = (request.query_params.get("q") or "").strip()
        if not query:
            return Response([])
        words = [w.strip() for w in query.replace(",", " ").split() if w.strip()]
        q = Q()
        for word in words[:5]:
            q |= (
                Q(title__icontains=word)
                | Q(content__icontains=word)
                | Q(tags__icontains=word)
                | Q(related_keywords__icontains=word)
                | Q(related_error_code__icontains=word)
                | Q(related_model__icontains=word)
            )
        qs = KnowledgeArticle.objects.filter(status="published").filter(q)[:10]
        data = [{"id": k.id, "title": k.title, "category": k.category} for k in qs]
        return Response(data)


class CustomerSatisfactionViewSet(TenantScopedViewSet):
    queryset = CustomerSatisfaction.objects.select_related("work_order").order_by("-id")
    serializer_class = CustomerSatisfactionSerializer

    def perform_create(self, serializer):
        role, agent_id = _role_from_request(self.request)
        _ensure_internal(role)
        work_order = serializer.validated_data.get("work_order")
        if work_order:
            _ensure_agent_scope(role, agent_id, work_order)
        data = serializer.validated_data
        remind_at = data.get("remind_at")
        if not remind_at and data.get("follow_up_required") and data.get("follow_up_date"):
            remind_at = timezone.make_aware(
                dt.datetime.combine(data["follow_up_date"], dt.time(hour=9))
            )
        self._save_with_tenant(serializer, remind_at=remind_at)

    def perform_update(self, serializer):
        role, agent_id = _role_from_request(self.request)
        _ensure_internal(role)
        instance = self.get_object()
        _ensure_agent_scope(role, agent_id, instance.work_order)
        data = serializer.validated_data
        remind_at = data.get("remind_at")
        if not remind_at and data.get("follow_up_required") and data.get("follow_up_date"):
            remind_at = timezone.make_aware(
                dt.datetime.combine(data["follow_up_date"], dt.time(hour=9))
            )
        if data.get("status") == "done":
            serializer.save(remind_at=remind_at, reminded=True)
        else:
            serializer.save(remind_at=remind_at)


class DeviceLifecycleRecordViewSet(TenantScopedViewSet):
    queryset = DeviceLifecycleRecord.objects.select_related("device").order_by("-id")
    serializer_class = DeviceLifecycleRecordSerializer

    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_internal(role)
        self._save_with_tenant(serializer)

    def perform_update(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_internal(role)
        serializer.save()


class NotificationLogViewSet(TenantScopedViewSet):
    queryset = NotificationLog.objects.order_by("-id")
    serializer_class = NotificationLogSerializer

    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        self._save_with_tenant(serializer)


class AgentInventoryViewSet(TenantScopedViewSet):
    queryset = AgentInventory.objects.order_by("-id")
    serializer_class = AgentInventorySerializer

    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        self._save_with_tenant(serializer)


class InventoryTransactionViewSet(TenantScopedViewSet):
    queryset = InventoryTransaction.objects.order_by("-id")
    serializer_class = InventoryTransactionSerializer

    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_internal(role)
        data = serializer.validated_data
        qty = data.get("quantity") or 0
        with transaction.atomic():
            inv = (
                AgentInventory.objects.select_for_update()
                .filter(
                    agent=data.get("agent"),
                    item_type=data.get("item_type"),
                    name=data.get("name"),
                    model=data.get("model", ""),
                    sn=data.get("sn", ""),
                )
                .first()
            )
            if inv:
                if inv.quantity + qty < 0:
                    raise PermissionDenied("inventory cannot be negative")
            else:
                if qty < 0:
                    raise PermissionDenied("inventory cannot be negative")
            item = self._save_with_tenant(serializer)
            if inv:
                inv.quantity = inv.quantity + item.quantity
                inv.save(update_fields=["quantity"])
            else:
                if item.quantity > 0:
                    AgentInventory.objects.create(
                        tenant=item.tenant,
                        agent=item.agent,
                        item_type=item.item_type,
                        name=item.name,
                        model=item.model,
                        sn=item.sn,
                        quantity=item.quantity,
                    )


class AuditLogViewSet(viewsets.ReadOnlyModelViewSet):
    from core.models import AuditLog
    from core.serializers import AuditLogSerializer

    queryset = AuditLog.objects.all().order_by("-created_at")
    serializer_class = AuditLogSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        tenant = getattr(self.request, "tenant", None)
        if tenant:
            return qs.filter(tenant=tenant)
        return qs


@api_view(["POST"])
def run_followup_reminders(request):
    role, _ = _role_from_request(request)
    _ensure_admin(role)
    now = timezone.now()
    qs = CustomerSatisfaction.objects.filter(remind_at__lte=now, reminded=False)
    tenant = getattr(request, "tenant", None)
    count = qs.count()
    for item in qs:
        NotificationLog.objects.create(
            tenant=tenant,
            channel="system",
            target=item.follow_up_owner or "",
            message=f"回访提醒：工单{item.work_order_id}",
            status="sent",
            related_type="CustomerSatisfaction",
            related_id=str(item.id),
        )
    qs.update(reminded=True)
    return Response({"reminded": count})


@api_view(["POST"])
def send_notification(request):
    role, _ = _role_from_request(request)
    _ensure_admin(role)
    channel = request.data.get("channel", "system")
    target = request.data.get("target", "")
    message = request.data.get("message", "")
    if not message:
        return Response({"error": "missing message"}, status=400)
    tenant = getattr(request, "tenant", None)
    log = NotificationLog.objects.create(
        tenant=tenant,
        channel=channel,
        target=target,
        message=message,
        status="sent",
        related_type=request.data.get("related_type", ""),
        related_id=str(request.data.get("related_id", "")),
    )
    return Response({"id": log.id})
