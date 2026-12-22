"""Create Sub-Phase 3D-2b AP Bills, 3-Way Match, Notes & GRNI Allocation schema.

Revision ID: 20261222_0020
Revises: 20261222_0019
Create Date: 2026-12-22

Includes:
- Additive `organization_settings` AP & purchase GST columns (deferred from 0019 per A8).
- Additive nullable GRNI allocation columns on `proc_goods_receipt_lines` and
  `proc_goods_receipt_reversal_lines` (approved 3D-2a Option 1 prerequisite; append-only preserved).
- `ap_number_sequences`, `ap_bills`, `ap_bill_lines`, `ap_credit_debit_notes`,
  `ap_credit_debit_note_lines` with composite tenant FKs, FORCE RLS, immutability triggers,
  buyer-perspective AP checks (B1), non-null FY duplicate identity (B2), no RCM v1 (#4/#11),
  and fail-closed downgrade guards.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261222_0020"
down_revision: str | None = "20261222_0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ORG_AP_ACCT_FKS: tuple[tuple[str, str], ...] = (
    ("ap_control_account_id", "fk_org_settings_tenant_ap_ctrl_acct"),
    ("blocked_itc_account_id", "fk_org_settings_tenant_blocked_itc_acct"),
    ("rcm_output_cgst_account_id", "fk_org_settings_tenant_rcm_cgst_acct"),
    ("rcm_output_sgst_account_id", "fk_org_settings_tenant_rcm_sgst_acct"),
    ("rcm_output_igst_account_id", "fk_org_settings_tenant_rcm_igst_acct"),
)


def _enable_force_rls(table_name: str, *, allow_delete: bool = True) -> None:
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
    grants = "SELECT, INSERT, UPDATE, DELETE" if allow_delete else "SELECT, INSERT, UPDATE"
    op.execute(f"GRANT {grants} ON TABLE {table_name} TO app_runtime;")


def upgrade() -> None:
    # 1. Additive organization_settings AP columns (deferred from 0019 per A8)
    op.add_column(
        "organization_settings",
        sa.Column(
            "ap_allow_self_issue_bill",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "organization_settings",
        sa.Column(
            "ap_price_variance_tolerance_pct",
            sa.Numeric(5, 2),
            nullable=False,
            server_default=sa.text("0.00"),
        ),
    )
    op.create_check_constraint(
        "org_settings_ap_price_var_tol_range",
        "organization_settings",
        "ap_price_variance_tolerance_pct >= 0 AND ap_price_variance_tolerance_pct <= 100",
    )
    for col, fk_name in _ORG_AP_ACCT_FKS:
        op.add_column("organization_settings", sa.Column(col, sa.Uuid(as_uuid=True), nullable=True))
        op.create_foreign_key(
            fk_name,
            "organization_settings",
            "fin_accounts",
            ["tenant_id", col],
            ["tenant_id", "id"],
            ondelete="RESTRICT",
        )

    # 2. Additive GRNI allocation columns (approved 3D-2a Option 1 prerequisite)
    op.add_column(
        "proc_goods_receipt_lines",
        sa.Column("grni_credit_amount", sa.Numeric(18, 2), nullable=True),
    )
    op.create_check_constraint(
        "grni_credit_amount_nn",
        "proc_goods_receipt_lines",
        "grni_credit_amount IS NULL OR grni_credit_amount >= 0",
    )

    op.add_column(
        "proc_goods_receipt_reversal_lines",
        sa.Column("return_attribution", sa.String(24), nullable=True),
    )
    for col, precision, scale in (
        ("grni_qty_reversed", 18, 4),
        ("legacy_qty_reversed", 18, 4),
        ("billed_qty_returned", 18, 4),
        ("grni_debit_amount", 18, 2),
        ("billed_grni_debit_amount", 18, 2),
        ("legacy_adj_debit_amount", 18, 2),
    ):
        op.add_column(
            "proc_goods_receipt_reversal_lines",
            sa.Column(col, sa.Numeric(precision, scale), nullable=True),
        )
    op.create_check_constraint(
        "return_attribution_valid",
        "proc_goods_receipt_reversal_lines",
        "return_attribution IS NULL OR "
        "return_attribution IN ('auto', 'unseeded', 'opening_seeded', 'already_billed')",
    )
    op.create_check_constraint(
        "grni_alloc_consistent",
        "proc_goods_receipt_reversal_lines",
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
        "AND grni_qty_reversed + legacy_qty_reversed + billed_qty_returned = quantity_returned)",
    )

    # 3. ap_number_sequences
    op.create_table(
        "ap_number_sequences",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("doc_type", sa.String(24), nullable=False),
        sa.Column("series_prefix", sa.String(16), nullable=False),
        sa.Column("fiscal_year_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("fy_short_code", sa.String(4), nullable=False),
        sa.Column("last_number", sa.BigInteger(), nullable=False, server_default=sa.text("1")),
        sa.Column("last_posted_date", sa.Date(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "doc_type",
            "series_prefix",
            "fiscal_year_id",
            name="uq_ap_number_sequences_tenant_series_fy",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "fiscal_year_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            name="fk_ap_number_sequences_tenant_fy",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "doc_type IN ('bill', 'credit_note', 'debit_note')",
            name="ck_ap_number_sequences_doc_type_valid",
        ),
        sa.CheckConstraint("length(fy_short_code) = 4", name="ck_ap_number_sequences_fy_len"),
        sa.CheckConstraint(
            "last_number >= 1 AND last_number <= 999999",
            name="ck_ap_number_sequences_last_number_range",
        ),
    )
    op.create_index("ix_ap_number_sequences_tenant_id", "ap_number_sequences", ["tenant_id"])
    _enable_force_rls("ap_number_sequences", allow_delete=False)

    # 4. ap_bills
    op.create_table(
        "ap_bills",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("bill_number", sa.String(20), nullable=True),
        sa.Column("series_prefix", sa.String(16), nullable=False, server_default="BILL"),
        sa.Column("bill_kind", sa.String(24), nullable=False),
        sa.Column("standalone_classification", sa.String(32), nullable=True),
        sa.Column("standalone_justification", sa.String(500), nullable=True),
        sa.Column("supplier_invoice_number", sa.String(64), nullable=False),
        sa.Column("normalized_supplier_invoice_number", sa.String(64), nullable=False),
        sa.Column("supplier_invoice_date", sa.Date(), nullable=False),
        sa.Column("supplier_invoice_fy_code", sa.String(16), nullable=False),
        sa.Column("supplier_invoice_fy_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("posting_date", sa.Date(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("purchase_order_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("branch_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("fiscal_year_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("fiscal_period_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("journal_entry_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("reversal_journal_entry_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="draft"),
        sa.Column("match_status", sa.String(32), nullable=False, server_default="not_applicable"),
        sa.Column("match_override_reason", sa.String(500), nullable=True),
        sa.Column("match_override_by_membership_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("match_override_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("supply_type", sa.String(24), nullable=False),
        sa.Column("price_mode", sa.String(16), nullable=False, server_default="exclusive"),
        sa.Column(
            "reverse_charge", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("place_of_supply_state_code", sa.String(2), nullable=True),
        sa.Column("place_of_supply_rule", sa.String(32), nullable=True),
        sa.Column("place_of_supply_override_reason", sa.String(250), nullable=True),
        sa.Column("supplier_name_snapshot", sa.String(160), nullable=False),
        sa.Column("supplier_gstin_snapshot", sa.String(15), nullable=True),
        sa.Column("supplier_state_code_snapshot", sa.String(2), nullable=True),
        sa.Column("supplier_tax_reg_type_snapshot", sa.String(32), nullable=True),
        sa.Column(
            "taxable_subtotal", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")
        ),
        sa.Column(
            "discount_total", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")
        ),
        sa.Column("cgst_total", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("sgst_total", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("igst_total", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("tax_total", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column(
            "eligible_itc_total", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")
        ),
        sa.Column(
            "ineligible_itc_total",
            sa.Numeric(18, 2),
            nullable=False,
            server_default=sa.text("0.00"),
        ),
        sa.Column("ppv_total", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column(
            "round_off_amount", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")
        ),
        sa.Column(
            "grand_total", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")
        ),
        sa.Column(
            "amount_paid", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")
        ),
        sa.Column("creator_membership_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("posted_by_membership_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("void_date", sa.Date(), nullable=True),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("voided_by_membership_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("void_reason", sa.String(500), nullable=True),
        sa.Column("closed_period_override_reason", sa.String(500), nullable=True),
        sa.Column("notes", sa.String(1000), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("updated_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("tenant_id", "id", name="uq_ap_bills_tenant_id_id"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "supplier_id"],
            ["proc_suppliers.tenant_id", "proc_suppliers.id"],
            name="fk_ap_bills_tenant_supplier",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "purchase_order_id"],
            ["proc_purchase_orders.tenant_id", "proc_purchase_orders.id"],
            name="fk_ap_bills_tenant_po",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "branch_id"],
            ["branches.tenant_id", "branches.id"],
            name="fk_ap_bills_tenant_branch",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "supplier_invoice_fy_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            name="fk_ap_bills_tenant_inv_fy",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "fiscal_year_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            name="fk_ap_bills_tenant_fy",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "fiscal_period_id"],
            ["fin_fiscal_periods.tenant_id", "fin_fiscal_periods.id"],
            name="fk_ap_bills_tenant_period",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_ap_bills_tenant_je",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "reversal_journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_ap_bills_tenant_rev_je",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "creator_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ap_bills_tenant_creator",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "posted_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ap_bills_tenant_poster",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "voided_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ap_bills_tenant_voider",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "match_override_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ap_bills_tenant_match_overrider",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "bill_kind IN ('po_grn', 'po_service', 'standalone')",
            name="ck_ap_bills_bill_kind_valid",
        ),
        sa.CheckConstraint(
            "standalone_classification IS NULL OR standalone_classification IN "
            "('expense', 'service', 'asset', 'legacy_pre_cutover_goods')",
            name="ck_ap_bills_standalone_class_valid",
        ),
        sa.CheckConstraint(
            "(bill_kind = 'standalone' AND standalone_classification IS NOT NULL "
            "AND purchase_order_id IS NULL) OR "
            "(bill_kind IN ('po_grn', 'po_service') AND standalone_classification IS NULL "
            "AND purchase_order_id IS NOT NULL)",
            name="ck_ap_bills_bill_kind_consistent",
        ),
        sa.CheckConstraint(
            "standalone_classification <> 'legacy_pre_cutover_goods' OR "
            "(standalone_justification IS NOT NULL AND length(trim(standalone_justification)) > 0)",
            name="ck_ap_bills_legacy_justification_req",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'pending_approval', 'posted', 'void')",
            name="ck_ap_bills_status_valid",
        ),
        sa.CheckConstraint(
            "match_status IN ('not_applicable', 'matched', 'mismatch_pending_override', "
            "'override_approved')",
            name="ck_ap_bills_match_status_valid",
        ),
        sa.CheckConstraint(
            "supply_type IN ('intra_state', 'inter_state', 'non_gst')",
            name="ck_ap_bills_supply_type_valid",
        ),
        sa.CheckConstraint(
            "price_mode IN ('exclusive', 'inclusive')", name="ck_ap_bills_price_mode_valid"
        ),
        sa.CheckConstraint("reverse_charge = false", name="ck_ap_bills_no_rcm_v1"),
        sa.CheckConstraint(
            "length(trim(supplier_invoice_number)) > 0 "
            "AND length(trim(normalized_supplier_invoice_number)) > 0 "
            "AND normalized_supplier_invoice_number = upper(trim(normalized_supplier_invoice_number))",
            name="ck_ap_bills_supplier_inv_no_norm",
        ),
        sa.CheckConstraint(
            "length(trim(supplier_invoice_fy_code)) > 0",
            name="ck_ap_bills_supplier_inv_fy_code_nn",
        ),
        sa.CheckConstraint(
            "due_date >= supplier_invoice_date", name="ck_ap_bills_due_date_gte_inv_date"
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)", name="ck_ap_bills_currency_iso"
        ),
        sa.CheckConstraint(
            "round_off_amount >= -0.49 AND round_off_amount <= 0.50",
            name="ck_ap_bills_round_off_range",
        ),
        sa.CheckConstraint(
            "taxable_subtotal >= 0 AND discount_total >= 0 AND cgst_total >= 0 "
            "AND sgst_total >= 0 AND igst_total >= 0 AND tax_total >= 0 "
            "AND eligible_itc_total >= 0 AND ineligible_itc_total >= 0 "
            "AND grand_total >= 0 AND amount_paid >= 0 AND amount_paid <= grand_total",
            name="ck_ap_bills_totals_non_negative",
        ),
        sa.CheckConstraint(
            "status NOT IN ('posted', 'void') OR "
            "(bill_number IS NOT NULL AND fiscal_year_id IS NOT NULL "
            "AND fiscal_period_id IS NOT NULL AND journal_entry_id IS NOT NULL "
            "AND posted_at IS NOT NULL AND posted_by_membership_id IS NOT NULL "
            "AND grand_total > 0)",
            name="ck_ap_bills_posted_fields_required",
        ),
        sa.CheckConstraint(
            "status <> 'void' OR "
            "(void_date IS NOT NULL AND voided_at IS NOT NULL "
            "AND voided_by_membership_id IS NOT NULL AND void_reason IS NOT NULL "
            "AND reversal_journal_entry_id IS NOT NULL)",
            name="ck_ap_bills_void_fields_required",
        ),
        sa.CheckConstraint("version >= 1", name="ck_ap_bills_version_positive"),
    )
    op.create_index("ix_ap_bills_tenant_id", "ap_bills", ["tenant_id"])
    op.create_index(
        "uq_ap_bills_tenant_bill_number",
        "ap_bills",
        ["tenant_id", "bill_number"],
        unique=True,
        postgresql_where=sa.text("bill_number IS NOT NULL"),
    )
    op.create_index(
        "uq_ap_bills_dup_supplier_inv_fy",
        "ap_bills",
        [
            "tenant_id",
            "supplier_id",
            "normalized_supplier_invoice_number",
            "supplier_invoice_fy_code",
        ],
        unique=True,
        postgresql_where=sa.text("status <> 'void' AND deleted_at IS NULL"),
    )
    op.create_index(
        "ix_ap_bills_tenant_status_posting_date",
        "ap_bills",
        ["tenant_id", "status", "posting_date"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_ap_bills_tenant_supplier_status",
        "ap_bills",
        ["tenant_id", "supplier_id", "status"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    _enable_force_rls("ap_bills", allow_delete=True)

    # 5. ap_bill_lines
    op.create_table(
        "ap_bill_lines",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("bill_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("po_line_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("grn_line_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("product_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("debit_account_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("tax_rate_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("description", sa.String(240), nullable=False),
        sa.Column("hsn_sac_code_snapshot", sa.String(8), nullable=True),
        sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
        sa.Column("unit_price", sa.Numeric(18, 4), nullable=False),
        sa.Column("discount_pct", sa.Numeric(5, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("line_gross", sa.Numeric(18, 2), nullable=False),
        sa.Column(
            "discount_amount", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")
        ),
        sa.Column("taxable_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("effective_unit_price", sa.Numeric(18, 4), nullable=False),
        sa.Column("expected_unit_cost", sa.Numeric(18, 4), nullable=True),
        sa.Column("grni_source", sa.String(24), nullable=True),
        sa.Column("grni_amount", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("ppv_amount", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column(
            "itc_eligibility", sa.String(24), nullable=False, server_default="not_applicable"
        ),
        sa.Column(
            "cgst_rate_pct_snapshot",
            sa.Numeric(5, 2),
            nullable=False,
            server_default=sa.text("0.00"),
        ),
        sa.Column(
            "sgst_rate_pct_snapshot",
            sa.Numeric(5, 2),
            nullable=False,
            server_default=sa.text("0.00"),
        ),
        sa.Column(
            "igst_rate_pct_snapshot",
            sa.Numeric(5, 2),
            nullable=False,
            server_default=sa.text("0.00"),
        ),
        sa.Column("cgst_amount", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("sgst_amount", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("igst_amount", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("tax_amount", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("line_total", sa.Numeric(18, 2), nullable=False),
        sa.UniqueConstraint("tenant_id", "id", name="uq_ap_bill_lines_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id", "bill_id", "line_number", name="uq_ap_bill_lines_tenant_bill_line"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "bill_id"],
            ["ap_bills.tenant_id", "ap_bills.id"],
            name="fk_ap_bill_lines_tenant_bill",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "po_line_id"],
            ["proc_purchase_order_lines.tenant_id", "proc_purchase_order_lines.id"],
            name="fk_ap_bill_lines_tenant_po_line",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "grn_line_id"],
            ["proc_goods_receipt_lines.tenant_id", "proc_goods_receipt_lines.id"],
            name="fk_ap_bill_lines_tenant_grn_line",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_ap_bill_lines_tenant_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "debit_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_ap_bill_lines_tenant_debit_acct",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "tax_rate_id"],
            ["fin_tax_rates.tenant_id", "fin_tax_rates.id"],
            name="fk_ap_bill_lines_tenant_tax_rate",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "line_number >= 1 AND line_number <= 200", name="ck_ap_bill_lines_line_no_range"
        ),
        sa.CheckConstraint(
            "quantity > 0 AND quantity <= 1000000", name="ck_ap_bill_lines_qty_range"
        ),
        sa.CheckConstraint(
            "unit_price >= 0 AND unit_price <= 9999999.9999",
            name="ck_ap_bill_lines_price_range",
        ),
        sa.CheckConstraint(
            "discount_pct >= 0 AND discount_pct <= 100",
            name="ck_ap_bill_lines_disc_range",
        ),
        sa.CheckConstraint(
            "grni_source IS NULL OR grni_source IN ('post_cutover', 'opening_seeded')",
            name="ck_ap_bill_lines_grni_source_valid",
        ),
        sa.CheckConstraint(
            "itc_eligibility IN ('eligible', 'ineligible', 'not_applicable')",
            name="ck_ap_bill_lines_itc_valid",
        ),
        sa.CheckConstraint(
            "line_gross >= 0 AND discount_amount >= 0 AND taxable_amount >= 0 "
            "AND effective_unit_price >= 0 AND grni_amount >= 0 "
            "AND cgst_amount >= 0 AND sgst_amount >= 0 AND igst_amount >= 0 "
            "AND tax_amount >= 0 AND line_total >= 0",
            name="ck_ap_bill_lines_amounts_nn",
        ),
    )
    op.create_index("ix_ap_bill_lines_tenant_id", "ap_bill_lines", ["tenant_id"])
    _enable_force_rls("ap_bill_lines", allow_delete=True)

    # 6. ap_credit_debit_notes
    op.create_table(
        "ap_credit_debit_notes",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("note_number", sa.String(20), nullable=True),
        sa.Column("series_prefix", sa.String(16), nullable=False),
        sa.Column("note_type", sa.String(24), nullable=False),
        sa.Column("original_bill_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("supplier_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("supplier_note_number", sa.String(64), nullable=False),
        sa.Column("normalized_supplier_note_number", sa.String(64), nullable=False),
        sa.Column("supplier_note_date", sa.Date(), nullable=False),
        sa.Column("supplier_note_fy_code", sa.String(16), nullable=False),
        sa.Column("supplier_note_fy_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("posting_date", sa.Date(), nullable=False),
        sa.Column("fiscal_year_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("fiscal_period_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("journal_entry_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("reversal_journal_entry_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="draft"),
        sa.Column("reason_code", sa.String(32), nullable=False),
        sa.Column("reason_text", sa.String(500), nullable=True),
        sa.Column("restores_qty", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "reverse_charge", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("supply_type", sa.String(24), nullable=False),
        sa.Column(
            "taxable_subtotal", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")
        ),
        sa.Column("cgst_total", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("sgst_total", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("igst_total", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("tax_total", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column(
            "eligible_itc_total", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")
        ),
        sa.Column(
            "ineligible_itc_total",
            sa.Numeric(18, 2),
            nullable=False,
            server_default=sa.text("0.00"),
        ),
        sa.Column("ppv_total", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column(
            "round_off_amount", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")
        ),
        sa.Column(
            "grand_total", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")
        ),
        sa.Column("creator_membership_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("posted_by_membership_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("void_date", sa.Date(), nullable=True),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("voided_by_membership_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("void_reason", sa.String(500), nullable=True),
        sa.Column("closed_period_override_reason", sa.String(500), nullable=True),
        sa.Column("notes", sa.String(1000), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("updated_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("tenant_id", "id", name="uq_ap_cd_notes_tenant_id_id"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "original_bill_id"],
            ["ap_bills.tenant_id", "ap_bills.id"],
            name="fk_ap_cd_notes_tenant_orig_bill",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "supplier_id"],
            ["proc_suppliers.tenant_id", "proc_suppliers.id"],
            name="fk_ap_cd_notes_tenant_supplier",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "supplier_note_fy_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            name="fk_ap_cd_notes_tenant_note_fy",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "fiscal_year_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            name="fk_ap_cd_notes_tenant_fy",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "fiscal_period_id"],
            ["fin_fiscal_periods.tenant_id", "fin_fiscal_periods.id"],
            name="fk_ap_cd_notes_tenant_period",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_ap_cd_notes_tenant_je",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "reversal_journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_ap_cd_notes_tenant_rev_je",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "creator_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ap_cd_notes_tenant_creator",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "posted_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ap_cd_notes_tenant_poster",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "voided_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ap_cd_notes_tenant_voider",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "note_type IN ('debit_note', 'credit_note')",
            name="ck_ap_cd_notes_note_type_valid",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'posted', 'void')", name="ck_ap_cd_notes_status_valid"
        ),
        sa.CheckConstraint(
            "reason_code IN ('purchase_return', 'price_correction', 'short_supply', "
            "'tax_correction', 'additional_charge', 'other')",
            name="ck_ap_cd_notes_reason_valid",
        ),
        sa.CheckConstraint("restores_qty = false", name="ck_ap_cd_notes_no_restore_qty"),
        sa.CheckConstraint("reverse_charge = false", name="ck_ap_cd_notes_no_rcm_v1"),
        sa.CheckConstraint(
            "length(trim(supplier_note_number)) > 0 "
            "AND length(trim(normalized_supplier_note_number)) > 0 "
            "AND normalized_supplier_note_number = upper(trim(normalized_supplier_note_number))",
            name="ck_ap_cd_notes_supplier_note_no_norm",
        ),
        sa.CheckConstraint(
            "length(trim(supplier_note_fy_code)) > 0",
            name="ck_ap_cd_notes_supplier_note_fy_nn",
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_ap_cd_notes_currency_iso",
        ),
        sa.CheckConstraint(
            "round_off_amount >= -0.49 AND round_off_amount <= 0.50",
            name="ck_ap_cd_notes_round_off_range",
        ),
        sa.CheckConstraint(
            "taxable_subtotal >= 0 AND cgst_total >= 0 AND sgst_total >= 0 "
            "AND igst_total >= 0 AND tax_total >= 0 "
            "AND eligible_itc_total >= 0 AND ineligible_itc_total >= 0 AND grand_total >= 0",
            name="ck_ap_cd_notes_totals_nn",
        ),
        sa.CheckConstraint(
            "status NOT IN ('posted', 'void') OR "
            "(note_number IS NOT NULL AND fiscal_year_id IS NOT NULL "
            "AND fiscal_period_id IS NOT NULL AND journal_entry_id IS NOT NULL "
            "AND posted_at IS NOT NULL AND posted_by_membership_id IS NOT NULL "
            "AND grand_total > 0)",
            name="ck_ap_cd_notes_posted_req",
        ),
        sa.CheckConstraint(
            "status <> 'void' OR "
            "(void_date IS NOT NULL AND voided_at IS NOT NULL "
            "AND voided_by_membership_id IS NOT NULL AND void_reason IS NOT NULL "
            "AND reversal_journal_entry_id IS NOT NULL)",
            name="ck_ap_cd_notes_void_req",
        ),
        sa.CheckConstraint("version >= 1", name="ck_ap_cd_notes_version_pos"),
    )
    op.create_index("ix_ap_cd_notes_tenant_id", "ap_credit_debit_notes", ["tenant_id"])
    op.create_index(
        "uq_ap_cd_notes_tenant_note_number",
        "ap_credit_debit_notes",
        ["tenant_id", "note_number"],
        unique=True,
        postgresql_where=sa.text("note_number IS NOT NULL"),
    )
    op.create_index(
        "uq_ap_cd_notes_dup_supplier_note_fy",
        "ap_credit_debit_notes",
        [
            "tenant_id",
            "supplier_id",
            "note_type",
            "normalized_supplier_note_number",
            "supplier_note_fy_code",
        ],
        unique=True,
        postgresql_where=sa.text("status <> 'void' AND deleted_at IS NULL"),
    )
    op.create_index(
        "ix_ap_cd_notes_tenant_orig_bill",
        "ap_credit_debit_notes",
        ["tenant_id", "original_bill_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    _enable_force_rls("ap_credit_debit_notes", allow_delete=True)

    # 7. ap_credit_debit_note_lines
    op.create_table(
        "ap_credit_debit_note_lines",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("note_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("original_bill_line_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("grn_reversal_line_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column(
            "is_quantity_settlement",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("offset_account_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("tax_rate_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("description", sa.String(240), nullable=False),
        sa.Column("hsn_sac_code_snapshot", sa.String(8), nullable=True),
        sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
        sa.Column("unit_price", sa.Numeric(18, 4), nullable=False),
        sa.Column("taxable_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("grni_amount", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("ppv_amount", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column(
            "itc_eligibility", sa.String(24), nullable=False, server_default="not_applicable"
        ),
        sa.Column(
            "cgst_rate_pct_snapshot",
            sa.Numeric(5, 2),
            nullable=False,
            server_default=sa.text("0.00"),
        ),
        sa.Column(
            "sgst_rate_pct_snapshot",
            sa.Numeric(5, 2),
            nullable=False,
            server_default=sa.text("0.00"),
        ),
        sa.Column(
            "igst_rate_pct_snapshot",
            sa.Numeric(5, 2),
            nullable=False,
            server_default=sa.text("0.00"),
        ),
        sa.Column("cgst_amount", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("sgst_amount", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("igst_amount", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("tax_amount", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("line_total", sa.Numeric(18, 2), nullable=False),
        sa.UniqueConstraint("tenant_id", "id", name="uq_ap_cd_note_lines_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id", "note_id", "line_number", name="uq_ap_cd_note_lines_tenant_note_line"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "note_id"],
            ["ap_credit_debit_notes.tenant_id", "ap_credit_debit_notes.id"],
            name="fk_ap_cd_note_lines_tenant_note",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "original_bill_line_id"],
            ["ap_bill_lines.tenant_id", "ap_bill_lines.id"],
            name="fk_ap_cd_note_lines_tenant_orig_line",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "grn_reversal_line_id"],
            ["proc_goods_receipt_reversal_lines.tenant_id", "proc_goods_receipt_reversal_lines.id"],
            name="fk_ap_cd_note_lines_tenant_rts_line",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "offset_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_ap_cd_note_lines_tenant_offset_acct",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "tax_rate_id"],
            ["fin_tax_rates.tenant_id", "fin_tax_rates.id"],
            name="fk_ap_cd_note_lines_tenant_tax_rate",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "line_number >= 1 AND line_number <= 200", name="ck_ap_cd_note_lines_line_no_range"
        ),
        sa.CheckConstraint(
            "quantity > 0 AND quantity <= 1000000", name="ck_ap_cd_note_lines_qty_range"
        ),
        sa.CheckConstraint(
            "unit_price >= 0 AND unit_price <= 9999999.9999",
            name="ck_ap_cd_note_lines_price_range",
        ),
        sa.CheckConstraint(
            "itc_eligibility IN ('eligible', 'ineligible', 'not_applicable')",
            name="ck_ap_cd_note_lines_itc_valid",
        ),
        sa.CheckConstraint(
            "taxable_amount >= 0 AND grni_amount >= 0 "
            "AND cgst_amount >= 0 AND sgst_amount >= 0 AND igst_amount >= 0 "
            "AND tax_amount >= 0 AND line_total >= 0",
            name="ck_ap_cd_note_lines_amounts_nn",
        ),
    )
    op.create_index("ix_ap_cd_note_lines_tenant_id", "ap_credit_debit_note_lines", ["tenant_id"])
    _enable_force_rls("ap_credit_debit_note_lines", allow_delete=True)

    # 8. Immutability triggers (mirroring 3D-1 0018)
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_ap_bill_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF OLD.status IN ('posted', 'void') THEN
                    RAISE EXCEPTION 'Posted or voided AP bills cannot be deleted'
                        USING ERRCODE = '42501';
                END IF;
                RETURN OLD;
            END IF;

            IF OLD.status = 'void' THEN
                RAISE EXCEPTION 'Voided AP bills are permanently immutable'
                    USING ERRCODE = '42501';
            END IF;

            IF OLD.status = 'posted' THEN
                IF NEW.id IS DISTINCT FROM OLD.id
                   OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
                   OR NEW.bill_number IS DISTINCT FROM OLD.bill_number
                   OR NEW.series_prefix IS DISTINCT FROM OLD.series_prefix
                   OR NEW.bill_kind IS DISTINCT FROM OLD.bill_kind
                   OR NEW.standalone_classification IS DISTINCT FROM OLD.standalone_classification
                   OR NEW.standalone_justification IS DISTINCT FROM OLD.standalone_justification
                   OR NEW.supplier_invoice_number IS DISTINCT FROM OLD.supplier_invoice_number
                   OR NEW.normalized_supplier_invoice_number
                      IS DISTINCT FROM OLD.normalized_supplier_invoice_number
                   OR NEW.supplier_invoice_date IS DISTINCT FROM OLD.supplier_invoice_date
                   OR NEW.supplier_invoice_fy_code IS DISTINCT FROM OLD.supplier_invoice_fy_code
                   OR NEW.posting_date IS DISTINCT FROM OLD.posting_date
                   OR NEW.due_date IS DISTINCT FROM OLD.due_date
                   OR NEW.supplier_id IS DISTINCT FROM OLD.supplier_id
                   OR NEW.purchase_order_id IS DISTINCT FROM OLD.purchase_order_id
                   OR NEW.fiscal_year_id IS DISTINCT FROM OLD.fiscal_year_id
                   OR NEW.fiscal_period_id IS DISTINCT FROM OLD.fiscal_period_id
                   OR NEW.journal_entry_id IS DISTINCT FROM OLD.journal_entry_id
                   OR NEW.currency IS DISTINCT FROM OLD.currency
                   OR NEW.supply_type IS DISTINCT FROM OLD.supply_type
                   OR NEW.price_mode IS DISTINCT FROM OLD.price_mode
                   OR NEW.taxable_subtotal IS DISTINCT FROM OLD.taxable_subtotal
                   OR NEW.discount_total IS DISTINCT FROM OLD.discount_total
                   OR NEW.cgst_total IS DISTINCT FROM OLD.cgst_total
                   OR NEW.sgst_total IS DISTINCT FROM OLD.sgst_total
                   OR NEW.igst_total IS DISTINCT FROM OLD.igst_total
                   OR NEW.tax_total IS DISTINCT FROM OLD.tax_total
                   OR NEW.eligible_itc_total IS DISTINCT FROM OLD.eligible_itc_total
                   OR NEW.ineligible_itc_total IS DISTINCT FROM OLD.ineligible_itc_total
                   OR NEW.ppv_total IS DISTINCT FROM OLD.ppv_total
                   OR NEW.round_off_amount IS DISTINCT FROM OLD.round_off_amount
                   OR NEW.grand_total IS DISTINCT FROM OLD.grand_total
                   OR NEW.posted_at IS DISTINCT FROM OLD.posted_at
                   OR NEW.posted_by_membership_id IS DISTINCT FROM OLD.posted_by_membership_id
                   OR NEW.deleted_at IS DISTINCT FROM OLD.deleted_at
                   OR NEW.status <> 'void'
                   OR NEW.reversal_journal_entry_id IS NULL
                   OR OLD.amount_paid <> 0
                THEN
                    RAISE EXCEPTION 'Posted AP bills are immutable except void'
                        USING ERRCODE = '42501';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_ap_bills_immutable
            BEFORE UPDATE OR DELETE ON ap_bills
            FOR EACH ROW EXECUTE FUNCTION prevent_ap_bill_mutation();

        CREATE OR REPLACE FUNCTION prevent_ap_bill_line_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            v_parent_ids UUID[] := ARRAY[]::UUID[];
            v_pid UUID;
            v_tid UUID;
            v_status TEXT;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                v_tid := NEW.tenant_id;
                v_parent_ids := ARRAY[NEW.bill_id];
            ELSIF TG_OP = 'DELETE' THEN
                v_tid := OLD.tenant_id;
                v_parent_ids := ARRAY[OLD.bill_id];
            ELSE
                IF OLD.tenant_id <> NEW.tenant_id THEN
                    RAISE EXCEPTION 'Cannot move AP bill line across tenants'
                        USING ERRCODE = '42501';
                END IF;
                v_tid := NEW.tenant_id;
                IF OLD.bill_id = NEW.bill_id THEN
                    v_parent_ids := ARRAY[NEW.bill_id];
                ELSIF OLD.bill_id < NEW.bill_id THEN
                    v_parent_ids := ARRAY[OLD.bill_id, NEW.bill_id];
                ELSE
                    v_parent_ids := ARRAY[NEW.bill_id, OLD.bill_id];
                END IF;
            END IF;

            FOREACH v_pid IN ARRAY v_parent_ids LOOP
                SELECT status INTO v_status FROM ap_bills
                WHERE tenant_id = v_tid AND id = v_pid FOR UPDATE;
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Parent AP bill % not found', v_pid
                        USING ERRCODE = '23503';
                END IF;
                IF v_status IN ('posted', 'void') THEN
                    RAISE EXCEPTION 'AP bill lines immutable for posted/void bill %', v_pid
                        USING ERRCODE = '42501';
                END IF;
            END LOOP;
            IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_ap_bill_lines_immutable
            BEFORE INSERT OR UPDATE OR DELETE ON ap_bill_lines
            FOR EACH ROW EXECUTE FUNCTION prevent_ap_bill_line_mutation();

        CREATE OR REPLACE FUNCTION prevent_ap_cd_note_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF OLD.status IN ('posted', 'void') THEN
                    RAISE EXCEPTION 'Posted or voided AP notes cannot be deleted'
                        USING ERRCODE = '42501';
                END IF;
                RETURN OLD;
            END IF;
            IF OLD.status = 'void' THEN
                RAISE EXCEPTION 'Voided AP notes are permanently immutable'
                    USING ERRCODE = '42501';
            END IF;
            IF OLD.status = 'posted' THEN
                IF NEW.id IS DISTINCT FROM OLD.id
                   OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
                   OR NEW.note_number IS DISTINCT FROM OLD.note_number
                   OR NEW.note_type IS DISTINCT FROM OLD.note_type
                   OR NEW.original_bill_id IS DISTINCT FROM OLD.original_bill_id
                   OR NEW.supplier_id IS DISTINCT FROM OLD.supplier_id
                   OR NEW.normalized_supplier_note_number
                      IS DISTINCT FROM OLD.normalized_supplier_note_number
                   OR NEW.supplier_note_fy_code IS DISTINCT FROM OLD.supplier_note_fy_code
                   OR NEW.journal_entry_id IS DISTINCT FROM OLD.journal_entry_id
                   OR NEW.posting_date IS DISTINCT FROM OLD.posting_date
                   OR NEW.currency IS DISTINCT FROM OLD.currency
                   OR NEW.taxable_subtotal IS DISTINCT FROM OLD.taxable_subtotal
                   OR NEW.cgst_total IS DISTINCT FROM OLD.cgst_total
                   OR NEW.sgst_total IS DISTINCT FROM OLD.sgst_total
                   OR NEW.igst_total IS DISTINCT FROM OLD.igst_total
                   OR NEW.tax_total IS DISTINCT FROM OLD.tax_total
                   OR NEW.eligible_itc_total IS DISTINCT FROM OLD.eligible_itc_total
                   OR NEW.ineligible_itc_total IS DISTINCT FROM OLD.ineligible_itc_total
                   OR NEW.ppv_total IS DISTINCT FROM OLD.ppv_total
                   OR NEW.round_off_amount IS DISTINCT FROM OLD.round_off_amount
                   OR NEW.grand_total IS DISTINCT FROM OLD.grand_total
                   OR NEW.deleted_at IS DISTINCT FROM OLD.deleted_at
                   OR NEW.status <> 'void'
                   OR NEW.reversal_journal_entry_id IS NULL
                THEN
                    RAISE EXCEPTION 'Posted AP notes are immutable except void'
                        USING ERRCODE = '42501';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_ap_cd_notes_immutable
            BEFORE UPDATE OR DELETE ON ap_credit_debit_notes
            FOR EACH ROW EXECUTE FUNCTION prevent_ap_cd_note_mutation();

        CREATE OR REPLACE FUNCTION prevent_ap_cd_note_line_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            v_parent_ids UUID[] := ARRAY[]::UUID[];
            v_pid UUID;
            v_tid UUID;
            v_status TEXT;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                v_tid := NEW.tenant_id;
                v_parent_ids := ARRAY[NEW.note_id];
            ELSIF TG_OP = 'DELETE' THEN
                v_tid := OLD.tenant_id;
                v_parent_ids := ARRAY[OLD.note_id];
            ELSE
                IF OLD.tenant_id <> NEW.tenant_id THEN
                    RAISE EXCEPTION 'Cannot move AP note line across tenants'
                        USING ERRCODE = '42501';
                END IF;
                v_tid := NEW.tenant_id;
                IF OLD.note_id = NEW.note_id THEN
                    v_parent_ids := ARRAY[NEW.note_id];
                ELSIF OLD.note_id < NEW.note_id THEN
                    v_parent_ids := ARRAY[OLD.note_id, NEW.note_id];
                ELSE
                    v_parent_ids := ARRAY[NEW.note_id, OLD.note_id];
                END IF;
            END IF;

            FOREACH v_pid IN ARRAY v_parent_ids LOOP
                SELECT status INTO v_status FROM ap_credit_debit_notes
                WHERE tenant_id = v_tid AND id = v_pid FOR UPDATE;
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Parent AP note % not found', v_pid
                        USING ERRCODE = '23503';
                END IF;
                IF v_status IN ('posted', 'void') THEN
                    RAISE EXCEPTION 'AP note lines immutable for posted/void note %', v_pid
                        USING ERRCODE = '42501';
                END IF;
            END LOOP;
            IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_ap_cd_note_lines_immutable
            BEFORE INSERT OR UPDATE OR DELETE ON ap_credit_debit_note_lines
            FOR EACH ROW EXECUTE FUNCTION prevent_ap_cd_note_line_mutation();
        """
    )


