from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from core.audit import write_audit_log
from core.permissions import _role_from_request
from core.models import (
    WorkOrder,
    WarrantyDecision,
    RepairReport,
    RepairPart,
    PartRequest,
    PartReturn,
    RMARecord,
)
from core.serializers import (
    WarrantyDecisionSerializer,
    RepairReportSerializer,
    RepairPartSerializer,
    PartRequestSerializer,
    PartReturnSerializer,
    RMARecordSerializer,
)

from .base import (
    TenantScopedViewSet,
    _ensure_internal,
    _ensure_admin,
    _ensure_agent_scope,
)


class WarrantyDecisionViewSet(TenantScopedViewSet):
    queryset = WarrantyDecision.objects.select_related("work_order").order_by("-id")
    serializer_class = WarrantyDecisionSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        role, agent_id = _role_from_request(self.request)
        if role == "agent" and agent_id:
            qs = qs.filter(work_order__agent_id=agent_id)
        elif role == "agent" and not agent_id:
            return qs.none()
        return qs

    def perform_create(self, serializer):
        role, agent_id = _role_from_request(self.request)
        work_order = serializer.validated_data.get("work_order")
        if work_order:
            _ensure_agent_scope(role, agent_id, work_order)
            if role == "agent" and work_order.responsible_party == "xinnai":
                raise PermissionDenied("work order escalated to xinnai, agent cannot create warranty decision")
        if role not in {"xinnai", "admin", "agent", "engineer"}:
            raise PermissionDenied("only xinnai/admin/agent/engineer can create warranty decision")
        actor = self.request.headers.get("X-Actor", "")
        item = self._save_with_tenant(serializer)
        write_audit_log(
            actor=actor,
            action="create",
            target_type="WarrantyDecision",
            target_id=item.id,
            detail=f"work_order_id={item.work_order_id}",
        )

class RepairReportViewSet(TenantScopedViewSet):
    queryset = RepairReport.objects.select_related("work_order").order_by("-id")
    serializer_class = RepairReportSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        role, agent_id = _role_from_request(self.request)
        if role == "agent" and agent_id:
            qs = qs.filter(work_order__agent_id=agent_id)
        elif role == "agent" and not agent_id:
            return qs.none()
        return qs

    def perform_create(self, serializer):
        role, agent_id = _role_from_request(self.request)
        work_order = serializer.validated_data.get("work_order")
        if work_order:
            _ensure_agent_scope(role, agent_id, work_order)
            # Enforce SOP: repair record can only be created after warranty stage.
            if work_order.status in {"new", "triage"}:
                raise PermissionDenied("repair requires warranty stage first")
            if work_order.status == "closed":
                raise PermissionDenied("closed work order cannot create repair")
            if work_order.status == "warranty":
                prev_status = work_order.status
                work_order.status = "repair"
                if work_order.first_response_at is None:
                    work_order.first_response_at = timezone.now()
                work_order.save(update_fields=["status", "first_response_at"])
                write_audit_log(
                    actor=self.request.headers.get("X-Actor", ""),
                    action="status_change",
                    target_type="WorkOrder",
                    target_id=work_order.id,
                    detail=f"{prev_status} -> {work_order.status}",
                    before={"status": prev_status},
                    after={"status": work_order.status},
                )
        actor = self.request.headers.get("X-Actor", "")
        item = self._save_with_tenant(serializer)
        write_audit_log(
            actor=actor,
            action="create",
            target_type="RepairReport",
            target_id=item.id,
            detail=f"work_order_id={item.work_order_id}",
        )

    def perform_update(self, serializer):
        role, agent_id = _role_from_request(self.request)
        instance = self.get_object()
        _ensure_agent_scope(role, agent_id, instance.work_order)
        before = {k: getattr(instance, k) for k in serializer.validated_data.keys()}
        if role == "agent":
            allowed = {
                "root_cause",
                "action",
                "part_replaced",
                "part_name",
                "part_no",
                "part_sn",
                "test_method",
                "test_result",
                "finished_at",
                "engineer",
                "confirm_by",
                "confirm_date",
            }
            incoming = set(serializer.validated_data.keys())
            if not incoming.issubset(allowed):
                raise PermissionDenied("agent cannot modify these fields")
        item = serializer.save()
        after = {k: getattr(item, k) for k in serializer.validated_data.keys()}
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="update",
            target_type="RepairReport",
            target_id=item.id,
            detail=f"work_order_id={item.work_order_id}",
            before=before,
            after=after,
        )

class RepairPartViewSet(TenantScopedViewSet):
    queryset = RepairPart.objects.select_related("repair_report").order_by("-id")
    serializer_class = RepairPartSerializer

    def perform_create(self, serializer):
        role, agent_id = _role_from_request(self.request)
        _ensure_internal(role)
        self._save_with_tenant(serializer)


