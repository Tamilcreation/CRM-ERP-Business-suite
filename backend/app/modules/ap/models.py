"""SQLAlchemy 2.x models for Sub-Phase 3D-2b AP Bills, 3-Way Matching & Notes.

Buyer-perspective AP semantics (B1):
- Supplier Bill (`BILL-`): increases `2100 AP` (`Cr 2100`).
- AP Debit Note (`DNAP-`, `debit_note`): DECREASES `2100 AP` (`Dr 2100`).
- AP Credit Note (`CNAP-`, `credit_note`): INCREASES `2100 AP` (`Cr 2100`).
- Subledger balance = posted_bills + posted_credit_notes - posted_debit_notes.

Duplicate identity (B2):
- `supplier_invoice_fy_code` / `supplier_note_fy_code` are always NOT NULL and independent
  of GL posting `fiscal_year_id`.
"""

from __future__ import annotations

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


class ApSequenceDocType(StrEnum):
    """Per-FY sequential document counters for AP documents."""

    BILL = "bill"
    DEBIT_NOTE = "debit_note"
    CREDIT_NOTE = "credit_note"


class ApBillKind(StrEnum):
    """Linkage classification for a supplier bill."""

    PO_GRN = "po_grn"
    PO_SERVICE = "po_service"
    STANDALONE = "standalone"


class ApStandaloneClassification(StrEnum):
    """Explicit classification for standalone bills (B6)."""

    EXPENSE = "expense"
    SERVICE = "service"
    ASSET = "asset"
    LEGACY_PRE_CUTOVER_GOODS = "legacy_pre_cutover_goods"


class ApBillStatus(StrEnum):
    """Lifecycle states for supplier bills."""

    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    POSTED = "posted"
    VOID = "void"


class ApMatchStatus(StrEnum):
    """Three-way match verification status on supplier bills."""

    NOT_APPLICABLE = "not_applicable"
    MATCHED = "matched"
    MISMATCH_PENDING_OVERRIDE = "mismatch_pending_override"
    OVERRIDE_APPROVED = "override_approved"


class ApNoteType(StrEnum):
    """Buyer-perspective AP note direction (B1)."""

    DEBIT_NOTE = "debit_note"
    CREDIT_NOTE = "credit_note"


class ApNoteStatus(StrEnum):
    """Lifecycle states for AP debit and credit notes."""

    DRAFT = "draft"
    POSTED = "posted"
    VOID = "void"


class ApNoteReasonCode(StrEnum):
    """Reason classification for AP debit/credit adjustments."""

    PURCHASE_RETURN = "purchase_return"
    PRICE_CORRECTION = "price_correction"
    SHORT_SUPPLY = "short_supply"
    TAX_CORRECTION = "tax_correction"
    ADDITIONAL_CHARGE = "additional_charge"
    OTHER = "other"


class ItcEligibility(StrEnum):
    """Line-level GST Input Tax Credit eligibility."""

    ELIGIBLE = "eligible"
    INELIGIBLE = "ineligible"
    NOT_APPLICABLE = "not_applicable"


