"""Create Sub-Phase 3D-1 AR Invoicing, Tax/GST & Credit/Debit Notes schema.

Revision ID: 20261220_0018
Revises: 20261216_0017
Create Date: 2026-12-20 16:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261220_0018"
down_revision: str | Sequence[str] | None = "20261216_0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_AR_ALL_TABLES: tuple[str, ...] = (
    "fin_tax_rates",
    "ar_number_sequences",
    "ar_invoices",
    "ar_invoice_lines",
    "ar_credit_debit_notes",
    "ar_credit_debit_note_lines",
)

_ORG_NEW_COLS: tuple[str, ...] = (
    "gst_registered",
    "is_composition_scheme",
    "gstin",
    "gst_state_code",
    "annual_turnover_over_5cr",
    "einvoice_applicability",
    "tax_inclusive_pricing_default",
    "invoice_rounding_mode",
    "allow_self_issue_invoice",
    "default_invoice_series_prefix",
    "ar_control_account_id",
    "default_sales_revenue_account_id",
    "default_service_revenue_account_id",
    "sales_contra_account_id",
    "round_off_income_account_id",
    "round_off_expense_account_id",
)

_ORG_ACCT_FKS: tuple[tuple[str, str], ...] = (
    ("ar_control_account_id", "fk_org_settings_tenant_ar_ctrl_acct"),
    ("default_sales_revenue_account_id", "fk_org_settings_tenant_sales_rev_acct"),
    ("default_service_revenue_account_id", "fk_org_settings_tenant_svc_rev_acct"),
    ("sales_contra_account_id", "fk_org_settings_tenant_sales_contra_acct"),
    ("round_off_income_account_id", "fk_org_settings_tenant_round_inc_acct"),
    ("round_off_expense_account_id", "fk_org_settings_tenant_round_exp_acct"),
)


def _column_exists(conn: sa.Connection, table: str, column: str) -> bool:
    return (
        conn.execute(
            sa.text(
                "SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = :tbl AND column_name = :col"
            ),
            {"tbl": table, "col": column},
        ).first()
        is not None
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


def upgrade() -> None:
    """Create 3D-1 AR/GST schema, additive extensions, FORCE RLS, and immutability triggers."""
    conn = op.get_bind()

    # Preflight checks
    for tbl in _AR_ALL_TABLES:
        if _table_exists(conn, tbl):
            raise RuntimeError(f"Preflight failed: table {tbl} already exists.")
    for col in _ORG_NEW_COLS:
        if _column_exists(conn, "organization_settings", col):
            raise RuntimeError(f"Preflight failed: organization_settings.{col} already exists.")

    # 1. Create fin_tax_rates first (referenced by sales_products.default_tax_rate_id)
    op.create_table(
        "fin_tax_rates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("tax_regime", sa.String(length=24), nullable=False),
        sa.Column("rate_pct", sa.Numeric(precision=6, scale=3), nullable=False),
        sa.Column(
            "cgst_rate_pct",
            sa.Numeric(precision=6, scale=3),
            nullable=False,
            server_default="0.000",
        ),
        sa.Column(
            "sgst_rate_pct",
            sa.Numeric(precision=6, scale=3),
            nullable=False,
            server_default="0.000",
        ),
        sa.Column(
            "igst_rate_pct",
            sa.Numeric(precision=6, scale=3),
            nullable=False,
            server_default="0.000",
        ),
        sa.Column("output_cgst_account_id", sa.Uuid(), nullable=True),
        sa.Column("output_sgst_account_id", sa.Uuid(), nullable=True),
        sa.Column("output_igst_account_id", sa.Uuid(), nullable=True),
        sa.Column("input_cgst_account_id", sa.Uuid(), nullable=True),
        sa.Column("input_sgst_account_id", sa.Uuid(), nullable=True),
        sa.Column("input_igst_account_id", sa.Uuid(), nullable=True),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column(
            "is_reverse_charge_eligible",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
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
        sa.PrimaryKeyConstraint("id", name="pk_fin_tax_rates"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_fin_tax_rates_tenant_id_id"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name="fk_fin_tax_rates_tenant_id_organizations",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "output_cgst_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_fin_tax_rates_tenant_out_cgst",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "output_sgst_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_fin_tax_rates_tenant_out_sgst",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "output_igst_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_fin_tax_rates_tenant_out_igst",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "input_cgst_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_fin_tax_rates_tenant_in_cgst",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "input_sgst_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_fin_tax_rates_tenant_in_sgst",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "input_igst_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_fin_tax_rates_tenant_in_igst",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "tax_regime IN ('gst', 'generic', 'exempt', 'nil_rated', 'non_gst')",
            name="ck_fin_tax_rates_tax_regime_valid",
        ),
        sa.CheckConstraint(
            "rate_pct >= 0 AND rate_pct <= 100",
            name="ck_fin_tax_rates_rate_pct_range",
        ),
        sa.CheckConstraint(
            "cgst_rate_pct >= 0 AND sgst_rate_pct >= 0 AND igst_rate_pct >= 0",
            name="ck_fin_tax_rates_component_rates_non_negative",
        ),
        sa.CheckConstraint(
            "tax_regime <> 'gst' OR (cgst_rate_pct + sgst_rate_pct = rate_pct "
            "AND igst_rate_pct = rate_pct)",
            name="ck_fin_tax_rates_gst_component_split_valid",
        ),
        sa.CheckConstraint(
            "tax_regime NOT IN ('exempt', 'nil_rated', 'non_gst', 'generic') OR "
            "(rate_pct = 0 AND cgst_rate_pct = 0 AND sgst_rate_pct = 0 AND igst_rate_pct = 0)",
            name="ck_fin_tax_rates_non_gst_zero_rate_only",
        ),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="ck_fin_tax_rates_effective_dates_valid",
        ),
        sa.CheckConstraint("version >= 1", name="ck_fin_tax_rates_version_positive"),
    )
    op.create_index("ix_fin_tax_rates_tenant_id", "fin_tax_rates", ["tenant_id"])
    op.create_index(
        "uq_fin_tax_rates_tenant_lower_code",
        "fin_tax_rates",
        ["tenant_id", sa.text("lower(code)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_fin_tax_rates_tenant_active_regime",
        "fin_tax_rates",
        ["tenant_id", "is_active", "tax_regime"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 2. Additive extensions on organization_settings, branches, crm_accounts, sales_products
    op.add_column(
        "organization_settings",
        sa.Column("gst_registered", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "organization_settings",
        sa.Column(
            "is_composition_scheme",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column("organization_settings", sa.Column("gstin", sa.String(length=15), nullable=True))
    op.add_column(
        "organization_settings", sa.Column("gst_state_code", sa.String(length=2), nullable=True)
    )
    op.add_column(
        "organization_settings",
        sa.Column(
            "annual_turnover_over_5cr",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "organization_settings",
        sa.Column(
            "einvoice_applicability",
            sa.String(length=24),
            nullable=False,
            server_default="unknown",
        ),
    )
    op.add_column(
        "organization_settings",
        sa.Column(
            "tax_inclusive_pricing_default",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "organization_settings",
        sa.Column(
            "invoice_rounding_mode",
            sa.String(length=24),
            nullable=False,
            server_default="none",
        ),
    )
    op.add_column(
        "organization_settings",
        sa.Column(
            "allow_self_issue_invoice",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "organization_settings",
        sa.Column(
            "default_invoice_series_prefix",
            sa.String(length=4),
            nullable=False,
            server_default="INV",
        ),
    )
    for col, fk_name in _ORG_ACCT_FKS:
        op.add_column("organization_settings", sa.Column(col, sa.Uuid(), nullable=True))
        op.create_foreign_key(
            fk_name,
            "organization_settings",
            "fin_accounts",
            ["tenant_id", col],
            ["tenant_id", "id"],
            ondelete="RESTRICT",
        )
    op.create_check_constraint(
        "org_settings_gstin_len",
        "organization_settings",
        "gstin IS NULL OR length(gstin) = 15",
    )
    op.create_check_constraint(
        "org_settings_gst_state_format",
        "organization_settings",
        "gst_state_code IS NULL OR gst_state_code ~ '^[0-9]{2}$'",
    )
    op.create_check_constraint(
        "org_settings_einvoice_applicability_valid",
        "organization_settings",
        "einvoice_applicability IN ('unknown', 'applicable', 'not_applicable')",
    )
    op.create_check_constraint(
        "org_settings_invoice_rounding_mode_valid",
        "organization_settings",
        "invoice_rounding_mode IN ('none', 'rupee_nearest')",
    )
    op.create_check_constraint(
        "org_settings_default_inv_prefix_format",
        "organization_settings",
        "default_invoice_series_prefix ~ '^[A-Z0-9]{1,4}$'",
    )

    op.add_column("branches", sa.Column("gstin", sa.String(length=15), nullable=True))
    op.add_column("branches", sa.Column("state_code", sa.String(length=2), nullable=True))
    op.add_column(
        "branches", sa.Column("billing_address", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )

    op.add_column("crm_accounts", sa.Column("tax_id", sa.String(length=64), nullable=True))
    op.add_column(
        "crm_accounts", sa.Column("tax_registration_type", sa.String(length=24), nullable=True)
    )
    op.add_column("crm_accounts", sa.Column("country_code", sa.String(length=2), nullable=True))
    op.add_column("crm_accounts", sa.Column("state_code", sa.String(length=16), nullable=True))
    op.create_check_constraint(
        "tax_registration_type_valid",
        "crm_accounts",
        "tax_registration_type IS NULL OR tax_registration_type IN "
        "('registered', 'unregistered', 'composition', 'sez', 'overseas')",
    )

    op.add_column("sales_products", sa.Column("hsn_sac_code", sa.String(length=8), nullable=True))
    op.add_column("sales_products", sa.Column("default_tax_rate_id", sa.Uuid(), nullable=True))
    op.create_check_constraint(
        "hsn_sac_code_format",
        "sales_products",
        "hsn_sac_code IS NULL OR hsn_sac_code ~ '^[0-9]{4,8}$'",
    )
    op.create_foreign_key(
        "fk_sales_products_tenant_tax_rate",
        "sales_products",
        "fin_tax_rates",
        ["tenant_id", "default_tax_rate_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )

    # 3. Widen sales_orders invoicing_status CHECK for Decision #1 / A2 / A21
    op.drop_constraint("ck_sales_orders_invoicing_status_valid", "sales_orders", type_="check")
    op.create_check_constraint(
        "ck_sales_orders_invoicing_status_valid",
        "sales_orders",
        "invoicing_status IN "
        "('not_ready', 'ready_for_invoicing', 'handed_off', 'partially_invoiced', 'invoiced')",
    )
    op.drop_constraint(
        "ck_sales_orders_invoicing_handoff_consistency", "sales_orders", type_="check"
    )
    op.create_check_constraint(
        "ck_sales_orders_invoicing_handoff_consistency",
        "sales_orders",
        "(invoicing_status IN ('handed_off', 'partially_invoiced', 'invoiced') "
        "AND status = 'confirmed' AND invoicing_handoff_at IS NOT NULL) "
        "OR (invoicing_status NOT IN ('handed_off', 'partially_invoiced', 'invoiced'))",
    )

    # 4. ar_number_sequences (with last_issued_date monotonicity — A18)
    op.create_table(
        "ar_number_sequences",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("doc_type", sa.String(length=24), nullable=False),
        sa.Column("series_prefix", sa.String(length=4), nullable=False),
        sa.Column("fiscal_year_id", sa.Uuid(), nullable=False),
        sa.Column("fy_short_code", sa.String(length=4), nullable=False),
        sa.Column("last_number", sa.BigInteger(), nullable=False, server_default="1"),
        sa.Column("last_issued_date", sa.Date(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_ar_number_sequences"),
        sa.UniqueConstraint(
            "tenant_id",
            "doc_type",
            "series_prefix",
            "fiscal_year_id",
            name="uq_ar_number_sequences_tenant_series_fy",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name="fk_ar_number_sequences_tenant_id_organizations",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "fiscal_year_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            name="fk_ar_number_sequences_tenant_fy",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "doc_type IN ('invoice', 'credit_note', 'debit_note')",
            name="ck_ar_number_sequences_doc_type_valid",
        ),
        sa.CheckConstraint(
            "series_prefix ~ '^[A-Z0-9]{1,4}$'",
            name="ck_ar_number_sequences_series_prefix_format",
        ),
        sa.CheckConstraint(
            "fy_short_code ~ '^[0-9]{4}$'",
            name="ck_ar_number_sequences_fy_short_code_format",
        ),
        sa.CheckConstraint(
            "last_number >= 1 AND last_number <= 999999",
            name="ck_ar_number_sequences_last_number_range",
        ),
    )
    op.create_index("ix_ar_number_sequences_tenant_id", "ar_number_sequences", ["tenant_id"])

    # 5. ar_invoices
    op.create_table(
        "ar_invoices",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_number", sa.String(length=16), nullable=True),
        sa.Column("series_prefix", sa.String(length=4), nullable=False, server_default="INV"),
        sa.Column("fiscal_year_id", sa.Uuid(), nullable=True),
        sa.Column("fiscal_period_id", sa.Uuid(), nullable=True),
        sa.Column("journal_entry_id", sa.Uuid(), nullable=True),
        sa.Column("reversal_journal_entry_id", sa.Uuid(), nullable=True),
        sa.Column("sales_order_id", sa.Uuid(), nullable=True),
        sa.Column("branch_id", sa.Uuid(), nullable=True),
        sa.Column("crm_account_id", sa.Uuid(), nullable=False),
        sa.Column("contact_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="draft"),
        sa.Column("invoice_date", sa.Date(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("supply_type", sa.String(length=24), nullable=False),
        sa.Column("price_mode", sa.String(length=16), nullable=False, server_default="exclusive"),
        sa.Column("is_b2b", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("reverse_charge", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("place_of_supply_rule", sa.String(length=32), nullable=True),
        sa.Column("place_of_supply_state_code", sa.String(length=2), nullable=True),
        sa.Column("place_of_supply_override_reason", sa.String(length=255), nullable=True),
        sa.Column("supplier_legal_name_snapshot", sa.String(length=160), nullable=True),
        sa.Column("supplier_gstin_snapshot", sa.String(length=15), nullable=True),
        sa.Column("supplier_state_code_snapshot", sa.String(length=2), nullable=True),
        sa.Column(
            "supplier_address_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column("customer_name_snapshot", sa.String(length=160), nullable=True),
        sa.Column("customer_gstin_snapshot", sa.String(length=64), nullable=True),
        sa.Column("customer_tax_reg_type_snapshot", sa.String(length=24), nullable=True),
        sa.Column("customer_state_code_snapshot", sa.String(length=16), nullable=True),
        sa.Column(
            "billing_address_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column(
            "shipping_address_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column(
            "taxable_subtotal", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column(
            "discount_total", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column(
            "cgst_total", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column(
            "sgst_total", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column(
            "igst_total", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column(
            "tax_total", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column(
            "round_off_amount", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column(
            "grand_total", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column(
            "amount_paid", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column("einvoice_irn", sa.String(length=64), nullable=True),
        sa.Column("einvoice_ack_no", sa.String(length=32), nullable=True),
        sa.Column("einvoice_ack_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("einvoice_signed_qr", sa.Text(), nullable=True),
        sa.Column("einvoice_status", sa.String(length=24), nullable=True),
        sa.Column("eway_bill_number", sa.String(length=20), nullable=True),
        sa.Column("eway_bill_valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("creator_membership_id", sa.Uuid(), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("issued_by_membership_id", sa.Uuid(), nullable=True),
        sa.Column("void_date", sa.Date(), nullable=True),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("voided_by_membership_id", sa.Uuid(), nullable=True),
        sa.Column("void_reason", sa.String(length=255), nullable=True),
        sa.Column("closed_period_override_reason", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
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
        sa.PrimaryKeyConstraint("id", name="pk_ar_invoices"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_ar_invoices_tenant_id_id"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name="fk_ar_invoices_tenant_id_organizations",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "fiscal_year_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            name="fk_ar_invoices_tenant_fy",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "fiscal_period_id"],
            ["fin_fiscal_periods.tenant_id", "fin_fiscal_periods.id"],
            name="fk_ar_invoices_tenant_period",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_ar_invoices_tenant_je",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "reversal_journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_ar_invoices_tenant_rev_je",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "sales_order_id"],
            ["sales_orders.tenant_id", "sales_orders.id"],
            name="fk_ar_invoices_tenant_so",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "branch_id"],
            ["branches.tenant_id", "branches.id"],
            name="fk_ar_invoices_tenant_branch",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "crm_account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_ar_invoices_tenant_account",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "contact_id"],
            ["crm_contacts.tenant_id", "crm_contacts.id"],
            name="fk_ar_invoices_tenant_contact",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "creator_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ar_invoices_tenant_creator",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "issued_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ar_invoices_tenant_issuer",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "voided_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ar_invoices_tenant_voider",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint("status IN ('draft', 'issued', 'void')", name="ck_ar_invoices_status_valid"),
        sa.CheckConstraint(
            "series_prefix ~ '^[A-Z0-9]{1,4}$'", name="ck_ar_invoices_series_prefix_format"
        ),
        sa.CheckConstraint(
            "invoice_number IS NULL OR invoice_number ~ '^[A-Z0-9/-]{1,16}$'",
            name="ck_ar_invoices_invoice_number_format",
        ),
        sa.CheckConstraint("due_date >= invoice_date", name="ck_ar_invoices_due_date_valid"),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_ar_invoices_currency_iso",
        ),
        sa.CheckConstraint(
            "supply_type IN ('intra_state', 'inter_state', 'non_gst')",
            name="ck_ar_invoices_supply_type_valid",
        ),
        sa.CheckConstraint(
            "price_mode IN ('exclusive', 'inclusive')", name="ck_ar_invoices_price_mode_valid"
        ),
        sa.CheckConstraint("taxable_subtotal >= 0", name="ck_ar_invoices_taxable_subtotal_non_neg"),
        sa.CheckConstraint("discount_total >= 0", name="ck_ar_invoices_discount_total_non_neg"),
        sa.CheckConstraint(
            "cgst_total >= 0 AND sgst_total >= 0 AND igst_total >= 0",
            name="ck_ar_invoices_tax_components_non_neg",
        ),
        sa.CheckConstraint(
            "tax_total = cgst_total + sgst_total + igst_total", name="ck_ar_invoices_tax_total_eq"
        ),
        sa.CheckConstraint(
            "round_off_amount >= -0.49 AND round_off_amount <= 0.50",
            name="ck_ar_invoices_round_off_range",
        ),
        sa.CheckConstraint(
            "grand_total = taxable_subtotal + tax_total + round_off_amount",
            name="ck_ar_invoices_grand_total_eq",
        ),
        sa.CheckConstraint(
            "grand_total >= 0 AND grand_total <= 999999999999999.99",
            name="ck_ar_invoices_grand_total_range",
        ),
        sa.CheckConstraint("amount_paid >= 0", name="ck_ar_invoices_amount_paid_non_neg"),
        sa.CheckConstraint(
            "supply_type <> 'intra_state' OR igst_total = 0", name="ck_ar_invoices_intra_no_igst"
        ),
        sa.CheckConstraint(
            "supply_type <> 'inter_state' OR (cgst_total = 0 AND sgst_total = 0)",
            name="ck_ar_invoices_inter_no_cgst_sgst",
        ),
        sa.CheckConstraint(
            "(status = 'draft' AND invoice_number IS NULL) OR "
            "(status IN ('issued', 'void') AND invoice_number IS NOT NULL "
            "AND issued_at IS NOT NULL AND journal_entry_id IS NOT NULL "
            "AND grand_total > 0 AND deleted_at IS NULL)",
            name="ck_ar_invoices_issued_invariants",
        ),
        sa.CheckConstraint(
            "status <> 'void' OR (void_date IS NOT NULL AND voided_at IS NOT NULL "
            "AND reversal_journal_entry_id IS NOT NULL AND void_date >= invoice_date)",
            name="ck_ar_invoices_void_invariants",
        ),
        sa.CheckConstraint(
            "einvoice_status IS NULL OR einvoice_status IN "
            "('pending', 'generated', 'cancelled', 'not_applicable')",
            name="ck_ar_invoices_einvoice_status_valid",
        ),
        sa.CheckConstraint(
            "notes IS NULL OR length(notes) <= 10000", name="ck_ar_invoices_notes_len"
        ),
        sa.CheckConstraint("version >= 1", name="ck_ar_invoices_version_positive"),
    )
    op.create_index("ix_ar_invoices_tenant_id", "ar_invoices", ["tenant_id"])
    op.create_index(
        "uq_ar_invoices_tenant_number",
        "ar_invoices",
        ["tenant_id", "invoice_number"],
        unique=True,
        postgresql_where=sa.text("invoice_number IS NOT NULL"),
    )
    op.create_index(
        "ix_ar_invoices_tenant_status_date",
        "ar_invoices",
        ["tenant_id", "status", "invoice_date"],
    )
    op.create_index("ix_ar_invoices_tenant_account", "ar_invoices", ["tenant_id", "crm_account_id"])
    op.create_index("ix_ar_invoices_tenant_so", "ar_invoices", ["tenant_id", "sales_order_id"])

    # 6. ar_invoice_lines
    op.create_table(
        "ar_invoice_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_id", sa.Uuid(), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("sales_order_line_id", sa.Uuid(), nullable=True),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.Column("revenue_account_id", sa.Uuid(), nullable=False),
        sa.Column("tax_rate_id", sa.Uuid(), nullable=True),
        sa.Column("sku_snapshot", sa.String(length=64), nullable=True),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column(
            "product_type_snapshot", sa.String(length=24), nullable=False, server_default="good"
        ),
        sa.Column("hsn_sac_code_snapshot", sa.String(length=8), nullable=True),
        sa.Column("unit_of_measure", sa.String(length=32), nullable=False, server_default="unit"),
        sa.Column("quantity", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("unit_price", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column(
            "discount_pct", sa.Numeric(precision=5, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column("line_gross", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column(
            "discount_amount", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column("taxable_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column(
            "tax_regime_snapshot", sa.String(length=24), nullable=False, server_default="non_gst"
        ),
        sa.Column(
            "tax_rate_pct_snapshot",
            sa.Numeric(precision=6, scale=3),
            nullable=False,
            server_default="0.000",
        ),
        sa.Column(
            "cgst_rate_pct_snapshot",
            sa.Numeric(precision=6, scale=3),
            nullable=False,
            server_default="0.000",
        ),
        sa.Column(
            "sgst_rate_pct_snapshot",
            sa.Numeric(precision=6, scale=3),
            nullable=False,
            server_default="0.000",
        ),
        sa.Column(
            "igst_rate_pct_snapshot",
            sa.Numeric(precision=6, scale=3),
            nullable=False,
            server_default="0.000",
        ),
        sa.Column(
            "cgst_amount", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column(
            "sgst_amount", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column(
            "igst_amount", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column(
            "tax_amount", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column("line_total", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_ar_invoice_lines"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_ar_invoice_lines_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id", "invoice_id", "line_number", name="uq_ar_invoice_lines_tenant_inv_line"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name="fk_ar_invoice_lines_tenant_id_organizations",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "invoice_id"],
            ["ar_invoices.tenant_id", "ar_invoices.id"],
            name="fk_ar_invoice_lines_tenant_invoice",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "sales_order_line_id"],
            ["sales_order_lines.tenant_id", "sales_order_lines.id"],
            name="fk_ar_invoice_lines_tenant_so_line",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_ar_invoice_lines_tenant_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "revenue_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_ar_invoice_lines_tenant_rev_acct",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "tax_rate_id"],
            ["fin_tax_rates.tenant_id", "fin_tax_rates.id"],
            name="fk_ar_invoice_lines_tenant_tax_rate",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "line_number >= 1 AND line_number <= 200", name="ck_ar_invoice_lines_line_number_range"
        ),
        sa.CheckConstraint(
            "product_type_snapshot IN ('good', 'service')",
            name="ck_ar_invoice_lines_product_type_valid",
        ),
        sa.CheckConstraint(
            "quantity > 0 AND quantity <= 1000000", name="ck_ar_invoice_lines_quantity_range"
        ),
        sa.CheckConstraint(
            "unit_price >= 0 AND unit_price <= 9999999.9999",
            name="ck_ar_invoice_lines_unit_price_range",
        ),
        sa.CheckConstraint(
            "discount_pct >= 0 AND discount_pct <= 100",
            name="ck_ar_invoice_lines_discount_pct_range",
        ),
        sa.CheckConstraint(
            "taxable_amount >= 0 AND tax_amount >= 0 AND line_total = taxable_amount + tax_amount",
            name="ck_ar_invoice_lines_totals_identity",
        ),
        sa.CheckConstraint(
            "tax_amount = cgst_amount + sgst_amount + igst_amount",
            name="ck_ar_invoice_lines_tax_split_identity",
        ),
    )
    op.create_index("ix_ar_invoice_lines_tenant_id", "ar_invoice_lines", ["tenant_id"])
    op.create_index(
        "ix_ar_invoice_lines_tenant_so_line",
        "ar_invoice_lines",
        ["tenant_id", "sales_order_line_id"],
    )

    # 7. ar_credit_debit_notes (NO affects_billed_qty — A2/A15)
    op.create_table(
        "ar_credit_debit_notes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("note_type", sa.String(length=16), nullable=False),
        sa.Column("note_number", sa.String(length=16), nullable=True),
        sa.Column("series_prefix", sa.String(length=4), nullable=False),
        sa.Column("original_invoice_id", sa.Uuid(), nullable=False),
        sa.Column("original_invoice_number_snapshot", sa.String(length=16), nullable=False),
        sa.Column("original_invoice_date_snapshot", sa.Date(), nullable=False),
        sa.Column("fiscal_year_id", sa.Uuid(), nullable=True),
        sa.Column("fiscal_period_id", sa.Uuid(), nullable=True),
        sa.Column("journal_entry_id", sa.Uuid(), nullable=True),
        sa.Column("reversal_journal_entry_id", sa.Uuid(), nullable=True),
        sa.Column("crm_account_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="draft"),
        sa.Column("note_date", sa.Date(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("supply_type", sa.String(length=24), nullable=False),
        sa.Column("place_of_supply_rule", sa.String(length=32), nullable=True),
        sa.Column("place_of_supply_state_code", sa.String(length=2), nullable=True),
        sa.Column("reason_code", sa.String(length=32), nullable=False),
        sa.Column("reason_text", sa.String(length=255), nullable=False),
        sa.Column(
            "sec_34_time_limit_exceeded",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "taxable_subtotal", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column(
            "cgst_total", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column(
            "sgst_total", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column(
            "igst_total", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column(
            "tax_total", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column(
            "round_off_amount", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column(
            "grand_total", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column("creator_membership_id", sa.Uuid(), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("issued_by_membership_id", sa.Uuid(), nullable=True),
        sa.Column("void_date", sa.Date(), nullable=True),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("voided_by_membership_id", sa.Uuid(), nullable=True),
        sa.Column("void_reason", sa.String(length=255), nullable=True),
        sa.Column("closed_period_override_reason", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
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
        sa.PrimaryKeyConstraint("id", name="pk_ar_credit_debit_notes"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_ar_cd_notes_tenant_id_id"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name="fk_ar_cd_notes_tenant_id_organizations",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "original_invoice_id"],
            ["ar_invoices.tenant_id", "ar_invoices.id"],
            name="fk_ar_cd_notes_tenant_orig_invoice",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "fiscal_year_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            name="fk_ar_cd_notes_tenant_fy",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "fiscal_period_id"],
            ["fin_fiscal_periods.tenant_id", "fin_fiscal_periods.id"],
            name="fk_ar_cd_notes_tenant_period",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_ar_cd_notes_tenant_je",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "reversal_journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_ar_cd_notes_tenant_rev_je",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "crm_account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_ar_cd_notes_tenant_account",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "creator_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ar_cd_notes_tenant_creator",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "issued_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ar_cd_notes_tenant_issuer",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "voided_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ar_cd_notes_tenant_voider",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "note_type IN ('credit_note', 'debit_note')",
            name="ck_ar_cd_notes_note_type_valid",
        ),
        sa.CheckConstraint("status IN ('draft', 'issued', 'void')", name="ck_ar_cd_notes_status_valid"),
        sa.CheckConstraint(
            "series_prefix ~ '^[A-Z0-9]{1,4}$'", name="ck_ar_cd_notes_series_prefix_format"
        ),
        sa.CheckConstraint(
            "note_number IS NULL OR note_number ~ '^[A-Z0-9/-]{1,16}$'",
            name="ck_ar_cd_notes_note_number_format",
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_ar_cd_notes_currency_iso",
        ),
        sa.CheckConstraint(
            "supply_type IN ('intra_state', 'inter_state', 'non_gst')",
            name="ck_ar_cd_notes_supply_type_valid",
        ),
        sa.CheckConstraint(
            "reason_code IN ('sales_return', 'price_correction', 'deficient_service', "
            "'tax_correction', 'additional_charge', 'other')",
            name="ck_ar_cd_notes_reason_code_valid",
        ),
        sa.CheckConstraint("taxable_subtotal >= 0", name="ck_ar_cd_notes_taxable_subtotal_non_neg"),
        sa.CheckConstraint(
            "cgst_total >= 0 AND sgst_total >= 0 AND igst_total >= 0",
            name="ck_ar_cd_notes_tax_components_non_neg",
        ),
        sa.CheckConstraint(
            "tax_total = cgst_total + sgst_total + igst_total", name="ck_ar_cd_notes_tax_total_eq"
        ),
        sa.CheckConstraint(
            "round_off_amount >= -0.49 AND round_off_amount <= 0.50",
            name="ck_ar_cd_notes_round_off_range",
        ),
        sa.CheckConstraint(
            "grand_total = taxable_subtotal + tax_total + round_off_amount",
            name="ck_ar_cd_notes_grand_total_eq",
        ),
        sa.CheckConstraint(
            "grand_total >= 0 AND grand_total <= 999999999999999.99",
            name="ck_ar_cd_notes_grand_total_range",
        ),
        sa.CheckConstraint(
            "supply_type <> 'intra_state' OR igst_total = 0", name="ck_ar_cd_notes_intra_no_igst"
        ),
        sa.CheckConstraint(
            "supply_type <> 'inter_state' OR (cgst_total = 0 AND sgst_total = 0)",
            name="ck_ar_cd_notes_inter_no_cgst_sgst",
        ),
        sa.CheckConstraint(
            "(status = 'draft' AND note_number IS NULL) OR "
            "(status IN ('issued', 'void') AND note_number IS NOT NULL "
            "AND issued_at IS NOT NULL AND journal_entry_id IS NOT NULL "
            "AND grand_total > 0 AND deleted_at IS NULL)",
            name="ck_ar_cd_notes_issued_invariants",
        ),
        sa.CheckConstraint(
            "status <> 'void' OR (void_date IS NOT NULL AND voided_at IS NOT NULL "
            "AND reversal_journal_entry_id IS NOT NULL AND void_date >= note_date)",
            name="ck_ar_cd_notes_void_invariants",
        ),
        sa.CheckConstraint(
            "notes IS NULL OR length(notes) <= 10000", name="ck_ar_cd_notes_notes_len"
        ),
        sa.CheckConstraint("version >= 1", name="ck_ar_cd_notes_version_positive"),
    )
    op.create_index("ix_ar_credit_debit_notes_tenant_id", "ar_credit_debit_notes", ["tenant_id"])
    op.create_index(
        "uq_ar_cd_notes_tenant_number",
        "ar_credit_debit_notes",
        ["tenant_id", "note_number"],
        unique=True,
        postgresql_where=sa.text("note_number IS NOT NULL"),
    )
    op.create_index(
        "ix_ar_cd_notes_tenant_orig_invoice",
        "ar_credit_debit_notes",
        ["tenant_id", "original_invoice_id"],
    )
    op.create_index(
        "ix_ar_cd_notes_tenant_status_date",
        "ar_credit_debit_notes",
        ["tenant_id", "status", "note_date"],
    )

    # 8. ar_credit_debit_note_lines (mandatory original_invoice_line_id — A15)
    op.create_table(
        "ar_credit_debit_note_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("note_id", sa.Uuid(), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("original_invoice_line_id", sa.Uuid(), nullable=False),
        sa.Column("revenue_account_id", sa.Uuid(), nullable=False),
        sa.Column("tax_rate_id", sa.Uuid(), nullable=True),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("hsn_sac_code_snapshot", sa.String(length=8), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("unit_price", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("taxable_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column(
            "tax_regime_snapshot", sa.String(length=24), nullable=False, server_default="non_gst"
        ),
        sa.Column(
            "tax_rate_pct_snapshot",
            sa.Numeric(precision=6, scale=3),
            nullable=False,
            server_default="0.000",
        ),
        sa.Column(
            "cgst_rate_pct_snapshot",
            sa.Numeric(precision=6, scale=3),
            nullable=False,
            server_default="0.000",
        ),
        sa.Column(
            "sgst_rate_pct_snapshot",
            sa.Numeric(precision=6, scale=3),
            nullable=False,
            server_default="0.000",
        ),
        sa.Column(
            "igst_rate_pct_snapshot",
            sa.Numeric(precision=6, scale=3),
            nullable=False,
            server_default="0.000",
        ),
        sa.Column(
            "cgst_amount", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column(
            "sgst_amount", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column(
            "igst_amount", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column(
            "tax_amount", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0.00"
        ),
        sa.Column("line_total", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_ar_credit_debit_note_lines"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_ar_cd_note_lines_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id", "note_id", "line_number", name="uq_ar_cd_note_lines_tenant_note_line"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name="fk_ar_cd_note_lines_tenant_id_organizations",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "note_id"],
            ["ar_credit_debit_notes.tenant_id", "ar_credit_debit_notes.id"],
            name="fk_ar_cd_note_lines_tenant_note",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "original_invoice_line_id"],
            ["ar_invoice_lines.tenant_id", "ar_invoice_lines.id"],
            name="fk_ar_cd_note_lines_tenant_orig_line",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "revenue_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_ar_cd_note_lines_tenant_acct",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "tax_rate_id"],
            ["fin_tax_rates.tenant_id", "fin_tax_rates.id"],
            name="fk_ar_cd_note_lines_tenant_tax_rate",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "line_number >= 1 AND line_number <= 200",
            name="ck_ar_cd_note_lines_line_number_range",
        ),
        sa.CheckConstraint(
            "quantity > 0 AND quantity <= 1000000", name="ck_ar_cd_note_lines_quantity_range"
        ),
        sa.CheckConstraint(
            "unit_price >= 0 AND unit_price <= 9999999.9999",
            name="ck_ar_cd_note_lines_unit_price_range",
        ),
        sa.CheckConstraint(
            "taxable_amount >= 0 AND tax_amount >= 0 AND line_total = taxable_amount + tax_amount",
            name="ck_ar_cd_note_lines_totals_identity",
        ),
        sa.CheckConstraint(
            "tax_amount = cgst_amount + sgst_amount + igst_amount",
            name="ck_ar_cd_note_lines_tax_split_identity",
        ),
    )
    op.create_index(
        "ix_ar_credit_debit_note_lines_tenant_id", "ar_credit_debit_note_lines", ["tenant_id"]
    )
    op.create_index(
        "ix_ar_cd_note_lines_tenant_orig_line",
        "ar_credit_debit_note_lines",
        ["tenant_id", "original_invoice_line_id"],
    )

    # 9. FORCE ROW LEVEL SECURITY + least-privilege grants
    for tbl in _AR_ALL_TABLES:
        op.execute(
            f"""
            ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;
            ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;
            CREATE POLICY {tbl}_tenant_isolation ON {tbl}
                USING (tenant_id = current_app_tenant_id())
                WITH CHECK (tenant_id = current_app_tenant_id());
            REVOKE TRUNCATE ON {tbl} FROM app_runtime;
            GRANT SELECT, INSERT, UPDATE, DELETE ON {tbl} TO app_runtime;
            """
        )

    # 10. Immutability triggers on ar_invoices, ar_invoice_lines, ar_credit_debit_notes, lines
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_ar_invoice_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF OLD.status IN ('issued', 'void') THEN
                    RAISE EXCEPTION 'Issued or voided AR invoices cannot be deleted'
                        USING ERRCODE = '42501';
                END IF;
                RETURN OLD;
            END IF;

            IF OLD.status = 'void' THEN
                RAISE EXCEPTION 'Voided AR invoices are permanently immutable'
                    USING ERRCODE = '42501';
            END IF;

            IF OLD.status = 'issued' THEN
                IF NEW.id IS DISTINCT FROM OLD.id
                   OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
                   OR NEW.invoice_number IS DISTINCT FROM OLD.invoice_number
                   OR NEW.series_prefix IS DISTINCT FROM OLD.series_prefix
                   OR NEW.fiscal_year_id IS DISTINCT FROM OLD.fiscal_year_id
                   OR NEW.fiscal_period_id IS DISTINCT FROM OLD.fiscal_period_id
                   OR NEW.journal_entry_id IS DISTINCT FROM OLD.journal_entry_id
                   OR NEW.sales_order_id IS DISTINCT FROM OLD.sales_order_id
                   OR NEW.branch_id IS DISTINCT FROM OLD.branch_id
                   OR NEW.crm_account_id IS DISTINCT FROM OLD.crm_account_id
                   OR NEW.invoice_date IS DISTINCT FROM OLD.invoice_date
                   OR NEW.due_date IS DISTINCT FROM OLD.due_date
                   OR NEW.currency IS DISTINCT FROM OLD.currency
                   OR NEW.supply_type IS DISTINCT FROM OLD.supply_type
                   OR NEW.price_mode IS DISTINCT FROM OLD.price_mode
                   OR NEW.taxable_subtotal IS DISTINCT FROM OLD.taxable_subtotal
                   OR NEW.discount_total IS DISTINCT FROM OLD.discount_total
                   OR NEW.cgst_total IS DISTINCT FROM OLD.cgst_total
                   OR NEW.sgst_total IS DISTINCT FROM OLD.sgst_total
                   OR NEW.igst_total IS DISTINCT FROM OLD.igst_total
                   OR NEW.tax_total IS DISTINCT FROM OLD.tax_total
                   OR NEW.round_off_amount IS DISTINCT FROM OLD.round_off_amount
                   OR NEW.grand_total IS DISTINCT FROM OLD.grand_total
                   OR NEW.supplier_gstin_snapshot IS DISTINCT FROM OLD.supplier_gstin_snapshot
                   OR NEW.customer_gstin_snapshot IS DISTINCT FROM OLD.customer_gstin_snapshot
                   OR NEW.issued_at IS DISTINCT FROM OLD.issued_at
                   OR NEW.issued_by_membership_id IS DISTINCT FROM OLD.issued_by_membership_id
                   OR NEW.deleted_at IS DISTINCT FROM OLD.deleted_at
                   OR (NEW.status <> 'void' AND NEW.status <> 'issued')
                   OR (NEW.status = 'void' AND NEW.reversal_journal_entry_id IS NULL)
                THEN
                    RAISE EXCEPTION 'Issued AR invoices are immutable except void/einvoice/payment'
                        USING ERRCODE = '42501';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_ar_invoices_immutable
            BEFORE UPDATE OR DELETE ON ar_invoices
            FOR EACH ROW EXECUTE FUNCTION prevent_ar_invoice_mutation();

        CREATE OR REPLACE FUNCTION prevent_ar_invoice_line_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            v_parent_ids UUID[] := ARRAY[]::UUID[];
            v_pid UUID;
            v_tid UUID;
            v_status TEXT;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                v_tid := NEW.tenant_id;
                v_parent_ids := ARRAY[NEW.invoice_id];
            ELSIF TG_OP = 'DELETE' THEN
                v_tid := OLD.tenant_id;
                v_parent_ids := ARRAY[OLD.invoice_id];
            ELSE
                IF OLD.tenant_id <> NEW.tenant_id THEN
                    RAISE EXCEPTION 'Cannot move AR invoice line across tenants'
                        USING ERRCODE = '42501';
                END IF;
                v_tid := NEW.tenant_id;
                IF OLD.invoice_id = NEW.invoice_id THEN
                    v_parent_ids := ARRAY[NEW.invoice_id];
                ELSIF OLD.invoice_id < NEW.invoice_id THEN
                    v_parent_ids := ARRAY[OLD.invoice_id, NEW.invoice_id];
                ELSE
                    v_parent_ids := ARRAY[NEW.invoice_id, OLD.invoice_id];
                END IF;
            END IF;

            FOREACH v_pid IN ARRAY v_parent_ids LOOP
                SELECT status INTO v_status FROM ar_invoices
                WHERE tenant_id = v_tid AND id = v_pid FOR UPDATE;
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Parent AR invoice % not found', v_pid
                        USING ERRCODE = '23503';
                END IF;
                IF v_status IN ('issued', 'void') THEN
                    RAISE EXCEPTION 'AR invoice lines immutable for issued/void invoice %', v_pid
                        USING ERRCODE = '42501';
                END IF;
            END LOOP;
            IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_ar_invoice_lines_immutable
            BEFORE INSERT OR UPDATE OR DELETE ON ar_invoice_lines
            FOR EACH ROW EXECUTE FUNCTION prevent_ar_invoice_line_mutation();

        CREATE OR REPLACE FUNCTION prevent_ar_cd_note_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF OLD.status IN ('issued', 'void') THEN
                    RAISE EXCEPTION 'Issued or voided AR notes cannot be deleted'
                        USING ERRCODE = '42501';
                END IF;
                RETURN OLD;
            END IF;
            IF OLD.status = 'void' THEN
                RAISE EXCEPTION 'Voided AR notes are permanently immutable'
                    USING ERRCODE = '42501';
            END IF;
            IF OLD.status = 'issued' THEN
                IF NEW.id IS DISTINCT FROM OLD.id
                   OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
                   OR NEW.note_number IS DISTINCT FROM OLD.note_number
                   OR NEW.note_type IS DISTINCT FROM OLD.note_type
                   OR NEW.original_invoice_id IS DISTINCT FROM OLD.original_invoice_id
                   OR NEW.journal_entry_id IS DISTINCT FROM OLD.journal_entry_id
                   OR NEW.note_date IS DISTINCT FROM OLD.note_date
                   OR NEW.currency IS DISTINCT FROM OLD.currency
                   OR NEW.taxable_subtotal IS DISTINCT FROM OLD.taxable_subtotal
                   OR NEW.cgst_total IS DISTINCT FROM OLD.cgst_total
                   OR NEW.sgst_total IS DISTINCT FROM OLD.sgst_total
                   OR NEW.igst_total IS DISTINCT FROM OLD.igst_total
                   OR NEW.tax_total IS DISTINCT FROM OLD.tax_total
                   OR NEW.round_off_amount IS DISTINCT FROM OLD.round_off_amount
                   OR NEW.grand_total IS DISTINCT FROM OLD.grand_total
                   OR NEW.deleted_at IS DISTINCT FROM OLD.deleted_at
                   OR NEW.status <> 'void'
                   OR NEW.reversal_journal_entry_id IS NULL
                THEN
                    RAISE EXCEPTION 'Issued AR notes are immutable except void'
                        USING ERRCODE = '42501';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_ar_cd_notes_immutable
            BEFORE UPDATE OR DELETE ON ar_credit_debit_notes
            FOR EACH ROW EXECUTE FUNCTION prevent_ar_cd_note_mutation();

        CREATE OR REPLACE FUNCTION prevent_ar_cd_note_line_mutation()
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
                    RAISE EXCEPTION 'Cannot move AR note line across tenants'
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
                SELECT status INTO v_status FROM ar_credit_debit_notes
                WHERE tenant_id = v_tid AND id = v_pid FOR UPDATE;
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Parent AR note % not found', v_pid
                        USING ERRCODE = '23503';
                END IF;
                IF v_status IN ('issued', 'void') THEN
                    RAISE EXCEPTION 'AR note lines immutable for issued/void note %', v_pid
                        USING ERRCODE = '42501';
                END IF;
            END LOOP;
            IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_ar_cd_note_lines_immutable
            BEFORE INSERT OR UPDATE OR DELETE ON ar_credit_debit_note_lines
            FOR EACH ROW EXECUTE FUNCTION prevent_ar_cd_note_line_mutation();
        """
    )


