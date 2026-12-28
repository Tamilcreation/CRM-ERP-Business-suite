"""Historical AP (2100) & GRNI (2150) reconciliations and supplier balances (B1, #12)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import Request
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.modules.ap.common import (
    LIABILITY_TYPES,
    load_org_settings_ap,
    require_ap_gl_ready,
    require_ap_permission,
    resolve_ap_system_account,
)
from app.modules.ap.models import (
    ApBill,
    ApBillKind,
    ApBillLine,
    ApBillStatus,
    ApCreditDebitNote,
    ApCreditDebitNoteLine,
    ApNoteStatus,
    ApNoteType,
)
from app.modules.ap.schemas import (
    ApControlReconciliationRead,
    GrniControlReconciliationRead,
    SupplierOutstandingRead,
)
from app.modules.ar.money import ZERO, round2
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.finance.models import (
    FinJournalEntry,
    FinJournalLine,
    JournalEntryStatus,
    JournalSourceModule,
)
from app.modules.inventory_gl.models import InvGlOpeningGrnLine, OpeningGrnLineStatus
from app.modules.procurement.models import (
    ProcGoodsReceipt,
    ProcGoodsReceiptLine,
    ProcGoodsReceiptReversal,
    ProcGoodsReceiptReversalLine,
    ProcSupplier,
)


async def _sum_effective_ap_docs(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    as_of_date: date,
    supplier_id: UUID | None = None,
) -> tuple[Decimal, Decimal, Decimal]:
    """Return `(bills, credit_notes, debit_notes)` effective as of `as_of_date` (B1)."""
    bill_conds = [
        ApBill.tenant_id == tenant_id,
        ApBill.deleted_at.is_(None),
        ApBill.posting_date <= as_of_date,
        or_(
            ApBill.status == ApBillStatus.POSTED.value,
            and_(ApBill.status == ApBillStatus.VOID.value, ApBill.void_date > as_of_date),
        ),
    ]
    note_conds = [
        ApCreditDebitNote.tenant_id == tenant_id,
        ApCreditDebitNote.deleted_at.is_(None),
        ApCreditDebitNote.posting_date <= as_of_date,
        or_(
            ApCreditDebitNote.status == ApNoteStatus.POSTED.value,
            and_(
                ApCreditDebitNote.status == ApNoteStatus.VOID.value,
                ApCreditDebitNote.void_date > as_of_date,
            ),
        ),
    ]
    if supplier_id is not None:
        bill_conds.append(ApBill.supplier_id == supplier_id)
        note_conds.append(ApCreditDebitNote.supplier_id == supplier_id)

    bills_tot = round2(
        Decimal(
            (
                await session.scalar(
                    select(func.coalesce(func.sum(ApBill.grand_total), ZERO)).where(*bill_conds)
                )
            )
            or ZERO
        )
    )
    cn_tot = round2(
        Decimal(
            (
                await session.scalar(
                    select(func.coalesce(func.sum(ApCreditDebitNote.grand_total), ZERO)).where(
                        *note_conds,
                        ApCreditDebitNote.note_type == ApNoteType.CREDIT_NOTE.value,
                    )
                )
            )
            or ZERO
        )
    )
    dn_tot = round2(
        Decimal(
            (
                await session.scalar(
                    select(func.coalesce(func.sum(ApCreditDebitNote.grand_total), ZERO)).where(
                        *note_conds,
                        ApCreditDebitNote.note_type == ApNoteType.DEBIT_NOTE.value,
                    )
                )
            )
            or ZERO
        )
    )
    return bills_tot, cn_tot, dn_tot


async def get_ap_control_reconciliation(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    as_of_date: date,
    request: Request | None = None,
) -> ApControlReconciliationRead:
    """Reconcile AP subledger (bills + credit_notes - debit_notes) vs GL 2100 (#12, B1)."""
    require_ap_permission(principal, "finance:ap_reconciliation:read")
    tenant_id = principal.active_organization_id
    settings_row = await load_org_settings_ap(session, tenant_id=tenant_id)
    currency = require_ap_gl_ready(settings_row)
    ap_acct = await resolve_ap_system_account(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        subtype="accounts_payable",
        expected_types=LIABILITY_TYPES,
        for_share=False,
    )

    bills_tot, cn_tot, dn_tot = await _sum_effective_ap_docs(
        session, tenant_id=tenant_id, as_of_date=as_of_date
    )
    from sqlalchemy import case

    from app.modules.payments.models import (
        AllocationKind,
        FinPaymentAllocation,
        FinPaymentEvent,
    )

    alloc_expr = case(
        (
            FinPaymentAllocation.allocation_kind == AllocationKind.APPLY.value,
            FinPaymentAllocation.amount,
        ),
        else_=-FinPaymentAllocation.amount,
    )
    net_applied_payments = round2(
        Decimal(
            (
                await session.scalar(
                    select(func.coalesce(func.sum(alloc_expr), ZERO))
                    .join(
                        FinPaymentEvent,
                        and_(
                            FinPaymentEvent.tenant_id == FinPaymentAllocation.tenant_id,
                            FinPaymentEvent.id == FinPaymentAllocation.event_id,
                        ),
                    )
                    .where(
                        FinPaymentAllocation.tenant_id == tenant_id,
                        FinPaymentAllocation.bill_id.is_not(None),
                        FinPaymentEvent.effective_date <= as_of_date,
                    )
                )
            )
            or ZERO
        )
    )
    subledger = round2(bills_tot + cn_tot - dn_tot - net_applied_payments)

    # Credit-normal liability account (2100 AP)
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
                (FinJournalEntry.tenant_id == FinJournalLine.tenant_id)
                & (FinJournalEntry.id == FinJournalLine.journal_entry_id),
            )
            .where(
                FinJournalLine.tenant_id == tenant_id,
                FinJournalLine.account_id == ap_acct.id,
                FinJournalEntry.deleted_at.is_(None),
                FinJournalEntry.status.in_(
                    (JournalEntryStatus.POSTED.value, JournalEntryStatus.REVERSED.value)
                ),
                FinJournalEntry.posting_date <= as_of_date,
            )
            .group_by(FinJournalEntry.source_module)
        )
    ).all()

    ap_mod = ZERO
    pay_mod = ZERO
    other = ZERO
    for src_mod, net_cr in gl_rows:
        amt = Decimal(net_cr or ZERO)
        if src_mod == JournalSourceModule.AP.value:
            ap_mod += amt
        elif src_mod == JournalSourceModule.PAYMENTS.value:
            pay_mod += amt
        else:
            other += amt
    ap_mod = round2(ap_mod)
    pay_mod = round2(pay_mod)
    other = round2(other)
    gl_bal = round2(ap_mod + pay_mod + other)
    variance = round2(subledger - gl_bal)

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.ap_reconciliation.viewed",
        resource_type="fin_account",
        resource_id=str(ap_acct.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"as_of_date": as_of_date.isoformat(), "variance": str(variance)},
    )
    return ApControlReconciliationRead(
        as_of_date=as_of_date,
        currency=currency,
        ap_account_id=ap_acct.id,
        ap_account_code=ap_acct.code,
        bills_total=bills_tot,
        credit_notes_total=cn_tot,
        debit_notes_total=dn_tot,
        net_applied_payments=net_applied_payments,
        subledger_balance=subledger,
        gl_ap_module_posted=ap_mod,
        gl_payments_module_posted=pay_mod,
        gl_manual_or_other=other,
        gl_control_balance=gl_bal,
        variance=variance,
        is_reconciled=(variance == ZERO and other == ZERO),
    )


