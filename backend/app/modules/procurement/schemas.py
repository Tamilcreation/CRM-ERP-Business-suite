"""Pydantic v2 schemas for Sub-Phase 3B Procurement."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from app.common.schemas import BaseSchema
from app.modules.crm.schemas import _reject_explicit_null, validate_iso_currency
from pydantic import AfterValidator, ConfigDict, Field, field_validator


class ProcurementRequestSchema(BaseSchema):
    """Base schema for 3B Procurement API request bodies rejecting unknown fields."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True, extra="forbid")


ProcQuantityDecimal = Annotated[
    Decimal,
    Field(gt=Decimal("0"), le=Decimal("1000000.0000"), max_digits=18, decimal_places=4),
]
ProcNonNegativeQtyDecimal = Annotated[
    Decimal,
    Field(ge=Decimal("0"), le=Decimal("10000000.0000"), max_digits=18, decimal_places=4),
]
ProcUnitCostDecimal = Annotated[
    Decimal,
    Field(ge=Decimal("0"), le=Decimal("9999999.9999"), max_digits=18, decimal_places=4),
]
ProcPercentDecimal = Annotated[
    Decimal,
    Field(ge=Decimal("0"), le=Decimal("100.00"), max_digits=5, decimal_places=2),
]
ProcMoneyDecimal = Annotated[
    Decimal,
    Field(ge=Decimal("0"), le=Decimal("9999999999999999.99"), max_digits=18, decimal_places=2),
]


def _normalize_optional_country(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip().upper()
    if not cleaned:
        return None
    if len(cleaned) != 2 or not cleaned.isalpha():
        raise ValueError("Country code must be a 2-letter ISO code.")
    return cleaned


def _strip_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


# --- Suppliers ---


class SupplierCreate(ProcurementRequestSchema):
    """Create a tenant-wide supplier master record."""

    code: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=160)
    legal_name: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=40)
    website: str | None = Field(default=None, max_length=255)
    contact_name: str | None = Field(default=None, max_length=120)
    contact_email: str | None = Field(default=None, max_length=320)
    contact_phone: str | None = Field(default=None, max_length=40)
    address: dict[str, object] | None = None
    payment_terms_days: int = Field(default=30, ge=0, le=365)
    payment_terms_label: str | None = Field(default=None, max_length=64)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    tax_id: str | None = Field(default=None, max_length=64)
    tax_registration_type: str | None = Field(default=None, max_length=32)
    country_code: str | None = Field(default=None, min_length=2, max_length=2)
    state_code: str | None = Field(default=None, max_length=16)
    notes: str | None = Field(default=None, max_length=10000)
    is_active: bool = True

    @field_validator("code")
    @classmethod
    def check_code(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise ValueError("Supplier code cannot be blank.")
        return cleaned

    @field_validator("name")
    @classmethod
    def check_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Supplier name cannot be blank.")
        return cleaned

    @field_validator("currency")
    @classmethod
    def check_currency(cls, value: str | None) -> str | None:
        return validate_iso_currency(value)

    @field_validator("country_code")
    @classmethod
    def check_country(cls, value: str | None) -> str | None:
        return _normalize_optional_country(value)


class SupplierUpdate(ProcurementRequestSchema):
    """Update supplier fields with optimistic locking."""

    expected_version: int = Field(ge=1)
    code: Annotated[str | None, AfterValidator(_reject_explicit_null)] = Field(
        default=None, min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_-]+$"
    )
    name: Annotated[str | None, AfterValidator(_reject_explicit_null)] = Field(
        default=None, min_length=1, max_length=160
    )
    legal_name: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=40)
    website: str | None = Field(default=None, max_length=255)
    contact_name: str | None = Field(default=None, max_length=120)
    contact_email: str | None = Field(default=None, max_length=320)
    contact_phone: str | None = Field(default=None, max_length=40)
    address: dict[str, object] | None = None
    payment_terms_days: Annotated[int | None, AfterValidator(_reject_explicit_null)] = Field(
        default=None, ge=0, le=365
    )
    payment_terms_label: str | None = Field(default=None, max_length=64)
    currency: Annotated[str | None, AfterValidator(_reject_explicit_null)] = Field(
        default=None, min_length=3, max_length=3
    )
    tax_id: str | None = Field(default=None, max_length=64)
    tax_registration_type: str | None = Field(default=None, max_length=32)
    country_code: str | None = Field(default=None, min_length=2, max_length=2)
    state_code: str | None = Field(default=None, max_length=16)
    notes: str | None = Field(default=None, max_length=10000)
    is_active: Annotated[bool | None, AfterValidator(_reject_explicit_null)] = None

    @field_validator("code")
    @classmethod
    def check_optional_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        if not cleaned:
            raise ValueError("Supplier code cannot be blank.")
        return cleaned

    @field_validator("name")
    @classmethod
    def check_optional_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Supplier name cannot be blank.")
        return cleaned

    @field_validator("currency")
    @classmethod
    def check_optional_currency(cls, value: str | None) -> str | None:
        return validate_iso_currency(value)

    @field_validator("country_code")
    @classmethod
    def check_optional_country(cls, value: str | None) -> str | None:
        return _normalize_optional_country(value)


