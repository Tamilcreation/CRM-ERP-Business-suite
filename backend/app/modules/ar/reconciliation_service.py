"""AR subledger-to-GL reconciliation (A3, A19, A22) and formula-safe CSV exports."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import Request
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError
from app.modules.ar.common import (
    ASSET_TYPES,
    load_org_settings,
    require_gl_ready,
    resolve_system_account,
)
from app.modules.ar.models import ArCreditDebitNote, ArInvoice, InvoiceStatus, NoteType
from app.modules.ar.money import ZERO, round2
from app.modules.ar.schemas import ArControlReconciliationRead
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.authentication.rate_limit import _enforce_redis_window_limit
from app.modules.crm.common import EXPORT_MAX_ROWS, render_csv_rows
from app.modules.finance.models import (
    FinJournalEntry,
    FinJournalLine,
    JournalEntryStatus,
    JournalSourceModule,
)
from app.modules.payments.models import (
    AllocationKind,
    FinPaymentAllocation,
    FinPaymentEvent,
)


async def get_ar_control_reconciliation(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    as_of_date: date,
    request: Request | None = None,
) -> ArControlReconciliationRead:
    """Reconcile AR subledger against the GL control account using effective accounting dates.

    A3 / A22: An invoice or note counts at `as_of_date` iff its doc date `<= as_of_date`
    AND (`status == 'issued'` OR (`status == 'void'` AND `void_date > as_of_date`)).
    Manual/other journals touching the AR control account are reported separately as
    `manual_or_other`.
    """
    tenant_id = principal.active_organization_id
    settings_row = await load_org_settings(session, tenant_id=tenant_id)
    currency = require_gl_ready(settings_row)
    ar_acct = await resolve_system_account(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        subtype="accounts_receivable",
        expected_types=ASSET_TYPES,
        require_contra=False,
    )

    eff_inv_filter = (
        ArInvoice.tenant_id == tenant_id,
        ArInvoice.deleted_at.is_(None),
        ArInvoice.invoice_date <= as_of_date,
        or_(
            ArInvoice.status == InvoiceStatus.ISSUED.value,
            and_(
                ArInvoice.status == InvoiceStatus.VOID.value,
                ArInvoice.void_date > as_of_date,
            ),
        ),
    )
    inv_total = Decimal(
        (
            await session.scalar(
                select(func.coalesce(func.sum(ArInvoice.grand_total), ZERO)).where(*eff_inv_filter)
            )
        )
        or ZERO
    )

    eff_note_base = (
        ArCreditDebitNote.tenant_id == tenant_id,
        ArCreditDebitNote.deleted_at.is_(None),
        ArCreditDebitNote.note_date <= as_of_date,
        or_(
            ArCreditDebitNote.status == InvoiceStatus.ISSUED.value,
            and_(
                ArCreditDebitNote.status == InvoiceStatus.VOID.value,
                ArCreditDebitNote.void_date > as_of_date,
            ),
        ),
    )
    dn_total = Decimal(
        (
            await session.scalar(
                select(func.coalesce(func.sum(ArCreditDebitNote.grand_total), ZERO)).where(
                    *eff_note_base,
                    ArCreditDebitNote.note_type == NoteType.DEBIT_NOTE.value,
                )
            )
        )
        or ZERO
    )
    cn_total = Decimal(
        (
            await session.scalar(
                select(func.coalesce(func.sum(ArCreditDebitNote.grand_total), ZERO)).where(
                    *eff_note_base,
                    ArCreditDebitNote.note_type == NoteType.CREDIT_NOTE.value,
                )
            )
        )
        or ZERO
    )
    signed_alloc = case(
        (
            FinPaymentAllocation.allocation_kind == AllocationKind.APPLY.value,
            FinPaymentAllocation.amount,
        ),
        else_=-FinPaymentAllocation.amount,
    )
    net_applied_receipts = round2(
        Decimal(
            (
                await session.scalar(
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
                        FinPaymentAllocation.invoice_id.is_not(None),
                        FinPaymentEvent.effective_date <= as_of_date,
                    )
                )
            )
            or ZERO
        )
    )
    subledger_balance = round2(inv_total + dn_total - cn_total - net_applied_receipts)

    # GL control balance net debit on posted/reversed JEs with posting_date <= as_of_date
    gl_rows = (
        await session.execute(
            select(
                FinJournalEntry.source_module,
                func.coalesce(
                    func.sum(FinJournalLine.debit_amount - FinJournalLine.credit_amount), ZERO
                ),
            )
            .join(
                FinJournalEntry,
                (FinJournalEntry.tenant_id == FinJournalLine.tenant_id)
                & (FinJournalEntry.id == FinJournalLine.journal_entry_id),
            )
            .where(
                FinJournalLine.tenant_id == tenant_id,
                FinJournalLine.account_id == ar_acct.id,
                FinJournalEntry.deleted_at.is_(None),
                FinJournalEntry.status.in_(
                    (JournalEntryStatus.POSTED.value, JournalEntryStatus.REVERSED.value)
                ),
                FinJournalEntry.posting_date <= as_of_date,
            )
            .group_by(FinJournalEntry.source_module)
        )
    ).all()

    ar_module_posted = ZERO
    payments_module_posted = ZERO
    manual_or_other = ZERO
    for src_mod, net_amt in gl_rows:
        amt = Decimal(net_amt)
        if src_mod == JournalSourceModule.AR.value:
            ar_module_posted += amt
        elif src_mod == JournalSourceModule.PAYMENTS.value:
            payments_module_posted += amt
        else:
            manual_or_other += amt
    ar_module_posted = round2(ar_module_posted)
    payments_module_posted = round2(payments_module_posted)
    manual_or_other = round2(manual_or_other)
    gl_control_balance = round2(ar_module_posted + payments_module_posted + manual_or_other)
    variance = round2(subledger_balance - gl_control_balance)

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.ar_reconciliation.viewed",
        resource_type="fin_account",
        resource_id=ar_acct.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "as_of_date": as_of_date.isoformat(),
            "is_reconciled": variance == ZERO,
            "variance": str(variance),
        },
    )
    return ArControlReconciliationRead(
        as_of_date=as_of_date,
        currency=currency,
        ar_control_account_id=ar_acct.id,
        ar_control_account_code=ar_acct.code,
        ar_control_account_name=ar_acct.name,
        issued_invoices_total=round2(inv_total),
        issued_debit_notes_total=round2(dn_total),
        issued_credit_notes_total=round2(cn_total),
        subledger_balance=subledger_balance,
        net_applied_receipts=net_applied_receipts,
        gl_control_balance=gl_control_balance,
        ar_module_posted=ar_module_posted,
        payments_module_posted=payments_module_posted,
        manual_or_other=manual_or_other,
        variance=variance,
        is_reconciled=variance == ZERO,
    )


async def export_invoices_csv(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    status: InvoiceStatus | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    request: Request | None = None,
) -> tuple[str, int]:
    """Export formula-escaped AR invoices CSV (5,000-row cap, Redis rate-limited, audited)."""
    tenant_id = principal.active_organization_id
    await _enforce_redis_window_limit(
        key=f"ratelimit:ar_inv_export:{tenant_id}:{principal.user_id}",
        max_attempts=10,
        window_sec=300,
        message="Too many invoice exports. Try again shortly.",
    )
    stmt = select(ArInvoice).where(
        ArInvoice.tenant_id == tenant_id,
        ArInvoice.deleted_at.is_(None),
    )
    if status is not None:
        stmt = stmt.where(ArInvoice.status == status.value)
    if date_from is not None:
        stmt = stmt.where(ArInvoice.invoice_date >= date_from)
    if date_to is not None:
        stmt = stmt.where(ArInvoice.invoice_date <= date_to)
    rows = list(
        (
            await session.execute(
                stmt.order_by(ArInvoice.invoice_date.desc(), ArInvoice.created_at.desc()).limit(
                    EXPORT_MAX_ROWS + 1
                )
            )
        )
        .scalars()
        .all()
    )
    if len(rows) > EXPORT_MAX_ROWS:
        raise BadRequestError(
            f"Export exceeds the {EXPORT_MAX_ROWS}-row limit. Narrow filters."
        )
    headers = [
        "invoice_number",
        "status",
        "invoice_date",
        "due_date",
        "customer_name",
        "supply_type",
        "currency",
        "taxable_subtotal",
        "cgst_total",
        "sgst_total",
        "igst_total",
        "round_off_amount",
        "grand_total",
        "void_date",
    ]
    data: list[list[object]] = [
        [
            r.invoice_number or "DRAFT",
            r.status,
            r.invoice_date.isoformat(),
            r.due_date.isoformat(),
            r.customer_name_snapshot or "",
            r.supply_type,
            r.currency,
            str(r.taxable_subtotal),
            str(r.cgst_total),
            str(r.sgst_total),
            str(r.igst_total),
            str(r.round_off_amount),
            str(r.grand_total),
            r.void_date.isoformat() if r.void_date else "",
        ]
        for r in rows
    ]
    csv_text = render_csv_rows(headers, data)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.invoice.exported",
        resource_type="ar_invoice",
        resource_id=tenant_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"row_count": len(rows)},
    )
    return csv_text, len(rows)