async def get_grni_control_reconciliation(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    as_of_date: date,
    request: Request | None = None,
) -> GrniControlReconciliationRead:
    """Reconcile historical GRNI (2150) components and flag any unexplained residuals."""
    require_ap_permission(principal, "finance:ap_reconciliation:read")
    tenant_id = principal.active_organization_id
    settings_row = await load_org_settings_ap(session, tenant_id=tenant_id)
    currency = require_ap_gl_ready(settings_row)
    grni_acct = await resolve_ap_system_account(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        subtype="grni",
        expected_types=LIABILITY_TYPES,
        for_share=False,
    )

    residuals: list[str] = []

    opening_seeded = round2(
        Decimal(
            (
                await session.scalar(
                    select(func.coalesce(func.sum(InvGlOpeningGrnLine.seeded_amount), ZERO)).where(
                        InvGlOpeningGrnLine.tenant_id == tenant_id,
                        InvGlOpeningGrnLine.status == OpeningGrnLineStatus.OPENING_SEEDED.value,
                        InvGlOpeningGrnLine.cutover_date <= as_of_date,
                    )
                )
            )
            or ZERO
        )
    )

    # Post-cutover GRN credits (excluding pre-cutover rows which belong to opening_seeded)
    post_grn_rows = (
        await session.execute(
            select(
                ProcGoodsReceipt.grn_number,
                ProcGoodsReceiptLine.grni_credit_amount,
                ProcGoodsReceiptLine.quantity_received,
                ProcGoodsReceiptLine.unit_cost,
            )
            .join(
                ProcGoodsReceiptLine,
                (ProcGoodsReceiptLine.tenant_id == ProcGoodsReceipt.tenant_id)
                & (ProcGoodsReceiptLine.goods_receipt_id == ProcGoodsReceipt.id),
            )
            .join(
                FinJournalEntry,
                (FinJournalEntry.tenant_id == ProcGoodsReceipt.tenant_id)
                & (FinJournalEntry.id == ProcGoodsReceipt.journal_entry_id),
            )
            .where(
                ProcGoodsReceipt.tenant_id == tenant_id,
                ProcGoodsReceipt.journal_entry_id.is_not(None),
                ProcGoodsReceipt.pre_cutover_gl_status.is_(None),
                FinJournalEntry.posting_date <= as_of_date,
                ProcGoodsReceipt.deleted_at.is_(None),
            )
        )
    ).all()
    post_grn_credits = ZERO
    for grn_no, g_cr, qty_r, u_cost in post_grn_rows:
        if g_cr is not None:
            post_grn_credits = round2(post_grn_credits + Decimal(g_cr))
        else:
            est = round2(Decimal(qty_r) * Decimal(u_cost))
            post_grn_credits = round2(post_grn_credits + est)
            residuals.append(f"Historical GRN {grn_no} lacks persisted grni_credit_amount.")

    # Post-cutover RTS debits (split unbilled vs billed)
    rts_rows = (
        await session.execute(
            select(
                ProcGoodsReceiptReversal.reversal_number,
                ProcGoodsReceiptReversalLine.grni_debit_amount,
                ProcGoodsReceiptReversalLine.billed_grni_debit_amount,
                ProcGoodsReceiptReversalLine.quantity_returned,
                ProcGoodsReceiptReversalLine.commercial_unit_cost,
            )
            .join(
                ProcGoodsReceiptReversalLine,
                (ProcGoodsReceiptReversalLine.tenant_id == ProcGoodsReceiptReversal.tenant_id)
                & (ProcGoodsReceiptReversalLine.reversal_id == ProcGoodsReceiptReversal.id),
            )
            .join(
                FinJournalEntry,
                (FinJournalEntry.tenant_id == ProcGoodsReceiptReversal.tenant_id)
                & (FinJournalEntry.id == ProcGoodsReceiptReversal.journal_entry_id),
            )
            .where(
                ProcGoodsReceiptReversal.tenant_id == tenant_id,
                ProcGoodsReceiptReversal.journal_entry_id.is_not(None),
                FinJournalEntry.posting_date <= as_of_date,
            )
        )
    ).all()
    unbilled_rts_dr = ZERO
    billed_rts_dr = ZERO
    for rev_no, g_dr, b_dr, q_ret, c_cost in rts_rows:
        if g_dr is not None:
            b_val = Decimal(b_dr or ZERO)
            unbilled_rts_dr = round2(unbilled_rts_dr + (Decimal(g_dr) - b_val))
            billed_rts_dr = round2(billed_rts_dr + b_val)
        else:
            residuals.append(f"Historical RTS {rev_no} lacks persisted GRNI allocation metadata.")
            unbilled_rts_dr = round2(unbilled_rts_dr + round2(Decimal(q_ret) * Decimal(c_cost)))

    posted_bill_grni_dr = round2(
        Decimal(
            (
                await session.scalar(
                    select(func.coalesce(func.sum(ApBillLine.grni_amount), ZERO))
                    .join(
                        ApBill,
                        (ApBill.tenant_id == ApBillLine.tenant_id)
                        & (ApBill.id == ApBillLine.bill_id),
                    )
                    .where(
                        ApBillLine.tenant_id == tenant_id,
                        ApBill.deleted_at.is_(None),
                        ApBill.bill_kind == ApBillKind.PO_GRN.value,
                        ApBill.posting_date <= as_of_date,
                        or_(
                            ApBill.status == ApBillStatus.POSTED.value,
                            and_(
                                ApBill.status == ApBillStatus.VOID.value,
                                ApBill.void_date > as_of_date,
                            ),
                        ),
                    )
                )
            )
            or ZERO
        )
    )
    posted_ret_note_cr = round2(
        Decimal(
            (
                await session.scalar(
                    select(func.coalesce(func.sum(ApCreditDebitNoteLine.grni_amount), ZERO))
                    .join(
                        ApCreditDebitNote,
                        (ApCreditDebitNote.tenant_id == ApCreditDebitNoteLine.tenant_id)
                        & (ApCreditDebitNote.id == ApCreditDebitNoteLine.note_id),
                    )
                    .where(
                        ApCreditDebitNoteLine.tenant_id == tenant_id,
                        ApCreditDebitNoteLine.is_quantity_settlement.is_(True),
                        ApCreditDebitNote.deleted_at.is_(None),
                        ApCreditDebitNote.note_type == ApNoteType.DEBIT_NOTE.value,
                        ApCreditDebitNote.posting_date <= as_of_date,
                        or_(
                            ApCreditDebitNote.status == ApNoteStatus.POSTED.value,
                            and_(
                                ApCreditDebitNote.status == ApNoteStatus.VOID.value,
                                ApCreditDebitNote.void_date > as_of_date,
                            ),
                        ),
                    )
                )
            )
            or ZERO
        )
    )

    subledger = round2(
        opening_seeded
        + post_grn_credits
        + posted_ret_note_cr
        - unbilled_rts_dr
        - billed_rts_dr
        - posted_bill_grni_dr
    )

    # GL credit-normal 2150 GRNI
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
                (FinJournalEntry.tenant_id == FinJournalLine.tenant_id)
                & (FinJournalEntry.id == FinJournalLine.journal_entry_id),
            )
            .where(
                FinJournalLine.tenant_id == tenant_id,
                FinJournalLine.account_id == grni_acct.id,
                FinJournalEntry.deleted_at.is_(None),
                FinJournalEntry.status.in_(
                    (JournalEntryStatus.POSTED.value, JournalEntryStatus.REVERSED.value)
                ),
                FinJournalEntry.posting_date <= as_of_date,
            )
            .group_by(FinJournalEntry.source_module)
        )
    ).all()
    sys_tot = ZERO
    other = ZERO
    for src_mod, net_cr in gl_rows:
        amt = Decimal(net_cr or ZERO)
        if src_mod in (
            JournalSourceModule.INVENTORY.value,
            JournalSourceModule.PROCUREMENT.value,
            JournalSourceModule.AP.value,
        ):
            sys_tot += amt
        else:
            other += amt
    sys_tot = round2(sys_tot)
    other = round2(other)
    gl_bal = round2(sys_tot + other)
    variance = round2(subledger - gl_bal)
    if variance != ZERO:
        residuals.append(f"Subledger-to-GL GRNI variance of {variance} detected.")

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.grni_reconciliation.viewed",
        resource_type="fin_account",
        resource_id=str(grni_acct.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"as_of_date": as_of_date.isoformat(), "variance": str(variance)},
    )
    return GrniControlReconciliationRead(
        as_of_date=as_of_date,
        currency=currency,
        grni_account_id=grni_acct.id,
        grni_account_code=grni_acct.code,
        opening_seeded_grni=opening_seeded,
        post_cutover_grn_credits=post_grn_credits,
        unbilled_rts_debits=unbilled_rts_dr,
        billed_rts_pending_debits=billed_rts_dr,
        posted_bill_grni_debits=posted_bill_grni_dr,
        posted_return_note_credits=posted_ret_note_cr,
        subledger_grni_balance=subledger,
        gl_procurement_ap_posted=sys_tot,
        gl_manual_or_other=other,
        gl_grni_balance=gl_bal,
        variance=variance,
        unexplained_residuals=residuals,
        is_reconciled=(variance == ZERO and other == ZERO and len(residuals) == 0),
    )


