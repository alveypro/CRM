import datetime as dt
import csv
import hashlib
import io
import random

from django.db import IntegrityError, transaction
from django.db.models import Avg, Case, DurationField, ExpressionWrapper, F, Q, Value, When, IntegerField
from django.http import HttpResponse
from django.utils import timezone
from django.contrib.auth.models import User
from rest_framework import viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.authtoken.models import Token
from rest_framework.decorators import api_view, permission_classes, action
from rest_framework.permissions import AllowAny
from django.utils.translation import activate
from django.conf import settings
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser
from rest_framework.decorators import parser_classes
from django.utils.encoding import smart_str
from rest_framework.exceptions import ValidationError

from .permissions import _role_from_request
def _ensure_internal(role):
    if role not in {"xinnai", "admin", "engineer", "cs"}:
        raise PermissionDenied("not allowed")

def _ensure_admin(role):
    if role not in {"xinnai", "admin"}:
        raise PermissionDenied("admin only")

def _ensure_agent_scope(role, agent_id, work_order):
    if role == "agent":
        if work_order is None:
            raise PermissionDenied("agent scope mismatch")
        if not agent_id or str(work_order.agent_id) != str(agent_id):
            raise PermissionDenied("agent scope mismatch")

def _match_dispatch_rule(work_order):
    if not work_order:
        return None
    region = ""
    if work_order.agent and work_order.agent.region:
        region = work_order.agent.region
    elif work_order.customer and work_order.customer.region:
        region = work_order.customer.region
    if not region:
        return None
    qs = DispatchRule.objects.filter(region=region, active=True)
    if work_order.product_model:
        qs = qs.filter(Q(product_model="") | Q(product_model=work_order.product_model))
    if work_order.priority:
        qs = qs.filter(Q(priority="") | Q(priority=work_order.priority))
    if not qs.exists():
        return None
    candidates = list(qs)
    candidates.sort(
        key=lambda rule: (_dispatch_rule_score(rule, work_order)["score"], -rule.current_load, -rule.id),
        reverse=True,
    )
    return candidates[0]


def _dispatch_rule_score(rule, work_order):
    score = 0
    reasons = []
    product_model = work_order.product_model or ""
    priority = work_order.priority or ""
    responsible_party = work_order.responsible_party or ""
    if rule.product_model:
        if rule.product_model == product_model:
            score += 3
            reasons.append("型号匹配 +3")
        else:
            score -= 2
            reasons.append("型号不匹配 -2")
    else:
        reasons.append("型号未限制 +0")

    if rule.priority:
        if rule.priority == priority:
            score += 2
            reasons.append("优先级匹配 +2")
        else:
            score -= 1
            reasons.append("优先级不匹配 -1")
    else:
        reasons.append("优先级未限制 +0")

    if rule.team_scope == "xinnai" and responsible_party and responsible_party != "xinnai":
        score -= 3
        reasons.append("团队范围冲突 -3")
    elif rule.team_scope == "agent" and responsible_party == "xinnai":
        score -= 3
        reasons.append("团队范围冲突 -3")
    else:
        reasons.append("团队范围兼容 +0")

    load_penalty = round(rule.current_load * 0.1, 2)
    score -= load_penalty
    reasons.append(f"负载惩罚 -{load_penalty}")
    return {"score": round(score, 2), "reasons": reasons}


def _sla_meta(work_order, now=None):
    now = now or timezone.now()
    sla_hours = settings.SLA_HOURS.get(work_order.priority or "medium", 48)
    deadline = work_order.created_at + dt.timedelta(hours=sla_hours)
    remaining_hours = round((deadline - now).total_seconds() / 3600, 1)
    overdue = work_order.status != "closed" and now > deadline
    severity = "normal"
    if overdue:
        severity = "critical"
    elif remaining_hours <= 4:
        severity = "high"
    elif remaining_hours <= 12:
        severity = "medium"
    return {
        "sla_hours": sla_hours,
        "deadline": deadline,
        "remaining_hours": remaining_hours,
        "overdue": overdue,
        "severity": severity,
    }

def _rule_for_handler(work_order):
    if not work_order or not work_order.handler:
        return None
    region = ""
    if work_order.agent and work_order.agent.region:
        region = work_order.agent.region
    elif work_order.customer and work_order.customer.region:
        region = work_order.customer.region
    if not region:
        return None
    return DispatchRule.objects.filter(
        region=region, handler_name=work_order.handler, active=True
    ).first()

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

def _match_return_approval_role(return_request):
    cfg = _match_return_approval_config(return_request)
    return cfg.required_role if cfg else "admin"


def _has_valid_training_for_authorization(agent, authorization_type):
    if not agent:
        return False
    now = timezone.now().date()
    valid_days = max(1, int(getattr(settings, "AUTH_TRAINING_VALID_DAYS", 365)))
    since = now - dt.timedelta(days=valid_days)
    keywords = {
        "repair": ["维修", "repair"],
        "parts": ["配件", "parts"],
        "service": ["服务", "service"],
    }.get(authorization_type, [])
    qs = TrainingRecord.objects.filter(agent=agent, result="pass", trained_at__isnull=False, trained_at__gte=since)
    if not keywords:
        return qs.exists()
    q = Q()
    for kw in keywords:
        q |= Q(course_name__icontains=kw)
    return qs.filter(q).exists()

class TenantScopedViewSet(viewsets.ModelViewSet):
    def get_queryset(self):
        qs = super().get_queryset()
        tenant = getattr(self.request, "tenant", None)
        if not tenant and hasattr(qs.model, "tenant_id"):
            return qs.none()
        if tenant and hasattr(qs.model, "tenant_id"):
            return qs.filter(tenant=tenant)
        return qs

    def _save_with_tenant(self, serializer, **kwargs):
        tenant = getattr(self.request, "tenant", None)
        if tenant and "tenant" in serializer.validated_data and serializer.validated_data["tenant"] and serializer.validated_data["tenant"] != tenant:
            raise PermissionDenied("tenant mismatch")
        if tenant and "tenant" in serializer.fields and "tenant" not in serializer.validated_data:
            kwargs["tenant"] = tenant
        if tenant and serializer.validated_data.get("tenant") is None:
            kwargs["tenant"] = tenant
        return serializer.save(**kwargs)

from .models import (
    Agent,
    Customer,
    Device,
    CustomerSatisfaction,
    DispatchRule,
    DeviceLifecycleRecord,
    NotificationLog,
    KnowledgeArticle,
    ControlledDocument,
    AgentInventory,
    InventoryTransaction,
    SeasonalSwapRequest,
    PartRequest,
    PartReturn,
    RepairReport,
    ReturnRequest,
    ReturnApprovalConfig,
    AdverseEventReport,
    ElectronicSignature,
    CapaCase,
    CapaEvidence,
    RecallAction,
    UdiTraceEvent,
    WarrantyDecision,
    WorkOrder,
    WorkOrderAttachment,
    SmsCode,
    SmsSendTask,
    PerformanceWeight,
    AuditLog,
    Authorization,
    Complaint,
    TrainingRecord,
    RMARecord,
    UserProfile,
)
from .audit import write_audit_log
from .serializers import (
    AgentSerializer,
    CustomerSerializer,
    DeviceSerializer,
    CustomerSatisfactionSerializer,
    DispatchRuleSerializer,
    DeviceLifecycleRecordSerializer,
    NotificationLogSerializer,
    AgentInventorySerializer,
    InventoryTransactionSerializer,
    SeasonalSwapRequestSerializer,
    KnowledgeArticleSerializer,
    ControlledDocumentSerializer,
    PartRequestSerializer,
    PartReturnSerializer,
    RepairReportSerializer,
    ReturnRequestSerializer,
    ReturnApprovalConfigSerializer,
    AdverseEventReportSerializer,
    ElectronicSignatureSerializer,
    CapaCaseSerializer,
    CapaEvidenceSerializer,
    RecallActionSerializer,
    UdiTraceEventSerializer,
    WarrantyDecisionSerializer,
    WorkOrderSerializer,
    WorkOrderAttachmentSerializer,
    AuditLogSerializer,
    AuthorizationSerializer,
    ComplaintSerializer,
    TrainingRecordSerializer,
    RMARecordSerializer,
)

class AgentViewSet(TenantScopedViewSet):
    queryset = Agent.objects.all()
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
    queryset = Customer.objects.all()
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
    queryset = Device.objects.all()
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

