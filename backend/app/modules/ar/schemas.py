"""Pydantic v2 schemas for Phase 3D-1 AR Invoicing, Tax/GST & Credit/Debit Notes."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from app.common.schemas import BaseSchema
from app.modules.ar.models import (
    InvoicePriceMode,
    NoteReasonCode,
    NoteType,
    TaxRegime,
)
from app.modules.ar.numbering_format import validate_series_prefix

QtyDecimal = Annotated[
    Decimal,
    Field(gt=Decimal("0"), le=Decimal("1000000.0000"), max_digits=18, decimal_places=4),
]
UnitPriceDecimal = Annotated[
    Decimal,
    Field(ge=Decimal("0"), le=Decimal("9999999.9999"), max_digits=18, decimal_places=4),
]
DiscountPctDecimal = Annotated[
    Decimal,
    Field(ge=Decimal("0"), le=Decimal("100.00"), max_digits=5, decimal_places=2),
]
RatePctDecimal = Annotated[
    Decimal,
    Field(ge=Decimal("0"), le=Decimal("100.000"), max_digits=6, decimal_places=3),
]
MoneyDecimal = Annotated[
    Decimal,
    Field(ge=Decimal("0"), le=Decimal("999999999999999.99"), max_digits=18, decimal_places=2),
]


# --- Tax Rates ---


class TaxRateCreate(BaseSchema):
    """Create a tenant-scoped tax or GST rate definition (A20)."""

    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=120)
    tax_regime: TaxRegime
    rate_pct: RatePctDecimal
    cgst_rate_pct: RatePctDecimal = Decimal("0.000")
    sgst_rate_pct: RatePctDecimal = Decimal("0.000")
    igst_rate_pct: RatePctDecimal = Decimal("0.000")
    output_cgst_account_id: UUID | None = None
    output_sgst_account_id: UUID | None = None
    output_igst_account_id: UUID | None = None
    input_cgst_account_id: UUID | None = None
    input_sgst_account_id: UUID | None = None
    input_igst_account_id: UUID | None = None
    effective_from: date
    effective_to: date | None = None
    is_reverse_charge_eligible: bool = False
    is_active: bool = True

    @field_validator("code")
    @classmethod
    def norm_code(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise ValueError("code cannot be blank.")
        return cleaned

    @field_validator("name")
    @classmethod
    def norm_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("name cannot be blank.")
        return cleaned

    @model_validator(mode="after")
    def validate_regime_and_rates(self) -> "TaxRateCreate":
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("effective_to must be >= effective_from.")
        if self.tax_regime == TaxRegime.GST:
            if self.cgst_rate_pct + self.sgst_rate_pct != self.rate_pct:
                raise ValueError("cgst_rate_pct + sgst_rate_pct must equal rate_pct for GST.")
            if self.igst_rate_pct != self.rate_pct:
                raise ValueError("igst_rate_pct must equal rate_pct for GST.")
        else:
            # A20: reject positive-rate generic/non-GST/exempt/nil-rated tax in 3D-1.
            if any(
                val != Decimal("0")
                for val in (
                    self.rate_pct,
                    self.cgst_rate_pct,
                    self.sgst_rate_pct,
                    self.igst_rate_pct,
                )
            ):
                raise ValueError(
                    f"tax_regime '{self.tax_regime.value}' must have 0% rate in Phase 3D-1."
                )
        return self


class TaxRateUpdate(BaseSchema):
    """Update a tax rate under optimistic concurrency (`expected_version`)."""

    expected_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    tax_regime: TaxRegime | None = None
    rate_pct: RatePctDecimal | None = None
    cgst_rate_pct: RatePctDecimal | None = None
    sgst_rate_pct: RatePctDecimal | None = None
    igst_rate_pct: RatePctDecimal | None = None
    output_cgst_account_id: UUID | None = None
    output_sgst_account_id: UUID | None = None
    output_igst_account_id: UUID | None = None
    input_cgst_account_id: UUID | None = None
    input_sgst_account_id: UUID | None = None
    input_igst_account_id: UUID | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    is_reverse_charge_eligible: bool | None = None
    is_active: bool | None = None


class TaxRateRead(BaseSchema):
    """Serialized tax/GST rate definition."""

    id: UUID
    code: str
    name: str
    tax_regime: str
    rate_pct: Decimal
    cgst_rate_pct: Decimal
    sgst_rate_pct: Decimal
    igst_rate_pct: Decimal
    output_cgst_account_id: UUID | None
    output_sgst_account_id: UUID | None
    output_igst_account_id: UUID | None
    input_cgst_account_id: UUID | None
    input_sgst_account_id: UUID | None
    input_igst_account_id: UUID | None
    effective_from: date
    effective_to: date | None
    is_reverse_charge_eligible: bool
    is_active: bool
    version: int
    created_at: datetime
    updated_at: datetime


class TaxRateListRead(BaseSchema):
    """Paginated tax rate list response."""

    items: list[TaxRateRead]
    total: int
    limit: int
    offset: int


# --- AR Invoices ---


class ArInvoiceLineInput(BaseSchema):
    """Input line for creating or replacing draft AR invoice lines."""

    sales_order_line_id: UUID | None = None
    product_id: UUID | None = None
    revenue_account_id: UUID | None = None
    tax_rate_id: UUID | None = None
    description: str = Field(min_length=1, max_length=255)
    product_type: Literal["good", "service"] = "good"
    hsn_sac_code: str | None = Field(default=None, max_length=8)
    unit_of_measure: str = Field(default="unit", min_length=1, max_length=32)
    quantity: QtyDecimal
    unit_price: UnitPriceDecimal
    discount_pct: DiscountPctDecimal = Decimal("0.00")

    @field_validator("description", "unit_of_measure")
    @classmethod
    def check_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned


class ArInvoiceCreate(BaseSchema):
    """Create a manual draft AR invoice (no invoice_number until /issue)."""

    crm_account_id: UUID
    contact_id: UUID | None = None
    branch_id: UUID | None = None
    invoice_date: date
    due_date: date
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    price_mode: InvoicePriceMode | None = None
    series_prefix: str | None = Field(default=None, min_length=1, max_length=4)
    reverse_charge: bool = False
    shipping_address: dict[str, object] | None = None
    place_of_supply_state_code: str | None = Field(default=None, min_length=2, max_length=2)
    place_of_supply_rule: str | None = Field(default=None, max_length=32)
    place_of_supply_override_reason: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=10000)
    lines: list[ArInvoiceLineInput] = Field(min_length=1, max_length=200)

    @field_validator("series_prefix")
    @classmethod
    def check_prefix(cls, value: str | None) -> str | None:
        return validate_series_prefix(value) if value is not None else None

    @model_validator(mode="after")
    def check_dates(self) -> "ArInvoiceCreate":
        if self.due_date < self.invoice_date:
            raise ValueError("due_date must be >= invoice_date.")
        return self


class ArInvoiceFromOrderLineRequest(BaseSchema):
    """Optional partial-billing line selection when creating an invoice draft from an SO."""

    sales_order_line_id: UUID
    quantity: QtyDecimal
    tax_rate_id: UUID | None = None
    revenue_account_id: UUID | None = None


class ArInvoiceFromOrderRequest(BaseSchema):
    """Create a draft AR invoice from a confirmed Sales Order (partial or full)."""

    branch_id: UUID | None = None
    invoice_date: date
    due_date: date
    price_mode: InvoicePriceMode | None = None
    series_prefix: str | None = Field(default=None, min_length=1, max_length=4)
    shipping_address: dict[str, object] | None = None
    place_of_supply_state_code: str | None = Field(default=None, min_length=2, max_length=2)
    place_of_supply_rule: str | None = Field(default=None, max_length=32)
    place_of_supply_override_reason: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=10000)
    lines: list[ArInvoiceFromOrderLineRequest] | None = Field(default=None, max_length=200)

    @field_validator("series_prefix")
    @classmethod
    def check_prefix(cls, value: str | None) -> str | None:
        return validate_series_prefix(value) if value is not None else None

    @model_validator(mode="after")
    def check_dates(self) -> "ArInvoiceFromOrderRequest":
        if self.due_date < self.invoice_date:
            raise ValueError("due_date must be >= invoice_date.")
        return self


class ArInvoiceUpdate(BaseSchema):
    """Update a draft AR invoice; `lines` replaces the full lines array (A13)."""

    expected_version: int = Field(ge=1)
    branch_id: UUID | None = None
    contact_id: UUID | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    price_mode: InvoicePriceMode | None = None
    series_prefix: str | None = Field(default=None, min_length=1, max_length=4)
    reverse_charge: bool | None = None
    shipping_address: dict[str, object] | None = None
    place_of_supply_state_code: str | None = Field(default=None, min_length=2, max_length=2)
    place_of_supply_rule: str | None = Field(default=None, max_length=32)
    place_of_supply_override_reason: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=10000)
    lines: list[ArInvoiceLineInput] | None = Field(default=None, min_length=1, max_length=200)

    @field_validator("series_prefix")
    @classmethod
    def check_prefix(cls, value: str | None) -> str | None:
        return validate_series_prefix(value) if value is not None else None


class ArIssueRequest(BaseSchema):
    """Issue a draft AR invoice or credit/debit note to GL."""

    expected_version: int = Field(ge=1)
    closed_period_override_reason: str | None = Field(default=None, max_length=255)


class ArVoidRequest(BaseSchema):
    """Void an issued AR invoice or note within its original fiscal period (A13, A16)."""

    expected_version: int = Field(ge=1)
    void_date: date
    reason: str = Field(min_length=1, max_length=255)
    closed_period_override_reason: str | None = Field(default=None, max_length=255)

    @field_validator("reason")
    @classmethod
    def check_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Void reason is required.")
        return cleaned


class ArInvoiceLineRead(BaseSchema):
    """Serialized AR invoice line."""

    id: UUID
    line_number: int
    sales_order_line_id: UUID | None
    product_id: UUID | None
    revenue_account_id: UUID
    tax_rate_id: UUID | None
    sku_snapshot: str | None
    description: str
    product_type_snapshot: str
    hsn_sac_code_snapshot: str | None
    unit_of_measure: str
    quantity: Decimal
    unit_price: Decimal
    discount_pct: Decimal
    line_gross: Decimal
    discount_amount: Decimal
    taxable_amount: Decimal
    tax_regime_snapshot: str
    tax_rate_pct_snapshot: Decimal
    cgst_rate_pct_snapshot: Decimal
    sgst_rate_pct_snapshot: Decimal
    igst_rate_pct_snapshot: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    tax_amount: Decimal
    line_total: Decimal


class ArInvoiceRead(BaseSchema):
    """Serialized AR invoice header summary."""

    id: UUID
    invoice_number: str | None
    series_prefix: str
    status: str
    crm_account_id: UUID
    customer_name_snapshot: str | None
    sales_order_id: UUID | None
    branch_id: UUID | None
    fiscal_year_id: UUID | None
    fiscal_period_id: UUID | None
    journal_entry_id: UUID | None
    reversal_journal_entry_id: UUID | None
    invoice_date: date
    due_date: date
    currency: str
    supply_type: str
    price_mode: str
    is_b2b: bool
    reverse_charge: bool
    place_of_supply_state_code: str | None
    place_of_supply_rule: str | None
    taxable_subtotal: Decimal
    discount_total: Decimal
    cgst_total: Decimal
    sgst_total: Decimal
    igst_total: Decimal
    tax_total: Decimal
    round_off_amount: Decimal
    grand_total: Decimal
    amount_paid: Decimal
    issued_at: datetime | None
    void_date: date | None
    voided_at: datetime | None
    void_reason: str | None
    version: int
    created_at: datetime
    updated_at: datetime


class ArInvoiceDetailRead(ArInvoiceRead):
    """Full AR invoice detail including snapshots and lines."""

    contact_id: UUID | None
    place_of_supply_override_reason: str | None
    supplier_legal_name_snapshot: str | None
    supplier_gstin_snapshot: str | None
    supplier_state_code_snapshot: str | None
    supplier_address_snapshot: dict[str, object] | None
    customer_gstin_snapshot: str | None
    customer_tax_reg_type_snapshot: str | None
    customer_state_code_snapshot: str | None
    billing_address_snapshot: dict[str, object] | None
    shipping_address_snapshot: dict[str, object] | None
    einvoice_irn: str | None
    einvoice_ack_no: str | None
    einvoice_ack_at: datetime | None
    einvoice_status: str | None
    eway_bill_number: str | None
    creator_membership_id: UUID
    issued_by_membership_id: UUID | None
    voided_by_membership_id: UUID | None
    closed_period_override_reason: str | None
    notes: str | None
    lines: list[ArInvoiceLineRead]


class ArInvoiceListRead(BaseSchema):
    """Paginated AR invoice list response."""

    items: list[ArInvoiceRead]
    total: int
    limit: int
    offset: int


# --- AR Credit / Debit Notes ---


class ArNoteLineInput(BaseSchema):
    """Input line for an AR credit/debit note referencing `original_invoice_line_id` (A15)."""

    original_invoice_line_id: UUID
    quantity: QtyDecimal
    unit_price: UnitPriceDecimal | None = None
    description: str | None = Field(default=None, max_length=255)


class ArNoteCreate(BaseSchema):
    """Create a draft AR credit or debit note linked to an issued invoice."""

    note_type: NoteType
    original_invoice_id: UUID
    note_date: date
    series_prefix: str | None = Field(default=None, min_length=1, max_length=4)
    reason_code: NoteReasonCode
    reason_text: str = Field(min_length=1, max_length=255)
    notes: str | None = Field(default=None, max_length=10000)
    lines: list[ArNoteLineInput] = Field(min_length=1, max_length=200)

    @field_validator("reason_text")
    @classmethod
    def check_reason_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("reason_text cannot be blank.")
        return cleaned

    @field_validator("series_prefix")
    @classmethod
    def check_prefix(cls, value: str | None) -> str | None:
        return validate_series_prefix(value) if value is not None else None


class ArNoteUpdate(BaseSchema):
    """Update a draft AR credit/debit note; `lines` replaces the full lines array."""

    expected_version: int = Field(ge=1)
    note_date: date | None = None
    series_prefix: str | None = Field(default=None, min_length=1, max_length=4)
    reason_code: NoteReasonCode | None = None
    reason_text: str | None = Field(default=None, min_length=1, max_length=255)
    notes: str | None = Field(default=None, max_length=10000)
    lines: list[ArNoteLineInput] | None = Field(default=None, min_length=1, max_length=200)

    @field_validator("series_prefix")
    @classmethod
    def check_prefix(cls, value: str | None) -> str | None:
        return validate_series_prefix(value) if value is not None else None


class ArNoteLineRead(BaseSchema):
    """Serialized AR credit/debit note line."""

    id: UUID
    line_number: int
    original_invoice_line_id: UUID
    revenue_account_id: UUID
    tax_rate_id: UUID | None
    description: str
    hsn_sac_code_snapshot: str | None
    quantity: Decimal
    unit_price: Decimal
    taxable_amount: Decimal
    tax_regime_snapshot: str
    tax_rate_pct_snapshot: Decimal
    cgst_rate_pct_snapshot: Decimal
    sgst_rate_pct_snapshot: Decimal
    igst_rate_pct_snapshot: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    tax_amount: Decimal
    line_total: Decimal


class ArNoteRead(BaseSchema):
    """Serialized AR credit/debit note header summary."""

    id: UUID
    note_type: str
    note_number: str | None
    series_prefix: str
    original_invoice_id: UUID
    original_invoice_number_snapshot: str
    original_invoice_date_snapshot: date
    crm_account_id: UUID
    fiscal_year_id: UUID | None
    fiscal_period_id: UUID | None
    journal_entry_id: UUID | None
    reversal_journal_entry_id: UUID | None
    status: str
    note_date: date
    currency: str
    supply_type: str
    place_of_supply_rule: str | None
    place_of_supply_state_code: str | None
    reason_code: str
    reason_text: str
    sec_34_time_limit_exceeded: bool
    taxable_subtotal: Decimal
    cgst_total: Decimal
    sgst_total: Decimal
    igst_total: Decimal
    tax_total: Decimal
    round_off_amount: Decimal
    grand_total: Decimal
    issued_at: datetime | None
    void_date: date | None
    voided_at: datetime | None
    void_reason: str | None
    version: int
    created_at: datetime
    updated_at: datetime


class ArNoteDetailRead(ArNoteRead):
    """Full AR credit/debit note detail including lines."""

    creator_membership_id: UUID
    issued_by_membership_id: UUID | None
    voided_by_membership_id: UUID | None
    closed_period_override_reason: str | None
    notes: str | None
    lines: list[ArNoteLineRead]


class ArNoteListRead(BaseSchema):
    """Paginated AR credit/debit note list response."""

    items: list[ArNoteRead]
    total: int
    limit: int
    offset: int


# --- AR Subledger-to-GL Reconciliation (A3, A22) ---


class ArControlReconciliationRead(BaseSchema):
    """Live AR control account tie-out using effective accounting dates."""

    as_of_date: date
    currency: str
    ar_control_account_id: UUID
    ar_control_account_code: str
    ar_control_account_name: str
    issued_invoices_total: Decimal
    issued_debit_notes_total: Decimal
    issued_credit_notes_total: Decimal
    subledger_balance: Decimal
    net_applied_receipts: Decimal = Decimal("0.00")
    gl_control_balance: Decimal
    ar_module_posted: Decimal
    payments_module_posted: Decimal = Decimal("0.00")
    manual_or_other: Decimal
    variance: Decimal
    is_reconciled: bool