class SupplierRead(BaseSchema):
    """Serialized supplier representation."""

    id: UUID
    code: str
    name: str
    legal_name: str | None
    email: str | None
    phone: str | None
    website: str | None
    contact_name: str | None
    contact_email: str | None
    contact_phone: str | None
    address: dict[str, object] | None
    payment_terms_days: int
    payment_terms_label: str | None
    currency: str
    tax_id: str | None
    tax_registration_type: str | None
    country_code: str | None
    state_code: str | None
    notes: str | None
    is_active: bool
    version: int
    created_at: datetime
    updated_at: datetime


# --- Purchase Requisitions ---


class PurchaseRequisitionLineInput(ProcurementRequestSchema):
    """Line item for creating or replacing a draft purchase requisition."""

    product_id: UUID
    suggested_supplier_id: UUID | None = None
    quantity: ProcQuantityDecimal
    estimated_unit_cost: ProcUnitCostDecimal = Decimal("0.0000")
    notes: str | None = Field(default=None, max_length=500)


class PurchaseRequisitionCreate(ProcurementRequestSchema):
    """Create a draft purchase requisition (`PR-YYYY-NNNNNN`)."""

    warehouse_id: UUID | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    needed_by_date: date | None = None
    justification: str | None = Field(default=None, max_length=10000)
    lines: list[PurchaseRequisitionLineInput] = Field(min_length=1, max_length=200)

    @field_validator("currency")
    @classmethod
    def check_currency(cls, value: str | None) -> str | None:
        return validate_iso_currency(value)


class PurchaseRequisitionUpdate(ProcurementRequestSchema):
    """Update a draft purchase requisition."""

    expected_version: int = Field(ge=1)
    warehouse_id: UUID | None = None
    currency: Annotated[str | None, AfterValidator(_reject_explicit_null)] = Field(
        default=None, min_length=3, max_length=3
    )
    needed_by_date: date | None = None
    justification: str | None = Field(default=None, max_length=10000)
    lines: Annotated[
        list[PurchaseRequisitionLineInput] | None, AfterValidator(_reject_explicit_null)
    ] = Field(default=None, min_length=1, max_length=200)

    @field_validator("currency")
    @classmethod
    def check_optional_currency(cls, value: str | None) -> str | None:
        return validate_iso_currency(value)


class ProcurementVersionActionRequest(ProcurementRequestSchema):
    """Version-guarded lifecycle transition request."""

    expected_version: int = Field(ge=1)


class PurchaseRequisitionRejectRequest(ProcurementRequestSchema):
    """Reject a submitted purchase requisition with mandatory reason."""

    expected_version: int = Field(ge=1)
    rejection_reason: str = Field(min_length=1, max_length=500)

    @field_validator("rejection_reason")
    @classmethod
    def check_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Rejection reason cannot be blank.")
        return cleaned


