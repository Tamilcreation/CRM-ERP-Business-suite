"""Reusable tenant-safe single-statement CTE engine for Historical AR & AP Aging.

Every query aggregates notes, allocations, advances, and GL totals in separate CTEs
to eliminate join multiplication and N+1 queries, and executes each report as one SQL
statement so PostgreSQL MVCC guarantees snapshot consistency across concurrent commits.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, cast
from uuid import UUID

from sqlalchemy import (
    Integer,
    and_,
    case,
    func,
    literal,
    or_,
    select,
    union,
)
from sqlalchemy import (
    cast as sa_cast,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from app.modules.aging.schemas import (
    AgingBucketLiteral,
    AgingDetailReportRead,
    AgingDocumentDetailRead,
    AgingDomainLiteral,
    AgingPartySummaryRead,
    AgingReconciliationBridgeRead,
    AgingSummaryReportRead,
    AgingTotalsRead,
)
from app.modules.ap.models import (
    ApBill,
    ApBillStatus,
    ApCreditDebitNote,
    ApNoteStatus,
    ApNoteType,
)
from app.modules.ar.models import ArCreditDebitNote, ArInvoice, InvoiceStatus, NoteType
from app.modules.ar.money import ZERO, round2
from app.modules.crm.common import escape_like_pattern
from app.modules.crm.models import CrmAccount
from app.modules.finance.models import (
    FinAccount,
    FinJournalEntry,
    FinJournalLine,
    JournalEntryStatus,
    JournalSourceModule,
)
from app.modules.payments.common import fmt2
from app.modules.payments.models import (
    AllocationKind,
    FinPayment,
    FinPaymentAllocation,
    FinPaymentEvent,
    PaymentDirection,
    PaymentStatus,
)
from app.modules.procurement.models import ProcSupplier

_OVERDUE_BUCKETS = ("1_30", "31_60", "61_90", "91_plus")
_REPORTABLE_JE_STATUSES = (JournalEntryStatus.POSTED.value, JournalEntryStatus.REVERSED.value)


def _to_dec(value: object) -> Decimal:
    if value is None:
        return ZERO
    if isinstance(value, Decimal):
        return round2(value)
    return round2(Decimal(str(value)))


def _to_int(value: object) -> int:
    if value is None:
        return 0
    return int(str(value))


def classify_aging_bucket(
    outstanding: Decimal,
    due_date: date | None,
    as_of_date: date,
) -> tuple[AgingBucketLiteral, int | None]:
    """Classify one document's signed balance into mutually exclusive aging buckets.

    - Negative balances are surfaced explicitly as `negative_balance` (never dropped).
    - Missing due dates are surfaced explicitly as `unclassified` (never `current`).
    - `days_overdue = max(0, (as_of_date - due_date).days)`.
    """
    amt = round2(outstanding)
    days_overdue: int | None = None
    if due_date is not None:
        diff = (as_of_date - due_date).days
        days_overdue = diff if diff > 0 else 0

    if amt < ZERO:
        return "negative_balance", days_overdue
    if due_date is None or days_overdue is None:
        return "unclassified", None
    if days_overdue == 0:
        return "current", 0
    if days_overdue <= 30:
        return "1_30", days_overdue
    if days_overdue <= 60:
        return "31_60", days_overdue
    if days_overdue <= 90:
        return "61_90", days_overdue
    return "91_plus", days_overdue


@dataclass(frozen=True, slots=True)
class _DomainSpec:
    domain: AgingDomainLiteral
    doc_tbl: Any
    doc_date_col: Any
    doc_number_col: Any
    doc_ext_ref_col: Any
    doc_party_col: Any
    doc_active_status: str
    note_tbl: Any
    note_orig_doc_col: Any
    note_date_col: Any
    note_active_status: str
    inc_note_type: str
    dec_note_type: str
    party_tbl: Any
    party_code_col: Any
    party_name_col: Any
    alloc_target_col: Any
    pay_party_col: Any
    pay_direction: str
    doc_source_module: str
    ctrl_is_debit_normal: bool
    adv_is_debit_normal: bool


_AR_SPEC = _DomainSpec(
    domain="ar",
    doc_tbl=ArInvoice,
    doc_date_col=ArInvoice.invoice_date,
    doc_number_col=ArInvoice.invoice_number,
    doc_ext_ref_col=None,
    doc_party_col=ArInvoice.crm_account_id,
    doc_active_status=InvoiceStatus.ISSUED.value,
    note_tbl=ArCreditDebitNote,
    note_orig_doc_col=ArCreditDebitNote.original_invoice_id,
    note_date_col=ArCreditDebitNote.note_date,
    note_active_status=InvoiceStatus.ISSUED.value,
    inc_note_type=NoteType.DEBIT_NOTE.value,
    dec_note_type=NoteType.CREDIT_NOTE.value,
    party_tbl=CrmAccount,
    party_code_col=None,
    party_name_col=CrmAccount.name,
    alloc_target_col=FinPaymentAllocation.invoice_id,
    pay_party_col=FinPayment.crm_account_id,
    pay_direction=PaymentDirection.RECEIPT.value,
    doc_source_module=JournalSourceModule.AR.value,
    ctrl_is_debit_normal=True,
    adv_is_debit_normal=False,
)

_AP_SPEC = _DomainSpec(
    domain="ap",
    doc_tbl=ApBill,
    doc_date_col=ApBill.posting_date,
    doc_number_col=ApBill.bill_number,
    doc_ext_ref_col=ApBill.supplier_invoice_number,
    doc_party_col=ApBill.supplier_id,
    doc_active_status=ApBillStatus.POSTED.value,
    note_tbl=ApCreditDebitNote,
    note_orig_doc_col=ApCreditDebitNote.original_bill_id,
    note_date_col=ApCreditDebitNote.posting_date,
    note_active_status=ApNoteStatus.POSTED.value,
    inc_note_type=ApNoteType.CREDIT_NOTE.value,
    dec_note_type=ApNoteType.DEBIT_NOTE.value,
    party_tbl=ProcSupplier,
    party_code_col=ProcSupplier.code,
    party_name_col=ProcSupplier.name,
    alloc_target_col=FinPaymentAllocation.bill_id,
    pay_party_col=FinPayment.supplier_id,
    pay_direction=PaymentDirection.SUPPLIER_PAYMENT.value,
    doc_source_module=JournalSourceModule.AP.value,
    ctrl_is_debit_normal=False,
    adv_is_debit_normal=True,
)


def _spec_for(domain: AgingDomainLiteral) -> _DomainSpec:
    return _AR_SPEC if domain == "ar" else _AP_SPEC


def _money_round(expr: ColumnElement[Any], dialect_name: str) -> ColumnElement[Any]:
    if dialect_name == "sqlite":
        return func.round(expr, 2)
    return expr


def _days_overdue_expr(
    due_date_col: ColumnElement[Any],
    as_of_date: date,
    dialect_name: str,
) -> ColumnElement[int]:
    if dialect_name == "postgresql":
        diff_expr: ColumnElement[Any] = literal(as_of_date) - due_date_col
    else:
        diff_expr = sa_cast(
            func.round(func.julianday(as_of_date.isoformat()) - func.julianday(due_date_col)),
            Integer,
        )
    return case(
        (due_date_col.is_(None), None),
        (diff_expr < 0, 0),
        else_=diff_expr,
    )


def _build_base_ctes(
    spec: _DomainSpec,
    *,
    tenant_id: UUID,
    as_of_date: date,
    dialect_name: str,
    party_id: UUID | None,
    bucket: AgingBucketLiteral | None,
    overdue_only: bool,
    q: str | None,
    search_doc_fields: bool,
) -> tuple[Any, Any, Any, Any]:
    """Return `(base_docs_cte, filtered_docs_cte, advances_cte, full_subledger_cte)`."""
    doc_tbl = spec.doc_tbl
    note_tbl = spec.note_tbl
    party_tbl = spec.party_tbl

    note_effective = and_(
        note_tbl.tenant_id == tenant_id,
        note_tbl.deleted_at.is_(None),
        spec.note_date_col <= as_of_date,
        or_(
            note_tbl.status == spec.note_active_status,
            and_(note_tbl.status == "void", note_tbl.void_date > as_of_date),
        ),
    )
    notes_cte = (
        select(
            spec.note_orig_doc_col.label("doc_id"),
            func.coalesce(
                func.sum(
                    case(
                        (note_tbl.note_type == spec.inc_note_type, note_tbl.grand_total),
                        else_=ZERO,
                    )
                ),
                ZERO,
            ).label("inc_notes"),
            func.coalesce(
                func.sum(
                    case(
                        (note_tbl.note_type == spec.dec_note_type, note_tbl.grand_total),
                        else_=ZERO,
                    )
                ),
                ZERO,
            ).label("dec_notes"),
        )
        .where(note_effective)
        .group_by(spec.note_orig_doc_col)
        .cte(f"{spec.domain}_aging_notes")
    )

    signed_alloc = case(
        (
            FinPaymentAllocation.allocation_kind == AllocationKind.APPLY.value,
            FinPaymentAllocation.amount,
        ),
        else_=-FinPaymentAllocation.amount,
    )
    allocs_cte = (
        select(
            spec.alloc_target_col.label("doc_id"),
            func.coalesce(func.sum(signed_alloc), ZERO).label("net_applied"),
        )
        .join(
            FinPaymentEvent,
            and_(
                FinPaymentEvent.tenant_id == FinPaymentAllocation.tenant_id,
                FinPaymentEvent.id == FinPaymentAllocation.event_id,
            ),
        )
        .where(
            FinPaymentAllocation.tenant_id == tenant_id,
            spec.alloc_target_col.is_not(None),
            FinPaymentEvent.effective_date <= as_of_date,
        )
        .group_by(spec.alloc_target_col)
        .cte(f"{spec.domain}_aging_allocs")
    )

    doc_effective = and_(
        doc_tbl.tenant_id == tenant_id,
        doc_tbl.deleted_at.is_(None),
        spec.doc_date_col <= as_of_date,
        or_(
            doc_tbl.status == spec.doc_active_status,
            and_(doc_tbl.status == "void", doc_tbl.void_date > as_of_date),
        ),
    )

    inc_col = func.coalesce(notes_cte.c.inc_notes, ZERO)
    dec_col = func.coalesce(notes_cte.c.dec_notes, ZERO)
    applied_col = func.coalesce(allocs_cte.c.net_applied, ZERO)
    outstanding_raw = _money_round(
        doc_tbl.grand_total + inc_col - dec_col - applied_col, dialect_name
    )
    days_col = _days_overdue_expr(doc_tbl.due_date, as_of_date, dialect_name)
    bucket_col = case(
        (outstanding_raw < ZERO, literal("negative_balance")),
        (doc_tbl.due_date.is_(None), literal("unclassified")),
        (days_col == 0, literal("current")),
        (days_col <= 30, literal("1_30")),
        (days_col <= 60, literal("31_60")),
        (days_col <= 90, literal("61_90")),
        else_=literal("91_plus"),
    )
    ext_ref_sel: ColumnElement[Any] = (
        spec.doc_ext_ref_col.label("external_reference")
        if spec.doc_ext_ref_col is not None
        else literal(None).label("external_reference")
    )
    party_code_sel: ColumnElement[Any] = (
        spec.party_code_col.label("party_code")
        if spec.party_code_col is not None
        else literal(None).label("party_code")
    )

    base_docs_cte = (
        select(
            doc_tbl.id.label("document_id"),
            spec.doc_number_col.label("document_number"),
            ext_ref_sel,
            spec.doc_party_col.label("party_id"),
            party_code_sel,
            spec.party_name_col.label("party_name"),
            spec.doc_date_col.label("accounting_date"),
            doc_tbl.due_date.label("due_date"),
            doc_tbl.currency.label("currency"),
            doc_tbl.grand_total.label("original_amount"),
            inc_col.label("increasing_notes_amount"),
            dec_col.label("decreasing_notes_amount"),
            applied_col.label("net_applied_amount"),
            outstanding_raw.label("outstanding_amount"),
            days_col.label("days_overdue"),
            bucket_col.label("bucket"),
        )
        .join(
            party_tbl,
            and_(
                party_tbl.tenant_id == doc_tbl.tenant_id,
                party_tbl.id == spec.doc_party_col,
            ),
        )
        .outerjoin(notes_cte, notes_cte.c.doc_id == doc_tbl.id)
        .outerjoin(allocs_cte, allocs_cte.c.doc_id == doc_tbl.id)
        .where(doc_effective, outstanding_raw != ZERO)
        .cte(f"{spec.domain}_aging_base_docs")
    )

    filt_conds: list[ColumnElement[bool]] = []
    if party_id is not None:
        filt_conds.append(base_docs_cte.c.party_id == party_id)
    if bucket is not None:
        filt_conds.append(base_docs_cte.c.bucket == bucket)
    if overdue_only:
        filt_conds.append(base_docs_cte.c.bucket.in_(_OVERDUE_BUCKETS))
    if q and q.strip():
        pat = escape_like_pattern(q.strip())
        search_exprs: list[ColumnElement[bool]] = [
            base_docs_cte.c.party_name.ilike(pat, escape="\\"),
        ]
        if spec.party_code_col is not None:
            search_exprs.append(base_docs_cte.c.party_code.ilike(pat, escape="\\"))
        if search_doc_fields:
            search_exprs.append(base_docs_cte.c.document_number.ilike(pat, escape="\\"))
            if spec.doc_ext_ref_col is not None:
                search_exprs.append(base_docs_cte.c.external_reference.ilike(pat, escape="\\"))
        filt_conds.append(or_(*search_exprs))

    filtered_docs_cte = (
        select(base_docs_cte).where(*filt_conds).cte(f"{spec.domain}_aging_filtered_docs")
        if filt_conds
        else base_docs_cte
    )

    adv_sum = _money_round(
        func.coalesce(func.sum(FinPaymentEvent.advance_delta), ZERO), dialect_name
    )
    advances_cte = (
        select(
            spec.pay_party_col.label("party_id"),
            adv_sum.label("unapplied_advance"),
        )
        .join(
            FinPayment,
            and_(
                FinPayment.tenant_id == FinPaymentEvent.tenant_id,
                FinPayment.id == FinPaymentEvent.payment_id,
            ),
        )
        .where(
            FinPaymentEvent.tenant_id == tenant_id,
            FinPayment.direction == spec.pay_direction,
            spec.pay_party_col.is_not(None),
            FinPayment.status.in_((PaymentStatus.POSTED.value, PaymentStatus.REVERSED.value)),
            FinPaymentEvent.effective_date <= as_of_date,
        )
        .group_by(spec.pay_party_col)
        .having(adv_sum != ZERO)
        .cte(f"{spec.domain}_aging_advances")
    )

    # Full subledger CTE detects hypothetical orphan notes not tied to an effective parent doc.
    doc_tot_sq = (
        select(func.coalesce(func.sum(doc_tbl.grand_total), ZERO))
        .where(doc_effective)
        .scalar_subquery()
    )
    note_inc_sq = (
        select(func.coalesce(func.sum(note_tbl.grand_total), ZERO))
        .where(note_effective, note_tbl.note_type == spec.inc_note_type)
        .scalar_subquery()
    )
    note_dec_sq = (
        select(func.coalesce(func.sum(note_tbl.grand_total), ZERO))
        .where(note_effective, note_tbl.note_type == spec.dec_note_type)
        .scalar_subquery()
    )
    alloc_tot_sq = (
        select(func.coalesce(func.sum(signed_alloc), ZERO))
        .join(
            FinPaymentEvent,
            and_(
                FinPaymentEvent.tenant_id == FinPaymentAllocation.tenant_id,
                FinPaymentEvent.id == FinPaymentAllocation.event_id,
            ),
        )
        .where(
            FinPaymentAllocation.tenant_id == tenant_id,
            spec.alloc_target_col.is_not(None),
            FinPaymentEvent.effective_date <= as_of_date,
        )
        .scalar_subquery()
    )
    full_subledger_cte = select(
        _money_round(doc_tot_sq + note_inc_sq - note_dec_sq - alloc_tot_sq, dialect_name).label(
            "full_subledger_total"
        )
    ).cte(f"{spec.domain}_aging_full_subledger")

    return base_docs_cte, filtered_docs_cte, advances_cte, full_subledger_cte


def _gl_totals_cte(
    *,
    name: str,
    tenant_id: UUID,
    account_id: UUID | None,
    as_of_date: date,
    is_debit_normal: bool,
    doc_source_module: str | None,
    dialect_name: str,
) -> Any:
    if account_id is None:
        return select(
            literal(ZERO).label("gl_mod"),
            literal(ZERO).label("gl_pay"),
            literal(ZERO).label("gl_other"),
        ).cte(name)

    signed = (
        FinJournalLine.debit_amount - FinJournalLine.credit_amount
        if is_debit_normal
        else FinJournalLine.credit_amount - FinJournalLine.debit_amount
    )
    mod_expr = (
        func.coalesce(
            func.sum(
                case((FinJournalEntry.source_module == doc_source_module, signed), else_=ZERO)
            ),
            ZERO,
        )
        if doc_source_module is not None
        else literal(ZERO)
    )
    pay_expr = func.coalesce(
        func.sum(
            case(
                (FinJournalEntry.source_module == JournalSourceModule.PAYMENTS.value, signed),
                else_=ZERO,
            )
        ),
        ZERO,
    )
    other_cond = (
        FinJournalEntry.source_module.not_in(
            (doc_source_module, JournalSourceModule.PAYMENTS.value)
        )
        if doc_source_module is not None
        else (FinJournalEntry.source_module != JournalSourceModule.PAYMENTS.value)
    )
    other_expr = func.coalesce(func.sum(case((other_cond, signed), else_=ZERO)), ZERO)

    return (
        select(
            _money_round(mod_expr, dialect_name).label("gl_mod"),
            _money_round(pay_expr, dialect_name).label("gl_pay"),
            _money_round(other_expr, dialect_name).label("gl_other"),
        )
        .select_from(FinJournalLine)
        .join(
            FinJournalEntry,
            and_(
                FinJournalEntry.tenant_id == FinJournalLine.tenant_id,
                FinJournalEntry.id == FinJournalLine.journal_entry_id,
            ),
        )
        .where(
            FinJournalLine.tenant_id == tenant_id,
            FinJournalLine.account_id == account_id,
            FinJournalEntry.deleted_at.is_(None),
            FinJournalEntry.status.in_(_REPORTABLE_JE_STATUSES),
            FinJournalEntry.posting_date <= as_of_date,
        )
        .cte(name)
    )


def _bucket_sum(docs_cte: Any, bucket_name: str, dialect_name: str) -> ColumnElement[Any]:
    return _money_round(
        func.coalesce(
            func.sum(
                case((docs_cte.c.bucket == bucket_name, docs_cte.c.outstanding_amount), else_=ZERO)
            ),
            ZERO,
        ),
        dialect_name,
    )


def _bucket_count(docs_cte: Any, bucket_name: str) -> ColumnElement[int]:
    return func.coalesce(
        func.sum(case((docs_cte.c.bucket == bucket_name, 1), else_=0)),
        0,
    )


async def run_aging_summary(
    session: AsyncSession,
    *,
    domain: AgingDomainLiteral,
    tenant_id: UUID,
    as_of_date: date,
    org_timezone: str,
    currency: str,
    control_account: FinAccount,
    advance_account: FinAccount | None,
    party_id: UUID | None = None,
    bucket: AgingBucketLiteral | None = None,
    overdue_only: bool = False,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> AgingSummaryReportRead:
    """Execute one single-statement CTE query for party summary + totals + optional GL bridge."""
    spec = _spec_for(domain)
    dialect_name = session.get_bind().dialect.name
    is_filtered = any(
        (party_id is not None, bucket is not None, overdue_only, bool(q and q.strip()))
    )
    bucket_or_overdue = bucket is not None or overdue_only

    base_docs_cte, filtered_docs_cte, advances_cte, full_subledger_cte = _build_base_ctes(
        spec,
        tenant_id=tenant_id,
        as_of_date=as_of_date,
        dialect_name=dialect_name,
        party_id=party_id,
        bucket=bucket,
        overdue_only=overdue_only,
        q=q,
        search_doc_fields=False,
    )

    doc_by_party_cte = (
        select(
            filtered_docs_cte.c.party_id,
            _bucket_sum(filtered_docs_cte, "current", dialect_name).label("current_amount"),
            _bucket_sum(filtered_docs_cte, "1_30", dialect_name).label("bucket_1_30_amount"),
            _bucket_sum(filtered_docs_cte, "31_60", dialect_name).label("bucket_31_60_amount"),
            _bucket_sum(filtered_docs_cte, "61_90", dialect_name).label("bucket_61_90_amount"),
            _bucket_sum(filtered_docs_cte, "91_plus", dialect_name).label("bucket_91_plus_amount"),
            _bucket_sum(filtered_docs_cte, "unclassified", dialect_name).label(
                "unclassified_amount"
            ),
            _bucket_sum(filtered_docs_cte, "negative_balance", dialect_name).label(
                "negative_balance_amount"
            ),
            _money_round(
                func.coalesce(func.sum(filtered_docs_cte.c.outstanding_amount), ZERO),
                dialect_name,
            ).label("total_outstanding"),
            func.count().label("document_count"),
            _bucket_count(filtered_docs_cte, "unclassified").label("unclassified_count"),
            _bucket_count(filtered_docs_cte, "negative_balance").label("negative_balance_count"),
            func.min(
                case(
                    (
                        filtered_docs_cte.c.outstanding_amount > ZERO,
                        filtered_docs_cte.c.due_date,
                    ),
                    else_=None,
                )
            ).label("oldest_due_date"),
        )
        .group_by(filtered_docs_cte.c.party_id)
        .cte(f"{domain}_aging_doc_by_party")
    )

    party_tbl = spec.party_tbl
    if bucket_or_overdue:
        party_ids_cte = select(doc_by_party_cte.c.party_id.label("party_id")).cte(
            f"{domain}_aging_party_ids"
        )
    else:
        adv_id_stmt = select(advances_cte.c.party_id.label("party_id")).where(
            advances_cte.c.party_id.is_not(None)
        )
        if party_id is not None:
            adv_id_stmt = adv_id_stmt.where(advances_cte.c.party_id == party_id)
        party_ids_cte = union(
            select(doc_by_party_cte.c.party_id.label("party_id")),
            adv_id_stmt,
        ).cte(f"{domain}_aging_party_ids")

    party_code_sel: ColumnElement[Any] = (
        spec.party_code_col.label("party_code")
        if spec.party_code_col is not None
        else literal(None).label("party_code")
    )
    party_conds: list[ColumnElement[bool]] = [party_tbl.tenant_id == tenant_id]
    if not bucket_or_overdue and q and q.strip():
        pat = escape_like_pattern(q.strip())
        q_exprs: list[ColumnElement[bool]] = [spec.party_name_col.ilike(pat, escape="\\")]
        if spec.party_code_col is not None:
            q_exprs.append(spec.party_code_col.ilike(pat, escape="\\"))
        party_conds.append(or_(*q_exprs))

    party_summary_cte = (
        select(
            party_ids_cte.c.party_id.label("party_id"),
            party_code_sel,
            spec.party_name_col.label("party_name"),
            func.coalesce(doc_by_party_cte.c.current_amount, ZERO).label("current_amount"),
            func.coalesce(doc_by_party_cte.c.bucket_1_30_amount, ZERO).label("bucket_1_30_amount"),
            func.coalesce(doc_by_party_cte.c.bucket_31_60_amount, ZERO).label(
                "bucket_31_60_amount"
            ),
            func.coalesce(doc_by_party_cte.c.bucket_61_90_amount, ZERO).label(
                "bucket_61_90_amount"
            ),
            func.coalesce(doc_by_party_cte.c.bucket_91_plus_amount, ZERO).label(
                "bucket_91_plus_amount"
            ),
            func.coalesce(doc_by_party_cte.c.unclassified_amount, ZERO).label(
                "unclassified_amount"
            ),
            func.coalesce(doc_by_party_cte.c.negative_balance_amount, ZERO).label(
                "negative_balance_amount"
            ),
            func.coalesce(doc_by_party_cte.c.total_outstanding, ZERO).label("total_outstanding"),
            func.coalesce(advances_cte.c.unapplied_advance, ZERO).label("unapplied_advance"),
            func.coalesce(doc_by_party_cte.c.document_count, 0).label("document_count"),
            func.coalesce(doc_by_party_cte.c.unclassified_count, 0).label("unclassified_count"),
            func.coalesce(doc_by_party_cte.c.negative_balance_count, 0).label(
                "negative_balance_count"
            ),
            doc_by_party_cte.c.oldest_due_date.label("oldest_due_date"),
        )
        .select_from(party_ids_cte)
        .join(party_tbl, party_tbl.id == party_ids_cte.c.party_id)
        .outerjoin(doc_by_party_cte, doc_by_party_cte.c.party_id == party_ids_cte.c.party_id)
        .outerjoin(advances_cte, advances_cte.c.party_id == party_ids_cte.c.party_id)
        .where(*party_conds)
        .cte(f"{domain}_aging_party_summary")
    )

    totals_cte = (
        select(
            func.count().label("tot_parties"),
            _money_round(
                func.coalesce(func.sum(party_summary_cte.c.current_amount), ZERO), dialect_name
            ).label("tot_current"),
            _money_round(
                func.coalesce(func.sum(party_summary_cte.c.bucket_1_30_amount), ZERO), dialect_name
            ).label("tot_1_30"),
            _money_round(
                func.coalesce(func.sum(party_summary_cte.c.bucket_31_60_amount), ZERO), dialect_name
            ).label("tot_31_60"),
            _money_round(
                func.coalesce(func.sum(party_summary_cte.c.bucket_61_90_amount), ZERO), dialect_name
            ).label("tot_61_90"),
            _money_round(
                func.coalesce(func.sum(party_summary_cte.c.bucket_91_plus_amount), ZERO),
                dialect_name,
            ).label("tot_91_plus"),
            _money_round(
                func.coalesce(func.sum(party_summary_cte.c.unclassified_amount), ZERO), dialect_name
            ).label("tot_unclass"),
            _money_round(
                func.coalesce(func.sum(party_summary_cte.c.negative_balance_amount), ZERO),
                dialect_name,
            ).label("tot_neg"),
            _money_round(
                func.coalesce(func.sum(party_summary_cte.c.total_outstanding), ZERO), dialect_name
            ).label("tot_outstanding"),
            _money_round(
                func.coalesce(func.sum(party_summary_cte.c.unapplied_advance), ZERO), dialect_name
            ).label("tot_advance"),
            func.coalesce(func.sum(party_summary_cte.c.document_count), 0).label("tot_doc_cnt"),
            func.coalesce(func.sum(party_summary_cte.c.unclassified_count), 0).label(
                "tot_unclass_cnt"
            ),
            func.coalesce(func.sum(party_summary_cte.c.negative_balance_count), 0).label(
                "tot_neg_cnt"
            ),
        )
        .select_from(party_summary_cte)
        .cte(f"{domain}_aging_totals")
    )

    paged_cte = (
        select(party_summary_cte)
        .order_by(party_summary_cte.c.party_name.asc(), party_summary_cte.c.party_id.asc())
        .limit(limit)
        .offset(offset)
        .cte(f"{domain}_aging_paged")
    )

    if not is_filtered:
        ctrl_gl_cte = _gl_totals_cte(
            name=f"{domain}_aging_ctrl_gl",
            tenant_id=tenant_id,
            account_id=control_account.id,
            as_of_date=as_of_date,
            is_debit_normal=spec.ctrl_is_debit_normal,
            doc_source_module=spec.doc_source_module,
            dialect_name=dialect_name,
        )
        adv_gl_cte = _gl_totals_cte(
            name=f"{domain}_aging_adv_gl",
            tenant_id=tenant_id,
            account_id=advance_account.id if advance_account is not None else None,
            as_of_date=as_of_date,
            is_debit_normal=spec.adv_is_debit_normal,
            doc_source_module=None,
            dialect_name=dialect_name,
        )
        stmt = (
            select(
                totals_cte,
                full_subledger_cte.c.full_subledger_total,
                ctrl_gl_cte.c.gl_mod.label("ctrl_gl_mod"),
                ctrl_gl_cte.c.gl_pay.label("ctrl_gl_pay"),
                ctrl_gl_cte.c.gl_other.label("ctrl_gl_other"),
                adv_gl_cte.c.gl_pay.label("adv_gl_pay"),
                adv_gl_cte.c.gl_other.label("adv_gl_other"),
                paged_cte,
            )
            .select_from(totals_cte)
            .join(full_subledger_cte, literal(True))
            .join(ctrl_gl_cte, literal(True))
            .join(adv_gl_cte, literal(True))
            .outerjoin(paged_cte, literal(True))
            .order_by(paged_cte.c.party_name.asc(), paged_cte.c.party_id.asc())
        )
    else:
        stmt = (
            select(totals_cte, paged_cte)
            .select_from(totals_cte)
            .outerjoin(paged_cte, literal(True))
            .order_by(paged_cte.c.party_name.asc(), paged_cte.c.party_id.asc())
        )

    rows = (await session.execute(stmt)).mappings().all()
    head = rows[0]

    unclass_cnt = _to_int(head["tot_unclass_cnt"])
    neg_cnt = _to_int(head["tot_neg_cnt"])
    tot_outstanding = _to_dec(head["tot_outstanding"])
    tot_advance = _to_dec(head["tot_advance"])
    totals = AgingTotalsRead(
        currency=currency,
        current_amount=fmt2(_to_dec(head["tot_current"])),
        bucket_1_30_amount=fmt2(_to_dec(head["tot_1_30"])),
        bucket_31_60_amount=fmt2(_to_dec(head["tot_31_60"])),
        bucket_61_90_amount=fmt2(_to_dec(head["tot_61_90"])),
        bucket_91_plus_amount=fmt2(_to_dec(head["tot_91_plus"])),
        unclassified_amount=fmt2(_to_dec(head["tot_unclass"])),
        negative_balance_amount=fmt2(_to_dec(head["tot_neg"])),
        total_outstanding=fmt2(tot_outstanding),
        unapplied_advance=fmt2(tot_advance),
        document_count=_to_int(head["tot_doc_cnt"]),
        unclassified_count=unclass_cnt,
        negative_balance_count=neg_cnt,
        has_anomalies=(unclass_cnt > 0 or neg_cnt > 0),
    )

    items: list[AgingPartySummaryRead] = []
    for row in rows:
        pid = row["party_id"]
        if pid is None:
            continue
        items.append(
            AgingPartySummaryRead(
                party_id=pid,
                party_code=str(row["party_code"]) if row["party_code"] is not None else None,
                party_name=str(row["party_name"]),
                currency=currency,
                current_amount=fmt2(_to_dec(row["current_amount"])),
                bucket_1_30_amount=fmt2(_to_dec(row["bucket_1_30_amount"])),
                bucket_31_60_amount=fmt2(_to_dec(row["bucket_31_60_amount"])),
                bucket_61_90_amount=fmt2(_to_dec(row["bucket_61_90_amount"])),
                bucket_91_plus_amount=fmt2(_to_dec(row["bucket_91_plus_amount"])),
                unclassified_amount=fmt2(_to_dec(row["unclassified_amount"])),
                negative_balance_amount=fmt2(_to_dec(row["negative_balance_amount"])),
                total_outstanding=fmt2(_to_dec(row["total_outstanding"])),
                unapplied_advance=fmt2(_to_dec(row["unapplied_advance"])),
                document_count=_to_int(row["document_count"]),
                unclassified_count=_to_int(row["unclassified_count"]),
                negative_balance_count=_to_int(row["negative_balance_count"]),
                oldest_due_date=row["oldest_due_date"],
            )
        )

    reconciliation: AgingReconciliationBridgeRead | None = None
    if not is_filtered:
        full_sub = _to_dec(head["full_subledger_total"])
        orphan_adj = round2(full_sub - tot_outstanding)
        ctrl_mod = _to_dec(head["ctrl_gl_mod"])
        ctrl_pay = _to_dec(head["ctrl_gl_pay"])
        ctrl_other = _to_dec(head["ctrl_gl_other"])
        ctrl_bal = round2(ctrl_mod + ctrl_pay + ctrl_other)
        ctrl_var = round2(full_sub - ctrl_bal)

        adv_pay = _to_dec(head["adv_gl_pay"])
        adv_other = _to_dec(head["adv_gl_other"])
        adv_bal = round2(adv_pay + adv_other)
        adv_var = round2(tot_advance - adv_bal)

        reconciliation = AgingReconciliationBridgeRead(
            control_account_id=control_account.id,
            control_account_code=control_account.code,
            control_account_name=control_account.name,
            aging_subledger_total=fmt2(tot_outstanding),
            full_subledger_total=fmt2(full_sub),
            orphan_notes_adjustment=fmt2(orphan_adj),
            gl_module_posted=fmt2(ctrl_mod),
            gl_payments_module_posted=fmt2(ctrl_pay),
            gl_manual_or_other=fmt2(ctrl_other),
            gl_control_balance=fmt2(ctrl_bal),
            variance=fmt2(ctrl_var),
            is_reconciled=(ctrl_var == ZERO and orphan_adj == ZERO),
            advance_account_id=advance_account.id if advance_account is not None else None,
            advance_account_code=advance_account.code if advance_account is not None else None,
            advance_account_name=advance_account.name if advance_account is not None else None,
            advance_subledger_total=fmt2(tot_advance),
            advance_gl_payments_module_posted=fmt2(adv_pay),
            advance_gl_manual_or_other=fmt2(adv_other),
            advance_gl_balance=fmt2(adv_bal),
            advance_variance=fmt2(adv_var),
            advance_is_reconciled=(adv_var == ZERO),
            has_manual_gl_activity=(ctrl_other != ZERO or adv_other != ZERO),
        )

    # Keep base_docs_cte referenced cleanly in mypy/linter? Already composed into filtered_docs_cte.
    _ = base_docs_cte
    return AgingSummaryReportRead(
        domain=domain,
        as_of_date=as_of_date,
        org_timezone=org_timezone,
        currency=currency,
        is_filtered=is_filtered,
        items=items,
        totals=totals,
        reconciliation=reconciliation,
        total_parties=_to_int(head["tot_parties"]),
        limit=limit,
        offset=offset,
    )


async def run_aging_details(
    session: AsyncSession,
    *,
    domain: AgingDomainLiteral,
    tenant_id: UUID,
    as_of_date: date,
    org_timezone: str,
    currency: str,
    party_id: UUID | None = None,
    bucket: AgingBucketLiteral | None = None,
    overdue_only: bool = False,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> AgingDetailReportRead:
    """Execute one single-statement CTE query for paginated document details + dataset totals."""
    spec = _spec_for(domain)
    dialect_name = session.get_bind().dialect.name
    is_filtered = any(
        (party_id is not None, bucket is not None, overdue_only, bool(q and q.strip()))
    )

    _, filtered_docs_cte, advances_cte, _ = _build_base_ctes(
        spec,
        tenant_id=tenant_id,
        as_of_date=as_of_date,
        dialect_name=dialect_name,
        party_id=party_id,
        bucket=bucket,
        overdue_only=overdue_only,
        q=q,
        search_doc_fields=True,
    )

    if not is_filtered:
        adv_total_sq = (
            select(
                _money_round(
                    func.coalesce(func.sum(advances_cte.c.unapplied_advance), ZERO), dialect_name
                )
            ).scalar_subquery()
        )
    else:
        matched_parties = (
            select(filtered_docs_cte.c.party_id).distinct().cte(f"{domain}_aging_det_parties")
        )
        adv_total_sq = (
            select(
                _money_round(
                    func.coalesce(func.sum(advances_cte.c.unapplied_advance), ZERO), dialect_name
                )
            )
            .select_from(matched_parties)
            .join(advances_cte, advances_cte.c.party_id == matched_parties.c.party_id)
            .scalar_subquery()
        )

    totals_cte = (
        select(
            func.count().label("tot_docs"),
            _bucket_sum(filtered_docs_cte, "current", dialect_name).label("tot_current"),
            _bucket_sum(filtered_docs_cte, "1_30", dialect_name).label("tot_1_30"),
            _bucket_sum(filtered_docs_cte, "31_60", dialect_name).label("tot_31_60"),
            _bucket_sum(filtered_docs_cte, "61_90", dialect_name).label("tot_61_90"),
            _bucket_sum(filtered_docs_cte, "91_plus", dialect_name).label("tot_91_plus"),
            _bucket_sum(filtered_docs_cte, "unclassified", dialect_name).label("tot_unclass"),
            _bucket_sum(filtered_docs_cte, "negative_balance", dialect_name).label("tot_neg"),
            _money_round(
                func.coalesce(func.sum(filtered_docs_cte.c.outstanding_amount), ZERO),
                dialect_name,
            ).label("tot_outstanding"),
            func.coalesce(adv_total_sq, ZERO).label("tot_advance"),
            _bucket_count(filtered_docs_cte, "unclassified").label("tot_unclass_cnt"),
            _bucket_count(filtered_docs_cte, "negative_balance").label("tot_neg_cnt"),
        )
        .select_from(filtered_docs_cte)
        .cte(f"{domain}_aging_det_totals")
    )

    paged_cte = (
        select(filtered_docs_cte)
        .order_by(
            filtered_docs_cte.c.due_date.asc().nulls_last(),
            filtered_docs_cte.c.accounting_date.asc(),
            filtered_docs_cte.c.document_id.asc(),
        )
        .limit(limit)
        .offset(offset)
        .cte(f"{domain}_aging_det_paged")
    )

    stmt = (
        select(totals_cte, paged_cte)
        .select_from(totals_cte)
        .outerjoin(paged_cte, literal(True))
        .order_by(
            paged_cte.c.due_date.asc().nulls_last(),
            paged_cte.c.accounting_date.asc(),
            paged_cte.c.document_id.asc(),
        )
    )
    rows = (await session.execute(stmt)).mappings().all()
    head = rows[0]

    unclass_cnt = _to_int(head["tot_unclass_cnt"])
    neg_cnt = _to_int(head["tot_neg_cnt"])
    totals = AgingTotalsRead(
        currency=currency,
        current_amount=fmt2(_to_dec(head["tot_current"])),
        bucket_1_30_amount=fmt2(_to_dec(head["tot_1_30"])),
        bucket_31_60_amount=fmt2(_to_dec(head["tot_31_60"])),
        bucket_61_90_amount=fmt2(_to_dec(head["tot_61_90"])),
        bucket_91_plus_amount=fmt2(_to_dec(head["tot_91_plus"])),
        unclassified_amount=fmt2(_to_dec(head["tot_unclass"])),
        negative_balance_amount=fmt2(_to_dec(head["tot_neg"])),
        total_outstanding=fmt2(_to_dec(head["tot_outstanding"])),
        unapplied_advance=fmt2(_to_dec(head["tot_advance"])),
        document_count=_to_int(head["tot_docs"]),
        unclassified_count=unclass_cnt,
        negative_balance_count=neg_cnt,
        has_anomalies=(unclass_cnt > 0 or neg_cnt > 0),
    )

    items: list[AgingDocumentDetailRead] = []
    for row in rows:
        did = row["document_id"]
        if did is None:
            continue
        inc_amt = _to_dec(row["increasing_notes_amount"])
        dec_amt = _to_dec(row["decreasing_notes_amount"])
        net_notes = round2(inc_amt - dec_amt)
        raw_days = row["days_overdue"]
        items.append(
            AgingDocumentDetailRead(
                document_id=did,
                document_number=(
                    str(row["document_number"]) if row["document_number"] is not None else None
                ),
                external_reference=(
                    str(row["external_reference"])
                    if row["external_reference"] is not None
                    else None
                ),
                party_id=row["party_id"],
                party_code=str(row["party_code"]) if row["party_code"] is not None else None,
                party_name=str(row["party_name"]),
                accounting_date=row["accounting_date"],
                due_date=row["due_date"],
                currency=str(row["currency"]),
                original_amount=fmt2(_to_dec(row["original_amount"])),
                increasing_notes_amount=fmt2(inc_amt),
                decreasing_notes_amount=fmt2(dec_amt),
                net_note_adjustments=fmt2(net_notes),
                net_applied_amount=fmt2(_to_dec(row["net_applied_amount"])),
                outstanding_amount=fmt2(_to_dec(row["outstanding_amount"])),
                days_overdue=_to_int(raw_days) if raw_days is not None else None,
                bucket=cast(AgingBucketLiteral, str(row["bucket"])),
                as_of_date=as_of_date,
            )
        )

    return AgingDetailReportRead(
        domain=domain,
        as_of_date=as_of_date,
        org_timezone=org_timezone,
        currency=currency,
        items=items,
        totals=totals,
        total_documents=_to_int(head["tot_docs"]),
        limit=limit,
        offset=offset,
    )
