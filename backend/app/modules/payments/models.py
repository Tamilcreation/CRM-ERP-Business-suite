"""SQLAlchemy 2.x models for Phase 3D-3a Payments, Customer Receipts, and Advances."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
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
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from app.common.models import Base, TenantScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin

_JSON_TYPE = JSON().with_variant(JSONB(), "postgresql")


class PaymentDirection(StrEnum):
    """Payment flow direction (only `receipt` writes are enabled in Phase 3D-3a)."""

    RECEIPT = "receipt"
    SUPPLIER_PAYMENT = "supplier_payment"


class PaymentAccountKind(StrEnum):
    """Physical settlement account classification."""

    CASH = "cash"
    BANK = "bank"


class PaymentMethod(StrEnum):
    """Supported settlement recording instruments."""

    CASH = "cash"
    BANK_TRANSFER = "bank_transfer"
    UPI = "upi"
    CARD = "card"
    CHEQUE = "cheque"


class PaymentStatus(StrEnum):
    """Mutable lifecycle status of a payment header."""

    DRAFT = "draft"
    SUBMITTED = "submitted"
    POSTED = "posted"
    REVERSED = "reversed"
    CANCELLED = "cancelled"


class PaymentEventKind(StrEnum):
    """Immutable financial event classifications for a payment."""

    POST = "post"
    APPLY = "apply"
    UNAPPLY = "unapply"
    REVERSE = "reverse"


class AllocationKind(StrEnum):
    """Direction of an allocation row."""

    APPLY = "apply"
    UNAPPLY = "unapply"


class FinPaymentNumberSequence(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Per-tenant, per-direction, per-FY sequential payment document counter."""

    __tablename__ = "fin_payment_number_sequences"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "direction",
            "fy_code",
            name="uq_fin_payment_seq_tenant_dir_fy",
        ),
        CheckConstraint(
            "direction IN ('receipt', 'supplier_payment')",
            name="fin_payment_seq_dir_valid",
        ),
        CheckConstraint("last_number >= 1", name="fin_payment_seq_last_pos"),
    )

    direction: Mapped[str] = mapped_column(String(24), nullable=False)
    fy_code: Mapped[str] = mapped_column(String(16), nullable=False)
    last_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class FinPaymentAccount(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """Tenant cash or bank account mapping tied to one postable GL leaf account."""

    __tablename__ = "fin_payment_accounts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_fin_payment_accounts_tenant_id"),
        UniqueConstraint("tenant_id", "gl_account_id", name="uq_fin_payment_accounts_tenant_gl"),
        ForeignKeyConstraint(
            ["tenant_id", "gl_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            ondelete="RESTRICT",
            name="fk_fin_payment_accounts_tenant_gl",
        ),
        CheckConstraint("account_kind IN ('cash', 'bank')", name="fin_pay_acct_kind_valid"),
        CheckConstraint("version >= 1", name="fin_pay_acct_version_pos"),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="fin_pay_acct_eff_range",
        ),
        Index("ix_fin_payment_accounts_tenant_active", "tenant_id", "is_active"),
    )

    gl_account_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    account_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    masked_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    method_allowlist: Mapped[list[str]] = mapped_column(_JSON_TYPE, nullable=False, default=list)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)


