"""SQLAlchemy 2.x models for Sub-Phase 3C Core Finance & General Ledger."""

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
    SmallInteger,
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


class FinSequenceDocType(StrEnum):
    """Document numbering sequence types for Finance GL."""

    JOURNAL_ENTRY = "journal_entry"


class AccountType(StrEnum):
    """Fundamental double-entry account classifications."""

    ASSET = "asset"
    LIABILITY = "liability"
    EQUITY = "equity"
    REVENUE = "revenue"
    EXPENSE = "expense"


class NormalBalance(StrEnum):
    """Normal debit or credit balance side for an account."""

    DEBIT = "debit"
    CREDIT = "credit"


class FiscalYearStatus(StrEnum):
    """Lifecycle states for a fiscal year."""

    OPEN = "open"
    CLOSED = "closed"


class FiscalPeriodStatus(StrEnum):
    """Lifecycle states for a monthly fiscal period."""

    OPEN = "open"
    SOFT_CLOSED = "soft_closed"
    HARD_CLOSED = "hard_closed"


class JournalEntryStatus(StrEnum):
    """Lifecycle states for a general ledger journal entry."""

    DRAFT = "draft"
    POSTED = "posted"
    REVERSED = "reversed"


class JournalSourceModule(StrEnum):
    """Origin module discriminator for journal entries."""

    MANUAL = "manual"
    OPENING_BALANCE = "opening_balance"
    SALES = "sales"
    INVENTORY = "inventory"
    PROCUREMENT = "procurement"
    AR = "ar"
    AP = "ap"
    PAYMENTS = "payments"


class PartnerType(StrEnum):
    """Optional sub-ledger party classification for future Phase 3D AR/AP reconciliation."""

    CRM_ACCOUNT = "crm_account"
    SUPPLIER = "supplier"


