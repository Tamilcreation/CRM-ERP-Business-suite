"""SQLAlchemy 2.x models for Sub-Phase 2E Sales entities."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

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

from app.common.models import (
    AuditUserMixin,
    Base,
    SoftDeleteMixin,
    TenantScopedMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class SequenceDocType(StrEnum):
    """Document numbering sequence types."""

    QUOTATION = "quotation"
    SALES_ORDER = "sales_order"


class ProductType(StrEnum):
    """Catalog product kinds."""

    GOOD = "good"
    SERVICE = "service"


class QuotationStatus(StrEnum):
    """Lifecycle states for a sales quotation."""

    DRAFT = "draft"
    SENT = "sent"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class QuotationVersionStatus(StrEnum):
    """Lifecycle states for an immutable quotation revision."""

    DRAFT = "draft"
    ISSUED = "issued"
    ACCEPTED = "accepted"
    SUPERSEDED = "superseded"


class SalesOrderStatus(StrEnum):
    """Lifecycle states for a sales order."""

    DRAFT = "draft"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"


class InvoicingStatus(StrEnum):
    """Phase 3 Finance AR handoff tracking states."""

    NOT_READY = "not_ready"
    READY_FOR_INVOICING = "ready_for_invoicing"
    HANDED_OFF = "handed_off"
    PARTIALLY_INVOICED = "partially_invoiced"
    INVOICED = "invoiced"


class FulfillmentStatus(StrEnum):
    """Phase 3 Inventory fulfillment tracking states."""

    PENDING = "pending"
    READY_FOR_RESERVATION = "ready_for_reservation"
    CANCELLED = "cancelled"


class SalesNumberSequence(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Per-tenant, per-UTC-year sequential commercial document counter."""

    __tablename__ = "sales_number_sequences"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "doc_type",
            "seq_year",
            name="uq_sales_number_sequences_tenant_type_year",
        ),
        CheckConstraint("doc_type IN ('quotation', 'sales_order')", name="doc_type_valid"),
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


