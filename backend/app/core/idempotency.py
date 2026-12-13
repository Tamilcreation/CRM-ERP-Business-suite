"""Database-backed transactional idempotency service and SQLAlchemy model."""

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    Uuid,
    delete,
    func,
    select,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import Base, JSONBType, TenantScopedMixin, UUIDPrimaryKeyMixin
from app.core.database import set_tenant_context
from app.core.exceptions import AppError, ConflictError


class IdempotencyKey(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Tenant-scoped idempotency record for replay-safe mutating endpoints."""

    __tablename__ = "idempotency_keys"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "scope",
            "key_hash",
            name="uq_idempotency_keys_tenant_scope_key",
        ),
        CheckConstraint("status IN ('in_progress', 'completed')", name="status_valid"),
        Index("ix_idempotency_keys_expires_at", "expires_at"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    actor_user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    scope: Mapped[str] = mapped_column(String(64), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="in_progress")
    response_status: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    response_body: Mapped[dict[str, Any] | None] = mapped_column(JSONBType, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


@dataclass(frozen=True, slots=True)
class IdempotencyReplayResult:
    """Stored response returned on an idempotent replay."""

    status_code: int
    body: dict[str, Any]


def compute_idempotency_key_hash(raw_key: str) -> str:
    """Hash a client-supplied Idempotency-Key deterministically with SHA-256."""
    return hashlib.sha256(raw_key.strip().encode("utf-8")).hexdigest()


def compute_request_hash(payload: Any) -> str:
    """Compute canonical SHA-256 digest of the request payload."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def begin_idempotency(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    scope: str,
    raw_key: str,
    payload: Any,
    ttl_hours: int = 24,
) -> tuple[UUID, IdempotencyReplayResult | None]:
    """Claim an idempotency key or return a stored replay / raise 409 / 422."""
    key_hash = compute_idempotency_key_hash(raw_key)
    request_hash = compute_request_hash(payload)
    expires_at = datetime.now(UTC) + timedelta(hours=ttl_hours)

    record = IdempotencyKey(
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        scope=scope,
        key_hash=key_hash,
        request_hash=request_hash,
        status="in_progress",
        expires_at=expires_at,
    )

    try:
        async with session.begin_nested():
            session.add(record)
            await session.flush()
        return record.id, None
    except IntegrityError:
        existing = (
            await session.execute(
                select(IdempotencyKey)
                .where(
                    IdempotencyKey.tenant_id == tenant_id,
                    IdempotencyKey.scope == scope,
                    IdempotencyKey.key_hash == key_hash,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if existing is None:
            raise ConflictError("Idempotency-Key conflict; please retry.") from None

        if existing.status == "in_progress":
            raise ConflictError(
                "A request with this Idempotency-Key is currently in progress."
            ) from None

        if existing.request_hash != request_hash:
            raise AppError(
                "Idempotency-Key was already used with a different request payload.",
                code="idempotency_payload_mismatch",
                status_code=422,
            ) from None

        return existing.id, IdempotencyReplayResult(
            status_code=int(existing.response_status or 200),
            body=dict(existing.response_body or {}),
        )


async def complete_idempotency(
    session: AsyncSession,
    *,
    idempotency_id: UUID,
    response_status: int,
    response_body: dict[str, Any],
) -> None:
    """Persist completed response for future idempotent replays in the same transaction."""
    row = (
        await session.execute(
            select(IdempotencyKey).where(IdempotencyKey.id == idempotency_id)
        )
    ).scalar_one()
    row.status = "completed"
    row.response_status = response_status
    row.response_body = response_body
    await session.flush()


async def cleanup_expired_idempotency_keys_for_tenant(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    now: datetime | None = None,
) -> int:
    """Delete expired idempotency keys for a single tenant under FORCE RLS."""
    from app.modules.audit.service import record_audit_event

    await set_tenant_context(session, tenant_id)
    cutoff = now or datetime.now(UTC)
    result = await session.execute(
        delete(IdempotencyKey).where(
            IdempotencyKey.tenant_id == tenant_id,
            IdempotencyKey.expires_at < cutoff,
        )
    )
    deleted = int(result.rowcount or 0)  # type: ignore[attr-defined]
    if deleted > 0:
        await record_audit_event(
            session,
            tenant_id=tenant_id,
            action="system.idempotency_keys.cleaned_up",
            resource_type="idempotency_key",
            resource_id=str(tenant_id),
            actor_user_id=None,
            actor_membership_id=None,
            request=None,
            metadata={"deleted_count": deleted, "cutoff_utc": cutoff.isoformat()},
        )
    return deleted
