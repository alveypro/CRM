from typing import Any, Optional
import json

from .models import AuditLog, Tenant

_DEFAULT_TENANT_ID: Optional[int] = None


def _resolve_tenant_id(tenant: Optional[Any]) -> Optional[int]:
    global _DEFAULT_TENANT_ID
    if tenant is None:
        if _DEFAULT_TENANT_ID is None:
            _DEFAULT_TENANT_ID = Tenant.objects.filter(slug="default").values_list("id", flat=True).first()
        return _DEFAULT_TENANT_ID
    if isinstance(tenant, int):
        return tenant
    return getattr(tenant, "id", None)


def write_audit_log(
    *,
    actor: str,
    action: str,
    target_type: str,
    target_id: Any,
    detail: Optional[str] = None,
    before: Optional[dict] = None,
    after: Optional[dict] = None,
    tenant: Optional[Any] = None,
) -> None:
    tenant_id = _resolve_tenant_id(tenant)
    AuditLog.objects.create(
        tenant_id=tenant_id,
        actor=actor or "system",
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        detail=detail or "",
        before=json.dumps(before or {}, ensure_ascii=False, default=str),
        after=json.dumps(after or {}, ensure_ascii=False, default=str),
    )
