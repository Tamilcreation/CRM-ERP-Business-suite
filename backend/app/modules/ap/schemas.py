"""Pydantic v2 schemas for Sub-Phase 3D-2b AP Bills, 3-Way Match, Notes & Reconciliations."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field

from app.common.schemas import BaseSchema
from app.modules.ap.models import (
    ApBillKind,
    ApBillStatus,
    ApMatchStatus,
    ApNoteReasonCode,
    ApNoteStatus,
    ApNoteType,
    ApStandaloneClassification,
    ItcEligibility,
)


class ApBillLineInput(BaseSchema):
    po_line_id: UUID | None = None
    grn_line_id: UUID | None = None
    debit_account_id: UUID | None = None
    tax_rate_id: UUID | None = None
    description: str = Field(min_length=1, max_length=240)
    hsn_sac_code: str | None = Field(default=None, max_length=8)
    quantity: Decimal = Field(
        gt=Decimal("0"), le=Decimal("1000000"), max_digits=18, decimal_places=4
    )
    unit_price: Decimal = Field(
        ge=Decimal("0"), le=Decimal("9999999.9999"), max_digits=18, decimal_places=4
    )
    discount_pct: Decimal = Field(
        default=Decimal("0.00"),
        ge=Decimal("0"),
        le=Decimal("100"),
        max_digits=5,
        decimal_places=2,
    )
    itc_eligibility: ItcEligibility = ItcEligibility.NOT_APPLICABLE


class ApBillCreate(BaseSchema):
    bill_kind: ApBillKind
    standalone_classification: ApStandaloneClassification | None = None
    standalone_justification: str | None = Field(default=None, max_length=500)
    supplier_id: UUID
    purchase_order_id: UUID | None = None
    branch_id: UUID | None = None
    supplier_invoice_number: str = Field(min_length=1, max_length=64)
    supplier_invoice_date: date
    posting_date: date
    due_date: date
    price_mode: Literal["exclusive", "inclusive"] = "exclusive"
    reverse_charge: bool = False
    place_of_supply_state_code: str | None = Field(default=None, max_length=2)
    place_of_supply_override_reason: str | None = Field(default=None, max_length=250)
    notes: str | None = Field(default=None, max_length=1000)
    lines: list[ApBillLineInput] = Field(min_length=1, max_length=200)


class ApBillUpdate(BaseSchema):
    expected_version: int = Field(ge=1)
    supplier_invoice_number: str | None = Field(default=None, min_length=1, max_length=64)
    supplier_invoice_date: date | None = None
    posting_date: date | None = None
    due_date: date | None = None
    price_mode: Literal["exclusive", "inclusive"] | None = None
    reverse_charge: bool | None = None
    standalone_classification: ApStandaloneClassification | None = None
    standalone_justification: str | None = Field(default=None, max_length=500)
    place_of_supply_state_code: str | None = Field(default=None, max_length=2)
    place_of_supply_override_reason: str | None = Field(default=None, max_length=250)
    notes: str | None = Field(default=None, max_length=1000)
    lines: list[ApBillLineInput] | None = Field(default=None, min_length=1, max_length=200)


class ApBillFromGrnRequest(BaseSchema):
    supplier_invoice_number: str = Field(min_length=1, max_length=64)
    supplier_invoice_date: date
    posting_date: date
    due_date: date
    price_mode: Literal["exclusive", "inclusive"] = "exclusive"
    notes: str | None = Field(default=None, max_length=1000)


class ApMatchOverrideRequest(BaseSchema):
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=500)


class ApPostRequest(BaseSchema):
    expected_version: int = Field(ge=1)
    closed_period_override_reason: str | None = Field(default=None, max_length=500)


class ApVoidRequest(BaseSchema):
    expected_version: int = Field(ge=1)
    void_date: date
    reason: str = Field(min_length=3, max_length=500)
    closed_period_override_reason: str | None = Field(default=None, max_length=500)


class ApBillLineRead(BaseSchema):
    id: UUID
    bill_id: UUID
    line_number: int
    po_line_id: UUID | None
    grn_line_id: UUID | None
    product_id: UUID | None
    debit_account_id: UUID
    tax_rate_id: UUID | None
    description: str
    hsn_sac_code_snapshot: str | None
    quantity: Decimal
    unit_price: Decimal
    discount_pct: Decimal
    line_gross: Decimal
    discount_amount: Decimal
    taxable_amount: Decimal
    effective_unit_price: Decimal
    expected_unit_cost: Decimal | None
    grni_source: str | None
    grni_amount: Decimal
    ppv_amount: Decimal
    itc_eligibility: str
    cgst_rate_pct_snapshot: Decimal
    sgst_rate_pct_snapshot: Decimal
    igst_rate_pct_snapshot: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    tax_amount: Decimal
    line_total: Decimal


class ApBillRead(BaseSchema):
    id: UUID
    bill_number: str | None
    series_prefix: str
    bill_kind: ApBillKind
    standalone_classification: str | None
    standalone_justification: str | None
    supplier_invoice_number: str
    normalized_supplier_invoice_number: str
    supplier_invoice_date: date
    supplier_invoice_fy_code: str
    posting_date: date
    due_date: date
    supplier_id: UUID
    supplier_name_snapshot: str
    purchase_order_id: UUID | None
    branch_id: UUID | None
    fiscal_year_id: UUID | None
    fiscal_period_id: UUID | None
    journal_entry_id: UUID | None
    reversal_journal_entry_id: UUID | None
    status: ApBillStatus
    match_status: ApMatchStatus
    match_override_reason: str | None
    currency: str
    supply_type: str
    price_mode: str
    reverse_charge: bool
    place_of_supply_state_code: str | None
    taxable_subtotal: Decimal
    discount_total: Decimal
    cgst_total: Decimal
    sgst_total: Decimal
    igst_total: Decimal
    tax_total: Decimal
    eligible_itc_total: Decimal
    ineligible_itc_total: Decimal
    ppv_total: Decimal
    round_off_amount: Decimal
    grand_total: Decimal
    amount_paid: Decimal
    posted_at: datetime | None
    void_date: date | None
    voided_at: datetime | None
    void_reason: str | None
    version: int
    created_at: datetime
    updated_at: datetime


class ApBillDetailRead(ApBillRead):
    creator_membership_id: UUID
    posted_by_membership_id: UUID | None
    voided_by_membership_id: UUID | None
    match_override_by_membership_id: UUID | None
    match_override_at: datetime | None
    notes: str | None
    lines: list[ApBillLineRead]


class ApBillListRead(BaseSchema):
    items: list[ApBillRead]
    total: int
    limit: int
    offset: int


class ApNoteLineInput(BaseSchema):
    original_bill_line_id: UUID
    grn_reversal_line_id: UUID | None = None
    is_quantity_settlement: bool = False
    offset_account_id: UUID | None = None
    tax_rate_id: UUID | None = None
    description: str = Field(min_length=1, max_length=240)
    hsn_sac_code: str | None = Field(default=None, max_length=8)
    quantity: Decimal = Field(
        gt=Decimal("0"), le=Decimal("1000000"), max_digits=18, decimal_places=4
    )
    unit_price: Decimal = Field(
        ge=Decimal("0"), le=Decimal("9999999.9999"), max_digits=18, decimal_places=4
    )
    itc_eligibility: ItcEligibility = ItcEligibility.NOT_APPLICABLE


class ApNoteCreate(BaseSchema):
    note_type: ApNoteType
    original_bill_id: UUID
    supplier_note_number: str = Field(min_length=1, max_length=64)
    supplier_note_date: date
    posting_date: date
    reason_code: ApNoteReasonCode
    reason_text: str | None = Field(default=None, max_length=500)
    reverse_charge: bool = False
    notes: str | None = Field(default=None, max_length=1000)
    lines: list[ApNoteLineInput] = Field(min_length=1, max_length=200)


class ApNoteUpdate(BaseSchema):
    expected_version: int = Field(ge=1)
    supplier_note_number: str | None = Field(default=None, min_length=1, max_length=64)
    supplier_note_date: date | None = None
    posting_date: date | None = None
    reason_code: ApNoteReasonCode | None = None
    reason_text: str | None = Field(default=None, max_length=500)
    reverse_charge: bool | None = None
    notes: str | None = Field(default=None, max_length=1000)
    lines: list[ApNoteLineInput] | None = Field(default=None, min_length=1, max_length=200)


class ApNoteLineRead(BaseSchema):
    id: UUID
    note_id: UUID
    line_number: int
    original_bill_line_id: UUID
    grn_reversal_line_id: UUID | None
    is_quantity_settlement: bool
    offset_account_id: UUID
    tax_rate_id: UUID | None
    description: str
    hsn_sac_code_snapshot: str | None
    quantity: Decimal
    unit_price: Decimal
    taxable_amount: Decimal
    grni_amount: Decimal
    ppv_amount: Decimal
    itc_eligibility: str
    cgst_rate_pct_snapshot: Decimal
    sgst_rate_pct_snapshot: Decimal
    igst_rate_pct_snapshot: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    tax_amount: Decimal
    line_total: Decimal


class ApNoteRead(BaseSchema):
    id: UUID
    note_number: str | None
    series_prefix: str
    note_type: ApNoteType
    original_bill_id: UUID
    supplier_id: UUID
    supplier_note_number: str
    normalized_supplier_note_number: str
    supplier_note_date: date
    supplier_note_fy_code: str
    posting_date: date
    fiscal_year_id: UUID | None
    fiscal_period_id: UUID | None
    journal_entry_id: UUID | None
    reversal_journal_entry_id: UUID | None
    status: ApNoteStatus
    reason_code: str
    reason_text: str | None
    restores_qty: bool
    currency: str
    supply_type: str
    taxable_subtotal: Decimal
    cgst_total: Decimal
    sgst_total: Decimal
    igst_total: Decimal
    tax_total: Decimal
    eligible_itc_total: Decimal
    ineligible_itc_total: Decimal
    ppv_total: Decimal
    round_off_amount: Decimal
    grand_total: Decimal
    posted_at: datetime | None
    void_date: date | None
    voided_at: datetime | None
    void_reason: str | None
    version: int
    created_at: datetime
    updated_at: datetime


class ApNoteDetailRead(ApNoteRead):
    creator_membership_id: UUID
    posted_by_membership_id: UUID | None
    voided_by_membership_id: UUID | None
    notes: str | None
    lines: list[ApNoteLineRead]


class ApNoteListRead(BaseSchema):
    items: list[ApNoteRead]
    total: int
    limit: int
    offset: int


class ApControlReconciliationRead(BaseSchema):
    """Historical AP control tie-out (B1: bills + credit_notes - debit_notes; #12)."""

    as_of_date: date
    currency: str
    ap_account_id: UUID
    ap_account_code: str
    bills_total: Decimal
    credit_notes_total: Decimal
    debit_notes_total: Decimal
    net_applied_payments: Decimal = Decimal("0.00")
    subledger_balance: Decimal
    gl_ap_module_posted: Decimal
    gl_payments_module_posted: Decimal = Decimal("0.00")
    gl_manual_or_other: Decimal
    gl_control_balance: Decimal
    variance: Decimal
    is_reconciled: bool


class GrniControlReconciliationRead(BaseSchema):
    """Historical GRNI (2150) tie-out with opening, post-cutover, returns & residuals."""

    as_of_date: date
    currency: str
    grni_account_id: UUID
    grni_account_code: str
    opening_seeded_grni: Decimal
    post_cutover_grn_credits: Decimal
    unbilled_rts_debits: Decimal
    billed_rts_pending_debits: Decimal
    posted_bill_grni_debits: Decimal
    posted_return_note_credits: Decimal
    subledger_grni_balance: Decimal
    gl_procurement_ap_posted: Decimal
    gl_manual_or_other: Decimal
    gl_grni_balance: Decimal
    variance: Decimal
    unexplained_residuals: list[str]
    is_reconciled: bool


class SupplierOutstandingRead(BaseSchema):
    """Buyer-perspective supplier outstanding balance (`amount_paid=0.00` until 3D-3)."""

    supplier_id: UUID
    as_of_date: date
    currency: str
    posted_bills_total: Decimal
    posted_credit_notes_total: Decimal
    posted_debit_notes_total: Decimal
    amount_paid: Decimal
    outstanding_balance: Decimal
    available_supplier_advance: Decimal = Decimal("0.00")


class ApBillLineMatchDetailRead(BaseSchema):
    """Per-line 3-way match comparison separating stored snapshots from live pool availability."""

    bill_line_id: UUID
    line_number: int
    description: str
    po_line_id: UUID | None
    grn_line_id: UUID | None
    # Stored document line values (immutable snapshot for posted/void bills)
    current_bill_qty: Decimal
    bill_unit_price: Decimal
    bill_discount_pct: Decimal
    bill_effective_unit_price: Decimal
    stored_expected_unit_cost: Decimal | None
    stored_grni_source: str | None
    stored_grni_amount: Decimal
    stored_ppv_amount: Decimal
    # Live PO / GRN / GRNI pool availability (never mutates stored accounting snapshots)
    availability_status: Literal[
        "available", "not_applicable", "historical_mismatch", "unavailable"
    ]
    availability_message: str | None = None
    po_qty: Decimal | None = None
    po_effective_unit_cost: Decimal | None = None
    grn_id: UUID | None = None
    grn_number: str | None = None
    grn_qty_received: Decimal | None = None
    grn_returned_qty: Decimal | None = None
    grni_pool_kind: Literal["post_cutover", "opening_seeded", "legacy_unposted"] | None = None
    grni_credit_amount: Decimal | None = None
    # Excludes the current bill itself (counts only other POSTED bills).
    previously_billed_qty: Decimal | None = None
    current_draft_qty: Decimal | None = None
    remaining_billable_qty: Decimal | None = None
    pending_credit_qty: Decimal | None = None
    over_billed_qty: Decimal | None = None
    price_variance_per_unit: Decimal | None = None
    price_variance_pct: Decimal | None = None
    price_within_tolerance: bool | None = None
    qty_within_limit: bool | None = None


class ApBillMatchDetailsRead(BaseSchema):
    """Dedicated read-only 3-way match detail response (`GET /bills/{bill_id}/match-details`)."""

    bill_id: UUID
    bill_number: str | None
    bill_kind: ApBillKind
    bill_status: ApBillStatus
    purchase_order_id: UUID | None
    po_number: str | None = None
    currency: str
    match_status: ApMatchStatus
    match_override_reason: str | None
    match_override_by_membership_id: UUID | None
    match_override_at: datetime | None
    price_tolerance_pct: Decimal
    lines: list[ApBillLineMatchDetailRead]