class PurchaseRequisitionConvertRequest(ProcurementRequestSchema):
    """Convert an approved purchase requisition into a draft purchase order."""

    expected_version: int = Field(ge=1)
    supplier_id: UUID
    warehouse_id: UUID | None = None
    expected_delivery_date: date | None = None
    notes: str | None = Field(default=None, max_length=10000)


class PurchaseRequisitionLineRead(BaseSchema):
    """Serialized purchase requisition line."""

    id: UUID
    requisition_id: UUID
    product_id: UUID
    suggested_supplier_id: UUID | None
    suggested_supplier_name: str | None
    line_number: int
    sku: str
    product_name: str
    product_type: str
    unit_of_measure: str
    quantity: ProcQuantityDecimal
    estimated_unit_cost: ProcUnitCostDecimal
    line_total: ProcMoneyDecimal
    currency: str
    notes: str | None


class PurchaseRequisitionRead(BaseSchema):
    """Purchase requisition summary."""

    id: UUID
    pr_number: str
    requester_membership_id: UUID
    requester_name: str
    warehouse_id: UUID | None
    warehouse_code: str | None
    warehouse_name: str | None
    status: str
    currency: str
    needed_by_date: date | None
    justification: str | None
    estimated_total: ProcMoneyDecimal
    submitted_at: datetime | None
    approved_at: datetime | None
    approved_by_membership_id: UUID | None
    approver_name: str | None
    rejected_at: datetime | None
    rejected_by_membership_id: UUID | None
    rejecter_name: str | None
    rejection_reason: str | None
    converted_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime


class PurchaseRequisitionDetailRead(PurchaseRequisitionRead):
    """Purchase requisition header with lines."""

    lines: list[PurchaseRequisitionLineRead] = Field(default_factory=list)


# --- Purchase Orders ---


class PurchaseOrderLineInput(ProcurementRequestSchema):
    """Line item for creating or replacing a draft purchase order."""

    product_id: UUID
    quantity: ProcQuantityDecimal
    unit_cost: ProcUnitCostDecimal
    discount_pct: ProcPercentDecimal = Decimal("0.00")
    over_receipt_tolerance_pct: ProcPercentDecimal | None = None


class PurchaseOrderCreate(ProcurementRequestSchema):
    """Create a draft purchase order (`PO-YYYY-NNNNNN`)."""

    supplier_id: UUID
    warehouse_id: UUID
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    payment_terms_days: int | None = Field(default=None, ge=0, le=365)
    expected_delivery_date: date | None = None
    notes: str | None = Field(default=None, max_length=10000)
    lines: list[PurchaseOrderLineInput] = Field(min_length=1, max_length=200)

    @field_validator("currency")
    @classmethod
    def check_currency(cls, value: str | None) -> str | None:
        return validate_iso_currency(value)


class PurchaseOrderUpdate(ProcurementRequestSchema):
    """Update a draft purchase order."""

    expected_version: int = Field(ge=1)
    supplier_id: Annotated[UUID | None, AfterValidator(_reject_explicit_null)] = None
    warehouse_id: Annotated[UUID | None, AfterValidator(_reject_explicit_null)] = None
    currency: Annotated[str | None, AfterValidator(_reject_explicit_null)] = Field(
        default=None, min_length=3, max_length=3
    )
    payment_terms_days: Annotated[int | None, AfterValidator(_reject_explicit_null)] = Field(
        default=None, ge=0, le=365
    )
    expected_delivery_date: date | None = None
    notes: str | None = Field(default=None, max_length=10000)
    lines: Annotated[list[PurchaseOrderLineInput] | None, AfterValidator(_reject_explicit_null)] = (
        Field(default=None, min_length=1, max_length=200)
    )

    @field_validator("currency")
    @classmethod
    def check_optional_currency(cls, value: str | None) -> str | None:
        return validate_iso_currency(value)