class FinNumberSequence(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Per-tenant, per-calendar-year sequential GL document counter."""

    __tablename__ = "fin_number_sequences"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "doc_type",
            "seq_year",
            name="uq_fin_number_sequences_tenant_type_year",
        ),
        CheckConstraint("doc_type IN ('journal_entry')", name="doc_type_valid"),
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


class FinAccount(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Hierarchical Chart of Accounts entry."""

    __tablename__ = "fin_accounts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_fin_accounts_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "parent_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_fin_accounts_tenant_parent",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "account_type IN ('asset', 'liability', 'equity', 'revenue', 'expense')",
            name="account_type_valid",
        ),
        CheckConstraint("normal_balance IN ('debit', 'credit')", name="normal_balance_valid"),
        CheckConstraint(
            "((is_contra = false) AND ("
            "(account_type IN ('asset', 'expense') AND normal_balance = 'debit') "
            "OR (account_type IN ('liability', 'equity', 'revenue') AND normal_balance = 'credit')"
            ")) OR "
            "((is_contra = true) AND ("
            "(account_type IN ('asset', 'expense') AND normal_balance = 'credit') "
            "OR (account_type IN ('liability', 'equity', 'revenue') AND normal_balance = 'debit')"
            "))",
            name="normal_balance_consistent",
        ),
        CheckConstraint(
            "parent_account_id IS NULL OR parent_account_id <> id",
            name="no_self_parent",
        ),
        CheckConstraint(
            "currency IS NULL OR (length(currency) = 3 AND currency = upper(currency))",
            name="currency_iso",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "uq_fin_accounts_tenant_lower_code",
            "tenant_id",
            text("lower(code)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_fin_accounts_tenant_type_active_code",
            "tenant_id",
            "account_type",
            "is_active",
            "code",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_fin_accounts_tenant_parent",
            "tenant_id",
            "parent_account_id",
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
    parent_account_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    account_type: Mapped[str] = mapped_column(String(24), nullable=False)
    account_subtype: Mapped[str | None] = mapped_column(String(40), nullable=True)
    normal_balance: Mapped[str] = mapped_column(String(8), nullable=False)
    is_contra: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_group: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class FinFiscalYear(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin):
    """Tenant-scoped fiscal year spanning exactly 12 monthly periods."""

    __tablename__ = "fin_fiscal_years"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_fin_fiscal_years_tenant_id_id"),
        CheckConstraint("end_date >= start_date", name="date_range_valid"),
        CheckConstraint("status IN ('open', 'closed')", name="status_valid"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "uq_fin_fiscal_years_tenant_lower_code",
            "tenant_id",
            text("lower(code)"),
            unique=True,
        ),
        Index("ix_fin_fiscal_years_tenant_dates", "tenant_id", "start_date", "end_date"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=FiscalYearStatus.OPEN.value
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class FinFiscalPeriod(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin):
    """Monthly accounting period governing journal entry posting eligibility."""

    __tablename__ = "fin_fiscal_periods"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_fin_fiscal_periods_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "fiscal_year_id",
            "period_number",
            name="uq_fin_fiscal_periods_tenant_fy_number",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "fiscal_year_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            name="fk_fin_fiscal_periods_tenant_fy",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "closed_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_fin_fiscal_periods_tenant_closed_by",
            ondelete="RESTRICT",
        ),
        CheckConstraint("period_number >= 1 AND period_number <= 12", name="period_number_range"),
        CheckConstraint("end_date >= start_date", name="date_range_valid"),
        CheckConstraint("status IN ('open', 'soft_closed', 'hard_closed')", name="status_valid"),
        CheckConstraint(
            "(status IN ('soft_closed', 'hard_closed') AND closed_at IS NOT NULL) "
            "OR status = 'open'",
            name="closed_fields_consistent",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "uq_fin_fiscal_periods_tenant_lower_code",
            "tenant_id",
            text("lower(code)"),
            unique=True,
        ),
        Index(
            "ix_fin_fiscal_periods_tenant_dates_status",
            "tenant_id",
            "start_date",
            "end_date",
            "status",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    fiscal_year_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    period_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=FiscalPeriodStatus.OPEN.value
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    reopened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reopen_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class FinJournalEntry(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Double-entry general ledger journal header."""

    __tablename__ = "fin_journal_entries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_fin_journal_entries_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "fiscal_period_id"],
            ["fin_fiscal_periods.tenant_id", "fin_fiscal_periods.id"],
            name="fk_fin_journal_entries_tenant_period",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "creator_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_fin_journal_entries_tenant_creator",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "posted_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_fin_journal_entries_tenant_posted_by",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "reverses_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_fin_journal_entries_tenant_reverses",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "reversed_by_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_fin_journal_entries_tenant_reversed_by",
            ondelete="RESTRICT",
        ),
        CheckConstraint("status IN ('draft', 'posted', 'reversed')", name="status_valid"),
        CheckConstraint("length(currency) = 3 AND currency = upper(currency)", name="currency_iso"),
        CheckConstraint(
            "total_debit >= 0 AND total_debit <= 999999999999999.99", name="total_debit_range"
        ),
        CheckConstraint(
            "total_credit >= 0 AND total_credit <= 999999999999999.99", name="total_credit_range"
        ),
        CheckConstraint(
            "source_module IN ("
            "'manual', 'opening_balance', 'sales', 'inventory', "
            "'procurement', 'ar', 'ap', 'payments')",
            name="source_module_valid",
        ),
        CheckConstraint(
            "(source_module IN ('manual', 'opening_balance') AND source_id IS NULL) OR "
            "(source_module IN ('sales', 'inventory', 'procurement', 'ar', 'ap', 'payments') "
            "AND source_type IS NOT NULL AND source_id IS NOT NULL AND source_event IS NOT NULL)",
            name="source_identity_consistent",
        ),
        CheckConstraint(
            "status NOT IN ('posted', 'reversed') OR "
            "(total_debit = total_credit AND total_debit > 0 "
            "AND posted_at IS NOT NULL AND posted_by_membership_id IS NOT NULL "
            "AND deleted_at IS NULL)",
            name="posted_invariants",
        ),
        CheckConstraint(
            "status <> 'reversed' OR reversed_by_entry_id IS NOT NULL",
            name="reversed_link_required",
        ),
        CheckConstraint(
            "reverses_entry_id IS NULL OR reverses_entry_id <> id", name="no_self_reversal"
        ),
        CheckConstraint("notes IS NULL OR length(notes) <= 10000", name="notes_len"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "uq_fin_journal_entries_tenant_number",
            "tenant_id",
            "entry_number",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_fin_journal_entries_source_posting",
            "tenant_id",
            "source_module",
            "source_type",
            "source_id",
            "source_event",
            unique=True,
            postgresql_where=text(
                "source_id IS NOT NULL AND status <> 'draft' "
                "AND reverses_entry_id IS NULL AND deleted_at IS NULL"
            ),
            sqlite_where=text(
                "source_id IS NOT NULL AND status <> 'draft' "
                "AND reverses_entry_id IS NULL AND deleted_at IS NULL"
            ),
        ),
        Index(
            "uq_fin_journal_entries_single_reversal",
            "tenant_id",
            "reverses_entry_id",
            unique=True,
            postgresql_where=text("reverses_entry_id IS NOT NULL"),
            sqlite_where=text("reverses_entry_id IS NOT NULL"),
        ),
        Index(
            "ix_fin_journal_entries_tenant_report",
            "tenant_id",
            "status",
            "currency",
            "posting_date",
        ),
        Index(
            "ix_fin_journal_entries_tenant_period_status",
            "tenant_id",
            "fiscal_period_id",
            "status",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    entry_number: Mapped[str] = mapped_column(String(32), nullable=False)
    fiscal_period_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    posting_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=JournalEntryStatus.DRAFT.value
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    total_debit: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    total_credit: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(100), nullable=True)
    source_module: Mapped[str] = mapped_column(
        String(32), nullable=False, default=JournalSourceModule.MANUAL.value
    )
    source_type: Mapped[str | None] = mapped_column(String(48), nullable=True)
    source_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    source_event: Mapped[str | None] = mapped_column(String(48), nullable=True)
    creator_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    posted_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    reverses_entry_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    reversed_by_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    closed_period_override_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class FinJournalLine(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Individual debit or credit posting line inside a journal entry."""

    __tablename__ = "fin_journal_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_fin_journal_lines_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "journal_entry_id",
            "line_number",
            name="uq_fin_journal_lines_tenant_entry_line",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            name="fk_fin_journal_lines_tenant_entry",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_fin_journal_lines_tenant_account",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "branch_id"],
            ["branches.tenant_id", "branches.id"],
            name="fk_fin_journal_lines_tenant_branch",
            ondelete="RESTRICT",
        ),
        CheckConstraint("line_number >= 1 AND line_number <= 200", name="line_number_range"),
        CheckConstraint("length(currency) = 3 AND currency = upper(currency)", name="currency_iso"),
        CheckConstraint(
            "debit_amount >= 0 AND debit_amount <= 9999999999999.99", name="debit_amount_range"
        ),
        CheckConstraint(
            "credit_amount >= 0 AND credit_amount <= 9999999999999.99", name="credit_amount_range"
        ),
        CheckConstraint(
            "(debit_amount > 0 AND credit_amount = 0) OR (credit_amount > 0 AND debit_amount = 0)",
            name="exactly_one_side_positive",
        ),
        CheckConstraint(
            "partner_type IS NULL OR partner_type IN ('crm_account', 'supplier')",
            name="partner_type_valid",
        ),
        CheckConstraint(
            "(partner_type IS NULL AND partner_id IS NULL) "
            "OR (partner_type IS NOT NULL AND partner_id IS NOT NULL)",
            name="partner_pair_consistent",
        ),
        Index(
            "ix_fin_journal_lines_tenant_account_entry",
            "tenant_id",
            "account_id",
            "journal_entry_id",
        ),
        Index(
            "ix_fin_journal_lines_tenant_partner",
            "tenant_id",
            "partner_type",
            "partner_id",
            postgresql_where=text("partner_id IS NOT NULL"),
            sqlite_where=text("partner_id IS NOT NULL"),
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    journal_entry_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    account_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    branch_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    debit_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    credit_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    memo: Mapped[str | None] = mapped_column(String(255), nullable=True)
    partner_type: Mapped[str | None] = mapped_column(String(24), nullable=True)
    partner_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
