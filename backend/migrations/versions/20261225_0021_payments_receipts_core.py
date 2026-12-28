"""Create Phase 3D-3a Payments, Customer Receipts, Advances & Allocation schema.

Revision ID: 20261225_0021
Revises: 20261222_0020
Create Date: 2026-12-25

Additive only:
- `organization_settings`: `receipts_enabled` (default false), `receipts_activated_at`,
  `receipts_default_advance_account_id`, `receipts_allow_self_post` (default false).
- Shared tenant-scoped tables with FORCE RLS, composite FKs, permanent bank-movement
  uniqueness across directions, append-only immutability triggers, exact full-undo
  allocation guard trigger, and fail-closed downgrade guards.
- Leaves migrations 0001-0020, existing RLS policies, and `ar_invoices` untouched.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261225_0021"
down_revision: str | None = "20261222_0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _enable_force_rls(table_name: str, *, grants: str) -> None:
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
    op.execute(f"GRANT {grants} ON TABLE {table_name} TO app_runtime;")


def upgrade() -> None:
    # 1. Additive organization_settings columns for independent receipt activation gate
    op.add_column(
        "organization_settings",
        sa.Column(
            "receipts_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "organization_settings",
        sa.Column("receipts_activated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "organization_settings",
        sa.Column("receipts_default_advance_account_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column(
        "organization_settings",
        sa.Column(
            "receipts_allow_self_post",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.create_foreign_key(
        "fk_org_settings_tenant_rcpt_adv_acct",
        "organization_settings",
        "fin_accounts",
        ["tenant_id", "receipts_default_advance_account_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )

    # 2. fin_payment_number_sequences
    op.create_table(
        "fin_payment_number_sequences",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("direction", sa.String(24), nullable=False),
        sa.Column("fy_code", sa.String(16), nullable=False),
        sa.Column("last_number", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.UniqueConstraint(
            "tenant_id", "direction", "fy_code", name="uq_fin_payment_seq_tenant_dir_fy"
        ),
        sa.CheckConstraint(
            "direction IN ('receipt', 'supplier_payment')", name="fin_payment_seq_dir_valid"
        ),
        sa.CheckConstraint("last_number >= 1", name="fin_payment_seq_last_pos"),
        sa.ForeignKeyConstraint(["tenant_id"], ["organizations.id"], ondelete="RESTRICT"),
    )
    _enable_force_rls("fin_payment_number_sequences", grants="SELECT, INSERT, UPDATE")

    # 3. fin_payment_accounts
    op.create_table(
        "fin_payment_accounts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("gl_account_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("account_kind", sa.String(16), nullable=False),
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("masked_label", sa.String(64), nullable=True),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column(
            "method_allowlist",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_by_membership_id", sa.Uuid(as_uuid=True), nullable=False),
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
        sa.UniqueConstraint("tenant_id", "id", name="uq_fin_payment_accounts_tenant_id"),
        sa.UniqueConstraint("tenant_id", "gl_account_id", name="uq_fin_payment_accounts_tenant_gl"),
        sa.ForeignKeyConstraint(["tenant_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "gl_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            ondelete="RESTRICT",
            name="fk_fin_payment_accounts_tenant_gl",
        ),
        sa.CheckConstraint("account_kind IN ('cash', 'bank')", name="fin_pay_acct_kind_valid"),
        sa.CheckConstraint("version >= 1", name="fin_pay_acct_version_pos"),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="fin_pay_acct_eff_range",
        ),
    )
    op.create_index(
        "ix_fin_payment_accounts_tenant_active",
        "fin_payment_accounts",
        ["tenant_id", "is_active"],
    )
    _enable_force_rls("fin_payment_accounts", grants="SELECT, INSERT, UPDATE")

    # 4. fin_bank_movements (permanent cross-direction physical movement claim)
    op.create_table(
        "fin_bank_movements",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("physical_bank_account_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("canonical_transaction_id", sa.String(120), nullable=False),
        sa.Column("raw_transaction_id", sa.String(120), nullable=False),
        sa.Column("created_by_membership_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name="uq_fin_bank_movements_tenant_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "physical_bank_account_id",
            "canonical_transaction_id",
            name="uq_fin_bank_movements_identity",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "physical_bank_account_id"],
            ["fin_payment_accounts.tenant_id", "fin_payment_accounts.id"],
            ondelete="RESTRICT",
            name="fk_fin_bank_movements_tenant_acct",
        ),
        sa.CheckConstraint(
            "length(btrim(canonical_transaction_id)) >= 1",
            name="fin_bank_movements_canon_nonempty",
        ),
    )
    op.create_index(
        "ix_fin_bank_movements_tenant_acct",
        "fin_bank_movements",
        ["tenant_id", "physical_bank_account_id"],
    )
    _enable_force_rls("fin_bank_movements", grants="SELECT, INSERT")

    # 5. fin_payments
    op.create_table(
        "fin_payments",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("direction", sa.String(24), nullable=False),
        sa.Column("crm_account_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("supplier_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("payment_account_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("advance_account_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("gross_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=False),
        sa.Column("method", sa.String(24), nullable=False),
        sa.Column("raw_reference", sa.String(120), nullable=True),
        sa.Column("normalized_reference", sa.String(120), nullable=True),
        sa.Column("canonical_transaction_id", sa.String(120), nullable=True),
        sa.Column("evidence_ref", sa.String(240), nullable=True),
        sa.Column("cash_voucher_no", sa.String(80), nullable=True),
        sa.Column("bank_movement_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("memo", sa.String(500), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'draft'")),
        sa.Column("payment_number", sa.String(40), nullable=True),
        sa.Column("fy_code", sa.String(16), nullable=True),
        sa.Column("fiscal_year_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("fiscal_period_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column(
            "pending_initial_allocations",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("maker_membership_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("last_editor_membership_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("submitted_by_membership_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejection_reason", sa.String(500), nullable=True),
        sa.Column("posted_by_membership_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reversed_by_membership_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reversal_date", sa.Date(), nullable=True),
        sa.Column("reversal_reason", sa.String(500), nullable=True),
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
        sa.UniqueConstraint("tenant_id", "id", name="uq_fin_payments_tenant_id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "payment_account_id"],
            ["fin_payment_accounts.tenant_id", "fin_payment_accounts.id"],
            ondelete="RESTRICT",
            name="fk_fin_payments_tenant_pay_acct",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "advance_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            ondelete="RESTRICT",
            name="fk_fin_payments_tenant_adv_acct",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "crm_account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            ondelete="RESTRICT",
            name="fk_fin_payments_tenant_crm_acct",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "bank_movement_id"],
            ["fin_bank_movements.tenant_id", "fin_bank_movements.id"],
            ondelete="RESTRICT",
            name="fk_fin_payments_tenant_bank_mvt",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "fiscal_year_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            ondelete="RESTRICT",
            name="fk_fin_payments_tenant_fy",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "fiscal_period_id"],
            ["fin_fiscal_periods.tenant_id", "fin_fiscal_periods.id"],
            ondelete="RESTRICT",
            name="fk_fin_payments_tenant_period",
        ),
        sa.CheckConstraint(
            "direction IN ('receipt', 'supplier_payment')", name="fin_payments_dir_valid"
        ),
        sa.CheckConstraint(
            "(direction = 'receipt' AND crm_account_id IS NOT NULL AND supplier_id IS NULL) "
            "OR (direction = 'supplier_payment' AND supplier_id IS NOT NULL AND crm_account_id IS NULL)",
            name="fin_payments_party_xor",
        ),
        sa.CheckConstraint(
            "method IN ('cash', 'bank_transfer', 'upi', 'card', 'cheque')",
            name="fin_payments_method_valid",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'submitted', 'posted', 'reversed', 'cancelled')",
            name="fin_payments_status_valid",
        ),
        sa.CheckConstraint(
            "gross_amount > 0 AND gross_amount <= 999999999999999.99",
            name="fin_payments_gross_pos",
        ),
        sa.CheckConstraint("version >= 1", name="fin_payments_version_pos"),
        sa.CheckConstraint(
            "status <> 'posted' OR payment_number IS NOT NULL",
            name="fin_payments_posted_has_number",
        ),
    )
    op.create_index(
        "uq_fin_payments_tenant_number",
        "fin_payments",
        ["tenant_id", "payment_number"],
        unique=True,
        postgresql_where=sa.text("payment_number IS NOT NULL"),
    )
    op.create_index(
        "uq_fin_payments_tenant_bank_mvt",
        "fin_payments",
        ["tenant_id", "bank_movement_id"],
        unique=True,
        postgresql_where=sa.text("bank_movement_id IS NOT NULL"),
    )
    op.create_index(
        "uq_fin_payments_tenant_cash_voucher",
        "fin_payments",
        ["tenant_id", "payment_account_id", "cash_voucher_no"],
        unique=True,
        postgresql_where=sa.text(
            "cash_voucher_no IS NOT NULL AND status IN ('posted', 'reversed')"
        ),
    )
    op.create_index(
        "ix_fin_payments_tenant_party_date",
        "fin_payments",
        ["tenant_id", "crm_account_id", "effective_date"],
    )
    op.create_index(
        "ix_fin_payments_tenant_dir_status",
        "fin_payments",
        ["tenant_id", "direction", "status"],
    )
    op.create_index(
        "ix_fin_payments_tenant_norm_ref",
        "fin_payments",
        ["tenant_id", "normalized_reference"],
    )
    _enable_force_rls("fin_payments", grants="SELECT, INSERT, UPDATE")

    # 6. fin_payment_commands (durable idempotency ledger)
    op.create_table(
        "fin_payment_commands",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("operation", sa.String(64), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("payment_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("batch_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("response_body", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name="uq_fin_payment_commands_tenant_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "actor_user_id",
            "operation",
            "idempotency_key",
            name="uq_fin_payment_commands_key",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "payment_id"],
            ["fin_payments.tenant_id", "fin_payments.id"],
            ondelete="RESTRICT",
            name="fk_fin_payment_commands_tenant_pay",
        ),
    )
    _enable_force_rls("fin_payment_commands", grants="SELECT, INSERT")

    # 7. fin_payment_events (immutable append-only)
    op.create_table(
        "fin_payment_events",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("payment_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("event_kind", sa.String(16), nullable=False),
        sa.Column("batch_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("batch_ordinal", sa.Integer(), nullable=False),
        sa.Column("payment_sequence", sa.Integer(), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=False),
        sa.Column("advance_delta", sa.Numeric(18, 2), nullable=False),
        sa.Column("journal_entry_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("original_event_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("command_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("fiscal_year_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("fiscal_period_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("account_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("actor_membership_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name="uq_fin_payment_events_tenant_id"),
        sa.UniqueConstraint(
            "tenant_id", "payment_id", "payment_sequence", name="uq_fin_payment_events_seq"
        ),
        sa.UniqueConstraint("tenant_id", "journal_entry_id", name="uq_fin_payment_events_je"),
        sa.ForeignKeyConstraint(["tenant_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "payment_id"],
            ["fin_payments.tenant_id", "fin_payments.id"],
            ondelete="RESTRICT",
            name="fk_fin_payment_events_tenant_pay",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            ondelete="RESTRICT",
            name="fk_fin_payment_events_tenant_je",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "original_event_id"],
            ["fin_payment_events.tenant_id", "fin_payment_events.id"],
            ondelete="RESTRICT",
            name="fk_fin_payment_events_tenant_orig",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "fiscal_year_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            ondelete="RESTRICT",
            name="fk_fin_payment_events_tenant_fy",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "fiscal_period_id"],
            ["fin_fiscal_periods.tenant_id", "fin_fiscal_periods.id"],
            ondelete="RESTRICT",
            name="fk_fin_payment_events_tenant_period",
        ),
        sa.CheckConstraint(
            "event_kind IN ('post', 'apply', 'unapply', 'reverse')",
            name="fin_pay_evt_kind_valid",
        ),
        sa.CheckConstraint("payment_sequence >= 1", name="fin_pay_evt_seq_pos"),
        sa.CheckConstraint("batch_ordinal >= 1", name="fin_pay_evt_ord_pos"),
        sa.CheckConstraint(
            "(event_kind IN ('post', 'reverse', 'apply') AND original_event_id IS NULL) OR "
            "(event_kind = 'unapply' AND original_event_id IS NOT NULL)",
            name="fin_pay_evt_orig_rule",
        ),
    )
    op.create_index(
        "uq_fin_payment_events_one_post",
        "fin_payment_events",
        ["tenant_id", "payment_id"],
        unique=True,
        postgresql_where=sa.text("event_kind = 'post'"),
    )
    op.create_index(
        "uq_fin_payment_events_one_reverse",
        "fin_payment_events",
        ["tenant_id", "payment_id"],
        unique=True,
        postgresql_where=sa.text("event_kind = 'reverse'"),
    )
    op.create_index(
        "uq_fin_payment_events_one_inverse",
        "fin_payment_events",
        ["tenant_id", "original_event_id"],
        unique=True,
        postgresql_where=sa.text("original_event_id IS NOT NULL"),
    )
    op.create_index(
        "ix_fin_payment_events_tenant_date",
        "fin_payment_events",
        ["tenant_id", "effective_date"],
    )
    op.create_index(
        "ix_fin_payment_events_tenant_batch",
        "fin_payment_events",
        ["tenant_id", "batch_id"],
    )
    _enable_force_rls("fin_payment_events", grants="SELECT, INSERT")

    # 8. fin_payment_allocations (immutable append-only)
    op.create_table(
        "fin_payment_allocations",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("event_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("payment_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("allocation_kind", sa.String(16), nullable=False),
        sa.Column("invoice_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("bill_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("original_allocation_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name="uq_fin_payment_allocations_tenant_id"),
        sa.UniqueConstraint("tenant_id", "event_id", name="uq_fin_payment_allocations_event"),
        sa.ForeignKeyConstraint(["tenant_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "event_id"],
            ["fin_payment_events.tenant_id", "fin_payment_events.id"],
            ondelete="RESTRICT",
            name="fk_fin_pay_alloc_tenant_event",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "payment_id"],
            ["fin_payments.tenant_id", "fin_payments.id"],
            ondelete="RESTRICT",
            name="fk_fin_pay_alloc_tenant_pay",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "invoice_id"],
            ["ar_invoices.tenant_id", "ar_invoices.id"],
            ondelete="RESTRICT",
            name="fk_fin_pay_alloc_tenant_inv",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "original_allocation_id"],
            ["fin_payment_allocations.tenant_id", "fin_payment_allocations.id"],
            ondelete="RESTRICT",
            name="fk_fin_pay_alloc_tenant_orig",
        ),
        sa.CheckConstraint(
            "allocation_kind IN ('apply', 'unapply')", name="fin_pay_alloc_kind_valid"
        ),
        sa.CheckConstraint(
            "(invoice_id IS NOT NULL AND bill_id IS NULL) OR "
            "(bill_id IS NOT NULL AND invoice_id IS NULL)",
            name="fin_pay_alloc_target_xor",
        ),
        sa.CheckConstraint("amount > 0", name="fin_pay_alloc_amt_pos"),
        sa.CheckConstraint(
            "(allocation_kind = 'apply' AND original_allocation_id IS NULL) OR "
            "(allocation_kind = 'unapply' AND original_allocation_id IS NOT NULL)",
            name="fin_pay_alloc_orig_rule",
        ),
    )
    op.create_index(
        "uq_fin_pay_alloc_one_undo",
        "fin_payment_allocations",
        ["tenant_id", "original_allocation_id"],
        unique=True,
        postgresql_where=sa.text("original_allocation_id IS NOT NULL"),
    )
    op.create_index(
        "ix_fin_pay_alloc_tenant_inv",
        "fin_payment_allocations",
        ["tenant_id", "invoice_id"],
    )
    op.create_index(
        "ix_fin_pay_alloc_tenant_pay",
        "fin_payment_allocations",
        ["tenant_id", "payment_id"],
    )
    _enable_force_rls("fin_payment_allocations", grants="SELECT, INSERT")

    # 9. fin_document_settlement_versions (separate from immutable ar_invoices snapshots)
    op.create_table(
        "fin_document_settlement_versions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("target_kind", sa.String(16), nullable=False),
        sa.Column("invoice_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("bill_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("settlement_version", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name="uq_fin_doc_settle_ver_tenant_id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "invoice_id"],
            ["ar_invoices.tenant_id", "ar_invoices.id"],
            ondelete="RESTRICT",
            name="fk_fin_doc_settle_ver_tenant_inv",
        ),
        sa.CheckConstraint(
            "target_kind IN ('invoice', 'bill')", name="fin_doc_settle_ver_kind_valid"
        ),
        sa.CheckConstraint(
            "(target_kind = 'invoice' AND invoice_id IS NOT NULL AND bill_id IS NULL) OR "
            "(target_kind = 'bill' AND bill_id IS NOT NULL AND invoice_id IS NULL)",
            name="fin_doc_settle_ver_target_xor",
        ),
        sa.CheckConstraint("settlement_version >= 0", name="fin_doc_settle_ver_nonneg"),
    )
    op.create_index(
        "uq_fin_doc_settle_ver_inv",
        "fin_document_settlement_versions",
        ["tenant_id", "invoice_id"],
        unique=True,
        postgresql_where=sa.text("invoice_id IS NOT NULL"),
    )
    _enable_force_rls("fin_document_settlement_versions", grants="SELECT, INSERT, UPDATE")

    # 10. Database immutability & exact full-undo triggers (Section 4.1)
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_fin_payment_append_only_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Table % is permanently append-only', TG_TABLE_NAME
                USING ERRCODE = '42501';
        END;
        $$;

        CREATE TRIGGER trg_fin_bank_movements_immutable
            BEFORE UPDATE OR DELETE ON fin_bank_movements
            FOR EACH ROW EXECUTE FUNCTION prevent_fin_payment_append_only_mutation();

        CREATE TRIGGER trg_fin_payment_events_immutable
            BEFORE UPDATE OR DELETE ON fin_payment_events
            FOR EACH ROW EXECUTE FUNCTION prevent_fin_payment_append_only_mutation();

        CREATE TRIGGER trg_fin_payment_allocations_immutable
            BEFORE UPDATE OR DELETE ON fin_payment_allocations
            FOR EACH ROW EXECUTE FUNCTION prevent_fin_payment_append_only_mutation();

        CREATE TRIGGER trg_fin_payment_commands_immutable
            BEFORE UPDATE OR DELETE ON fin_payment_commands
            FOR EACH ROW EXECUTE FUNCTION prevent_fin_payment_append_only_mutation();

        CREATE OR REPLACE FUNCTION enforce_exact_payment_unapply()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            orig RECORD;
        BEGIN
            IF NEW.allocation_kind = 'unapply' THEN
                SELECT id, tenant_id, payment_id, allocation_kind, invoice_id, bill_id, amount
                  INTO orig
                  FROM fin_payment_allocations
                 WHERE tenant_id = NEW.tenant_id
                   AND id = NEW.original_allocation_id;
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Original allocation not found for unapply'
                        USING ERRCODE = '23503';
                END IF;
                IF orig.allocation_kind <> 'apply' THEN
                    RAISE EXCEPTION 'Cannot unapply an unapply allocation'
                        USING ERRCODE = '23514';
                END IF;
                IF orig.payment_id IS DISTINCT FROM NEW.payment_id
                   OR orig.invoice_id IS DISTINCT FROM NEW.invoice_id
                   OR orig.bill_id IS DISTINCT FROM NEW.bill_id
                   OR orig.amount IS DISTINCT FROM NEW.amount THEN
                    RAISE EXCEPTION 'Unapply must match original allocation payment, target, and exact full amount'
                        USING ERRCODE = '23514';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_fin_payment_allocations_exact_undo
            BEFORE INSERT ON fin_payment_allocations
            FOR EACH ROW EXECUTE FUNCTION enforce_exact_payment_unapply();
        """
    )


