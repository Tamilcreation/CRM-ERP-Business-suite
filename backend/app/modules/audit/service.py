"""Append-only audit logging service with sensitive-field redaction."""

import json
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
_SENSITIVE_METADATA_SUBSTRINGS = (
    "password",
    "secret",
    "token",
    "cookie",
    "authorization",
    "api_key",
    "apikey",
    "private_key",
    "credential",
    "jwt",
)
_MAX_METADATA_DEPTH = 6
_MAX_METADATA_ITEMS = 50
_MAX_METADATA_STRING_LEN = 512
_MAX_METADATA_BYTES = 16_384


def _is_sensitive_metadata_key(key: str) -> bool:
    lowered = key.lower()
    return lowered in _SENSITIVE_METADATA_KEYS or any(
        fragment in lowered for fragment in _SENSITIVE_METADATA_SUBSTRINGS
    )


def sanitize_metadata(value: Any, *, _depth: int = 0) -> Any:
    """Recursively redact sensitive keys and enforce depth, count, and length caps."""
    if _depth >= _MAX_METADATA_DEPTH:
        return "[TRUNCATED_DEPTH]"
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for idx, (k, v) in enumerate(value.items()):
            if idx >= _MAX_METADATA_ITEMS:
                sanitized["_truncated_items"] = len(value) - _MAX_METADATA_ITEMS
                break
            key_str = str(k)
            if _is_sensitive_metadata_key(key_str):
                sanitized[key_str] = "[REDACTED]"
            else:
                sanitized[key_str] = sanitize_metadata(v, _depth=_depth + 1)
        return sanitized
    if isinstance(value, list):
        items = [sanitize_metadata(item, _depth=_depth + 1) for item in value[:_MAX_METADATA_ITEMS]]
        if len(value) > _MAX_METADATA_ITEMS:
            items.append(f"[+{len(value) - _MAX_METADATA_ITEMS} more]")
        return items
    if isinstance(value, str) and len(value) > _MAX_METADATA_STRING_LEN:
        return f"{value[:_MAX_METADATA_STRING_LEN]}...[TRUNCATED]"
    return value


def _bounded_metadata_dict(metadata: dict[str, Any] | None) -> dict[str, Any]:
    clean_meta = sanitize_metadata(metadata or {})
    if not isinstance(clean_meta, dict):
        return {}
    encoded_bytes = len(json.dumps(clean_meta, default=str).encode("utf-8"))
    if encoded_bytes > _MAX_METADATA_BYTES:
        return {"_truncated": True, "original_bytes": encoded_bytes}
    return clean_meta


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

    clean_meta = _bounded_metadata_dict(metadata)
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
        metadata_json=clean_meta,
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
