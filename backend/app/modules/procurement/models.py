"""SQLAlchemy 2.x models for Sub-Phase 3B Procurement entities."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from app.common.models import (
    AuditUserMixin,
    Base,
    JSONBType,
    SoftDeleteMixin,
    TenantScopedMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)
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


class ProcSequenceDocType(StrEnum):
    """Document numbering sequence types for Procurement."""

    REQUISITION = "requisition"
    PURCHASE_ORDER = "purchase_order"
    GOODS_RECEIPT = "goods_receipt"
    GRN_REVERSAL = "grn_reversal"


class RequisitionStatus(StrEnum):
    """Lifecycle states for a purchase requisition."""

    DRAFT = "draft"
    SUBMITTED = "submitted"
    APPROVED = "approved"
    REJECTED = "rejected"
    CONVERTED = "converted"


class PurchaseOrderStatus(StrEnum):
    """Lifecycle states for a purchase order."""

    DRAFT = "draft"
    APPROVED = "approved"
    SENT = "sent"
    PARTIALLY_RECEIVED = "partially_received"
    RECEIVED = "received"
    CANCELLED = "cancelled"
    CLOSED = "closed"


class GoodsReceiptStatus(StrEnum):
    """Lifecycle states for a goods receipt note."""

    DRAFT = "draft"
    POSTED = "posted"


class ProcNumberSequence(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Per-tenant, per-UTC-year sequential procurement document counter."""

    __tablename__ = "proc_number_sequences"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "doc_type",
            "seq_year",
            name="uq_proc_number_sequences_tenant_type_year",
        ),
        CheckConstraint(
            "doc_type IN ('requisition', 'purchase_order', 'goods_receipt', 'grn_reversal')",
            name="doc_type_valid",
        ),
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


