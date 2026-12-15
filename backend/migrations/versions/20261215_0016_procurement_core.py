"""Create Sub-Phase 3B Procurement Core tables, WAC extensions, and FORCE RLS.

Revision ID: 20261215_0016
Revises: 20261214_0015
Create Date: 2026-12-15 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261215_0016"
down_revision: str | Sequence[str] | None = "20261214_0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PROC_MUTABLE_TABLES: tuple[str, ...] = (
    "proc_number_sequences",
    "proc_suppliers",
    "proc_requisitions",
    "proc_requisition_lines",
    "proc_purchase_orders",
    "proc_purchase_order_lines",
    "proc_goods_receipts",
    "proc_goods_receipt_lines",
)

_PROC_IMMUTABLE_TABLES: tuple[str, ...] = (
    "proc_goods_receipt_reversals",
    "proc_goods_receipt_reversal_lines",
)

_PROC_ALL_TABLES: tuple[str, ...] = _PROC_MUTABLE_TABLES + _PROC_IMMUTABLE_TABLES


def upgrade() -> None:
    """Create 3B Procurement tables, extend 3A/settings schemas, and enforce FORCE RLS."""
    conn = op.get_bind()

    # Preflight 1: confirm new columns and 3B tables do not already exist
    for tbl_name, col_name in (
        ("organization_settings", "allow_self_approval_procurement"),
        ("organization_settings", "default_over_receipt_tolerance_pct"),
        ("inv_stock_balances", "wac_unit_cost"),
        ("inv_stock_balances", "cost_currency"),
        ("inv_stock_balances", "wac_status"),
        ("inv_stock_transfer_lines", "unit_cost"),
        ("inv_stock_transfer_lines", "currency"),
    ):
        col_exists = conn.execute(
            sa.text(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = :table_name
                  AND column_name = :column_name
                """
            ),
            {"table_name": tbl_name, "column_name": col_name},
        ).first()
        if col_exists is not None:
            raise RuntimeError(f"Preflight failed: {tbl_name}.{col_name} already exists.")

    for tbl in _PROC_ALL_TABLES:
        exists = conn.execute(
            sa.text(
                """
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema = 'public'
                  AND table_name = :table_name
                """
            ),
            {"table_name": tbl},
        ).first()
        if exists is not None:
            raise RuntimeError(f"Preflight failed: table {tbl} already exists.")

    # 1. Extend organization_settings with procurement SoD and default over-receipt tolerance
    op.add_column(
        "organization_settings",
        sa.Column(
            "allow_self_approval_procurement",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column(
        "organization_settings",
        sa.Column(
            "default_over_receipt_tolerance_pct",
            sa.Numeric(precision=5, scale=2),
            server_default="0.00",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "default_over_receipt_tolerance_range",
        "organization_settings",
        "default_over_receipt_tolerance_pct >= 0 AND default_over_receipt_tolerance_pct <= 100",
    )

    # 2. Extend inv_stock_balances with WAC state
    op.add_column(
        "inv_stock_balances",
        sa.Column("wac_unit_cost", sa.Numeric(precision=18, scale=4), nullable=True),
    )
    op.add_column(
        "inv_stock_balances",
        sa.Column("cost_currency", sa.String(length=3), nullable=True),
    )
    op.add_column(
        "inv_stock_balances",
        sa.Column(
            "wac_status",
            sa.String(length=16),
            server_default="uninitialized",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "wac_unit_cost_range",
        "inv_stock_balances",
        "wac_unit_cost IS NULL OR (wac_unit_cost >= 0 AND wac_unit_cost <= 9999999.9999)",
    )
    op.create_check_constraint(
        "cost_currency_iso",
        "inv_stock_balances",
        "cost_currency IS NULL OR (char_length(cost_currency) = 3 AND cost_currency = upper(cost_currency))",
    )
    op.create_check_constraint(
        "wac_status_valid",
        "inv_stock_balances",
        "wac_status IN ('uninitialized', 'valid', 'incomplete')",
    )
    op.create_check_constraint(
        "wac_state_consistent",
        "inv_stock_balances",
        "(wac_status = 'valid' AND wac_unit_cost IS NOT NULL AND cost_currency IS NOT NULL) "
        "OR (wac_status IN ('uninitialized', 'incomplete') AND wac_unit_cost IS NULL AND cost_currency IS NULL)",
    )

    # 3. Extend inv_stock_transfer_lines with dispatch-time cost snapshot
    op.add_column(
        "inv_stock_transfer_lines",
        sa.Column("unit_cost", sa.Numeric(precision=18, scale=4), nullable=True),
    )
    op.add_column(
        "inv_stock_transfer_lines",
        sa.Column("currency", sa.String(length=3), nullable=True),
    )
    op.create_check_constraint(
        "unit_cost_range",
        "inv_stock_transfer_lines",
        "unit_cost IS NULL OR (unit_cost >= 0 AND unit_cost <= 9999999.9999)",
    )
    op.create_check_constraint(
        "currency_iso",
        "inv_stock_transfer_lines",
        "currency IS NULL OR (char_length(currency) = 3 AND currency = upper(currency))",
    )
    op.create_check_constraint(
        "unit_cost_currency",
        "inv_stock_transfer_lines",
        "unit_cost IS NULL OR currency IS NOT NULL",
    )

    # 4. Extend inv_stock_ledger composite FK target & movement/reference CHECK constraints
    op.create_unique_constraint(
        "uq_inv_stock_ledger_tenant_id_id",
        "inv_stock_ledger",
        ["tenant_id", "id"],
    )
    op.execute(
        "ALTER TABLE inv_stock_ledger DROP CONSTRAINT ck_inv_stock_ledger_movement_type_valid;"
    )
    op.execute(
        "ALTER TABLE inv_stock_ledger ADD CONSTRAINT ck_inv_stock_ledger_movement_type_valid "
        "CHECK (movement_type IN ('opening_balance', 'adjustment_in', 'adjustment_out', "
        "'transfer_out', 'transfer_in', 'reservation_fulfill', 'receipt', 'return_to_supplier'));"
    )
    op.execute(
        "ALTER TABLE inv_stock_ledger DROP CONSTRAINT ck_inv_stock_ledger_reference_type_valid;"
    )
    op.execute(
        "ALTER TABLE inv_stock_ledger ADD CONSTRAINT ck_inv_stock_ledger_reference_type_valid "
        "CHECK (reference_type IN ('adjustment', 'transfer', 'sales_order', 'opening', "
        "'goods_receipt', 'grn_reversal'));"
    )

    # 5. proc_number_sequences
    op.create_table(
        "proc_number_sequences",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("doc_type", sa.String(length=24), nullable=False),
        sa.Column("prefix", sa.String(length=16), nullable=False),
        sa.Column("seq_year", sa.Integer(), nullable=False),
        sa.Column("last_number", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "doc_type IN ('requisition', 'purchase_order', 'goods_receipt', 'grn_reversal')",
            name="doc_type_valid",
        ),
        sa.CheckConstraint("seq_year >= 2020 AND seq_year <= 9999", name="seq_year_range"),
        sa.CheckConstraint("last_number >= 1", name="last_number_positive"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_proc_number_sequences_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proc_number_sequences")),
        sa.UniqueConstraint(
            "tenant_id",
            "doc_type",
            "seq_year",
            name="uq_proc_number_sequences_tenant_type_year",
        ),
    )
    op.create_index(
        op.f("ix_proc_number_sequences_tenant_id"), "proc_number_sequences", ["tenant_id"]
    )

    # 6. proc_suppliers
    op.create_table(
        "proc_suppliers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("legal_name", sa.String(length=200), nullable=True),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("phone", sa.String(length=40), nullable=True),
        sa.Column("website", sa.String(length=255), nullable=True),
        sa.Column("contact_name", sa.String(length=120), nullable=True),
        sa.Column("contact_email", sa.String(length=320), nullable=True),
        sa.Column("contact_phone", sa.String(length=40), nullable=True),
        sa.Column("address", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("payment_terms_days", sa.Integer(), server_default="30", nullable=False),
        sa.Column("payment_terms_label", sa.String(length=64), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("tax_id", sa.String(length=64), nullable=True),
        sa.Column("tax_registration_type", sa.String(length=32), nullable=True),
        sa.Column("country_code", sa.String(length=2), nullable=True),
        sa.Column("state_code", sa.String(length=16), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "payment_terms_days >= 0 AND payment_terms_days <= 365",
            name="payment_terms_days_range",
        ),
        sa.CheckConstraint(
            "char_length(currency) = 3 AND currency = upper(currency)", name="currency_iso"
        ),
        sa.CheckConstraint(
            "country_code IS NULL OR (char_length(country_code) = 2 AND country_code = upper(country_code))",
            name="country_code_iso",
        ),
        sa.CheckConstraint("notes IS NULL OR char_length(notes) <= 10000", name="notes_len"),
        sa.CheckConstraint("version >= 1", name="version_positive"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_proc_suppliers_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proc_suppliers")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_proc_suppliers_tenant_id_id"),
    )
    op.create_index(op.f("ix_proc_suppliers_tenant_id"), "proc_suppliers", ["tenant_id"])
    op.create_index(
        "uq_proc_suppliers_tenant_lower_code",
        "proc_suppliers",
        ["tenant_id", sa.text("lower(code)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_proc_suppliers_tenant_active_name",
        "proc_suppliers",
        ["tenant_id", "is_active", "name"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 7. proc_requisitions & proc_requisition_lines
    op.create_table(
        "proc_requisitions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("pr_number", sa.String(length=32), nullable=False),
        sa.Column("requester_membership_id", sa.Uuid(), nullable=False),
        sa.Column("warehouse_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=24), server_default="draft", nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("needed_by_date", sa.Date(), nullable=True),
        sa.Column("justification", sa.Text(), nullable=True),
        sa.Column(
            "estimated_total",
            sa.Numeric(precision=18, scale=2),
            server_default="0.00",
            nullable=False,
        ),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by_membership_id", sa.Uuid(), nullable=True),
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejected_by_membership_id", sa.Uuid(), nullable=True),
        sa.Column("rejection_reason", sa.String(length=500), nullable=True),
        sa.Column("converted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('draft', 'submitted', 'approved', 'rejected', 'converted')",
            name="status_valid",
        ),
        sa.CheckConstraint(
            "char_length(currency) = 3 AND currency = upper(currency)", name="currency_iso"
        ),
        sa.CheckConstraint(
            "estimated_total >= 0 AND estimated_total <= 9999999999999999.99",
            name="estimated_total_range",
        ),
        sa.CheckConstraint(
            "justification IS NULL OR char_length(justification) <= 10000",
            name="justification_len",
        ),
        sa.CheckConstraint(
            "(status = 'rejected' AND rejection_reason IS NOT NULL) OR (status <> 'rejected')",
            name="rejected_requires_reason",
        ),
        sa.CheckConstraint(
            "(status IN ('approved', 'converted') AND approved_at IS NOT NULL "
            "AND approved_by_membership_id IS NOT NULL) "
            "OR (status NOT IN ('approved', 'converted'))",
            name="approved_requires_actor",
        ),
        sa.CheckConstraint("version >= 1", name="version_positive"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_proc_requisitions_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "requester_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_proc_requisitions_tenant_requester",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["inv_warehouses.tenant_id", "inv_warehouses.id"],
            name="fk_proc_requisitions_tenant_warehouse",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "approved_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_proc_requisitions_tenant_approver",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "rejected_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_proc_requisitions_tenant_rejecter",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proc_requisitions")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_proc_requisitions_tenant_id_id"),
    )
    op.create_index(op.f("ix_proc_requisitions_tenant_id"), "proc_requisitions", ["tenant_id"])
    op.create_index(
        "uq_proc_requisitions_tenant_number",
        "proc_requisitions",
        ["tenant_id", "pr_number"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_proc_requisitions_tenant_status_requester",
        "proc_requisitions",
        ["tenant_id", "status", "requester_membership_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    op.create_table(
        "proc_requisition_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("requisition_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("suggested_supplier_id", sa.Uuid(), nullable=True),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("sku_snapshot", sa.String(length=64), nullable=False),
        sa.Column("name_snapshot", sa.String(length=160), nullable=False),
        sa.Column("product_type_snapshot", sa.String(length=24), nullable=False),
        sa.Column("unit_of_measure", sa.String(length=24), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column(
            "estimated_unit_cost",
            sa.Numeric(precision=18, scale=4),
            server_default="0.0000",
            nullable=False,
        ),
        sa.Column("line_total", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("notes", sa.String(length=500), nullable=True),
        sa.CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        sa.CheckConstraint(
            "product_type_snapshot IN ('good', 'service')", name="product_type_valid"
        ),
        sa.CheckConstraint("quantity > 0 AND quantity <= 1000000", name="quantity_range"),
        sa.CheckConstraint(
            "estimated_unit_cost >= 0 AND estimated_unit_cost <= 9999999.9999",
            name="estimated_unit_cost_range",
        ),
        sa.CheckConstraint(
            "line_total >= 0 AND line_total <= 9999999999999999.99",
            name="line_total_range",
        ),
        sa.CheckConstraint(
            "char_length(currency) = 3 AND currency = upper(currency)", name="currency_iso"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_proc_requisition_lines_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "requisition_id"],
            ["proc_requisitions.tenant_id", "proc_requisitions.id"],
            name="fk_proc_requisition_lines_tenant_req",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_proc_requisition_lines_tenant_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "suggested_supplier_id"],
            ["proc_suppliers.tenant_id", "proc_suppliers.id"],
            name="fk_proc_requisition_lines_tenant_supplier",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proc_requisition_lines")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_proc_requisition_lines_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "requisition_id",
            "line_number",
            name="uq_proc_requisition_lines_tenant_line_no",
        ),
    )
    op.create_index(
        op.f("ix_proc_requisition_lines_tenant_id"), "proc_requisition_lines", ["tenant_id"]
    )

    # 8. proc_purchase_orders & proc_purchase_order_lines
    op.create_table(
        "proc_purchase_orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("po_number", sa.String(length=32), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("requisition_id", sa.Uuid(), nullable=True),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("creator_membership_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="draft", nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("payment_terms_days", sa.Integer(), server_default="30", nullable=False),
        sa.Column("expected_delivery_date", sa.Date(), nullable=True),
        sa.Column(
            "subtotal_amount",
            sa.Numeric(precision=18, scale=2),
            server_default="0.00",
            nullable=False,
        ),
        sa.Column(
            "discount_total",
            sa.Numeric(precision=18, scale=2),
            server_default="0.00",
            nullable=False,
        ),
        sa.Column(
            "grand_total",
            sa.Numeric(precision=18, scale=2),
            server_default="0.00",
            nullable=False,
        ),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by_membership_id", sa.Uuid(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_reason", sa.String(length=255), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancellation_reason", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('draft', 'approved', 'sent', 'partially_received', "
            "'received', 'cancelled', 'closed')",
            name="status_valid",
        ),
        sa.CheckConstraint(
            "char_length(currency) = 3 AND currency = upper(currency)", name="currency_iso"
        ),
        sa.CheckConstraint(
            "payment_terms_days >= 0 AND payment_terms_days <= 365",
            name="payment_terms_days_range",
        ),
        sa.CheckConstraint(
            "subtotal_amount >= 0 AND discount_total >= 0 AND grand_total >= 0 "
            "AND discount_total <= subtotal_amount "
            "AND grand_total = subtotal_amount - discount_total",
            name="totals_consistent",
        ),
        sa.CheckConstraint(
            "(status IN ('approved', 'sent', 'partially_received', 'received') "
            "AND approved_at IS NOT NULL AND approved_by_membership_id IS NOT NULL) "
            "OR (status IN ('draft', 'cancelled', 'closed'))",
            name="approved_requires_actor",
        ),
        sa.CheckConstraint("notes IS NULL OR char_length(notes) <= 10000", name="notes_len"),
        sa.CheckConstraint("version >= 1", name="version_positive"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_proc_purchase_orders_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "supplier_id"],
            ["proc_suppliers.tenant_id", "proc_suppliers.id"],
            name="fk_proc_purchase_orders_tenant_supplier",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "requisition_id"],
            ["proc_requisitions.tenant_id", "proc_requisitions.id"],
            name="fk_proc_purchase_orders_tenant_req",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["inv_warehouses.tenant_id", "inv_warehouses.id"],
            name="fk_proc_purchase_orders_tenant_warehouse",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "creator_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_proc_purchase_orders_tenant_creator",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "approved_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_proc_purchase_orders_tenant_approver",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proc_purchase_orders")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_proc_purchase_orders_tenant_id_id"),
    )
    op.create_index(
        op.f("ix_proc_purchase_orders_tenant_id"), "proc_purchase_orders", ["tenant_id"]
    )
    op.create_index(
        "uq_proc_purchase_orders_tenant_number",
        "proc_purchase_orders",
        ["tenant_id", "po_number"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "uq_proc_purchase_orders_tenant_req",
        "proc_purchase_orders",
        ["tenant_id", "requisition_id"],
        unique=True,
        postgresql_where=sa.text(
            "requisition_id IS NOT NULL AND status <> 'cancelled' AND deleted_at IS NULL"
        ),
    )
    op.create_index(
        "ix_proc_purchase_orders_tenant_status_creator",
        "proc_purchase_orders",
        ["tenant_id", "status", "creator_membership_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    op.create_table(
        "proc_purchase_order_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("purchase_order_id", sa.Uuid(), nullable=False),
        sa.Column("requisition_line_id", sa.Uuid(), nullable=True),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("sku_snapshot", sa.String(length=64), nullable=False),
        sa.Column("name_snapshot", sa.String(length=160), nullable=False),
        sa.Column("product_type_snapshot", sa.String(length=24), nullable=False),
        sa.Column("unit_of_measure", sa.String(length=24), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column(
            "received_qty",
            sa.Numeric(precision=18, scale=4),
            server_default="0.0000",
            nullable=False,
        ),
        sa.Column(
            "over_receipt_tolerance_pct",
            sa.Numeric(precision=5, scale=2),
            server_default="0.00",
            nullable=False,
        ),
        sa.Column("unit_cost", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column(
            "discount_pct",
            sa.Numeric(precision=5, scale=2),
            server_default="0.00",
            nullable=False,
        ),
        sa.Column("line_total", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        sa.CheckConstraint(
            "product_type_snapshot IN ('good', 'service')", name="product_type_valid"
        ),
        sa.CheckConstraint("quantity > 0 AND quantity <= 1000000", name="quantity_range"),
        sa.CheckConstraint("received_qty >= 0", name="received_qty_non_negative"),
        sa.CheckConstraint(
            "over_receipt_tolerance_pct >= 0 AND over_receipt_tolerance_pct <= 100",
            name="over_receipt_tolerance_range",
        ),
        sa.CheckConstraint(
            "received_qty <= round(quantity * (1 + over_receipt_tolerance_pct / 100.0), 4)",
            name="received_qty_tolerance",
        ),
        sa.CheckConstraint(
            "product_type_snapshot = 'good' OR received_qty = 0",
            name="service_not_receivable",
        ),
        sa.CheckConstraint(
            "unit_cost >= 0 AND unit_cost <= 9999999.9999", name="unit_cost_range"
        ),
        sa.CheckConstraint(
            "discount_pct >= 0 AND discount_pct <= 100", name="discount_pct_range"
        ),
        sa.CheckConstraint(
            "line_total >= 0 AND line_total <= 9999999999999999.99",
            name="line_total_range",
        ),
        sa.CheckConstraint(
            "char_length(currency) = 3 AND currency = upper(currency)", name="currency_iso"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_proc_purchase_order_lines_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "purchase_order_id"],
            ["proc_purchase_orders.tenant_id", "proc_purchase_orders.id"],
            name="fk_proc_purchase_order_lines_tenant_po",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "requisition_line_id"],
            ["proc_requisition_lines.tenant_id", "proc_requisition_lines.id"],
            name="fk_proc_purchase_order_lines_tenant_req_line",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_proc_purchase_order_lines_tenant_product",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proc_purchase_order_lines")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_proc_purchase_order_lines_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "purchase_order_id",
            "line_number",
            name="uq_proc_purchase_order_lines_tenant_line_no",
        ),
    )
    op.create_index(
        op.f("ix_proc_purchase_order_lines_tenant_id"),
        "proc_purchase_order_lines",
        ["tenant_id"],
    )

    # 9. proc_goods_receipts & proc_goods_receipt_lines
    op.create_table(
        "proc_goods_receipts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("grn_number", sa.String(length=32), nullable=False),
        sa.Column("purchase_order_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("receiver_membership_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="draft", nullable=False),
        sa.Column("supplier_delivery_ref", sa.String(length=64), nullable=True),
        sa.Column("received_date", sa.Date(), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("posted_by_membership_id", sa.Uuid(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('draft', 'posted')", name="status_valid"),
        sa.CheckConstraint(
            "(status = 'posted' AND posted_at IS NOT NULL AND posted_by_membership_id IS NOT NULL) "
            "OR (status = 'draft')",
            name="posted_requires_actor",
        ),
        sa.CheckConstraint("notes IS NULL OR char_length(notes) <= 10000", name="notes_len"),
        sa.CheckConstraint("version >= 1", name="version_positive"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_proc_goods_receipts_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "purchase_order_id"],
            ["proc_purchase_orders.tenant_id", "proc_purchase_orders.id"],
            name="fk_proc_goods_receipts_tenant_po",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "supplier_id"],
            ["proc_suppliers.tenant_id", "proc_suppliers.id"],
            name="fk_proc_goods_receipts_tenant_supplier",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["inv_warehouses.tenant_id", "inv_warehouses.id"],
            name="fk_proc_goods_receipts_tenant_warehouse",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "receiver_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_proc_goods_receipts_tenant_receiver",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "posted_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_proc_goods_receipts_tenant_poster",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proc_goods_receipts")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_proc_goods_receipts_tenant_id_id"),
    )
    op.create_index(
        op.f("ix_proc_goods_receipts_tenant_id"), "proc_goods_receipts", ["tenant_id"]
    )
    op.create_index(
        "uq_proc_goods_receipts_tenant_number",
        "proc_goods_receipts",
        ["tenant_id", "grn_number"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_proc_goods_receipts_tenant_po_status",
        "proc_goods_receipts",
        ["tenant_id", "purchase_order_id", "status"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    op.create_table(
        "proc_goods_receipt_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("goods_receipt_id", sa.Uuid(), nullable=False),
        sa.Column("po_line_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("sku_snapshot", sa.String(length=64), nullable=False),
        sa.Column("name_snapshot", sa.String(length=160), nullable=False),
        sa.Column("unit_of_measure", sa.String(length=24), nullable=False),
        sa.Column("quantity_received", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column(
            "returned_qty",
            sa.Numeric(precision=18, scale=4),
            server_default="0.0000",
            nullable=False,
        ),
        sa.Column("unit_cost", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("ledger_entry_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        sa.CheckConstraint(
            "quantity_received > 0 AND quantity_received <= 1000000",
            name="quantity_received_range",
        ),
        sa.CheckConstraint(
            "returned_qty >= 0 AND returned_qty <= quantity_received",
            name="returned_qty_range",
        ),
        sa.CheckConstraint(
            "unit_cost >= 0 AND unit_cost <= 9999999.9999", name="unit_cost_range"
        ),
        sa.CheckConstraint(
            "char_length(currency) = 3 AND currency = upper(currency)", name="currency_iso"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_proc_goods_receipt_lines_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "goods_receipt_id"],
            ["proc_goods_receipts.tenant_id", "proc_goods_receipts.id"],
            name="fk_proc_goods_receipt_lines_tenant_grn",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "po_line_id"],
            ["proc_purchase_order_lines.tenant_id", "proc_purchase_order_lines.id"],
            name="fk_proc_goods_receipt_lines_tenant_po_line",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_proc_goods_receipt_lines_tenant_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "ledger_entry_id"],
            ["inv_stock_ledger.tenant_id", "inv_stock_ledger.id"],
            name="fk_proc_goods_receipt_lines_tenant_ledger",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proc_goods_receipt_lines")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_proc_goods_receipt_lines_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "goods_receipt_id",
            "line_number",
            name="uq_proc_goods_receipt_lines_tenant_line_no",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "goods_receipt_id",
            "po_line_id",
            name="uq_proc_goods_receipt_lines_tenant_po_line",
        ),
    )
    op.create_index(
        op.f("ix_proc_goods_receipt_lines_tenant_id"), "proc_goods_receipt_lines", ["tenant_id"]
    )

    # 10. proc_goods_receipt_reversals & proc_goods_receipt_reversal_lines (Append-Only)
    op.create_table(
        "proc_goods_receipt_reversals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("reversal_number", sa.String(length=32), nullable=False),
        sa.Column("goods_receipt_id", sa.Uuid(), nullable=False),
        sa.Column("purchase_order_id", sa.Uuid(), nullable=False),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("actor_membership_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column(
            "posted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_proc_goods_receipt_reversals_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "goods_receipt_id"],
            ["proc_goods_receipts.tenant_id", "proc_goods_receipts.id"],
            name="fk_proc_grn_reversals_tenant_grn",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "purchase_order_id"],
            ["proc_purchase_orders.tenant_id", "proc_purchase_orders.id"],
            name="fk_proc_grn_reversals_tenant_po",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["inv_warehouses.tenant_id", "inv_warehouses.id"],
            name="fk_proc_grn_reversals_tenant_warehouse",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "actor_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_proc_grn_reversals_tenant_actor",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proc_goods_receipt_reversals")),
        sa.UniqueConstraint(
            "tenant_id", "id", name="uq_proc_goods_receipt_reversals_tenant_id_id"
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "reversal_number",
            name="uq_proc_goods_receipt_reversals_tenant_number",
        ),
    )
    op.create_index(
        op.f("ix_proc_goods_receipt_reversals_tenant_id"),
        "proc_goods_receipt_reversals",
        ["tenant_id"],
    )

    op.create_table(
        "proc_goods_receipt_reversal_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("reversal_id", sa.Uuid(), nullable=False),
        sa.Column("grn_line_id", sa.Uuid(), nullable=False),
        sa.Column("po_line_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("quantity_returned", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("commercial_unit_cost", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("valuation_unit_cost", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("valuation_currency", sa.String(length=3), nullable=True),
        sa.Column("ledger_entry_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        sa.CheckConstraint(
            "quantity_returned > 0 AND quantity_returned <= 1000000",
            name="quantity_returned_range",
        ),
        sa.CheckConstraint(
            "commercial_unit_cost >= 0 AND commercial_unit_cost <= 9999999.9999",
            name="commercial_unit_cost_range",
        ),
        sa.CheckConstraint(
            "char_length(currency) = 3 AND currency = upper(currency)", name="currency_iso"
        ),
        sa.CheckConstraint(
            "valuation_unit_cost IS NULL OR "
            "(valuation_unit_cost >= 0 AND valuation_unit_cost <= 9999999.9999)",
            name="valuation_unit_cost_range",
        ),
        sa.CheckConstraint(
            "valuation_currency IS NULL OR "
            "(char_length(valuation_currency) = 3 AND valuation_currency = upper(valuation_currency))",
            name="valuation_currency_iso",
        ),
        sa.CheckConstraint(
            "valuation_unit_cost IS NULL OR valuation_currency IS NOT NULL",
            name="valuation_cost_currency",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_proc_goods_receipt_reversal_lines_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "reversal_id"],
            ["proc_goods_receipt_reversals.tenant_id", "proc_goods_receipt_reversals.id"],
            name="fk_proc_grn_reversal_lines_tenant_rev",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "grn_line_id"],
            ["proc_goods_receipt_lines.tenant_id", "proc_goods_receipt_lines.id"],
            name="fk_proc_grn_reversal_lines_tenant_grn_line",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "po_line_id"],
            ["proc_purchase_order_lines.tenant_id", "proc_purchase_order_lines.id"],
            name="fk_proc_grn_reversal_lines_tenant_po_line",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_proc_grn_reversal_lines_tenant_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "ledger_entry_id"],
            ["inv_stock_ledger.tenant_id", "inv_stock_ledger.id"],
            name="fk_proc_grn_reversal_lines_tenant_ledger",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proc_goods_receipt_reversal_lines")),
        sa.UniqueConstraint(
            "tenant_id", "id", name="uq_proc_goods_receipt_reversal_lines_tenant_id_id"
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "reversal_id",
            "line_number",
            name="uq_proc_grn_reversal_lines_tenant_line_no",
        ),
    )
    op.create_index(
        op.f("ix_proc_goods_receipt_reversal_lines_tenant_id"),
        "proc_goods_receipt_reversal_lines",
        ["tenant_id"],
    )

    # Enable + FORCE RLS and least-privilege grants on mutable tables
    for tbl in _PROC_MUTABLE_TABLES:
        op.execute(
            f"""
            ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;
            ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;
            CREATE POLICY {tbl}_tenant_isolation ON {tbl}
                USING (tenant_id = current_app_tenant_id())
                WITH CHECK (tenant_id = current_app_tenant_id());
            GRANT SELECT, INSERT, UPDATE, DELETE ON {tbl} TO app_runtime;
            """
        )

    # Strict append-only immutability + FORCE RLS on reversal tables
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_proc_reversal_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'Procurement GRN reversals are append-only and cannot be modified or deleted'
                USING ERRCODE = '42501';
        END;
        $$;
        """
    )
    for tbl in _PROC_IMMUTABLE_TABLES:
        op.execute(
            f"""
            REVOKE UPDATE, DELETE, TRUNCATE ON {tbl} FROM app_runtime;
            GRANT SELECT, INSERT ON {tbl} TO app_runtime;

            CREATE TRIGGER trg_{tbl}_immutable
                BEFORE UPDATE OR DELETE ON {tbl}
                FOR EACH ROW
                EXECUTE FUNCTION prevent_proc_reversal_mutation();

            ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;
            ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;
            CREATE POLICY {tbl}_select_policy ON {tbl}
                FOR SELECT
                USING (tenant_id = current_app_tenant_id());
            CREATE POLICY {tbl}_insert_policy ON {tbl}
                FOR INSERT
                WITH CHECK (tenant_id = current_app_tenant_id());
            """
        )


def downgrade() -> None:
    """Safely revert 3B Procurement tables & extensions (aborts atomically if receipt rows exist)."""
    # 1. Restore strict 3A inv_stock_ledger CHECK constraints FIRST.
    # Because DDL is transactional, any existing 'receipt'/'return_to_supplier' rows
    # cause CheckViolation immediately before dropping any proc_* tables.
    op.execute(
        "ALTER TABLE inv_stock_ledger DROP CONSTRAINT ck_inv_stock_ledger_movement_type_valid;"
    )
    op.execute(
        "ALTER TABLE inv_stock_ledger ADD CONSTRAINT ck_inv_stock_ledger_movement_type_valid "
        "CHECK (movement_type IN ('opening_balance', 'adjustment_in', 'adjustment_out', "
        "'transfer_out', 'transfer_in', 'reservation_fulfill'));"
    )
    op.execute(
        "ALTER TABLE inv_stock_ledger DROP CONSTRAINT ck_inv_stock_ledger_reference_type_valid;"
    )
    op.execute(
        "ALTER TABLE inv_stock_ledger ADD CONSTRAINT ck_inv_stock_ledger_reference_type_valid "
        "CHECK (reference_type IN ('adjustment', 'transfer', 'sales_order', 'opening'));"
    )

    # 2. Drop append-only reversal policies, triggers, function, and tables
    for tbl in reversed(_PROC_IMMUTABLE_TABLES):
        op.execute(
            f"""
            DROP POLICY IF EXISTS {tbl}_insert_policy ON {tbl};
            DROP POLICY IF EXISTS {tbl}_select_policy ON {tbl};
            DROP TRIGGER IF EXISTS trg_{tbl}_immutable ON {tbl};
            """
        )
    op.execute("DROP FUNCTION IF EXISTS prevent_proc_reversal_mutation();")

    op.drop_index(
        op.f("ix_proc_goods_receipt_reversal_lines_tenant_id"),
        table_name="proc_goods_receipt_reversal_lines",
    )
    op.drop_table("proc_goods_receipt_reversal_lines")

    op.drop_index(
        op.f("ix_proc_goods_receipt_reversals_tenant_id"),
        table_name="proc_goods_receipt_reversals",
    )
    op.drop_table("proc_goods_receipt_reversals")

    # 3. Drop mutable proc_* policies and tables in reverse dependency order
    for tbl in reversed(_PROC_MUTABLE_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")

    op.drop_index(
        op.f("ix_proc_goods_receipt_lines_tenant_id"), table_name="proc_goods_receipt_lines"
    )
    op.drop_table("proc_goods_receipt_lines")

    op.drop_index("ix_proc_goods_receipts_tenant_po_status", table_name="proc_goods_receipts")
    op.drop_index("uq_proc_goods_receipts_tenant_number", table_name="proc_goods_receipts")
    op.drop_index(op.f("ix_proc_goods_receipts_tenant_id"), table_name="proc_goods_receipts")
    op.drop_table("proc_goods_receipts")

    op.drop_index(
        op.f("ix_proc_purchase_order_lines_tenant_id"), table_name="proc_purchase_order_lines"
    )
    op.drop_table("proc_purchase_order_lines")

    op.drop_index(
        "ix_proc_purchase_orders_tenant_status_creator", table_name="proc_purchase_orders"
    )
    op.drop_index("uq_proc_purchase_orders_tenant_req", table_name="proc_purchase_orders")
    op.drop_index("uq_proc_purchase_orders_tenant_number", table_name="proc_purchase_orders")
    op.drop_index(op.f("ix_proc_purchase_orders_tenant_id"), table_name="proc_purchase_orders")
    op.drop_table("proc_purchase_orders")

    op.drop_index(
        op.f("ix_proc_requisition_lines_tenant_id"), table_name="proc_requisition_lines"
    )
    op.drop_table("proc_requisition_lines")

    op.drop_index(
        "ix_proc_requisitions_tenant_status_requester", table_name="proc_requisitions"
    )
    op.drop_index("uq_proc_requisitions_tenant_number", table_name="proc_requisitions")
    op.drop_index(op.f("ix_proc_requisitions_tenant_id"), table_name="proc_requisitions")
    op.drop_table("proc_requisitions")

    op.drop_index("ix_proc_suppliers_tenant_active_name", table_name="proc_suppliers")
    op.drop_index("uq_proc_suppliers_tenant_lower_code", table_name="proc_suppliers")
    op.drop_index(op.f("ix_proc_suppliers_tenant_id"), table_name="proc_suppliers")
    op.drop_table("proc_suppliers")

    op.drop_index(op.f("ix_proc_number_sequences_tenant_id"), table_name="proc_number_sequences")
    op.drop_table("proc_number_sequences")

    # 4. Drop inv_stock_ledger unique target, transfer line cost columns, WAC columns, and settings
    op.drop_constraint("uq_inv_stock_ledger_tenant_id_id", "inv_stock_ledger", type_="unique")

    op.drop_constraint(
        op.f("ck_inv_stock_transfer_lines_unit_cost_currency"),
        "inv_stock_transfer_lines",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_inv_stock_transfer_lines_currency_iso"),
        "inv_stock_transfer_lines",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_inv_stock_transfer_lines_unit_cost_range"),
        "inv_stock_transfer_lines",
        type_="check",
    )
    op.drop_column("inv_stock_transfer_lines", "currency")
    op.drop_column("inv_stock_transfer_lines", "unit_cost")

    op.drop_constraint(
        op.f("ck_inv_stock_balances_wac_state_consistent"),
        "inv_stock_balances",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_inv_stock_balances_wac_status_valid"),
        "inv_stock_balances",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_inv_stock_balances_cost_currency_iso"),
        "inv_stock_balances",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_inv_stock_balances_wac_unit_cost_range"),
        "inv_stock_balances",
        type_="check",
    )
    op.drop_column("inv_stock_balances", "wac_status")
    op.drop_column("inv_stock_balances", "cost_currency")
    op.drop_column("inv_stock_balances", "wac_unit_cost")

    op.drop_constraint(
        op.f("ck_organization_settings_default_over_receipt_tolerance_range"),
        "organization_settings",
        type_="check",
    )
    op.drop_column("organization_settings", "default_over_receipt_tolerance_pct")
    op.drop_column("organization_settings", "allow_self_approval_procurement")
