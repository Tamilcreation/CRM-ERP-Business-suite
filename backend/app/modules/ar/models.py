"""SQLAlchemy 2.x models for Sub-Phase 3D-1 AR Invoicing, Tax/GST & Credit/Debit Notes."""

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
    JSONBType,
    SoftDeleteMixin,
    TenantScopedMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class ArSequenceDocType(StrEnum):
    """Document numbering sequence types for AR sub-ledger."""

    INVOICE = "invoice"
    CREDIT_NOTE = "credit_note"
    DEBIT_NOTE = "debit_note"


class TaxRegime(StrEnum):
    """Classification of a tax rate definition (A20: non-GST/generic positive rates rejected)."""

    GST = "gst"
    GENERIC = "generic"
    EXEMPT = "exempt"
    NIL_RATED = "nil_rated"
    NON_GST = "non_gst"


class TaxRegistrationType(StrEnum):
    """Counterparty tax registration status."""

    REGISTERED = "registered"
    UNREGISTERED = "unregistered"
    COMPOSITION = "composition"
    SEZ = "sez"
    OVERSEAS = "overseas"


class EinvoiceApplicability(StrEnum):
    """Organization-level e-invoicing threshold attestation (A5, A20)."""

    UNKNOWN = "unknown"
    APPLICABLE = "applicable"
    NOT_APPLICABLE = "not_applicable"


class InvoiceRoundingMode(StrEnum):
    """Header total rounding mode (Decision #4, A10)."""

    NONE = "none"
    RUPEE_NEAREST = "rupee_nearest"


class InvoiceStatus(StrEnum):
    """Lifecycle states for AR invoices and credit/debit notes."""

    DRAFT = "draft"
    ISSUED = "issued"
    VOID = "void"


class InvoiceSupplyType(StrEnum):
    """Header-level supply classification (A20: no header 'exempt')."""

    INTRA_STATE = "intra_state"
    INTER_STATE = "inter_state"
    NON_GST = "non_gst"


class InvoicePriceMode(StrEnum):
    """Line unit-price tax basis."""

    EXCLUSIVE = "exclusive"
    INCLUSIVE = "inclusive"


class NoteType(StrEnum):
    """AR adjustment note kinds."""

    CREDIT_NOTE = "credit_note"
    DEBIT_NOTE = "debit_note"


class NoteReasonCode(StrEnum):
    """Structured reason codes for AR credit/debit notes."""

    SALES_RETURN = "sales_return"
    PRICE_CORRECTION = "price_correction"
    DEFICIENT_SERVICE = "deficient_service"
    TAX_CORRECTION = "tax_correction"
    ADDITIONAL_CHARGE = "additional_charge"
    OTHER = "other"


