"""Pydantic v2 shared types and schemas for Sub-Phase 2E Sales."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, Field, field_validator, model_validator

from app.common.schemas import BaseSchema
from app.modules.crm.schemas import _reject_explicit_null, validate_iso_currency
from app.modules.sales.models import ProductType

MAX_LINES_PER_DOCUMENT_SCHEMA = 200

QuantityDecimal = Annotated[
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
MoneyDecimal = Annotated[
    Decimal,
    Field(ge=Decimal("0"), le=Decimal("9999999999999999.99"), max_digits=18, decimal_places=2),
]


class PriceResolveQuery(BaseSchema):
    """Query contract for resolving effective unit price per product."""

    product_id: UUID
    currency: str
    quantity: QuantityDecimal = Decimal("1.0000")
    account_id: UUID | None = None
    price_book_id: UUID | None = None

    @field_validator("currency")
    @classmethod
    def check_currency(cls, value: str) -> str:
        normalized = validate_iso_currency(value)
        if normalized is None:
            raise ValueError("Currency is required.")
        return normalized


class PriceResolveRead(BaseSchema):
    """Resolved pricing response for UI line editors and preflight checks."""

    product_id: UUID
    sku: str
    name: str
    description: str | None
    unit_of_measure: str
    product_type: str
    price_book_id: UUID | None
    price_book_entry_id: UUID | None
    source: Literal["explicit_book", "customer_book", "default_book", "product_default"]
    currency: str
    unit_price: UnitPriceDecimal
    max_discount_pct: DiscountPctDecimal | None


# --- Products ---


class ProductCreate(BaseSchema):
    """Create a tenant catalog product or service SKU."""

    sku: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=10000)
    product_type: ProductType = ProductType.GOOD
    unit_of_measure: str = Field(default="unit", min_length=1, max_length=24)
    default_unit_price: UnitPriceDecimal = Decimal("0.0000")
    currency: str
    is_active: bool = True
    hsn_sac_code: str | None = Field(default=None, pattern=r"^[0-9]{4,8}$")
    default_tax_rate_id: UUID | None = None

    @field_validator("sku", "name", "unit_of_measure")
    @classmethod
    def check_non_empty_text(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field cannot be blank.")
        return stripped

    @field_validator("currency")
    @classmethod
    def check_currency(cls, value: str) -> str:
        normalized = validate_iso_currency(value)
        if normalized is None:
            raise ValueError("Currency is required.")
        return normalized


class ProductUpdate(BaseSchema):
    """Update a tenant catalog product (`model_fields_set` semantics)."""

    sku: Annotated[str | None, AfterValidator(_reject_explicit_null)] = Field(
        default=None, min_length=1, max_length=64
    )
    name: Annotated[str | None, AfterValidator(_reject_explicit_null)] = Field(
        default=None, min_length=1, max_length=160
    )
    description: str | None = Field(default=None, max_length=10000)
    product_type: Annotated[ProductType | None, AfterValidator(_reject_explicit_null)] = None
    unit_of_measure: Annotated[str | None, AfterValidator(_reject_explicit_null)] = Field(
        default=None, min_length=1, max_length=24
    )
    default_unit_price: Annotated[
        UnitPriceDecimal | None, AfterValidator(_reject_explicit_null)
    ] = None
    currency: Annotated[str | None, AfterValidator(_reject_explicit_null)] = None
    is_active: Annotated[bool | None, AfterValidator(_reject_explicit_null)] = None
    hsn_sac_code: str | None = Field(default=None, pattern=r"^[0-9]{4,8}$")
    default_tax_rate_id: UUID | None = None

    @field_validator("sku", "name", "unit_of_measure")
    @classmethod
    def check_non_empty_optional(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Field cannot be blank.")
        return value.strip() if value is not None else None

    @field_validator("currency")
    @classmethod
    def check_optional_currency(cls, value: str | None) -> str | None:
        return validate_iso_currency(value)


class ProductRead(BaseSchema):
    """Catalog product representation."""

    id: UUID
    sku: str
    name: str
    description: str | None
    product_type: str
    unit_of_measure: str
    default_unit_price: UnitPriceDecimal
    currency: str
    is_active: bool
    hsn_sac_code: str | None
    default_tax_rate_id: UUID | None
    created_at: datetime
    updated_at: datetime


# --- Price Books & Entries ---


class PriceBookCreate(BaseSchema):
    """Create a default or customer-specific price book."""

    name: str = Field(min_length=1, max_length=120)
    code: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
    account_id: UUID | None = None
    currency: str
    is_default: bool = False
    is_active: bool = True
    valid_from: date | None = None
    valid_to: date | None = None

    @field_validator("name", "code")
    @classmethod
    def check_non_empty_book_text(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field cannot be blank.")
        return stripped

    @field_validator("currency")
    @classmethod
    def check_currency(cls, value: str) -> str:
        normalized = validate_iso_currency(value)
        if normalized is None:
            raise ValueError("Currency is required.")
        return normalized

    @model_validator(mode="after")
    def validate_book_invariants(self) -> "PriceBookCreate":
        if self.is_default and self.account_id is not None:
            raise ValueError("Customer price books cannot be marked as tenant defaults.")
        if self.is_default and (self.valid_from is not None or self.valid_to is not None):
            raise ValueError("Default price books cannot specify valid_from or valid_to dates.")
        if (
            self.valid_from is not None
            and self.valid_to is not None
            and self.valid_to < self.valid_from
        ):
            raise ValueError("valid_to cannot precede valid_from.")
        return self


class PriceBookUpdate(BaseSchema):
    """Update a price book header with optimistic concurrency control."""

    expected_version: int = Field(ge=1)
    name: Annotated[str | None, AfterValidator(_reject_explicit_null)] = Field(
        default=None, min_length=1, max_length=120
    )
    code: Annotated[str | None, AfterValidator(_reject_explicit_null)] = Field(
        default=None, min_length=1, max_length=48, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$"
    )
    is_default: Annotated[bool | None, AfterValidator(_reject_explicit_null)] = None
    is_active: Annotated[bool | None, AfterValidator(_reject_explicit_null)] = None
    valid_from: date | None = None
    valid_to: date | None = None

    @field_validator("name", "code")
    @classmethod
    def check_non_empty_book_text(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Field cannot be blank.")
        return value.strip() if value is not None else None


class PriceBookEntryCreate(BaseSchema):
    """Create a product pricing tier inside a price book."""

    product_id: UUID
    min_quantity: QuantityDecimal = Decimal("1.0000")
    unit_price: UnitPriceDecimal
    max_discount_pct: DiscountPctDecimal | None = None
    is_active: bool = True


class PriceBookEntryUpdate(BaseSchema):
    """Update an existing price book tier."""

    min_quantity: Annotated[QuantityDecimal | None, AfterValidator(_reject_explicit_null)] = None
    unit_price: Annotated[UnitPriceDecimal | None, AfterValidator(_reject_explicit_null)] = None
    max_discount_pct: DiscountPctDecimal | None = None
    is_active: Annotated[bool | None, AfterValidator(_reject_explicit_null)] = None


class PriceBookEntryRead(BaseSchema):
    """Price book tier line item."""

    id: UUID
    price_book_id: UUID
    product_id: UUID
    product_sku: str | None = None
    product_name: str | None = None
    min_quantity: QuantityDecimal
    unit_price: UnitPriceDecimal
    max_discount_pct: DiscountPctDecimal | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class PriceBookRead(BaseSchema):
    """Price book summary header."""

    id: UUID
    name: str
    code: str
    account_id: UUID | None
    currency: str
    is_default: bool
    is_active: bool
    valid_from: date | None
    valid_to: date | None
    version: int
    created_at: datetime
    updated_at: datetime


class PriceBookDetailRead(PriceBookRead):
    """Price book detail including active entries."""

    entries: list[PriceBookEntryRead] = Field(default_factory=list)


# --- Deal Line Items ---


class DealLineCreate(BaseSchema):
    """Add a commercial product line to an open CRM deal."""

    deal_expected_version: int = Field(ge=1)
    product_id: UUID
    price_book_id: UUID | None = None
    description: str | None = Field(default=None, max_length=500)
    quantity: QuantityDecimal = Decimal("1.0000")
    unit_price: UnitPriceDecimal | None = None
    discount_pct: DiscountPctDecimal = Decimal("0.00")
    currency: str | None = None

    @field_validator("currency")
    @classmethod
    def check_optional_currency(cls, value: str | None) -> str | None:
        return validate_iso_currency(value)


class DealLineUpdate(BaseSchema):
    """Edit an existing CRM deal line item using explicit field semantics."""

    deal_expected_version: int = Field(ge=1)
    product_id: Annotated[UUID | None, AfterValidator(_reject_explicit_null)] = None
    price_book_id: UUID | None = None
    description: str | None = Field(default=None, max_length=500)
    quantity: Annotated[QuantityDecimal | None, AfterValidator(_reject_explicit_null)] = None
    unit_price: UnitPriceDecimal | None = None
    discount_pct: Annotated[
        DiscountPctDecimal | None, AfterValidator(_reject_explicit_null)
    ] = None


class DealLineRead(BaseSchema):
    """Synchronized CRM deal line representation."""

    id: UUID
    deal_id: UUID
    product_id: UUID
    product_sku: str | None = None
    product_name: str | None = None
    price_book_entry_id: UUID | None
    line_number: int
    description: str | None
    quantity: QuantityDecimal
    unit_price: UnitPriceDecimal
    discount_pct: DiscountPctDecimal
    line_total: MoneyDecimal
    currency: str
    created_at: datetime
    updated_at: datetime


class DealLinesCollectionRead(BaseSchema):
    """Deal line collection paired with current deal version and synced amount."""

    deal_id: UUID
    deal_version: int
    currency: str
    deal_amount: MoneyDecimal
    items: list[DealLineRead]


class DealLineMutationRead(BaseSchema):
    """Single deal line create/update response carrying updated deal sync metadata."""

    line: DealLineRead
    deal_id: UUID
    deal_version: int
    currency: str
    deal_amount: MoneyDecimal


# --- Quotations ---


class QuotationLineInput(BaseSchema):
    """Input line for creating or adding a draft quotation line."""

    product_id: UUID
    description: str | None = Field(default=None, max_length=10000)
    quantity: QuantityDecimal = Decimal("1.0000")
    unit_price: UnitPriceDecimal | None = None
    discount_pct: DiscountPctDecimal = Decimal("0.00")
    price_book_id: UUID | None = None


class QuotationLineUpdate(BaseSchema):
    """Update a draft quotation line using explicit `model_fields_set` semantics."""

    expected_version: int = Field(ge=1)
    product_id: Annotated[UUID | None, AfterValidator(_reject_explicit_null)] = None
    description: str | None = Field(default=None, max_length=10000)
    quantity: Annotated[QuantityDecimal | None, AfterValidator(_reject_explicit_null)] = None
    unit_price: UnitPriceDecimal | None = None
    discount_pct: Annotated[
        DiscountPctDecimal | None, AfterValidator(_reject_explicit_null)
    ] = None
    price_book_id: UUID | None = None


class QuotationCreate(BaseSchema):
    """Create a draft quotation (optionally copying active deal lines without re-pricing)."""

    account_id: UUID
    deal_id: UUID | None = None
    contact_id: UUID | None = None
    owner_membership_id: UUID | None = None
    price_book_id: UUID | None = None
    currency: str | None = None
    valid_until: date | None = None
    notes: str | None = Field(default=None, max_length=10000)
    terms_text: str | None = Field(default=None, max_length=10000)
    copy_deal_lines: bool = True
    lines: list[QuotationLineInput] | None = Field(default=None, max_length=200)

    @field_validator("currency")
    @classmethod
    def check_optional_currency(cls, value: str | None) -> str | None:
        return validate_iso_currency(value)


class QuotationUpdate(BaseSchema):
    """Update header fields on a draft quotation."""

    expected_version: int = Field(ge=1)
    account_id: Annotated[UUID | None, AfterValidator(_reject_explicit_null)] = None
    deal_id: UUID | None = None
    contact_id: UUID | None = None
    price_book_id: UUID | None = None
    currency: Annotated[str | None, AfterValidator(_reject_explicit_null)] = None
    valid_until: date | None = None
    notes: str | None = Field(default=None, max_length=10000)
    terms_text: str | None = Field(default=None, max_length=10000)

    @field_validator("currency")
    @classmethod
    def check_optional_currency(cls, value: str | None) -> str | None:
        return validate_iso_currency(value)


class QuotationVersionActionRequest(BaseSchema):
    """Version-guarded lifecycle transition request (`/send`, `/accept`, `/cancel`)."""

    expected_version: int = Field(ge=1)


class QuotationRejectRequest(BaseSchema):
    """Reject a sent quotation with mandatory reason."""

    expected_version: int = Field(ge=1)
    rejection_reason: str = Field(min_length=3, max_length=500)

    @field_validator("rejection_reason")
    @classmethod
    def check_reason(cls, value: str) -> str:
        trimmed = value.strip()
        if len(trimmed) < 3:
            raise ValueError("rejection_reason must be at least 3 non-whitespace characters.")
        return trimmed


class QuotationReviseRequest(BaseSchema):
    """Create a new editable draft revision from a sent, rejected, or expired quotation."""

    expected_version: int = Field(ge=1)
    valid_until: date | None = None
    terms_text: str | None = Field(default=None, max_length=10000)


class QuotationLineRead(BaseSchema):
    """Quotation snapshot line item."""

    id: UUID
    quotation_version_id: UUID
    product_id: UUID | None
    price_book_entry_id: UUID | None
    line_number: int
    sku_snapshot: str | None
    name_snapshot: str
    description_snapshot: str | None
    unit_of_measure: str
    quantity: QuantityDecimal
    unit_price: UnitPriceDecimal
    discount_pct: DiscountPctDecimal
    line_total: MoneyDecimal
    currency: str


class QuotationVersionSummaryRead(BaseSchema):
    """Revision summary metadata."""

    id: UUID
    version_number: int
    status: str
    currency: str
    subtotal_amount: MoneyDecimal
    discount_total: MoneyDecimal
    grand_total: MoneyDecimal
    terms_text: str | None
    issued_at: datetime | None
    created_at: datetime
    updated_at: datetime


class QuotationRead(BaseSchema):
    """Quotation header paired with current version monetary totals."""

    id: UUID
    quote_number: str
    deal_id: UUID | None
    account_id: UUID
    contact_id: UUID | None
    owner_membership_id: UUID | None
    price_book_id: UUID | None
    status: str
    current_version_number: int
    currency: str
    valid_until: date | None
    subtotal_amount: MoneyDecimal
    discount_total: MoneyDecimal
    grand_total: MoneyDecimal
    sent_at: datetime | None
    accepted_at: datetime | None
    rejected_at: datetime | None
    rejection_reason: str | None
    notes: str | None
    version: int
    created_at: datetime
    updated_at: datetime


class QuotationDetailRead(QuotationRead):
    """Detailed quotation including version history and current revision lines."""

    versions: list[QuotationVersionSummaryRead] = Field(default_factory=list)
    lines: list[QuotationLineRead] = Field(default_factory=list)


# --- Sales Orders & Phase 3 Handoffs ---


class QuotationConvertToOrderRequest(BaseSchema):
    """Convert an accepted quotation into a draft sales order."""

    expected_version: int = Field(ge=1)
    owner_membership_id: UUID | None = None
    notes: str | None = Field(default=None, max_length=10000)


class SalesOrderLineInput(BaseSchema):
    """Input line when creating a direct sales order or adding a draft order line."""

    product_id: UUID
    description: str | None = Field(default=None, max_length=10000)
    quantity: QuantityDecimal = Decimal("1.0000")
    unit_price: UnitPriceDecimal | None = None
    discount_pct: DiscountPctDecimal = Decimal("0.00")
    price_book_id: UUID | None = None


class SalesOrderLineUpdate(BaseSchema):
    """Edit a draft sales order line item."""

    expected_version: int = Field(ge=1)
    product_id: Annotated[UUID | None, AfterValidator(_reject_explicit_null)] = None
    description: str | None = Field(default=None, max_length=10000)
    quantity: Annotated[QuantityDecimal | None, AfterValidator(_reject_explicit_null)] = None
    unit_price: UnitPriceDecimal | None = None
    discount_pct: Annotated[
        DiscountPctDecimal | None, AfterValidator(_reject_explicit_null)
    ] = None
    price_book_id: UUID | None = None


class SalesOrderCreate(BaseSchema):
    """Create a direct draft sales order."""

    account_id: UUID
    deal_id: UUID | None = None
    contact_id: UUID | None = None
    owner_membership_id: UUID | None = None
    price_book_id: UUID | None = None
    currency: str | None = None
    notes: str | None = Field(default=None, max_length=10000)
    lines: list[SalesOrderLineInput] = Field(default_factory=list, max_length=200)

    @field_validator("currency")
    @classmethod
    def check_optional_currency(cls, value: str | None) -> str | None:
        return validate_iso_currency(value)


class SalesOrderUpdate(BaseSchema):
    """Update header fields on a draft sales order."""

    expected_version: int = Field(ge=1)
    account_id: Annotated[UUID | None, AfterValidator(_reject_explicit_null)] = None
    deal_id: UUID | None = None
    contact_id: UUID | None = None
    currency: Annotated[str | None, AfterValidator(_reject_explicit_null)] = None
    notes: str | None = Field(default=None, max_length=10000)

    @field_validator("currency")
    @classmethod
    def check_optional_currency(cls, value: str | None) -> str | None:
        return validate_iso_currency(value)


class SalesOrderActionRequest(BaseSchema):
    """Version-guarded lifecycle transition request (`/cancel`, `/handoff-invoice`)."""

    expected_version: int = Field(ge=1)


class SalesOrderConfirmRequest(BaseSchema):
    """Version-guarded confirmation request with optional target reservation warehouse."""

    expected_version: int = Field(ge=1)
    warehouse_id: UUID | None = None


class SalesOrderLineRead(BaseSchema):
    """Sales order commercial snapshot line item."""

    id: UUID
    order_id: UUID
    quotation_line_id: UUID | None
    product_id: UUID | None
    price_book_entry_id: UUID | None
    line_number: int
    sku_snapshot: str | None
    name_snapshot: str
    description_snapshot: str | None
    unit_of_measure: str
    quantity: QuantityDecimal
    unit_price: UnitPriceDecimal
    discount_pct: DiscountPctDecimal
    line_total: MoneyDecimal
    currency: str


class SalesOrderRead(BaseSchema):
    """Sales order summary representation."""

    id: UUID
    order_number: str
    quotation_id: UUID | None
    quotation_version_id: UUID | None
    deal_id: UUID | None
    account_id: UUID
    contact_id: UUID | None
    owner_membership_id: UUID | None
    status: str
    invoicing_status: str
    fulfillment_status: str
    currency: str
    subtotal_amount: MoneyDecimal
    discount_total: MoneyDecimal
    grand_total: MoneyDecimal
    confirmed_at: datetime | None
    confirmed_by_membership_id: UUID | None
    invoicing_handoff_at: datetime | None
    external_invoice_ref: str | None
    notes: str | None
    version: int
    created_at: datetime
    updated_at: datetime


class SalesOrderDetailRead(SalesOrderRead):
    """Detailed sales order including snapshot lines."""

    lines: list[SalesOrderLineRead] = Field(default_factory=list)


class SalesOrderInvoiceHandoffRead(BaseSchema):
    """Immutable Phase 3 Finance AR handoff snapshot returned on `/handoff-invoice`."""

    order_id: UUID
    order_number: str
    account_id: UUID
    deal_id: UUID | None
    contact_id: UUID | None
    currency: str
    subtotal_amount: MoneyDecimal
    discount_total: MoneyDecimal
    grand_total: MoneyDecimal
    status: str
    invoicing_status: str
    invoicing_handoff_at: datetime
    version: int
    lines: list[SalesOrderLineRead] = Field(default_factory=list)


# --- Bulk Ownership Reassignment ---


class SalesOwnershipReassignRequest(BaseSchema):
    """Bulk reassign mutable quotations or sales orders to an active organization member."""

    entity_type: Literal["quotation", "order"]
    entity_ids: list[UUID] = Field(min_length=1, max_length=100)
    target_owner_membership_id: UUID


class SalesOwnershipReassignResponse(BaseSchema):
    """Result summary for Sales bulk ownership reassignment."""

    entity_type: Literal["quotation", "order"]
    updated_count: int
    target_owner_membership_id: UUID