class ProcSupplier(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Tenant-wide vendor master directory."""

    __tablename__ = "proc_suppliers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_proc_suppliers_tenant_id_id"),
        CheckConstraint(
            "payment_terms_days >= 0 AND payment_terms_days <= 365",
            name="payment_terms_days_range",
        ),
        CheckConstraint("length(currency) = 3 AND currency = upper(currency)", name="currency_iso"),
        CheckConstraint(
            "country_code IS NULL OR "
            "(length(country_code) = 2 AND country_code = upper(country_code))",
            name="country_code_iso",
        ),
        CheckConstraint("notes IS NULL OR length(notes) <= 10000", name="notes_len"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "uq_proc_suppliers_tenant_lower_code",
            "tenant_id",
            text("lower(code)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_proc_suppliers_tenant_active_name",
            "tenant_id",
            "is_active",
            "name",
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
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    legal_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    website: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contact_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    contact_phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    address: Mapped[dict[str, object] | None] = mapped_column(JSONBType, nullable=True)
    payment_terms_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    payment_terms_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    tax_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tax_registration_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    state_code: Mapped[str | None] = mapped_column(String(16), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class ProcRequisition(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Internal purchase requisition (`PR-YYYY-NNNNNN`)."""

    __tablename__ = "proc_requisitions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_proc_requisitions_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "requester_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_proc_requisitions_tenant_requester",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["inv_warehouses.tenant_id", "inv_warehouses.id"],
            name="fk_proc_requisitions_tenant_warehouse",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "approved_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_proc_requisitions_tenant_approver",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "rejected_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_proc_requisitions_tenant_rejecter",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "status IN ('draft', 'submitted', 'approved', 'rejected', 'converted')",
            name="status_valid",
        ),
        CheckConstraint("length(currency) = 3 AND currency = upper(currency)", name="currency_iso"),
        CheckConstraint(
            "estimated_total >= 0 AND estimated_total <= 9999999999999999.99",
            name="estimated_total_range",
        ),
        CheckConstraint(
            "justification IS NULL OR length(justification) <= 10000",
            name="justification_len",
        ),
        CheckConstraint(
            "(status = 'rejected' AND rejection_reason IS NOT NULL) OR (status <> 'rejected')",
            name="rejected_requires_reason",
        ),
        CheckConstraint(
            "(status IN ('approved', 'converted') AND approved_at IS NOT NULL "
            "AND approved_by_membership_id IS NOT NULL) "
            "OR (status NOT IN ('approved', 'converted'))",
            name="approved_requires_actor",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "uq_proc_requisitions_tenant_number",
            "tenant_id",
            "pr_number",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_proc_requisitions_tenant_status_requester",
            "tenant_id",
            "status",
            "requester_membership_id",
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
    pr_number: Mapped[str] = mapped_column(String(32), nullable=False)
    requester_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    warehouse_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=RequisitionStatus.DRAFT.value
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    needed_by_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    justification: Mapped[str | None] = mapped_column(Text, nullable=True)
    estimated_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rejected_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    rejection_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    converted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class ProcRequisitionLine(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Line item under a purchase requisition."""

    __tablename__ = "proc_requisition_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_proc_requisition_lines_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "requisition_id",
            "line_number",
            name="uq_proc_requisition_lines_tenant_line_no",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "requisition_id"],
            ["proc_requisitions.tenant_id", "proc_requisitions.id"],
            name="fk_proc_requisition_lines_tenant_req",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_proc_requisition_lines_tenant_product",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "suggested_supplier_id"],
            ["proc_suppliers.tenant_id", "proc_suppliers.id"],
            name="fk_proc_requisition_lines_tenant_supplier",
            ondelete="RESTRICT",
        ),
        CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        CheckConstraint("product_type_snapshot IN ('good', 'service')", name="product_type_valid"),
        CheckConstraint("quantity > 0 AND quantity <= 1000000", name="quantity_range"),
        CheckConstraint(
            "estimated_unit_cost >= 0 AND estimated_unit_cost <= 9999999.9999",
            name="estimated_unit_cost_range",
        ),
        CheckConstraint(
            "line_total >= 0 AND line_total <= 9999999999999999.99",
            name="line_total_range",
        ),
        CheckConstraint("length(currency) = 3 AND currency = upper(currency)", name="currency_iso"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    requisition_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    suggested_supplier_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    sku_snapshot: Mapped[str] = mapped_column(String(64), nullable=False)
    name_snapshot: Mapped[str] = mapped_column(String(160), nullable=False)
    product_type_snapshot: Mapped[str] = mapped_column(String(24), nullable=False)
    unit_of_measure: Mapped[str] = mapped_column(String(24), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    estimated_unit_cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=Decimal("0.0000")
    )
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)


class ProcPurchaseOrder(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Supplier purchase order (`PO-YYYY-NNNNNN`)."""

    __tablename__ = "proc_purchase_orders"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_proc_purchase_orders_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "supplier_id"],
            ["proc_suppliers.tenant_id", "proc_suppliers.id"],
            name="fk_proc_purchase_orders_tenant_supplier",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "requisition_id"],
            ["proc_requisitions.tenant_id", "proc_requisitions.id"],
            name="fk_proc_purchase_orders_tenant_req",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["inv_warehouses.tenant_id", "inv_warehouses.id"],
            name="fk_proc_purchase_orders_tenant_warehouse",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "creator_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_proc_purchase_orders_tenant_creator",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "approved_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_proc_purchase_orders_tenant_approver",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "status IN ('draft', 'approved', 'sent', 'partially_received', "
            "'received', 'cancelled', 'closed')",
            name="status_valid",
        ),
        CheckConstraint("length(currency) = 3 AND currency = upper(currency)", name="currency_iso"),
        CheckConstraint(
            "payment_terms_days >= 0 AND payment_terms_days <= 365",
            name="payment_terms_days_range",
        ),
        CheckConstraint(
            "subtotal_amount >= 0 AND discount_total >= 0 AND grand_total >= 0 "
            "AND discount_total <= subtotal_amount "
            "AND grand_total = subtotal_amount - discount_total",
            name="totals_consistent",
        ),
        CheckConstraint(
            "(status IN ('approved', 'sent', 'partially_received', 'received') "
            "AND approved_at IS NOT NULL AND approved_by_membership_id IS NOT NULL) "
            "OR (status IN ('draft', 'cancelled', 'closed'))",
            name="approved_requires_actor",
        ),
        CheckConstraint("notes IS NULL OR length(notes) <= 10000", name="notes_len"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "uq_proc_purchase_orders_tenant_number",
            "tenant_id",
            "po_number",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_proc_purchase_orders_tenant_req",
            "tenant_id",
            "requisition_id",
            unique=True,
            postgresql_where=text(
                "requisition_id IS NOT NULL AND status <> 'cancelled' AND deleted_at IS NULL"
            ),
            sqlite_where=text(
                "requisition_id IS NOT NULL AND status <> 'cancelled' AND deleted_at IS NULL"
            ),
        ),
        Index(
            "ix_proc_purchase_orders_tenant_status_creator",
            "tenant_id",
            "status",
            "creator_membership_id",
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
    po_number: Mapped[str] = mapped_column(String(32), nullable=False)
    supplier_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    requisition_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    warehouse_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    creator_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=PurchaseOrderStatus.DRAFT.value
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    payment_terms_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    expected_delivery_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    subtotal_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    discount_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    grand_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancellation_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class ProcPurchaseOrderLine(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Line item under a purchase order."""

    __tablename__ = "proc_purchase_order_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_proc_purchase_order_lines_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "purchase_order_id",
            "line_number",
            name="uq_proc_purchase_order_lines_tenant_line_no",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "purchase_order_id"],
            ["proc_purchase_orders.tenant_id", "proc_purchase_orders.id"],
            name="fk_proc_purchase_order_lines_tenant_po",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "requisition_line_id"],
            ["proc_requisition_lines.tenant_id", "proc_requisition_lines.id"],
            name="fk_proc_purchase_order_lines_tenant_req_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_proc_purchase_order_lines_tenant_product",
            ondelete="RESTRICT",
        ),
        CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        CheckConstraint("product_type_snapshot IN ('good', 'service')", name="product_type_valid"),
        CheckConstraint("quantity > 0 AND quantity <= 1000000", name="quantity_range"),
        CheckConstraint("received_qty >= 0", name="received_qty_non_negative"),
        CheckConstraint(
            "over_receipt_tolerance_pct >= 0 AND over_receipt_tolerance_pct <= 100",
            name="over_receipt_tolerance_range",
        ),
        CheckConstraint(
            "received_qty <= round(quantity * (1 + over_receipt_tolerance_pct / 100.0), 4)",
            name="received_qty_tolerance",
        ),
        CheckConstraint(
            "product_type_snapshot = 'good' OR received_qty = 0",
            name="service_not_receivable",
        ),
        CheckConstraint("unit_cost >= 0 AND unit_cost <= 9999999.9999", name="unit_cost_range"),
        CheckConstraint("discount_pct >= 0 AND discount_pct <= 100", name="discount_pct_range"),
        CheckConstraint(
            "line_total >= 0 AND line_total <= 9999999999999999.99",
            name="line_total_range",
        ),
        CheckConstraint("length(currency) = 3 AND currency = upper(currency)", name="currency_iso"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    requisition_line_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    sku_snapshot: Mapped[str] = mapped_column(String(64), nullable=False)
    name_snapshot: Mapped[str] = mapped_column(String(160), nullable=False)
    product_type_snapshot: Mapped[str] = mapped_column(String(24), nullable=False)
    unit_of_measure: Mapped[str] = mapped_column(String(24), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    received_qty: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=Decimal("0.0000")
    )
    over_receipt_tolerance_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00")
    )
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    discount_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00")
    )
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)


class ProcGoodsReceipt(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Goods Receipt Note (`GRN-YYYY-NNNNNN`) receiving PO lines into 3A inventory."""

    __tablename__ = "proc_goods_receipts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_proc_goods_receipts_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "purchase_order_id"],
            ["proc_purchase_orders.tenant_id", "proc_purchase_orders.id"],
            name="fk_proc_goods_receipts_tenant_po",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "supplier_id"],
            ["proc_suppliers.tenant_id", "proc_suppliers.id"],
            name="fk_proc_goods_receipts_tenant_supplier",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["inv_warehouses.tenant_id", "inv_warehouses.id"],
            name="fk_proc_goods_receipts_tenant_warehouse",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "receiver_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_proc_goods_receipts_tenant_receiver",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "posted_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_proc_goods_receipts_tenant_poster",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_proc_goods_receipts_tenant_je",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "pre_cutover_gl_status IS NULL OR "
            "pre_cutover_gl_status IN ('opening_seeded', 'legacy_unposted')",
            name="proc_grn_pre_cutover_gl_status_valid",
        ),
        CheckConstraint("status IN ('draft', 'posted')", name="status_valid"),
        CheckConstraint(
            "(status = 'posted' AND posted_at IS NOT NULL AND posted_by_membership_id IS NOT NULL) "
            "OR (status = 'draft')",
            name="posted_requires_actor",
        ),
        CheckConstraint("notes IS NULL OR length(notes) <= 10000", name="notes_len"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "uq_proc_goods_receipts_tenant_number",
            "tenant_id",
            "grn_number",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_proc_goods_receipts_tenant_po_status",
            "tenant_id",
            "purchase_order_id",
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
    grn_number: Mapped[str] = mapped_column(String(32), nullable=False)
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    supplier_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    warehouse_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    receiver_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=GoodsReceiptStatus.DRAFT.value
    )
    supplier_delivery_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    received_date: Mapped[date] = mapped_column(Date, nullable=False)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    posted_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    pre_cutover_gl_status: Mapped[str | None] = mapped_column(String(24), nullable=True)


