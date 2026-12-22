"""Pydantic v2 schemas for Sub-Phase 3D-2a Inventory-to-GL cutover & reconciliation."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import Field

from app.common.schemas import BaseSchema


class OpeningGrnLineInput(BaseSchema):
    """Explicit pre-cutover GRN line selection to seed into opening GRNI (2150) (A6)."""

    grn_line_id: UUID
    quantity: Decimal = Field(
        gt=Decimal("0"), le=Decimal("1000000"), max_digits=18, decimal_places=4
    )
    unit_cost: Decimal = Field(
        ge=Decimal("0"), le=Decimal("9999999.9999"), max_digits=18, decimal_places=4
    )


class InventoryGlActivateRequest(BaseSchema):
    """Payload to activate one-way Inventory-to-GL cutover (A1, A3, A6, A9)."""

    cutover_date: date
    opening_grn_lines: list[OpeningGrnLineInput] = Field(default_factory=list, max_length=2000)
    notes: str | None = Field(default=None, max_length=1000)


class AccountBalanceDeltaRead(BaseSchema):
    """Current GL balance, target sub-ledger value, and delta to post on activation (A1)."""

    account_id: UUID
    account_code: str
    account_name: str
    current_gl_balance: Decimal
    target_value: Decimal
    delta_amount: Decimal


class CutoverBlockerRead(BaseSchema):
    """Blocking condition preventing Inventory-to-GL activation (A4)."""

    code: str
    message: str
    details: dict[str, object] | None = None


class PreCutoverGrnLineRead(BaseSchema):
    """Posted pre-cutover GRN line eligible for opening GRNI seeding (A6)."""

    grn_id: UUID
    grn_number: str
    grn_line_id: UUID
    po_number: str
    sku: str
    net_received_qty: Decimal
    unit_cost: Decimal
    currency: str
    line_value: Decimal


class InventoryGlCutoverPreviewRead(BaseSchema):
    """Live cutover readiness & current/target/delta preview (A1, A3, A4, A6)."""

    inventory_gl_enabled: bool
    inventory_gl_cutover_date: date | None
    inventory_gl_cutover_at: datetime | None
    org_timezone: str
    expected_cutover_date: date
    functional_currency: str | None
    can_activate: bool
    blockers: list[CutoverBlockerRead]
    accounts: dict[str, AccountBalanceDeltaRead]
    opening_balance_equity_delta: Decimal
    positive_balance_count: int
    in_transit_line_count: int
    future_dated_journal_count: int
    future_dated_journal_ids: list[UUID]
    pre_cutover_grn_lines: list[PreCutoverGrnLineRead]


class InventoryGlActivateResultRead(BaseSchema):
    """Result of activating Inventory-to-GL cutover (A1, A9)."""

    inventory_gl_enabled: bool
    cutover_date: date
    cutover_at: datetime
    functional_currency: str
    journal_entry_id: UUID | None
    journal_entry_number: str | None
    opening_snapshot_count: int
    in_transit_snapshot_count: int
    opening_grn_seeded_count: int
    legacy_unposted_grn_count: int
    accounts: dict[str, AccountBalanceDeltaRead]
    opening_balance_equity_delta: Decimal


class IncompleteBalanceItemRead(BaseSchema):
    """Positive stock balance missing valid WAC valuation."""

    warehouse_id: UUID
    product_id: UUID
    on_hand_qty: Decimal
    wac_status: str


class InventoryControlReconciliationRead(BaseSchema):
    """As-of tie-out between stored opening snapshots + ledger deltas and GL 1300/1310 (A5)."""

    as_of_date: date
    cutover_date: date
    currency: str
    inventory_account_id: UUID
    inventory_account_code: str
    in_transit_account_id: UUID
    in_transit_account_code: str
    opening_on_hand_value: Decimal
    post_cutover_on_hand_delta: Decimal
    subledger_on_hand_value: Decimal
    gl_on_hand_balance: Decimal
    gl_on_hand_system_posted: Decimal
    gl_on_hand_manual_or_other: Decimal
    variance_on_hand: Decimal
    opening_in_transit_value: Decimal
    post_cutover_in_transit_delta: Decimal
    subledger_in_transit_value: Decimal
    gl_in_transit_balance: Decimal
    gl_in_transit_system_posted: Decimal
    gl_in_transit_manual_or_other: Decimal
    variance_in_transit: Decimal
    is_reconciled: bool
    valuation_complete: bool
    incomplete_balances: list[IncompleteBalanceItemRead]