class PartRequestViewSet(TenantScopedViewSet):
    queryset = PartRequest.objects.select_related("work_order").order_by("-id")
    serializer_class = PartRequestSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        role, agent_id = _role_from_request(self.request)
        if role == "agent" and agent_id:
            qs = qs.filter(work_order__agent_id=agent_id)
        elif role == "agent" and not agent_id:
            return qs.none()
        return qs

    def perform_create(self, serializer):
        role, agent_id = _role_from_request(self.request)
        work_order = serializer.validated_data.get("work_order")
        if work_order:
            _ensure_agent_scope(role, agent_id, work_order)
        actor = self.request.headers.get("X-Actor", "")
        item = self._save_with_tenant(serializer)
        write_audit_log(
            actor=actor,
            action="create",
            target_type="PartRequest",
            target_id=item.id,
            detail=f"work_order_id={item.work_order_id}",
        )

    def perform_update(self, serializer):
        role, agent_id = _role_from_request(self.request)
        instance = self.get_object()
        _ensure_agent_scope(role, agent_id, instance.work_order)
        if instance.approval_status != "pending":
            allowed = {"approval_note"}
            incoming = set(serializer.validated_data.keys())
            if not incoming.issubset(allowed):
                raise PermissionDenied("审批完成后已锁定，不可修改")
        before = {k: getattr(instance, k) for k in serializer.validated_data.keys()}
        if role == "agent":
            allowed = {
                "device_sn",
                "part_name",
                "quantity",
                "part_no",
                "fault_desc",
                "change_reason",
                "warranty_flag",
                "remark",
            }
            incoming = set(serializer.validated_data.keys())
            if not incoming.issubset(allowed):
                raise PermissionDenied("agent cannot modify these fields")
        if role in {"engineer", "cs"}:
            # can add decision but not approve
            if serializer.validated_data.get("decision"):
                raise PermissionDenied("only xinnai/admin can approve parts")
        if "approval_status" in serializer.validated_data:
            if role not in {"xinnai", "admin"}:
                raise PermissionDenied("only xinnai/admin can approve")
            serializer.validated_data["approval_by"] = self.request.user.username if self.request.user.is_authenticated else self.request.headers.get("X-Actor", "")
            serializer.validated_data["approval_at"] = timezone.now()
            if serializer.validated_data.get("approval_status") != "approved":
                serializer.validated_data["decision"] = ""
        item = serializer.save()
        after = {k: getattr(item, k) for k in serializer.validated_data.keys()}
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="update",
            target_type="PartRequest",
            target_id=item.id,
            detail=f"work_order_id={item.work_order_id}",
            before=before,
            after=after,
        )

class PartReturnViewSet(TenantScopedViewSet):
    queryset = PartReturn.objects.select_related("work_order").order_by("-id")
    serializer_class = PartReturnSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        role, agent_id = _role_from_request(self.request)
        if role == "agent" and agent_id:
            qs = qs.filter(work_order__agent_id=agent_id)
        elif role == "agent" and not agent_id:
            return qs.none()
        return qs

    def perform_create(self, serializer):
        role, agent_id = _role_from_request(self.request)
        work_order = serializer.validated_data.get("work_order")
        if work_order:
            _ensure_agent_scope(role, agent_id, work_order)
        actor = self.request.headers.get("X-Actor", "")
        item = self._save_with_tenant(serializer)
        write_audit_log(
            actor=actor,
            action="create",
            target_type="PartReturn",
            target_id=item.id,
            detail=f"work_order_id={item.work_order_id}",
        )

    def perform_update(self, serializer):
        role, agent_id = _role_from_request(self.request)
        instance = self.get_object()
        _ensure_agent_scope(role, agent_id, instance.work_order)
        before = {k: getattr(instance, k) for k in serializer.validated_data.keys()}
        if role == "agent":
            allowed = {
                "part_name",
                "part_sn",
                "return_date",
                "return_method",
                "remark",
            }
            incoming = set(serializer.validated_data.keys())
            if not incoming.issubset(allowed):
                raise PermissionDenied("agent cannot modify these fields")
        if role in {"engineer", "cs"}:
            if serializer.validated_data.get("inspection_result"):
                raise PermissionDenied("only xinnai/admin can inspect")
        item = serializer.save()
        after = {k: getattr(item, k) for k in serializer.validated_data.keys()}
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="update",
            target_type="PartReturn",
            target_id=item.id,
            detail=f"work_order_id={item.work_order_id}",
            before=before,
            after=after,
        )

class RMARecordViewSet(TenantScopedViewSet):
    queryset = RMARecord.objects.select_related("work_order").order_by("-id")
    serializer_class = RMARecordSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        role, agent_id = _role_from_request(self.request)
        if role == "agent" and agent_id:
            qs = qs.filter(work_order__agent_id=agent_id)
        elif role == "agent" and not agent_id:
            return qs.none()
        return qs

    def perform_create(self, serializer):
        role, agent_id = _role_from_request(self.request)
        work_order = serializer.validated_data.get("work_order")
        if work_order:
            _ensure_agent_scope(role, agent_id, work_order)
        actor = self.request.headers.get("X-Actor", "")
        item = self._save_with_tenant(serializer)
        write_audit_log(
            actor=actor,
            action="create",
            target_type="RMARecord",
            target_id=item.id,
            detail=f"work_order_id={item.work_order_id}",
        )

    def perform_update(self, serializer):
        role, agent_id = _role_from_request(self.request)
        instance = self.get_object()
        _ensure_agent_scope(role, agent_id, instance.work_order)
        before = {k: getattr(instance, k) for k in serializer.validated_data.keys()}
        if role in {"agent"}:
            allowed = {"status", "reason", "shipped_at", "received_at", "closed_at"}
            incoming = set(serializer.validated_data.keys())
            if not incoming.issubset(allowed):
                raise PermissionDenied("agent cannot modify these fields")
        item = serializer.save()
        after = {k: getattr(item, k) for k in serializer.validated_data.keys()}
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="update",
            target_type="RMARecord",
            target_id=item.id,
            detail=f"work_order_id={item.work_order_id}",
            before=before,
            after=after,
        )
