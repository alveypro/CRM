"""
Import/export and demo setup views.
"""

import csv
import io
import json

from django.conf import settings
from django.http import HttpResponse
from django.utils import timezone
from django.utils.encoding import smart_str
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from core.audit import write_audit_log
from core.models import Agent, Authorization, Complaint, Customer, Device, PartRequest, WorkOrder
from core.permissions import _role_from_request

from .base import _ensure_admin, _ensure_internal
from .work_orders import WorkOrderViewSet
from django.db import IntegrityError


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


@api_view(["GET"])
def export_work_orders(request):
    role, _ = _role_from_request(request)
    _ensure_internal(role)
    tenant = getattr(request, "tenant", None)
    fmt = (request.query_params.get("format") or "csv").strip().lower()

    qs = WorkOrder.objects.select_related("customer", "agent", "device").all()
    if tenant:
        qs = qs.filter(tenant=tenant)

    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = "attachment; filename=work_orders.csv"
    writer = csv.writer(response)
    writer.writerow([
        "work_order_no", "status", "priority", "source", "report_channel",
        "contact_name", "contact_phone", "product_model", "device_sn",
        "agent_name", "customer_name", "handler",
        "created_at", "first_response_at", "closed_at",
        "description", "warranty_status", "complaint_flag",
    ])
    for item in qs.order_by("-created_at")[:5000]:
        writer.writerow([
            item.work_order_no, item.status, item.priority, item.source,
            item.report_channel, item.contact_name, item.contact_phone,
            item.product_model, item.device_sn,
            item.agent.name if item.agent else "",
            item.customer.name if item.customer else "",
            item.handler,
            item.created_at, item.first_response_at, item.closed_at,
            item.description[:200], item.warranty_status, item.complaint_flag,
        ])
    return response


@api_view(["POST"])
def setup_demo(request):
    role, _ = _role_from_request(request)
    _ensure_admin(role)
    suffix = timezone.now().strftime("%m%d%H%M%S")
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
