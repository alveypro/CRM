"""
Public API views: login, me, SMS verification, public work order reporting and status.
"""
import datetime as dt

from django.conf import settings
from django.contrib.auth.models import User
from django.utils import timezone
from django.utils.translation import activate
from rest_framework.decorators import api_view, permission_classes, parser_classes
from rest_framework.exceptions import ValidationError, PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from core.permissions import _role_from_request
from core.models import (
    Agent,
    AuditLog,
    Device,
    RepairReport,
    SmsCode,
    UserProfile,
    WarrantyDecision,
    WorkOrder,
    WorkOrderAttachment,
)
from core.audit import write_audit_log
from core.views.work_orders import WorkOrderViewSet
from core.views.base import _ensure_admin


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


def _resolve_agent_by_device_sn(device_sn, tenant=None):
    sn = (device_sn or "").strip()
    if not sn:
        return None
    qs = WorkOrder.objects.filter(device_sn=sn, agent__isnull=False)
    if tenant:
        qs = qs.filter(tenant=tenant)
    item = qs.select_related("agent").order_by("-created_at", "-id").first()
    if item and item.agent_id:
        return item.agent
    return None


@api_view(["POST"])
@permission_classes([AllowAny])
def login(request):
    from core.throttles import LoginRateThrottle
    throttle = LoginRateThrottle()
    if not throttle.allow_request(request, None):
        return Response({"error": "too many login attempts, try later"}, status=429)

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

    token_expiry_hours = getattr(settings, "TOKEN_EXPIRY_HOURS", 72)
    from rest_framework.authtoken.models import Token
    token, created = Token.objects.get_or_create(user=user)
    if not created and token.created < timezone.now() - dt.timedelta(hours=token_expiry_hours):
        token.delete()
        token = Token.objects.create(user=user)

    profile, _ = UserProfile.objects.get_or_create(user=user)
    effective_role = "agent" if profile.agent_id and profile.role in {"agent", "engineer", "cs"} else profile.role
    return Response(
        {
            "token": token.key,
            "role": profile.role,
            "org_scope": profile.org_scope,
            "effective_role": effective_role,
            "agent_id": profile.agent_id,
            "username": user.username,
        }
    )


@api_view(["GET"])
def me(request):
    if not request.user or not request.user.is_authenticated:
        return Response({"error": "unauthorized"}, status=401)
    profile = getattr(request.user, "userprofile", None)
    effective_role = None
    if profile:
        effective_role = "agent" if profile.agent_id and profile.role in {"agent", "engineer", "cs"} else profile.role
    return Response(
        {
            "username": request.user.username,
            "role": profile.role if profile else None,
            "org_scope": profile.org_scope if profile else None,
            "effective_role": effective_role,
            "agent_id": profile.agent_id if profile else None,
        }
    )


def _serialize_user_account(user):
    profile, _ = UserProfile.objects.get_or_create(user=user)
    if profile.org_scope == "agent":
        role_display = f"代理商{dict(UserProfile.ROLE_TYPES).get(profile.role, profile.role)}"
    else:
        role_display = f"新奈{dict(UserProfile.ROLE_TYPES).get(profile.role, profile.role)}"
    return {
        "id": user.id,
        "username": user.username,
        "is_active": user.is_active,
        "is_staff": user.is_staff,
        "role": profile.role,
        "org_scope": profile.org_scope,
        "role_display": role_display,
        "agent_id": profile.agent_id,
        "last_login": user.last_login.isoformat() if user.last_login else None,
    }


def _normalize_user_role(raw_role):
    role = (raw_role or "").strip().lower()
    allowed = {item[0] for item in UserProfile.ROLE_TYPES}
    if role not in allowed:
        raise ValidationError(f"invalid role: {role or '-'}")
    return role


def _normalize_org_scope(raw_scope):
    scope = (raw_scope or "").strip().lower() or "xinnai"
    allowed = {item[0] for item in UserProfile.ORG_SCOPE_TYPES}
    if scope not in allowed:
        raise ValidationError(f"invalid org_scope: {scope or '-'}")
    return scope


def _resolve_agent_id(raw_agent_id):
    if raw_agent_id in (None, "", "null"):
        return None
    try:
        aid = int(raw_agent_id)
    except (TypeError, ValueError):
        raise ValidationError("invalid agent_id")
    from core.models import Agent
    if not Agent.objects.filter(id=aid).exists():
        raise ValidationError("agent not found")
    return aid


def _validate_profile_combo(role, org_scope, agent_id):
    if org_scope == "xinnai":
        if agent_id:
            raise ValidationError("xinnai scope must not bind agent_id")
        if role == "agent":
            raise ValidationError("xinnai scope cannot use agent role")
        return
    # agent scope
    if not agent_id:
        raise ValidationError("agent scope requires agent_id")
    if role in {"xinnai", "admin"}:
        raise ValidationError("agent scope cannot use xinnai/admin role")


