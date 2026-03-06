"""
Complaint, TrainingRecord, and Authorization view sets.
"""

from django.conf import settings
from django.utils import timezone
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from core.audit import write_audit_log
from core.models import Authorization, Complaint, TrainingRecord
from core.permissions import _role_from_request
from core.serializers import AuthorizationSerializer, ComplaintSerializer, TrainingRecordSerializer

from .base import (
    TenantScopedViewSet,
    _ensure_admin,
    _ensure_agent_scope,
    _ensure_internal,
    _has_valid_training_for_authorization,
)


class ComplaintViewSet(TenantScopedViewSet):
    queryset = Complaint.objects.select_related("work_order").order_by("-id")
    serializer_class = ComplaintSerializer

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
            target_type="Complaint",
            target_id=item.id,
            detail=f"work_order_id={item.work_order_id}",
        )

    def perform_update(self, serializer):
        role, _ = _role_from_request(self.request)
        if role in {"agent"}:
            raise PermissionDenied("agent cannot update complaint")
        instance = self.get_object()
        if instance.approval_status != "pending":
            allowed = {"approval_note", "status"}
            incoming = set(serializer.validated_data.keys())
            if not incoming.issubset(allowed):
                raise PermissionDenied("审批完成后已锁定，不可修改")
        if role in {"engineer", "cs"} and serializer.validated_data.get("status") == "closed":
            raise PermissionDenied("only xinnai/admin can close complaint")
        if serializer.validated_data.get("status") == "closed" and serializer.instance.approval_status != "approved":
            raise PermissionDenied("complaint must be approved before closing")
        if "approval_status" in serializer.validated_data:
            if role not in {"xinnai", "admin"}:
                raise PermissionDenied("only xinnai/admin can approve")
            serializer.validated_data["approval_by"] = self.request.user.username if self.request.user.is_authenticated else self.request.headers.get("X-Actor", "")
            serializer.validated_data["approval_at"] = timezone.now()
        before = {k: getattr(instance, k) for k in serializer.validated_data.keys()}
        item = serializer.save()
        if serializer.validated_data.get("status") == "closed" and item.closed_at is None:
            item.closed_at = timezone.now()
            item.save(update_fields=["closed_at"])
        after = {k: getattr(item, k) for k in serializer.validated_data.keys()}
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="update",
            target_type="Complaint",
            target_id=item.id,
            detail=f"work_order_id={item.work_order_id}",
            before=before,
            after=after,
        )


class TrainingRecordViewSet(TenantScopedViewSet):
    queryset = TrainingRecord.objects.select_related("agent").order_by("-id")
    serializer_class = TrainingRecordSerializer
    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        actor = self.request.headers.get("X-Actor", "")
        item = self._save_with_tenant(serializer)
        write_audit_log(
            actor=actor,
            action="create",
            target_type="TrainingRecord",
            target_id=item.id,
            detail=f"agent_id={item.agent_id}",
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
            target_type="TrainingRecord",
            target_id=item.id,
            detail=f"agent_id={item.agent_id}",
            before=before,
            after=after,
        )


class AuthorizationViewSet(TenantScopedViewSet):
    queryset = Authorization.objects.select_related("agent").order_by("-id")
    serializer_class = AuthorizationSerializer
    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        agent = serializer.validated_data.get("agent")
        auth_type = serializer.validated_data.get("authorization_type")
        approval_status = serializer.validated_data.get("approval_status")
        if approval_status == "approved" and not _has_valid_training_for_authorization(agent, auth_type):
            raise PermissionDenied("授权审批前必须有在有效期内的对应培训合格记录")
        actor = self.request.headers.get("X-Actor", "")
        item = self._save_with_tenant(serializer)
        write_audit_log(
            actor=actor,
            action="create",
            target_type="Authorization",
            target_id=item.id,
            detail=f"agent_id={item.agent_id}",
        )

    def perform_update(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        instance = self.get_object()
        if instance.approval_status != "pending":
            allowed = {"approval_note", "status"}
            incoming = set(serializer.validated_data.keys())
            if not incoming.issubset(allowed):
                raise PermissionDenied("审批完成后已锁定，不可修改")
        if "approval_status" in serializer.validated_data:
            target_status = serializer.validated_data.get("approval_status")
            auth_type = serializer.validated_data.get("authorization_type", instance.authorization_type)
            agent = serializer.validated_data.get("agent", instance.agent)
            if target_status == "approved" and not _has_valid_training_for_authorization(agent, auth_type):
                raise PermissionDenied("授权审批前必须有在有效期内的对应培训合格记录")
            serializer.validated_data["approval_by"] = self.request.user.username if self.request.user.is_authenticated else self.request.headers.get("X-Actor", "")
            serializer.validated_data["approval_at"] = timezone.now()
        before = {k: getattr(instance, k) for k in serializer.validated_data.keys()}
        item = serializer.save()
        after = {k: getattr(item, k) for k in serializer.validated_data.keys()}
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="update",
            target_type="Authorization",
            target_id=item.id,
            detail=f"agent_id={item.agent_id}",
            before=before,
            after=after,
        )

    @action(detail=True, methods=["get"])
    def compliance_check(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_internal(role)
        item = self.get_object()
        valid_training = _has_valid_training_for_authorization(item.agent, item.authorization_type)
        return Response(
            {
                "id": item.id,
                "authorization_type": item.authorization_type,
                "approval_status": item.approval_status,
                "valid_training": valid_training,
                "training_valid_days": int(getattr(settings, "AUTH_TRAINING_VALID_DAYS", 365)),
                "ready_for_approval": bool(valid_training and item.approval_status == "pending"),
            }
        )