class ApNumberSequence(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Per-tenant, per-FY sequential AP document counter (`BILL-`, `DNAP-`, `CNAP-`)."""

    __tablename__ = "ap_number_sequences"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "doc_type",
            "series_prefix",
            "fiscal_year_id",
            name="uq_ap_number_sequences_tenant_series_fy",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "fiscal_year_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            name="fk_ap_number_sequences_tenant_fy",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "doc_type IN ('bill', 'credit_note', 'debit_note')",
            name="doc_type_valid",
        ),
        CheckConstraint("length(fy_short_code) = 4", name="fy_short_code_len"),
        CheckConstraint(
            "last_number >= 1 AND last_number <= 999999",
            name="last_number_range",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    doc_type: Mapped[str] = mapped_column(String(24), nullable=False)
    series_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    fiscal_year_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    fy_short_code: Mapped[str] = mapped_column(String(4), nullable=False)
    last_number: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    last_posted_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ApBill(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Supplier bill header with B2 duplicate identity, GST snapshots, and immutable posting."""

    __tablename__ = "ap_bills"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_ap_bills_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "supplier_id"],
            ["proc_suppliers.tenant_id", "proc_suppliers.id"],
            name="fk_ap_bills_tenant_supplier",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "purchase_order_id"],
            ["proc_purchase_orders.tenant_id", "proc_purchase_orders.id"],
            name="fk_ap_bills_tenant_po",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "branch_id"],
            ["branches.tenant_id", "branches.id"],
            name="fk_ap_bills_tenant_branch",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "supplier_invoice_fy_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            name="fk_ap_bills_tenant_inv_fy",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "fiscal_year_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            name="fk_ap_bills_tenant_fy",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "fiscal_period_id"],
            ["fin_fiscal_periods.tenant_id", "fin_fiscal_periods.id"],
            name="fk_ap_bills_tenant_period",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_ap_bills_tenant_je",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "reversal_journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_ap_bills_tenant_rev_je",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "creator_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ap_bills_tenant_creator",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "posted_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ap_bills_tenant_poster",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "voided_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ap_bills_tenant_voider",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "match_override_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ap_bills_tenant_match_overrider",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "bill_kind IN ('po_grn', 'po_service', 'standalone')",
            name="bill_kind_valid",
        ),
        CheckConstraint(
            "standalone_classification IS NULL OR standalone_classification IN "
            "('expense', 'service', 'asset', 'legacy_pre_cutover_goods')",
            name="standalone_class_valid",
        ),
        CheckConstraint(
            "(bill_kind = 'standalone' AND standalone_classification IS NOT NULL "
            "AND purchase_order_id IS NULL) OR "
            "(bill_kind IN ('po_grn', 'po_service') AND standalone_classification IS NULL "
            "AND purchase_order_id IS NOT NULL)",
            name="bill_kind_consistent",
        ),
        CheckConstraint(
            "standalone_classification <> 'legacy_pre_cutover_goods' OR "
            "(standalone_justification IS NOT NULL AND length(trim(standalone_justification)) > 0)",
            name="legacy_justification_req",
        ),
        CheckConstraint(
            "status IN ('draft', 'pending_approval', 'posted', 'void')",
            name="status_valid",
        ),
        CheckConstraint(
            "match_status IN ('not_applicable', 'matched', 'mismatch_pending_override', "
            "'override_approved')",
            name="match_status_valid",
        ),
        CheckConstraint(
            "supply_type IN ('intra_state', 'inter_state', 'non_gst')",
            name="supply_type_valid",
        ),
        CheckConstraint("price_mode IN ('exclusive', 'inclusive')", name="price_mode_valid"),
        CheckConstraint("reverse_charge = false", name="no_rcm_v1"),
        CheckConstraint(
            "length(trim(supplier_invoice_number)) > 0 "
            "AND length(trim(normalized_supplier_invoice_number)) > 0 "
            "AND normalized_supplier_invoice_number = "
            "upper(trim(normalized_supplier_invoice_number))",
            name="supplier_inv_no_norm",
        ),
        CheckConstraint(
            "length(trim(supplier_invoice_fy_code)) > 0",
            name="supplier_inv_fy_code_nn",
        ),
        CheckConstraint("due_date >= supplier_invoice_date", name="due_date_gte_inv_date"),
        CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="currency_iso",
        ),
        CheckConstraint(
            "round_off_amount >= -0.49 AND round_off_amount <= 0.50",
            name="round_off_range",
        ),
        CheckConstraint(
            "taxable_subtotal >= 0 AND discount_total >= 0 AND cgst_total >= 0 "
            "AND sgst_total >= 0 AND igst_total >= 0 AND tax_total >= 0 "
            "AND eligible_itc_total >= 0 AND ineligible_itc_total >= 0 "
            "AND grand_total >= 0 AND amount_paid >= 0 AND amount_paid <= grand_total",
            name="totals_non_negative",
        ),
        CheckConstraint(
            "status NOT IN ('posted', 'void') OR "
            "(bill_number IS NOT NULL AND fiscal_year_id IS NOT NULL "
            "AND fiscal_period_id IS NOT NULL AND journal_entry_id IS NOT NULL "
            "AND posted_at IS NOT NULL AND posted_by_membership_id IS NOT NULL "
            "AND grand_total > 0)",
            name="posted_fields_required",
        ),
        CheckConstraint(
            "status <> 'void' OR "
            "(void_date IS NOT NULL AND voided_at IS NOT NULL "
            "AND voided_by_membership_id IS NOT NULL AND void_reason IS NOT NULL "
            "AND reversal_journal_entry_id IS NOT NULL)",
            name="void_fields_required",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "uq_ap_bills_tenant_bill_number",
            "tenant_id",
            "bill_number",
            unique=True,
            postgresql_where=text("bill_number IS NOT NULL"),
            sqlite_where=text("bill_number IS NOT NULL"),
        ),
        Index(
            "uq_ap_bills_dup_supplier_inv_fy",
            "tenant_id",
            "supplier_id",
            "normalized_supplier_invoice_number",
            "supplier_invoice_fy_code",
            unique=True,
            postgresql_where=text("status <> 'void' AND deleted_at IS NULL"),
            sqlite_where=text("status <> 'void' AND deleted_at IS NULL"),
        ),
        Index(
            "ix_ap_bills_tenant_status_posting_date",
            "tenant_id",
            "status",
            "posting_date",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_ap_bills_tenant_supplier_status",
            "tenant_id",
            "supplier_id",
            "status",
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
    bill_number: Mapped[str | None] = mapped_column(String(20), nullable=True)
    series_prefix: Mapped[str] = mapped_column(String(16), nullable=False, default="BILL")
    bill_kind: Mapped[str] = mapped_column(String(24), nullable=False)
    standalone_classification: Mapped[str | None] = mapped_column(String(32), nullable=True)
    standalone_justification: Mapped[str | None] = mapped_column(String(500), nullable=True)
    supplier_invoice_number: Mapped[str] = mapped_column(String(64), nullable=False)
    normalized_supplier_invoice_number: Mapped[str] = mapped_column(String(64), nullable=False)
    supplier_invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    supplier_invoice_fy_code: Mapped[str] = mapped_column(String(16), nullable=False)
    supplier_invoice_fy_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    posting_date: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    supplier_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    purchase_order_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    branch_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    fiscal_year_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    fiscal_period_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    reversal_journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=ApBillStatus.DRAFT.value
    )
    match_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ApMatchStatus.NOT_APPLICABLE.value
    )
    match_override_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    match_override_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    match_override_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    supply_type: Mapped[str] = mapped_column(String(24), nullable=False)
    price_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="exclusive")
    reverse_charge: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    place_of_supply_state_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    place_of_supply_rule: Mapped[str | None] = mapped_column(String(32), nullable=True)
    place_of_supply_override_reason: Mapped[str | None] = mapped_column(String(250), nullable=True)
    supplier_name_snapshot: Mapped[str] = mapped_column(String(160), nullable=False)
    supplier_gstin_snapshot: Mapped[str | None] = mapped_column(String(15), nullable=True)
    supplier_state_code_snapshot: Mapped[str | None] = mapped_column(String(2), nullable=True)
    supplier_tax_reg_type_snapshot: Mapped[str | None] = mapped_column(String(32), nullable=True)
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
    eligible_itc_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    ineligible_itc_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    ppv_total: Mapped[Decimal] = mapped_column(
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
    creator_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    posted_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    void_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    voided_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    void_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    closed_period_override_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class ApBillLine(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Supplier bill line item with PO/GRN link, exact GRNI/PPV, and ITC snapshot."""

    __tablename__ = "ap_bill_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_ap_bill_lines_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "bill_id",
            "line_number",
            name="uq_ap_bill_lines_tenant_bill_line",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "bill_id"],
            ["ap_bills.tenant_id", "ap_bills.id"],
            name="fk_ap_bill_lines_tenant_bill",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "po_line_id"],
            ["proc_purchase_order_lines.tenant_id", "proc_purchase_order_lines.id"],
            name="fk_ap_bill_lines_tenant_po_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "grn_line_id"],
            ["proc_goods_receipt_lines.tenant_id", "proc_goods_receipt_lines.id"],
            name="fk_ap_bill_lines_tenant_grn_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["sales_products.tenant_id", "sales_products.id"],
            name="fk_ap_bill_lines_tenant_product",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "debit_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_ap_bill_lines_tenant_debit_acct",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "tax_rate_id"],
            ["fin_tax_rates.tenant_id", "fin_tax_rates.id"],
            name="fk_ap_bill_lines_tenant_tax_rate",
            ondelete="RESTRICT",
        ),
        CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        CheckConstraint("quantity > 0 AND quantity <= 1000000", name="quantity_range"),
        CheckConstraint("unit_price >= 0 AND unit_price <= 9999999.9999", name="unit_price_range"),
        CheckConstraint("discount_pct >= 0 AND discount_pct <= 100", name="discount_pct_range"),
        CheckConstraint(
            "grni_source IS NULL OR grni_source IN ('post_cutover', 'opening_seeded')",
            name="grni_source_valid",
        ),
        CheckConstraint(
            "itc_eligibility IN ('eligible', 'ineligible', 'not_applicable')",
            name="itc_eligibility_valid",
        ),
        CheckConstraint(
            "line_gross >= 0 AND discount_amount >= 0 AND taxable_amount >= 0 "
            "AND effective_unit_price >= 0 AND grni_amount >= 0 "
            "AND cgst_amount >= 0 AND sgst_amount >= 0 AND igst_amount >= 0 "
            "AND tax_amount >= 0 AND line_total >= 0",
            name="amounts_non_negative",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    bill_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    po_line_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    grn_line_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    product_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    debit_account_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    tax_rate_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    description: Mapped[str] = mapped_column(String(240), nullable=False)
    hsn_sac_code_snapshot: Mapped[str | None] = mapped_column(String(8), nullable=True)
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
    effective_unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    expected_unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    grni_source: Mapped[str | None] = mapped_column(String(24), nullable=True)
    grni_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    ppv_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    itc_eligibility: Mapped[str] = mapped_column(
        String(24), nullable=False, default=ItcEligibility.NOT_APPLICABLE.value
    )
    cgst_rate_pct_snapshot: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00")
    )
    sgst_rate_pct_snapshot: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00")
    )
    igst_rate_pct_snapshot: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00")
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


class ApCreditDebitNote(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Supplier AP debit/credit note header (B1 buyer perspective, B2 duplicate identity)."""

    __tablename__ = "ap_credit_debit_notes"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_ap_cd_notes_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "original_bill_id"],
            ["ap_bills.tenant_id", "ap_bills.id"],
            name="fk_ap_cd_notes_tenant_orig_bill",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "supplier_id"],
            ["proc_suppliers.tenant_id", "proc_suppliers.id"],
            name="fk_ap_cd_notes_tenant_supplier",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "supplier_note_fy_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            name="fk_ap_cd_notes_tenant_note_fy",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "fiscal_year_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            name="fk_ap_cd_notes_tenant_fy",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "fiscal_period_id"],
            ["fin_fiscal_periods.tenant_id", "fin_fiscal_periods.id"],
            name="fk_ap_cd_notes_tenant_period",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_ap_cd_notes_tenant_je",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "reversal_journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_ap_cd_notes_tenant_rev_je",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "creator_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ap_cd_notes_tenant_creator",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "posted_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ap_cd_notes_tenant_poster",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "voided_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_ap_cd_notes_tenant_voider",
            ondelete="RESTRICT",
        ),
        CheckConstraint("note_type IN ('debit_note', 'credit_note')", name="note_type_valid"),
        CheckConstraint("status IN ('draft', 'posted', 'void')", name="status_valid"),
        CheckConstraint(
            "reason_code IN ('purchase_return', 'price_correction', 'short_supply', "
            "'tax_correction', 'additional_charge', 'other')",
            name="reason_code_valid",
        ),
        CheckConstraint("restores_qty = false", name="never_restores_billable_qty"),
        CheckConstraint("reverse_charge = false", name="no_rcm_v1"),
        CheckConstraint(
            "length(trim(supplier_note_number)) > 0 "
            "AND length(trim(normalized_supplier_note_number)) > 0 "
            "AND normalized_supplier_note_number = upper(trim(normalized_supplier_note_number))",
            name="supplier_note_no_norm",
        ),
        CheckConstraint(
            "length(trim(supplier_note_fy_code)) > 0",
            name="supplier_note_fy_code_nn",
        ),
        CheckConstraint("length(currency) = 3 AND currency = upper(currency)", name="currency_iso"),
        CheckConstraint(
            "round_off_amount >= -0.49 AND round_off_amount <= 0.50",
            name="round_off_range",
        ),
        CheckConstraint(
            "taxable_subtotal >= 0 AND cgst_total >= 0 AND sgst_total >= 0 "
            "AND igst_total >= 0 AND tax_total >= 0 "
            "AND eligible_itc_total >= 0 AND ineligible_itc_total >= 0 AND grand_total >= 0",
            name="totals_non_negative",
        ),
        CheckConstraint(
            "status NOT IN ('posted', 'void') OR "
            "(note_number IS NOT NULL AND fiscal_year_id IS NOT NULL "
            "AND fiscal_period_id IS NOT NULL AND journal_entry_id IS NOT NULL "
            "AND posted_at IS NOT NULL AND posted_by_membership_id IS NOT NULL "
            "AND grand_total > 0)",
            name="posted_fields_required",
        ),
        CheckConstraint(
            "status <> 'void' OR "
            "(void_date IS NOT NULL AND voided_at IS NOT NULL "
            "AND voided_by_membership_id IS NOT NULL AND void_reason IS NOT NULL "
            "AND reversal_journal_entry_id IS NOT NULL)",
            name="void_fields_required",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "uq_ap_cd_notes_tenant_note_number",
            "tenant_id",
            "note_number",
            unique=True,
            postgresql_where=text("note_number IS NOT NULL"),
            sqlite_where=text("note_number IS NOT NULL"),
        ),
        Index(
            "uq_ap_cd_notes_dup_supplier_note_fy",
            "tenant_id",
            "supplier_id",
            "note_type",
            "normalized_supplier_note_number",
            "supplier_note_fy_code",
            unique=True,
            postgresql_where=text("status <> 'void' AND deleted_at IS NULL"),
            sqlite_where=text("status <> 'void' AND deleted_at IS NULL"),
        ),
        Index(
            "ix_ap_cd_notes_tenant_orig_bill",
            "tenant_id",
            "original_bill_id",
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
    note_number: Mapped[str | None] = mapped_column(String(20), nullable=True)
    series_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    note_type: Mapped[str] = mapped_column(String(24), nullable=False)
    original_bill_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    supplier_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    supplier_note_number: Mapped[str] = mapped_column(String(64), nullable=False)
    normalized_supplier_note_number: Mapped[str] = mapped_column(String(64), nullable=False)
    supplier_note_date: Mapped[date] = mapped_column(Date, nullable=False)
    supplier_note_fy_code: Mapped[str] = mapped_column(String(16), nullable=False)
    supplier_note_fy_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    posting_date: Mapped[date] = mapped_column(Date, nullable=False)
    fiscal_year_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    fiscal_period_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    reversal_journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=ApNoteStatus.DRAFT.value
    )
    reason_code: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_text: Mapped[str | None] = mapped_column(String(500), nullable=True)
    restores_qty: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reverse_charge: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    supply_type: Mapped[str] = mapped_column(String(24), nullable=False)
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
    eligible_itc_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    ineligible_itc_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    ppv_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    round_off_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    grand_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    creator_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    posted_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    void_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    voided_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    void_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    closed_period_override_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class ApCreditDebitNoteLine(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Line item under an AP debit or credit note with optional RTS settlement link (B5)."""

    __tablename__ = "ap_credit_debit_note_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_ap_cd_note_lines_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "note_id",
            "line_number",
            name="uq_ap_cd_note_lines_tenant_note_line",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "note_id"],
            ["ap_credit_debit_notes.tenant_id", "ap_credit_debit_notes.id"],
            name="fk_ap_cd_note_lines_tenant_note",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "original_bill_line_id"],
            ["ap_bill_lines.tenant_id", "ap_bill_lines.id"],
            name="fk_ap_cd_note_lines_tenant_orig_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "grn_reversal_line_id"],
            ["proc_goods_receipt_reversal_lines.tenant_id", "proc_goods_receipt_reversal_lines.id"],
            name="fk_ap_cd_note_lines_tenant_rts_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "offset_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_ap_cd_note_lines_tenant_offset_acct",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "tax_rate_id"],
            ["fin_tax_rates.tenant_id", "fin_tax_rates.id"],
            name="fk_ap_cd_note_lines_tenant_tax_rate",
            ondelete="RESTRICT",
        ),
        CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        CheckConstraint("quantity > 0 AND quantity <= 1000000", name="quantity_range"),
        CheckConstraint("unit_price >= 0 AND unit_price <= 9999999.9999", name="unit_price_range"),
        CheckConstraint(
            "itc_eligibility IN ('eligible', 'ineligible', 'not_applicable')",
            name="itc_eligibility_valid",
        ),
        CheckConstraint(
            "taxable_amount >= 0 AND grni_amount >= 0 "
            "AND cgst_amount >= 0 AND sgst_amount >= 0 AND igst_amount >= 0 "
            "AND tax_amount >= 0 AND line_total >= 0",
            name="amounts_non_negative",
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
    original_bill_line_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    grn_reversal_line_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    is_quantity_settlement: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    offset_account_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    tax_rate_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    description: Mapped[str] = mapped_column(String(240), nullable=False)
    hsn_sac_code_snapshot: Mapped[str | None] = mapped_column(String(8), nullable=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    taxable_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    grni_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    ppv_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    itc_eligibility: Mapped[str] = mapped_column(
        String(24), nullable=False, default=ItcEligibility.NOT_APPLICABLE.value
    )
    cgst_rate_pct_snapshot: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00")
    )
    sgst_rate_pct_snapshot: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00")
    )
    igst_rate_pct_snapshot: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00")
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
