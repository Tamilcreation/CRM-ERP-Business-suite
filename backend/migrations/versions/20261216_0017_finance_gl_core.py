"""Create Sub-Phase 3C Core Finance & General Ledger tables, FORCE RLS, and triggers.

Revision ID: 20261216_0017
Revises: 20261215_0016
Create Date: 2026-12-20 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261216_0017"
down_revision: str | Sequence[str] | None = "20261215_0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FIN_ALL_TABLES: tuple[str, ...] = (
    "fin_number_sequences",
    "fin_accounts",
    "fin_fiscal_years",
    "fin_fiscal_periods",
    "fin_journal_entries",
    "fin_journal_lines",
)

_ORG_NEW_COLS: tuple[str, ...] = (
    "gl_functional_currency",
    "gl_initialized_at",
    "gl_posting_enabled",
    "allow_self_posting_journal",
    "fiscal_year_start_month",
    "accounting_basis",
)


def upgrade() -> None:
    """Create 3C Finance GL schema, settings columns, FORCE RLS, and integrity triggers."""
    conn = op.get_bind()

    # Preflight: ensure columns and tables do not already exist
    for col in _ORG_NEW_COLS:
        exists = conn.execute(
            sa.text(
                "SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'organization_settings' "
                "AND column_name = :col"
            ),
            {"col": col},
        ).first()
        if exists is not None:
            raise RuntimeError(f"Preflight failed: organization_settings.{col} already exists.")

    for tbl in _FIN_ALL_TABLES:
        exists = conn.execute(
            sa.text(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name = :tbl"
            ),
            {"tbl": tbl},
        ).first()
        if exists is not None:
            raise RuntimeError(f"Preflight failed: table {tbl} already exists.")

    # 1. Extend organization_settings with Finance GL policy fields
    op.add_column(
        "organization_settings",
        sa.Column("gl_functional_currency", sa.String(length=3), nullable=True),
    )
    op.add_column(
        "organization_settings",
        sa.Column("gl_initialized_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "organization_settings",
        sa.Column(
            "gl_posting_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "organization_settings",
        sa.Column(
            "allow_self_posting_journal",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "organization_settings",
        sa.Column(
            "fiscal_year_start_month",
            sa.SmallInteger(),
            nullable=False,
            server_default="1",
        ),
    )
    op.add_column(
        "organization_settings",
        sa.Column(
            "accounting_basis",
            sa.String(length=16),
            nullable=False,
            server_default="accrual",
        ),
    )
    op.create_check_constraint(
        "gl_functional_currency_iso",
        "organization_settings",
        "gl_functional_currency IS NULL OR "
        "(length(gl_functional_currency) = 3 "
        "AND gl_functional_currency = upper(gl_functional_currency))",
    )
    op.create_check_constraint(
        "fiscal_year_start_month_range",
        "organization_settings",
        "fiscal_year_start_month >= 1 AND fiscal_year_start_month <= 12",
    )
    op.create_check_constraint(
        "accounting_basis_accrual_only",
        "organization_settings",
        "accounting_basis = 'accrual'",
    )

    # 2. fin_number_sequences
    op.create_table(
        "fin_number_sequences",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("doc_type", sa.String(length=24), nullable=False),
        sa.Column("prefix", sa.String(length=16), nullable=False),
        sa.Column("seq_year", sa.Integer(), nullable=False),
        sa.Column("last_number", sa.BigInteger(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_fin_number_sequences"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name="fk_fin_number_sequences_tenant_id_organizations",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "doc_type",
            "seq_year",
            name="uq_fin_number_sequences_tenant_type_year",
        ),
        sa.CheckConstraint("doc_type IN ('journal_entry')", name="ck_fin_number_sequences_doc_type_valid"),
        sa.CheckConstraint("seq_year >= 2020 AND seq_year <= 9999", name="ck_fin_number_sequences_seq_year_range"),
        sa.CheckConstraint("last_number >= 1", name="ck_fin_number_sequences_last_number_positive"),
    )
    op.create_index("ix_fin_number_sequences_tenant_id", "fin_number_sequences", ["tenant_id"])

    # 3. fin_accounts
    op.create_table(
        "fin_accounts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("parent_account_id", sa.Uuid(), nullable=True),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("account_type", sa.String(length=24), nullable=False),
        sa.Column("account_subtype", sa.String(length=40), nullable=True),
        sa.Column("normal_balance", sa.String(length=8), nullable=False),
        sa.Column("is_contra", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_group", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("description", sa.String(length=500), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name="pk_fin_accounts"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_fin_accounts_tenant_id_id"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name="fk_fin_accounts_tenant_id_organizations",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "parent_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_fin_accounts_tenant_parent",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "account_type IN ('asset', 'liability', 'equity', 'revenue', 'expense')",
            name="ck_fin_accounts_account_type_valid",
        ),
        sa.CheckConstraint(
            "normal_balance IN ('debit', 'credit')",
            name="ck_fin_accounts_normal_balance_valid",
        ),
        sa.CheckConstraint(
            "((is_contra = false) AND ("
            "(account_type IN ('asset', 'expense') AND normal_balance = 'debit') "
            "OR (account_type IN ('liability', 'equity', 'revenue') AND normal_balance = 'credit')"
            ")) OR "
            "((is_contra = true) AND ("
            "(account_type IN ('asset', 'expense') AND normal_balance = 'credit') "
            "OR (account_type IN ('liability', 'equity', 'revenue') AND normal_balance = 'debit')"
            "))",
            name="ck_fin_accounts_normal_balance_consistent",
        ),
        sa.CheckConstraint(
            "parent_account_id IS NULL OR parent_account_id <> id",
            name="ck_fin_accounts_no_self_parent",
        ),
        sa.CheckConstraint(
            "currency IS NULL OR (length(currency) = 3 AND currency = upper(currency))",
            name="ck_fin_accounts_currency_iso",
        ),
        sa.CheckConstraint("version >= 1", name="ck_fin_accounts_version_positive"),
    )
    op.create_index("ix_fin_accounts_tenant_id", "fin_accounts", ["tenant_id"])
    op.create_index(
        "uq_fin_accounts_tenant_lower_code",
        "fin_accounts",
        ["tenant_id", sa.text("lower(code)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_fin_accounts_tenant_type_active_code",
        "fin_accounts",
        ["tenant_id", "account_type", "is_active", "code"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_fin_accounts_tenant_parent",
        "fin_accounts",
        ["tenant_id", "parent_account_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 4. fin_fiscal_years
    op.create_table(
        "fin_fiscal_years",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="open"),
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
        sa.PrimaryKeyConstraint("id", name="pk_fin_fiscal_years"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_fin_fiscal_years_tenant_id_id"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name="fk_fin_fiscal_years_tenant_id_organizations",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("end_date >= start_date", name="ck_fin_fiscal_years_date_range_valid"),
        sa.CheckConstraint("status IN ('open', 'closed')", name="ck_fin_fiscal_years_status_valid"),
        sa.CheckConstraint("version >= 1", name="ck_fin_fiscal_years_version_positive"),
    )
    op.create_index("ix_fin_fiscal_years_tenant_id", "fin_fiscal_years", ["tenant_id"])
    op.create_index(
        "uq_fin_fiscal_years_tenant_lower_code",
        "fin_fiscal_years",
        ["tenant_id", sa.text("lower(code)")],
        unique=True,
    )
    op.create_index(
        "ix_fin_fiscal_years_tenant_dates",
        "fin_fiscal_years",
        ["tenant_id", "start_date", "end_date"],
    )

    # 5. fin_fiscal_periods
    op.create_table(
        "fin_fiscal_periods",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("fiscal_year_id", sa.Uuid(), nullable=False),
        sa.Column("period_number", sa.SmallInteger(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="open"),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_by_membership_id", sa.Uuid(), nullable=True),
        sa.Column("reopened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reopen_reason", sa.String(length=255), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name="pk_fin_fiscal_periods"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_fin_fiscal_periods_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "fiscal_year_id",
            "period_number",
            name="uq_fin_fiscal_periods_tenant_fy_number",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name="fk_fin_fiscal_periods_tenant_id_organizations",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "fiscal_year_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            name="fk_fin_fiscal_periods_tenant_fy",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "closed_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_fin_fiscal_periods_tenant_closed_by",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "period_number >= 1 AND period_number <= 12",
            name="ck_fin_fiscal_periods_period_number_range",
        ),
        sa.CheckConstraint("end_date >= start_date", name="ck_fin_fiscal_periods_date_range_valid"),
        sa.CheckConstraint(
            "status IN ('open', 'soft_closed', 'hard_closed')",
            name="ck_fin_fiscal_periods_status_valid",
        ),
        sa.CheckConstraint(
            "(status IN ('soft_closed', 'hard_closed') AND closed_at IS NOT NULL) "
            "OR status = 'open'",
            name="ck_fin_fiscal_periods_closed_fields_consistent",
        ),
        sa.CheckConstraint("version >= 1", name="ck_fin_fiscal_periods_version_positive"),
    )
    op.create_index("ix_fin_fiscal_periods_tenant_id", "fin_fiscal_periods", ["tenant_id"])
    op.create_index(
        "uq_fin_fiscal_periods_tenant_lower_code",
        "fin_fiscal_periods",
        ["tenant_id", sa.text("lower(code)")],
        unique=True,
    )
    op.create_index(
        "ix_fin_fiscal_periods_tenant_dates_status",
        "fin_fiscal_periods",
        ["tenant_id", "start_date", "end_date", "status"],
    )

    # 6. fin_journal_entries
    op.create_table(
        "fin_journal_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("entry_number", sa.String(length=32), nullable=False),
        sa.Column("fiscal_period_id", sa.Uuid(), nullable=False),
        sa.Column("posting_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="draft"),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column(
            "total_debit",
            sa.Numeric(precision=18, scale=2),
            nullable=False,
            server_default="0.00",
        ),
        sa.Column(
            "total_credit",
            sa.Numeric(precision=18, scale=2),
            nullable=False,
            server_default="0.00",
        ),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("reference", sa.String(length=100), nullable=True),
        sa.Column("source_module", sa.String(length=32), nullable=False, server_default="manual"),
        sa.Column("source_type", sa.String(length=48), nullable=True),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("source_event", sa.String(length=48), nullable=True),
        sa.Column("creator_membership_id", sa.Uuid(), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("posted_by_membership_id", sa.Uuid(), nullable=True),
        sa.Column("reverses_entry_id", sa.Uuid(), nullable=True),
        sa.Column("reversed_by_entry_id", sa.Uuid(), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name="pk_fin_journal_entries"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_fin_journal_entries_tenant_id_id"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name="fk_fin_journal_entries_tenant_id_organizations",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "fiscal_period_id"],
            ["fin_fiscal_periods.tenant_id", "fin_fiscal_periods.id"],
            name="fk_fin_journal_entries_tenant_period",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "creator_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_fin_journal_entries_tenant_creator",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "posted_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_fin_journal_entries_tenant_posted_by",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "reverses_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_fin_journal_entries_tenant_reverses",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "reversed_by_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_fin_journal_entries_tenant_reversed_by",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'posted', 'reversed')",
            name="ck_fin_journal_entries_status_valid",
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_fin_journal_entries_currency_iso",
        ),
        sa.CheckConstraint(
            "total_debit >= 0 AND total_debit <= 999999999999999.99",
            name="ck_fin_journal_entries_total_debit_range",
        ),
        sa.CheckConstraint(
            "total_credit >= 0 AND total_credit <= 999999999999999.99",
            name="ck_fin_journal_entries_total_credit_range",
        ),
        sa.CheckConstraint(
            "source_module IN ("
            "'manual', 'opening_balance', 'sales', 'inventory', "
            "'procurement', 'ar', 'ap', 'payments')",
            name="ck_fin_journal_entries_source_module_valid",
        ),
        sa.CheckConstraint(
            "(source_module IN ('manual', 'opening_balance') AND source_id IS NULL) OR "
            "(source_module IN ('sales', 'inventory', 'procurement', 'ar', 'ap', 'payments') "
            "AND source_type IS NOT NULL AND source_id IS NOT NULL AND source_event IS NOT NULL)",
            name="ck_fin_journal_entries_source_identity_consistent",
        ),
        sa.CheckConstraint(
            "status NOT IN ('posted', 'reversed') OR "
            "(total_debit = total_credit AND total_debit > 0 "
            "AND posted_at IS NOT NULL AND posted_by_membership_id IS NOT NULL "
            "AND deleted_at IS NULL)",
            name="ck_fin_journal_entries_posted_invariants",
        ),
        sa.CheckConstraint(
            "status <> 'reversed' OR reversed_by_entry_id IS NOT NULL",
            name="ck_fin_journal_entries_reversed_link_required",
        ),
        sa.CheckConstraint(
            "reverses_entry_id IS NULL OR reverses_entry_id <> id",
            name="ck_fin_journal_entries_no_self_reversal",
        ),
        sa.CheckConstraint(
            "notes IS NULL OR length(notes) <= 10000",
            name="ck_fin_journal_entries_notes_len",
        ),
        sa.CheckConstraint("version >= 1", name="ck_fin_journal_entries_version_positive"),
    )
    op.create_index("ix_fin_journal_entries_tenant_id", "fin_journal_entries", ["tenant_id"])
    op.create_index(
        "uq_fin_journal_entries_tenant_number",
        "fin_journal_entries",
        ["tenant_id", "entry_number"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "uq_fin_journal_entries_source_posting",
        "fin_journal_entries",
        ["tenant_id", "source_module", "source_type", "source_id", "source_event"],
        unique=True,
        postgresql_where=sa.text(
            "source_id IS NOT NULL AND status <> 'draft' "
            "AND reverses_entry_id IS NULL AND deleted_at IS NULL"
        ),
    )
    op.create_index(
        "uq_fin_journal_entries_single_reversal",
        "fin_journal_entries",
        ["tenant_id", "reverses_entry_id"],
        unique=True,
        postgresql_where=sa.text("reverses_entry_id IS NOT NULL"),
    )
    op.create_index(
        "ix_fin_journal_entries_tenant_report",
        "fin_journal_entries",
        ["tenant_id", "status", "currency", "posting_date"],
    )
    op.create_index(
        "ix_fin_journal_entries_tenant_period_status",
        "fin_journal_entries",
        ["tenant_id", "fiscal_period_id", "status"],
    )

    # 7. fin_journal_lines
    op.create_table(
        "fin_journal_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("journal_entry_id", sa.Uuid(), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("branch_id", sa.Uuid(), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column(
            "debit_amount",
            sa.Numeric(precision=18, scale=2),
            nullable=False,
            server_default="0.00",
        ),
        sa.Column(
            "credit_amount",
            sa.Numeric(precision=18, scale=2),
            nullable=False,
            server_default="0.00",
        ),
        sa.Column("memo", sa.String(length=255), nullable=True),
        sa.Column("partner_type", sa.String(length=24), nullable=True),
        sa.Column("partner_id", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_fin_journal_lines"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_fin_journal_lines_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "journal_entry_id",
            "line_number",
            name="uq_fin_journal_lines_tenant_entry_line",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name="fk_fin_journal_lines_tenant_id_organizations",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_fin_journal_lines_tenant_entry",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_fin_journal_lines_tenant_account",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "branch_id"],
            ["branches.tenant_id", "branches.id"],
            name="fk_fin_journal_lines_tenant_branch",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "line_number >= 1 AND line_number <= 200",
            name="ck_fin_journal_lines_line_number_range",
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_fin_journal_lines_currency_iso",
        ),
        sa.CheckConstraint(
            "debit_amount >= 0 AND debit_amount <= 9999999999999.99",
            name="ck_fin_journal_lines_debit_amount_range",
        ),
        sa.CheckConstraint(
            "credit_amount >= 0 AND credit_amount <= 9999999999999.99",
            name="ck_fin_journal_lines_credit_amount_range",
        ),
        sa.CheckConstraint(
            "(debit_amount > 0 AND credit_amount = 0) OR (credit_amount > 0 AND debit_amount = 0)",
            name="ck_fin_journal_lines_exactly_one_side_positive",
        ),
        sa.CheckConstraint(
            "partner_type IS NULL OR partner_type IN ('crm_account', 'supplier')",
            name="ck_fin_journal_lines_partner_type_valid",
        ),
        sa.CheckConstraint(
            "(partner_type IS NULL AND partner_id IS NULL) "
            "OR (partner_type IS NOT NULL AND partner_id IS NOT NULL)",
            name="ck_fin_journal_lines_partner_pair_consistent",
        ),
    )
    op.create_index("ix_fin_journal_lines_tenant_id", "fin_journal_lines", ["tenant_id"])
    op.create_index(
        "ix_fin_journal_lines_tenant_account_entry",
        "fin_journal_lines",
        ["tenant_id", "account_id", "journal_entry_id"],
    )
    op.create_index(
        "ix_fin_journal_lines_tenant_partner",
        "fin_journal_lines",
        ["tenant_id", "partner_type", "partner_id"],
        postgresql_where=sa.text("partner_id IS NOT NULL"),
    )

    # 8. FORCE ROW LEVEL SECURITY + least-privilege grants (REVOKE TRUNCATE)
    for tbl in _FIN_ALL_TABLES:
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

    # 9. Immutability trigger on fin_journal_entries
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_fin_journal_entry_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF OLD.status IN ('posted', 'reversed') THEN
                    RAISE EXCEPTION 'Posted or reversed journal entries cannot be deleted'
                        USING ERRCODE = '42501';
                END IF;
                RETURN OLD;
            END IF;

            IF OLD.status = 'reversed' THEN
                RAISE EXCEPTION 'Reversed journal entries are permanently immutable'
                    USING ERRCODE = '42501';
            END IF;

            IF OLD.status = 'posted' THEN
                IF NEW.status <> 'reversed'
                   OR NEW.reversed_by_entry_id IS NULL
                   OR NEW.version <> OLD.version + 1
                   OR NEW.id IS DISTINCT FROM OLD.id
                   OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
                   OR NEW.entry_number IS DISTINCT FROM OLD.entry_number
                   OR NEW.fiscal_period_id IS DISTINCT FROM OLD.fiscal_period_id
                   OR NEW.posting_date IS DISTINCT FROM OLD.posting_date
                   OR NEW.currency IS DISTINCT FROM OLD.currency
                   OR NEW.total_debit IS DISTINCT FROM OLD.total_debit
                   OR NEW.total_credit IS DISTINCT FROM OLD.total_credit
                   OR NEW.description IS DISTINCT FROM OLD.description
                   OR NEW.reference IS DISTINCT FROM OLD.reference
                   OR NEW.source_module IS DISTINCT FROM OLD.source_module
                   OR NEW.source_type IS DISTINCT FROM OLD.source_type
                   OR NEW.source_id IS DISTINCT FROM OLD.source_id
                   OR NEW.source_event IS DISTINCT FROM OLD.source_event
                   OR NEW.creator_membership_id IS DISTINCT FROM OLD.creator_membership_id
                   OR NEW.posted_at IS DISTINCT FROM OLD.posted_at
                   OR NEW.posted_by_membership_id IS DISTINCT FROM OLD.posted_by_membership_id
                   OR NEW.reverses_entry_id IS DISTINCT FROM OLD.reverses_entry_id
                   OR NEW.closed_period_override_reason
                        IS DISTINCT FROM OLD.closed_period_override_reason
                   OR NEW.notes IS DISTINCT FROM OLD.notes
                   OR NEW.created_at IS DISTINCT FROM OLD.created_at
                   OR NEW.created_by IS DISTINCT FROM OLD.created_by
                   OR NEW.deleted_at IS DISTINCT FROM OLD.deleted_at
                THEN
                    RAISE EXCEPTION 'Posted journal entries are immutable except reversal link'
                        USING ERRCODE = '42501';
                END IF;
            END IF;

            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_fin_journal_entries_immutable
            BEFORE UPDATE OR DELETE ON fin_journal_entries
            FOR EACH ROW
            EXECUTE FUNCTION prevent_fin_journal_entry_mutation();
        """
    )

    # 10. Parent-locking immutability trigger on fin_journal_lines (locks BOTH OLD and NEW parents)
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_fin_journal_line_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            v_parent_ids UUID[] := ARRAY[]::UUID[];
            v_pid UUID;
            v_tid UUID;
            v_status TEXT;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                v_tid := NEW.tenant_id;
                v_parent_ids := ARRAY[NEW.journal_entry_id];
            ELSIF TG_OP = 'DELETE' THEN
                v_tid := OLD.tenant_id;
                v_parent_ids := ARRAY[OLD.journal_entry_id];
            ELSE
                IF OLD.tenant_id <> NEW.tenant_id THEN
                    RAISE EXCEPTION 'Cannot move journal line across tenants'
                        USING ERRCODE = '42501';
                END IF;
                v_tid := NEW.tenant_id;
                IF OLD.journal_entry_id = NEW.journal_entry_id THEN
                    v_parent_ids := ARRAY[NEW.journal_entry_id];
                ELSIF OLD.journal_entry_id < NEW.journal_entry_id THEN
                    v_parent_ids := ARRAY[OLD.journal_entry_id, NEW.journal_entry_id];
                ELSE
                    v_parent_ids := ARRAY[NEW.journal_entry_id, OLD.journal_entry_id];
                END IF;
            END IF;

            FOREACH v_pid IN ARRAY v_parent_ids LOOP
                SELECT status INTO v_status
                FROM fin_journal_entries
                WHERE tenant_id = v_tid AND id = v_pid
                FOR UPDATE;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Parent journal entry % not found for line mutation', v_pid
                        USING ERRCODE = '23503';
                END IF;

                IF v_status IN ('posted', 'reversed') THEN
                    RAISE EXCEPTION 'Journal lines cannot be modified for posted/reversed entry %',
                        v_pid
                        USING ERRCODE = '42501';
                END IF;
            END LOOP;

            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            END IF;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_fin_journal_lines_immutable
            BEFORE INSERT OR UPDATE OR DELETE ON fin_journal_lines
            FOR EACH ROW
            EXECUTE FUNCTION prevent_fin_journal_line_mutation();
        """
    )

    # 11. Deferred commit-time verification of balance, currency, leaf account, period & reversal
    op.execute(
        """
        CREATE OR REPLACE FUNCTION verify_fin_journal_entry_state(
            p_tenant_id UUID,
            p_entry_id UUID
        )
        RETURNS void
        LANGUAGE plpgsql
        AS $$
        DECLARE
            v_entry fin_journal_entries%ROWTYPE;
            v_period fin_fiscal_periods%ROWTYPE;
            v_line_count INTEGER;
            v_sum_debit NUMERIC(28, 2);
            v_sum_credit NUMERIC(28, 2);
            v_bad_line INTEGER;
            v_other fin_journal_entries%ROWTYPE;
            v_diff_count INTEGER;
        BEGIN
            SELECT * INTO v_entry
            FROM fin_journal_entries
            WHERE tenant_id = p_tenant_id AND id = p_entry_id;

            IF NOT FOUND THEN
                RETURN;
            END IF;

            IF v_entry.status NOT IN ('posted', 'reversed') THEN
                RETURN;
            END IF;

            SELECT COUNT(*), COALESCE(SUM(debit_amount), 0), COALESCE(SUM(credit_amount), 0)
            INTO v_line_count, v_sum_debit, v_sum_credit
            FROM fin_journal_lines
            WHERE tenant_id = p_tenant_id AND journal_entry_id = p_entry_id;

            IF v_line_count < 2 THEN
                RAISE EXCEPTION 'Posted journal entry % requires at least 2 lines', p_entry_id
                    USING ERRCODE = '23514';
            END IF;

            IF v_sum_debit > 999999999999999.99 OR v_sum_credit > 999999999999999.99 THEN
                RAISE EXCEPTION 'Journal entry % total exceeds NUMERIC(18,2) bound', p_entry_id
                    USING ERRCODE = '23514';
            END IF;

            IF v_sum_debit <= 0
               OR v_sum_debit <> v_sum_credit
               OR v_sum_debit <> v_entry.total_debit
               OR v_sum_credit <> v_entry.total_credit
            THEN
                RAISE EXCEPTION 'Journal entry % is unbalanced (debit=%, credit=%, header=%/%)',
                    p_entry_id, v_sum_debit, v_sum_credit,
                    v_entry.total_debit, v_entry.total_credit
                    USING ERRCODE = '23514';
            END IF;

            SELECT 1 INTO v_bad_line
            FROM fin_journal_lines l
            JOIN fin_accounts a
              ON a.tenant_id = l.tenant_id AND a.id = l.account_id
            WHERE l.tenant_id = p_tenant_id
              AND l.journal_entry_id = p_entry_id
              AND (
                  l.currency <> v_entry.currency
                  OR a.deleted_at IS NOT NULL
                  OR a.is_group = true
                  OR (a.currency IS NOT NULL AND a.currency <> v_entry.currency)
              )
            LIMIT 1;

            IF FOUND THEN
                RAISE EXCEPTION 'Journal entry % has invalid currency or non-leaf account line',
                    p_entry_id
                    USING ERRCODE = '23514';
            END IF;

            SELECT * INTO v_period
            FROM fin_fiscal_periods
            WHERE tenant_id = p_tenant_id AND id = v_entry.fiscal_period_id;

            IF NOT FOUND
               OR v_entry.posting_date < v_period.start_date
               OR v_entry.posting_date > v_period.end_date
            THEN
                RAISE EXCEPTION 'Journal entry % posting_date outside fiscal period bounds',
                    p_entry_id
                    USING ERRCODE = '23514';
            END IF;

            IF v_entry.status = 'reversed' THEN
                SELECT * INTO v_other
                FROM fin_journal_entries
                WHERE tenant_id = p_tenant_id AND id = v_entry.reversed_by_entry_id;

                IF NOT FOUND
                   OR v_other.status <> 'posted'
                   OR v_other.reverses_entry_id IS DISTINCT FROM v_entry.id
                THEN
                    RAISE EXCEPTION 'Journal entry % reversed_by link is not reciprocal', p_entry_id
                        USING ERRCODE = '23514';
                END IF;
            END IF;

            IF v_entry.reverses_entry_id IS NOT NULL THEN
                SELECT * INTO v_other
                FROM fin_journal_entries
                WHERE tenant_id = p_tenant_id AND id = v_entry.reverses_entry_id;

                IF NOT FOUND
                   OR v_other.status <> 'reversed'
                   OR v_other.reversed_by_entry_id IS DISTINCT FROM v_entry.id
                THEN
                    RAISE EXCEPTION 'Reversal entry % lacks reciprocal reversed target', p_entry_id
                        USING ERRCODE = '23514';
                END IF;

                SELECT COUNT(*) INTO v_diff_count FROM (
                    (
                        SELECT account_id, branch_id, currency,
                               debit_amount, credit_amount, partner_type, partner_id
                        FROM fin_journal_lines
                        WHERE tenant_id = p_tenant_id AND journal_entry_id = v_entry.id
                        EXCEPT ALL
                        SELECT account_id, branch_id, currency,
                               credit_amount, debit_amount, partner_type, partner_id
                        FROM fin_journal_lines
                        WHERE tenant_id = p_tenant_id AND journal_entry_id = v_other.id
                    )
                    UNION ALL
                    (
                        SELECT account_id, branch_id, currency,
                               credit_amount, debit_amount, partner_type, partner_id
                        FROM fin_journal_lines
                        WHERE tenant_id = p_tenant_id AND journal_entry_id = v_other.id
                        EXCEPT ALL
                        SELECT account_id, branch_id, currency,
                               debit_amount, credit_amount, partner_type, partner_id
                        FROM fin_journal_lines
                        WHERE tenant_id = p_tenant_id AND journal_entry_id = v_entry.id
                    )
                ) diff;

                IF v_diff_count <> 0 THEN
                    RAISE EXCEPTION 'Reversal entry % lines do not exactly swap original entry %',
                        p_entry_id, v_other.id
                        USING ERRCODE = '23514';
                END IF;
            END IF;
        END;
        $$;

        CREATE OR REPLACE FUNCTION trg_verify_fin_je_deferred()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            PERFORM verify_fin_journal_entry_state(NEW.tenant_id, NEW.id);
            RETURN NULL;
        END;
        $$;

        CREATE OR REPLACE FUNCTION trg_verify_fin_jl_deferred()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                PERFORM verify_fin_journal_entry_state(OLD.tenant_id, OLD.journal_entry_id);
            ELSIF TG_OP = 'UPDATE' AND OLD.journal_entry_id <> NEW.journal_entry_id THEN
                PERFORM verify_fin_journal_entry_state(OLD.tenant_id, OLD.journal_entry_id);
                PERFORM verify_fin_journal_entry_state(NEW.tenant_id, NEW.journal_entry_id);
            ELSE
                PERFORM verify_fin_journal_entry_state(NEW.tenant_id, NEW.journal_entry_id);
            END IF;
            RETURN NULL;
        END;
        $$;

        CREATE CONSTRAINT TRIGGER trg_fin_journal_entries_balanced_deferred
            AFTER INSERT OR UPDATE ON fin_journal_entries
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW
            EXECUTE FUNCTION trg_verify_fin_je_deferred();

        CREATE CONSTRAINT TRIGGER trg_fin_journal_lines_balanced_deferred
            AFTER INSERT OR UPDATE OR DELETE ON fin_journal_lines
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW
            EXECUTE FUNCTION trg_verify_fin_jl_deferred();
        """
    )


def downgrade() -> None:
    """Fail-closed downgrade using global DDL CHECK(false) guards (never RLS-filtered counts).

    If ANY row exists in ANY tenant (even invisible to db_migrator under FORCE RLS),
    PostgreSQL's DDL validator fails atomically with CheckViolation before dropping any object.
    """
    # 1. Global fail-closed emptiness guards FIRST (bypasses RLS natively inside DDL)
    for tbl, cname in (
        ("fin_journal_lines", "ck_fin_jl_downgrade_empty"),
        ("fin_journal_entries", "ck_fin_je_downgrade_empty"),
        ("fin_fiscal_periods", "ck_fin_fp_downgrade_empty"),
        ("fin_fiscal_years", "ck_fin_fy_downgrade_empty"),
        ("fin_accounts", "ck_fin_acct_downgrade_empty"),
        ("fin_number_sequences", "ck_fin_seq_downgrade_empty"),
    ):
        op.execute(f"ALTER TABLE {tbl} ADD CONSTRAINT {cname} CHECK (false);")

    # 2. Drop triggers & functions
    op.execute(
        "DROP TRIGGER IF EXISTS trg_fin_journal_lines_balanced_deferred ON fin_journal_lines;"
    )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_fin_journal_entries_balanced_deferred ON fin_journal_entries;"
    )
    op.execute("DROP TRIGGER IF EXISTS trg_fin_journal_lines_immutable ON fin_journal_lines;")
    op.execute("DROP TRIGGER IF EXISTS trg_fin_journal_entries_immutable ON fin_journal_entries;")
    op.execute("DROP FUNCTION IF EXISTS trg_verify_fin_jl_deferred();")
    op.execute("DROP FUNCTION IF EXISTS trg_verify_fin_je_deferred();")
    op.execute("DROP FUNCTION IF EXISTS verify_fin_journal_entry_state(UUID, UUID);")
    op.execute("DROP FUNCTION IF EXISTS prevent_fin_journal_line_mutation();")
    op.execute("DROP FUNCTION IF EXISTS prevent_fin_journal_entry_mutation();")

    # 3. Drop policies and tables in reverse FK dependency order
    for tbl in (
        "fin_journal_lines",
        "fin_journal_entries",
        "fin_fiscal_periods",
        "fin_fiscal_years",
        "fin_accounts",
        "fin_number_sequences",
    ):
        op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")
        op.drop_table(tbl)

    # 4. Drop organization_settings Finance extensions
    op.drop_constraint(
        "accounting_basis_accrual_only", "organization_settings", type_="check"
    )
    op.drop_constraint(
        "fiscal_year_start_month_range", "organization_settings", type_="check"
    )
    op.drop_constraint(
        "gl_functional_currency_iso", "organization_settings", type_="check"
    )
    for col in reversed(_ORG_NEW_COLS):
        op.drop_column("organization_settings", col)
