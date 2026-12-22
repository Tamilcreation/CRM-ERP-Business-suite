"""Pydantic v2 schemas for organizations, settings, and branches."""

from datetime import date, datetime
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
    gst_registered: bool
    is_composition_scheme: bool
    gstin: str | None
    gst_state_code: str | None
    annual_turnover_over_5cr: bool
    einvoice_applicability: str
    tax_inclusive_pricing_default: bool
    invoice_rounding_mode: str
    allow_self_issue_invoice: bool
    default_invoice_series_prefix: str
    ar_control_account_id: UUID | None
    default_sales_revenue_account_id: UUID | None
    default_service_revenue_account_id: UUID | None
    sales_contra_account_id: UUID | None
    round_off_income_account_id: UUID | None
    round_off_expense_account_id: UUID | None
    inventory_gl_enabled: bool
    inventory_gl_cutover_date: date | None
    inventory_gl_cutover_at: datetime | None
    inventory_account_id: UUID | None
    inventory_in_transit_account_id: UUID | None
    inventory_adjustment_account_id: UUID | None
    grni_account_id: UUID | None
    ppv_account_id: UUID | None
    opening_balance_equity_account_id: UUID | None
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
    gst_registered: bool | None = None
    is_composition_scheme: bool | None = None
    gstin: str | None = Field(default=None, max_length=15)
    gst_state_code: str | None = Field(default=None, max_length=2)
    annual_turnover_over_5cr: bool | None = None
    einvoice_applicability: Literal["unknown", "applicable", "not_applicable"] | None = None
    tax_inclusive_pricing_default: bool | None = None
    invoice_rounding_mode: Literal["none", "rupee_nearest"] | None = None
    allow_self_issue_invoice: bool | None = None
    default_invoice_series_prefix: str | None = Field(
        default=None, min_length=1, max_length=4, pattern=r"^[A-Z0-9]{1,4}$"
    )
    ar_control_account_id: UUID | None = None
    default_sales_revenue_account_id: UUID | None = None
    default_service_revenue_account_id: UUID | None = None
    sales_contra_account_id: UUID | None = None
    round_off_income_account_id: UUID | None = None
    round_off_expense_account_id: UUID | None = None
    inventory_account_id: UUID | None = None
    inventory_in_transit_account_id: UUID | None = None
    inventory_adjustment_account_id: UUID | None = None
    grni_account_id: UUID | None = None
    ppv_account_id: UUID | None = None
    opening_balance_equity_account_id: UUID | None = None


class BranchCreate(BaseSchema):
    """Payload to create an organization branch."""

    code: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=2, max_length=160)
    is_headquarters: bool = False
    address: dict[str, object] = Field(default_factory=dict)
    gstin: str | None = Field(default=None, max_length=15)
    state_code: str | None = Field(default=None, max_length=2)
    billing_address: dict[str, object] | None = None


class BranchUpdate(BaseSchema):
    """Payload to update an existing organization branch."""

    name: str | None = Field(default=None, min_length=2, max_length=160)
    is_headquarters: bool | None = None
    is_active: bool | None = None
    address: dict[str, object] | None = None
    gstin: str | None = Field(default=None, max_length=15)
    state_code: str | None = Field(default=None, max_length=2)
    billing_address: dict[str, object] | None = None


class BranchRead(BaseSchema):
    """Serialized branch record."""

    id: UUID
    tenant_id: UUID
    code: str
    name: str
    is_headquarters: bool
    is_active: bool
    address: dict[str, object]
    gstin: str | None
    state_code: str | None
    billing_address: dict[str, object] | None
    created_at: datetime
    updated_at: datetime
