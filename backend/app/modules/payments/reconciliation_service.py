"""Dated AR open items, customer outstanding, and Customer Advances (2410) reconciliation."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ap.common import load_org_settings_ap, require_ap_gl_ready
from app.modules.ap.models import (
    ApBill,
    ApBillStatus,
    ApCreditDebitNote,
    ApNoteStatus,
    ApNoteType,
)
from app.modules.ar.common import load_org_settings, require_gl_ready
from app.modules.ar.models import ArCreditDebitNote, ArInvoice, InvoiceStatus, NoteType
from app.modules.ar.money import ZERO, round2
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.finance.models import (
    FinJournalEntry,
    FinJournalLine,
    JournalEntryStatus,
    JournalSourceModule,
)
from app.modules.payments.common import (
    fmt2,
    get_bill_settlement_versions_map,
    get_invoice_settlement_versions_map,
    get_net_applied_by_bill,
    get_net_applied_by_invoice,
    resolve_customer_advance_account,
    resolve_supplier_advance_account,
)
from app.modules.payments.models import (
    FinPayment,
    FinPaymentEvent,
    PaymentDirection,
    PaymentEventKind,
    PaymentStatus,
)
from app.modules.payments.schemas import (
    ApOpenItemListRead,
    ApOpenItemRead,
    ArOpenItemListRead,
    ArOpenItemRead,
    CustomerAdvancesReconciliationRead,
    CustomerOutstandingRead,
    SupplierAdvancesReconciliationRead,
)


async def get_ar_open_items(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    as_of_date: date,
    crm_account_id: UUID | None = None,
    include_settled: bool = False,
) -> ArOpenItemListRead:
    """Return dated AR invoices with effective notes, net applied receipts, and open capacity."""
    tenant_id = principal.active_organization_id
    stmt = select(ArInvoice).where(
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
    if crm_account_id is not None:
        stmt = stmt.where(ArInvoice.crm_account_id == crm_account_id)
    invoices = list(
        (
            await session.execute(
                stmt.order_by(
                    ArInvoice.due_date.asc(),
                    ArInvoice.invoice_date.asc(),
                    ArInvoice.id.asc(),
                )
            )
        )
        .scalars()
        .all()
    )
    inv_ids = [inv.id for inv in invoices]
    if not inv_ids:
        return ArOpenItemListRead(as_of_date=as_of_date, items=[], total=0)

    # Aggregate linked notes separately per invoice (never join-multiply!)
    note_rows = (
        await session.execute(
            select(
                ArCreditDebitNote.original_invoice_id,
                ArCreditDebitNote.note_type,
                func.coalesce(func.sum(ArCreditDebitNote.grand_total), ZERO),
            )
            .where(
                ArCreditDebitNote.tenant_id == tenant_id,
                ArCreditDebitNote.original_invoice_id.in_(inv_ids),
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
            .group_by(ArCreditDebitNote.original_invoice_id, ArCreditDebitNote.note_type)
        )
    ).all()
    dn_map: dict[UUID, Decimal] = {}
    cn_map: dict[UUID, Decimal] = {}
    for orig_id, ntype, total in note_rows:
        if orig_id is None:
            continue
        if ntype == NoteType.DEBIT_NOTE.value:
            dn_map[orig_id] = round2(Decimal(total or ZERO))
        else:
            cn_map[orig_id] = round2(Decimal(total or ZERO))

    applied_map = await get_net_applied_by_invoice(
        session, tenant_id=tenant_id, invoice_ids=inv_ids, as_of_date=as_of_date
    )
    sv_map = await get_invoice_settlement_versions_map(
        session, tenant_id=tenant_id, invoice_ids=inv_ids
    )

    items: list[ArOpenItemRead] = []
    for inv in invoices:
        dn = dn_map.get(inv.id, ZERO)
        cn = cn_map.get(inv.id, ZERO)
        paid = applied_map.get(inv.id, ZERO)
        outstanding = round2(Decimal(inv.grand_total) + dn - cn - paid)
        if not include_settled and outstanding == ZERO:
            continue
        items.append(
            ArOpenItemRead(
                invoice_id=inv.id,
                invoice_number=inv.invoice_number,
                crm_account_id=inv.crm_account_id,
                invoice_date=inv.invoice_date,
                due_date=inv.due_date,
                currency=inv.currency,
                gross_total=fmt2(inv.grand_total),
                debit_notes_total=fmt2(dn),
                credit_notes_total=fmt2(cn),
                net_applied_receipts=fmt2(paid),
                outstanding_amount=fmt2(outstanding),
                settlement_version=sv_map.get(inv.id, 0),
            )
        )
    return ArOpenItemListRead(as_of_date=as_of_date, items=items, total=len(items))


async def get_customer_outstanding(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    crm_account_id: UUID,
    as_of_date: date,
) -> CustomerOutstandingRead:
    """Dated customer receivable balance plus unallocated customer advance balance."""
    tenant_id = principal.active_organization_id
    settings_row = await load_org_settings(session, tenant_id=tenant_id)
    currency = require_gl_ready(settings_row)

    open_data = await get_ar_open_items(
        session,
        principal=principal,
        as_of_date=as_of_date,
        crm_account_id=crm_account_id,
        include_settled=True,
    )
    inv_total = round2(sum((Decimal(i.gross_total) for i in open_data.items), ZERO))
    dn_total = round2(sum((Decimal(i.debit_notes_total) for i in open_data.items), ZERO))
    cn_total = round2(sum((Decimal(i.credit_notes_total) for i in open_data.items), ZERO))
    applied_total = round2(sum((Decimal(i.net_applied_receipts) for i in open_data.items), ZERO))
    outstanding = round2(inv_total + dn_total - cn_total - applied_total)

    adv_total = round2(
        Decimal(
            (
                await session.scalar(
                    select(func.coalesce(func.sum(FinPaymentEvent.advance_delta), ZERO))
                    .join(
                        FinPayment,
                        and_(
                            FinPayment.tenant_id == FinPaymentEvent.tenant_id,
                            FinPayment.id == FinPaymentEvent.payment_id,
                        ),
                    )
                    .where(
                        FinPaymentEvent.tenant_id == tenant_id,
                        FinPayment.direction == PaymentDirection.RECEIPT.value,
                        FinPayment.crm_account_id == crm_account_id,
                        FinPayment.status.in_(
                            [PaymentStatus.POSTED.value, PaymentStatus.REVERSED.value]
                        ),
                        FinPaymentEvent.effective_date <= as_of_date,
                    )
                )
            )
            or ZERO
        )
    )

    return CustomerOutstandingRead(
        crm_account_id=crm_account_id,
        as_of_date=as_of_date,
        currency=currency,
        issued_invoices_total=fmt2(inv_total),
        issued_debit_notes_total=fmt2(dn_total),
        issued_credit_notes_total=fmt2(cn_total),
        net_applied_receipts=fmt2(applied_total),
        outstanding_receivable=fmt2(outstanding),
        available_customer_advance=fmt2(adv_total),
    )


async def get_customer_advances_reconciliation(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    as_of_date: date,
) -> CustomerAdvancesReconciliationRead:
    """Reconcile 2410 Customer Advances subledger events against GL 2410 (credit - debit)."""
    tenant_id = principal.active_organization_id
    settings_row = await load_org_settings(session, tenant_id=tenant_id)
    currency = require_gl_ready(settings_row)
    adv_acct = await resolve_customer_advance_account(
        session, tenant_id=tenant_id, settings_row=settings_row
    )

    evt_rows = (
        await session.execute(
            select(
                FinPaymentEvent.event_kind,
                func.coalesce(func.sum(FinPaymentEvent.advance_delta), ZERO),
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
                FinPayment.direction == PaymentDirection.RECEIPT.value,
                FinPayment.advance_account_id == adv_acct.id,
                FinPaymentEvent.effective_date <= as_of_date,
            )
            .group_by(FinPaymentEvent.event_kind)
        )
    ).all()
    by_kind = {kind: round2(Decimal(total or ZERO)) for kind, total in evt_rows}

    gross_eff = round2(
        by_kind.get(PaymentEventKind.POST.value, ZERO)
        + by_kind.get(PaymentEventKind.REVERSE.value, ZERO)
    )
    net_applied = round2(
        -(
            by_kind.get(PaymentEventKind.APPLY.value, ZERO)
            + by_kind.get(PaymentEventKind.UNAPPLY.value, ZERO)
        )
    )
    subledger_bal = round2(gross_eff - net_applied)

    gl_rows = (
        await session.execute(
            select(
                FinJournalEntry.source_module,
                func.coalesce(
                    func.sum(FinJournalLine.credit_amount - FinJournalLine.debit_amount), ZERO
                ),
            )
            .join(
                FinJournalEntry,
                and_(
                    FinJournalEntry.tenant_id == FinJournalLine.tenant_id,
                    FinJournalEntry.id == FinJournalLine.journal_entry_id,
                ),
            )
            .where(
                FinJournalLine.tenant_id == tenant_id,
                FinJournalLine.account_id == adv_acct.id,
                FinJournalEntry.deleted_at.is_(None),
                FinJournalEntry.posting_date <= as_of_date,
                FinJournalEntry.status.in_(
                    [JournalEntryStatus.POSTED.value, JournalEntryStatus.REVERSED.value]
                ),
            )
            .group_by(FinJournalEntry.source_module)
        )
    ).all()
    gl_payments = ZERO
    gl_manual_other = ZERO
    for src_mod, net_cr in gl_rows:
        amt = round2(Decimal(net_cr or ZERO))
        if src_mod == JournalSourceModule.PAYMENTS.value:
            gl_payments = round2(gl_payments + amt)
        else:
            gl_manual_other = round2(gl_manual_other + amt)
    gl_total = round2(gl_payments + gl_manual_other)
    variance = round2(subledger_bal - gl_total)

    return CustomerAdvancesReconciliationRead(
        as_of_date=as_of_date,
        currency=currency,
        advance_account_id=adv_acct.id,
        advance_account_code=adv_acct.code,
        gross_effective_receipts=fmt2(gross_eff),
        net_applied_allocations=fmt2(net_applied),
        subledger_advance_balance=fmt2(subledger_bal),
        gl_payments_module_posted=fmt2(gl_payments),
        gl_manual_or_other=fmt2(gl_manual_other),
        gl_advance_balance=fmt2(gl_total),
        variance=fmt2(variance),
        is_reconciled=(variance == ZERO),
    )


async def get_ap_open_items(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    as_of_date: date,
    supplier_id: UUID | None = None,
    include_settled: bool = False,
) -> ApOpenItemListRead:
    """Return dated AP bills with effective notes, net applied payments, and open payable."""
    tenant_id = principal.active_organization_id
    stmt = select(ApBill).where(
        ApBill.tenant_id == tenant_id,
        ApBill.deleted_at.is_(None),
        ApBill.posting_date <= as_of_date,
        or_(
            ApBill.status == ApBillStatus.POSTED.value,
            and_(
                ApBill.status == ApBillStatus.VOID.value,
                ApBill.void_date > as_of_date,
            ),
        ),
    )
    if supplier_id is not None:
        stmt = stmt.where(ApBill.supplier_id == supplier_id)
    bills = list(
        (
            await session.execute(
                stmt.order_by(
                    ApBill.due_date.asc().nulls_last(),
                    ApBill.posting_date.asc(),
                    ApBill.id.asc(),
                )
            )
        )
        .scalars()
        .all()
    )
    bill_ids = [b.id for b in bills]
    if not bill_ids:
        return ApOpenItemListRead(as_of_date=as_of_date, items=[], total=0)

    # Aggregate linked notes separately per bill (never join-multiply!)
    note_rows = (
        await session.execute(
            select(
                ApCreditDebitNote.original_bill_id,
                ApCreditDebitNote.note_type,
                func.coalesce(func.sum(ApCreditDebitNote.grand_total), ZERO),
            )
            .where(
                ApCreditDebitNote.tenant_id == tenant_id,
                ApCreditDebitNote.original_bill_id.in_(bill_ids),
                ApCreditDebitNote.deleted_at.is_(None),
                ApCreditDebitNote.posting_date <= as_of_date,
                or_(
                    ApCreditDebitNote.status == ApNoteStatus.POSTED.value,
                    and_(
                        ApCreditDebitNote.status == ApNoteStatus.VOID.value,
                        ApCreditDebitNote.void_date > as_of_date,
                    ),
                ),
            )
            .group_by(ApCreditDebitNote.original_bill_id, ApCreditDebitNote.note_type)
        )
    ).all()
    cn_map: dict[UUID, Decimal] = {}
    dn_map: dict[UUID, Decimal] = {}
    for orig_id, ntype, total in note_rows:
        if orig_id is None:
            continue
        if ntype == ApNoteType.CREDIT_NOTE.value:
            cn_map[orig_id] = round2(Decimal(total or ZERO))
        else:
            dn_map[orig_id] = round2(Decimal(total or ZERO))

    applied_map = await get_net_applied_by_bill(
        session, tenant_id=tenant_id, bill_ids=bill_ids, as_of_date=as_of_date
    )
    sv_map = await get_bill_settlement_versions_map(
        session, tenant_id=tenant_id, bill_ids=bill_ids
    )

    items: list[ApOpenItemRead] = []
    for bill in bills:
        cn = cn_map.get(bill.id, ZERO)
        dn = dn_map.get(bill.id, ZERO)
        paid = applied_map.get(bill.id, ZERO)
        outstanding = round2(Decimal(bill.grand_total) + cn - dn - paid)
        if not include_settled and outstanding == ZERO:
            continue
        items.append(
            ApOpenItemRead(
                bill_id=bill.id,
                bill_number=bill.bill_number,
                supplier_id=bill.supplier_id,
                supplier_invoice_number=bill.supplier_invoice_number,
                posting_date=bill.posting_date,
                due_date=bill.due_date,
                currency=bill.currency,
                gross_total=fmt2(bill.grand_total),
                credit_notes_total=fmt2(cn),
                debit_notes_total=fmt2(dn),
                net_applied_payments=fmt2(paid),
                outstanding_amount=fmt2(outstanding),
                settlement_version=sv_map.get(bill.id, 0),
            )
        )
    return ApOpenItemListRead(as_of_date=as_of_date, items=items, total=len(items))


async def get_supplier_advances_reconciliation(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    as_of_date: date,
) -> SupplierAdvancesReconciliationRead:
    """Reconcile 1410 Supplier Advances subledger events against GL 1410 (debit - credit)."""
    tenant_id = principal.active_organization_id
    settings_row = await load_org_settings_ap(session, tenant_id=tenant_id)
    currency = require_ap_gl_ready(settings_row)
    adv_acct = await resolve_supplier_advance_account(
        session, tenant_id=tenant_id, settings_row=settings_row
    )

    evt_rows = (
        await session.execute(
            select(
                FinPaymentEvent.event_kind,
                func.coalesce(func.sum(FinPaymentEvent.advance_delta), ZERO),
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
                FinPayment.direction == PaymentDirection.SUPPLIER_PAYMENT.value,
                FinPayment.advance_account_id == adv_acct.id,
                FinPaymentEvent.effective_date <= as_of_date,
            )
            .group_by(FinPaymentEvent.event_kind)
        )
    ).all()
    by_kind = {kind: round2(Decimal(total or ZERO)) for kind, total in evt_rows}

    gross_eff = round2(
        by_kind.get(PaymentEventKind.POST.value, ZERO)
        + by_kind.get(PaymentEventKind.REVERSE.value, ZERO)
    )
    net_applied = round2(
        -(
            by_kind.get(PaymentEventKind.APPLY.value, ZERO)
            + by_kind.get(PaymentEventKind.UNAPPLY.value, ZERO)
        )
    )
    subledger_bal = round2(gross_eff - net_applied)

    # Asset account (1410 Supplier Advances): debit - credit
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
                and_(
                    FinJournalEntry.tenant_id == FinJournalLine.tenant_id,
                    FinJournalEntry.id == FinJournalLine.journal_entry_id,
                ),
            )
            .where(
                FinJournalLine.tenant_id == tenant_id,
                FinJournalLine.account_id == adv_acct.id,
                FinJournalEntry.deleted_at.is_(None),
                FinJournalEntry.posting_date <= as_of_date,
                FinJournalEntry.status.in_(
                    [JournalEntryStatus.POSTED.value, JournalEntryStatus.REVERSED.value]
                ),
            )
            .group_by(FinJournalEntry.source_module)
        )
    ).all()
    gl_payments = ZERO
    gl_manual_other = ZERO
    for src_mod, net_dr in gl_rows:
        amt = round2(Decimal(net_dr or ZERO))
        if src_mod == JournalSourceModule.PAYMENTS.value:
            gl_payments = round2(gl_payments + amt)
        else:
            gl_manual_other = round2(gl_manual_other + amt)
    gl_total = round2(gl_payments + gl_manual_other)
    variance = round2(subledger_bal - gl_total)

    return SupplierAdvancesReconciliationRead(
        as_of_date=as_of_date,
        currency=currency,
        advance_account_id=adv_acct.id,
        advance_account_code=adv_acct.code,
        gross_effective_payments=fmt2(gross_eff),
        net_applied_allocations=fmt2(net_applied),
        subledger_advance_balance=fmt2(subledger_bal),
        gl_payments_module_posted=fmt2(gl_payments),
        gl_manual_or_other=fmt2(gl_manual_other),
        gl_advance_balance=fmt2(gl_total),
        variance=fmt2(variance),
        is_reconciled=(variance == ZERO),
    )