def downgrade() -> None:
    # Fail-closed downgrade guards: block if any AP rows or GRNI allocation metadata exist.
    for tbl in (
        "ap_credit_debit_note_lines",
        "ap_credit_debit_notes",
        "ap_bill_lines",
        "ap_bills",
        "ap_number_sequences",
    ):
        op.execute(f"ALTER TABLE {tbl} ADD CONSTRAINT ck_{tbl}_empty_downgrade CHECK (false);")
        op.execute(f"ALTER TABLE {tbl} DROP CONSTRAINT ck_{tbl}_empty_downgrade;")
    op.execute(
        "ALTER TABLE proc_goods_receipt_lines "
        "ADD CONSTRAINT ck_pgrl_grni_empty_downgrade CHECK (grni_credit_amount IS NULL);"
    )
    op.execute(
        "ALTER TABLE proc_goods_receipt_lines DROP CONSTRAINT ck_pgrl_grni_empty_downgrade;"
    )
    op.execute(
        "ALTER TABLE proc_goods_receipt_reversal_lines "
        "ADD CONSTRAINT ck_pgrrl_alloc_empty_downgrade CHECK (grni_qty_reversed IS NULL);"
    )
    op.execute(
        "ALTER TABLE proc_goods_receipt_reversal_lines "
        "DROP CONSTRAINT ck_pgrrl_alloc_empty_downgrade;"
    )

    for tbl, trig in (
        ("ap_credit_debit_note_lines", "trg_ap_cd_note_lines_immutable"),
        ("ap_credit_debit_notes", "trg_ap_cd_notes_immutable"),
        ("ap_bill_lines", "trg_ap_bill_lines_immutable"),
        ("ap_bills", "trg_ap_bills_immutable"),
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {trig} ON {tbl};")
    for fn in (
        "prevent_ap_cd_note_line_mutation",
        "prevent_ap_cd_note_mutation",
        "prevent_ap_bill_line_mutation",
        "prevent_ap_bill_mutation",
    ):
        op.execute(f"DROP FUNCTION IF EXISTS {fn}();")

    for tbl in (
        "ap_credit_debit_note_lines",
        "ap_credit_debit_notes",
        "ap_bill_lines",
        "ap_bills",
        "ap_number_sequences",
    ):
        op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")
        op.drop_table(tbl)

    op.drop_constraint("grni_alloc_consistent", "proc_goods_receipt_reversal_lines", type_="check")
    op.drop_constraint(
        "return_attribution_valid", "proc_goods_receipt_reversal_lines", type_="check"
    )
    for col in (
        "legacy_adj_debit_amount",
        "billed_grni_debit_amount",
        "grni_debit_amount",
        "billed_qty_returned",
        "legacy_qty_reversed",
        "grni_qty_reversed",
        "return_attribution",
    ):
        op.drop_column("proc_goods_receipt_reversal_lines", col)

    op.drop_constraint("grni_credit_amount_nn", "proc_goods_receipt_lines", type_="check")
    op.drop_column("proc_goods_receipt_lines", "grni_credit_amount")

    for col, fk_name in reversed(_ORG_AP_ACCT_FKS):
        op.drop_constraint(fk_name, "organization_settings", type_="foreignkey")
        op.drop_column("organization_settings", col)
    op.drop_constraint(
        "org_settings_ap_price_var_tol_range", "organization_settings", type_="check"
    )
    op.drop_column("organization_settings", "ap_price_variance_tolerance_pct")
    op.drop_column("organization_settings", "ap_allow_self_issue_bill")
