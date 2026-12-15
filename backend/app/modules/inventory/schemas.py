"""Pydantic v2 schemas for Sub-Phase 3A Inventory Core."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, Field, field_validator, model_validator

from app.common.schemas import BaseSchema
from app.modules.crm.schemas import _reject_explicit_null, validate_iso_currency

InvQuantityDecimal = Annotated[
    Decimal,
    Field(gt=Decimal("0"), le=Decimal("1000000.0000"), max_digits=18, decimal_places=4),
]
InvNonNegativeQtyDecimal = Annotated[
    Decimal,
    Field(ge=Decimal("0"), le=Decimal("1000000000000.0000"), max_digits=18, decimal_places=4),
]
InvBalanceQtyDecimal = Annotated[
    Decimal,
    Field(max_digits=18, decimal_places=4),
]
InvUnitCostDecimal = Annotated[
    Decimal,
    Field(ge=Decimal("0"), le=Decimal("9999999.9999"), max_digits=18, decimal_places=4),
]


# --- Warehouses ---


class WarehouseCreate(BaseSchema):
    """Create a tenant-scoped inventory warehouse."""

    code: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=120)
    branch_id: UUID | None = None
    address: dict[str, object] | None = None
    is_default: bool = False
    is_active: bool = True

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        stripped = value.strip().upper()
        if not stripped:
            raise ValueError("Warehouse code cannot be blank.")
        return stripped

    @field_validator("name")
    @classmethod
    def check_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Warehouse name cannot be blank.")
        return stripped


class WarehouseUpdate(BaseSchema):
    """Update warehouse metadata or default/active flags with optimistic locking."""

    expected_version: int = Field(ge=1)
    code: Annotated[str | None, AfterValidator(_reject_explicit_null)] = Field(
        default=None, min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_-]+$"
    )
    name: Annotated[str | None, AfterValidator(_reject_explicit_null)] = Field(
        default=None, min_length=1, max_length=120
    )
    branch_id: UUID | None = None
    address: dict[str, object] | None = None
    is_default: Annotated[bool | None, AfterValidator(_reject_explicit_null)] = None
    is_active: Annotated[bool | None, AfterValidator(_reject_explicit_null)] = None

    @field_validator("code")
    @classmethod
    def normalize_optional_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip().upper()
        if not stripped:
            raise ValueError("Warehouse code cannot be blank.")
        return stripped

    @field_validator("name")
    @classmethod
    def check_optional_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("Warehouse name cannot be blank.")
        return stripped


class WarehouseRead(BaseSchema):
    """Serialized warehouse representation."""

    id: UUID
    branch_id: UUID | None
    code: str
    name: str
    address: dict[str, object] | None
    is_default: bool
    is_active: bool
    version: int
    created_at: datetime
    updated_at: datetime


# --- Stock Balances & Adjustments ---


class StockBalanceRead(BaseSchema):
    """Materialized per-warehouse stock balance with derived `available_qty`."""

    id: UUID
    warehouse_id: UUID
    warehouse_code: str
    warehouse_name: str
    product_id: UUID
    sku: str
    product_name: str
    unit_of_measure: str
    on_hand_qty: InvBalanceQtyDecimal
    reserved_qty: InvNonNegativeQtyDecimal
    available_qty: InvBalanceQtyDecimal
    reorder_point: InvNonNegativeQtyDecimal | None
    is_low_stock: bool
    wac_unit_cost: InvUnitCostDecimal | None = None
    cost_currency: str | None = None
    wac_status: str = "uninitialized"
    last_movement_at: datetime | None
    version: int
    updated_at: datetime


class StockReorderPointUpdate(BaseSchema):
    """Update or clear low-stock reorder point for a balance row."""

    expected_version: int = Field(ge=1)
    reorder_point: InvNonNegativeQtyDecimal | None = None


class StockAdjustmentCreate(BaseSchema):
    """Create an atomic manual stock adjustment or opening balance."""

    warehouse_id: UUID
    product_id: UUID
    movement_type: Literal["opening_balance", "adjustment_in", "adjustment_out"]
    quantity: InvQuantityDecimal
    unit_cost: InvUnitCostDecimal | None = None
    currency: str | None = None
    reason: str = Field(min_length=1, max_length=255)

    @field_validator("reason")
    @classmethod
    def check_reason(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Adjustment reason cannot be blank.")
        return stripped

    @field_validator("currency")
    @classmethod
    def check_optional_currency(cls, value: str | None) -> str | None:
        return validate_iso_currency(value)

    @model_validator(mode="after")
    def validate_cost_rules(self) -> "StockAdjustmentCreate":
        if self.movement_type == "adjustment_out" and (
            self.unit_cost is not None or self.currency is not None
        ):
            raise ValueError("Outbound adjustments cannot specify unit_cost or currency.")
        return self


class StockLedgerRead(BaseSchema):
    """Immutable stock movement ledger entry."""

    id: UUID
    warehouse_id: UUID
    warehouse_code: str
    product_id: UUID
    sku: str
    product_name: str
    movement_type: str
    quantity_delta: InvBalanceQtyDecimal
    balance_after: InvBalanceQtyDecimal
    unit_cost: InvUnitCostDecimal | None
    currency: str | None
    reference_type: str
    reference_id: UUID | None
    reference_number: str | None
    reason: str | None
    actor_membership_id: UUID | None
    occurred_at: datetime
    created_at: datetime


class StockAdjustmentResult(BaseSchema):
    """Combined response returning updated balance and immutable ledger entry."""

    balance: StockBalanceRead
    ledger_entry: StockLedgerRead


# --- Stock Transfers ---


class StockTransferLineInput(BaseSchema):
    """Line item for creating or replacing draft transfer lines."""

    product_id: UUID
    quantity: InvQuantityDecimal


class StockTransferCreate(BaseSchema):
    """Create a draft inter-warehouse stock transfer."""

    source_warehouse_id: UUID
    destination_warehouse_id: UUID
    notes: str | None = Field(default=None, max_length=10000)
    lines: list[StockTransferLineInput] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def validate_distinct_warehouses_and_products(self) -> "StockTransferCreate":
        if self.source_warehouse_id == self.destination_warehouse_id:
            raise ValueError("Source and destination warehouses must differ.")
        seen: set[UUID] = set()
        for line in self.lines:
            if line.product_id in seen:
                raise ValueError("Duplicate product_id in transfer lines.")
            seen.add(line.product_id)
        return self


class StockTransferUpdate(BaseSchema):
    """Update a draft stock transfer."""

    expected_version: int = Field(ge=1)
    source_warehouse_id: Annotated[UUID | None, AfterValidator(_reject_explicit_null)] = None
    destination_warehouse_id: Annotated[UUID | None, AfterValidator(_reject_explicit_null)] = None
    notes: str | None = Field(default=None, max_length=10000)
    lines: Annotated[
        list[StockTransferLineInput] | None, AfterValidator(_reject_explicit_null)
    ] = Field(default=None, min_length=1, max_length=200)

    @model_validator(mode="after")
    def validate_unique_products(self) -> "StockTransferUpdate":
        if self.lines is not None:
            seen: set[UUID] = set()
            for line in self.lines:
                if line.product_id in seen:
                    raise ValueError("Duplicate product_id in transfer lines.")
                seen.add(line.product_id)
        return self


class StockTransferActionRequest(BaseSchema):
    """Version-guarded transition request (`/dispatch`, `/receive`, `/cancel`)."""

    expected_version: int = Field(ge=1)


class StockTransferLineRead(BaseSchema):
    """Serialized transfer line item."""

    id: UUID
    transfer_id: UUID
    product_id: UUID
    sku: str
    product_name: str
    unit_of_measure: str
    line_number: int
    quantity: InvQuantityDecimal
    unit_cost: InvUnitCostDecimal | None = None
    currency: str | None = None


class StockTransferRead(BaseSchema):
    """Stock transfer summary representation."""

    id: UUID
    transfer_number: str
    source_warehouse_id: UUID
    source_warehouse_code: str
    destination_warehouse_id: UUID
    destination_warehouse_code: str
    status: str
    notes: str | None
    dispatched_at: datetime | None
    received_at: datetime | None
    cancelled_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime


class StockTransferDetailRead(StockTransferRead):
    """Detailed stock transfer including ordered lines."""

    lines: list[StockTransferLineRead] = Field(default_factory=list)


# --- Stock Reservations ---


class StockReservationRead(BaseSchema):
    """Sales order stock reservation view."""

    id: UUID
    order_id: UUID
    order_number: str
    order_line_id: UUID
    warehouse_id: UUID
    warehouse_code: str
    product_id: UUID
    sku: str
    product_name: str
    reserved_qty: InvQuantityDecimal
    status: str
    released_reason: str | None
    released_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime


class StockReservationReleaseRequest(BaseSchema):
    """Admin/Manager manual reservation release request."""

    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=255)

    @field_validator("reason")
    @classmethod
    def check_reason(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Release reason cannot be blank.")
        return stripped
