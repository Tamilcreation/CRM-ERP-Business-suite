"""Pydantic v2 request and response schemas for Sub-Phase 2A CRM."""

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import EmailStr, Field, field_validator
from pydantic_core import PydanticCustomError

from app.common.schemas import BaseSchema
from app.modules.crm.models import AccountStatus, LeadStatus

_ISO_4217_CURRENCIES = frozenset(
    {
        "AED", "AUD", "CAD", "CHF", "CNY", "EUR", "GBP", "HKD",
        "INR", "JPY", "MXN", "NOK", "NZD", "SAR", "SEK", "SGD",
        "USD", "ZAR",
    }
)


def _reject_explicit_null(value: Any) -> Any:
    """Reject JSON null on non-nullable PATCH fields while still permitting omission."""
    if value is None:
        raise PydanticCustomError("null_not_allowed", "Field cannot be null.")
    return value


def validate_iso_currency(value: str | None) -> str | None:
    """Validate and normalize ISO 4217 3-letter currency code."""
    if value is None:
        return None
    normalized = value.strip().upper()
    if normalized not in _ISO_4217_CURRENCIES:
        raise ValueError(f"Unsupported or invalid ISO 4217 currency code: {value!r}.")
    return normalized


class LeadSourceCreate(BaseSchema):
    name: str = Field(min_length=2, max_length=80)
    code: str = Field(min_length=2, max_length=40, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    is_active: bool = True


class LeadSourceUpdate(BaseSchema):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    is_active: bool | None = None


class LeadSourceRead(BaseSchema):
    id: UUID
    tenant_id: UUID
    name: str
    code: str
    is_active: bool
    created_at: datetime
    updated_at: datetime


class AccountCreate(BaseSchema):
    name: str = Field(min_length=2, max_length=160)
    industry: str | None = Field(default=None, max_length=80)
    website: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=40)
    billing_address: dict[str, Any] = Field(default_factory=dict)
    annual_revenue: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    branch_id: UUID | None = None
    owner_membership_id: UUID | None = None

    @field_validator("currency")
    @classmethod
    def _check_currency(cls, v: str | None) -> str | None:
        return validate_iso_currency(v)


class AccountUpdate(BaseSchema):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    industry: str | None = Field(default=None, max_length=80)
    website: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=40)
    billing_address: dict[str, Any] | None = None
    annual_revenue: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    status: AccountStatus | None = None
    branch_id: UUID | None = None

    @field_validator("name", "billing_address", "currency", "status", mode="before")
    @classmethod
    def _non_null_required(cls, v: Any) -> Any:
        return _reject_explicit_null(v)

    @field_validator("currency")
    @classmethod
    def _check_currency(cls, v: str | None) -> str | None:
        return validate_iso_currency(v)


class AccountRead(BaseSchema):
    id: UUID
    tenant_id: UUID
    owner_membership_id: UUID | None
    branch_id: UUID | None
    name: str
    industry: str | None
    website: str | None
    phone: str | None
    billing_address: dict[str, Any]
    annual_revenue: Decimal | None
    currency: str
    status: str
    created_at: datetime
    updated_at: datetime


class ContactCreate(BaseSchema):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    job_title: str | None = Field(default=None, max_length=120)
    account_id: UUID | None = None
    is_primary: bool = False
    owner_membership_id: UUID | None = None


class ContactUpdate(BaseSchema):
    first_name: str | None = Field(default=None, min_length=1, max_length=80)
    last_name: str | None = Field(default=None, min_length=1, max_length=80)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    job_title: str | None = Field(default=None, max_length=120)
    account_id: UUID | None = None
    is_primary: bool | None = None

    @field_validator("first_name", "last_name", "is_primary", mode="before")
    @classmethod
    def _non_null_required(cls, v: Any) -> Any:
        return _reject_explicit_null(v)


class ContactRead(BaseSchema):
    id: UUID
    tenant_id: UUID
    account_id: UUID | None
    owner_membership_id: UUID | None
    first_name: str
    last_name: str
    email: str | None
    phone: str | None
    job_title: str | None
    is_primary: bool
    created_at: datetime
    updated_at: datetime


class DuplicateWarningRead(BaseSchema):
    entity_type: Literal["lead", "contact", "account"]
    entity_id: UUID
    match_field: Literal["email", "phone", "company_name"]
    display_name: str


class LeadCreate(BaseSchema):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    company_name: str | None = Field(default=None, max_length=160)
    job_title: str | None = Field(default=None, max_length=120)
    source_id: UUID | None = None
    branch_id: UUID | None = None
    owner_membership_id: UUID | None = None
    estimated_value: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    allow_duplicate: bool = False

    @field_validator("currency")
    @classmethod
    def _check_currency(cls, v: str | None) -> str | None:
        return validate_iso_currency(v)


class LeadUpdate(BaseSchema):
    first_name: str | None = Field(default=None, min_length=1, max_length=80)
    last_name: str | None = Field(default=None, min_length=1, max_length=80)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    company_name: str | None = Field(default=None, max_length=160)
    job_title: str | None = Field(default=None, max_length=120)
    source_id: UUID | None = None
    branch_id: UUID | None = None
    status: LeadStatus | None = None
    estimated_value: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    disqualification_reason: str | None = Field(default=None, max_length=255)

    @field_validator("first_name", "last_name", "status", "currency", mode="before")
    @classmethod
    def _non_null_required(cls, v: Any) -> Any:
        return _reject_explicit_null(v)

    @field_validator("currency")
    @classmethod
    def _check_currency(cls, v: str | None) -> str | None:
        return validate_iso_currency(v)


class LeadRead(BaseSchema):
    id: UUID
    tenant_id: UUID
    source_id: UUID | None
    owner_membership_id: UUID | None
    branch_id: UUID | None
    first_name: str
    last_name: str
    email: str | None
    phone: str | None
    company_name: str | None
    job_title: str | None
    status: str
    estimated_value: Decimal | None
    currency: str
    disqualification_reason: str | None
    converted_at: datetime | None
    converted_by_membership_id: UUID | None
    converted_account_id: UUID | None
    converted_contact_id: UUID | None
    created_at: datetime
    updated_at: datetime
    duplicate_warnings: list[DuplicateWarningRead] = Field(default_factory=list)


class LeadConvertRequest(BaseSchema):
    existing_account_id: UUID | None = None
    account_name: str | None = Field(default=None, min_length=2, max_length=160)
    existing_contact_id: UUID | None = None
    contact_is_primary: bool = True


class LeadConvertResponse(BaseSchema):
    lead: LeadRead
    account: AccountRead
    contact: ContactRead
    created_account: bool
    created_contact: bool


class TagCreate(BaseSchema):
    name: str = Field(min_length=1, max_length=48)
    color: str = Field(default="slate", min_length=2, max_length=24)


class TagRead(BaseSchema):
    id: UUID
    tenant_id: UUID
    name: str
    color: str
    created_at: datetime


class TagAttachRequest(BaseSchema):
    entity_type: Literal["lead", "account", "contact"]
    entity_id: UUID
    tag_id: UUID


class BulkOwnershipReassignRequest(BaseSchema):
    entity_type: Literal["lead", "account", "contact"]
    entity_ids: list[UUID] = Field(min_length=1, max_length=200)
    target_owner_membership_id: UUID


class BulkOwnershipReassignResponse(BaseSchema):
    entity_type: str
    updated_count: int
    target_owner_membership_id: UUID


class CrmOwnerRead(BaseSchema):
    """Minimal active member reference for CRM owner filters and assignment."""

    id: UUID
    display_name: str