class SalesProduct(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Tenant-scoped product or service SKU in the commercial catalog."""

    __tablename__ = "sales_products"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_sales_products_tenant_id_id"),
        CheckConstraint(
            "description IS NULL OR length(description) <= 10000",
            name="description_len",
        ),
        CheckConstraint("product_type IN ('good', 'service')", name="product_type_valid"),
        CheckConstraint(
            "default_unit_price >= 0 AND default_unit_price <= 9999999.9999",
            name="default_unit_price_range",
        ),
        CheckConstraint("length(currency) = 3 AND currency = upper(currency)", name="currency_iso"),
        CheckConstraint(
            "hsn_sac_code IS NULL OR length(hsn_sac_code) BETWEEN 4 AND 8",
            name="hsn_sac_code_len",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "default_tax_rate_id"],
            ["fin_tax_rates.tenant_id", "fin_tax_rates.id"],
            name="fk_sales_products_tenant_tax_rate",
            ondelete="RESTRICT",
        ),
        Index(
            "uq_sales_products_tenant_lower_sku",
            "tenant_id",
            text("lower(sku)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_sales_products_tenant_active",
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
    sku: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    product_type: Mapped[str] = mapped_column(
        String(24), nullable=False, default=ProductType.GOOD.value
    )
    unit_of_measure: Mapped[str] = mapped_column(String(24), nullable=False, default="unit")
    default_unit_price: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=Decimal("0.0000")
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    hsn_sac_code: Mapped[str | None] = mapped_column(String(8), nullable=True)
    default_tax_rate_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)


class SalesPriceBook(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Tenant default or customer-specific currency price book."""

    __tablename__ = "sales_price_books"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_sales_price_books_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_sales_price_books_tenant_account",
            ondelete="RESTRICT",
        ),
        CheckConstraint("length(currency) = 3 AND currency = upper(currency)", name="currency_iso"),
        CheckConstraint(
            "valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from",
            name="valid_dates",
        ),
        CheckConstraint(
            "NOT (is_default AND account_id IS NOT NULL)",
            name="default_no_account",
        ),
        CheckConstraint(
            "NOT is_default OR (valid_from IS NULL AND valid_to IS NULL)",
            name="default_no_validity",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "uq_sales_price_books_tenant_lower_code",
            "tenant_id",
            text("lower(code)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_sales_price_books_tenant_default_currency",
            "tenant_id",
            "currency",
            unique=True,
            postgresql_where=text("is_default IS TRUE AND deleted_at IS NULL"),
            sqlite_where=text("is_default = 1 AND deleted_at IS NULL"),
        ),
        Index(
            "uq_sales_price_books_tenant_active_account_currency",
            "tenant_id",
            "account_id",
            "currency",
            unique=True,
            postgresql_where=text(
                "account_id IS NOT NULL AND is_active IS TRUE AND deleted_at IS NULL"
            ),
            sqlite_where=text("account_id IS NOT NULL AND is_active = 1 AND deleted_at IS NULL"),
        ),
        Index(
            "ix_sales_price_books_tenant_account",
            "tenant_id",
            "account_id",
            "currency",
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
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    code: Mapped[str] = mapped_column(String(48), nullable=False)
    account_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class SalesPriceBookEntry(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Quantity-tiered unit price and max-discount policy within a price book."""

    __tablename__ = "sales_price_book_entries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_sales_price_book_entries_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "price_book_id"],
            ["sales_price_books.tenant_id", "sales_price_books.id"],
            name="fk_sales_price_book_entries_tenant_book",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_sales_price_book_entries_tenant_product",
            ondelete="RESTRICT",
        ),
        CheckConstraint("min_quantity > 0 AND min_quantity <= 1000000", name="min_qty_range"),
        CheckConstraint("unit_price >= 0 AND unit_price <= 9999999.9999", name="unit_price_range"),
        CheckConstraint(
            "max_discount_pct IS NULL OR (max_discount_pct >= 0 AND max_discount_pct <= 100)",
            name="max_discount_pct_range",
        ),
        Index(
            "uq_sales_price_book_entries_unique_tier",
            "tenant_id",
            "price_book_id",
            "product_id",
            "min_quantity",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_sales_price_book_entries_lookup",
            "tenant_id",
            "price_book_id",
            "product_id",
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
    price_book_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    min_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=Decimal("1.0000")
    )
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    max_discount_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class SalesDealLine(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Commercial product line item synchronizing crm_deals.amount."""

    __tablename__ = "sales_deal_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_sales_deal_lines_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "deal_id"],
            ["crm_deals.tenant_id", "crm_deals.id"],
            name="fk_sales_deal_lines_tenant_deal",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_sales_deal_lines_tenant_product",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "price_book_entry_id"],
            ["sales_price_book_entries.tenant_id", "sales_price_book_entries.id"],
            name="fk_sales_deal_lines_tenant_pbe",
            ondelete="RESTRICT",
        ),
        CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        CheckConstraint("quantity > 0 AND quantity <= 1000000", name="quantity_range"),
        CheckConstraint("unit_price >= 0 AND unit_price <= 9999999.9999", name="unit_price_range"),
        CheckConstraint("discount_pct >= 0 AND discount_pct <= 100", name="discount_pct_range"),
        CheckConstraint(
            "line_total >= 0 AND line_total <= 9999999999999999.99",
            name="line_total_range",
        ),
        CheckConstraint("length(currency) = 3 AND currency = upper(currency)", name="currency_iso"),
        Index(
            "uq_sales_deal_lines_tenant_deal_line_no",
            "tenant_id",
            "deal_id",
            "line_number",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index("ix_sales_deal_lines_tenant_deal_line", "tenant_id", "deal_id", "line_number"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    deal_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    price_book_entry_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    discount_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00")
    )
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)


class SalesQuotation(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Commercial quotation header with versioned revisions."""

    __tablename__ = "sales_quotations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_sales_quotations_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "deal_id"],
            ["crm_deals.tenant_id", "crm_deals.id"],
            name="fk_sales_quotations_tenant_deal",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_sales_quotations_tenant_account",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "contact_id"],
            ["crm_contacts.tenant_id", "crm_contacts.id"],
            name="fk_sales_quotations_tenant_contact",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "owner_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_sales_quotations_tenant_owner",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "price_book_id"],
            ["sales_price_books.tenant_id", "sales_price_books.id"],
            name="fk_sales_quotations_tenant_price_book",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "status IN ('draft', 'sent', 'accepted', 'rejected', 'expired', 'cancelled')",
            name="status_valid",
        ),
        CheckConstraint("current_version_number >= 1", name="current_version_positive"),
        CheckConstraint("length(currency) = 3 AND currency = upper(currency)", name="currency_iso"),
        CheckConstraint("notes IS NULL OR length(notes) <= 10000", name="notes_len"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "(status = 'accepted' AND accepted_at IS NOT NULL) "
            "OR (status <> 'accepted' AND accepted_at IS NULL)",
            name="accepted_consistency",
        ),
        CheckConstraint(
            "(status = 'rejected' AND rejection_reason IS NOT NULL) OR (status <> 'rejected')",
            name="rejected_consistency",
        ),
        Index(
            "uq_sales_quotations_tenant_quote_number",
            "tenant_id",
            "quote_number",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_sales_quotations_tenant_status_valid",
            "tenant_id",
            "status",
            "valid_until",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_sales_quotations_tenant_owner",
            "tenant_id",
            "owner_membership_id",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_sales_quotations_tenant_account",
            "tenant_id",
            "account_id",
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
    quote_number: Mapped[str] = mapped_column(String(32), nullable=False)
    deal_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    account_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    contact_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    owner_membership_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    price_book_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=QuotationStatus.DRAFT.value
    )
    current_version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class SalesQuotationVersion(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """Numbered revision snapshot belonging to a quotation."""

    __tablename__ = "sales_quotation_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_sales_quotation_versions_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "quotation_id",
            "version_number",
            name="uq_sales_quotation_versions_tenant_q_ver",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "quotation_id"],
            ["sales_quotations.tenant_id", "sales_quotations.id"],
            name="fk_sales_quotation_versions_tenant_quotation",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "created_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_sales_quotation_versions_tenant_creator",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "status IN ('draft', 'issued', 'accepted', 'superseded')",
            name="status_valid",
        ),
        CheckConstraint("version_number >= 1", name="version_number_positive"),
        CheckConstraint("length(currency) = 3 AND currency = upper(currency)", name="currency_iso"),
        CheckConstraint(
            "subtotal_amount >= 0 AND subtotal_amount <= 9999999999999999.99",
            name="subtotal_range",
        ),
        CheckConstraint(
            "discount_total >= 0 AND discount_total <= 9999999999999999.99",
            name="discount_total_range",
        ),
        CheckConstraint(
            "grand_total >= 0 AND grand_total <= 9999999999999999.99",
            name="grand_total_range",
        ),
        CheckConstraint(
            "grand_total = subtotal_amount - discount_total AND discount_total <= subtotal_amount",
            name="totals_identity",
        ),
        CheckConstraint("terms_text IS NULL OR length(terms_text) <= 10000", name="terms_len"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    quotation_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=QuotationVersionStatus.DRAFT.value
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    subtotal_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    discount_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    grand_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    terms_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SalesQuotationLine(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Commercial snapshot line item under a specific quotation version."""

    __tablename__ = "sales_quotation_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_sales_quotation_lines_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "quotation_version_id",
            "line_number",
            name="uq_sales_quotation_lines_tenant_ver_line",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "quotation_version_id"],
            ["sales_quotation_versions.tenant_id", "sales_quotation_versions.id"],
            name="fk_sales_quotation_lines_tenant_version",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_sales_quotation_lines_tenant_product",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "price_book_entry_id"],
            ["sales_price_book_entries.tenant_id", "sales_price_book_entries.id"],
            name="fk_sales_quotation_lines_tenant_pbe",
            ondelete="RESTRICT",
        ),
        CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        CheckConstraint("quantity > 0 AND quantity <= 1000000", name="quantity_range"),
        CheckConstraint("unit_price >= 0 AND unit_price <= 9999999.9999", name="unit_price_range"),
        CheckConstraint("discount_pct >= 0 AND discount_pct <= 100", name="discount_pct_range"),
        CheckConstraint(
            "line_total >= 0 AND line_total <= 9999999999999999.99",
            name="line_total_range",
        ),
        CheckConstraint("length(currency) = 3 AND currency = upper(currency)", name="currency_iso"),
        CheckConstraint(
            "description_snapshot IS NULL OR length(description_snapshot) <= 10000",
            name="description_snapshot_len",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    quotation_version_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    price_book_entry_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    sku_snapshot: Mapped[str | None] = mapped_column(String(64), nullable=True)
    name_snapshot: Mapped[str] = mapped_column(String(160), nullable=False)
    description_snapshot: Mapped[str | None] = mapped_column(Text, nullable=True)
    unit_of_measure: Mapped[str] = mapped_column(String(24), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    discount_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00")
    )
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)


class SalesOrder(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Sequential customer sales order with Phase 3 fulfillment and invoicing handoff states."""

    __tablename__ = "sales_orders"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_sales_orders_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "quotation_id"],
            ["sales_quotations.tenant_id", "sales_quotations.id"],
            name="fk_sales_orders_tenant_quotation",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "quotation_version_id"],
            ["sales_quotation_versions.tenant_id", "sales_quotation_versions.id"],
            name="fk_sales_orders_tenant_quotation_version",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "deal_id"],
            ["crm_deals.tenant_id", "crm_deals.id"],
            name="fk_sales_orders_tenant_deal",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_sales_orders_tenant_account",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "contact_id"],
            ["crm_contacts.tenant_id", "crm_contacts.id"],
            name="fk_sales_orders_tenant_contact",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "owner_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_sales_orders_tenant_owner",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "confirmed_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_sales_orders_tenant_confirmer",
            ondelete="RESTRICT",
        ),
        CheckConstraint("status IN ('draft', 'confirmed', 'cancelled')", name="status_valid"),
        CheckConstraint(
            "invoicing_status IN "
            "('not_ready', 'ready_for_invoicing', 'handed_off', 'partially_invoiced', 'invoiced')",
            name="invoicing_status_valid",
        ),
        CheckConstraint(
            "fulfillment_status IN ('pending', 'ready_for_reservation', 'cancelled')",
            name="fulfillment_status_valid",
        ),
        CheckConstraint("length(currency) = 3 AND currency = upper(currency)", name="currency_iso"),
        CheckConstraint(
            "subtotal_amount >= 0 AND subtotal_amount <= 9999999999999999.99",
            name="subtotal_range",
        ),
        CheckConstraint(
            "discount_total >= 0 AND discount_total <= 9999999999999999.99",
            name="discount_total_range",
        ),
        CheckConstraint(
            "grand_total >= 0 AND grand_total <= 9999999999999999.99",
            name="grand_total_range",
        ),
        CheckConstraint(
            "grand_total = subtotal_amount - discount_total AND discount_total <= subtotal_amount",
            name="totals_identity",
        ),
        CheckConstraint(
            "(status = 'confirmed' AND confirmed_at IS NOT NULL) OR (status <> 'confirmed')",
            name="confirmed_consistency",
        ),
        CheckConstraint(
            "(status = 'cancelled' AND fulfillment_status = 'cancelled' "
            "AND invoicing_status = 'not_ready') OR (status <> 'cancelled')",
            name="cancelled_consistency",
        ),
        CheckConstraint(
            "(invoicing_status IN ('handed_off', 'partially_invoiced', 'invoiced') "
            "AND status = 'confirmed' AND invoicing_handoff_at IS NOT NULL) "
            "OR (invoicing_status NOT IN ('handed_off', 'partially_invoiced', 'invoiced'))",
            name="invoicing_handoff_consistency",
        ),
        CheckConstraint("notes IS NULL OR length(notes) <= 10000", name="notes_len"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "uq_sales_orders_tenant_order_number",
            "tenant_id",
            "order_number",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_sales_orders_tenant_quotation",
            "tenant_id",
            "quotation_id",
            unique=True,
            postgresql_where=text(
                "quotation_id IS NOT NULL AND status <> 'cancelled' AND deleted_at IS NULL"
            ),
            sqlite_where=text(
                "quotation_id IS NOT NULL AND status <> 'cancelled' AND deleted_at IS NULL"
            ),
        ),
        Index(
            "ix_sales_orders_tenant_owner",
            "tenant_id",
            "owner_membership_id",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_sales_orders_tenant_account",
            "tenant_id",
            "account_id",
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
    order_number: Mapped[str] = mapped_column(String(32), nullable=False)
    quotation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    quotation_version_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    deal_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    account_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    contact_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    owner_membership_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=SalesOrderStatus.DRAFT.value
    )
    invoicing_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=InvoicingStatus.NOT_READY.value
    )
    fulfillment_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=FulfillmentStatus.PENDING.value
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    subtotal_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    discount_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    grand_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmed_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    invoicing_handoff_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    external_invoice_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class SalesOrderLine(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Commercial snapshot line item under a sales order."""

    __tablename__ = "sales_order_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_sales_order_lines_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "order_id",
            "line_number",
            name="uq_sales_order_lines_tenant_order_line",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "order_id"],
            ["sales_orders.tenant_id", "sales_orders.id"],
            name="fk_sales_order_lines_tenant_order",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "quotation_line_id"],
            ["sales_quotation_lines.tenant_id", "sales_quotation_lines.id"],
            name="fk_sales_order_lines_tenant_q_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_sales_order_lines_tenant_product",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "price_book_entry_id"],
            ["sales_price_book_entries.tenant_id", "sales_price_book_entries.id"],
            name="fk_sales_order_lines_tenant_pbe",
            ondelete="RESTRICT",
        ),
        CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        CheckConstraint("quantity > 0 AND quantity <= 1000000", name="quantity_range"),
        CheckConstraint("unit_price >= 0 AND unit_price <= 9999999.9999", name="unit_price_range"),
        CheckConstraint("discount_pct >= 0 AND discount_pct <= 100", name="discount_pct_range"),
        CheckConstraint(
            "line_total >= 0 AND line_total <= 9999999999999999.99",
            name="line_total_range",
        ),
        CheckConstraint("length(currency) = 3 AND currency = upper(currency)", name="currency_iso"),
        CheckConstraint(
            "description_snapshot IS NULL OR length(description_snapshot) <= 10000",
            name="description_snapshot_len",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    order_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    quotation_line_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    product_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    price_book_entry_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    sku_snapshot: Mapped[str | None] = mapped_column(String(64), nullable=True)
    name_snapshot: Mapped[str] = mapped_column(String(160), nullable=False)
    description_snapshot: Mapped[str | None] = mapped_column(Text, nullable=True)
    unit_of_measure: Mapped[str] = mapped_column(String(24), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    discount_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00")
    )
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
