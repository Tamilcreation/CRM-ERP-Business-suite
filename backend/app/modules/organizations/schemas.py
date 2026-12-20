"""Pydantic v2 schemas for organizations, settings, and branches."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field

from app.common.schemas import BaseSchema
from app.modules.organizations.models import OrganizationStatus


class OrganizationCreate(BaseSchema):
    """Payload to provision a new tenant organization."""

    name: str = Field(min_length=2, max_length=160)
    slug: str = Field(min_length=2, max_length=100, pattern=r"^[a-z0-9][a-z0-9-]*$")
    industry: str | None = Field(default=None, max_length=80)
    default_currency: str = Field(default="USD", min_length=3, max_length=3)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)


class OrganizationUpdate(BaseSchema):
    """Payload to update active organization details or lifecycle status."""

    name: str | None = Field(default=None, min_length=2, max_length=160)
    industry: str | None = Field(default=None, max_length=80)
    status: OrganizationStatus | None = None


class OrganizationRead(BaseSchema):
    """Serialized organization representation."""

    id: UUID
    name: str
    slug: str
    status: str
    industry: str | None
    created_at: datetime
    updated_at: datetime


class OrganizationSummary(BaseSchema):
    """Organization summary paired with the caller's membership info."""

    id: UUID
    name: str
    slug: str
    status: str
    industry: str | None
    membership_id: UUID
    membership_status: str
    is_default: bool


class OrganizationSettingRead(BaseSchema):
    """Tenant configuration settings."""

    id: UUID
    tenant_id: UUID
    default_currency: str
    timezone: str
    locale: str
    date_format: str
    feature_flags: dict[str, object]
    security_settings: dict[str, object]
    allow_negative_stock: bool
    allow_self_approval_procurement: bool
    default_over_receipt_tolerance_pct: Decimal
    gl_functional_currency: str | None
    gl_initialized_at: datetime | None
    gl_posting_enabled: bool
    allow_self_posting_journal: bool
    fiscal_year_start_month: int
    accounting_basis: str
    updated_at: datetime


class OrganizationSettingUpdate(BaseSchema):
    """Payload to update tenant settings."""

    default_currency: str | None = Field(default=None, min_length=3, max_length=3)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    locale: str | None = Field(default=None, min_length=2, max_length=16)
    date_format: str | None = Field(default=None, min_length=4, max_length=32)
    feature_flags: dict[str, object] | None = None
    security_settings: dict[str, object] | None = None
    allow_negative_stock: bool | None = None
    allow_self_approval_procurement: bool | None = None
    default_over_receipt_tolerance_pct: Decimal | None = Field(
        default=None, ge=Decimal("0"), le=Decimal("100"), max_digits=5, decimal_places=2
    )
    allow_self_posting_journal: bool | None = None
    fiscal_year_start_month: int | None = Field(default=None, ge=1, le=12)
    accounting_basis: Literal["accrual"] | None = None


class BranchCreate(BaseSchema):
    """Payload to create an organization branch."""

    code: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=2, max_length=160)
    is_headquarters: bool = False
    address: dict[str, object] = Field(default_factory=dict)


class BranchUpdate(BaseSchema):
    """Payload to update an existing organization branch."""

    name: str | None = Field(default=None, min_length=2, max_length=160)
    is_headquarters: bool | None = None
    is_active: bool | None = None
    address: dict[str, object] | None = None


class BranchRead(BaseSchema):
    """Serialized branch record."""

    id: UUID
    tenant_id: UUID
    code: str
    name: str
    is_headquarters: bool
    is_active: bool
    address: dict[str, object]
    created_at: datetime
    updated_at: datetime