class ProcGoodsReceiptLine(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Line item under a goods receipt note."""

    __tablename__ = "proc_goods_receipt_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_proc_goods_receipt_lines_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "goods_receipt_id",
            "line_number",
            name="uq_proc_goods_receipt_lines_tenant_line_no",
        ),
        UniqueConstraint(
            "tenant_id",
            "goods_receipt_id",
            "po_line_id",
            name="uq_proc_goods_receipt_lines_tenant_po_line",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "goods_receipt_id"],
            ["proc_goods_receipts.tenant_id", "proc_goods_receipts.id"],
            name="fk_proc_goods_receipt_lines_tenant_grn",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "po_line_id"],
            ["proc_purchase_order_lines.tenant_id", "proc_purchase_order_lines.id"],
            name="fk_proc_goods_receipt_lines_tenant_po_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_proc_goods_receipt_lines_tenant_product",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "ledger_entry_id"],
            ["inv_stock_ledger.tenant_id", "inv_stock_ledger.id"],
            name="fk_proc_goods_receipt_lines_tenant_ledger",
            ondelete="RESTRICT",
        ),
        CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        CheckConstraint(
            "quantity_received > 0 AND quantity_received <= 1000000",
            name="quantity_received_range",
        ),
        CheckConstraint(
            "returned_qty >= 0 AND returned_qty <= quantity_received",
            name="returned_qty_range",
        ),
        CheckConstraint("unit_cost >= 0 AND unit_cost <= 9999999.9999", name="unit_cost_range"),
        CheckConstraint("length(currency) = 3 AND currency = upper(currency)", name="currency_iso"),
        CheckConstraint(
            "grni_credit_amount IS NULL OR grni_credit_amount >= 0",
            name="grni_credit_amount_nn",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    goods_receipt_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    po_line_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    sku_snapshot: Mapped[str] = mapped_column(String(64), nullable=False)
    name_snapshot: Mapped[str] = mapped_column(String(160), nullable=False)
    unit_of_measure: Mapped[str] = mapped_column(String(24), nullable=False)
    quantity_received: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    returned_qty: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=Decimal("0.0000")
    )
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    ledger_entry_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    # Phase 3D-2b / approved 3D-2a prerequisite: persisted GRNI credit at post-cutover receipt.
    grni_credit_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)


class ProcGoodsReceiptReversal(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Append-only Return-to-Supplier reversal document (`RTS-YYYY-NNNNNN`)."""

    __tablename__ = "proc_goods_receipt_reversals"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_proc_goods_receipt_reversals_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "reversal_number",
            name="uq_proc_goods_receipt_reversals_tenant_number",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "goods_receipt_id"],
            ["proc_goods_receipts.tenant_id", "proc_goods_receipts.id"],
            name="fk_proc_grn_reversals_tenant_grn",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "purchase_order_id"],
            ["proc_purchase_orders.tenant_id", "proc_purchase_orders.id"],
            name="fk_proc_grn_reversals_tenant_po",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["inv_warehouses.tenant_id", "inv_warehouses.id"],
            name="fk_proc_grn_reversals_tenant_warehouse",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "actor_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_proc_grn_reversals_tenant_actor",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_proc_grn_reversals_tenant_je",
            ondelete="RESTRICT",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    reversal_number: Mapped[str] = mapped_column(String(32), nullable=False)
    goods_receipt_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    warehouse_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    actor_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    posted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )


