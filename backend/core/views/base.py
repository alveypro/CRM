import datetime as dt

from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.exceptions import PermissionDenied

from core.models import DispatchRule, PerformanceWeight, ReturnApprovalConfig, TrainingRecord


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
    sla_start = work_order.created_at
    if work_order.report_date:
        report_dt = timezone.make_aware(
            dt.datetime.combine(work_order.report_date, dt.time.min)
        ) if timezone.is_naive(dt.datetime.combine(work_order.report_date, dt.time.min)) else dt.datetime.combine(work_order.report_date, dt.time.min)
        if report_dt < sla_start:
            sla_start = report_dt
    deadline = sla_start + dt.timedelta(hours=sla_hours)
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