class WorkOrderViewSet(TenantScopedViewSet):
    queryset = WorkOrder.objects.all()
    serializer_class = WorkOrderSerializer

    def _sync_device_fields(self, work_order, save=True):
        if not work_order:
            return []
        changed = []
        if not work_order.device and work_order.device_sn:
            device = Device.objects.filter(sn=work_order.device_sn).first()
            if device:
                work_order.device = device
                changed.append("device")
        if work_order.device:
            if not work_order.device_sn:
                work_order.device_sn = work_order.device.sn
                changed.append("device_sn")
            if not work_order.product_name and work_order.device.name:
                work_order.product_name = work_order.device.name
                changed.append("product_name")
            if not work_order.product_model and work_order.device.model:
                work_order.product_model = work_order.device.model
                changed.append("product_model")
            if not work_order.ship_date and work_order.device.ship_date:
                work_order.ship_date = work_order.device.ship_date
                changed.append("ship_date")
            if not work_order.first_use_date and work_order.device.first_use_date:
                work_order.first_use_date = work_order.device.first_use_date
                changed.append("first_use_date")
        if changed and save:
            work_order.save(update_fields=changed)
        return changed


    def get_queryset(self):
        role, agent_id = _role_from_request(self.request)
        qs = super().get_queryset()
        if role == "agent":
            if not agent_id:
                return qs.none()
            return qs.filter(agent_id=agent_id)
        return qs
    def perform_create(self, serializer):
        actor = self.request.headers.get("X-Actor", "")
        work_order = None
        last_exc = None
        for _ in range(5):
            try:
                work_order = self._save_with_tenant(
                    serializer, work_order_no=self._generate_work_order_no()
                )
                break
            except IntegrityError as exc:
                last_exc = exc
                work_order = None
        if work_order is None:
            raise last_exc if last_exc else RuntimeError("failed to create work order")

        changed = []
        if work_order.agent:
            if work_order.agent.handoff_required or work_order.agent.service_responsibility == "xinnai":
                if work_order.responsible_party != "xinnai":
                    work_order.responsible_party = "xinnai"
                    changed.append("responsible_party")
        changed.extend(self._sync_device_fields(work_order, save=False))
        if not work_order.handler:
            rule = _match_dispatch_rule(work_order)
            if rule:
                work_order.handler = rule.handler_name
                changed.append("handler")
                DispatchRule.objects.filter(id=rule.id).update(
                    current_load=F("current_load") + 1
                )
        if changed:
            unique_fields = list(dict.fromkeys(changed))
            work_order.save(update_fields=unique_fields)
        write_audit_log(
            actor=actor,
            action="create",
            target_type="WorkOrder",
            target_id=work_order.id,
            detail=f"work_order_no={work_order.work_order_no}",
        )

    @action(detail=False, methods=["get"])
    def sla_alerts(self, request):
        role, _ = _role_from_request(request)
        _ensure_internal(role)
        now = timezone.now()
        items = []
        for work_order in self.get_queryset().exclude(status="closed"):
            meta = _sla_meta(work_order, now=now)
            if not meta["overdue"] and meta["remaining_hours"] > 12:
                continue
            items.append(
                {
                    "id": work_order.id,
                    "work_order_no": work_order.work_order_no,
                    "priority": work_order.priority,
                    "status": work_order.status,
                    "handler": work_order.handler,
                    "contact_name": work_order.contact_name,
                    "region": work_order.agent.region if work_order.agent else (work_order.customer.region if work_order.customer else ""),
                    "sla_deadline": meta["deadline"],
                    "sla_remaining_hours": meta["remaining_hours"],
                    "sla_overdue": meta["overdue"],
                    "severity": meta["severity"],
                }
            )
        severity_rank = {"critical": 3, "high": 2, "medium": 1, "normal": 0}
        items.sort(key=lambda x: (severity_rank.get(x["severity"], 0), -x["sla_remaining_hours"]), reverse=True)
        return Response(
            {
                "summary": {
                    "total_alerts": len(items),
                    "overdue": len([x for x in items if x["sla_overdue"]]),
                    "high_risk": len([x for x in items if x["severity"] in {"critical", "high"}]),
                },
                "items": items[:100],
            }
        )

    @action(detail=False, methods=["get"])
    def board(self, request):
        role, _ = _role_from_request(request)
        _ensure_internal(role)
        items = list(self.get_queryset().order_by("-id")[:300])
        columns = {"new": [], "triage": [], "warranty": [], "repair": [], "closed": []}
        for item in items:
            if item.status not in columns:
                continue
            meta = _sla_meta(item)
            columns[item.status].append(
                {
                    "id": item.id,
                    "work_order_no": item.work_order_no,
                    "priority": item.priority,
                    "handler": item.handler,
                    "contact_name": item.contact_name,
                    "product_model": item.product_model,
                    "sla_overdue": meta["overdue"],
                    "sla_remaining_hours": meta["remaining_hours"],
                }
            )
        return Response(
            {
                "summary": {
                    "total": len(items),
                    "new": len(columns["new"]),
                    "triage": len(columns["triage"]),
                    "warranty": len(columns["warranty"]),
                    "repair": len(columns["repair"]),
                    "closed": len(columns["closed"]),
                },
                "columns": columns,
            }
        )

    @action(detail=False, methods=["post"])
    def batch_update(self, request):
        role, _ = _role_from_request(request)
        if role == "agent":
            raise PermissionDenied("agent cannot batch update")
        _ensure_internal(role)
        ids = request.data.get("ids") or []
        target_status = request.data.get("status")
        target_handler = request.data.get("handler")
        if not isinstance(ids, list) or not ids:
            return Response({"error": "ids required"}, status=400)
        qs = self.get_queryset().filter(id__in=ids)
        updated = 0
        actor = request.headers.get("X-Actor", "")
        for item in qs:
            changes = {}
            before = {"status": item.status, "handler": item.handler}
            if target_status and target_status in {"new", "triage", "warranty", "repair", "closed"}:
                if item.can_transition(target_status):
                    changes["status"] = target_status
            if target_handler is not None:
                changes["handler"] = target_handler
            if not changes:
                continue
            for k, v in changes.items():
                setattr(item, k, v)
            item.save(update_fields=list(changes.keys()))
            write_audit_log(
                actor=actor,
                action="batch_update",
                target_type="WorkOrder",
                target_id=item.id,
                detail=f"batch fields={','.join(changes.keys())}",
                before=before,
                after={"status": item.status, "handler": item.handler},
            )
            updated += 1
        return Response({"updated": updated})

    @action(detail=False, methods=["post"])
    def route_replay(self, request):
        role, _ = _role_from_request(request)
        _ensure_internal(role)
        payload = request.data or {}
        region = (payload.get("region") or "").strip()
        product_model = (payload.get("product_model") or "").strip()
        priority = (payload.get("priority") or "medium").strip()
        responsible_party = (payload.get("responsible_party") or "xinnai").strip()
        if not region:
            return Response({"error": "region required"}, status=400)
        # Build a transient object to reuse routing logic.
        class _Mock:
            pass

        mock = _Mock()
        mock.product_model = product_model
        mock.priority = priority
        mock.responsible_party = responsible_party
        mock.agent = _Mock()
        mock.agent.region = region
        mock.customer = None
        winner = _match_dispatch_rule(mock)
        qs = DispatchRule.objects.filter(region=region, active=True)
        candidates = []
        for rule in qs.order_by("current_load", "id")[:20]:
            explain = _dispatch_rule_score(rule, mock)
            candidates.append(
                {
                    "id": rule.id,
                    "handler_name": rule.handler_name,
                    "role": rule.role,
                    "product_model": rule.product_model,
                    "priority": rule.priority,
                    "team_scope": rule.team_scope,
                    "current_load": rule.current_load,
                    "score": explain["score"],
                    "reasons": explain["reasons"],
                    "matched": bool(winner and winner.id == rule.id),
                }
            )
        return Response(
            {
                "input": {
                    "region": region,
                    "product_model": product_model,
                    "priority": priority,
                    "responsible_party": responsible_party,
                },
                "winner": {"id": winner.id, "handler_name": winner.handler_name} if winner else None,
                "candidates": candidates,
            }
        )

    @action(detail=True, methods=["post"])
    def reroute(self, request, pk=None):
        role, _ = _role_from_request(request)
        if role == "agent":
            raise PermissionDenied("agent cannot reroute")
        _ensure_internal(role)
        work_order = self.get_object()
        rule = _match_dispatch_rule(work_order)
        if not rule:
            return Response({"error": "未命中可用分派规则"}, status=400)
        prev = work_order.handler or ""
        prev_rule = _rule_for_handler(work_order)
        work_order.handler = rule.handler_name
        work_order.save(update_fields=["handler"])
        DispatchRule.objects.filter(id=rule.id).update(current_load=F("current_load") + 1)
        if prev_rule and prev_rule.id != rule.id and prev_rule.current_load > 0:
            DispatchRule.objects.filter(id=prev_rule.id).update(
                current_load=Case(
                    When(current_load__gt=0, then=F("current_load") - 1),
                    default=Value(0),
                    output_field=IntegerField(),
                )
            )
        write_audit_log(
            actor=request.headers.get("X-Actor", ""),
            action="reroute",
            target_type="WorkOrder",
            target_id=work_order.id,
            detail=f"{prev or '-'} -> {work_order.handler}",
            before={"handler": prev},
            after={"handler": work_order.handler},
        )
        return Response({"id": work_order.id, "handler": work_order.handler, "rule_id": rule.id})

    @action(detail=True, methods=["get"])
    def context_360(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_internal(role)
        work_order = self.get_object()
        tenant = getattr(request, "tenant", None)
        recent_customer_orders = []
        recent_device_orders = []
        if work_order.customer_id:
            qs = WorkOrder.objects.filter(customer_id=work_order.customer_id).exclude(id=work_order.id)
            if tenant:
                qs = qs.filter(tenant=tenant)
            qs = qs.order_by("-id")[:8]
            recent_customer_orders = [{"id": x.id, "work_order_no": x.work_order_no, "status": x.status, "created_at": x.created_at} for x in qs]
        if work_order.device_id:
            qs = WorkOrder.objects.filter(device_id=work_order.device_id).exclude(id=work_order.id)
            if tenant:
                qs = qs.filter(tenant=tenant)
            qs = qs.order_by("-id")[:8]
            recent_device_orders = [{"id": x.id, "work_order_no": x.work_order_no, "status": x.status, "created_at": x.created_at} for x in qs]

        timeline = []
        for log in AuditLog.objects.filter(target_type="WorkOrder", target_id=str(work_order.id)).order_by("-created_at")[:20]:
            timeline.append({"time": log.created_at, "action": log.action, "detail": log.detail})
        for item in WarrantyDecision.objects.filter(work_order=work_order).order_by("-id")[:5]:
            timeline.append({"time": item.created_at, "action": "warranty", "detail": item.result})
        for item in RepairReport.objects.filter(work_order=work_order).order_by("-id")[:5]:
            timeline.append({"time": item.created_at, "action": "repair", "detail": item.action or item.root_cause})
        for item in Complaint.objects.filter(work_order=work_order).order_by("-id")[:5]:
            timeline.append({"time": item.created_at, "action": "complaint", "detail": item.level})
        for item in PartRequest.objects.filter(work_order=work_order).order_by("-id")[:5]:
            timeline.append({"time": item.created_at, "action": "part_request", "detail": item.part_name or item.decision})
        for item in PartReturn.objects.filter(work_order=work_order).order_by("-id")[:5]:
            timeline.append({"time": item.created_at, "action": "part_return", "detail": item.part_name or item.inspection_result})
        for item in RMARecord.objects.filter(work_order=work_order).order_by("-id")[:5]:
            timeline.append({"time": item.created_at, "action": "rma", "detail": item.rma_type})
        timeline.sort(key=lambda x: x.get("time") or timezone.now(), reverse=True)

        knowledge = []
        query = " ".join([work_order.error_code or "", work_order.product_model or "", work_order.description or ""]).strip()
        if query:
            qs = KnowledgeArticle.objects.filter(status="published").filter(
                Q(title__icontains=query)
                | Q(tags__icontains=query)
                | Q(related_keywords__icontains=query)
                | Q(related_error_code__icontains=work_order.error_code or "")
                | Q(related_model__icontains=work_order.product_model or "")
            )[:5]
            knowledge = [{"id": x.id, "title": x.title, "category": x.category} for x in qs]

        return Response(
            {
                "work_order": {
                    "id": work_order.id,
                    "work_order_no": work_order.work_order_no,
                    "status": work_order.status,
                    "priority": work_order.priority,
                    "handler": work_order.handler,
                },
                "customer": {
                    "id": work_order.customer_id,
                    "name": work_order.customer.name if work_order.customer else "",
                    "contact_name": work_order.customer.contact_name if work_order.customer else "",
                    "contact_phone": work_order.customer.contact_phone if work_order.customer else "",
                },
                "device": {
                    "id": work_order.device_id,
                    "name": work_order.device.name if work_order.device else "",
                    "model": work_order.device.model if work_order.device else "",
                    "sn": work_order.device.sn if work_order.device else work_order.device_sn,
                },
                "recent_customer_orders": recent_customer_orders,
                "recent_device_orders": recent_device_orders,
                "timeline": timeline[:30],
                "knowledge": knowledge,
            }
        )

    def perform_update(self, serializer):
        role, agent_id = _role_from_request(self.request)
        actor = self.request.headers.get("X-Actor", "")
        instance = self.get_object()
        before = {k: getattr(instance, k) for k in serializer.validated_data.keys()}
        if role == "agent":
            if str(instance.agent_id) != str(agent_id):
                raise PermissionDenied("agent scope mismatch")
            allowed_fields = {
                "description",
                "contact_name",
                "contact_phone",
                "contact_email",
                "report_channel",
                "initial_judgement",
                "suggest_escalation",
            }
            incoming_fields = set(serializer.validated_data.keys())
            if not incoming_fields.issubset(allowed_fields):
                raise PermissionDenied("agent cannot modify these fields")
            if "status" in serializer.validated_data:
                raise PermissionDenied("agent cannot change status")
        if role in {"engineer", "cs"} and "status" in serializer.validated_data:
            if serializer.validated_data.get("status") == "closed":
                raise PermissionDenied("only xinnai/admin can close")
        if "status" in serializer.validated_data and serializer.validated_data.get("status") == "closed":
            if not instance.close_method and not serializer.validated_data.get("close_method"):
                raise PermissionDenied("关闭前必须填写关闭方式")
            if not WarrantyDecision.objects.filter(work_order=instance).exists():
                raise PermissionDenied("关闭前必须完成保修判定")
            report = RepairReport.objects.filter(work_order=instance).order_by("-id").first()
            if not report:
                raise PermissionDenied("关闭前必须填写维修服务单")
            if not report.confirm_by or not report.confirm_date:
                raise PermissionDenied("关闭前必须填写客户/代理商确认信息")
            if Complaint.objects.filter(work_order=instance).exists():
                if Complaint.objects.filter(work_order=instance, approval_status="approved", status="closed").count() == 0:
                    raise PermissionDenied("关闭前必须完成投诉审批并关闭")
        prev_status = instance.status
        if "status" in serializer.validated_data:
            next_status = serializer.validated_data.get("status")
            if next_status != prev_status and not instance.can_transition(next_status):
                raise ValidationError({"status": "不允许的状态流转"})
        work_order = serializer.save()
        self._sync_device_fields(work_order)
        after = {k: getattr(work_order, k) for k in serializer.validated_data.keys()}
        if prev_status != work_order.status:
            if (
                prev_status == "new"
                and work_order.status != "new"
                and work_order.first_response_at is None
            ):
                work_order.first_response_at = timezone.now()
                work_order.save(update_fields=["first_response_at"])
            if work_order.status == "closed" and work_order.closed_at is None:
                work_order.closed_at = timezone.now()
                work_order.save(update_fields=["closed_at"])
                rule = _rule_for_handler(work_order)
                if rule and rule.current_load > 0:
                    rule.current_load = max(0, rule.current_load - 1)
                    rule.save(update_fields=["current_load"])
            write_audit_log(
                actor=actor,
                action="status_change",
                target_type="WorkOrder",
                target_id=work_order.id,
                detail=f"{prev_status} -> {work_order.status}",
                before=before,
                after=after,
            )
        else:
            write_audit_log(
                actor=actor,
                action="update",
                target_type="WorkOrder",
                target_id=work_order.id,
                detail="fields updated",
                before=before,
                after=after,
            )

    @action(detail=True, methods=["get"])
    def closure_check(self, request, pk=None):
        work_order = self.get_object()
        missing = []
        if not work_order.customer_id:
            missing.append("客户关联")
        if not work_order.agent_id:
            missing.append("代理商关联")
        if not work_order.device_id and not work_order.device_sn:
            missing.append("设备关联/SN")
        if not work_order.contact_name:
            missing.append("联系人")
        if not work_order.contact_phone:
            missing.append("联系电话")
        if not work_order.description:
            missing.append("问题描述")
        if not WarrantyDecision.objects.filter(work_order=work_order).exists():
            missing.append("保修判定")
        report = RepairReport.objects.filter(work_order=work_order).order_by("-id").first()
        if not report:
            missing.append("维修服务单")
        else:
            if not report.confirm_by or not report.confirm_date:
                missing.append("维修服务单确认信息")
        if not work_order.close_method:
            missing.append("关闭方式")
        if Complaint.objects.filter(work_order=work_order).exists():
            ok = Complaint.objects.filter(
                work_order=work_order, approval_status="approved", status="closed"
            ).count()
            if ok == 0:
                missing.append("投诉审批关闭")
        return Response({"missing": missing, "ready": len(missing) == 0})

    @action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        work_order = self.get_object()
        role, agent_id = _role_from_request(request)
        tenant = getattr(request, "tenant", None)
        device_sn = work_order.device_sn or (work_order.device.sn if work_order.device else "")
        if not device_sn:
            return Response({"items": []})
        qs = WorkOrder.objects.filter(Q(device_sn=device_sn) | Q(device_id=work_order.device_id))
        if tenant:
            qs = qs.filter(tenant=tenant)
        if role == "agent":
            if not agent_id:
                return Response({"items": []})
            qs = qs.filter(agent_id=agent_id)
        qs = qs.exclude(id=work_order.id).order_by("-created_at")[:10]
        items = []
        for item in qs:
            items.append({
                "id": item.id,
                "work_order_no": item.work_order_no,
                "status": item.status,
                "created_at": item.created_at,
                "description": item.description,
                "error_code": item.error_code,
            })
        return Response({"items": items})
    @staticmethod
    def _generate_work_order_no() -> str:
        today = timezone.localdate()
        prefix = f"WO-{today.strftime('%Y%m%d')}-"
        max_seq = 0
        existing = WorkOrder.objects.filter(work_order_no__startswith=prefix).values_list("work_order_no", flat=True)
        for no in existing:
            tail = (no or "")[len(prefix):]
            if tail.isdigit():
                max_seq = max(max_seq, int(tail))
        return f"{prefix}{max_seq + 1:03d}"


    @action(detail=False, methods=["post"])
    def mark_overdue(self, request):
        role, _ = _role_from_request(request)
        _ensure_admin(role)
        now = timezone.now()
        updated = 0
        qs = WorkOrder.objects.exclude(status="closed")
        for item in qs:
            hours = settings.SLA_HOURS.get(item.priority or "medium", 48)
            if item.created_at and item.created_at < now - dt.timedelta(hours=hours):
                exists = NotificationLog.objects.filter(
                    related_type="WorkOrder",
                    related_id=str(item.id),
                    message__icontains="SLA超时",
                ).exists()
                if exists:
                    continue
                NotificationLog.objects.create(
                    tenant=item.tenant,
                    channel="system",
                    target=item.handler or "",
                    message=f"SLA超时：工单{item.work_order_no}",
                    status="sent",
                    related_type="WorkOrder",
                    related_id=str(item.id),
                )
                updated += 1
        return Response({"updated": updated})


    @action(detail=True, methods=["get"])
    def attachments(self, request, pk=None):
        work_order = self.get_object()
        role, agent_id = _role_from_request(request)
        if role == "agent":
            _ensure_agent_scope(role, agent_id, work_order)
        else:
            _ensure_internal(role)
        qs = WorkOrderAttachment.objects.filter(work_order=work_order).order_by("-created_at")
        data = WorkOrderAttachmentSerializer(qs, many=True).data
        return Response(data)


    @action(detail=True, methods=["post"], parser_classes=[MultiPartParser])
    def upload_attachment(self, request, pk=None):
        work_order = self.get_object()
        files = request.FILES.getlist("files") or ([] if "file" not in request.FILES else [request.FILES.get("file")])
        if not files:
            return Response({"error": "missing files"}, status=400)
        created = []
        actor = request.user.username if request.user.is_authenticated else request.headers.get("X-Actor", "")
        category = (request.data.get("attachment_category") or "other").strip()
        for f in files:
            if not f:
                continue
            item = WorkOrderAttachment.objects.create(
                tenant=getattr(request, "tenant", None),
                work_order=work_order,
                file=f,
                filename=getattr(f, "name", ""),
                uploaded_by=actor,
                attachment_category=category or "other",
            )
            created.append(item.id)
        write_audit_log(
            actor=actor,
            action="upload_attachment",
            target_type="WorkOrderAttachment",
            target_id=str(created[-1]) if created else "",
            detail=f"work_order_id={work_order.id}",
        )
        return Response({"created": created})



    @action(detail=True, methods=["get"], url_path=r"attachments/(?P<attachment_id>[^/.]+)/download")
    def download_attachment(self, request, pk=None, attachment_id=None):
        work_order = self.get_object()
        role, agent_id = _role_from_request(request)
        if role == "agent":
            _ensure_agent_scope(role, agent_id, work_order)
        else:
            _ensure_internal(role)
        item = WorkOrderAttachment.objects.filter(id=attachment_id, work_order=work_order).first()
        if not item:
            return Response({"error": "not found"}, status=404)
        from django.http import FileResponse
        return FileResponse(item.file.open("rb"), as_attachment=True, filename=item.filename or "attachment")

    @action(detail=True, methods=["delete"], url_path=r"attachments/(?P<attachment_id>[^/.]+)")
    def delete_attachment(self, request, pk=None, attachment_id=None):
        work_order = self.get_object()
        role, agent_id = _role_from_request(request)
        if role == "agent":
            _ensure_agent_scope(role, agent_id, work_order)
        else:
            _ensure_internal(role)
        item = WorkOrderAttachment.objects.filter(id=attachment_id, work_order=work_order).first()
        if not item:
            return Response({"error": "not found"}, status=404)
        item.delete()
        write_audit_log(
            actor=request.user.username if request.user.is_authenticated else request.headers.get("X-Actor", ""),
            action="delete_attachment",
            target_type="WorkOrderAttachment",
            target_id=str(attachment_id),
            detail=f"work_order_id={work_order.id}",
        )
        return Response({"deleted": True})

    @action(detail=True, methods=["get"])
    def knowledge(self, request, pk=None):
        work_order = self.get_object()
        query = " ".join(
            [
                work_order.error_code or "",
                work_order.product_model or "",
                work_order.description or "",
            ]
        ).strip()
        if not query:
            return Response([])
        qs = KnowledgeArticle.objects.filter(status="published").filter(
            Q(title__icontains=query)
            | Q(content__icontains=query)
            | Q(tags__icontains=query)
            | Q(related_keywords__icontains=query)
            | Q(related_error_code__icontains=work_order.error_code or "")
            | Q(related_model__icontains=work_order.product_model or "")
        ).annotate(
            score=Case(
                When(related_error_code=work_order.error_code, then=Value(3)),
                When(related_model=work_order.product_model, then=Value(2)),
                default=Value(1),
                output_field=IntegerField(),
            )
        ).order_by("-score", "id")[:10]
        data = [{"id": k.id, "title": k.title, "category": k.category} for k in qs]
        return Response(data)

class KnowledgeArticleViewSet(TenantScopedViewSet):
    queryset = KnowledgeArticle.objects.all()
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
        query = (request.query_params.get("q") or "").strip()
        if not query:
            return Response([])
        qs = KnowledgeArticle.objects.filter(status="published").filter(
            Q(title__icontains=query)
            | Q(content__icontains=query)
            | Q(tags__icontains=query)
            | Q(related_keywords__icontains=query)
            | Q(related_error_code__icontains=query)
            | Q(related_model__icontains=query)
        )[:10]
        data = [{"id": k.id, "title": k.title, "category": k.category} for k in qs]
        return Response(data)


class ControlledDocumentViewSet(TenantScopedViewSet):
    queryset = ControlledDocument.objects.all().order_by("-id")
    serializer_class = ControlledDocumentSerializer

    @staticmethod
    def _generate_doc_no():
        now = timezone.now()
        return f"DOC-{now.strftime('%Y%m%d-%H%M%S')}-{random.randint(100, 999)}"

    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        item = self._save_with_tenant(
            serializer,
            doc_no=self._generate_doc_no(),
            status=serializer.validated_data.get("status") or "draft",
        )
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="create",
            target_type="ControlledDocument",
            target_id=item.id,
            detail=f"{item.doc_no} {item.title}",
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
            target_type="ControlledDocument",
            target_id=item.id,
            detail=f"{item.doc_no} {item.title}",
            before=before,
            after=after,
        )

    @action(detail=True, methods=["post"])
    def submit_review(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_admin(role)
        item = self.get_object()
        if item.status not in {"draft", "review"}:
            return Response({"error": "invalid status"}, status=400)
        item.status = "review"
        item.save(update_fields=["status"])
        return Response({"id": item.id, "status": item.status})

    @action(detail=True, methods=["post"])
    def approve_effective(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_admin(role)
        item = self.get_object()
        if item.status != "review":
            return Response({"error": "only review doc can be approved"}, status=400)
        item.status = "effective"
        item.approved_by = request.user.username if request.user.is_authenticated else request.headers.get("X-Actor", "")
        item.approved_at = timezone.now()
        if not item.effective_date:
            item.effective_date = timezone.now().date()
        item.save(update_fields=["status", "approved_by", "approved_at", "effective_date"])
        return Response({"id": item.id, "status": item.status, "effective_date": item.effective_date})

    @action(detail=True, methods=["post"])
    def obsolete(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_admin(role)
        item = self.get_object()
        if item.status == "obsolete":
            return Response({"id": item.id, "status": item.status})
        item.status = "obsolete"
        item.save(update_fields=["status"])
        return Response({"id": item.id, "status": item.status})

    @action(detail=True, methods=["post"])
    def clone_version(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_admin(role)
        item = self.get_object()
        new_version = (request.data.get("version") or "").strip()
        if not new_version:
            return Response({"error": "version required"}, status=400)
        new_doc = ControlledDocument.objects.create(
            tenant=item.tenant,
            doc_no=self._generate_doc_no(),
            title=item.title,
            category=item.category,
            version=new_version,
            status="draft",
            owner=item.owner,
            change_summary=request.data.get("change_summary", ""),
            superseded_by=None,
        )
        item.superseded_by = new_doc
        item.save(update_fields=["superseded_by"])
        return Response({"id": new_doc.id, "doc_no": new_doc.doc_no, "version": new_doc.version, "status": new_doc.status})


class DispatchRuleViewSet(TenantScopedViewSet):
    queryset = DispatchRule.objects.all()
    serializer_class = DispatchRuleSerializer
    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        self._save_with_tenant(serializer)

    def perform_update(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        serializer.save()

class CustomerSatisfactionViewSet(TenantScopedViewSet):
    queryset = CustomerSatisfaction.objects.all()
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
    queryset = DeviceLifecycleRecord.objects.all()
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
    queryset = NotificationLog.objects.all()
    serializer_class = NotificationLogSerializer
    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        self._save_with_tenant(serializer)

class AgentInventoryViewSet(TenantScopedViewSet):
    queryset = AgentInventory.objects.all()
    serializer_class = AgentInventorySerializer
    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        self._save_with_tenant(serializer)

class InventoryTransactionViewSet(TenantScopedViewSet):
    queryset = InventoryTransaction.objects.all()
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

class SeasonalSwapRequestViewSet(TenantScopedViewSet):
    queryset = SeasonalSwapRequest.objects.all()
    serializer_class = SeasonalSwapRequestSerializer
    def perform_create(self, serializer):
        role, agent_id = _role_from_request(self.request)
        _ensure_internal(role)
        if role == "agent" and serializer.validated_data.get("agent_id") and str(serializer.validated_data.get("agent_id")) != str(agent_id):
            raise PermissionDenied("agent scope mismatch")
        self._save_with_tenant(serializer)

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

class WarrantyDecisionViewSet(TenantScopedViewSet):
    queryset = WarrantyDecision.objects.all()
    serializer_class = WarrantyDecisionSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        role, agent_id = _role_from_request(self.request)
        if role == "agent":
            if not agent_id:
                return qs.none()
            return qs.filter(work_order__agent_id=agent_id)
        return qs

    def perform_create(self, serializer):
        role, agent_id = _role_from_request(self.request)
        work_order = serializer.validated_data.get("work_order")
        if work_order:
            _ensure_agent_scope(role, agent_id, work_order)
        if role not in {"xinnai", "admin"}:
            raise PermissionDenied("only xinnai/admin can create warranty decision")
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
    queryset = RepairReport.objects.all()
    serializer_class = RepairReportSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        role, agent_id = _role_from_request(self.request)
        if role == "agent":
            if not agent_id:
                return qs.none()
            return qs.filter(work_order__agent_id=agent_id)
        return qs

    def perform_create(self, serializer):
        role, agent_id = _role_from_request(self.request)
        work_order = serializer.validated_data.get("work_order")
        if work_order:
            _ensure_agent_scope(role, agent_id, work_order)
            if work_order.status == "new":
                if role == "agent":
                    raise PermissionDenied("agent cannot create repair on new work order")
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

class PartRequestViewSet(TenantScopedViewSet):
    queryset = PartRequest.objects.all()
    serializer_class = PartRequestSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        role, agent_id = _role_from_request(self.request)
        if role == "agent":
            if not agent_id:
                return qs.none()
            return qs.filter(work_order__agent_id=agent_id)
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
    queryset = PartReturn.objects.all()
    serializer_class = PartReturnSerializer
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

class AuditLogViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = AuditLog.objects.all().order_by("-created_at")
    serializer_class = AuditLogSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        tenant = getattr(self.request, "tenant", None)
        if tenant:
            return qs.filter(tenant=tenant)
        return qs

class ComplaintViewSet(TenantScopedViewSet):
    queryset = Complaint.objects.all()
    serializer_class = ComplaintSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        role, agent_id = _role_from_request(self.request)
        if role == "agent":
            if not agent_id:
                return qs.none()
            return qs.filter(work_order__agent_id=agent_id)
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
    queryset = TrainingRecord.objects.all()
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
    queryset = Authorization.objects.all()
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

class RMARecordViewSet(TenantScopedViewSet):
    queryset = RMARecord.objects.all()
    serializer_class = RMARecordSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        role, agent_id = _role_from_request(self.request)
        if role == "agent":
            if not agent_id:
                return qs.none()
            return qs.filter(work_order__agent_id=agent_id)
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

class ReturnRequestViewSet(TenantScopedViewSet):
    queryset = ReturnRequest.objects.all()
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
    queryset = ReturnApprovalConfig.objects.all()
    serializer_class = ReturnApprovalConfigSerializer
    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        self._save_with_tenant(serializer)

    def perform_update(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        serializer.save()


class AdverseEventReportViewSet(TenantScopedViewSet):
    queryset = AdverseEventReport.objects.all().order_by("-id")
    serializer_class = AdverseEventReportSerializer

    @staticmethod
    def _generate_event_no():
        now = timezone.now()
        return f"AER-{now.strftime('%Y%m%d-%H%M%S')}-{random.randint(100, 999)}"

    @staticmethod
    def _deadline_days(level):
        return {"critical": 3, "serious": 7, "general": 15}.get(level or "general", 15)

    @staticmethod
    def _template_definition(profile):
        profile = profile or "nmpa"
        if profile == "fda":
            required = [
                "event_no",
                "event_date",
                "description",
                "immediate_action",
                "patient_impact",
                "injury_flag",
                "reporter_facility",
                "patient_outcome",
                "device_operator",
                "authority_report_no",
            ]
        else:
            required = [
                "event_no",
                "event_date",
                "description",
                "immediate_action",
                "patient_impact",
                "injury_flag",
                "reporter_facility",
                "authority_report_no",
            ]
        return {"profile": profile, "required_fields": required}

    def perform_create(self, serializer):
        role, agent_id = _role_from_request(self.request)
        _ensure_internal(role)
        work_order = serializer.validated_data.get("work_order")
        if work_order:
            _ensure_agent_scope(role, agent_id, work_order)
        event_date = serializer.validated_data.get("event_date") or timezone.now().date()
        deadline = event_date + dt.timedelta(days=self._deadline_days(serializer.validated_data.get("level")))
        item = self._save_with_tenant(
            serializer,
            event_no=self._generate_event_no(),
            status="draft",
            event_date=event_date,
            template_profile=serializer.validated_data.get("template_profile") or serializer.validated_data.get("authority") or "nmpa",
            report_deadline=deadline,
        )
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="create",
            target_type="AdverseEventReport",
            target_id=item.id,
            detail=f"event_no={item.event_no}",
        )

    def perform_update(self, serializer):
        role, agent_id = _role_from_request(self.request)
        _ensure_internal(role)
        instance = self.get_object()
        _ensure_agent_scope(role, agent_id, instance.work_order)
        before = {k: getattr(instance, k) for k in serializer.validated_data.keys()}
        item = serializer.save()
        after = {k: getattr(item, k) for k in serializer.validated_data.keys()}
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="update",
            target_type="AdverseEventReport",
            target_id=item.id,
            detail=f"event_no={item.event_no}",
            before=before,
            after=after,
        )

    @action(detail=True, methods=["post"])
    def submit(self, request, pk=None):
        role, agent_id = _role_from_request(request)
        _ensure_internal(role)
        item = self.get_object()
        _ensure_agent_scope(role, agent_id, item.work_order)
        if item.status not in {"draft", "reviewing"}:
            return Response({"error": "invalid status"}, status=400)
        item.status = "submitted"
        item.submitted_by = request.user.username if request.user.is_authenticated else request.headers.get("X-Actor", "")
        item.submitted_at = timezone.now()
        if not item.event_date:
            item.event_date = timezone.now().date()
        if not item.report_deadline:
            item.report_deadline = item.event_date + dt.timedelta(days=self._deadline_days(item.level))
        item.save(update_fields=["status", "submitted_by", "submitted_at", "event_date", "report_deadline"])
        write_audit_log(
            actor=item.submitted_by,
            action="submit",
            target_type="AdverseEventReport",
            target_id=item.id,
            detail=f"event_no={item.event_no}",
        )
        return Response({"id": item.id, "event_no": item.event_no, "status": item.status})

    @action(detail=True, methods=["get"])
    def regulatory_check(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_internal(role)
        item = self.get_object()
        deadline = item.report_deadline
        now = timezone.now().date()
        overdue = bool(deadline and now > deadline and not item.reported_at)
        remaining_days = (deadline - now).days if deadline else None
        template = self._template_definition(item.template_profile or item.authority)
        missing = []
        for field in template["required_fields"]:
            v = getattr(item, field, None)
            if v in [None, ""]:
                missing.append(field)
        return Response(
            {
                "id": item.id,
                "event_no": item.event_no,
                "authority": item.authority,
                "template_profile": template["profile"],
                "deadline": deadline,
                "reported_at": item.reported_at,
                "overdue": overdue,
                "remaining_days": remaining_days,
                "required_fields": template["required_fields"],
                "missing_fields": missing,
                "template_ready": len(missing) == 0,
            }
        )

    @action(detail=True, methods=["post"])
    def mark_reported(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_admin(role)
        item = self.get_object()
        report_no = (request.data.get("authority_report_no") or "").strip()
        authority = (request.data.get("authority") or item.authority or "nmpa").strip()
        if not report_no:
            return Response({"error": "authority_report_no required"}, status=400)
        item.reported_to_authority = True
        item.authority_report_no = report_no
        item.authority = authority
        item.template_profile = authority
        item.reported_at = timezone.now()
        item.status = "reported"
        item.save(
            update_fields=[
                "reported_to_authority",
                "authority_report_no",
                "authority",
                "template_profile",
                "reported_at",
                "status",
            ]
        )
        write_audit_log(
            actor=request.headers.get("X-Actor", ""),
            action="mark_reported",
            target_type="AdverseEventReport",
            target_id=item.id,
            detail=f"{item.authority}:{item.authority_report_no}",
        )
        return Response({"id": item.id, "status": item.status, "authority_report_no": item.authority_report_no})

    @action(detail=True, methods=["get"])
    def regulatory_export(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_internal(role)
        item = self.get_object()
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = f"attachment; filename=adverse_event_{item.id}.csv"
        writer = csv.writer(response)
        writer.writerow(["field", "value"])
        writer.writerow(["event_no", item.event_no])
        writer.writerow(["authority", item.authority])
        writer.writerow(["template_profile", item.template_profile or item.authority])
        writer.writerow(["level", item.level])
        writer.writerow(["event_date", item.event_date])
        writer.writerow(["report_deadline", item.report_deadline])
        writer.writerow(["reported_at", item.reported_at])
        writer.writerow(["authority_report_no", item.authority_report_no])
        writer.writerow(["reporter_facility", item.reporter_facility])
        writer.writerow(["patient_outcome", item.patient_outcome])
        writer.writerow(["device_operator", item.device_operator])
        writer.writerow(["patient_impact", "yes" if item.patient_impact else "no"])
        writer.writerow(["injury_flag", "yes" if item.injury_flag else "no"])
        writer.writerow(["description", item.description or ""])
        writer.writerow(["immediate_action", item.immediate_action or ""])
        return response

    @action(detail=True, methods=["get"])
    def regulatory_template(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_internal(role)
        item = self.get_object()
        template = self._template_definition(item.template_profile or item.authority)
        payload = {}
        missing = []
        for field in template["required_fields"]:
            val = getattr(item, field, None)
            payload[field] = val
            if val in [None, ""]:
                missing.append(field)
        return Response(
            {
                "id": item.id,
                "event_no": item.event_no,
                "profile": template["profile"],
                "required_fields": template["required_fields"],
                "payload": payload,
                "missing_fields": missing,
            }
        )


class ElectronicSignatureViewSet(TenantScopedViewSet):
    queryset = ElectronicSignature.objects.all().order_by("-id")
    serializer_class = ElectronicSignatureSerializer

    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_internal(role)
        payload = serializer.validated_data
        signer_name = payload.get("signer_name") or (
            self.request.user.username if self.request.user.is_authenticated else self.request.headers.get("X-Actor", "")
        )
        signer_role, _ = _role_from_request(self.request)
        sign_reason = payload.get("sign_reason") or payload.get("note") or ""
        ip_address = self.request.META.get("REMOTE_ADDR", "") or self.request.headers.get("X-Forwarded-For", "")
        user_agent = (self.request.META.get("HTTP_USER_AGENT", "") or "")[:300]
        prev = ElectronicSignature.objects.filter(
            target_type=payload.get("target_type"),
            target_id=str(payload.get("target_id")),
        ).order_by("-id").first()
        prev_hash = prev.record_hash if prev and prev.record_hash else ""
        signed_at = timezone.now()
        raw = (
            f"{payload.get('target_type')}|{payload.get('target_id')}|{payload.get('sign_type')}|"
            f"{signer_name}|{sign_reason}|{ip_address}|{signed_at.isoformat()}"
        )
        sign_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        chain_raw = f"{prev_hash}|{sign_hash}"
        record_hash = hashlib.sha256(chain_raw.encode("utf-8")).hexdigest()
        item = self._save_with_tenant(
            serializer,
            signer_name=signer_name,
            signer_role=signer_role or "",
            sign_reason=sign_reason,
            ip_address=ip_address,
            user_agent=user_agent,
            prev_hash=prev_hash,
            sign_hash=sign_hash,
            record_hash=record_hash,
            signed_at=signed_at,
        )
        write_audit_log(
            actor=signer_name,
            action="esign",
            target_type="ElectronicSignature",
            target_id=item.id,
            detail=f"{item.target_type}:{item.target_id}:{item.sign_type}",
        )

    @action(detail=False, methods=["get"])
    def verify_integrity(self, request):
        role, _ = _role_from_request(request)
        _ensure_internal(role)
        target_type = (request.query_params.get("target_type") or "").strip()
        target_id = (request.query_params.get("target_id") or "").strip()
        qs = self.get_queryset()
        if target_type:
            qs = qs.filter(target_type=target_type)
        if target_id:
            qs = qs.filter(target_id=target_id)
        rows = list(qs.order_by("id")[:1000])
        prev_hash = ""
        broken = []
        for row in rows:
            expected = hashlib.sha256(f"{prev_hash}|{row.sign_hash}".encode("utf-8")).hexdigest()
            if row.prev_hash != prev_hash or row.record_hash != expected:
                broken.append(row.id)
            prev_hash = row.record_hash
        return Response({"checked": len(rows), "broken_ids": broken, "ok": len(broken) == 0})


class CapaCaseViewSet(TenantScopedViewSet):
    queryset = CapaCase.objects.all().order_by("-id")
    serializer_class = CapaCaseSerializer

    @staticmethod
    def _generate_capa_no():
        now = timezone.now()
        return f"CAPA-{now.strftime('%Y%m%d-%H%M%S')}-{random.randint(100, 999)}"

    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_internal(role)
        item = self._save_with_tenant(serializer, capa_no=self._generate_capa_no(), status="open")
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="create",
            target_type="CapaCase",
            target_id=item.id,
            detail=f"capa_no={item.capa_no}",
        )

    def perform_update(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_internal(role)
        instance = self.get_object()
        before = {k: getattr(instance, k) for k in serializer.validated_data.keys()}
        if serializer.validated_data.get("status") == "verified" and role not in {"xinnai", "admin"}:
            raise PermissionDenied("only xinnai/admin can verify CAPA")
        if serializer.validated_data.get("status") == "verified":
            serializer.validated_data["verified_by"] = (
                self.request.user.username if self.request.user.is_authenticated else self.request.headers.get("X-Actor", "")
            )
            serializer.validated_data["verified_at"] = timezone.now()
        item = serializer.save()
        after = {k: getattr(item, k) for k in serializer.validated_data.keys()}
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="update",
            target_type="CapaCase",
            target_id=item.id,
            detail=f"capa_no={item.capa_no}",
            before=before,
            after=after,
        )

    @action(detail=True, methods=["post"])
    def close_case(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_admin(role)
        item = self.get_object()
        if item.status != "verified":
            return Response({"error": "CAPA must be verified before close"}, status=400)
        evidence_exists = CapaEvidence.objects.filter(capa_case=item).exists()
        if not evidence_exists:
            return Response({"error": "CAPA evidence required"}, status=400)
        signature_exists = ElectronicSignature.objects.filter(
            target_type="CapaCase", target_id=str(item.id), sign_type__in=["approve", "close"]
        ).exists()
        if not signature_exists:
            return Response({"error": "electronic signature required"}, status=400)
        item.status = "closed"
        item.save(update_fields=["status"])
        write_audit_log(
            actor=request.headers.get("X-Actor", ""),
            action="close_case",
            target_type="CapaCase",
            target_id=item.id,
            detail=f"capa_no={item.capa_no}",
        )
        return Response({"id": item.id, "status": item.status})

    @action(detail=False, methods=["post"])
    def remind_due(self, request):
        role, _ = _role_from_request(request)
        _ensure_admin(role)
        tenant = getattr(request, "tenant", None)
        days = int(request.data.get("days", 3) or 3)
        now = timezone.now().date()
        due_date = now + dt.timedelta(days=max(0, days))
        qs = self.get_queryset().filter(status__in=["open", "verified"], due_date__isnull=False, due_date__lte=due_date)
        if tenant:
            qs = qs.filter(tenant=tenant)
        reminded = 0
        for item in qs:
            msg = f"CAPA到期提醒：{item.capa_no}，责任人{item.owner or '-'}，截止{item.due_date}"
            NotificationLog.objects.create(
                tenant=item.tenant,
                channel="system",
                target=item.owner or "",
                message=msg,
                status="sent",
                related_type="System",
                related_id=str(item.id),
            )
            reminded += 1
        return Response({"reminded": reminded, "days": days})


class CapaEvidenceViewSet(TenantScopedViewSet):
    queryset = CapaEvidence.objects.all().order_by("-id")
    serializer_class = CapaEvidenceSerializer
    parser_classes = [MultiPartParser]

    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_internal(role)
        actor = self.request.user.username if self.request.user.is_authenticated else self.request.headers.get("X-Actor", "")
        file_obj = serializer.validated_data.get("file")
        item = self._save_with_tenant(
            serializer,
            filename=getattr(file_obj, "name", ""),
            uploaded_by=actor,
        )
        write_audit_log(
            actor=actor,
            action="upload_evidence",
            target_type="CapaEvidence",
            target_id=item.id,
            detail=f"capa_case={item.capa_case_id}",
        )


class RecallActionViewSet(TenantScopedViewSet):
    queryset = RecallAction.objects.all().order_by("-id")
    serializer_class = RecallActionSerializer

    @staticmethod
    def _generate_recall_no():
        now = timezone.now()
        return f"RECALL-{now.strftime('%Y%m%d-%H%M%S')}-{random.randint(100, 999)}"

    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        item = self._save_with_tenant(serializer, recall_no=self._generate_recall_no(), status="draft")
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="create",
            target_type="RecallAction",
            target_id=item.id,
            detail=f"recall_no={item.recall_no}",
        )

    def perform_update(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        instance = self.get_object()
        before = {k: getattr(instance, k) for k in serializer.validated_data.keys()}
        target = serializer.validated_data.get("status")
        if target == "approved":
            serializer.validated_data["approved_by"] = (
                self.request.user.username if self.request.user.is_authenticated else self.request.headers.get("X-Actor", "")
            )
            serializer.validated_data["approved_at"] = timezone.now()
        if target == "completed":
            serializer.validated_data["completed_at"] = timezone.now()
        item = serializer.save()
        after = {k: getattr(item, k) for k in serializer.validated_data.keys()}
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="update",
            target_type="RecallAction",
            target_id=item.id,
            detail=f"recall_no={item.recall_no}",
            before=before,
            after=after,
        )

    @action(detail=True, methods=["post"])
    def generate_scope(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_admin(role)
        item = self.get_object()
        tenant = getattr(request, "tenant", None)
        qs = Device.objects.all()
        if tenant:
            qs = qs.filter(tenant=tenant)
        if item.affected_model:
            qs = qs.filter(model=item.affected_model)
        if item.affected_batch:
            qs = qs.filter(sn__icontains=item.affected_batch)
        matched = list(qs[:500])
        created = 0
        now = timezone.now()
        for dev in matched:
            exists = UdiTraceEvent.objects.filter(
                device=dev, recall_action=item, event_type="recall"
            ).exists()
            if exists:
                continue
            UdiTraceEvent.objects.create(
                tenant=tenant,
                device=dev,
                recall_action=item,
                event_type="recall",
                event_time=now,
                location=request.data.get("location", ""),
                operator=request.headers.get("X-Actor", ""),
                note=f"scope generated by {item.recall_no}",
            )
            created += 1
        if item.status == "approved":
            item.status = "executing"
            item.save(update_fields=["status"])
        write_audit_log(
            actor=request.headers.get("X-Actor", ""),
            action="generate_scope",
            target_type="RecallAction",
            target_id=item.id,
            detail=f"matched={len(matched)} created={created}",
        )
        return Response({"matched": len(matched), "created_events": created, "status": item.status})

    @action(detail=True, methods=["get"])
    def scope_export(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_internal(role)
        item = self.get_object()
        tenant = getattr(request, "tenant", None)
        qs = UdiTraceEvent.objects.filter(recall_action=item, event_type="recall").select_related("device")
        if tenant:
            qs = qs.filter(tenant=tenant)
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = f"attachment; filename=recall_scope_{item.id}.csv"
        writer = csv.writer(response)
        writer.writerow(["device_id", "device_sn", "model", "event_time", "location", "operator", "note"])
        for row in qs.order_by("-event_time", "-id"):
            writer.writerow([
                row.device_id,
                row.device.sn if row.device else "",
                row.device.model if row.device else "",
                row.event_time,
                row.location,
                row.operator,
                row.note,
            ])
        return response


class UdiTraceEventViewSet(TenantScopedViewSet):
    queryset = UdiTraceEvent.objects.all().order_by("-id")
    serializer_class = UdiTraceEventSerializer

    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_internal(role)
        item = self._save_with_tenant(serializer, event_time=serializer.validated_data.get("event_time") or timezone.now())
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="create",
            target_type="UdiTraceEvent",
            target_id=item.id,
            detail=f"device={item.device_id} event={item.event_type}",
        )

@api_view(["GET"])
def dashboard_stats(request):
    role, _ = _role_from_request(request)
    _ensure_internal(role)
    now = timezone.now()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    tenant = getattr(request, "tenant", None)
    wo_qs = WorkOrder.objects.all()
    if tenant:
        wo_qs = wo_qs.filter(tenant=tenant)
    today_new = wo_qs.filter(created_at__gte=today_start).count()
    in_progress = wo_qs.exclude(status="closed").count()
    closed = wo_qs.filter(status="closed").count()

    overdue = wo_qs.filter(
        ~Q(status="closed"), created_at__lt=now - dt.timedelta(hours=48)
    ).count()

    avg_response = (
        wo_qs.filter(first_response_at__isnull=False)
        .annotate(
            duration=ExpressionWrapper(
                F("first_response_at") - F("created_at"),
                output_field=DurationField(),
            )
        )
        .aggregate(avg=Avg("duration"))
        .get("avg")
    )
    avg_close = (
        wo_qs.filter(closed_at__isnull=False)
        .annotate(
            duration=ExpressionWrapper(
                F("closed_at") - F("created_at"),
                output_field=DurationField(),
            )
        )
        .aggregate(avg=Avg("duration"))
        .get("avg")
    )

    def hours(value):
        if not value:
            return 0
        return round(value.total_seconds() / 3600, 1)

    repair_qs = RepairReport.objects.all()
    complaint_qs = Complaint.objects.all()
    if tenant:
        repair_qs = repair_qs.filter(tenant=tenant)
        complaint_qs = complaint_qs.filter(tenant=tenant)
    total_repairs = repair_qs.count()
    part_repairs = repair_qs.filter(part_replaced=True).count()
    fcr = wo_qs.filter(status="closed", repairreport__isnull=True).count()
    total_closed = wo_qs.filter(status="closed").count()
    complaint_count = complaint_qs.count()
    total_work_orders = wo_qs.count()

    data = {
        "today_new": today_new,
        "in_progress": in_progress,
        "closed": closed,
        "overdue": overdue,
        "avg_response_hours": hours(avg_response),
        "avg_close_hours": hours(avg_close),
        "fcr_rate": round((fcr / total_closed) * 100, 1) if total_closed else 0,
        "part_rate": round((part_repairs / total_repairs) * 100, 1)
        if total_repairs
        else 0,
        "complaint_rate": round((complaint_count / total_work_orders) * 100, 1)
        if total_work_orders
        else 0,
    }
    return Response(data)


@api_view(["GET"])
def compliance_dashboard(request):
    role, _ = _role_from_request(request)
    _ensure_internal(role)
    tenant = getattr(request, "tenant", None)
    now = timezone.now()
    today = now.date()

    adverse_qs = AdverseEventReport.objects.all()
    capa_qs = CapaCase.objects.all()
    recall_qs = RecallAction.objects.all()
    auth_qs = Authorization.objects.all()
    doc_qs = ControlledDocument.objects.all()
    if tenant:
        adverse_qs = adverse_qs.filter(tenant=tenant)
        capa_qs = capa_qs.filter(tenant=tenant)
        recall_qs = recall_qs.filter(tenant=tenant)
        auth_qs = auth_qs.filter(tenant=tenant)
        doc_qs = doc_qs.filter(tenant=tenant)

    adverse_overdue = adverse_qs.filter(report_deadline__lt=today, reported_at__isnull=True).count()
    capa_due_7d = capa_qs.filter(status__in=["open", "verified"], due_date__isnull=False, due_date__lte=today + dt.timedelta(days=7)).count()
    recall_open = recall_qs.exclude(status="completed").count()
    docs_effective = doc_qs.filter(status="effective").count()
    docs_review = doc_qs.filter(status="review").count()

    unauthorized_approved = 0
    for item in auth_qs.filter(approval_status="approved"):
        if not _has_valid_training_for_authorization(item.agent, item.authorization_type):
            unauthorized_approved += 1

    return Response(
        {
            "adverse": {
                "total": adverse_qs.count(),
                "reported": adverse_qs.filter(status="reported").count(),
                "overdue_unreported": adverse_overdue,
            },
            "capa": {
                "total": capa_qs.count(),
                "open_or_verified": capa_qs.filter(status__in=["open", "verified"]).count(),
                "due_within_7d": capa_due_7d,
                "closed": capa_qs.filter(status="closed").count(),
            },
            "recall": {
                "total": recall_qs.count(),
                "executing": recall_qs.filter(status="executing").count(),
                "open": recall_open,
                "completed": recall_qs.filter(status="completed").count(),
            },
            "authorization": {
                "total": auth_qs.count(),
                "approved": auth_qs.filter(approval_status="approved").count(),
                "approved_without_valid_training": unauthorized_approved,
            },
            "documents": {
                "total": doc_qs.count(),
                "effective": docs_effective,
                "in_review": docs_review,
                "obsolete": doc_qs.filter(status="obsolete").count(),
            },
        }
    )




def _sla_deadline(order):
    hours = settings.SLA_HOURS.get(order.priority or "medium", 48)
    return order.created_at + dt.timedelta(hours=hours)


def _is_overdue(order, now):
    deadline = _sla_deadline(order)
    if order.closed_at:
        return order.closed_at > deadline
    return now > deadline


def _init_stat_bucket():
    return {
        "total": 0,
        "closed": 0,
        "overdue": 0,
        "complaints": 0,
        "fcr": 0,
        "response_count": 0,
        "response_hours": 0.0,
        "close_count": 0,
        "close_hours": 0.0,
    }


def _finalize_bucket(bucket):
    total = bucket["total"] or 0
    closed = bucket["closed"] or 0
    response_count = bucket["response_count"] or 0
    close_count = bucket["close_count"] or 0
    return {
        "total": total,
        "closed": closed,
        "closed_rate": round((closed / total) * 100, 1) if total else 0,
        "avg_response_hours": round(bucket["response_hours"] / response_count, 1) if response_count else 0,
        "avg_close_hours": round(bucket["close_hours"] / close_count, 1) if close_count else 0,
        "sla_overdue_rate": round((bucket["overdue"] / total) * 100, 1) if total else 0,
        "complaint_rate": round((bucket["complaints"] / total) * 100, 1) if total else 0,
        "fcr_rate": round((bucket["fcr"] / closed) * 100, 1) if closed else 0,
    }



def _build_bucket_for_orders(orders, repair_ids, now):
    bucket = _init_stat_bucket()
    for item in orders:
        bucket["total"] += 1
        if item.status == "closed":
            bucket["closed"] += 1
        if item.complaint_flag:
            bucket["complaints"] += 1
        if item.status == "closed" and item.id not in repair_ids:
            bucket["fcr"] += 1
        if _is_overdue(item, now):
            bucket["overdue"] += 1
        if item.first_response_at:
            bucket["response_count"] += 1
            bucket["response_hours"] += (
                (item.first_response_at - item.created_at).total_seconds() / 3600
            )
        if item.closed_at:
            bucket["close_count"] += 1
            bucket["close_hours"] += (
                (item.closed_at - item.created_at).total_seconds() / 3600
            )
    return bucket


def _score_from_metrics(metrics, tenant=None):
    cfg = PerformanceWeight.objects.filter(active=True)
    if tenant:
        cfg = cfg.filter(tenant=tenant)
    cfg = cfg.order_by('-id').first()
    if cfg:
        sla_w = cfg.sla_weight
        comp_w = cfg.complaint_weight
        close_w = cfg.close_weight
        max_close = cfg.max_close_hours
    else:
        sla_w = 0.4
        comp_w = 0.3
        close_w = 0.3
        max_close = 168
    sla = metrics.get("sla_overdue_rate", 0) or 0
    complaint = metrics.get("complaint_rate", 0) or 0
    close_hours = metrics.get("avg_close_hours", 0) or 0
    close_penalty = min(close_hours, max_close) / max_close * 100
    score = 100 - (sla * sla_w + complaint * comp_w + close_penalty * close_w)
    score = max(0, min(100, round(score, 1)))
    return score


@api_view(["GET"])
def management_metrics(request):
    role, _ = _role_from_request(request)
    _ensure_admin(role)
    try:
        days = int(request.GET.get("days", "30"))
    except ValueError:
        days = 30
    days = max(7, min(days, 365))
    now = timezone.now()
    since = now - dt.timedelta(days=days)
    qs = WorkOrder.objects.all()
    tenant = getattr(request, "tenant", None)
    if tenant:
        qs = qs.filter(tenant=tenant)
    qs = qs.filter(created_at__gte=since)
    orders = list(
        qs.select_related("agent", "customer").only(
            "id",
            "agent__name",
            "agent__region",
            "customer__region",
            "status",
            "priority",
            "created_at",
            "closed_at",
            "first_response_at",
            "complaint_flag",
        )
    )
    order_ids = [item.id for item in orders]
    repair_ids = set(
        RepairReport.objects.filter(work_order_id__in=order_ids)
        .values_list("work_order_id", flat=True)
    )

    total_bucket = _init_stat_bucket()
    agent_buckets = {}
    region_buckets = {}

    for item in orders:
        agent_name = item.agent.name if item.agent else "未分配"
        agent_id = item.agent_id or 0
        region = "未知"
        if item.agent and item.agent.region:
            region = item.agent.region
        elif item.customer and item.customer.region:
            region = item.customer.region

        agent_bucket = agent_buckets.setdefault(
            agent_id,
            {"agent_id": agent_id, "agent_name": agent_name, "region": region, **_init_stat_bucket()},
        )
        region_bucket = region_buckets.setdefault(
            region,
            {"region": region, **_init_stat_bucket()},
        )

        for bucket in (total_bucket, agent_bucket, region_bucket):
            bucket["total"] += 1
            if item.status == "closed":
                bucket["closed"] += 1
            if item.complaint_flag:
                bucket["complaints"] += 1
            if item.status == "closed" and item.id not in repair_ids:
                bucket["fcr"] += 1
            if _is_overdue(item, now):
                bucket["overdue"] += 1
            if item.first_response_at:
                bucket["response_count"] += 1
                bucket["response_hours"] += (
                    (item.first_response_at - item.created_at).total_seconds() / 3600
                )
            if item.closed_at:
                bucket["close_count"] += 1
                bucket["close_hours"] += (
                    (item.closed_at - item.created_at).total_seconds() / 3600
                )

    agent_rows = []
    for bucket in agent_buckets.values():
        stats = _finalize_bucket(bucket)
        agent_rows.append(
            {
                "agent_id": bucket["agent_id"],
                "agent_name": bucket["agent_name"],
                "region": bucket["region"],
                **stats,
            }
        )
    agent_rows.sort(key=lambda x: (-x["total"], x["agent_name"]))

    region_rows = []
    for bucket in region_buckets.values():
        stats = _finalize_bucket(bucket)
        region_rows.append({"region": bucket["region"], **stats})
    region_rows.sort(key=lambda x: (-x["total"], x["region"]))

    data = {
        "window_days": days,
        "totals": _finalize_bucket(total_bucket),
        "agent_compare": agent_rows[:20],
        "region_compare": region_rows[:20],
    }
    return Response(data)


@api_view(["GET"])
def agent_metrics(request):
    role, agent_id = _role_from_request(request)
    if role == "agent":
        if not agent_id:
            return Response({"error": "missing agent"}, status=400)
        target_agent_id = int(agent_id)
    else:
        _ensure_admin(role)
        target_agent_id = request.query_params.get("agent_id")
        if not target_agent_id:
            return Response({"error": "missing agent_id"}, status=400)
        target_agent_id = int(target_agent_id)

    try:
        days = int(request.GET.get("days", "30"))
    except ValueError:
        days = 30
    days = max(7, min(days, 365))
    now = timezone.now()
    since = now - dt.timedelta(days=days)

    qs = WorkOrder.objects.filter(agent_id=target_agent_id)
    tenant = getattr(request, "tenant", None)
    if tenant:
        qs = qs.filter(tenant=tenant)
    qs = qs.filter(created_at__gte=since)
    orders = list(
        qs.only(
            "id",
            "status",
            "priority",
            "created_at",
            "closed_at",
            "first_response_at",
            "complaint_flag",
        )
    )
    order_ids = [item.id for item in orders]
    repair_ids = set(
        RepairReport.objects.filter(work_order_id__in=order_ids)
        .values_list("work_order_id", flat=True)
    )
    bucket = _build_bucket_for_orders(orders, repair_ids, now)
    totals = _finalize_bucket(bucket)
    totals["score"] = _score_from_metrics(totals, tenant=getattr(request, "tenant", None))

    def _compute_rankings(window_days):
        window_since = now - dt.timedelta(days=window_days)
        base_qs = WorkOrder.objects.filter(created_at__gte=window_since)
        if tenant:
            base_qs = base_qs.filter(tenant=tenant)
        base_orders = list(
            base_qs.only(
                "id",
                "agent_id",
                "status",
                "priority",
                "created_at",
                "closed_at",
                "first_response_at",
                "complaint_flag",
            )
        )
        base_order_ids = [item.id for item in base_orders]
        base_repair_ids = set(
            RepairReport.objects.filter(work_order_id__in=base_order_ids)
            .values_list("work_order_id", flat=True)
        )
        agent_buckets = {}
        for item in base_orders:
            if not item.agent_id:
                continue
            b = agent_buckets.setdefault(item.agent_id, _init_stat_bucket())
            b["total"] += 1
            if item.status == "closed":
                b["closed"] += 1
            if item.complaint_flag:
                b["complaints"] += 1
            if item.status == "closed" and item.id not in base_repair_ids:
                b["fcr"] += 1
            if _is_overdue(item, now):
                b["overdue"] += 1
            if item.first_response_at:
                b["response_count"] += 1
                b["response_hours"] += (
                    (item.first_response_at - item.created_at).total_seconds() / 3600
                )
            if item.closed_at:
                b["close_count"] += 1
                b["close_hours"] += (
                    (item.closed_at - item.created_at).total_seconds() / 3600
                )
        stats_rows = []
        for aid, b in agent_buckets.items():
            row = _finalize_bucket(b)
            row["agent_id"] = aid
            stats_rows.append(row)

        def _rank(rows, key, reverse=True, default_rank=0):
            if not rows:
                return default_rank
            sorted_rows = sorted(rows, key=lambda x: x.get(key, 0), reverse=reverse)
            for idx, row in enumerate(sorted_rows, start=1):
                if row.get("agent_id") == target_agent_id:
                    return idx
            return default_rank

        return {
            "total_agents": len(stats_rows),
            "total": _rank(stats_rows, "total", reverse=True),
            "closed_rate": _rank(stats_rows, "closed_rate", reverse=True),
            "sla_overdue_rate": _rank(stats_rows, "sla_overdue_rate", reverse=False),
            "complaint_rate": _rank(stats_rows, "complaint_rate", reverse=False),
        }

    # trend windows
    trend = {}
    rankings_trend = {}
    for window in (7, 30, 90):
        window_since = now - dt.timedelta(days=window)
        tqs = WorkOrder.objects.filter(agent_id=target_agent_id, created_at__gte=window_since)
        if tenant:
            tqs = tqs.filter(tenant=tenant)
        torders = list(
            tqs.only(
                "id",
                "status",
                "priority",
                "created_at",
                "closed_at",
                "first_response_at",
                "complaint_flag",
            )
        )
        torder_ids = [item.id for item in torders]
        trepair_ids = set(
            RepairReport.objects.filter(work_order_id__in=torder_ids)
            .values_list("work_order_id", flat=True)
        )
        tbucket = _build_bucket_for_orders(torders, trepair_ids, now)
        trend[str(window)] = _finalize_bucket(tbucket)
        trend[str(window)]["score"] = _score_from_metrics(trend[str(window)], tenant=getattr(request, "tenant", None))
        rankings_trend[str(window)] = _compute_rankings(window)

    data = {
        "window_days": days,
        "agent_id": target_agent_id,
        "totals": totals,
        "trend": trend,
        "rankings_trend": rankings_trend,
    }
    return Response(data)


@api_view(["POST"])
def setup_demo(request):
    role, _ = _role_from_request(request)
    _ensure_admin(role)
    # Avoid collisions when user clicks "生成演示数据" multiple times in same second.
    import uuid
    suffix = f"{timezone.now().strftime('%m%d%H%M%S')}-{uuid.uuid4().hex[:4]}"
    actor = request.headers.get("X-Actor", "")
    tenant = getattr(request, "tenant", None)

    agent = Agent.objects.create(
        tenant=tenant,
        name=f"示例代理商-{suffix}",
        status="active",
        country="China",
        region="浙江",
        address="杭州市示例地址1号",
    )
    customer = Customer.objects.create(
        tenant=tenant,
        name=f"示例客户-{suffix}",
        customer_type="terminal",
        contact_name="张三",
        contact_phone="13800000000",
        contact_email="demo@example.com",
        country="China",
        region="浙江",
        address="杭州市示例地址2号",
        agent=agent,
    )
    device = Device.objects.create(
        tenant=tenant,
        name="呼吸机",
        model="XN-100",
        sn=f"SN-{suffix}",
        install_address="杭州市示例装机地点",
    )
    work_order = None
    last_exc = None
    for _ in range(5):
        try:
            work_order = WorkOrder.objects.create(
                tenant=tenant,
                work_order_no=WorkOrderViewSet._generate_work_order_no(),
                source="terminal",
                status="new",
                priority="medium",
                customer=customer,
                agent=agent,
                device=device,
                contact_name="张三",
                contact_phone="13800000000",
                description="示例工单：无法启动",
                device_sn=device.sn,
            )
            break
        except IntegrityError as exc:
            last_exc = exc
            work_order = None
    if work_order is None:
        raise last_exc if last_exc else RuntimeError("failed to create demo work order")
    part_request = PartRequest.objects.create(
        tenant=tenant,
        work_order=work_order,
        device_sn=device.sn,
        part_name="电源板",
        change_reason="示例：电源故障",
        approval_status="pending",
    )
    complaint = Complaint.objects.create(
        tenant=tenant,
        work_order=work_order,
        level="low",
        description="示例投诉：响应慢",
        approval_status="pending",
    )
    authorization = Authorization.objects.create(
        tenant=tenant,
        agent=agent,
        authorization_type="repair",
        status="active",
        approval_status="pending",
    )

    write_audit_log(
        actor=actor,
        action="setup_demo",
        target_type="System",
        target_id=work_order.id,
        detail=f"demo created: agent={agent.id}, customer={customer.id}, device={device.id}",
    )

    return Response(
        {
            "agent_id": agent.id,
            "customer_id": customer.id,
            "device_id": device.id,
            "work_order_id": work_order.id,
            "work_order_no": work_order.work_order_no,
            "part_request_id": part_request.id,
            "complaint_id": complaint.id,
            "authorization_id": authorization.id,
        }
    )

@api_view(["GET"])
def export_work_orders(request):
    role, agent_id = _role_from_request(request)
    _ensure_internal(role)
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = "attachment; filename=work_orders.csv"
    writer = csv.writer(response)
    writer.writerow(
        [
            "work_order_no",
            "status",
            "source",
            "created_at",
            "closed_at",
            "device_id",
            "agent_id",
            "description",
        ]
    )
    qs = WorkOrder.objects.all().order_by("-created_at")
    if role == "agent":
        qs = qs.filter(agent_id=agent_id) if agent_id else qs.none()
    for item in qs:
        writer.writerow(
            [
                item.work_order_no,
                item.status,
                item.source,
                item.created_at,
                item.closed_at,
                item.device_id,
                item.agent_id,
                item.description,
            ]
        )
    return response



SMS_CODE_TTL_MINUTES = 5
SMS_CODE_COOLDOWN_SECONDS = 60


_redis_client = None


def _get_redis():
    global _redis_client
    if _redis_client is not None:
        return _redis_client
    import redis
    try:
        _redis_client = redis.from_url(settings.REDIS_URL, decode_responses=True)
        _redis_client.ping()
    except Exception as exc:
        raise RuntimeError(f"redis unavailable: {exc}")
    return _redis_client


def _get_redis_optional():
    try:
        return _get_redis()
    except Exception:
        return None



def _rate_limit(r, key, limit, window_seconds):
    if r is None:
        return False
    val = r.incr(key)
    if val == 1:
        r.expire(key, window_seconds)
    return val > limit


def _block_key(prefix, identity):
    return f"sms:{prefix}:{identity}"


def _generate_sms_code():
    import random
    return f"{random.randint(0, 999999):06d}"


def _verify_sms_code(phone, code, purpose):
    now = timezone.now()
    item = SmsCode.objects.filter(
        phone=phone, purpose=purpose, used_at__isnull=True, expires_at__gt=now
    ).order_by("-created_at").first()
    if not item:
        return False, None
    if item.code != code:
        return False, None
    item.used_at = now
    item.save(update_fields=["used_at"])
    return True, item

def _client_ip(request):
    return request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip() or request.META.get("REMOTE_ADDR", "")


def _parse_bool(value):
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "yes", "y", "是"}

def _collect_errors(reader, handler):
    created = 0
    errors = []
    row_num = 1
    for row in reader:
        row_num += 1
        try:
            handler(row)
            created += 1
        except Exception as exc:
            errors.append({"row": row_num, "error": str(exc), "data": row})
    return created, errors

def _require(row, key):
    value = row.get(key)
    if value is None or str(value).strip() == "":
        raise ValueError(f"{key} is required")
    return value

def _validate_choice(value, allowed, key):
    if value not in allowed:
        raise ValueError(f"{key} must be one of {sorted(allowed)}")
    return value

def _validate_email(value):
    if value and "@" not in value:
        raise ValueError("contact_email is invalid")
    return value

@api_view(["POST"])
@parser_classes([MultiPartParser])
def import_agents(request):
    role, _ = _role_from_request(request)
    _ensure_admin(role)
    tenant = getattr(request, "tenant", None)
    file = request.FILES.get("file")
    if not file:
        return Response({"error": "missing file"}, status=400)
    data = io.StringIO(file.read().decode("utf-8"))
    reader = csv.DictReader(data)
    def handler(row):
        name = _require(row, "name")
        Agent.objects.create(
            tenant=tenant,
            name=name,
            status=row.get("status") or "active",
            country=row.get("country") or "China",
            region=row.get("region") or "",
        )

    created, errors = _collect_errors(reader, handler)
    return Response({"created": created, "errors": errors})

@api_view(["POST"])
@parser_classes([MultiPartParser])
def import_customers(request):
    role, _ = _role_from_request(request)
    _ensure_admin(role)
    tenant = getattr(request, "tenant", None)
    file = request.FILES.get("file")
    if not file:
        return Response({"error": "missing file"}, status=400)
    data = io.StringIO(file.read().decode("utf-8"))
    reader = csv.DictReader(data)
    def handler(row):
        name = _require(row, "name")
        customer_type = row.get("customer_type") or "terminal"
        _validate_choice(customer_type, {"terminal", "agent"}, "customer_type")
        contact_email = _validate_email(row.get("contact_email") or "")
        agent_id = row.get("agent_id") or None
        Customer.objects.create(
            tenant=tenant,
            name=name,
            customer_type=customer_type,
            contact_name=row.get("contact_name") or "",
            contact_phone=row.get("contact_phone") or "",
            contact_email=contact_email or "",
            country=row.get("country") or "China",
            region=row.get("region") or "",
            agent_id=agent_id,
        )

    created, errors = _collect_errors(reader, handler)
    return Response({"created": created, "errors": errors})

@api_view(["POST"])
@parser_classes([MultiPartParser])
def import_devices(request):
    role, _ = _role_from_request(request)
    _ensure_admin(role)
    tenant = getattr(request, "tenant", None)
    file = request.FILES.get("file")
    if not file:
        return Response({"error": "missing file"}, status=400)
    data = io.StringIO(file.read().decode("utf-8"))
    reader = csv.DictReader(data)
    def handler(row):
        sn = _require(row, "sn")
        warranty = int(row.get("warranty_months") or 12)
        if warranty <= 0:
            raise ValueError("warranty_months must be > 0")
        Device.objects.create(
            tenant=tenant,
            name=row.get("name") or "",
            model=row.get("model") or "",
            sn=sn,
            ship_date=row.get("ship_date") or None,
            first_use_date=row.get("first_use_date") or None,
            warranty_months=warranty,
        )

    created, errors = _collect_errors(reader, handler)
    return Response({"created": created, "errors": errors})

@api_view(["POST"])
@parser_classes([MultiPartParser])
def import_work_orders(request):
    role, _ = _role_from_request(request)
    _ensure_admin(role)
    tenant = getattr(request, "tenant", None)
    file = request.FILES.get("file")
    if not file:
        return Response({"error": "missing file"}, status=400)
    data = io.StringIO(file.read().decode("utf-8"))
    reader = csv.DictReader(data)
    def handler(row):
        source = row.get("source") or "terminal"
        _validate_choice(source, {"terminal", "agent"}, "source")
        work_order_no = (
            row.get("work_order_no") or WorkOrderViewSet._generate_work_order_no()
        )
        WorkOrder.objects.create(
            tenant=tenant,
            work_order_no=work_order_no,
            source=source,
            report_channel=row.get("report_channel") or "",
            contact_name=row.get("contact_name") or "",
            contact_phone=row.get("contact_phone") or "",
            contact_email=row.get("contact_email") or "",
            product_name=row.get("product_name") or "",
            product_model=row.get("product_model") or "",
            device_sn=row.get("device_sn") or "",
            ship_date=row.get("ship_date") or None,
            first_use_date=row.get("first_use_date") or None,
            issue_date=row.get("issue_date") or None,
            report_date=row.get("report_date") or None,
            description=row.get("description") or "",
            error_code=row.get("error_code") or "",
            affects_therapy=_parse_bool(row.get("affects_therapy")),
            still_in_use=_parse_bool(row.get("still_in_use")),
            connected_to_patient=_parse_bool(row.get("connected_to_patient")),
            injury_flag=_parse_bool(row.get("injury_flag")),
            initial_judgement=row.get("initial_judgement") or "",
            suggest_escalation=_parse_bool(row.get("suggest_escalation")),
            customer_id=row.get("customer_id") or None,
            agent_id=row.get("agent_id") or None,
        )

    created, errors = _collect_errors(reader, handler)
    return Response({"created": created, "errors": errors})

@api_view(["GET"])
def export_import_errors(request):
    """
    Accepts JSON in query param ?errors=... (urlencoded JSON array)
    Returns CSV with error rows.
    """
    raw = request.GET.get("errors")
    if not raw:
        return Response({"error": "missing errors"}, status=400)
    try:
        import json

        errors = json.loads(raw)
    except Exception:
        return Response({"error": "invalid errors"}, status=400)
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = "attachment; filename=import_errors.csv"
    writer = csv.writer(response)
    writer.writerow(["row", "error", "data"])
    for item in errors:
        writer.writerow(
            [
                item.get("row"),
                item.get("error"),
                smart_str(item.get("data")),
            ]
        )
    return response

@api_view(["POST"])
@permission_classes([AllowAny])
def login(request):
    username = request.data.get("username")
    password = request.data.get("password")
    lang = request.data.get("lang")
    if lang in dict(settings.LANGUAGES):
        activate(lang)
    if not username or not password:
        return Response({"error": "missing credentials"}, status=400)
    from django.contrib.auth import authenticate

    user = authenticate(username=username, password=password)
    if not user:
        return Response({"error": "invalid credentials"}, status=401)
    token, _ = Token.objects.get_or_create(user=user)
    profile, _ = UserProfile.objects.get_or_create(user=user)
    return Response(
        {
            "token": token.key,
            "role": profile.role,
            "agent_id": profile.agent_id,
            "username": user.username,
        }
    )
@api_view(["POST"])
@permission_classes([AllowAny])
def public_send_code(request):
    data = request.data or {}
    phone = (data.get("contact_phone") or "").strip()
    if not phone:
        return Response({"error": "missing phone"}, status=400)
    now = timezone.now()
    r = _get_redis_optional()
    cooldown_key = f"sms:cooldown:{phone}"
    if r and r.get(cooldown_key):
        return Response({"error": "too frequent"}, status=429)
    code = _generate_sms_code()
    expires_at = now + dt.timedelta(minutes=SMS_CODE_TTL_MINUTES)
    SmsCode.objects.create(phone=phone, code=code, purpose="public_report", expires_at=expires_at)
    if r:
        r.setex(f"sms:code:{phone}", SMS_CODE_TTL_MINUTES * 60, code)
        r.setex(cooldown_key, SMS_CODE_COOLDOWN_SECONDS, "1")
    # send SMS via webhook if configured
    from core.notifications import send_notification, format_template
    message = format_template(getattr(settings, "SMS_CODE_TEMPLATE", "验证码：{code}"), {"code": code})
    send_notification("sms", phone, message)
    return Response({"sent": True, "expires_in": SMS_CODE_TTL_MINUTES * 60})



@api_view(["POST"])
@permission_classes([AllowAny])
@parser_classes([MultiPartParser])
def public_report(request):
    data = request.data or {}
    contact_name = (data.get("contact_name") or "").strip()
    contact_phone = (data.get("contact_phone") or "").strip()
    code = (data.get("sms_code") or "").strip()
    description = (data.get("description") or "").strip()
    if not contact_name or not contact_phone or not description:
        return Response({"error": "missing fields"}, status=400)
    r = _get_redis_optional()
    ip = _client_ip(request)
    if getattr(settings, "PUBLIC_REPORT_REQUIRE_SMS", True):
        try:
            ok, _ = _verify_sms_code(contact_phone, code, "public_report")
        except Exception as exc:
            return Response({"error": str(exc)}, status=500)
        if not ok:
            _rate_limit(r, _block_key("fail_phone", contact_phone), settings.SMS_VERIFY_MAX_FAIL_PER_PHONE, settings.SMS_VERIFY_WINDOW_SECONDS)
            if ip:
                _rate_limit(r, _block_key("fail_ip", ip), settings.SMS_VERIFY_MAX_FAIL_PER_IP, settings.SMS_VERIFY_WINDOW_SECONDS)
            return Response({"error": "invalid code"}, status=400)
    work_order = WorkOrder.objects.create(
        tenant=getattr(request, "tenant", None),
        work_order_no=WorkOrderViewSet._generate_work_order_no(),
        source="terminal",
        status="new",
        priority=data.get("priority") or "medium",
        report_channel=data.get("report_channel") or "",
        contact_name=contact_name,
        contact_phone=contact_phone,
        contact_email=data.get("contact_email") or "",
        product_name=data.get("product_name") or "",
        product_model=data.get("product_model") or "",
        device_sn=data.get("device_sn") or "",
        description=description,
        report_date=timezone.now().date(),
    )
    files = []
    if hasattr(request, "FILES"):
        files = request.FILES.getlist("files") or ([] if "file" not in request.FILES else [request.FILES.get("file")])
    for f in files:
        if not f:
            continue
        WorkOrderAttachment.objects.create(
            tenant=getattr(request, "tenant", None),
            work_order=work_order,
            file=f,
            filename=getattr(f, "name", ""),
            uploaded_by="public",
        )
    write_audit_log(
        actor="public",
        action="create",
        target_type="WorkOrder",
        target_id=work_order.id,
        detail=f"public report {work_order.work_order_no}",
    )
    return Response({"id": work_order.id, "work_order_no": work_order.work_order_no})

@api_view(["GET"])
@permission_classes([AllowAny])
def public_status(request):
    work_order_no = (request.query_params.get("work_order_no") or "").strip()
    contact_phone = (request.query_params.get("contact_phone") or "").strip()
    device_sn = (request.query_params.get("device_sn") or "").strip()
    if not work_order_no and not contact_phone and not device_sn:
        return Response({"error": "missing params"}, status=400)
    qs = WorkOrder.objects.all()
    if work_order_no:
        qs = qs.filter(work_order_no=work_order_no)
    if contact_phone:
        qs = qs.filter(contact_phone=contact_phone)
    if device_sn:
        qs = qs.filter(device_sn=device_sn)
    items = list(qs.order_by("-id")[:20])
    if not items:
        return Response({"error": "not found"}, status=404)
    status_labels = {
        "new": "新建",
        "triage": "初判",
        "warranty": "保修判定",
        "repair": "维修处理中",
        "closed": "已关闭",
    }
    next_action = {
        "new": "初判",
        "triage": "保修判定",
        "warranty": "维修服务单",
        "repair": "关闭确认",
        "closed": "已完成",
    }

    def _serialize_item(item, include_timeline=False):
        now = timezone.now()
        sla_hours = settings.SLA_HOURS.get(item.priority or "medium", 48)
        deadline = item.created_at + dt.timedelta(hours=sla_hours)
        if item.closed_at:
            sla_overdue = item.closed_at > deadline
        else:
            sla_overdue = now > deadline
        remaining = deadline - now
        remaining_hours = round(remaining.total_seconds() / 3600, 1)
        payload = {
            "id": item.id,
            "work_order_no": item.work_order_no,
            "device_sn": item.device_sn,
            "contact_phone": item.contact_phone,
            "status": item.status,
            "status_label": status_labels.get(item.status, item.status),
            "next_action": next_action.get(item.status, ""),
            "handler": item.handler,
            "created_at": item.created_at,
            "updated_at": item.updated_at,
            "closed_at": item.closed_at,
            "sla_hours": sla_hours,
            "sla_deadline": deadline,
            "sla_overdue": sla_overdue,
            "sla_remaining_hours": remaining_hours,
        }
        if not include_timeline:
            return payload
        logs = AuditLog.objects.filter(
            target_type="WorkOrder", target_id=str(item.id)
        ).order_by("created_at")
        timeline = []
        action_labels = {
            "create": "提交报修",
            "status_change": "状态流转",
            "update": "信息更新",
        }
        for log in logs:
            if log.action not in {"create", "status_change", "update"}:
                continue
            timeline.append({
                "time": log.created_at,
                "action": log.action,
                "label": action_labels.get(log.action, log.action),
                "detail": log.detail,
                "key": False,
            })
        key_nodes = []
        decision = WarrantyDecision.objects.filter(work_order=item).order_by("-id").first()
        if decision and decision.decision_date:
            key_nodes.append({
                "time": decision.decision_date,
                "action": "warranty_done",
                "label": "保修判定完成",
                "detail": f"结果:{'保内' if decision.result == 'in' else '过保'}",
                "key": True,
            })
        report = RepairReport.objects.filter(work_order=item).order_by("-id").first()
        if report and report.finished_at:
            key_nodes.append({
                "time": report.finished_at,
                "action": "repair_done",
                "label": "维修完成",
                "detail": report.action or report.root_cause or "",
                "key": True,
            })
        if item.closed_at:
            key_nodes.append({
                "time": item.closed_at,
                "action": "closed",
                "label": "关闭确认",
                "detail": item.close_method or "",
                "key": True,
            })
        timeline.extend(key_nodes)
        timeline.sort(key=lambda x: x.get("time") or timezone.now())
        payload["timeline"] = timeline
        return payload

    if len(items) > 1:
        return Response(
            {
                "matched_count": len(items),
                "items": [_serialize_item(item, include_timeline=False) for item in items],
            }
        )
    return Response(_serialize_item(items[0], include_timeline=True))


def _add_months(base_date: dt.date, months: int) -> dt.date:
    month = base_date.month - 1 + months
    year = base_date.year + month // 12
    month = month % 12 + 1
    day = min(
        base_date.day,
        [
            31,
            29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28,
            31,
            30,
            31,
            30,
            31,
            31,
            30,
            31,
            30,
            31,
        ][month - 1],
    )
    return dt.date(year, month, day)


@api_view(["GET"])
@permission_classes([AllowAny])
def public_warranty_check(request):
    device_sn = (request.query_params.get("device_sn") or "").strip()
    if not device_sn:
        return Response({"error": "device_sn required"}, status=400)

    ship_date_raw = (request.query_params.get("ship_date") or "").strip()
    first_use_raw = (request.query_params.get("first_use_date") or "").strip()
    months_raw = (request.query_params.get("warranty_months") or "").strip()

    def _parse_date(v):
        if not v:
            return None
        try:
            return dt.date.fromisoformat(v)
        except Exception:
            return None

    ship_date = _parse_date(ship_date_raw)
    first_use_date = _parse_date(first_use_raw)
    try:
        months_override = int(months_raw) if months_raw else None
    except Exception:
        months_override = None

    qs = Device.objects.filter(sn=device_sn)
    tenant = getattr(request, "tenant", None)
    if tenant is not None and hasattr(Device, "tenant"):
        qs = qs.filter(tenant=tenant)
    device = qs.order_by("-id").first()

    base_date = None
    base_source = None
    months = None
    model = ""

    if device:
        model = device.model or ""
        months = device.warranty_months
        if device.ship_date:
            base_date = device.ship_date
            base_source = "device.ship_date"
        elif device.first_use_date:
            base_date = device.first_use_date
            base_source = "device.first_use_date"
        else:
            base_date = ship_date or first_use_date
            base_source = "input" if base_date else None
        if months_override and months_override > 0:
            months = months_override
    else:
        base_date = ship_date or first_use_date
        base_source = "input" if base_date else None
        months = months_override

    end_date = _add_months(base_date, months) if (base_date and months) else None
    today = dt.date.today()
    in_warranty = (today <= end_date) if end_date else None

    hint = ""
    if not device:
        hint = "系统未找到该SN的设备档案。可先提交报修并补充凭证。"
    elif not base_date:
        hint = "该设备档案缺少出库/首次使用日期，当前无法自动判定。"

    return Response(
        {
            "device_sn": device_sn,
            "found": bool(device),
            "model": model,
            "base_date": base_date.isoformat() if base_date else None,
            "base_source": base_source,
            "warranty_months": months,
            "warranty_end_date": end_date.isoformat() if end_date else None,
            "in_warranty": in_warranty,
            "today": today.isoformat(),
            "hint": hint,
        }
    )


@api_view(["GET"])
def me(request):
    if not request.user or not request.user.is_authenticated:
        return Response({"error": "unauthorized"}, status=401)
    profile = getattr(request.user, "userprofile", None)
    return Response(
        {
            "username": request.user.username,
            "role": profile.role if profile else None,
            "agent_id": profile.agent_id if profile else None,
        }
    )


def _serialize_user_account(user):
    profile, _ = UserProfile.objects.get_or_create(user=user)
    return {
        "id": user.id,
        "username": user.username,
        "is_active": user.is_active,
        "is_staff": user.is_staff,
        "role": profile.role,
        "agent_id": profile.agent_id,
        "last_login": user.last_login.isoformat() if user.last_login else None,
    }


def _normalize_user_role(raw_role):
    role = (raw_role or "").strip().lower()
    allowed = {item[0] for item in UserProfile.ROLE_TYPES}
    if role not in allowed:
        raise ValidationError(f"invalid role: {role or '-'}")
    return role


def _resolve_agent_id(raw_agent_id):
    if raw_agent_id in (None, "", "null"):
        return None
    try:
        aid = int(raw_agent_id)
    except (TypeError, ValueError):
        raise ValidationError("invalid agent_id")
    if not Agent.objects.filter(id=aid).exists():
        raise ValidationError("agent not found")
    return aid


@api_view(["GET", "POST"])
def admin_users(request):
    role, _ = _role_from_request(request)
    _ensure_admin(role)
    if request.method == "GET":
        users = User.objects.all().order_by("id")
        return Response([_serialize_user_account(item) for item in users])

    data = request.data or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    if not username or not password:
        return Response({"error": "username and password are required"}, status=400)
    if User.objects.filter(username=username).exists():
        return Response({"error": "username already exists"}, status=400)
    try:
        target_role = _normalize_user_role(data.get("role"))
        target_agent_id = _resolve_agent_id(data.get("agent_id"))
    except ValidationError as exc:
        return Response({"error": str(exc.detail if hasattr(exc, "detail") else exc)}, status=400)
    if target_role == "agent" and not target_agent_id:
        return Response({"error": "agent role requires agent_id"}, status=400)

    user = User.objects.create_user(username=username, password=password)
    user.is_active = bool(data.get("is_active", True))
    user.is_staff = target_role in {"xinnai", "admin"}
    user.save(update_fields=["is_active", "is_staff"])
    profile, _ = UserProfile.objects.get_or_create(user=user)
    profile.role = target_role
    profile.agent_id = target_agent_id
    profile.save(update_fields=["role", "agent"])
    return Response(_serialize_user_account(user), status=201)


@api_view(["PATCH"])
def admin_user_update(request, user_id):
    role, _ = _role_from_request(request)
    _ensure_admin(role)
    try:
        user = User.objects.get(id=user_id)
    except User.DoesNotExist:
        return Response({"error": "user not found"}, status=404)

    data = request.data or {}
    if "is_active" in data:
        next_active = bool(data.get("is_active"))
        if user.id == request.user.id and not next_active:
            return Response({"error": "cannot disable current user"}, status=400)
        user.is_active = next_active

    profile, _ = UserProfile.objects.get_or_create(user=user)
    if "role" in data:
        try:
            profile.role = _normalize_user_role(data.get("role"))
        except ValidationError as exc:
            return Response({"error": str(exc.detail if hasattr(exc, "detail") else exc)}, status=400)
    if "agent_id" in data:
        try:
            profile.agent_id = _resolve_agent_id(data.get("agent_id"))
        except ValidationError as exc:
            return Response({"error": str(exc.detail if hasattr(exc, "detail") else exc)}, status=400)
    if profile.role == "agent" and not profile.agent_id:
        return Response({"error": "agent role requires agent_id"}, status=400)

    if "password" in data:
        next_password = (data.get("password") or "").strip()
        if not next_password:
            return Response({"error": "password cannot be empty"}, status=400)
        user.set_password(next_password)

    user.is_staff = profile.role in {"xinnai", "admin"}
    user.save()
    profile.save(update_fields=["role", "agent"])
    return Response(_serialize_user_account(user))

# Create your views here.