@api_view(["GET", "POST"])
def admin_users(request):
    role, _ = _role_from_request(request)
    _ensure_admin(role)
    if request.method == "GET":
        users = User.objects.all().order_by("id")
        return Response([_serialize_user_account(item) for item in users])

    data = request.data or {}
    username = (data.get("username") or "").strip()
    password = (data.get("password") or "").strip()
    if not username or not password:
        return Response({"error": "username and password are required"}, status=400)
    if User.objects.filter(username=username).exists():
        return Response({"error": "username already exists"}, status=400)
    try:
        target_role = _normalize_user_role(data.get("role"))
        target_scope = _normalize_org_scope(data.get("org_scope"))
        target_agent_id = _resolve_agent_id(data.get("agent_id"))
        _validate_profile_combo(target_role, target_scope, target_agent_id)
    except ValidationError as exc:
        return Response({"error": str(exc.detail if hasattr(exc, "detail") else exc)}, status=400)

    user = User.objects.create_user(username=username, password=password)
    user.is_active = bool(data.get("is_active", True))
    user.is_staff = target_scope == "xinnai" and target_role in {"xinnai", "admin"}
    user.save(update_fields=["is_active", "is_staff"])

    profile, _ = UserProfile.objects.get_or_create(user=user)
    profile.role = target_role
    profile.org_scope = target_scope
    profile.agent_id = target_agent_id
    profile.tenant = getattr(request, "tenant", None)
    profile.save(update_fields=["role", "org_scope", "agent", "tenant"])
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
    next_role = profile.role
    next_scope = profile.org_scope
    next_agent_id = profile.agent_id
    if "role" in data:
        try:
            next_role = _normalize_user_role(data.get("role"))
        except ValidationError as exc:
            return Response({"error": str(exc.detail if hasattr(exc, "detail") else exc)}, status=400)
    if "org_scope" in data:
        try:
            next_scope = _normalize_org_scope(data.get("org_scope"))
        except ValidationError as exc:
            return Response({"error": str(exc.detail if hasattr(exc, "detail") else exc)}, status=400)
    if "agent_id" in data:
        try:
            next_agent_id = _resolve_agent_id(data.get("agent_id"))
        except ValidationError as exc:
            return Response({"error": str(exc.detail if hasattr(exc, "detail") else exc)}, status=400)
    try:
        _validate_profile_combo(next_role, next_scope, next_agent_id)
    except ValidationError as exc:
        return Response({"error": str(exc.detail if hasattr(exc, "detail") else exc)}, status=400)

    profile.role = next_role
    profile.org_scope = next_scope
    profile.agent_id = next_agent_id

    user.is_staff = next_scope == "xinnai" and next_role in {"xinnai", "admin"}
    user.save()
    profile.save(update_fields=["role", "org_scope", "agent"])
    return Response(_serialize_user_account(user))


@api_view(["POST"])
def change_password(request):
    if not request.user or not request.user.is_authenticated:
        return Response({"error": "unauthorized"}, status=401)
    old_password = (request.data.get("old_password") or "").strip()
    new_password = (request.data.get("new_password") or "").strip()
    if not old_password or not new_password:
        return Response({"error": "old_password and new_password are required"}, status=400)
    if len(new_password) < 8:
        return Response({"error": "new_password must be at least 8 characters"}, status=400)
    if not request.user.check_password(old_password):
        return Response({"error": "old_password incorrect"}, status=400)
    request.user.set_password(new_password)
    request.user.save(update_fields=["password"])
    return Response({"ok": True})


