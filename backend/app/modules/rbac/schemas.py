"""Pydantic v2 schemas for RBAC permissions, roles, and role assignments."""

from datetime import datetime
from uuid import UUID

from pydantic import Field

from app.common.schemas import BaseSchema


class PermissionRead(BaseSchema):
    """Canonical `<module>:<resource>:<action>` permission contract."""

    id: UUID
    code: str
    module: str
    resource: str
    action: str
    description: str


class RoleCreate(BaseSchema):
    """Request payload to create a custom tenant role."""

    name: str = Field(min_length=2, max_length=80)
    slug: str = Field(min_length=2, max_length=80, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    description: str | None = Field(default=None, max_length=255)
    permission_codes: list[str] = Field(default_factory=list)


class RoleUpdate(BaseSchema):
    """Request payload to update a tenant role and/or its permissions."""

    name: str | None = Field(default=None, min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=255)
    permission_codes: list[str] | None = None


class RoleRead(BaseSchema):
    """Serialized tenant role with its assigned permission codes."""

    id: UUID
    tenant_id: UUID
    name: str
    slug: str
    description: str | None
    is_system: bool
    permissions: list[str]
    created_at: datetime
    updated_at: datetime


class MembershipRolesUpdate(BaseSchema):
    """Request payload assigning explicit roles to an organization membership."""

    role_ids: list[UUID] = Field(default_factory=list)


class MembershipRolesRead(BaseSchema):
    """Assigned role summaries for a membership."""

    membership_id: UUID
    tenant_id: UUID
    role_ids: list[UUID]
    role_slugs: list[str]
    effective_permissions: list[str]
