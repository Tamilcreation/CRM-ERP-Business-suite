"""SQLAlchemy 2.x immutable snapshot models for Sub-Phase 3D-2a Inventory-to-GL cutover."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import Base, TenantScopedMixin, UUIDPrimaryKeyMixin


class OpeningGrnLineStatus(StrEnum):
    """Frozen cutover classification for pre-cutover posted GRN lines (A6)."""

    OPENING_SEEDED = "opening_seeded"
    LEGACY_UNPOSTED = "legacy_unposted"


class InvGlOpeningSnapshot(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Frozen per-(warehouse, product) on-hand stock valuation snapshot at cutover (A5)."""

    __tablename__ = "inv_gl_opening_snapshots"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_inv_gl_opening_snap_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "warehouse_id",
            "product_id",
            name="uq_inv_gl_opening_snap_tenant_wh_prod",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["inv_warehouses.tenant_id", "inv_warehouses.id"],
            name="fk_inv_gl_opening_snap_tenant_wh",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_inv_gl_opening_snap_tenant_prod",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_inv_gl_opening_snap_tenant_je",
            ondelete="RESTRICT",
        ),
        CheckConstraint("on_hand_qty >= 0", name="ck_inv_gl_opening_snap_qty_nn"),
        CheckConstraint("wac_unit_cost >= 0", name="ck_inv_gl_opening_snap_cost_nn"),
        CheckConstraint("value_amount >= 0", name="ck_inv_gl_opening_snap_val_nn"),
        CheckConstraint(
            "length(cost_currency) = 3 AND cost_currency = upper(cost_currency)",
            name="ck_inv_gl_opening_snap_curr_iso",
        ),
        Index("ix_inv_gl_opening_snapshots_tenant_date", "tenant_id", "cutover_date"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    warehouse_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    cutover_date: Mapped[date] = mapped_column(Date, nullable=False)
    on_hand_qty: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    wac_unit_cost: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    value_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    cost_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)


class InvGlInTransitSnapshot(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Frozen per-transfer-line in-transit valuation snapshot at cutover."""

    __tablename__ = "inv_gl_in_transit_snapshots"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_inv_gl_it_snap_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "transfer_line_id",
            name="uq_inv_gl_it_snap_tenant_line",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "transfer_id"],
            ["inv_stock_transfers.tenant_id", "inv_stock_transfers.id"],
            name="fk_inv_gl_it_snap_tenant_trf",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "transfer_line_id"],
            ["inv_stock_transfer_lines.tenant_id", "inv_stock_transfer_lines.id"],
            name="fk_inv_gl_it_snap_tenant_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_inv_gl_it_snap_tenant_prod",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_inv_gl_it_snap_tenant_je",
            ondelete="RESTRICT",
        ),
        CheckConstraint("quantity > 0", name="ck_inv_gl_it_snap_qty_pos"),
        CheckConstraint("unit_cost >= 0", name="ck_inv_gl_it_snap_cost_nn"),
        CheckConstraint("value_amount >= 0", name="ck_inv_gl_it_snap_val_nn"),
        CheckConstraint(
            "length(cost_currency) = 3 AND cost_currency = upper(cost_currency)",
            name="ck_inv_gl_it_snap_curr_iso",
        ),
        Index("ix_inv_gl_in_transit_snapshots_tenant_date", "tenant_id", "cutover_date"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    transfer_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    transfer_line_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    cutover_date: Mapped[date] = mapped_column(Date, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    value_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    cost_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)


class InvGlOpeningGrnLine(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Frozen pre-cutover GRN line classification (`opening_seeded` / `legacy_unposted`) (A6)."""

    __tablename__ = "inv_gl_opening_grn_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_inv_gl_open_grn_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "grn_line_id",
            name="uq_inv_gl_open_grn_tenant_line",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "goods_receipt_id"],
            ["proc_goods_receipts.tenant_id", "proc_goods_receipts.id"],
            name="fk_inv_gl_open_grn_tenant_grn",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "grn_line_id"],
            ["proc_goods_receipt_lines.tenant_id", "proc_goods_receipt_lines.id"],
            name="fk_inv_gl_open_grn_tenant_grn_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_inv_gl_open_grn_tenant_je",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "status IN ('opening_seeded', 'legacy_unposted')",
            name="ck_inv_gl_open_grn_status_valid",
        ),
        CheckConstraint("seeded_qty >= 0", name="ck_inv_gl_open_grn_qty_nn"),
        CheckConstraint("seeded_amount >= 0", name="ck_inv_gl_open_grn_amt_nn"),
        CheckConstraint(
            "(status = 'opening_seeded' AND seeded_qty > 0 AND seeded_unit_cost IS NOT NULL) "
            "OR (status = 'legacy_unposted' AND seeded_qty = 0 "
            "AND seeded_unit_cost IS NULL AND seeded_amount = 0)",
            name="ck_inv_gl_open_grn_fields_consistent",
        ),
        CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_inv_gl_open_grn_curr_iso",
        ),
        Index("ix_inv_gl_opening_grn_lines_tenant_grn", "tenant_id", "goods_receipt_id"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    goods_receipt_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    grn_line_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    cutover_date: Mapped[date] = mapped_column(Date, nullable=False)
    seeded_qty: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    seeded_unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    seeded_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
