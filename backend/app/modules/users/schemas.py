"""Pydantic v2 schemas for users, profiles, memberships, and invitations."""

from datetime import datetime
from uuid import UUID

from pydantic import EmailStr, Field

from app.common.schemas import BaseSchema
from app.modules.users.models import MembershipStatus


class UserProfileRead(BaseSchema):
    """Global user profile representation."""

    id: UUID
    user_id: UUID
    full_name: str
    display_name: str | None
    phone: str | None
    job_title: str | None
    avatar_url: str | None
    preferences: dict[str, object]


class UserProfileUpdate(BaseSchema):
    """Payload to update the authenticated user's global profile."""

    full_name: str | None = Field(default=None, min_length=2, max_length=160)
    display_name: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=32)
    job_title: str | None = Field(default=None, max_length=120)
    preferences: dict[str, object] | None = None


class UserRead(BaseSchema):
    """Safe user identity contract (never exposes password hashes)."""

    id: UUID
    email: EmailStr
    status: str
    is_email_verified: bool
    last_login_at: datetime | None
    created_at: datetime
    profile: UserProfileRead | None = None


class MembershipMemberRead(BaseSchema):
    """Organization membership combined with user identity and assigned roles."""

    id: UUID
    tenant_id: UUID
    user_id: UUID
    email: EmailStr
    full_name: str
    user_status: str
    status: str
    is_default: bool
    joined_at: datetime | None
    role_ids: list[UUID]
    role_names: list[str]


class MembershipUpdate(BaseSchema):
    """Payload to manage an organization membership status."""

    status: MembershipStatus


class InvitationCreate(BaseSchema):
    """Payload to invite an email address to join the active organization."""

    email: EmailStr
    role_id: UUID | None = None


class InvitationRead(BaseSchema):
    """Organization invitation record (never returns stored token_hash)."""

    id: UUID
    tenant_id: UUID
    email: EmailStr
    role_id: UUID | None
    status: str
    expires_at: datetime
    accepted_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class InvitationCreateResponse(InvitationRead):
    """Invitation creation response confirming email dispatch without exposing token."""

    delivery_status: str = "sent"


class InvitationAcceptRequest(BaseSchema):
    """Payload to accept an organization invitation token."""

    token: str = Field(min_length=16, max_length=256)
