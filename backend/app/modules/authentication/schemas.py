"""Pydantic v2 schemas for authentication, sessions, and organization switching."""

from datetime import datetime
from uuid import UUID

from pydantic import EmailStr, Field

from app.common.schemas import BaseSchema
from app.modules.organizations.schemas import OrganizationSummary
from app.modules.users.schemas import UserRead


class RegisterRequest(BaseSchema):
    """Payload to register a new global user identity."""

    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    full_name: str = Field(min_length=2, max_length=160)


class LoginRequest(BaseSchema):
    """Payload for email/password authentication."""

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    organization_id: UUID | None = None


class SwitchOrganizationRequest(BaseSchema):
    """Payload to switch active organization context for the current session."""

    organization_id: UUID


class AuthSessionRead(BaseSchema):
    """Serialized session record (never exposes refresh token hashes)."""

    id: UUID
    user_id: UUID
    active_organization_id: UUID | None
    ip_address: str | None
    user_agent: str | None
    expires_at: datetime
    last_refreshed_at: datetime | None
    revoked_at: datetime | None
    revoke_reason: str | None
    created_at: datetime


class AuthContextResponse(BaseSchema):
    """Current authenticated principal, active organization, memberships, and permissions."""

    user: UserRead
    session_id: UUID
    active_organization: OrganizationSummary | None = None
    organizations: list[OrganizationSummary] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