class ProcGoodsReceiptReversalLine(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Append-only line under a Return-to-Supplier GRN reversal."""

    __tablename__ = "proc_goods_receipt_reversal_lines"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "id", name="uq_proc_goods_receipt_reversal_lines_tenant_id_id"
        ),
        UniqueConstraint(
            "tenant_id",
            "reversal_id",
            "line_number",
            name="uq_proc_grn_reversal_lines_tenant_line_no",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "reversal_id"],
            ["proc_goods_receipt_reversals.tenant_id", "proc_goods_receipt_reversals.id"],
            name="fk_proc_grn_reversal_lines_tenant_rev",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "grn_line_id"],
            ["proc_goods_receipt_lines.tenant_id", "proc_goods_receipt_lines.id"],
            name="fk_proc_grn_reversal_lines_tenant_grn_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "po_line_id"],
            ["proc_purchase_order_lines.tenant_id", "proc_purchase_order_lines.id"],
            name="fk_proc_grn_reversal_lines_tenant_po_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_proc_grn_reversal_lines_tenant_product",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "ledger_entry_id"],
            ["inv_stock_ledger.tenant_id", "inv_stock_ledger.id"],
            name="fk_proc_grn_reversal_lines_tenant_ledger",
            ondelete="RESTRICT",
        ),
        CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        CheckConstraint(
            "quantity_returned > 0 AND quantity_returned <= 1000000",
            name="quantity_returned_range",
        ),
        CheckConstraint(
            "commercial_unit_cost >= 0 AND commercial_unit_cost <= 9999999.9999",
            name="commercial_unit_cost_range",
        ),
        CheckConstraint("length(currency) = 3 AND currency = upper(currency)", name="currency_iso"),
        CheckConstraint(
            "valuation_unit_cost IS NULL OR "
            "(valuation_unit_cost >= 0 AND valuation_unit_cost <= 9999999.9999)",
            name="valuation_unit_cost_range",
        ),
        CheckConstraint(
            "valuation_currency IS NULL OR "
            "(length(valuation_currency) = 3 AND valuation_currency = upper(valuation_currency))",
            name="valuation_currency_iso",
        ),
        CheckConstraint(
            "valuation_unit_cost IS NULL OR valuation_currency IS NOT NULL",
            name="valuation_cost_currency",
        ),
        CheckConstraint(
            "return_attribution IS NULL OR "
            "return_attribution IN ('auto', 'unseeded', 'opening_seeded', 'already_billed')",
            name="return_attribution_valid",
        ),
        CheckConstraint(
            "(grni_qty_reversed IS NULL AND legacy_qty_reversed IS NULL "
            "AND billed_qty_returned IS NULL AND grni_debit_amount IS NULL "
            "AND billed_grni_debit_amount IS NULL AND legacy_adj_debit_amount IS NULL) OR "
            "(grni_qty_reversed IS NOT NULL AND legacy_qty_reversed IS NOT NULL "
            "AND billed_qty_returned IS NOT NULL AND grni_debit_amount IS NOT NULL "
            "AND billed_grni_debit_amount IS NOT NULL AND legacy_adj_debit_amount IS NOT NULL "
            "AND grni_qty_reversed >= 0 AND legacy_qty_reversed >= 0 "
            "AND billed_qty_returned >= 0 AND grni_debit_amount >= 0 "
            "AND billed_grni_debit_amount >= 0 AND legacy_adj_debit_amount >= 0 "
            "AND billed_grni_debit_amount <= grni_debit_amount "
            "AND grni_qty_reversed + legacy_qty_reversed + billed_qty_returned = "
            "quantity_returned)",
            name="grni_alloc_consistent",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    reversal_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    grn_line_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    po_line_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity_returned: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    commercial_unit_cost: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    valuation_unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    valuation_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    ledger_entry_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    # Phase 3D-2b / approved 3D-2a prerequisite: persisted RTS allocation on INSERT (append-only).
    return_attribution: Mapped[str | None] = mapped_column(String(24), nullable=True)
    grni_qty_reversed: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    legacy_qty_reversed: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    billed_qty_returned: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    grni_debit_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    billed_grni_debit_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    legacy_adj_debit_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
