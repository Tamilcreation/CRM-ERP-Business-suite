"""Create Sub-Phase 3D-2a Inventory-to-GL & cutover schema (A8: 2a-only scope).

Revision ID: 20261222_0019
Revises: 20261220_0018
Create Date: 2026-12-22 20:40:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261222_0019"
down_revision: str | Sequence[str] | None = "20261220_0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SNAPSHOT_TABLES: tuple[str, ...] = (
    "inv_gl_opening_snapshots",
    "inv_gl_in_transit_snapshots",
    "inv_gl_opening_grn_lines",
)

_ORG_ACCT_FKS: tuple[tuple[str, str], ...] = (
    ("inventory_account_id", "fk_org_settings_tenant_inv_acct"),
    ("inventory_in_transit_account_id", "fk_org_settings_tenant_inv_transit_acct"),
    ("inventory_adjustment_account_id", "fk_org_settings_tenant_inv_adj_acct"),
    ("grni_account_id", "fk_org_settings_tenant_grni_acct"),
    ("ppv_account_id", "fk_org_settings_tenant_ppv_acct"),
    ("opening_balance_equity_account_id", "fk_org_settings_tenant_obe_acct"),
)


def _table_exists(conn: sa.Connection, table: str) -> bool:
    return (
        conn.execute(
            sa.text(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name = :tbl"
            ),
            {"tbl": table},
        ).first()
        is not None
    )


def _enable_force_rls_append_only(table_name: str, fn_name: str) -> None:
    op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY;")
    op.execute(
        f"""
        CREATE POLICY {table_name}_tenant_isolation ON {table_name}
            USING (tenant_id = current_app_tenant_id())
            WITH CHECK (tenant_id = current_app_tenant_id());
        """
    )
    op.execute(f"REVOKE ALL ON TABLE {table_name} FROM app_runtime;")
    op.execute(f"GRANT SELECT, INSERT ON TABLE {table_name} TO app_runtime;")
    op.execute(
        f"""
        CREATE TRIGGER trg_{table_name}_immutable
        BEFORE UPDATE OR DELETE ON {table_name}
        FOR EACH ROW
        EXECUTE FUNCTION {fn_name}();
        """
    )


def upgrade() -> None:
    """Add 3D-2a Inventory-to-GL settings, ledger valuation fields, and opening snapshots."""
    conn = op.get_bind()
    for tbl in _SNAPSHOT_TABLES:
        if _table_exists(conn, tbl):
            raise RuntimeError(f"Preflight failed: table {tbl} already exists.")

    # 1. organization_settings (2a-only per A8)
    op.add_column(
        "organization_settings",
        sa.Column(
            "inventory_gl_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "organization_settings",
        sa.Column("inventory_gl_cutover_date", sa.Date(), nullable=True),
    )
    op.add_column(
        "organization_settings",
        sa.Column("inventory_gl_cutover_at", sa.DateTime(timezone=True), nullable=True),
    )
    for col, fk_name in _ORG_ACCT_FKS:
        op.add_column(
            "organization_settings",
            sa.Column(col, sa.Uuid(as_uuid=True), nullable=True),
        )
        op.create_foreign_key(
            fk_name,
            "organization_settings",
            "fin_accounts",
            ["tenant_id", col],
            ["tenant_id", "id"],
            ondelete="RESTRICT",
        )
    op.create_check_constraint(
        "org_settings_inv_gl_cutover_consistent",
        "organization_settings",
        "(inventory_gl_enabled = false) OR "
        "(inventory_gl_cutover_date IS NOT NULL AND inventory_gl_cutover_at IS NOT NULL)",
    )
    op.create_check_constraint(
        "org_settings_inv_gl_no_negative_stock",
        "organization_settings",
        "(inventory_gl_enabled = false) OR (allow_negative_stock = false)",
    )

    # 2. inv_stock_ledger valuation & GL link fields + TRANSFER_CANCEL_IN
    op.add_column(
        "inv_stock_ledger",
        sa.Column("value_delta", sa.Numeric(18, 2), nullable=True),
    )
    op.add_column(
        "inv_stock_ledger",
        sa.Column("gl_posting_date", sa.Date(), nullable=True),
    )
    op.add_column(
        "inv_stock_ledger",
        sa.Column("journal_entry_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column(
        "inv_stock_ledger",
        sa.Column(
            "is_post_cutover",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.create_foreign_key(
        "fk_inv_stock_ledger_tenant_je",
        "inv_stock_ledger",
        "fin_journal_entries",
        ["tenant_id", "journal_entry_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "inv_stock_ledger_post_cutover_fields",
        "inv_stock_ledger",
        "(is_post_cutover = false) OR (value_delta IS NOT NULL AND gl_posting_date IS NOT NULL)",
    )
    op.create_index(
        "ix_inv_stock_ledger_tenant_post_cutover_date",
        "inv_stock_ledger",
        ["tenant_id", "is_post_cutover", "gl_posting_date"],
    )
    # Widen movement_type CHECK to add transfer_cancel_in without altering historical rows.
    op.execute(
        "ALTER TABLE inv_stock_ledger DROP CONSTRAINT ck_inv_stock_ledger_movement_type_valid;"
    )
    op.execute(
        "ALTER TABLE inv_stock_ledger ADD CONSTRAINT ck_inv_stock_ledger_movement_type_valid "
        "CHECK (movement_type IN ('opening_balance', 'adjustment_in', 'adjustment_out', "
        "'transfer_out', 'transfer_in', 'transfer_cancel_in', 'reservation_fulfill', "
        "'receipt', 'return_to_supplier'));"
    )

    # 3. inv_stock_transfers GL links
    for col, fk_name in (
        ("dispatch_journal_entry_id", "fk_inv_stock_transfers_tenant_disp_je"),
        ("receive_journal_entry_id", "fk_inv_stock_transfers_tenant_recv_je"),
        ("cancel_journal_entry_id", "fk_inv_stock_transfers_tenant_cncl_je"),
    ):
        op.add_column(
            "inv_stock_transfers",
            sa.Column(col, sa.Uuid(as_uuid=True), nullable=True),
        )
        op.create_foreign_key(
            fk_name,
            "inv_stock_transfers",
            "fin_journal_entries",
            ["tenant_id", col],
            ["tenant_id", "id"],
            ondelete="RESTRICT",
        )

    # 4. proc_goods_receipts & proc_goods_receipt_reversals GL links + pre_cutover_gl_status
    op.add_column(
        "proc_goods_receipts",
        sa.Column("journal_entry_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column(
        "proc_goods_receipts",
        sa.Column("pre_cutover_gl_status", sa.String(24), nullable=True),
    )
    op.create_foreign_key(
        "fk_proc_goods_receipts_tenant_je",
        "proc_goods_receipts",
        "fin_journal_entries",
        ["tenant_id", "journal_entry_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "proc_grn_pre_cutover_gl_status_valid",
        "proc_goods_receipts",
        "pre_cutover_gl_status IS NULL OR "
        "pre_cutover_gl_status IN ('opening_seeded', 'legacy_unposted')",
    )

    op.add_column(
        "proc_goods_receipt_reversals",
        sa.Column("journal_entry_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_proc_grn_reversals_tenant_je",
        "proc_goods_receipt_reversals",
        "fin_journal_entries",
        ["tenant_id", "journal_entry_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )

    # 5. Append-only trigger function shared by the 3 snapshot tables
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_inv_gl_snapshot_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'Inventory GL cutover snapshot rows are immutable.'
                USING ERRCODE = '42501';
        END;
        $$;
        """
    )

    # 6. inv_gl_opening_snapshots (frozen per warehouse+product at activation)
    op.create_table(
        "inv_gl_opening_snapshots",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("warehouse_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("product_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("cutover_date", sa.Date(), nullable=False),
        sa.Column("on_hand_qty", sa.Numeric(18, 4), nullable=False),
        sa.Column("wac_unit_cost", sa.Numeric(18, 4), nullable=False),
        sa.Column("value_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("cost_currency", sa.String(3), nullable=False),
        sa.Column("journal_entry_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.UniqueConstraint("tenant_id", "id", name="uq_inv_gl_opening_snap_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "warehouse_id",
            "product_id",
            name="uq_inv_gl_opening_snap_tenant_wh_prod",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["inv_warehouses.tenant_id", "inv_warehouses.id"],
            name="fk_inv_gl_opening_snap_tenant_wh",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_inv_gl_opening_snap_tenant_prod",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_inv_gl_opening_snap_tenant_je",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint("on_hand_qty >= 0", name="ck_inv_gl_opening_snap_qty_nn"),
        sa.CheckConstraint("wac_unit_cost >= 0", name="ck_inv_gl_opening_snap_cost_nn"),
        sa.CheckConstraint("value_amount >= 0", name="ck_inv_gl_opening_snap_val_nn"),
        sa.CheckConstraint(
            "length(cost_currency) = 3 AND cost_currency = upper(cost_currency)",
            name="ck_inv_gl_opening_snap_curr_iso",
        ),
    )
    op.create_index(
        "ix_inv_gl_opening_snapshots_tenant_date",
        "inv_gl_opening_snapshots",
        ["tenant_id", "cutover_date"],
    )
    _enable_force_rls_append_only(
        "inv_gl_opening_snapshots", "prevent_inv_gl_snapshot_mutation"
    )

    # 7. inv_gl_in_transit_snapshots (frozen per transfer line at activation)
    op.create_table(
        "inv_gl_in_transit_snapshots",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("transfer_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("transfer_line_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("product_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("cutover_date", sa.Date(), nullable=False),
        sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
        sa.Column("unit_cost", sa.Numeric(18, 4), nullable=False),
        sa.Column("value_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("cost_currency", sa.String(3), nullable=False),
        sa.Column("journal_entry_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.UniqueConstraint("tenant_id", "id", name="uq_inv_gl_it_snap_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "transfer_line_id",
            name="uq_inv_gl_it_snap_tenant_line",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "transfer_id"],
            ["inv_stock_transfers.tenant_id", "inv_stock_transfers.id"],
            name="fk_inv_gl_it_snap_tenant_trf",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "transfer_line_id"],
            ["inv_stock_transfer_lines.tenant_id", "inv_stock_transfer_lines.id"],
            name="fk_inv_gl_it_snap_tenant_line",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_inv_gl_it_snap_tenant_prod",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_inv_gl_it_snap_tenant_je",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint("quantity > 0", name="ck_inv_gl_it_snap_qty_pos"),
        sa.CheckConstraint("unit_cost >= 0", name="ck_inv_gl_it_snap_cost_nn"),
        sa.CheckConstraint("value_amount >= 0", name="ck_inv_gl_it_snap_val_nn"),
        sa.CheckConstraint(
            "length(cost_currency) = 3 AND cost_currency = upper(cost_currency)",
            name="ck_inv_gl_it_snap_curr_iso",
        ),
    )
    op.create_index(
        "ix_inv_gl_in_transit_snapshots_tenant_date",
        "inv_gl_in_transit_snapshots",
        ["tenant_id", "cutover_date"],
    )
    _enable_force_rls_append_only(
        "inv_gl_in_transit_snapshots", "prevent_inv_gl_snapshot_mutation"
    )

    # 8. inv_gl_opening_grn_lines (A6: frozen per-line opening_seeded vs legacy_unposted)
    op.create_table(
        "inv_gl_opening_grn_lines",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("goods_receipt_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("grn_line_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("cutover_date", sa.Date(), nullable=False),
        sa.Column("seeded_qty", sa.Numeric(18, 4), nullable=False),
        sa.Column("seeded_unit_cost", sa.Numeric(18, 4), nullable=True),
        sa.Column("seeded_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("journal_entry_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.UniqueConstraint("tenant_id", "id", name="uq_inv_gl_open_grn_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "grn_line_id",
            name="uq_inv_gl_open_grn_tenant_line",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "goods_receipt_id"],
            ["proc_goods_receipts.tenant_id", "proc_goods_receipts.id"],
            name="fk_inv_gl_open_grn_tenant_grn",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "grn_line_id"],
            ["proc_goods_receipt_lines.tenant_id", "proc_goods_receipt_lines.id"],
            name="fk_inv_gl_open_grn_tenant_grn_line",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_inv_gl_open_grn_tenant_je",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "status IN ('opening_seeded', 'legacy_unposted')",
            name="ck_inv_gl_open_grn_status_valid",
        ),
        sa.CheckConstraint("seeded_qty >= 0", name="ck_inv_gl_open_grn_qty_nn"),
        sa.CheckConstraint("seeded_amount >= 0", name="ck_inv_gl_open_grn_amt_nn"),
        sa.CheckConstraint(
            "(status = 'opening_seeded' AND seeded_qty > 0 AND seeded_unit_cost IS NOT NULL) "
            "OR (status = 'legacy_unposted' AND seeded_qty = 0 "
            "AND seeded_unit_cost IS NULL AND seeded_amount = 0)",
            name="ck_inv_gl_open_grn_fields_consistent",
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_inv_gl_open_grn_curr_iso",
        ),
    )
    op.create_index(
        "ix_inv_gl_opening_grn_lines_tenant_grn",
        "inv_gl_opening_grn_lines",
        ["tenant_id", "goods_receipt_id"],
    )
    _enable_force_rls_append_only(
        "inv_gl_opening_grn_lines", "prevent_inv_gl_snapshot_mutation"
    )


def downgrade() -> None:
    """Fail-closed downgrade guarding all 3D-2a snapshot tables and post-cutover data."""
    # 1. Fail-closed global emptiness guards FIRST (never RLS-filtered counts)
    for tbl, cname in (
        ("inv_gl_opening_grn_lines", "ck_iggl_downgrade_empty"),
        ("inv_gl_in_transit_snapshots", "ck_igits_downgrade_empty"),
        ("inv_gl_opening_snapshots", "ck_igos_downgrade_empty"),
    ):
        op.execute(f"ALTER TABLE {tbl} ADD CONSTRAINT {cname} CHECK (false);")
    op.execute(
        "ALTER TABLE organization_settings ADD CONSTRAINT ck_os_inv_gl_off_downgrade "
        "CHECK (inventory_gl_enabled = false);"
    )
    op.execute(
        "ALTER TABLE inv_stock_ledger ADD CONSTRAINT ck_isl_no_transfer_cancel_downgrade "
        "CHECK (movement_type <> 'transfer_cancel_in' AND is_post_cutover = false);"
    )

    # 2. Drop triggers & snapshot tables
    for tbl in (
        "inv_gl_opening_grn_lines",
        "inv_gl_in_transit_snapshots",
        "inv_gl_opening_snapshots",
    ):
        op.execute(f"DROP TRIGGER IF EXISTS trg_{tbl}_immutable ON {tbl};")
        op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")
        op.drop_table(tbl)
    op.execute("DROP FUNCTION IF EXISTS prevent_inv_gl_snapshot_mutation();")

    # 3. Drop procurement additive columns
    op.drop_constraint(
        "fk_proc_grn_reversals_tenant_je", "proc_goods_receipt_reversals", type_="foreignkey"
    )
    op.drop_column("proc_goods_receipt_reversals", "journal_entry_id")

    op.drop_constraint(
        "proc_grn_pre_cutover_gl_status_valid", "proc_goods_receipts", type_="check"
    )
    op.drop_constraint("fk_proc_goods_receipts_tenant_je", "proc_goods_receipts", type_="foreignkey")
    op.drop_column("proc_goods_receipts", "pre_cutover_gl_status")
    op.drop_column("proc_goods_receipts", "journal_entry_id")

    # 4. Drop transfer additive columns
    for col, fk_name in (
        ("cancel_journal_entry_id", "fk_inv_stock_transfers_tenant_cncl_je"),
        ("receive_journal_entry_id", "fk_inv_stock_transfers_tenant_recv_je"),
        ("dispatch_journal_entry_id", "fk_inv_stock_transfers_tenant_disp_je"),
    ):
        op.drop_constraint(fk_name, "inv_stock_transfers", type_="foreignkey")
        op.drop_column("inv_stock_transfers", col)

    # 5. Revert inv_stock_ledger additive columns & movement_type CHECK
    op.execute(
        "ALTER TABLE inv_stock_ledger DROP CONSTRAINT ck_isl_no_transfer_cancel_downgrade;"
    )
    op.execute(
        "ALTER TABLE inv_stock_ledger DROP CONSTRAINT ck_inv_stock_ledger_movement_type_valid;"
    )
    op.execute(
        "ALTER TABLE inv_stock_ledger ADD CONSTRAINT ck_inv_stock_ledger_movement_type_valid "
        "CHECK (movement_type IN ('opening_balance', 'adjustment_in', 'adjustment_out', "
        "'transfer_out', 'transfer_in', 'reservation_fulfill', 'receipt', "
        "'return_to_supplier'));"
    )
    op.drop_index(
        "ix_inv_stock_ledger_tenant_post_cutover_date", table_name="inv_stock_ledger"
    )
    op.drop_constraint("inv_stock_ledger_post_cutover_fields", "inv_stock_ledger", type_="check")
    op.drop_constraint("fk_inv_stock_ledger_tenant_je", "inv_stock_ledger", type_="foreignkey")
    op.drop_column("inv_stock_ledger", "is_post_cutover")
    op.drop_column("inv_stock_ledger", "journal_entry_id")
    op.drop_column("inv_stock_ledger", "gl_posting_date")
    op.drop_column("inv_stock_ledger", "value_delta")

    # 6. Drop organization_settings additive columns
    op.execute("ALTER TABLE organization_settings DROP CONSTRAINT ck_os_inv_gl_off_downgrade;")
    op.drop_constraint(
        "org_settings_inv_gl_no_negative_stock", "organization_settings", type_="check"
    )
    op.drop_constraint(
        "org_settings_inv_gl_cutover_consistent", "organization_settings", type_="check"
    )
    for col, fk_name in reversed(_ORG_ACCT_FKS):
        op.drop_constraint(fk_name, "organization_settings", type_="foreignkey")
        op.drop_column("organization_settings", col)
    op.drop_column("organization_settings", "inventory_gl_cutover_at")
    op.drop_column("organization_settings", "inventory_gl_cutover_date")
    op.drop_column("organization_settings", "inventory_gl_enabled")