class FinBankMovement(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Permanent cross-direction physical bank movement identity claim (Section 4.1).

    `UNIQUE(tenant_id, physical_bank_account_id, canonical_transaction_id)` excludes
    direction, party, amount, date, channel, and command key so a real bank movement
    can never be claimed twice — even across directions or after reversal.
    """

    __tablename__ = "fin_bank_movements"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_fin_bank_movements_tenant_id"),
        UniqueConstraint(
            "tenant_id",
            "physical_bank_account_id",
            "canonical_transaction_id",
            name="uq_fin_bank_movements_identity",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "physical_bank_account_id"],
            ["fin_payment_accounts.tenant_id", "fin_payment_accounts.id"],
            ondelete="RESTRICT",
            name="fk_fin_bank_movements_tenant_acct",
        ),
        CheckConstraint(
            "length(trim(canonical_transaction_id)) >= 1",
            name="fin_bank_movements_canon_nonempty",
        ),
        Index(
            "ix_fin_bank_movements_tenant_acct",
            "tenant_id",
            "physical_bank_account_id",
        ),
    )

    physical_bank_account_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    canonical_transaction_id: Mapped[str] = mapped_column(String(120), nullable=False)
    raw_transaction_id: Mapped[str] = mapped_column(String(120), nullable=False)
    created_by_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FinPayment(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """Shared payment header for customer receipts (3D-3a) and supplier payments (3D-3b)."""

    __tablename__ = "fin_payments"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_fin_payments_tenant_id"),
        ForeignKeyConstraint(
            ["tenant_id", "payment_account_id"],
            ["fin_payment_accounts.tenant_id", "fin_payment_accounts.id"],
            ondelete="RESTRICT",
            name="fk_fin_payments_tenant_pay_acct",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "advance_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            ondelete="RESTRICT",
            name="fk_fin_payments_tenant_adv_acct",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "crm_account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            ondelete="RESTRICT",
            name="fk_fin_payments_tenant_crm_acct",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "supplier_id"],
            ["proc_suppliers.tenant_id", "proc_suppliers.id"],
            ondelete="RESTRICT",
            name="fk_fin_payments_tenant_supplier",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "bank_movement_id"],
            ["fin_bank_movements.tenant_id", "fin_bank_movements.id"],
            ondelete="RESTRICT",
            name="fk_fin_payments_tenant_bank_mvt",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "fiscal_year_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            ondelete="RESTRICT",
            name="fk_fin_payments_tenant_fy",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "fiscal_period_id"],
            ["fin_fiscal_periods.tenant_id", "fin_fiscal_periods.id"],
            ondelete="RESTRICT",
            name="fk_fin_payments_tenant_period",
        ),
        CheckConstraint(
            "direction IN ('receipt', 'supplier_payment')",
            name="fin_payments_dir_valid",
        ),
        CheckConstraint(
            "(direction = 'receipt' AND crm_account_id IS NOT NULL AND supplier_id IS NULL) "
            "OR (direction = 'supplier_payment' AND supplier_id IS NOT NULL "
            "AND crm_account_id IS NULL)",
            name="fin_payments_party_xor",
        ),
        CheckConstraint(
            "method IN ('cash', 'bank_transfer', 'upi', 'card', 'cheque')",
            name="fin_payments_method_valid",
        ),
        CheckConstraint(
            "status IN ('draft', 'submitted', 'posted', 'reversed', 'cancelled')",
            name="fin_payments_status_valid",
        ),
        CheckConstraint(
            "gross_amount > 0 AND gross_amount <= 999999999999999.99",
            name="fin_payments_gross_pos",
        ),
        CheckConstraint("version >= 1", name="fin_payments_version_pos"),
        CheckConstraint(
            "status <> 'posted' OR payment_number IS NOT NULL",
            name="fin_payments_posted_has_number",
        ),
        Index(
            "uq_fin_payments_tenant_number",
            "tenant_id",
            "payment_number",
            unique=True,
            postgresql_where=text("payment_number IS NOT NULL"),
            sqlite_where=text("payment_number IS NOT NULL"),
        ),
        Index(
            "uq_fin_payments_tenant_bank_mvt",
            "tenant_id",
            "bank_movement_id",
            unique=True,
            postgresql_where=text("bank_movement_id IS NOT NULL"),
            sqlite_where=text("bank_movement_id IS NOT NULL"),
        ),
        Index(
            "uq_fin_payments_tenant_cash_voucher",
            "tenant_id",
            "payment_account_id",
            "cash_voucher_no",
            unique=True,
            postgresql_where=text(
                "cash_voucher_no IS NOT NULL AND status IN ('posted', 'reversed')"
            ),
            sqlite_where=text(
                "cash_voucher_no IS NOT NULL AND status IN ('posted', 'reversed')"
            ),
        ),
        Index("ix_fin_payments_tenant_party_date", "tenant_id", "crm_account_id", "effective_date"),
        Index(
            "ix_fin_payments_tenant_supplier_date",
            "tenant_id",
            "supplier_id",
            "effective_date",
        ),
        Index("ix_fin_payments_tenant_dir_status", "tenant_id", "direction", "status"),
        Index("ix_fin_payments_tenant_norm_ref", "tenant_id", "normalized_reference"),
    )

    direction: Mapped[str] = mapped_column(String(24), nullable=False)
    crm_account_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    payment_account_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    advance_account_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    gross_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    method: Mapped[str] = mapped_column(String(24), nullable=False)
    raw_reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    normalized_reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    canonical_transaction_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    evidence_ref: Mapped[str | None] = mapped_column(String(240), nullable=True)
    cash_voucher_no: Mapped[str | None] = mapped_column(String(80), nullable=True)
    bank_movement_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    memo: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=PaymentStatus.DRAFT.value
    )
    payment_number: Mapped[str | None] = mapped_column(String(40), nullable=True)
    fy_code: Mapped[str | None] = mapped_column(String(16), nullable=True)
    fiscal_year_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    fiscal_period_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    pending_initial_allocations: Mapped[list[dict[str, str]]] = mapped_column(
        _JSON_TYPE, nullable=False, default=list
    )
    maker_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    last_editor_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    submitted_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    posted_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reversed_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reversal_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    reversal_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class FinPaymentCommand(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Durable idempotent command ledger surviving hourly Redis/key cleanup (Section 4.2)."""

    __tablename__ = "fin_payment_commands"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_fin_payment_commands_tenant_id"),
        UniqueConstraint(
            "tenant_id",
            "actor_user_id",
            "operation",
            "idempotency_key",
            name="uq_fin_payment_commands_key",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "payment_id"],
            ["fin_payments.tenant_id", "fin_payments.id"],
            ondelete="RESTRICT",
            name="fk_fin_payment_commands_tenant_pay",
        ),
    )

    actor_user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    operation: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    payment_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    batch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    response_body: Mapped[dict[str, object]] = mapped_column(_JSON_TYPE, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FinPaymentEvent(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Immutable append-only financial event ledger for payments (post/apply/unapply/reverse)."""

    __tablename__ = "fin_payment_events"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_fin_payment_events_tenant_id"),
        UniqueConstraint(
            "tenant_id",
            "payment_id",
            "payment_sequence",
            name="uq_fin_payment_events_seq",
        ),
        UniqueConstraint(
            "tenant_id",
            "journal_entry_id",
            name="uq_fin_payment_events_je",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "payment_id"],
            ["fin_payments.tenant_id", "fin_payments.id"],
            ondelete="RESTRICT",
            name="fk_fin_payment_events_tenant_pay",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "journal_entry_id"],
            ["fin_journal_entries.tenant_id", "fin_journal_entries.id"],
            ondelete="RESTRICT",
            name="fk_fin_payment_events_tenant_je",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "original_event_id"],
            ["fin_payment_events.tenant_id", "fin_payment_events.id"],
            ondelete="RESTRICT",
            name="fk_fin_payment_events_tenant_orig",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "fiscal_year_id"],
            ["fin_fiscal_years.tenant_id", "fin_fiscal_years.id"],
            ondelete="RESTRICT",
            name="fk_fin_payment_events_tenant_fy",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "fiscal_period_id"],
            ["fin_fiscal_periods.tenant_id", "fin_fiscal_periods.id"],
            ondelete="RESTRICT",
            name="fk_fin_payment_events_tenant_period",
        ),
        CheckConstraint(
            "event_kind IN ('post', 'apply', 'unapply', 'reverse')",
            name="fin_pay_evt_kind_valid",
        ),
        CheckConstraint("payment_sequence >= 1", name="fin_pay_evt_seq_pos"),
        CheckConstraint("batch_ordinal >= 1", name="fin_pay_evt_ord_pos"),
        CheckConstraint(
            "(event_kind IN ('post', 'reverse') AND original_event_id IS NULL) OR "
            "(event_kind = 'apply' AND original_event_id IS NULL) OR "
            "(event_kind = 'unapply' AND original_event_id IS NOT NULL)",
            name="fin_pay_evt_orig_rule",
        ),
        Index(
            "uq_fin_payment_events_one_post",
            "tenant_id",
            "payment_id",
            unique=True,
            postgresql_where=text("event_kind = 'post'"),
            sqlite_where=text("event_kind = 'post'"),
        ),
        Index(
            "uq_fin_payment_events_one_reverse",
            "tenant_id",
            "payment_id",
            unique=True,
            postgresql_where=text("event_kind = 'reverse'"),
            sqlite_where=text("event_kind = 'reverse'"),
        ),
        Index(
            "uq_fin_payment_events_one_inverse",
            "tenant_id",
            "original_event_id",
            unique=True,
            postgresql_where=text("original_event_id IS NOT NULL"),
            sqlite_where=text("original_event_id IS NOT NULL"),
        ),
        Index("ix_fin_payment_events_tenant_date", "tenant_id", "effective_date"),
        Index("ix_fin_payment_events_tenant_batch", "tenant_id", "batch_id"),
    )

    payment_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    event_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    batch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    batch_ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    payment_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    advance_delta: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    journal_entry_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    original_event_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    command_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    fiscal_year_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    fiscal_period_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    account_snapshot: Mapped[dict[str, str]] = mapped_column(_JSON_TYPE, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FinPaymentAllocation(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Immutable append-only apply/unapply allocation row (exact full undo only)."""

    __tablename__ = "fin_payment_allocations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_fin_payment_allocations_tenant_id"),
        UniqueConstraint("tenant_id", "event_id", name="uq_fin_payment_allocations_event"),
        ForeignKeyConstraint(
            ["tenant_id", "event_id"],
            ["fin_payment_events.tenant_id", "fin_payment_events.id"],
            ondelete="RESTRICT",
            name="fk_fin_pay_alloc_tenant_event",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "payment_id"],
            ["fin_payments.tenant_id", "fin_payments.id"],
            ondelete="RESTRICT",
            name="fk_fin_pay_alloc_tenant_pay",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "invoice_id"],
            ["ar_invoices.tenant_id", "ar_invoices.id"],
            ondelete="RESTRICT",
            name="fk_fin_pay_alloc_tenant_inv",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "bill_id"],
            ["ap_bills.tenant_id", "ap_bills.id"],
            ondelete="RESTRICT",
            name="fk_fin_pay_alloc_tenant_bill",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "original_allocation_id"],
            ["fin_payment_allocations.tenant_id", "fin_payment_allocations.id"],
            ondelete="RESTRICT",
            name="fk_fin_pay_alloc_tenant_orig",
        ),
        CheckConstraint(
            "allocation_kind IN ('apply', 'unapply')",
            name="fin_pay_alloc_kind_valid",
        ),
        CheckConstraint(
            "(invoice_id IS NOT NULL AND bill_id IS NULL) OR "
            "(bill_id IS NOT NULL AND invoice_id IS NULL)",
            name="fin_pay_alloc_target_xor",
        ),
        CheckConstraint("amount > 0", name="fin_pay_alloc_amt_pos"),
        CheckConstraint(
            "(allocation_kind = 'apply' AND original_allocation_id IS NULL) OR "
            "(allocation_kind = 'unapply' AND original_allocation_id IS NOT NULL)",
            name="fin_pay_alloc_orig_rule",
        ),
        Index(
            "uq_fin_pay_alloc_one_undo",
            "tenant_id",
            "original_allocation_id",
            unique=True,
            postgresql_where=text("original_allocation_id IS NOT NULL"),
            sqlite_where=text("original_allocation_id IS NOT NULL"),
        ),
        Index("ix_fin_pay_alloc_tenant_inv", "tenant_id", "invoice_id"),
        Index("ix_fin_pay_alloc_tenant_bill", "tenant_id", "bill_id"),
        Index("ix_fin_pay_alloc_tenant_pay", "tenant_id", "payment_id"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    payment_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    allocation_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    bill_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    original_allocation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FinDocumentSettlementVersion(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Separate optimistic-lock settlement version without mutating issued AR/AP snapshots."""

    __tablename__ = "fin_document_settlement_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_fin_doc_settle_ver_tenant_id"),
        ForeignKeyConstraint(
            ["tenant_id", "invoice_id"],
            ["ar_invoices.tenant_id", "ar_invoices.id"],
            ondelete="RESTRICT",
            name="fk_fin_doc_settle_ver_tenant_inv",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "bill_id"],
            ["ap_bills.tenant_id", "ap_bills.id"],
            ondelete="RESTRICT",
            name="fk_fin_doc_settle_ver_tenant_bill",
        ),
        CheckConstraint(
            "target_kind IN ('invoice', 'bill')",
            name="fin_doc_settle_ver_kind_valid",
        ),
        CheckConstraint(
            "(target_kind = 'invoice' AND invoice_id IS NOT NULL AND bill_id IS NULL) OR "
            "(target_kind = 'bill' AND bill_id IS NOT NULL AND invoice_id IS NULL)",
            name="fin_doc_settle_ver_target_xor",
        ),
        CheckConstraint("settlement_version >= 0", name="fin_doc_settle_ver_nonneg"),
        Index(
            "uq_fin_doc_settle_ver_inv",
            "tenant_id",
            "invoice_id",
            unique=True,
            postgresql_where=text("invoice_id IS NOT NULL"),
            sqlite_where=text("invoice_id IS NOT NULL"),
        ),
        Index(
            "uq_fin_doc_settle_ver_bill",
            "tenant_id",
            "bill_id",
            unique=True,
            postgresql_where=text("bill_id IS NOT NULL"),
            sqlite_where=text("bill_id IS NOT NULL"),
        ),
    )

    target_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    bill_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    settlement_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
