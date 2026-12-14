"""Create Sub-Phase 3A Inventory Core tables, negative stock setting, and FORCE RLS.

Revision ID: 20261214_0015
Revises: 20261213_0014
Create Date: 2026-12-14 15:15:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261214_0015"
down_revision: str | Sequence[str] | None = "20261213_0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INVENTORY_MUTABLE_TABLES: tuple[str, ...] = (
    "inv_number_sequences",
    "inv_warehouses",
    "inv_stock_balances",
    "inv_stock_reservations",
    "inv_stock_transfers",
    "inv_stock_transfer_lines",
)

_INVENTORY_ALL_TABLES: tuple[str, ...] = (
    "inv_number_sequences",
    "inv_warehouses",
    "inv_stock_balances",
    "inv_stock_ledger",
    "inv_stock_reservations",
    "inv_stock_transfers",
    "inv_stock_transfer_lines",
)


def upgrade() -> None:
    """Create 3A Inventory Core tables, organization_settings column, triggers, and FORCE RLS."""
    conn = op.get_bind()

    # Preflight 1: confirm referenced parent tables have unique (tenant_id, id) pairs
    for tbl in (
        "branches",
        "organization_memberships",
        "sales_products",
        "sales_orders",
        "sales_order_lines",
    ):
        tbl_ref = sa.table(tbl, sa.column("tenant_id"), sa.column("id"))
        dup_subq = (
            sa.select(tbl_ref.c.tenant_id, tbl_ref.c.id)
            .group_by(tbl_ref.c.tenant_id, tbl_ref.c.id)
            .having(sa.func.count() > 1)
            .subquery()
        )
        dups = int(conn.execute(sa.select(sa.func.count()).select_from(dup_subq)).scalar_one())
        if dups > 0:
            raise RuntimeError(f"Preflight failed: {dups} duplicate (tenant_id, id) in {tbl}.")

    # Preflight 2: confirm allow_negative_stock column and 3A tables do not already exist
    col_exists = conn.execute(
        sa.text(
            """
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'organization_settings'
              AND column_name = 'allow_negative_stock'
            """
        )
    ).first()
    if col_exists is not None:
        raise RuntimeError("Preflight failed: organization_settings.allow_negative_stock exists.")

    for tbl in _INVENTORY_ALL_TABLES:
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

    # 0. Extend organization_settings with allow_negative_stock (default false for new orgs)
    op.add_column(
        "organization_settings",
        sa.Column(
            "allow_negative_stock",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )

    # 1. inv_number_sequences
    op.create_table(
        "inv_number_sequences",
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
        sa.CheckConstraint("doc_type IN ('transfer', 'adjustment')", name="doc_type_valid"),
        sa.CheckConstraint("seq_year >= 2020 AND seq_year <= 9999", name="seq_year_range"),
        sa.CheckConstraint("last_number >= 1", name="last_number_positive"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_inv_number_sequences_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inv_number_sequences")),
        sa.UniqueConstraint(
            "tenant_id",
            "doc_type",
            "seq_year",
            name="uq_inv_number_sequences_tenant_type_year",
        ),
    )
    op.create_index(op.f("ix_inv_number_sequences_tenant_id"), "inv_number_sequences", ["tenant_id"])

    # 2. inv_warehouses
    op.create_table(
        "inv_warehouses",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("branch_id", sa.Uuid(), nullable=True),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("address", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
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
        sa.CheckConstraint("version >= 1", name="version_positive"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_inv_warehouses_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "branch_id"],
            ["branches.tenant_id", "branches.id"],
            name="fk_inv_warehouses_tenant_branch",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inv_warehouses")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_inv_warehouses_tenant_id_id"),
    )
    op.create_index(op.f("ix_inv_warehouses_tenant_id"), "inv_warehouses", ["tenant_id"])
    op.create_index(
        "uq_inv_warehouses_tenant_lower_code",
        "inv_warehouses",
        ["tenant_id", sa.text("lower(code)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "uq_inv_warehouses_tenant_default",
        "inv_warehouses",
        ["tenant_id"],
        unique=True,
        postgresql_where=sa.text("is_default = true AND deleted_at IS NULL"),
    )
    op.create_index(
        "ix_inv_warehouses_tenant_active",
        "inv_warehouses",
        ["tenant_id", "is_active"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 3. inv_stock_balances
    op.create_table(
        "inv_stock_balances",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column(
            "on_hand_qty",
            sa.Numeric(precision=18, scale=4),
            server_default="0.0000",
            nullable=False,
        ),
        sa.Column(
            "reserved_qty",
            sa.Numeric(precision=18, scale=4),
            server_default="0.0000",
            nullable=False,
        ),
        sa.Column("reorder_point", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("last_movement_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint("reserved_qty >= 0", name="reserved_qty_non_negative"),
        sa.CheckConstraint(
            "reorder_point IS NULL OR reorder_point >= 0",
            name="reorder_point_non_negative",
        ),
        sa.CheckConstraint("version >= 1", name="version_positive"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_inv_stock_balances_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["inv_warehouses.tenant_id", "inv_warehouses.id"],
            name="fk_inv_stock_balances_tenant_warehouse",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_inv_stock_balances_tenant_product",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inv_stock_balances")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_inv_stock_balances_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "warehouse_id",
            "product_id",
            name="uq_inv_stock_balances_tenant_wh_product",
        ),
    )
    op.create_index(op.f("ix_inv_stock_balances_tenant_id"), "inv_stock_balances", ["tenant_id"])
    op.create_index(
        "ix_inv_stock_balances_tenant_product_wh",
        "inv_stock_balances",
        ["tenant_id", "product_id", "warehouse_id"],
    )
    op.create_index(
        "ix_inv_stock_balances_tenant_reorder",
        "inv_stock_balances",
        ["tenant_id", "warehouse_id"],
        postgresql_where=sa.text("reorder_point IS NOT NULL"),
    )

    # 4. inv_stock_ledger (Append-Only Immutable)
    op.create_table(
        "inv_stock_ledger",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("movement_type", sa.String(length=32), nullable=False),
        sa.Column("quantity_delta", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("balance_after", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("unit_cost", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("reference_type", sa.String(length=32), nullable=False),
        sa.Column("reference_id", sa.Uuid(), nullable=True),
        sa.Column("reference_number", sa.String(length=32), nullable=True),
        sa.Column("reason", sa.String(length=255), nullable=True),
        sa.Column("actor_membership_id", sa.Uuid(), nullable=True),
        sa.Column(
            "occurred_at",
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
        sa.CheckConstraint(
            "movement_type IN ('opening_balance', 'adjustment_in', 'adjustment_out', "
            "'transfer_out', 'transfer_in', 'reservation_fulfill')",
            name="movement_type_valid",
        ),
        sa.CheckConstraint("quantity_delta <> 0", name="quantity_delta_non_zero"),
        sa.CheckConstraint(
            "unit_cost IS NULL OR (unit_cost >= 0 AND unit_cost <= 9999999.9999)",
            name="unit_cost_range",
        ),
        sa.CheckConstraint(
            "currency IS NULL OR (char_length(currency) = 3 AND currency = upper(currency))",
            name="currency_iso",
        ),
        sa.CheckConstraint("unit_cost IS NULL OR currency IS NOT NULL", name="unit_cost_currency"),
        sa.CheckConstraint(
            "reference_type IN ('adjustment', 'transfer', 'sales_order', 'opening')",
            name="reference_type_valid",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_inv_stock_ledger_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["inv_warehouses.tenant_id", "inv_warehouses.id"],
            name="fk_inv_stock_ledger_tenant_warehouse",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_inv_stock_ledger_tenant_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "actor_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_inv_stock_ledger_tenant_actor_membership",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inv_stock_ledger")),
    )
    op.create_index(op.f("ix_inv_stock_ledger_tenant_id"), "inv_stock_ledger", ["tenant_id"])
    op.create_index(
        "ix_inv_stock_ledger_tenant_wh_prod_occurred",
        "inv_stock_ledger",
        ["tenant_id", "warehouse_id", "product_id", sa.text("occurred_at DESC"), sa.text("id DESC")],
    )
    op.create_index(
        "ix_inv_stock_ledger_tenant_ref",
        "inv_stock_ledger",
        ["tenant_id", "reference_type", "reference_id"],
    )

    # 5. inv_stock_reservations
    op.create_table(
        "inv_stock_reservations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("order_line_id", sa.Uuid(), nullable=False),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("reserved_qty", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="active", nullable=False),
        sa.Column("released_reason", sa.String(length=255), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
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
            "reserved_qty > 0 AND reserved_qty <= 1000000",
            name="reserved_qty_range",
        ),
        sa.CheckConstraint("status IN ('active', 'released', 'fulfilled')", name="status_valid"),
        sa.CheckConstraint("version >= 1", name="version_positive"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_inv_stock_reservations_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "order_id"],
            ["sales_orders.tenant_id", "sales_orders.id"],
            name="fk_inv_stock_reservations_tenant_order",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "order_line_id"],
            ["sales_order_lines.tenant_id", "sales_order_lines.id"],
            name="fk_inv_stock_reservations_tenant_order_line",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["inv_warehouses.tenant_id", "inv_warehouses.id"],
            name="fk_inv_stock_reservations_tenant_warehouse",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_inv_stock_reservations_tenant_product",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inv_stock_reservations")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_inv_stock_reservations_tenant_id_id"),
    )
    op.create_index(
        op.f("ix_inv_stock_reservations_tenant_id"), "inv_stock_reservations", ["tenant_id"]
    )
    op.create_index(
        "uq_inv_stock_reservations_active_line_wh",
        "inv_stock_reservations",
        ["tenant_id", "order_line_id", "warehouse_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active' AND deleted_at IS NULL"),
    )
    op.create_index(
        "ix_inv_stock_reservations_tenant_order",
        "inv_stock_reservations",
        ["tenant_id", "order_id", "status"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_inv_stock_reservations_tenant_wh_prod",
        "inv_stock_reservations",
        ["tenant_id", "warehouse_id", "product_id", "status"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 6. inv_stock_transfers
    op.create_table(
        "inv_stock_transfers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("transfer_number", sa.String(length=32), nullable=False),
        sa.Column("source_warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("destination_warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="draft", nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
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
            "source_warehouse_id <> destination_warehouse_id",
            name="distinct_warehouses",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'in_transit', 'received', 'cancelled')",
            name="status_valid",
        ),
        sa.CheckConstraint("notes IS NULL OR char_length(notes) <= 10000", name="notes_len"),
        sa.CheckConstraint("version >= 1", name="version_positive"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_inv_stock_transfers_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_warehouse_id"],
            ["inv_warehouses.tenant_id", "inv_warehouses.id"],
            name="fk_inv_stock_transfers_tenant_source_wh",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "destination_warehouse_id"],
            ["inv_warehouses.tenant_id", "inv_warehouses.id"],
            name="fk_inv_stock_transfers_tenant_dest_wh",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inv_stock_transfers")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_inv_stock_transfers_tenant_id_id"),
    )
    op.create_index(op.f("ix_inv_stock_transfers_tenant_id"), "inv_stock_transfers", ["tenant_id"])
    op.create_index(
        "uq_inv_stock_transfers_tenant_number",
        "inv_stock_transfers",
        ["tenant_id", "transfer_number"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_inv_stock_transfers_tenant_status",
        "inv_stock_transfers",
        ["tenant_id", "status"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 7. inv_stock_transfer_lines
    op.create_table(
        "inv_stock_transfer_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("transfer_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        sa.CheckConstraint("quantity > 0 AND quantity <= 1000000", name="quantity_range"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_inv_stock_transfer_lines_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "transfer_id"],
            ["inv_stock_transfers.tenant_id", "inv_stock_transfers.id"],
            name="fk_inv_stock_transfer_lines_tenant_transfer",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_inv_stock_transfer_lines_tenant_product",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inv_stock_transfer_lines")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_inv_stock_transfer_lines_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "transfer_id",
            "line_number",
            name="uq_inv_stock_transfer_lines_tenant_line_no",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "transfer_id",
            "product_id",
            name="uq_inv_stock_transfer_lines_tenant_product",
        ),
    )
    op.create_index(
        op.f("ix_inv_stock_transfer_lines_tenant_id"),
        "inv_stock_transfer_lines",
        ["tenant_id"],
    )

    # Enable + FORCE RLS and grant least-privilege CRUD to app_runtime on mutable tables.
    for tbl in _INVENTORY_MUTABLE_TABLES:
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

    # Enforce strict append-only immutability + FORCE RLS on inv_stock_ledger.
    op.execute(
        """
        REVOKE UPDATE, DELETE, TRUNCATE ON inv_stock_ledger FROM app_runtime;
        GRANT SELECT, INSERT ON inv_stock_ledger TO app_runtime;

        CREATE OR REPLACE FUNCTION prevent_inv_stock_ledger_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'inv_stock_ledger is append-only and cannot be modified or deleted'
                USING ERRCODE = '42501';
        END;
        $$;

        CREATE TRIGGER trg_inv_stock_ledger_immutable
            BEFORE UPDATE OR DELETE ON inv_stock_ledger
            FOR EACH ROW
            EXECUTE FUNCTION prevent_inv_stock_ledger_mutation();

        ALTER TABLE inv_stock_ledger ENABLE ROW LEVEL SECURITY;
        ALTER TABLE inv_stock_ledger FORCE ROW LEVEL SECURITY;
        CREATE POLICY inv_stock_ledger_select_policy ON inv_stock_ledger
            FOR SELECT
            USING (tenant_id = current_app_tenant_id());
        CREATE POLICY inv_stock_ledger_insert_policy ON inv_stock_ledger
            FOR INSERT
            WITH CHECK (tenant_id = current_app_tenant_id());
        """
    )


def downgrade() -> None:
    """Drop Sub-Phase 3A Inventory Core tables, triggers, policies, and settings column."""
    op.execute(
        """
        DROP POLICY IF EXISTS inv_stock_ledger_insert_policy ON inv_stock_ledger;
        DROP POLICY IF EXISTS inv_stock_ledger_select_policy ON inv_stock_ledger;
        DROP TRIGGER IF EXISTS trg_inv_stock_ledger_immutable ON inv_stock_ledger;
        DROP FUNCTION IF EXISTS prevent_inv_stock_ledger_mutation();
        """
    )

    for tbl in reversed(_INVENTORY_MUTABLE_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")

    op.drop_index(
        op.f("ix_inv_stock_transfer_lines_tenant_id"), table_name="inv_stock_transfer_lines"
    )
    op.drop_table("inv_stock_transfer_lines")

    op.drop_index("ix_inv_stock_transfers_tenant_status", table_name="inv_stock_transfers")
    op.drop_index("uq_inv_stock_transfers_tenant_number", table_name="inv_stock_transfers")
    op.drop_index(op.f("ix_inv_stock_transfers_tenant_id"), table_name="inv_stock_transfers")
    op.drop_table("inv_stock_transfers")

    op.drop_index("ix_inv_stock_reservations_tenant_wh_prod", table_name="inv_stock_reservations")
    op.drop_index("ix_inv_stock_reservations_tenant_order", table_name="inv_stock_reservations")
    op.drop_index(
        "uq_inv_stock_reservations_active_line_wh", table_name="inv_stock_reservations"
    )
    op.drop_index(op.f("ix_inv_stock_reservations_tenant_id"), table_name="inv_stock_reservations")
    op.drop_table("inv_stock_reservations")

    op.drop_index("ix_inv_stock_ledger_tenant_ref", table_name="inv_stock_ledger")
    op.drop_index("ix_inv_stock_ledger_tenant_wh_prod_occurred", table_name="inv_stock_ledger")
    op.drop_index(op.f("ix_inv_stock_ledger_tenant_id"), table_name="inv_stock_ledger")
    op.drop_table("inv_stock_ledger")

    op.drop_index("ix_inv_stock_balances_tenant_reorder", table_name="inv_stock_balances")
    op.drop_index("ix_inv_stock_balances_tenant_product_wh", table_name="inv_stock_balances")
    op.drop_index(op.f("ix_inv_stock_balances_tenant_id"), table_name="inv_stock_balances")
    op.drop_table("inv_stock_balances")

    op.drop_index("ix_inv_warehouses_tenant_active", table_name="inv_warehouses")
    op.drop_index("uq_inv_warehouses_tenant_default", table_name="inv_warehouses")
    op.drop_index("uq_inv_warehouses_tenant_lower_code", table_name="inv_warehouses")
    op.drop_index(op.f("ix_inv_warehouses_tenant_id"), table_name="inv_warehouses")
    op.drop_table("inv_warehouses")

    op.drop_index(op.f("ix_inv_number_sequences_tenant_id"), table_name="inv_number_sequences")
    op.drop_table("inv_number_sequences")

    op.drop_column("organization_settings", "allow_negative_stock")
