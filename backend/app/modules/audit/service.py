"""Append-only audit logging service with sensitive-field redaction."""

from typing import Any
from uuid import UUID

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import request_id_ctx
from app.core.security import resolve_client_ip
from app.modules.audit.models import AuditLog

_SENSITIVE_METADATA_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "current_password",
        "new_password",
        "token",
        "access_token",
        "refresh_token",
        "invite_token",
        "token_hash",
        "csrf_token",
        "cookie",
        "secret",
        "jwt",
        "authorization",
    }
)


def sanitize_metadata(value: Any) -> Any:
    """Recursively redact sensitive keys from audit log metadata."""
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if key_str.lower() in _SENSITIVE_METADATA_KEYS:
                sanitized[key_str] = "[REDACTED]"
            else:
                sanitized[key_str] = sanitize_metadata(v)
        return sanitized
    if isinstance(value, list):
        return [sanitize_metadata(item) for item in value]
    return value


async def record_audit_event(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    action: str,
    resource_type: str,
    resource_id: str | UUID | None = None,
    actor_user_id: UUID | None = None,
    actor_membership_id: UUID | None = None,
    request: Request | None = None,
    metadata: dict[str, Any] | None = None,
) -> AuditLog:
    """Append an immutable audit log entry within the active tenant transaction."""
    ip_address: str | None = None
    user_agent: str | None = None
    if request is not None:
        resolved_ip = resolve_client_ip(request)
        ip_address = None if resolved_ip == "unknown" else resolved_ip
        raw_ua = request.headers.get("User-Agent")
        user_agent = raw_ua[:512] if raw_ua else None

    clean_meta = sanitize_metadata(metadata or {})
    entry = AuditLog(
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        actor_membership_id=actor_membership_id,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        request_id=request_id_ctx.get(),
        ip_address=ip_address,
        user_agent=user_agent,
        metadata_json=clean_meta if isinstance(clean_meta, dict) else {},
    )
    session.add(entry)
    await session.flush()
    return entry


async def list_audit_logs(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    limit: int = 50,
    offset: int = 0,
    action: str | None = None,
    resource_type: str | None = None,
    actor_user_id: UUID | None = None,
) -> tuple[list[AuditLog], int]:
    """Query tenant-scoped audit logs ordered newest-first."""
    filters = [AuditLog.tenant_id == tenant_id]
    if action:
        filters.append(AuditLog.action == action)
    if resource_type:
        filters.append(AuditLog.resource_type == resource_type)
    if actor_user_id:
        filters.append(AuditLog.actor_user_id == actor_user_id)

    total_stmt = select(func.count()).select_from(AuditLog).where(*filters)
    total = int((await session.execute(total_stmt)).scalar_one())

    items_stmt = (
        select(AuditLog)
        .where(*filters)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    items = list((await session.execute(items_stmt)).scalars().all())
    return items, total