class FinTaxRate(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Tenant-scoped tax / GST rate catalog (no standard GST rate set auto-seeded — A4)."""

    __tablename__ = "fin_tax_rates"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_fin_tax_rates_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "output_cgst_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_fin_tax_rates_tenant_out_cgst",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "output_sgst_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_fin_tax_rates_tenant_out_sgst",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "output_igst_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_fin_tax_rates_tenant_out_igst",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "input_cgst_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_fin_tax_rates_tenant_in_cgst",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "input_sgst_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_fin_tax_rates_tenant_in_sgst",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "input_igst_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_fin_tax_rates_tenant_in_igst",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "tax_regime IN ('gst', 'generic', 'exempt', 'nil_rated', 'non_gst')",
            name="tax_regime_valid",
        ),
        CheckConstraint("rate_pct >= 0 AND rate_pct <= 100", name="rate_pct_range"),
        CheckConstraint(
            "cgst_rate_pct >= 0 AND sgst_rate_pct >= 0 AND igst_rate_pct >= 0",
            name="component_rates_non_negative",
        ),
        CheckConstraint(
            "tax_regime <> 'gst' OR (cgst_rate_pct + sgst_rate_pct = rate_pct "
            "AND igst_rate_pct = rate_pct)",
            name="gst_component_split_valid",
        ),
        CheckConstraint(
            "tax_regime NOT IN ('exempt', 'nil_rated', 'non_gst', 'generic') OR "
            "(rate_pct = 0 AND cgst_rate_pct = 0 AND sgst_rate_pct = 0 AND igst_rate_pct = 0)",
            name="non_gst_zero_rate_only",
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="effective_dates_valid",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "uq_fin_tax_rates_tenant_lower_code",
            "tenant_id",
            text("lower(code)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_fin_tax_rates_tenant_active_regime",
            "tenant_id",
            "is_active",
            "tax_regime",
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
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    tax_regime: Mapped[str] = mapped_column(String(24), nullable=False)
    rate_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3), nullable=False)
    cgst_rate_pct: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), nullable=False, default=Decimal("0.000")
    )
    sgst_rate_pct: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), nullable=False, default=Decimal("0.000")
    )
    igst_rate_pct: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), nullable=False, default=Decimal("0.000")
    )
    output_cgst_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    output_sgst_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    output_igst_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    input_cgst_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    input_sgst_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    input_igst_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_reverse_charge_eligible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class ArNumberSequence(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Gapless per-series, per-FY AR serial counter with monotonic `last_issued_date` (A18)."""

    __tablename__ = "ar_number_sequences"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "doc_type",
            "series_prefix",
            "fiscal_year_id",
            name="uq_ar_number_sequences_tenant_series_fy",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "fiscal_year_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            name="fk_ar_number_sequences_tenant_fy",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "doc_type IN ('invoice', 'credit_note', 'debit_note')",
            name="doc_type_valid",
        ),
        CheckConstraint("length(series_prefix) BETWEEN 1 AND 4", name="series_prefix_len"),
        CheckConstraint("length(fy_short_code) = 4", name="fy_short_code_len"),
        CheckConstraint("last_number >= 1 AND last_number <= 999999", name="last_number_range"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    doc_type: Mapped[str] = mapped_column(String(24), nullable=False)
    series_prefix: Mapped[str] = mapped_column(String(4), nullable=False)
    fiscal_year_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    fy_short_code: Mapped[str] = mapped_column(String(4), nullable=False)
    last_number: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    last_issued_date: Mapped[date] = mapped_column(Date, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ArInvoice(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """AR Customer Invoice header with immutable legal/tax snapshots once issued."""

    __tablename__ = "ar_invoices"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_ar_invoices_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "fiscal_year_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            name="fk_ar_invoices_tenant_fy",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "fiscal_period_id"],
            ["fin_fiscal_periods.tenant_id", "fin_fiscal_periods.id"],
            name="fk_ar_invoices_tenant_period",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_ar_invoices_tenant_je",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "reversal_journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_ar_invoices_tenant_rev_je",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "sales_order_id"],
            ["sales_orders.tenant_id", "sales_orders.id"],
            name="fk_ar_invoices_tenant_so",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "branch_id"],
            ["branches.tenant_id", "branches.id"],
            name="fk_ar_invoices_tenant_branch",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "crm_account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_ar_invoices_tenant_account",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "contact_id"],
            ["crm_contacts.tenant_id", "crm_contacts.id"],
            name="fk_ar_invoices_tenant_contact",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "creator_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ar_invoices_tenant_creator",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "issued_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ar_invoices_tenant_issuer",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "voided_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ar_invoices_tenant_voider",
            ondelete="RESTRICT",
        ),
        CheckConstraint("status IN ('draft', 'issued', 'void')", name="status_valid"),
        CheckConstraint("length(series_prefix) BETWEEN 1 AND 4", name="series_prefix_len"),
        CheckConstraint(
            "invoice_number IS NULL OR (length(invoice_number) BETWEEN 1 AND 16)",
            name="invoice_number_len",
        ),
        CheckConstraint("due_date >= invoice_date", name="due_date_valid"),
        CheckConstraint("length(currency) = 3 AND currency = upper(currency)", name="currency_iso"),
        CheckConstraint(
            "supply_type IN ('intra_state', 'inter_state', 'non_gst')",
            name="supply_type_valid",
        ),
        CheckConstraint("price_mode IN ('exclusive', 'inclusive')", name="price_mode_valid"),
        CheckConstraint("taxable_subtotal >= 0", name="taxable_subtotal_non_neg"),
        CheckConstraint("discount_total >= 0", name="discount_total_non_neg"),
        CheckConstraint(
            "cgst_total >= 0 AND sgst_total >= 0 AND igst_total >= 0",
            name="tax_components_non_neg",
        ),
        CheckConstraint("tax_total = cgst_total + sgst_total + igst_total", name="tax_total_eq"),
        CheckConstraint(
            "round_off_amount >= -0.49 AND round_off_amount <= 0.50",
            name="round_off_range",
        ),
        CheckConstraint(
            "grand_total = taxable_subtotal + tax_total + round_off_amount",
            name="grand_total_eq",
        ),
        CheckConstraint(
            "grand_total >= 0 AND grand_total <= 999999999999999.99",
            name="grand_total_range",
        ),
        CheckConstraint("amount_paid >= 0", name="amount_paid_non_neg"),
        CheckConstraint("supply_type <> 'intra_state' OR igst_total = 0", name="intra_no_igst"),
        CheckConstraint(
            "supply_type <> 'inter_state' OR (cgst_total = 0 AND sgst_total = 0)",
            name="inter_no_cgst_sgst",
        ),
        CheckConstraint(
            "(status = 'draft' AND invoice_number IS NULL) OR "
            "(status IN ('issued', 'void') AND invoice_number IS NOT NULL "
            "AND issued_at IS NOT NULL AND journal_entry_id IS NOT NULL "
            "AND grand_total > 0 AND deleted_at IS NULL)",
            name="issued_invariants",
        ),
        CheckConstraint(
            "status <> 'void' OR (void_date IS NOT NULL AND voided_at IS NOT NULL "
            "AND reversal_journal_entry_id IS NOT NULL AND void_date >= invoice_date)",
            name="void_invariants",
        ),
        CheckConstraint(
            "einvoice_status IS NULL OR einvoice_status IN "
            "('pending', 'generated', 'cancelled', 'not_applicable')",
            name="einvoice_status_valid",
        ),
        CheckConstraint("notes IS NULL OR length(notes) <= 10000", name="notes_len"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "uq_ar_invoices_tenant_number",
            "tenant_id",
            "invoice_number",
            unique=True,
            postgresql_where=text("invoice_number IS NOT NULL"),
            sqlite_where=text("invoice_number IS NOT NULL"),
        ),
        Index(
            "ix_ar_invoices_tenant_status_date",
            "tenant_id",
            "status",
            "invoice_date",
        ),
        Index("ix_ar_invoices_tenant_account", "tenant_id", "crm_account_id"),
        Index("ix_ar_invoices_tenant_so", "tenant_id", "sales_order_id"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    invoice_number: Mapped[str | None] = mapped_column(String(16), nullable=True)
    series_prefix: Mapped[str] = mapped_column(String(4), nullable=False, default="INV")
    fiscal_year_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    fiscal_period_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    reversal_journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    sales_order_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    branch_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    crm_account_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    contact_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=InvoiceStatus.DRAFT.value
    )
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    supply_type: Mapped[str] = mapped_column(String(24), nullable=False)
    price_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default=InvoicePriceMode.EXCLUSIVE.value
    )
    is_b2b: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reverse_charge: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    place_of_supply_rule: Mapped[str | None] = mapped_column(String(32), nullable=True)
    place_of_supply_state_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    place_of_supply_override_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Immutable party snapshots (frozen on /issue)
    supplier_legal_name_snapshot: Mapped[str | None] = mapped_column(String(160), nullable=True)
    supplier_gstin_snapshot: Mapped[str | None] = mapped_column(String(15), nullable=True)
    supplier_state_code_snapshot: Mapped[str | None] = mapped_column(String(2), nullable=True)
    supplier_address_snapshot: Mapped[dict[str, object] | None] = mapped_column(
        JSONBType, nullable=True
    )
    customer_name_snapshot: Mapped[str | None] = mapped_column(String(160), nullable=True)
    customer_gstin_snapshot: Mapped[str | None] = mapped_column(String(64), nullable=True)
    customer_tax_reg_type_snapshot: Mapped[str | None] = mapped_column(String(24), nullable=True)
    customer_state_code_snapshot: Mapped[str | None] = mapped_column(String(16), nullable=True)
    billing_address_snapshot: Mapped[dict[str, object] | None] = mapped_column(
        JSONBType, nullable=True
    )
    shipping_address_snapshot: Mapped[dict[str, object] | None] = mapped_column(
        JSONBType, nullable=True
    )

    # Totals
    taxable_subtotal: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    discount_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    cgst_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    sgst_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    igst_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    tax_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    round_off_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    grand_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    amount_paid: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )

    # Deferred e-invoicing / e-way bill columns (nullable only)
    einvoice_irn: Mapped[str | None] = mapped_column(String(64), nullable=True)
    einvoice_ack_no: Mapped[str | None] = mapped_column(String(32), nullable=True)
    einvoice_ack_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    einvoice_signed_qr: Mapped[str | None] = mapped_column(Text, nullable=True)
    einvoice_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    eway_bill_number: Mapped[str | None] = mapped_column(String(20), nullable=True)
    eway_bill_valid_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Lifecycle & concurrency
    creator_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    issued_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    void_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    voided_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    void_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    closed_period_override_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class ArInvoiceLine(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Line item belonging to an AR invoice."""

    __tablename__ = "ar_invoice_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_ar_invoice_lines_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "invoice_id",
            "line_number",
            name="uq_ar_invoice_lines_tenant_inv_line",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "invoice_id"],
            ["ar_invoices.tenant_id", "ar_invoices.id"],
            name="fk_ar_invoice_lines_tenant_invoice",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "sales_order_line_id"],
            ["sales_order_lines.tenant_id", "sales_order_lines.id"],
            name="fk_ar_invoice_lines_tenant_so_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_ar_invoice_lines_tenant_product",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "revenue_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_ar_invoice_lines_tenant_rev_acct",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "tax_rate_id"],
            ["fin_tax_rates.tenant_id", "fin_tax_rates.id"],
            name="fk_ar_invoice_lines_tenant_tax_rate",
            ondelete="RESTRICT",
        ),
        CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        CheckConstraint("product_type_snapshot IN ('good', 'service')", name="product_type_valid"),
        CheckConstraint("quantity > 0 AND quantity <= 1000000", name="quantity_range"),
        CheckConstraint("unit_price >= 0 AND unit_price <= 9999999.9999", name="unit_price_range"),
        CheckConstraint("discount_pct >= 0 AND discount_pct <= 100", name="discount_pct_range"),
        CheckConstraint(
            "taxable_amount >= 0 AND tax_amount >= 0 AND line_total = taxable_amount + tax_amount",
            name="totals_identity",
        ),
        CheckConstraint(
            "tax_amount = cgst_amount + sgst_amount + igst_amount",
            name="tax_split_identity",
        ),
        Index("ix_ar_invoice_lines_tenant_so_line", "tenant_id", "sales_order_line_id"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    sales_order_line_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    product_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    revenue_account_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    tax_rate_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    sku_snapshot: Mapped[str | None] = mapped_column(String(64), nullable=True)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    product_type_snapshot: Mapped[str] = mapped_column(String(24), nullable=False, default="good")
    hsn_sac_code_snapshot: Mapped[str | None] = mapped_column(String(8), nullable=True)
    unit_of_measure: Mapped[str] = mapped_column(String(32), nullable=False, default="unit")
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    discount_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00")
    )
    line_gross: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    taxable_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    tax_regime_snapshot: Mapped[str] = mapped_column(String(24), nullable=False, default="non_gst")
    tax_rate_pct_snapshot: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), nullable=False, default=Decimal("0.000")
    )
    cgst_rate_pct_snapshot: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), nullable=False, default=Decimal("0.000")
    )
    sgst_rate_pct_snapshot: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), nullable=False, default=Decimal("0.000")
    )
    igst_rate_pct_snapshot: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), nullable=False, default=Decimal("0.000")
    )
    cgst_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    sgst_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    igst_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    tax_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)


class ArCreditDebitNote(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """AR Credit or Debit Note linked to an issued invoice (A2, A10, A13, A15)."""

    __tablename__ = "ar_credit_debit_notes"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_ar_cd_notes_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "original_invoice_id"],
            ["ar_invoices.tenant_id", "ar_invoices.id"],
            name="fk_ar_cd_notes_tenant_orig_invoice",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "fiscal_year_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            name="fk_ar_cd_notes_tenant_fy",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "fiscal_period_id"],
            ["fin_fiscal_periods.tenant_id", "fin_fiscal_periods.id"],
            name="fk_ar_cd_notes_tenant_period",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_ar_cd_notes_tenant_je",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "reversal_journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_ar_cd_notes_tenant_rev_je",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "crm_account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_ar_cd_notes_tenant_account",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "creator_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ar_cd_notes_tenant_creator",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "issued_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ar_cd_notes_tenant_issuer",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "voided_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ar_cd_notes_tenant_voider",
            ondelete="RESTRICT",
        ),
        CheckConstraint("note_type IN ('credit_note', 'debit_note')", name="note_type_valid"),
        CheckConstraint("status IN ('draft', 'issued', 'void')", name="status_valid"),
        CheckConstraint("length(series_prefix) BETWEEN 1 AND 4", name="series_prefix_len"),
        CheckConstraint(
            "note_number IS NULL OR (length(note_number) BETWEEN 1 AND 16)",
            name="note_number_len",
        ),
        CheckConstraint("length(currency) = 3 AND currency = upper(currency)", name="currency_iso"),
        CheckConstraint(
            "supply_type IN ('intra_state', 'inter_state', 'non_gst')",
            name="supply_type_valid",
        ),
        CheckConstraint(
            "reason_code IN ('sales_return', 'price_correction', 'deficient_service', "
            "'tax_correction', 'additional_charge', 'other')",
            name="reason_code_valid",
        ),
        CheckConstraint("taxable_subtotal >= 0", name="taxable_subtotal_non_neg"),
        CheckConstraint(
            "cgst_total >= 0 AND sgst_total >= 0 AND igst_total >= 0",
            name="tax_components_non_neg",
        ),
        CheckConstraint("tax_total = cgst_total + sgst_total + igst_total", name="tax_total_eq"),
        CheckConstraint(
            "round_off_amount >= -0.49 AND round_off_amount <= 0.50",
            name="round_off_range",
        ),
        CheckConstraint(
            "grand_total = taxable_subtotal + tax_total + round_off_amount",
            name="grand_total_eq",
        ),
        CheckConstraint(
            "grand_total >= 0 AND grand_total <= 999999999999999.99",
            name="grand_total_range",
        ),
        CheckConstraint("supply_type <> 'intra_state' OR igst_total = 0", name="intra_no_igst"),
        CheckConstraint(
            "supply_type <> 'inter_state' OR (cgst_total = 0 AND sgst_total = 0)",
            name="inter_no_cgst_sgst",
        ),
        CheckConstraint(
            "(status = 'draft' AND note_number IS NULL) OR "
            "(status IN ('issued', 'void') AND note_number IS NOT NULL "
            "AND issued_at IS NOT NULL AND journal_entry_id IS NOT NULL "
            "AND grand_total > 0 AND deleted_at IS NULL)",
            name="issued_invariants",
        ),
        CheckConstraint(
            "status <> 'void' OR (void_date IS NOT NULL AND voided_at IS NOT NULL "
            "AND reversal_journal_entry_id IS NOT NULL AND void_date >= note_date)",
            name="void_invariants",
        ),
        CheckConstraint("notes IS NULL OR length(notes) <= 10000", name="notes_len"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "uq_ar_cd_notes_tenant_number",
            "tenant_id",
            "note_number",
            unique=True,
            postgresql_where=text("note_number IS NOT NULL"),
            sqlite_where=text("note_number IS NOT NULL"),
        ),
        Index(
            "ix_ar_cd_notes_tenant_orig_invoice",
            "tenant_id",
            "original_invoice_id",
        ),
        Index(
            "ix_ar_cd_notes_tenant_status_date",
            "tenant_id",
            "status",
            "note_date",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    note_type: Mapped[str] = mapped_column(String(16), nullable=False)
    note_number: Mapped[str | None] = mapped_column(String(16), nullable=True)
    series_prefix: Mapped[str] = mapped_column(String(4), nullable=False)
    original_invoice_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    original_invoice_number_snapshot: Mapped[str] = mapped_column(String(16), nullable=False)
    original_invoice_date_snapshot: Mapped[date] = mapped_column(Date, nullable=False)
    fiscal_year_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    fiscal_period_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    reversal_journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    crm_account_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=InvoiceStatus.DRAFT.value
    )
    note_date: Mapped[date] = mapped_column(Date, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    supply_type: Mapped[str] = mapped_column(String(24), nullable=False)
    place_of_supply_rule: Mapped[str | None] = mapped_column(String(32), nullable=True)
    place_of_supply_state_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    reason_code: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_text: Mapped[str] = mapped_column(String(255), nullable=False)
    sec_34_time_limit_exceeded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    taxable_subtotal: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    cgst_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    sgst_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    igst_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    tax_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    round_off_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    grand_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    creator_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    issued_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    void_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    voided_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    void_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    closed_period_override_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class ArCreditDebitNoteLine(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Line item belonging to an AR Credit/Debit Note referencing `original_invoice_line_id`."""

    __tablename__ = "ar_credit_debit_note_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_ar_cd_note_lines_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "note_id",
            "line_number",
            name="uq_ar_cd_note_lines_tenant_note_line",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "note_id"],
            ["ar_credit_debit_notes.tenant_id", "ar_credit_debit_notes.id"],
            name="fk_ar_cd_note_lines_tenant_note",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "original_invoice_line_id"],
            ["ar_invoice_lines.tenant_id", "ar_invoice_lines.id"],
            name="fk_ar_cd_note_lines_tenant_orig_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "revenue_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_ar_cd_note_lines_tenant_acct",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "tax_rate_id"],
            ["fin_tax_rates.tenant_id", "fin_tax_rates.id"],
            name="fk_ar_cd_note_lines_tenant_tax_rate",
            ondelete="RESTRICT",
        ),
        CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        CheckConstraint("quantity > 0 AND quantity <= 1000000", name="quantity_range"),
        CheckConstraint("unit_price >= 0 AND unit_price <= 9999999.9999", name="unit_price_range"),
        CheckConstraint(
            "taxable_amount >= 0 AND tax_amount >= 0 AND line_total = taxable_amount + tax_amount",
            name="totals_identity",
        ),
        CheckConstraint(
            "tax_amount = cgst_amount + sgst_amount + igst_amount",
            name="tax_split_identity",
        ),
        Index(
            "ix_ar_cd_note_lines_tenant_orig_line",
            "tenant_id",
            "original_invoice_line_id",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    note_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    original_invoice_line_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    revenue_account_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    tax_rate_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    hsn_sac_code_snapshot: Mapped[str | None] = mapped_column(String(8), nullable=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    taxable_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    tax_regime_snapshot: Mapped[str] = mapped_column(String(24), nullable=False, default="non_gst")
    tax_rate_pct_snapshot: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), nullable=False, default=Decimal("0.000")
    )
    cgst_rate_pct_snapshot: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), nullable=False, default=Decimal("0.000")
    )
    sgst_rate_pct_snapshot: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), nullable=False, default=Decimal("0.000")
    )
    igst_rate_pct_snapshot: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), nullable=False, default=Decimal("0.000")
    )
    cgst_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    sgst_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    igst_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    tax_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