async def get_supplier_outstanding(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    supplier_id: UUID,
    as_of_date: date,
) -> SupplierOutstandingRead:
    """Buyer-perspective outstanding balance (`amount_paid=0.00` until Phase 3D-3)."""
    require_ap_permission(principal, "finance:ap_bills:read")
    tenant_id = principal.active_organization_id
    settings_row = await load_org_settings_ap(session, tenant_id=tenant_id)
    currency = require_ap_gl_ready(settings_row)
    sup = await session.scalar(
        select(ProcSupplier).where(
            ProcSupplier.tenant_id == tenant_id,
            ProcSupplier.id == supplier_id,
            ProcSupplier.deleted_at.is_(None),
        )
    )
    if sup is None:
        raise NotFoundError("Supplier not found.")
    bills_tot, cn_tot, dn_tot = await _sum_effective_ap_docs(
        session, tenant_id=tenant_id, as_of_date=as_of_date, supplier_id=supplier_id
    )
    from sqlalchemy import case

    from app.modules.payments.models import (
        AllocationKind,
        FinPayment,
        FinPaymentAllocation,
        FinPaymentEvent,
        PaymentDirection,
        PaymentStatus,
    )

    alloc_expr = case(
        (
            FinPaymentAllocation.allocation_kind == AllocationKind.APPLY.value,
            FinPaymentAllocation.amount,
        ),
        else_=-FinPaymentAllocation.amount,
    )
    amount_paid = round2(
        Decimal(
            (
                await session.scalar(
                    select(func.coalesce(func.sum(alloc_expr), ZERO))
                    .join(
                        FinPaymentEvent,
                        and_(
                            FinPaymentEvent.tenant_id == FinPaymentAllocation.tenant_id,
                            FinPaymentEvent.id == FinPaymentAllocation.event_id,
                        ),
                    )
                    .join(
                        ApBill,
                        and_(
                            ApBill.tenant_id == FinPaymentAllocation.tenant_id,
                            ApBill.id == FinPaymentAllocation.bill_id,
                        ),
                    )
                    .where(
                        FinPaymentAllocation.tenant_id == tenant_id,
                        FinPaymentAllocation.bill_id.is_not(None),
                        ApBill.supplier_id == supplier_id,
                        FinPaymentEvent.effective_date <= as_of_date,
                    )
                )
            )
            or ZERO
        )
    )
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
                        FinPayment.direction == PaymentDirection.SUPPLIER_PAYMENT.value,
                        FinPayment.supplier_id == supplier_id,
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
    return SupplierOutstandingRead(
        supplier_id=supplier_id,
        as_of_date=as_of_date,
        currency=currency,
        posted_bills_total=bills_tot,
        posted_credit_notes_total=cn_tot,
        posted_debit_notes_total=dn_tot,
        amount_paid=amount_paid,
        outstanding_balance=round2(bills_tot + cn_tot - dn_tot - amount_paid),
        available_supplier_advance=adv_total,
    )