class PurchaseOrderReasonActionRequest(ProcurementRequestSchema):
    """Version-guarded cancel/close request with mandatory reason."""

    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=255)

    @field_validator("reason")
    @classmethod
    def check_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Reason cannot be blank.")
        return cleaned


class PurchaseOrderLineRead(BaseSchema):
    """Serialized purchase order line."""

    id: UUID
    purchase_order_id: UUID
    requisition_line_id: UUID | None
    product_id: UUID
    line_number: int
    sku: str
    product_name: str
    product_type: str
    unit_of_measure: str
    quantity: ProcQuantityDecimal
    received_qty: ProcNonNegativeQtyDecimal
    over_receipt_tolerance_pct: ProcPercentDecimal
    unit_cost: ProcUnitCostDecimal
    discount_pct: ProcPercentDecimal
    line_total: ProcMoneyDecimal
    currency: str


class PurchaseOrderRead(BaseSchema):
    """Purchase order summary."""

    id: UUID
    po_number: str
    supplier_id: UUID
    supplier_code: str
    supplier_name: str
    requisition_id: UUID | None
    warehouse_id: UUID
    warehouse_code: str
    warehouse_name: str
    creator_membership_id: UUID
    creator_name: str
    status: str
    currency: str
    payment_terms_days: int
    expected_delivery_date: date | None
    subtotal_amount: ProcMoneyDecimal
    discount_total: ProcMoneyDecimal
    grand_total: ProcMoneyDecimal
    approved_at: datetime | None
    approved_by_membership_id: UUID | None
    approver_name: str | None
    sent_at: datetime | None
    closed_at: datetime | None
    closed_reason: str | None
    cancelled_at: datetime | None
    cancellation_reason: str | None
    notes: str | None
    version: int
    created_at: datetime
    updated_at: datetime


class PurchaseOrderDetailRead(PurchaseOrderRead):
    """Purchase order header with lines."""

    lines: list[PurchaseOrderLineRead] = Field(default_factory=list)


# --- Goods Receipts & Return-to-Supplier Reversals ---


class GoodsReceiptLineInput(ProcurementRequestSchema):
    """Line item for creating or updating a draft goods receipt note."""

    po_line_id: UUID
    quantity_received: ProcQuantityDecimal


class GoodsReceiptCreate(ProcurementRequestSchema):
    """Create a draft goods receipt note (`GRN-YYYY-NNNNNN`) against an eligible PO."""

    purchase_order_id: UUID
    received_date: date
    supplier_delivery_ref: str | None = Field(default=None, max_length=64)
    notes: str | None = Field(default=None, max_length=10000)
    lines: list[GoodsReceiptLineInput] = Field(min_length=1, max_length=200)


class GoodsReceiptUpdate(ProcurementRequestSchema):
    """Update a draft goods receipt note."""

    expected_version: int = Field(ge=1)
    received_date: Annotated[date | None, AfterValidator(_reject_explicit_null)] = None
    supplier_delivery_ref: str | None = Field(default=None, max_length=64)
    notes: str | None = Field(default=None, max_length=10000)
    lines: Annotated[list[GoodsReceiptLineInput] | None, AfterValidator(_reject_explicit_null)] = (
        Field(default=None, min_length=1, max_length=200)
    )


class GoodsReceiptReversalLineInput(ProcurementRequestSchema):
    """Line item specifying quantity to return to supplier on a posted GRN."""

    grn_line_id: UUID
    quantity_returned: ProcQuantityDecimal
    return_attribution: Literal["auto", "unseeded", "opening_seeded", "already_billed"] = "auto"


class GoodsReceiptReverseRequest(ProcurementRequestSchema):
    """Reverse part or all of a posted GRN via Return-to-Supplier (`RTS-YYYY-NNNNNN`)."""

    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=255)
    lines: list[GoodsReceiptReversalLineInput] = Field(min_length=1, max_length=200)

    @field_validator("reason")
    @classmethod
    def check_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Reversal reason cannot be blank.")
        return cleaned