@api_view(["POST"])
def admin_reset_password(request, user_id):
    role, _ = _role_from_request(request)
    _ensure_admin(role)
    actor_profile = getattr(request.user, "userprofile", None)
    if not actor_profile or actor_profile.org_scope != "xinnai":
        raise PermissionDenied("only xinnai admin can reset password")
    try:
        user = User.objects.get(id=user_id)
    except User.DoesNotExist:
        return Response({"error": "user not found"}, status=404)
    new_password = (request.data.get("new_password") or "").strip()
    if not new_password:
        return Response({"error": "new_password is required"}, status=400)
    if len(new_password) < 8:
        return Response({"error": "new_password must be at least 8 characters"}, status=400)
    user.set_password(new_password)
    user.save(update_fields=["password"])
    return Response({"ok": True, "id": user.id, "username": user.username})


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
    device_sn = (data.get("device_sn") or "").strip()
    if not contact_name or not contact_phone or not description or not device_sn:
        return Response({"error": "missing fields"}, status=400)
    r = _get_redis_optional()
    ip = _client_ip(request)
    if getattr(settings, "PUBLIC_REPORT_REQUIRE_SMS", False):
        try:
            ok, _ = _verify_sms_code(contact_phone, code, "public_report")
        except Exception as exc:
            return Response({"error": str(exc)}, status=500)
        if not ok:
            _rate_limit(r, _block_key("fail_phone", contact_phone), settings.SMS_VERIFY_MAX_FAIL_PER_PHONE, settings.SMS_VERIFY_WINDOW_SECONDS)
            if ip:
                _rate_limit(r, _block_key("fail_ip", ip), settings.SMS_VERIFY_MAX_FAIL_PER_IP, settings.SMS_VERIFY_WINDOW_SECONDS)
            return Response({"error": "invalid code"}, status=400)
    tenant = getattr(request, "tenant", None)
    matched_agent = _resolve_agent_by_device_sn(device_sn, tenant=tenant)
    responsible_party = "unknown"
    handler = ""
    if matched_agent:
        if matched_agent.handoff_required or matched_agent.service_responsibility == "xinnai":
            responsible_party = "xinnai"
            handler = "新奈待分配"
        else:
            responsible_party = "agent"
            handler = "代理商处理"
    else:
        responsible_party = "xinnai"
        handler = "新奈待分配"

    work_order = WorkOrder.objects.create(
        tenant=tenant,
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
        device_sn=device_sn,
        description=description,
        agent=matched_agent,
        responsible_party=responsible_party,
        handler=handler,
        report_date=timezone.now().date(),
    )
    files = []
    if hasattr(request, "FILES"):
        files = request.FILES.getlist("files") or ([] if "file" not in request.FILES else [request.FILES.get("file")])
    for f in files:
        if not f:
            continue
        WorkOrderAttachment.objects.create(
            tenant=tenant,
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
    return Response(
        {
            "id": work_order.id,
            "work_order_no": work_order.work_order_no,
            "agent_id": work_order.agent_id,
            "responsible_party": work_order.responsible_party,
            "dispatch_mode": "auto_by_sn" if matched_agent else "xinnai_manual_assign",
        }
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def public_status(request):
    from core.throttles import PublicEndpointThrottle
    throttle = PublicEndpointThrottle()
    if not throttle.allow_request(request, None):
        return Response({"error": "too many requests, try later"}, status=429)

    work_order_no = (request.query_params.get("work_order_no") or "").strip()
    contact_phone = (request.query_params.get("contact_phone") or "").strip()
    device_sn = (request.query_params.get("device_sn") or "").strip()
    if not work_order_no and not contact_phone and not device_sn:
        return Response({"error": "missing params"}, status=400)
    tenant = getattr(request, "tenant", None)
    qs = WorkOrder.objects.all()
    if tenant:
        qs = qs.filter(tenant=tenant)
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
    # Align with Device.warranty_end_date logic (month roll + clamp day)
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
    """
    Public warranty query endpoint (no login).

    Query params:
      - device_sn (required)
      - ship_date / first_use_date (optional, yyyy-mm-dd)
      - warranty_months (optional)
    """
    from core.throttles import PublicEndpointThrottle

    throttle = PublicEndpointThrottle()
    if not throttle.allow_request(request, None):
        return Response({"error": "too many requests, try later"}, status=429)

    sn = (request.query_params.get("device_sn") or "").strip()
    if not sn:
        return Response({"error": "device_sn required"}, status=400)

    tenant = getattr(request, "tenant", None)
    qs = Device.objects.all()
    if tenant:
        qs = qs.filter(tenant=tenant)
    device = qs.filter(sn=sn).first()

    # optional overrides (used when device missing base date, or device not found)
    ship_date_raw = (request.query_params.get("ship_date") or "").strip()
    first_use_raw = (request.query_params.get("first_use_date") or "").strip()
    months_raw = (request.query_params.get("warranty_months") or "").strip()

    def parse_date(v: str):
        if not v:
            return None
        try:
            return dt.date.fromisoformat(v)
        except Exception:
            return None

    ship_date = parse_date(ship_date_raw)
    first_use_date = parse_date(first_use_raw)
    try:
        months_override = int(months_raw) if months_raw else None
    except Exception:
        months_override = None

    base_date = None
    base_source = None
    months = None
    model = ""

    if device:
        model = device.model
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
        hint = "系统未找到该SN的设备档案。可先提交报修/上传凭证，由售后补全档案后再查询。"
    elif not base_date:
        hint = "该设备档案缺少出库/首次使用日期，当前无法自动判定。请补充凭证或联系售后补全档案。"

    return Response(
        {
            "device_sn": sn,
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
