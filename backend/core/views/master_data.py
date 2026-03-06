from django.utils import timezone
from rest_framework.decorators import action
from rest_framework.response import Response

from .base import TenantScopedViewSet, _ensure_internal, _ensure_admin
from core.permissions import _role_from_request
from core.audit import write_audit_log
from core.models import Agent, Customer, Device, DispatchRule, UdiTraceEvent
from core.serializers import (
    AgentSerializer,
    CustomerSerializer,
    DeviceSerializer,
    DispatchRuleSerializer,
)


class AgentViewSet(TenantScopedViewSet):
    queryset = Agent.objects.order_by("-id")
    serializer_class = AgentSerializer

    @staticmethod
    def _generate_agent_code() -> str:
        base = timezone.now().strftime("AG%Y%m%d")
        for i in range(1, 10000):
            code = f"{base}-{i:04d}"
            if not Agent.objects.filter(agent_code=code).exists():
                return code
        return f"{base}-{timezone.now().strftime('%H%M%S')}"

    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        actor = self.request.headers.get("X-Actor", "")
        if not serializer.validated_data.get("agent_code"):
            serializer.validated_data["agent_code"] = self._generate_agent_code()
        item = self._save_with_tenant(serializer)
        write_audit_log(
            actor=actor,
            action="create",
            target_type="Agent",
            target_id=item.id,
            detail=item.name,
        )

    def perform_update(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        super().perform_update(serializer)


class CustomerViewSet(TenantScopedViewSet):
    queryset = Customer.objects.select_related("agent").order_by("-id")
    serializer_class = CustomerSerializer
    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_internal(role)
        actor = self.request.headers.get("X-Actor", "")
        item = self._save_with_tenant(serializer)
        write_audit_log(
            actor=actor,
            action="create",
            target_type="Customer",
            target_id=item.id,
            detail=item.name,
        )

    def perform_update(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_internal(role)
        super().perform_update(serializer)


class DeviceViewSet(TenantScopedViewSet):
    queryset = Device.objects.order_by("-id")
    serializer_class = DeviceSerializer
    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_internal(role)
        actor = self.request.headers.get("X-Actor", "")
        item = self._save_with_tenant(serializer)
        write_audit_log(
            actor=actor,
            action="create",
            target_type="Device",
            target_id=item.id,
            detail=item.sn,
        )

    def perform_update(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_internal(role)
        super().perform_update(serializer)

    @action(detail=True, methods=["get"])
    def trace_chain(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_internal(role)
        device = self.get_object()
        tenant = getattr(request, "tenant", None)
        qs = UdiTraceEvent.objects.filter(device=device)
        if tenant:
            qs = qs.filter(tenant=tenant)
        events = [
            {
                "id": x.id,
                "event_type": x.event_type,
                "event_time": x.event_time,
                "location": x.location,
                "operator": x.operator,
                "work_order_id": x.work_order_id,
                "recall_action_id": x.recall_action_id,
                "note": x.note,
            }
            for x in qs.order_by("-event_time", "-id")[:100]
        ]
        return Response(
            {
                "device": {"id": device.id, "sn": device.sn, "model": device.model},
                "events": events,
            }
        )


class DispatchRuleViewSet(TenantScopedViewSet):
    queryset = DispatchRule.objects.order_by("-id")
    serializer_class = DispatchRuleSerializer
    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        self._save_with_tenant(serializer)

    def perform_update(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        serializer.save()
