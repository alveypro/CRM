import datetime as dt

from django.conf import settings
from django.db import IntegrityError
from django.db.models import Case, F, Q, Value, When, IntegerField
from django.utils import timezone
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from core.permissions import _role_from_request
from core.audit import write_audit_log
from .base import (
    TenantScopedViewSet,
    _ensure_internal,
    _ensure_admin,
    _ensure_agent_scope,
    _match_dispatch_rule,
    _sla_meta,
    _rule_for_handler,
    _dispatch_rule_score,
)
from ..models import (
    Agent,
    AuditLog,
    Complaint,
    Device,
    DispatchRule,
    KnowledgeArticle,
    NotificationLog,
    PartRequest,
    PartReturn,
    RepairReport,
    RMARecord,
    WarrantyDecision,
    WorkOrder,
    WorkOrderAttachment,
)
from ..serializers import WorkOrderSerializer, WorkOrderAttachmentSerializer


class WorkOrderViewSet(TenantScopedViewSet):
    queryset = WorkOrder.objects.select_related("customer", "agent", "device").order_by("-id")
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
        qs = super().get_queryset()
        role, agent_id = _role_from_request(self.request)
        if role == "agent" and agent_id:
            qs = qs.filter(agent_id=agent_id)
        elif role == "agent" and not agent_id:
            return qs.none()
        return qs
    def perform_create(self, serializer):
        role, agent_id = _role_from_request(self.request)
        if role == "agent":
            if not agent_id:
                raise PermissionDenied("agent profile missing bound agent")
            incoming_agent = serializer.validated_data.get("agent")
            if incoming_agent and str(incoming_agent.id) != str(agent_id):
                raise PermissionDenied("agent scope mismatch")
            serializer.validated_data["agent"] = incoming_agent or Agent.objects.filter(id=agent_id).first()
            if not serializer.validated_data.get("agent"):
                raise PermissionDenied("agent scope mismatch")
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
        skipped = []
        actor = request.headers.get("X-Actor", "")
        for item in qs:
            changes = {}
            before = {"status": item.status, "handler": item.handler}
            if target_status and target_status in {"new", "triage", "warranty", "repair", "closed"}:
                if item.can_transition(target_status):
                    if target_status == "closed":
                        missing = self._closure_check_missing(item)
                        if missing:
                            skipped.append({"id": item.id, "work_order_no": item.work_order_no, "missing": missing})
                            continue
                    if target_status == "new" and item.status == "closed":
                        if role not in {"xinnai", "admin"}:
                            skipped.append({"id": item.id, "work_order_no": item.work_order_no, "missing": ["admin权限"]})
                            continue
                    changes["status"] = target_status
            if target_handler is not None:
                changes["handler"] = target_handler
            if not changes:
                continue
            for k, v in changes.items():
                setattr(item, k, v)
            if changes.get("status") == "closed" and not item.closed_at:
                item.closed_at = timezone.now()
                changes["closed_at"] = item.closed_at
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
        return Response({"updated": updated, "skipped": skipped})

    @staticmethod
    def _closure_check_missing(work_order):
        missing = []
        if not WarrantyDecision.objects.filter(work_order=work_order).exists():
            missing.append("保修判定")
        report = RepairReport.objects.filter(work_order=work_order).order_by("-id").first()
        if not report:
            missing.append("维修服务单")
        elif not report.confirm_by or not report.confirm_date:
            missing.append("维修服务单确认信息")
        if not work_order.close_method:
            missing.append("关闭方式")
        if Complaint.objects.filter(work_order=work_order).exists():
            ok = Complaint.objects.filter(
                work_order=work_order, approval_status="approved", status="closed"
            ).count()
            if ok == 0:
                missing.append("投诉审批关闭")
        return missing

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
                "status",
                "close_method",
            }
            incoming_fields = set(serializer.validated_data.keys())
            if not incoming_fields.issubset(allowed_fields):
                raise PermissionDenied("agent cannot modify these fields")
            if "status" in serializer.validated_data and instance.responsible_party == "xinnai":
                raise PermissionDenied("work order escalated to xinnai, agent cannot change status")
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
            if prev_status == "closed" and next_status == "new":
                if role not in {"xinnai", "admin"}:
                    raise PermissionDenied("只有管理员可以重新打开工单")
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
