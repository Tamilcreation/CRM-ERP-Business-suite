"""SQLAlchemy 2.x models for Sub-Phase 3A Inventory Core entities."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import (
    AuditUserMixin,
    Base,
    JSONBType,
    SoftDeleteMixin,
    TenantScopedMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class InvSequenceDocType(StrEnum):
    """Document numbering sequence types for Inventory."""

    TRANSFER = "transfer"
    ADJUSTMENT = "adjustment"


class StockMovementType(StrEnum):
    """Append-only stock ledger movement discriminators."""

    OPENING_BALANCE = "opening_balance"
    ADJUSTMENT_IN = "adjustment_in"
    ADJUSTMENT_OUT = "adjustment_out"
    TRANSFER_OUT = "transfer_out"
    TRANSFER_IN = "transfer_in"
    TRANSFER_CANCEL_IN = "transfer_cancel_in"
    RESERVATION_FULFILL = "reservation_fulfill"
    RECEIPT = "receipt"
    RETURN_TO_SUPPLIER = "return_to_supplier"


class StockReferenceType(StrEnum):
    """Source document types referenced by stock ledger rows."""

    ADJUSTMENT = "adjustment"
    TRANSFER = "transfer"
    SALES_ORDER = "sales_order"
    OPENING = "opening"
    GOODS_RECEIPT = "goods_receipt"
    GRN_REVERSAL = "grn_reversal"


class WacStatus(StrEnum):
    """Weighted average cost validity state on per-warehouse stock balances."""

    UNINITIALIZED = "uninitialized"
    VALID = "valid"
    INCOMPLETE = "incomplete"


class ReservationStatus(StrEnum):
    """Lifecycle states for sales order stock reservations."""

    ACTIVE = "active"
    RELEASED = "released"
    FULFILLED = "fulfilled"


class TransferStatus(StrEnum):
    """Lifecycle states for inter-warehouse stock transfers."""

    DRAFT = "draft"
    IN_TRANSIT = "in_transit"
    RECEIVED = "received"
    CANCELLED = "cancelled"


class InvNumberSequence(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Per-tenant, per-UTC-year sequential inventory document counter."""

    __tablename__ = "inv_number_sequences"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "doc_type",
            "seq_year",
            name="uq_inv_number_sequences_tenant_type_year",
        ),
        CheckConstraint("doc_type IN ('transfer', 'adjustment')", name="doc_type_valid"),
        CheckConstraint("seq_year >= 2020 AND seq_year <= 9999", name="seq_year_range"),
        CheckConstraint("last_number >= 1", name="last_number_positive"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    doc_type: Mapped[str] = mapped_column(String(24), nullable=False)
    prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    seq_year: Mapped[int] = mapped_column(Integer, nullable=False)
    last_number: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class InvWarehouse(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Tenant-scoped inventory warehouse location."""

    __tablename__ = "inv_warehouses"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_inv_warehouses_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "branch_id"],
            ["branches.tenant_id", "branches.id"],
            name="fk_inv_warehouses_tenant_branch",
            ondelete="RESTRICT",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "uq_inv_warehouses_tenant_lower_code",
            "tenant_id",
            text("lower(code)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_inv_warehouses_tenant_default",
            "tenant_id",
            unique=True,
            postgresql_where=text("is_default = true AND deleted_at IS NULL"),
            sqlite_where=text("is_default = 1 AND deleted_at IS NULL"),
        ),
        Index(
            "ix_inv_warehouses_tenant_active",
            "tenant_id",
            "is_active",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    branch_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    address: Mapped[dict[str, object] | None] = mapped_column(JSONBType, nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class InvStockBalance(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """Materialized per-(warehouse, product) stock balance locked FOR UPDATE on stock mutations."""

    __tablename__ = "inv_stock_balances"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_inv_stock_balances_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "warehouse_id",
            "product_id",
            name="uq_inv_stock_balances_tenant_wh_product",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["inv_warehouses.tenant_id", "inv_warehouses.id"],
            name="fk_inv_stock_balances_tenant_warehouse",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_inv_stock_balances_tenant_product",
            ondelete="RESTRICT",
        ),
        CheckConstraint("reserved_qty >= 0", name="reserved_qty_non_negative"),
        CheckConstraint(
            "reorder_point IS NULL OR reorder_point >= 0",
            name="reorder_point_non_negative",
        ),
        CheckConstraint(
            "wac_unit_cost IS NULL OR (wac_unit_cost >= 0 AND wac_unit_cost <= 9999999.9999)",
            name="wac_unit_cost_range",
        ),
        CheckConstraint(
            "cost_currency IS NULL OR "
            "(length(cost_currency) = 3 AND cost_currency = upper(cost_currency))",
            name="cost_currency_iso",
        ),
        CheckConstraint(
            "wac_status IN ('uninitialized', 'valid', 'incomplete')",
            name="wac_status_valid",
        ),
        CheckConstraint(
            "(wac_status = 'valid' AND wac_unit_cost IS NOT NULL AND cost_currency IS NOT NULL) "
            "OR (wac_status IN ('uninitialized', 'incomplete') "
            "AND wac_unit_cost IS NULL AND cost_currency IS NULL)",
            name="wac_state_consistent",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "ix_inv_stock_balances_tenant_product_wh",
            "tenant_id",
            "product_id",
            "warehouse_id",
        ),
        Index(
            "ix_inv_stock_balances_tenant_reorder",
            "tenant_id",
            "warehouse_id",
            postgresql_where=text("reorder_point IS NOT NULL"),
            sqlite_where=text("reorder_point IS NOT NULL"),
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    warehouse_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    on_hand_qty: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=Decimal("0.0000")
    )
    reserved_qty: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=Decimal("0.0000")
    )
    reorder_point: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    wac_unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    cost_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    wac_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=WacStatus.UNINITIALIZED.value
    )
    last_movement_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class InvStockLedger(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Append-only immutable stock movement ledger."""

    __tablename__ = "inv_stock_ledger"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_inv_stock_ledger_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["inv_warehouses.tenant_id", "inv_warehouses.id"],
            name="fk_inv_stock_ledger_tenant_warehouse",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_inv_stock_ledger_tenant_product",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "actor_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_inv_stock_ledger_tenant_actor_membership",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "movement_type IN ('opening_balance', 'adjustment_in', 'adjustment_out', "
            "'transfer_out', 'transfer_in', 'transfer_cancel_in', 'reservation_fulfill', "
            "'receipt', 'return_to_supplier')",
            name="movement_type_valid",
        ),
        CheckConstraint(
            "(is_post_cutover = false) OR "
            "(value_delta IS NOT NULL AND gl_posting_date IS NOT NULL)",
            name="inv_stock_ledger_post_cutover_fields",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_inv_stock_ledger_tenant_je",
            ondelete="RESTRICT",
        ),
        CheckConstraint("quantity_delta <> 0", name="quantity_delta_non_zero"),
        CheckConstraint(
            "unit_cost IS NULL OR (unit_cost >= 0 AND unit_cost <= 9999999.9999)",
            name="unit_cost_range",
        ),
        CheckConstraint(
            "currency IS NULL OR (length(currency) = 3 AND currency = upper(currency))",
            name="currency_iso",
        ),
        CheckConstraint("unit_cost IS NULL OR currency IS NOT NULL", name="unit_cost_currency"),
        CheckConstraint(
            "reference_type IN ('adjustment', 'transfer', 'sales_order', 'opening', "
            "'goods_receipt', 'grn_reversal')",
            name="reference_type_valid",
        ),
        Index(
            "ix_inv_stock_ledger_tenant_wh_prod_occurred",
            "tenant_id",
            "warehouse_id",
            "product_id",
            text("occurred_at DESC"),
            text("id DESC"),
        ),
        Index(
            "ix_inv_stock_ledger_tenant_ref",
            "tenant_id",
            "reference_type",
            "reference_id",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    warehouse_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    movement_type: Mapped[str] = mapped_column(String(32), nullable=False)
    quantity_delta: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    balance_after: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    reference_type: Mapped[str] = mapped_column(String(32), nullable=False)
    reference_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    reference_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    actor_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    # Phase 3D-2a post-cutover valuation & GL link (NULL/false for historical rows)
    value_delta: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    gl_posting_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    is_post_cutover: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class InvStockReservation(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Stock reservation holding inventory for a confirmed sales order line."""

    __tablename__ = "inv_stock_reservations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_inv_stock_reservations_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "order_id"],
            ["sales_orders.tenant_id", "sales_orders.id"],
            name="fk_inv_stock_reservations_tenant_order",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "order_line_id"],
            ["sales_order_lines.tenant_id", "sales_order_lines.id"],
            name="fk_inv_stock_reservations_tenant_order_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["inv_warehouses.tenant_id", "inv_warehouses.id"],
            name="fk_inv_stock_reservations_tenant_warehouse",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_inv_stock_reservations_tenant_product",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "reserved_qty > 0 AND reserved_qty <= 1000000",
            name="reserved_qty_range",
        ),
        CheckConstraint(
            "status IN ('active', 'released', 'fulfilled')",
            name="status_valid",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "uq_inv_stock_reservations_active_line_wh",
            "tenant_id",
            "order_line_id",
            "warehouse_id",
            unique=True,
            postgresql_where=text("status = 'active' AND deleted_at IS NULL"),
            sqlite_where=text("status = 'active' AND deleted_at IS NULL"),
        ),
        Index(
            "ix_inv_stock_reservations_tenant_order",
            "tenant_id",
            "order_id",
            "status",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_inv_stock_reservations_tenant_wh_prod",
            "tenant_id",
            "warehouse_id",
            "product_id",
            "status",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    order_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    order_line_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    warehouse_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    reserved_qty: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=ReservationStatus.ACTIVE.value
    )
    released_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class InvStockTransfer(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Inter-warehouse stock transfer header (`TRF-YYYY-NNNNNN`)."""

    __tablename__ = "inv_stock_transfers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_inv_stock_transfers_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "source_warehouse_id"],
            ["inv_warehouses.tenant_id", "inv_warehouses.id"],
            name="fk_inv_stock_transfers_tenant_source_wh",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "destination_warehouse_id"],
            ["inv_warehouses.tenant_id", "inv_warehouses.id"],
            name="fk_inv_stock_transfers_tenant_dest_wh",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "dispatch_journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_inv_stock_transfers_tenant_disp_je",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "receive_journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_inv_stock_transfers_tenant_recv_je",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "cancel_journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_inv_stock_transfers_tenant_cncl_je",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "source_warehouse_id <> destination_warehouse_id",
            name="distinct_warehouses",
        ),
        CheckConstraint(
            "status IN ('draft', 'in_transit', 'received', 'cancelled')",
            name="status_valid",
        ),
        CheckConstraint("notes IS NULL OR length(notes) <= 10000", name="notes_len"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "uq_inv_stock_transfers_tenant_number",
            "tenant_id",
            "transfer_number",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_inv_stock_transfers_tenant_status",
            "tenant_id",
            "status",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    transfer_number: Mapped[str] = mapped_column(String(32), nullable=False)
    source_warehouse_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    destination_warehouse_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=TransferStatus.DRAFT.value
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    dispatch_journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    receive_journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    cancel_journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )


class InvStockTransferLine(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Line item under an inter-warehouse stock transfer."""

    __tablename__ = "inv_stock_transfer_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_inv_stock_transfer_lines_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "transfer_id",
            "line_number",
            name="uq_inv_stock_transfer_lines_tenant_line_no",
        ),
        UniqueConstraint(
            "tenant_id",
            "transfer_id",
            "product_id",
            name="uq_inv_stock_transfer_lines_tenant_product",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "transfer_id"],
            ["inv_stock_transfers.tenant_id", "inv_stock_transfers.id"],
            name="fk_inv_stock_transfer_lines_tenant_transfer",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_inv_stock_transfer_lines_tenant_product",
            ondelete="RESTRICT",
        ),
        CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        CheckConstraint("quantity > 0 AND quantity <= 1000000", name="quantity_range"),
        CheckConstraint(
            "unit_cost IS NULL OR (unit_cost >= 0 AND unit_cost <= 9999999.9999)",
            name="unit_cost_range",
        ),
        CheckConstraint(
            "currency IS NULL OR (length(currency) = 3 AND currency = upper(currency))",
            name="currency_iso",
        ),
        CheckConstraint("unit_cost IS NULL OR currency IS NOT NULL", name="unit_cost_currency"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    transfer_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
