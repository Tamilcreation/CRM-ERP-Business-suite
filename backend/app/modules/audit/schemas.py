"""Pydantic schemas for immutable tenant-scoped audit logs."""

from datetime import datetime
from uuid import UUID

from app.common.schemas import BaseSchema


class AuditLogRead(BaseSchema):
    """Serialized audit log record returned by tenant-scoped queries."""

    id: UUID
    tenant_id: UUID
    actor_user_id: UUID | None
    actor_membership_id: UUID | None
    action: str
    resource_type: str
    resource_id: str | None
    request_id: str | None
    ip_address: str | None
    user_agent: str | None
    metadata_json: dict[str, object]
    created_at: datetime