class GoodsReceiptLineRead(BaseSchema):
    """Serialized goods receipt note line (AP/GRNI fields gated on finance:ap_bills:read)."""

    id: UUID
    goods_receipt_id: UUID
    po_line_id: UUID
    product_id: UUID
    line_number: int
    sku: str
    product_name: str
    unit_of_measure: str
    quantity_received: ProcQuantityDecimal
    returned_qty: ProcNonNegativeQtyDecimal
    unit_cost: ProcUnitCostDecimal
    currency: str
    ledger_entry_id: UUID | None
    ap_summary_status: Literal[
        "available", "not_posted", "restricted", "historical_mismatch", "unavailable"
    ] = "restricted"
    ap_summary_message: str | None = None
    grni_pool_kind: Literal["post_cutover", "opening_seeded", "legacy_unposted"] | None = None
    grni_credit_amount: ProcMoneyDecimal | None = None
    billed_qty: ProcNonNegativeQtyDecimal | None = None
    remaining_billable_qty: ProcNonNegativeQtyDecimal | None = None
    pending_credit_qty: ProcNonNegativeQtyDecimal | None = None


class GoodsReceiptReversalLineRead(BaseSchema):
    """Serialized immutable Return-to-Supplier line (AP fields gated on AP read permissions)."""

    id: UUID
    reversal_id: UUID
    grn_line_id: UUID
    po_line_id: UUID
    product_id: UUID
    line_number: int
    sku: str
    product_name: str
    quantity_returned: ProcQuantityDecimal
    commercial_unit_cost: ProcUnitCostDecimal
    currency: str
    valuation_unit_cost: ProcUnitCostDecimal | None
    valuation_currency: str | None
    ledger_entry_id: UUID
    ap_summary_status: Literal["available", "restricted", "historical_missing_metadata"] = (
        "restricted"
    )
    ap_summary_message: str | None = None
    return_attribution: Literal["auto", "unseeded", "opening_seeded", "already_billed"] | None = (
        None
    )
    grni_qty_reversed: ProcNonNegativeQtyDecimal | None = None
    legacy_qty_reversed: ProcNonNegativeQtyDecimal | None = None
    billed_qty_returned: ProcNonNegativeQtyDecimal | None = None
    grni_debit_amount: ProcMoneyDecimal | None = None
    billed_grni_debit_amount: ProcMoneyDecimal | None = None
    legacy_adj_debit_amount: ProcMoneyDecimal | None = None
    settled_credit_qty: ProcNonNegativeQtyDecimal | None = None
    pending_credit_qty: ProcNonNegativeQtyDecimal | None = None


class GoodsReceiptReversalRead(BaseSchema):
    """Serialized immutable Return-to-Supplier reversal document (`RTS-YYYY-NNNNNN`)."""

    id: UUID
    reversal_number: str
    goods_receipt_id: UUID
    grn_number: str
    purchase_order_id: UUID
    po_number: str
    warehouse_id: UUID
    warehouse_code: str
    actor_membership_id: UUID
    actor_name: str
    reason: str
    posted_at: datetime
    created_at: datetime
    lines: list[GoodsReceiptReversalLineRead] = Field(default_factory=list)


class GoodsReceiptRead(BaseSchema):
    """Goods receipt note summary."""

    id: UUID
    grn_number: str
    purchase_order_id: UUID
    po_number: str
    supplier_id: UUID
    supplier_code: str
    supplier_name: str
    warehouse_id: UUID
    warehouse_code: str
    warehouse_name: str
    receiver_membership_id: UUID
    receiver_name: str
    status: str
    supplier_delivery_ref: str | None
    received_date: date
    posted_at: datetime | None
    posted_by_membership_id: UUID | None
    poster_name: str | None
    notes: str | None
    version: int
    created_at: datetime
    updated_at: datetime


class GoodsReceiptDetailRead(GoodsReceiptRead):
    """Goods receipt note header with lines and reversals."""

    lines: list[GoodsReceiptLineRead] = Field(default_factory=list)
    reversals: list[GoodsReceiptReversalRead] = Field(default_factory=list)