def downgrade() -> None:
    """Fail-closed downgrade using global DDL CHECK guards (never RLS-filtered counts)."""
    # 1. Fail-closed global emptiness guards FIRST (including widened sales_orders status — A2!)
    for tbl, cname in (
        ("ar_credit_debit_note_lines", "ck_ar_cd_nl_downgrade_empty"),
        ("ar_credit_debit_notes", "ck_ar_cd_n_downgrade_empty"),
        ("ar_invoice_lines", "ck_ar_il_downgrade_empty"),
        ("ar_invoices", "ck_ar_inv_downgrade_empty"),
        ("ar_number_sequences", "ck_ar_seq_downgrade_empty"),
        ("fin_tax_rates", "ck_fin_tax_downgrade_empty"),
    ):
        op.execute(f"ALTER TABLE {tbl} ADD CONSTRAINT {cname} CHECK (false);")

    # Guard widened sales_orders invoicing_status globally before narrowing CHECK (A2)
    op.execute(
        "ALTER TABLE sales_orders ADD CONSTRAINT ck_so_no_partially_invoiced_downgrade "
        "CHECK (invoicing_status <> 'partially_invoiced');"
    )
    op.execute(
        "ALTER TABLE sales_products ADD CONSTRAINT ck_sp_no_tax_rate_downgrade "
        "CHECK (default_tax_rate_id IS NULL);"
    )

    # 2. Drop triggers & functions
    op.execute(
        "DROP TRIGGER IF EXISTS trg_ar_cd_note_lines_immutable ON ar_credit_debit_note_lines;"
    )
    op.execute("DROP TRIGGER IF EXISTS trg_ar_cd_notes_immutable ON ar_credit_debit_notes;")
    op.execute("DROP TRIGGER IF EXISTS trg_ar_invoice_lines_immutable ON ar_invoice_lines;")
    op.execute("DROP TRIGGER IF EXISTS trg_ar_invoices_immutable ON ar_invoices;")
    op.execute("DROP FUNCTION IF EXISTS prevent_ar_cd_note_line_mutation();")
    op.execute("DROP FUNCTION IF EXISTS prevent_ar_cd_note_mutation();")
    op.execute("DROP FUNCTION IF EXISTS prevent_ar_invoice_line_mutation();")
    op.execute("DROP FUNCTION IF EXISTS prevent_ar_invoice_mutation();")

    # 3. Revert sales_orders widened checks & remove temporary downgrade guard
    op.drop_constraint("ck_so_no_partially_invoiced_downgrade", "sales_orders", type_="check")
    op.drop_constraint(
        "ck_sales_orders_invoicing_handoff_consistency", "sales_orders", type_="check"
    )
    op.create_check_constraint(
        "ck_sales_orders_invoicing_handoff_consistency",
        "sales_orders",
        "(invoicing_status IN ('handed_off', 'invoiced') "
        "AND status = 'confirmed' AND invoicing_handoff_at IS NOT NULL) "
        "OR (invoicing_status NOT IN ('handed_off', 'invoiced'))",
    )
    op.drop_constraint("ck_sales_orders_invoicing_status_valid", "sales_orders", type_="check")
    op.create_check_constraint(
        "ck_sales_orders_invoicing_status_valid",
        "sales_orders",
        "invoicing_status IN ('not_ready', 'ready_for_invoicing', 'handed_off', 'invoiced')",
    )

    # 4. Drop additive columns on sales_products, crm_accounts, branches, organization_settings
    op.drop_constraint("ck_sp_no_tax_rate_downgrade", "sales_products", type_="check")
    op.drop_constraint("fk_sales_products_tenant_tax_rate", "sales_products", type_="foreignkey")
    op.drop_constraint("hsn_sac_code_format", "sales_products", type_="check")
    op.drop_column("sales_products", "default_tax_rate_id")
    op.drop_column("sales_products", "hsn_sac_code")

    op.drop_constraint("tax_registration_type_valid", "crm_accounts", type_="check")
    op.drop_column("crm_accounts", "state_code")
    op.drop_column("crm_accounts", "country_code")
    op.drop_column("crm_accounts", "tax_registration_type")
    op.drop_column("crm_accounts", "tax_id")

    op.drop_column("branches", "billing_address")
    op.drop_column("branches", "state_code")
    op.drop_column("branches", "gstin")

    for cname in (
        "org_settings_default_inv_prefix_format",
        "org_settings_invoice_rounding_mode_valid",
        "org_settings_einvoice_applicability_valid",
        "org_settings_gst_state_format",
        "org_settings_gstin_len",
    ):
        op.drop_constraint(cname, "organization_settings", type_="check")
    for col, fk_name in reversed(_ORG_ACCT_FKS):
        op.drop_constraint(fk_name, "organization_settings", type_="foreignkey")
        op.drop_column("organization_settings", col)
    for col in reversed(_ORG_NEW_COLS[:-6]):
        op.drop_column("organization_settings", col)

    # 5. Drop policies & tables in reverse FK dependency order
    for tbl in (
        "ar_credit_debit_note_lines",
        "ar_credit_debit_notes",
        "ar_invoice_lines",
        "ar_invoices",
        "ar_number_sequences",
        "fin_tax_rates",
    ):
        op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")
        op.drop_table(tbl)
