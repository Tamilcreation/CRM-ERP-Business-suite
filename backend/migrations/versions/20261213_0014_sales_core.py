"""Create Sub-Phase 2E Sales tables with composite tenant FKs, checks, and FORCE RLS.

Revision ID: 20261213_0014
Revises: 20261211_0013
Create Date: 2026-12-13 13:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261213_0014"
down_revision: str | Sequence[str] | None = "20261211_0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SALES_2E_TABLES: tuple[str, ...] = (
    "sales_number_sequences",
    "sales_products",
    "sales_price_books",
    "sales_price_book_entries",
    "sales_deal_lines",
    "sales_quotations",
    "sales_quotation_versions",
    "sales_quotation_lines",
    "sales_orders",
    "sales_order_lines",
)


def upgrade() -> None:
    """Create 2E Sales core tables, constraints, partial indexes, and FORCE RLS policies."""
    conn = op.get_bind()

    # Preflight 1: confirm referenced parent tables have unique (tenant_id, id) pairs
    for tbl in (
        "organization_memberships",
        "crm_accounts",
        "crm_contacts",
        "crm_deals",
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

    # Preflight 2: confirm 2E tables do not already exist
    for tbl in _SALES_2E_TABLES:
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

    # 1. sales_number_sequences
    op.create_table(
        "sales_number_sequences",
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
        sa.CheckConstraint("doc_type IN ('quotation', 'sales_order')", name="doc_type_valid"),
        sa.CheckConstraint("seq_year >= 2020 AND seq_year <= 9999", name="seq_year_range"),
        sa.CheckConstraint("last_number >= 1", name="last_number_positive"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_sales_number_sequences_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sales_number_sequences")),
        sa.UniqueConstraint(
            "tenant_id",
            "doc_type",
            "seq_year",
            name="uq_sales_number_sequences_tenant_type_year",
        ),
    )
    op.create_index(
        op.f("ix_sales_number_sequences_tenant_id"),
        "sales_number_sequences",
        ["tenant_id"],
    )

    # 2. sales_products
    op.create_table(
        "sales_products",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("sku", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("product_type", sa.String(length=24), server_default="good", nullable=False),
        sa.Column("unit_of_measure", sa.String(length=24), server_default="unit", nullable=False),
        sa.Column(
            "default_unit_price",
            sa.Numeric(precision=18, scale=4),
            server_default="0.0000",
            nullable=False,
        ),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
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
            "description IS NULL OR char_length(description) <= 10000",
            name="description_len",
        ),
        sa.CheckConstraint("product_type IN ('good', 'service')", name="product_type_valid"),
        sa.CheckConstraint(
            "default_unit_price >= 0 AND default_unit_price <= 9999999.9999",
            name="default_unit_price_range",
        ),
        sa.CheckConstraint(
            "char_length(currency) = 3 AND currency = upper(currency)",
            name="currency_iso",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_sales_products_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sales_products")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_sales_products_tenant_id_id"),
    )
    op.create_index(op.f("ix_sales_products_tenant_id"), "sales_products", ["tenant_id"])
    op.create_index(
        "uq_sales_products_tenant_lower_sku",
        "sales_products",
        ["tenant_id", sa.text("lower(sku)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_sales_products_tenant_active",
        "sales_products",
        ["tenant_id", "is_active", "name"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 3. sales_price_books
    op.create_table(
        "sales_price_books",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("code", sa.String(length=48), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_to", sa.Date(), nullable=True),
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
            "char_length(currency) = 3 AND currency = upper(currency)",
            name="currency_iso",
        ),
        sa.CheckConstraint(
            "valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from",
            name="valid_dates",
        ),
        sa.CheckConstraint(
            "NOT (is_default AND account_id IS NOT NULL)",
            name="default_no_account",
        ),
        sa.CheckConstraint(
            "NOT is_default OR (valid_from IS NULL AND valid_to IS NULL)",
            name="default_no_validity",
        ),
        sa.CheckConstraint("version >= 1", name="version_positive"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_sales_price_books_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_sales_price_books_tenant_account",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sales_price_books")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_sales_price_books_tenant_id_id"),
    )
    op.create_index(op.f("ix_sales_price_books_tenant_id"), "sales_price_books", ["tenant_id"])
    op.create_index(
        "uq_sales_price_books_tenant_lower_code",
        "sales_price_books",
        ["tenant_id", sa.text("lower(code)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "uq_sales_price_books_tenant_default_currency",
        "sales_price_books",
        ["tenant_id", "currency"],
        unique=True,
        postgresql_where=sa.text("is_default IS TRUE AND deleted_at IS NULL"),
    )
    op.create_index(
        "uq_sales_price_books_tenant_active_account_currency",
        "sales_price_books",
        ["tenant_id", "account_id", "currency"],
        unique=True,
        postgresql_where=sa.text(
            "account_id IS NOT NULL AND is_active IS TRUE AND deleted_at IS NULL"
        ),
    )
    op.create_index(
        "ix_sales_price_books_tenant_account",
        "sales_price_books",
        ["tenant_id", "account_id", "currency"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 4. sales_price_book_entries
    op.create_table(
        "sales_price_book_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("price_book_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column(
            "min_quantity",
            sa.Numeric(precision=18, scale=4),
            server_default="1.0000",
            nullable=False,
        ),
        sa.Column("unit_price", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("max_discount_pct", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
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
        sa.CheckConstraint("min_quantity > 0 AND min_quantity <= 1000000", name="min_qty_range"),
        sa.CheckConstraint("unit_price >= 0 AND unit_price <= 9999999.9999", name="unit_price_range"),
        sa.CheckConstraint(
            "max_discount_pct IS NULL OR (max_discount_pct >= 0 AND max_discount_pct <= 100)",
            name="max_discount_pct_range",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_sales_price_book_entries_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "price_book_id"],
            ["sales_price_books.tenant_id", "sales_price_books.id"],
            name="fk_sales_price_book_entries_tenant_book",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_sales_price_book_entries_tenant_product",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sales_price_book_entries")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_sales_price_book_entries_tenant_id_id"),
    )
    op.create_index(
        op.f("ix_sales_price_book_entries_tenant_id"),
        "sales_price_book_entries",
        ["tenant_id"],
    )
    op.create_index(
        "uq_sales_price_book_entries_unique_tier",
        "sales_price_book_entries",
        ["tenant_id", "price_book_id", "product_id", "min_quantity"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_sales_price_book_entries_lookup",
        "sales_price_book_entries",
        ["tenant_id", "price_book_id", "product_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 5. sales_deal_lines
    op.create_table(
        "sales_deal_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("deal_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("price_book_entry_id", sa.Uuid(), nullable=True),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("unit_price", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column(
            "discount_pct",
            sa.Numeric(precision=5, scale=2),
            server_default="0.00",
            nullable=False,
        ),
        sa.Column("line_total", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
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
        sa.CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        sa.CheckConstraint("quantity > 0 AND quantity <= 1000000", name="quantity_range"),
        sa.CheckConstraint("unit_price >= 0 AND unit_price <= 9999999.9999", name="unit_price_range"),
        sa.CheckConstraint("discount_pct >= 0 AND discount_pct <= 100", name="discount_pct_range"),
        sa.CheckConstraint(
            "line_total >= 0 AND line_total <= 9999999999999999.99",
            name="line_total_range",
        ),
        sa.CheckConstraint(
            "char_length(currency) = 3 AND currency = upper(currency)",
            name="currency_iso",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_sales_deal_lines_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "deal_id"],
            ["crm_deals.tenant_id", "crm_deals.id"],
            name="fk_sales_deal_lines_tenant_deal",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_sales_deal_lines_tenant_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "price_book_entry_id"],
            ["sales_price_book_entries.tenant_id", "sales_price_book_entries.id"],
            name="fk_sales_deal_lines_tenant_pbe",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sales_deal_lines")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_sales_deal_lines_tenant_id_id"),
    )
    op.create_index(op.f("ix_sales_deal_lines_tenant_id"), "sales_deal_lines", ["tenant_id"])
    op.create_index(
        "uq_sales_deal_lines_tenant_deal_line_no",
        "sales_deal_lines",
        ["tenant_id", "deal_id", "line_number"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_sales_deal_lines_tenant_deal_line",
        "sales_deal_lines",
        ["tenant_id", "deal_id", "line_number"],
    )

    # 6. sales_quotations
    op.create_table(
        "sales_quotations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("quote_number", sa.String(length=32), nullable=False),
        sa.Column("deal_id", sa.Uuid(), nullable=True),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("contact_id", sa.Uuid(), nullable=True),
        sa.Column("owner_membership_id", sa.Uuid(), nullable=True),
        sa.Column("price_book_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=24), server_default="draft", nullable=False),
        sa.Column("current_version_number", sa.Integer(), server_default="1", nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("valid_until", sa.Date(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejection_reason", sa.String(length=500), nullable=True),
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
            "status IN ('draft', 'sent', 'accepted', 'rejected', 'expired', 'cancelled')",
            name="status_valid",
        ),
        sa.CheckConstraint("current_version_number >= 1", name="current_version_positive"),
        sa.CheckConstraint(
            "char_length(currency) = 3 AND currency = upper(currency)",
            name="currency_iso",
        ),
        sa.CheckConstraint("notes IS NULL OR char_length(notes) <= 10000", name="notes_len"),
        sa.CheckConstraint("version >= 1", name="version_positive"),
        sa.CheckConstraint(
            "(status = 'accepted' AND accepted_at IS NOT NULL) "
            "OR (status <> 'accepted' AND accepted_at IS NULL)",
            name="accepted_consistency",
        ),
        sa.CheckConstraint(
            "(status = 'rejected' AND rejection_reason IS NOT NULL) OR (status <> 'rejected')",
            name="rejected_consistency",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_sales_quotations_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "deal_id"],
            ["crm_deals.tenant_id", "crm_deals.id"],
            name="fk_sales_quotations_tenant_deal",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_sales_quotations_tenant_account",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "contact_id"],
            ["crm_contacts.tenant_id", "crm_contacts.id"],
            name="fk_sales_quotations_tenant_contact",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "owner_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_sales_quotations_tenant_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "price_book_id"],
            ["sales_price_books.tenant_id", "sales_price_books.id"],
            name="fk_sales_quotations_tenant_price_book",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sales_quotations")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_sales_quotations_tenant_id_id"),
    )
    op.create_index(op.f("ix_sales_quotations_tenant_id"), "sales_quotations", ["tenant_id"])
    op.create_index(
        "uq_sales_quotations_tenant_quote_number",
        "sales_quotations",
        ["tenant_id", "quote_number"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_sales_quotations_tenant_status_valid",
        "sales_quotations",
        ["tenant_id", "status", "valid_until"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_sales_quotations_tenant_owner",
        "sales_quotations",
        ["tenant_id", "owner_membership_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_sales_quotations_tenant_account",
        "sales_quotations",
        ["tenant_id", "account_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 7. sales_quotation_versions
    op.create_table(
        "sales_quotation_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("quotation_id", sa.Uuid(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="draft", nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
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
        sa.Column("terms_text", sa.Text(), nullable=True),
        sa.Column("created_by_membership_id", sa.Uuid(), nullable=True),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint(
            "status IN ('draft', 'issued', 'accepted', 'superseded')",
            name="status_valid",
        ),
        sa.CheckConstraint("version_number >= 1", name="version_number_positive"),
        sa.CheckConstraint(
            "char_length(currency) = 3 AND currency = upper(currency)",
            name="currency_iso",
        ),
        sa.CheckConstraint(
            "subtotal_amount >= 0 AND subtotal_amount <= 9999999999999999.99",
            name="subtotal_range",
        ),
        sa.CheckConstraint(
            "discount_total >= 0 AND discount_total <= 9999999999999999.99",
            name="discount_total_range",
        ),
        sa.CheckConstraint(
            "grand_total >= 0 AND grand_total <= 9999999999999999.99",
            name="grand_total_range",
        ),
        sa.CheckConstraint(
            "grand_total = subtotal_amount - discount_total AND discount_total <= subtotal_amount",
            name="totals_identity",
        ),
        sa.CheckConstraint(
            "terms_text IS NULL OR char_length(terms_text) <= 10000",
            name="terms_len",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_sales_quotation_versions_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "quotation_id"],
            ["sales_quotations.tenant_id", "sales_quotations.id"],
            name="fk_sales_quotation_versions_tenant_quotation",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "created_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_sales_quotation_versions_tenant_creator",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sales_quotation_versions")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_sales_quotation_versions_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "quotation_id",
            "version_number",
            name="uq_sales_quotation_versions_tenant_q_ver",
        ),
    )
    op.create_index(
        op.f("ix_sales_quotation_versions_tenant_id"),
        "sales_quotation_versions",
        ["tenant_id"],
    )

    # 8. sales_quotation_lines
    op.create_table(
        "sales_quotation_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("quotation_version_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.Column("price_book_entry_id", sa.Uuid(), nullable=True),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("sku_snapshot", sa.String(length=64), nullable=True),
        sa.Column("name_snapshot", sa.String(length=160), nullable=False),
        sa.Column("description_snapshot", sa.Text(), nullable=True),
        sa.Column("unit_of_measure", sa.String(length=24), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("unit_price", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column(
            "discount_pct",
            sa.Numeric(precision=5, scale=2),
            server_default="0.00",
            nullable=False,
        ),
        sa.Column("line_total", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        sa.CheckConstraint("quantity > 0 AND quantity <= 1000000", name="quantity_range"),
        sa.CheckConstraint("unit_price >= 0 AND unit_price <= 9999999.9999", name="unit_price_range"),
        sa.CheckConstraint("discount_pct >= 0 AND discount_pct <= 100", name="discount_pct_range"),
        sa.CheckConstraint(
            "line_total >= 0 AND line_total <= 9999999999999999.99",
            name="line_total_range",
        ),
        sa.CheckConstraint(
            "char_length(currency) = 3 AND currency = upper(currency)",
            name="currency_iso",
        ),
        sa.CheckConstraint(
            "description_snapshot IS NULL OR char_length(description_snapshot) <= 10000",
            name="description_snapshot_len",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_sales_quotation_lines_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "quotation_version_id"],
            ["sales_quotation_versions.tenant_id", "sales_quotation_versions.id"],
            name="fk_sales_quotation_lines_tenant_version",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_sales_quotation_lines_tenant_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "price_book_entry_id"],
            ["sales_price_book_entries.tenant_id", "sales_price_book_entries.id"],
            name="fk_sales_quotation_lines_tenant_pbe",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sales_quotation_lines")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_sales_quotation_lines_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "quotation_version_id",
            "line_number",
            name="uq_sales_quotation_lines_tenant_ver_line",
        ),
    )
    op.create_index(
        op.f("ix_sales_quotation_lines_tenant_id"),
        "sales_quotation_lines",
        ["tenant_id"],
    )

    # 9. sales_orders
    op.create_table(
        "sales_orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("order_number", sa.String(length=32), nullable=False),
        sa.Column("quotation_id", sa.Uuid(), nullable=True),
        sa.Column("quotation_version_id", sa.Uuid(), nullable=True),
        sa.Column("deal_id", sa.Uuid(), nullable=True),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("contact_id", sa.Uuid(), nullable=True),
        sa.Column("owner_membership_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=24), server_default="draft", nullable=False),
        sa.Column(
            "invoicing_status",
            sa.String(length=24),
            server_default="not_ready",
            nullable=False,
        ),
        sa.Column(
            "fulfillment_status",
            sa.String(length=24),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("currency", sa.String(length=3), nullable=False),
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
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_by_membership_id", sa.Uuid(), nullable=True),
        sa.Column("invoicing_handoff_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("external_invoice_ref", sa.String(length=64), nullable=True),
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
        sa.CheckConstraint("status IN ('draft', 'confirmed', 'cancelled')", name="status_valid"),
        sa.CheckConstraint(
            "invoicing_status IN ('not_ready', 'ready_for_invoicing', 'handed_off', 'invoiced')",
            name="invoicing_status_valid",
        ),
        sa.CheckConstraint(
            "fulfillment_status IN ('pending', 'ready_for_reservation', 'cancelled')",
            name="fulfillment_status_valid",
        ),
        sa.CheckConstraint(
            "char_length(currency) = 3 AND currency = upper(currency)",
            name="currency_iso",
        ),
        sa.CheckConstraint(
            "subtotal_amount >= 0 AND subtotal_amount <= 9999999999999999.99",
            name="subtotal_range",
        ),
        sa.CheckConstraint(
            "discount_total >= 0 AND discount_total <= 9999999999999999.99",
            name="discount_total_range",
        ),
        sa.CheckConstraint(
            "grand_total >= 0 AND grand_total <= 9999999999999999.99",
            name="grand_total_range",
        ),
        sa.CheckConstraint(
            "grand_total = subtotal_amount - discount_total AND discount_total <= subtotal_amount",
            name="totals_identity",
        ),
        sa.CheckConstraint(
            "(status = 'confirmed' AND confirmed_at IS NOT NULL) OR (status <> 'confirmed')",
            name="confirmed_consistency",
        ),
        sa.CheckConstraint(
            "(status = 'cancelled' AND fulfillment_status = 'cancelled' "
            "AND invoicing_status = 'not_ready') OR (status <> 'cancelled')",
            name="cancelled_consistency",
        ),
        sa.CheckConstraint(
            "(invoicing_status IN ('handed_off', 'invoiced') "
            "AND status = 'confirmed' AND invoicing_handoff_at IS NOT NULL) "
            "OR (invoicing_status NOT IN ('handed_off', 'invoiced'))",
            name="invoicing_handoff_consistency",
        ),
        sa.CheckConstraint("notes IS NULL OR char_length(notes) <= 10000", name="notes_len"),
        sa.CheckConstraint("version >= 1", name="version_positive"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_sales_orders_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "quotation_id"],
            ["sales_quotations.tenant_id", "sales_quotations.id"],
            name="fk_sales_orders_tenant_quotation",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "quotation_version_id"],
            ["sales_quotation_versions.tenant_id", "sales_quotation_versions.id"],
            name="fk_sales_orders_tenant_quotation_version",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "deal_id"],
            ["crm_deals.tenant_id", "crm_deals.id"],
            name="fk_sales_orders_tenant_deal",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_sales_orders_tenant_account",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "contact_id"],
            ["crm_contacts.tenant_id", "crm_contacts.id"],
            name="fk_sales_orders_tenant_contact",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "owner_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_sales_orders_tenant_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "confirmed_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_sales_orders_tenant_confirmer",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sales_orders")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_sales_orders_tenant_id_id"),
    )
    op.create_index(op.f("ix_sales_orders_tenant_id"), "sales_orders", ["tenant_id"])
    op.create_index(
        "uq_sales_orders_tenant_order_number",
        "sales_orders",
        ["tenant_id", "order_number"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "uq_sales_orders_tenant_quotation",
        "sales_orders",
        ["tenant_id", "quotation_id"],
        unique=True,
        postgresql_where=sa.text(
            "quotation_id IS NOT NULL AND status <> 'cancelled' AND deleted_at IS NULL"
        ),
    )
    op.create_index(
        "ix_sales_orders_tenant_owner",
        "sales_orders",
        ["tenant_id", "owner_membership_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_sales_orders_tenant_account",
        "sales_orders",
        ["tenant_id", "account_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 10. sales_order_lines
    op.create_table(
        "sales_order_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("quotation_line_id", sa.Uuid(), nullable=True),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.Column("price_book_entry_id", sa.Uuid(), nullable=True),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("sku_snapshot", sa.String(length=64), nullable=True),
        sa.Column("name_snapshot", sa.String(length=160), nullable=False),
        sa.Column("description_snapshot", sa.Text(), nullable=True),
        sa.Column("unit_of_measure", sa.String(length=24), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("unit_price", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column(
            "discount_pct",
            sa.Numeric(precision=5, scale=2),
            server_default="0.00",
            nullable=False,
        ),
        sa.Column("line_total", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        sa.CheckConstraint("quantity > 0 AND quantity <= 1000000", name="quantity_range"),
        sa.CheckConstraint("unit_price >= 0 AND unit_price <= 9999999.9999", name="unit_price_range"),
        sa.CheckConstraint("discount_pct >= 0 AND discount_pct <= 100", name="discount_pct_range"),
        sa.CheckConstraint(
            "line_total >= 0 AND line_total <= 9999999999999999.99",
            name="line_total_range",
        ),
        sa.CheckConstraint(
            "char_length(currency) = 3 AND currency = upper(currency)",
            name="currency_iso",
        ),
        sa.CheckConstraint(
            "description_snapshot IS NULL OR char_length(description_snapshot) <= 10000",
            name="description_snapshot_len",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_sales_order_lines_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "order_id"],
            ["sales_orders.tenant_id", "sales_orders.id"],
            name="fk_sales_order_lines_tenant_order",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "quotation_line_id"],
            ["sales_quotation_lines.tenant_id", "sales_quotation_lines.id"],
            name="fk_sales_order_lines_tenant_q_line",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_sales_order_lines_tenant_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "price_book_entry_id"],
            ["sales_price_book_entries.tenant_id", "sales_price_book_entries.id"],
            name="fk_sales_order_lines_tenant_pbe",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sales_order_lines")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_sales_order_lines_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "order_id",
            "line_number",
            name="uq_sales_order_lines_tenant_order_line",
        ),
    )
    op.create_index(op.f("ix_sales_order_lines_tenant_id"), "sales_order_lines", ["tenant_id"])

    # Enable + FORCE RLS and grant least-privilege CRUD to app_runtime across all 10 tables.
    for tbl in _SALES_2E_TABLES:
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


def downgrade() -> None:
    """Drop all Sub-Phase 2E Sales tables, indexes, and RLS policies cleanly."""
    for tbl in reversed(_SALES_2E_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")

    op.drop_index(op.f("ix_sales_order_lines_tenant_id"), table_name="sales_order_lines")
    op.drop_table("sales_order_lines")

    op.drop_index("ix_sales_orders_tenant_account", table_name="sales_orders")
    op.drop_index("ix_sales_orders_tenant_owner", table_name="sales_orders")
    op.drop_index("uq_sales_orders_tenant_quotation", table_name="sales_orders")
    op.drop_index("uq_sales_orders_tenant_order_number", table_name="sales_orders")
    op.drop_index(op.f("ix_sales_orders_tenant_id"), table_name="sales_orders")
    op.drop_table("sales_orders")

    op.drop_index(op.f("ix_sales_quotation_lines_tenant_id"), table_name="sales_quotation_lines")
    op.drop_table("sales_quotation_lines")

    op.drop_index(
        op.f("ix_sales_quotation_versions_tenant_id"), table_name="sales_quotation_versions"
    )
    op.drop_table("sales_quotation_versions")

    op.drop_index("ix_sales_quotations_tenant_account", table_name="sales_quotations")
    op.drop_index("ix_sales_quotations_tenant_owner", table_name="sales_quotations")
    op.drop_index("ix_sales_quotations_tenant_status_valid", table_name="sales_quotations")
    op.drop_index("uq_sales_quotations_tenant_quote_number", table_name="sales_quotations")
    op.drop_index(op.f("ix_sales_quotations_tenant_id"), table_name="sales_quotations")
    op.drop_table("sales_quotations")

    op.drop_index("ix_sales_deal_lines_tenant_deal_line", table_name="sales_deal_lines")
    op.drop_index("uq_sales_deal_lines_tenant_deal_line_no", table_name="sales_deal_lines")
    op.drop_index(op.f("ix_sales_deal_lines_tenant_id"), table_name="sales_deal_lines")
    op.drop_table("sales_deal_lines")

    op.drop_index("ix_sales_price_book_entries_lookup", table_name="sales_price_book_entries")
    op.drop_index("uq_sales_price_book_entries_unique_tier", table_name="sales_price_book_entries")
    op.drop_index(
        op.f("ix_sales_price_book_entries_tenant_id"), table_name="sales_price_book_entries"
    )
    op.drop_table("sales_price_book_entries")

    op.drop_index("ix_sales_price_books_tenant_account", table_name="sales_price_books")
    op.drop_index(
        "uq_sales_price_books_tenant_active_account_currency", table_name="sales_price_books"
    )
    op.drop_index("uq_sales_price_books_tenant_default_currency", table_name="sales_price_books")
    op.drop_index("uq_sales_price_books_tenant_lower_code", table_name="sales_price_books")
    op.drop_index(op.f("ix_sales_price_books_tenant_id"), table_name="sales_price_books")
    op.drop_table("sales_price_books")

    op.drop_index("ix_sales_products_tenant_active", table_name="sales_products")
    op.drop_index("uq_sales_products_tenant_lower_sku", table_name="sales_products")
    op.drop_index(op.f("ix_sales_products_tenant_id"), table_name="sales_products")
    op.drop_table("sales_products")

    op.drop_index(op.f("ix_sales_number_sequences_tenant_id"), table_name="sales_number_sequences")
    op.drop_table("sales_number_sequences")
