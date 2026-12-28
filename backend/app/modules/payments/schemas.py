"""Pydantic v2 schemas for Phase 3D-3a Customer Receipts, Advances, and AR Allocations."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

PaymentMethodLiteral = Literal["cash", "bank_transfer", "upi", "card", "cheque"]
PaymentAccountKindLiteral = Literal["cash", "bank"]
PaymentStatusLiteral = Literal["draft", "submitted", "posted", "reversed", "cancelled"]
PaymentEventKindLiteral = Literal["post", "apply", "unapply", "reverse"]
AllocationKindLiteral = Literal["apply", "unapply"]


def _validate_money_str(value: str | Decimal, *, allow_zero: bool = False) -> Decimal:
    """Strictly parse finite decimal strings with max 2 fractional digits (rejects floats)."""
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError("Monetary values must be decimal strings, not floats or booleans.")
    raw = str(value).strip()
    if not raw:
        raise ValueError("Monetary value is required.")
    try:
        dec = Decimal(raw)
    except Exception as exc:
        raise ValueError(f"Invalid decimal amount: {raw}") from exc
    if not dec.is_finite():
        raise ValueError("Monetary value must be finite.")
    exp = dec.as_tuple().exponent
    if isinstance(exp, int) and exp < -2:
        raise ValueError("Monetary values support at most 2 decimal places.")
    if allow_zero:
        if dec < Decimal("0.00"):
            raise ValueError("Monetary value must be non-negative.")
    elif dec <= Decimal("0.00"):
        raise ValueError("Monetary value must be strictly positive.")
    if dec > Decimal("999999999999999.99"):
        raise ValueError("Monetary value exceeds NUMERIC(18,2) limit.")
    return dec.quantize(Decimal("0.01"))


class ReceiptsSettingsRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    receipts_enabled: bool
    receipts_activated_at: datetime | None
    receipts_default_advance_account_id: UUID | None
    receipts_allow_self_post: bool
    functional_currency: str | None
    supplier_payments_enabled: bool = False


class ReceiptsActivateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_advance_account_id: UUID | None = None
    allow_self_post: bool | None = None


class PaymentAccountCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gl_account_id: UUID
    account_kind: PaymentAccountKindLiteral
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=120)
    masked_label: str | None = Field(default=None, max_length=64)
    method_allowlist: list[PaymentMethodLiteral] = Field(min_length=1)
    effective_from: date
    effective_to: date | None = None


class PaymentAccountUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    masked_label: str | None = Field(default=None, max_length=64)
    method_allowlist: list[PaymentMethodLiteral] | None = None
    effective_to: date | None = None
    is_active: bool | None = None


class PaymentAccountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    gl_account_id: UUID
    account_kind: str
    code: str
    name: str
    masked_label: str | None
    currency: str
    method_allowlist: list[str]
    effective_from: date
    effective_to: date | None
    is_active: bool
    version: int
    created_at: datetime
    updated_at: datetime


class PaymentAccountListRead(BaseModel):
    items: list[PaymentAccountRead]
    total: int


class ReceiptAllocationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invoice_id: UUID
    amount: str
    expected_settlement_version: int | None = Field(default=None, ge=0)

    @field_validator("amount", mode="before")
    @classmethod
    def _check_amount(cls, v: object) -> str:
        if not isinstance(v, (str, Decimal)):
            raise ValueError("amount must be a decimal string.")
        return str(_validate_money_str(v))


class ReceiptCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    crm_account_id: UUID
    payment_account_id: UUID
    effective_date: date
    method: PaymentMethodLiteral
    gross_amount: str
    raw_reference: str | None = Field(default=None, max_length=120)
    canonical_transaction_id: str | None = Field(default=None, max_length=120)
    cash_voucher_no: str | None = Field(default=None, max_length=80)
    evidence_ref: str | None = Field(default=None, max_length=240)
    memo: str | None = Field(default=None, max_length=500)
    initial_allocations: list[ReceiptAllocationInput] = Field(default_factory=list)

    @field_validator("gross_amount", mode="before")
    @classmethod
    def _check_gross(cls, v: object) -> str:
        if not isinstance(v, (str, Decimal)):
            raise ValueError("gross_amount must be a decimal string.")
        return str(_validate_money_str(v))


class ReceiptUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    payment_account_id: UUID | None = None
    effective_date: date | None = None
    method: PaymentMethodLiteral | None = None
    gross_amount: str | None = None
    raw_reference: str | None = Field(default=None, max_length=120)
    canonical_transaction_id: str | None = Field(default=None, max_length=120)
    cash_voucher_no: str | None = Field(default=None, max_length=80)
    evidence_ref: str | None = Field(default=None, max_length=240)
    memo: str | None = Field(default=None, max_length=500)
    initial_allocations: list[ReceiptAllocationInput] | None = None

    @field_validator("gross_amount", mode="before")
    @classmethod
    def _check_gross(cls, v: object) -> str | None:
        if v is None:
            return None
        if not isinstance(v, (str, Decimal)):
            raise ValueError("gross_amount must be a decimal string.")
        return str(_validate_money_str(v))


class ReceiptVersionActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)


class ReceiptRejectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=500)


class ReceiptPostRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    confirm_unallocated_advance: bool = False
    closed_period_override_reason: str | None = Field(default=None, max_length=500)


class ReceiptAllocateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    effective_date: date
    allocations: list[ReceiptAllocationInput] = Field(min_length=1)
    reason: str | None = Field(default=None, max_length=500)
    closed_period_override_reason: str | None = Field(default=None, max_length=500)


class ReceiptUnapplyRequest(BaseModel):
    """Strictly full-only unapplication; forbids `amount` or `partial` fields (Section 12)."""

    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    effective_date: date
    reason: str = Field(min_length=3, max_length=500)
    expected_settlement_version: int | None = Field(default=None, ge=0)
    closed_period_override_reason: str | None = Field(default=None, max_length=500)


class ReceiptReverseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    effective_date: date
    reason: str = Field(min_length=3, max_length=500)
    closed_period_override_reason: str | None = Field(default=None, max_length=500)


class ReceiptEventRead(BaseModel):
    id: UUID
    event_kind: str
    batch_id: UUID
    batch_ordinal: int
    payment_sequence: int
    effective_date: date
    advance_delta: str
    journal_entry_id: UUID
    original_event_id: UUID | None
    reason: str | None
    actor_membership_id: UUID
    created_at: datetime


class ReceiptAllocationRead(BaseModel):
    id: UUID
    event_id: UUID
    payment_id: UUID
    allocation_kind: str
    invoice_id: UUID
    amount: str
    original_allocation_id: UUID | None
    is_unapplied: bool
    effective_date: date
    journal_entry_id: UUID
    created_at: datetime


class ReceiptRead(BaseModel):
    id: UUID
    direction: str
    payment_number: str | None
    fy_code: str | None
    crm_account_id: UUID
    payment_account_id: UUID
    advance_account_id: UUID
    currency: str
    gross_amount: str
    allocated_amount: str
    available_advance: str
    effective_date: date
    method: str
    raw_reference: str | None
    canonical_transaction_id: str | None
    cash_voucher_no: str | None
    evidence_ref: str | None
    memo: str | None
    status: str
    version: int
    posted_at: datetime | None
    reversed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ReceiptDetailRead(ReceiptRead):
    maker_membership_id: UUID
    last_editor_membership_id: UUID
    submitted_by_membership_id: UUID | None
    submitted_at: datetime | None
    rejection_reason: str | None
    posted_by_membership_id: UUID | None
    reversed_by_membership_id: UUID | None
    reversal_date: date | None
    reversal_reason: str | None
    bank_movement_id: UUID | None
    pending_initial_allocations: list[dict[str, str]]
    events: list[ReceiptEventRead]
    allocations: list[ReceiptAllocationRead]


class ReceiptListRead(BaseModel):
    items: list[ReceiptRead]
    total: int
    limit: int
    offset: int


class ArOpenItemRead(BaseModel):
    invoice_id: UUID
    invoice_number: str | None
    crm_account_id: UUID
    invoice_date: date
    due_date: date
    currency: str
    gross_total: str
    debit_notes_total: str
    credit_notes_total: str
    net_applied_receipts: str
    outstanding_amount: str
    settlement_version: int


class ArOpenItemListRead(BaseModel):
    as_of_date: date
    items: list[ArOpenItemRead]
    total: int


class CustomerOutstandingRead(BaseModel):
    crm_account_id: UUID
    as_of_date: date
    currency: str
    issued_invoices_total: str
    issued_debit_notes_total: str
    issued_credit_notes_total: str
    net_applied_receipts: str
    outstanding_receivable: str
    available_customer_advance: str


class CustomerAdvancesReconciliationRead(BaseModel):
    as_of_date: date
    currency: str
    advance_account_id: UUID
    advance_account_code: str
    gross_effective_receipts: str
    net_applied_allocations: str
    subledger_advance_balance: str
    gl_payments_module_posted: str
    gl_manual_or_other: str
    gl_advance_balance: str
    variance: str
    is_reconciled: bool


# --- Phase 3D-3b Supplier Payments, Advances & AP Allocations ---


class SupplierPaymentsSettingsRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    supplier_payments_enabled: bool
    supplier_payments_activated_at: datetime | None
    supplier_payments_default_advance_account_id: UUID | None
    supplier_payments_allow_self_post: bool
    functional_currency: str | None
    receipts_enabled: bool = False


class SupplierPaymentsActivateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_advance_account_id: UUID | None = None
    allow_self_post: bool | None = None


class SupplierPaymentAllocationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bill_id: UUID
    amount: str
    expected_settlement_version: int | None = Field(default=None, ge=0)

    @field_validator("amount", mode="before")
    @classmethod
    def _check_amount(cls, v: object) -> str:
        if not isinstance(v, (str, Decimal)):
            raise ValueError("amount must be a decimal string.")
        return str(_validate_money_str(v))


class SupplierPaymentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    supplier_id: UUID
    payment_account_id: UUID
    effective_date: date
    method: PaymentMethodLiteral
    gross_amount: str
    raw_reference: str | None = Field(default=None, max_length=120)
    canonical_transaction_id: str | None = Field(default=None, max_length=120)
    cash_voucher_no: str | None = Field(default=None, max_length=80)
    evidence_ref: str | None = Field(default=None, max_length=240)
    memo: str | None = Field(default=None, max_length=500)
    initial_allocations: list[SupplierPaymentAllocationInput] = Field(default_factory=list)

    @field_validator("gross_amount", mode="before")
    @classmethod
    def _check_gross(cls, v: object) -> str:
        if not isinstance(v, (str, Decimal)):
            raise ValueError("gross_amount must be a decimal string.")
        return str(_validate_money_str(v))


class SupplierPaymentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    payment_account_id: UUID | None = None
    effective_date: date | None = None
    method: PaymentMethodLiteral | None = None
    gross_amount: str | None = None
    raw_reference: str | None = Field(default=None, max_length=120)
    canonical_transaction_id: str | None = Field(default=None, max_length=120)
    cash_voucher_no: str | None = Field(default=None, max_length=80)
    evidence_ref: str | None = Field(default=None, max_length=240)
    memo: str | None = Field(default=None, max_length=500)
    initial_allocations: list[SupplierPaymentAllocationInput] | None = None

    @field_validator("gross_amount", mode="before")
    @classmethod
    def _check_gross(cls, v: object) -> str | None:
        if v is None:
            return None
        if not isinstance(v, (str, Decimal)):
            raise ValueError("gross_amount must be a decimal string.")
        return str(_validate_money_str(v))


class SupplierPaymentVersionActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)


class SupplierPaymentRejectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=500)


class SupplierPaymentPostRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    confirm_unallocated_advance: bool = False
    closed_period_override_reason: str | None = Field(default=None, max_length=500)


class SupplierPaymentAllocateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    effective_date: date
    allocations: list[SupplierPaymentAllocationInput] = Field(min_length=1)
    reason: str | None = Field(default=None, max_length=500)
    closed_period_override_reason: str | None = Field(default=None, max_length=500)


class SupplierPaymentUnapplyRequest(BaseModel):
    """Strictly full-only unapplication; forbids `amount` or `partial` fields."""

    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    effective_date: date
    reason: str = Field(min_length=3, max_length=500)
    expected_settlement_version: int | None = Field(default=None, ge=0)
    closed_period_override_reason: str | None = Field(default=None, max_length=500)


class SupplierPaymentReverseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    effective_date: date
    reason: str = Field(min_length=3, max_length=500)
    closed_period_override_reason: str | None = Field(default=None, max_length=500)


class SupplierPaymentEventRead(BaseModel):
    id: UUID
    event_kind: str
    batch_id: UUID
    batch_ordinal: int
    payment_sequence: int
    effective_date: date
    advance_delta: str
    journal_entry_id: UUID
    original_event_id: UUID | None
    reason: str | None
    actor_membership_id: UUID
    created_at: datetime


class SupplierPaymentAllocationRead(BaseModel):
    id: UUID
    event_id: UUID
    payment_id: UUID
    allocation_kind: str
    bill_id: UUID
    amount: str
    original_allocation_id: UUID | None
    is_unapplied: bool
    effective_date: date
    journal_entry_id: UUID
    created_at: datetime


class SupplierPaymentRead(BaseModel):
    id: UUID
    direction: str
    payment_number: str | None
    fy_code: str | None
    supplier_id: UUID
    payment_account_id: UUID
    advance_account_id: UUID
    currency: str
    gross_amount: str
    allocated_amount: str
    available_advance: str
    effective_date: date
    method: str
    raw_reference: str | None
    canonical_transaction_id: str | None
    cash_voucher_no: str | None
    evidence_ref: str | None
    memo: str | None
    status: str
    version: int
    posted_at: datetime | None
    reversed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class SupplierPaymentDetailRead(SupplierPaymentRead):
    maker_membership_id: UUID
    last_editor_membership_id: UUID
    submitted_by_membership_id: UUID | None
    submitted_at: datetime | None
    rejection_reason: str | None
    posted_by_membership_id: UUID | None
    reversed_by_membership_id: UUID | None
    reversal_date: date | None
    reversal_reason: str | None
    bank_movement_id: UUID | None
    pending_initial_allocations: list[dict[str, str]]
    events: list[SupplierPaymentEventRead]
    allocations: list[SupplierPaymentAllocationRead]


class SupplierPaymentListRead(BaseModel):
    items: list[SupplierPaymentRead]
    total: int
    limit: int
    offset: int


class ApOpenItemRead(BaseModel):
    bill_id: UUID
    bill_number: str | None
    supplier_id: UUID
    supplier_invoice_number: str
    posting_date: date
    due_date: date | None
    currency: str
    gross_total: str
    credit_notes_total: str
    debit_notes_total: str
    net_applied_payments: str
    outstanding_amount: str
    settlement_version: int


class ApOpenItemListRead(BaseModel):
    as_of_date: date
    items: list[ApOpenItemRead]
    total: int


class SupplierAdvancesReconciliationRead(BaseModel):
    as_of_date: date
    currency: str
    advance_account_id: UUID
    advance_account_code: str
    gross_effective_payments: str
    net_applied_allocations: str
    subledger_advance_balance: str
    gl_payments_module_posted: str
    gl_manual_or_other: str
    gl_advance_balance: str
    variance: str
    is_reconciled: bool