def downgrade() -> None:
    """Fail-closed downgrade using global DDL CHECK guards (never RLS-filtered counts)."""
    for tbl, cname in (
        ("fin_document_settlement_versions", "ck_fdsv_downgrade_empty"),
        ("fin_payment_allocations", "ck_fpa_downgrade_empty"),
        ("fin_payment_events", "ck_fpe_downgrade_empty"),
        ("fin_payment_commands", "ck_fpc_downgrade_empty"),
        ("fin_payments", "ck_fp_downgrade_empty"),
        ("fin_bank_movements", "ck_fbm_downgrade_empty"),
        ("fin_payment_accounts", "ck_fpacct_downgrade_empty"),
        ("fin_payment_number_sequences", "ck_fpns_downgrade_empty"),
    ):
        op.execute(f"ALTER TABLE {tbl} ADD CONSTRAINT {cname} CHECK (false);")
    op.execute(
        "ALTER TABLE organization_settings ADD CONSTRAINT ck_os_receipts_off_downgrade "
        "CHECK (receipts_enabled = false);"
    )

    op.execute("DROP TRIGGER IF EXISTS trg_fin_payment_allocations_exact_undo ON fin_payment_allocations;")
    op.execute("DROP FUNCTION IF EXISTS enforce_exact_payment_unapply();")
    op.execute("DROP TRIGGER IF EXISTS trg_fin_payment_commands_immutable ON fin_payment_commands;")
    op.execute("DROP TRIGGER IF EXISTS trg_fin_payment_allocations_immutable ON fin_payment_allocations;")
    op.execute("DROP TRIGGER IF EXISTS trg_fin_payment_events_immutable ON fin_payment_events;")
    op.execute("DROP TRIGGER IF EXISTS trg_fin_bank_movements_immutable ON fin_bank_movements;")
    op.execute("DROP FUNCTION IF EXISTS prevent_fin_payment_append_only_mutation();")

    for tbl in (
        "fin_document_settlement_versions",
        "fin_payment_allocations",
        "fin_payment_events",
        "fin_payment_commands",
        "fin_payments",
        "fin_bank_movements",
        "fin_payment_accounts",
        "fin_payment_number_sequences",
    ):
        op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")
        op.drop_table(tbl)

    op.drop_constraint("fk_org_settings_tenant_rcpt_adv_acct", "organization_settings", type_="foreignkey")
    op.drop_column("organization_settings", "receipts_allow_self_post")
    op.drop_column("organization_settings", "receipts_default_advance_account_id")
    op.drop_column("organization_settings", "receipts_activated_at")
    op.drop_column("organization_settings", "receipts_enabled")
