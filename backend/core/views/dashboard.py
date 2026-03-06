import datetime as dt

from django.db.models import Avg, Case, Count, DurationField, ExpressionWrapper, F, Q, Value, When
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.models import (
    AdverseEventReport,
    Authorization,
    CapaCase,
    Complaint,
    ControlledDocument,
    RecallAction,
    RepairReport,
    WorkOrder,
)
from core.permissions import _role_from_request

from .base import (
    _build_bucket_for_orders,
    _ensure_admin,
    _ensure_internal,
    _finalize_bucket,
    _has_valid_training_for_authorization,
    _init_stat_bucket,
    _is_overdue,
    _score_from_metrics,
    _sla_meta,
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
    counts = wo_qs.aggregate(
        today_new=Count("id", filter=Q(created_at__gte=today_start)),
        in_progress=Count("id", filter=~Q(status="closed")),
        closed=Count("id", filter=Q(status="closed")),
        total=Count("id"),
    )
    today_new = counts["today_new"]
    in_progress = counts["in_progress"]
    closed = counts["closed"]

    from django.conf import settings as _settings
    _sla = _settings.SLA_HOURS
    sla_duration = Case(
        When(priority="urgent", then=Value(dt.timedelta(hours=_sla.get("urgent", 8)))),
        When(priority="high", then=Value(dt.timedelta(hours=_sla.get("high", 24)))),
        When(priority="low", then=Value(dt.timedelta(hours=_sla.get("low", 72)))),
        default=Value(dt.timedelta(hours=_sla.get("medium", 48))),
        output_field=DurationField(),
    )
    overdue = (
        wo_qs.exclude(status="closed")
        .annotate(sla_deadline=F("created_at") + sla_duration)
        .filter(sla_deadline__lt=now)
        .count()
    )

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
    if tenant:
        repair_qs = repair_qs.filter(tenant=tenant)
    repair_stats = repair_qs.aggregate(
        total=Count("id"),
        part_count=Count("id", filter=Q(part_replaced=True)),
    )
    total_repairs = repair_stats["total"]
    part_repairs = repair_stats["part_count"]

    extra = wo_qs.aggregate(
        fcr=Count("id", filter=Q(status="closed", repairreport__isnull=True)),
        complaints=Count("id", filter=Q(complaint_flag=True)),
    )
    fcr = extra["fcr"]
    total_closed = counts["closed"]
    complaint_count = extra["complaints"]
    total_work_orders = counts["total"]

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
