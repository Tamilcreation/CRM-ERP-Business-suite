"""Authoritative GRNI pool reconstruction & cumulative allocation (B3, B4, B5, Option 1).

Shared by both `receipts_service.py` (post-cutover GRN/RTS) and `app/modules/ap/*`
(supplier billing & RTS-credit settlement) so every partial receipt, partial return,
partial bill, and void reconciles to `0.00` exact.

Safeguards:
1. Frozen `seeded_amount` / `seeded_unit_cost` drive `opening_seeded` GRNI clearing.
2. Cumulative rounded allocation clears the exact original recorded GRNI amount across
   both partial billing and partial returns (e.g., 3.3333 + 3.3333 + 3.3334 = 10.0000).
3. Already-billed returns (`billed_qty_returned`) are tracked separately from unbilled
   and unseeded stock, awaiting linked AP Debit Note settlement.
4. Historical GRNs/RTS lacking post-0020 metadata reconcile reconstructed sums against
   actual posted journals; unexplained residuals raise
   `409 historical_grni_reconciliation_mismatch`.
5. Option 1 deterministic fallback when `return_attribution='auto'`:
   unseeded (`legacy_unposted`) -> `opening_seeded` -> `already_billed`.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal
from uuid import UUID

from app.core.exceptions import AppError, ConflictError
from app.modules.ap.models import (
    ApBill,
    ApBillLine,
    ApBillStatus,
    ApCreditDebitNote,
    ApCreditDebitNoteLine,
    ApNoteStatus,
    ApNoteType,
)
from app.modules.finance.models import AccountType, FinAccount, FinJournalEntry, FinJournalLine
from app.modules.inventory_gl.models import InvGlOpeningGrnLine, OpeningGrnLineStatus
from app.modules.organizations.models import OrganizationSetting
from app.modules.procurement.models import (
    ProcGoodsReceipt,
    ProcGoodsReceiptLine,
    ProcGoodsReceiptReversal,
    ProcGoodsReceiptReversalLine,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

ReturnAttribution = Literal["auto", "unseeded", "opening_seeded", "already_billed"]

ZERO_MONEY = Decimal("0.00")
ZERO_QTY = Decimal("0.0000")
MONEY_QUANT = Decimal("0.01")
QTY_QUANT = Decimal("0.0001")


def round2(value: Decimal) -> Decimal:
    return Decimal(value).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def quantize_qty(value: Decimal) -> Decimal:
    return Decimal(value).quantize(QTY_QUANT, rounding=ROUND_HALF_UP)


def allocate_cumulative(
    *,
    total_qty: Decimal,
    total_amount: Decimal,
    prior_qty: Decimal,
    prior_amount: Decimal,
    delta_qty: Decimal,
) -> Decimal:
    """Allocate monetary share of `total_amount` cumulatively so the final slice clears `0.00`."""
    if delta_qty <= ZERO_QTY:
        return ZERO_MONEY
    if total_qty <= ZERO_QTY:
        raise ConflictError("Cannot allocate GRNI against zero total quantity.")
    cum_qty = quantize_qty(prior_qty + delta_qty)
    if cum_qty > total_qty:
        raise ConflictError(
            f"Cumulative allocated quantity ({cum_qty}) exceeds pool quantity ({total_qty})."
        )
    if cum_qty == total_qty:
        return round2(total_amount - prior_amount)
    target_cum = round2(total_amount * cum_qty / total_qty)
    alloc = round2(target_cum - prior_amount)
    # Guard against negative rounding overshoot on near-zero amounts.
    if alloc < ZERO_MONEY:
        return ZERO_MONEY
    remaining = round2(total_amount - prior_amount)
    return min(alloc, remaining)


@dataclass(frozen=True, slots=True)
class GrniLinePoolState:
    """Reconstructed authoritative GRNI pool state for one posted GRN line."""

    grn_line_id: UUID
    kind: Literal["post_cutover", "opening_seeded", "legacy_unposted"]
    original_grni_qty: Decimal
    original_grni_amount: Decimal
    seeded_unit_cost: Decimal | None
    unseeded_qty_remaining: Decimal
    unbilled_grni_qty_remaining: Decimal
    unbilled_grni_amount_remaining: Decimal
    prior_unbilled_grni_qty_consumed: Decimal
    prior_unbilled_grni_amount_consumed: Decimal
    prior_billed_qty: Decimal
    prior_billed_grni_amount: Decimal
    prior_billed_returned_qty: Decimal
    prior_billed_returned_grni_amount: Decimal
    billed_returnable_qty_remaining: Decimal
    billed_returnable_amount_remaining: Decimal
    pending_credit_qty: Decimal
    historical_verified: bool


@dataclass(frozen=True, slots=True)
class RtsLineAllocation:
    """Exact per-line RTS allocation persisted on INSERT into reversal lines."""

    return_attribution: ReturnAttribution
    grni_qty_reversed: Decimal
    legacy_qty_reversed: Decimal
    billed_qty_returned: Decimal
    grni_debit_amount: Decimal
    billed_grni_debit_amount: Decimal
    legacy_adj_debit_amount: Decimal


async def _resolve_grni_account_id(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting | None,
) -> UUID | None:
    if settings_row is not None and settings_row.grni_account_id is not None:
        return settings_row.grni_account_id
    acct_id: UUID | None = await session.scalar(
        select(FinAccount.id).where(
            FinAccount.tenant_id == tenant_id,
            FinAccount.account_subtype == "grni",
            FinAccount.account_type == AccountType.LIABILITY.value,
            FinAccount.deleted_at.is_(None),
        )
    )
    return acct_id


async def _journal_grni_net_credit(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    grni_account_id: UUID,
    journal_entry_id: UUID,
) -> Decimal:
    val = await session.scalar(
        select(
            func.coalesce(
                func.sum(FinJournalLine.credit_amount - FinJournalLine.debit_amount),
                ZERO_MONEY,
            )
        )
        .join(
            FinJournalEntry,
            (FinJournalEntry.tenant_id == FinJournalLine.tenant_id)
            & (FinJournalEntry.id == FinJournalLine.journal_entry_id),
        )
        .where(
            FinJournalLine.tenant_id == tenant_id,
            FinJournalLine.journal_entry_id == journal_entry_id,
            FinJournalLine.account_id == grni_account_id,
            FinJournalEntry.deleted_at.is_(None),
        )
    )
    return round2(Decimal(val or ZERO_MONEY))


async def _verify_historical_grn_and_reversals(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting | None,
    grn: ProcGoodsReceipt,
    grn_line: ProcGoodsReceiptLine,
    snap: InvGlOpeningGrnLine | None,
    reversals: list[tuple[ProcGoodsReceiptReversal, ProcGoodsReceiptReversalLine]],
) -> None:
    """Safeguard #4: Reconcile historical rows lacking 0020 metadata against actual posted JEs."""
    grni_acct_id = await _resolve_grni_account_id(
        session, tenant_id=tenant_id, settings_row=settings_row
    )

    # 1. Post-cutover historical GRN missing grni_credit_amount
    if snap is None and grn.journal_entry_id is not None and grn_line.grni_credit_amount is None:
        if grni_acct_id is None:
            raise AppError(
                "Cannot verify historical GRN GRNI posting: GRNI account missing.",
                code="historical_grni_reconciliation_mismatch",
                status_code=409,
            )
        sibling_lines = list(
            (
                await session.execute(
                    select(ProcGoodsReceiptLine).where(
                        ProcGoodsReceiptLine.tenant_id == tenant_id,
                        ProcGoodsReceiptLine.goods_receipt_id == grn.id,
                    )
                )
            )
            .scalars()
            .all()
        )
        recon_total = round2(
            sum(
                (
                    ln.grni_credit_amount
                    if ln.grni_credit_amount is not None
                    else round2(ln.quantity_received * ln.unit_cost)
                    for ln in sibling_lines
                ),
                ZERO_MONEY,
            )
        )
        actual_je_cr = await _journal_grni_net_credit(
            session,
            tenant_id=tenant_id,
            grni_account_id=grni_acct_id,
            journal_entry_id=grn.journal_entry_id,
        )
        if actual_je_cr != recon_total:
            raise AppError(
                f"Historical GRN '{grn.grn_number}' reconstructed GRNI credit ({recon_total}) "
                f"does not match posted journal ({actual_je_cr}). Manual review required.",
                code="historical_grni_reconciliation_mismatch",
                status_code=409,
            )

    # 2. Historical post-cutover RTS rows missing 0020 allocation columns
    checked_rev_ids: set[UUID] = set()
    for rev, rl in reversals:
        if rev.journal_entry_id is None or rl.grni_qty_reversed is not None:
            continue
        if snap is not None and snap.status == OpeningGrnLineStatus.OPENING_SEEDED.value:
            # Pre-0020 3D-2a RTS on opening_seeded lines used grn_line.unit_cost without capping
            # seeded_qty; refuse silent assumption if cost or qty could diverge.
            if snap.seeded_unit_cost != rl.commercial_unit_cost:
                raise AppError(
                    f"Historical RTS '{rev.reversal_number}' on opening_seeded GRN line "
                    f"'{grn_line.id}' used commercial cost {rl.commercial_unit_cost} vs seeded "
                    f"cost {snap.seeded_unit_cost}. Unexplained GRNI residual requires review.",
                    code="historical_grni_reconciliation_mismatch",
                    status_code=409,
                )
            if grn_line.quantity_received > snap.seeded_qty:
                raise AppError(
                    f"Historical RTS '{rev.reversal_number}' on partially seeded GRN line "
                    f"'{grn_line.id}' lacks allocation metadata (unseeded vs seeded). "
                    "Unexplained GRNI residual requires review.",
                    code="historical_grni_reconciliation_mismatch",
                    status_code=409,
                )
        if rev.id in checked_rev_ids:
            continue
        checked_rev_ids.add(rev.id)
        if grni_acct_id is None:
            raise AppError(
                "Cannot verify historical RTS GRNI posting: GRNI account missing.",
                code="historical_grni_reconciliation_mismatch",
                status_code=409,
            )
        rev_lines = list(
            (
                await session.execute(
                    select(ProcGoodsReceiptReversalLine).where(
                        ProcGoodsReceiptReversalLine.tenant_id == tenant_id,
                        ProcGoodsReceiptReversalLine.reversal_id == rev.id,
                    )
                )
            )
            .scalars()
            .all()
        )
        grn_line_snaps = {
            s.grn_line_id: s
            for s in (
                await session.execute(
                    select(InvGlOpeningGrnLine).where(
                        InvGlOpeningGrnLine.tenant_id == tenant_id,
                        InvGlOpeningGrnLine.grn_line_id.in_([x.grn_line_id for x in rev_lines]),
                    )
                )
            )
            .scalars()
            .all()
        }
        recon_dr = ZERO_MONEY
        for x in rev_lines:
            if x.grni_debit_amount is not None:
                recon_dr = round2(recon_dr + x.grni_debit_amount)
            else:
                xs = grn_line_snaps.get(x.grn_line_id)
                if xs is not None and xs.status == OpeningGrnLineStatus.LEGACY_UNPOSTED.value:
                    continue
                recon_dr = round2(recon_dr + round2(x.quantity_returned * x.commercial_unit_cost))
        actual_je_dr = -await _journal_grni_net_credit(
            session,
            tenant_id=tenant_id,
            grni_account_id=grni_acct_id,
            journal_entry_id=rev.journal_entry_id,
        )
        if actual_je_dr != recon_dr:
            raise AppError(
                f"Historical RTS '{rev.reversal_number}' reconstructed GRNI debit ({recon_dr}) "
                f"does not match posted journal ({actual_je_dr}). Manual review required.",
                code="historical_grni_reconciliation_mismatch",
                status_code=409,
            )


@dataclass(frozen=True, slots=True)
class GrniLinePoolResult:
    """Batch pool lookup result distinguishing historical mismatches from zero balances."""

    pool: GrniLinePoolState | None
    availability_status: Literal["available", "historical_mismatch"]
    availability_message: str | None = None


def _build_pool_state_from_rows(
    *,
    grn_line: ProcGoodsReceiptLine,
    snap: InvGlOpeningGrnLine | None,
    rev_rows: list[tuple[ProcGoodsReceiptReversal, ProcGoodsReceiptReversalLine]],
    posted_bill_lines: list[ApBillLine],
    settled_credit_qty: Decimal,
    historical_verified: bool,
) -> GrniLinePoolState:
    """Pure reconstruction of GRNI pool state from pre-loaded rows (single source of truth)."""
    prior_billed_qty = quantize_qty(sum((bl.quantity for bl in posted_bill_lines), ZERO_QTY))
    prior_billed_amt = round2(sum((bl.grni_amount for bl in posted_bill_lines), ZERO_MONEY))

    if snap is not None and snap.status == OpeningGrnLineStatus.LEGACY_UNPOSTED.value:
        pre_and_post_rts = quantize_qty(sum((rl.quantity_returned for _, rl in rev_rows), ZERO_QTY))
        unseeded_rem = max(ZERO_QTY, quantize_qty(grn_line.quantity_received - pre_and_post_rts))
        return GrniLinePoolState(
            grn_line_id=grn_line.id,
            kind="legacy_unposted",
            original_grni_qty=ZERO_QTY,
            original_grni_amount=ZERO_MONEY,
            seeded_unit_cost=None,
            unseeded_qty_remaining=unseeded_rem,
            unbilled_grni_qty_remaining=ZERO_QTY,
            unbilled_grni_amount_remaining=ZERO_MONEY,
            prior_unbilled_grni_qty_consumed=ZERO_QTY,
            prior_unbilled_grni_amount_consumed=ZERO_MONEY,
            prior_billed_qty=prior_billed_qty,
            prior_billed_grni_amount=prior_billed_amt,
            prior_billed_returned_qty=ZERO_QTY,
            prior_billed_returned_grni_amount=ZERO_MONEY,
            billed_returnable_qty_remaining=ZERO_QTY,
            billed_returnable_amount_remaining=ZERO_MONEY,
            pending_credit_qty=ZERO_QTY,
            historical_verified=historical_verified,
        )

    if snap is not None and snap.status == OpeningGrnLineStatus.OPENING_SEEDED.value:
        pre_cutover_rts = ZERO_QTY
        prior_unseeded_rts_qty = ZERO_QTY
        prior_seeded_rts_qty = ZERO_QTY
        prior_seeded_rts_amt = ZERO_MONEY
        prior_billed_ret_qty = ZERO_QTY
        prior_billed_ret_amt = ZERO_MONEY
        for rev, rl in rev_rows:
            if rev.journal_entry_id is None:
                pre_cutover_rts = quantize_qty(pre_cutover_rts + rl.quantity_returned)
            elif rl.grni_qty_reversed is not None:
                prior_unseeded_rts_qty = quantize_qty(
                    prior_unseeded_rts_qty + (rl.legacy_qty_reversed or ZERO_QTY)
                )
                prior_seeded_rts_qty = quantize_qty(prior_seeded_rts_qty + rl.grni_qty_reversed)
                unbilled_part = round2(
                    (rl.grni_debit_amount or ZERO_MONEY)
                    - (rl.billed_grni_debit_amount or ZERO_MONEY)
                )
                prior_seeded_rts_amt = round2(prior_seeded_rts_amt + unbilled_part)
                prior_billed_ret_qty = quantize_qty(
                    prior_billed_ret_qty + (rl.billed_qty_returned or ZERO_QTY)
                )
                prior_billed_ret_amt = round2(
                    prior_billed_ret_amt + (rl.billed_grni_debit_amount or ZERO_MONEY)
                )
            else:
                # Historical post-cutover RTS passed Safeguard #4 checks above.
                prior_seeded_rts_qty = quantize_qty(prior_seeded_rts_qty + rl.quantity_returned)
                prior_seeded_rts_amt = round2(
                    prior_seeded_rts_amt + round2(rl.quantity_returned * rl.commercial_unit_cost)
                )

        net_at_cutover = max(ZERO_QTY, quantize_qty(grn_line.quantity_received - pre_cutover_rts))
        unseeded_total = max(ZERO_QTY, quantize_qty(net_at_cutover - snap.seeded_qty))
        unseeded_rem = max(ZERO_QTY, quantize_qty(unseeded_total - prior_unseeded_rts_qty))

        prior_consumed_qty = quantize_qty(prior_seeded_rts_qty + prior_billed_qty)
        prior_consumed_amt = round2(prior_seeded_rts_amt + prior_billed_amt)
        unbilled_rem_qty = max(ZERO_QTY, quantize_qty(snap.seeded_qty - prior_consumed_qty))
        unbilled_rem_amt = max(ZERO_MONEY, round2(snap.seeded_amount - prior_consumed_amt))
        billed_ret_qty_rem = max(ZERO_QTY, quantize_qty(prior_billed_qty - prior_billed_ret_qty))
        billed_ret_amt_rem = max(ZERO_MONEY, round2(prior_billed_amt - prior_billed_ret_amt))
        pending_credit_qty = max(ZERO_QTY, quantize_qty(prior_billed_ret_qty - settled_credit_qty))

        return GrniLinePoolState(
            grn_line_id=grn_line.id,
            kind="opening_seeded",
            original_grni_qty=snap.seeded_qty,
            original_grni_amount=snap.seeded_amount,
            seeded_unit_cost=snap.seeded_unit_cost,
            unseeded_qty_remaining=unseeded_rem,
            unbilled_grni_qty_remaining=unbilled_rem_qty,
            unbilled_grni_amount_remaining=unbilled_rem_amt,
            prior_unbilled_grni_qty_consumed=prior_consumed_qty,
            prior_unbilled_grni_amount_consumed=prior_consumed_amt,
            prior_billed_qty=prior_billed_qty,
            prior_billed_grni_amount=prior_billed_amt,
            prior_billed_returned_qty=prior_billed_ret_qty,
            prior_billed_returned_grni_amount=prior_billed_ret_amt,
            billed_returnable_qty_remaining=billed_ret_qty_rem,
            billed_returnable_amount_remaining=billed_ret_amt_rem,
            pending_credit_qty=pending_credit_qty,
            historical_verified=historical_verified,
        )

    # Post-cutover GRN line
    orig_qty = grn_line.quantity_received
    orig_amt = (
        grn_line.grni_credit_amount
        if grn_line.grni_credit_amount is not None
        else round2(orig_qty * grn_line.unit_cost)
    )
    prior_unbilled_rts_qty = ZERO_QTY
    prior_unbilled_rts_amt = ZERO_MONEY
    prior_billed_ret_qty = ZERO_QTY
    prior_billed_ret_amt = ZERO_MONEY
    for _rev, rl in rev_rows:
        if rl.grni_qty_reversed is not None:
            prior_unbilled_rts_qty = quantize_qty(prior_unbilled_rts_qty + rl.grni_qty_reversed)
            unbilled_part = round2(
                (rl.grni_debit_amount or ZERO_MONEY)
                - (rl.billed_grni_debit_amount or ZERO_MONEY)
            )
            prior_unbilled_rts_amt = round2(prior_unbilled_rts_amt + unbilled_part)
            prior_billed_ret_qty = quantize_qty(
                prior_billed_ret_qty + (rl.billed_qty_returned or ZERO_QTY)
            )
            prior_billed_ret_amt = round2(
                prior_billed_ret_amt + (rl.billed_grni_debit_amount or ZERO_MONEY)
            )
        else:
            prior_unbilled_rts_qty = quantize_qty(prior_unbilled_rts_qty + rl.quantity_returned)
            prior_unbilled_rts_amt = round2(
                prior_unbilled_rts_amt + round2(rl.quantity_returned * rl.commercial_unit_cost)
            )

    prior_consumed_qty = quantize_qty(prior_unbilled_rts_qty + prior_billed_qty)
    prior_consumed_amt = round2(prior_unbilled_rts_amt + prior_billed_amt)
    unbilled_rem_qty = max(ZERO_QTY, quantize_qty(orig_qty - prior_consumed_qty))
    unbilled_rem_amt = max(ZERO_MONEY, round2(orig_amt - prior_consumed_amt))
    billed_ret_qty_rem = max(ZERO_QTY, quantize_qty(prior_billed_qty - prior_billed_ret_qty))
    billed_ret_amt_rem = max(ZERO_MONEY, round2(prior_billed_amt - prior_billed_ret_amt))
    pending_credit_qty = max(ZERO_QTY, quantize_qty(prior_billed_ret_qty - settled_credit_qty))

    return GrniLinePoolState(
        grn_line_id=grn_line.id,
        kind="post_cutover",
        original_grni_qty=orig_qty,
        original_grni_amount=orig_amt,
        seeded_unit_cost=None,
        unseeded_qty_remaining=ZERO_QTY,
        unbilled_grni_qty_remaining=unbilled_rem_qty,
        unbilled_grni_amount_remaining=unbilled_rem_amt,
        prior_unbilled_grni_qty_consumed=prior_consumed_qty,
        prior_unbilled_grni_amount_consumed=prior_consumed_amt,
        prior_billed_qty=prior_billed_qty,
        prior_billed_grni_amount=prior_billed_amt,
        prior_billed_returned_qty=prior_billed_ret_qty,
        prior_billed_returned_grni_amount=prior_billed_ret_amt,
        billed_returnable_qty_remaining=billed_ret_qty_rem,
        billed_returnable_amount_remaining=billed_ret_amt_rem,
        pending_credit_qty=pending_credit_qty,
        historical_verified=historical_verified,
    )


async def load_settled_qty_by_reversal_line_ids(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    reversal_line_ids: list[UUID],
) -> dict[UUID, Decimal]:
    """Batched lookup of posted AP Debit Note settlement quantities per RTS reversal line."""
    if not reversal_line_ids:
        return {}
    rows = (
        await session.execute(
            select(
                ApCreditDebitNoteLine.grn_reversal_line_id,
                func.coalesce(func.sum(ApCreditDebitNoteLine.quantity), ZERO_QTY),
            )
            .join(
                ApCreditDebitNote,
                (ApCreditDebitNote.tenant_id == ApCreditDebitNoteLine.tenant_id)
                & (ApCreditDebitNote.id == ApCreditDebitNoteLine.note_id),
            )
            .where(
                ApCreditDebitNoteLine.tenant_id == tenant_id,
                ApCreditDebitNoteLine.grn_reversal_line_id.in_(reversal_line_ids),
                ApCreditDebitNoteLine.is_quantity_settlement.is_(True),
                ApCreditDebitNote.deleted_at.is_(None),
                ApCreditDebitNote.status == ApNoteStatus.POSTED.value,
                ApCreditDebitNote.note_type == ApNoteType.DEBIT_NOTE.value,
            )
            .group_by(ApCreditDebitNoteLine.grn_reversal_line_id)
        )
    ).all()
    return {rl_id: quantize_qty(Decimal(qty or ZERO_QTY)) for rl_id, qty in rows if rl_id}


async def load_grni_line_pool_states_batch(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting | None,
    pairs: list[tuple[ProcGoodsReceipt, ProcGoodsReceiptLine]],
) -> dict[UUID, GrniLinePoolResult]:
    """Load GRNI pool state for many GRN lines in constant batched queries (no N+1).

    Catches ONLY `AppError(code='historical_grni_reconciliation_mismatch')` per line so
    unrelated failures always propagate.
    """
    if not pairs:
        return {}
    line_ids = [gl.id for _, gl in pairs]

    snaps = {
        s.grn_line_id: s
        for s in (
            await session.execute(
                select(InvGlOpeningGrnLine).where(
                    InvGlOpeningGrnLine.tenant_id == tenant_id,
                    InvGlOpeningGrnLine.grn_line_id.in_(line_ids),
                )
            )
        )
        .scalars()
        .all()
    }

    rev_by_line: dict[UUID, list[tuple[ProcGoodsReceiptReversal, ProcGoodsReceiptReversalLine]]] = (
        {}
    )
    all_rev_line_ids: list[UUID] = []
    for rev, rl in (
        await session.execute(
            select(ProcGoodsReceiptReversal, ProcGoodsReceiptReversalLine)
            .join(
                ProcGoodsReceiptReversalLine,
                (ProcGoodsReceiptReversalLine.tenant_id == ProcGoodsReceiptReversal.tenant_id)
                & (ProcGoodsReceiptReversalLine.reversal_id == ProcGoodsReceiptReversal.id),
            )
            .where(
                ProcGoodsReceiptReversalLine.tenant_id == tenant_id,
                ProcGoodsReceiptReversalLine.grn_line_id.in_(line_ids),
            )
            .order_by(
                ProcGoodsReceiptReversal.posted_at.asc(),
                ProcGoodsReceiptReversalLine.line_number.asc(),
            )
        )
    ).all():
        rev_by_line.setdefault(rl.grn_line_id, []).append((rev, rl))
        all_rev_line_ids.append(rl.id)

    bills_by_line: dict[UUID, list[ApBillLine]] = {}
    for bl in (
        (
            await session.execute(
                select(ApBillLine)
                .join(
                    ApBill,
                    (ApBill.tenant_id == ApBillLine.tenant_id)
                    & (ApBill.id == ApBillLine.bill_id),
                )
                .where(
                    ApBillLine.tenant_id == tenant_id,
                    ApBillLine.grn_line_id.in_(line_ids),
                    ApBill.deleted_at.is_(None),
                    ApBill.status == ApBillStatus.POSTED.value,
                )
            )
        )
        .scalars()
        .all()
    ):
        if bl.grn_line_id is not None:
            bills_by_line.setdefault(bl.grn_line_id, []).append(bl)

    settled_by_rl = await load_settled_qty_by_reversal_line_ids(
        session, tenant_id=tenant_id, reversal_line_ids=all_rev_line_ids
    )

    results: dict[UUID, GrniLinePoolResult] = {}
    for grn, gl in pairs:
        snap = snaps.get(gl.id)
        rev_rows = rev_by_line.get(gl.id, [])
        needs_hist_check = (
            snap is None
            and grn.journal_entry_id is not None
            and gl.grni_credit_amount is None
        ) or any(
            rev.journal_entry_id is not None and rl.grni_qty_reversed is None
            for rev, rl in rev_rows
        )
        if needs_hist_check:
            try:
                await _verify_historical_grn_and_reversals(
                    session,
                    tenant_id=tenant_id,
                    settings_row=settings_row,
                    grn=grn,
                    grn_line=gl,
                    snap=snap,
                    reversals=rev_rows,
                )
            except AppError as exc:
                if exc.code != "historical_grni_reconciliation_mismatch":
                    raise
                results[gl.id] = GrniLinePoolResult(
                    pool=None,
                    availability_status="historical_mismatch",
                    availability_message=exc.message,
                )
                continue

        settled_total = quantize_qty(
            sum((settled_by_rl.get(rl.id, ZERO_QTY) for _, rl in rev_rows), ZERO_QTY)
        )
        pool = _build_pool_state_from_rows(
            grn_line=gl,
            snap=snap,
            rev_rows=rev_rows,
            posted_bill_lines=bills_by_line.get(gl.id, []),
            settled_credit_qty=settled_total,
            historical_verified=True,
        )
        results[gl.id] = GrniLinePoolResult(
            pool=pool,
            availability_status="available",
            availability_message=None,
        )
    return results


async def load_grni_line_pool_state(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting | None,
    grn: ProcGoodsReceipt,
    grn_line: ProcGoodsReceiptLine,
) -> GrniLinePoolState:
    """Reconstruct authoritative remaining quantities and amounts for one GRN line."""
    snap = await session.scalar(
        select(InvGlOpeningGrnLine).where(
            InvGlOpeningGrnLine.tenant_id == tenant_id,
            InvGlOpeningGrnLine.grn_line_id == grn_line.id,
        )
    )
    rev_rows: list[tuple[ProcGoodsReceiptReversal, ProcGoodsReceiptReversalLine]] = [
        (row[0], row[1])
        for row in (
            await session.execute(
                select(ProcGoodsReceiptReversal, ProcGoodsReceiptReversalLine)
                .join(
                    ProcGoodsReceiptReversalLine,
                    (ProcGoodsReceiptReversalLine.tenant_id == ProcGoodsReceiptReversal.tenant_id)
                    & (ProcGoodsReceiptReversalLine.reversal_id == ProcGoodsReceiptReversal.id),
                )
                .where(
                    ProcGoodsReceiptReversalLine.tenant_id == tenant_id,
                    ProcGoodsReceiptReversalLine.grn_line_id == grn_line.id,
                )
                .order_by(
                    ProcGoodsReceiptReversal.posted_at.asc(),
                    ProcGoodsReceiptReversalLine.line_number.asc(),
                )
            )
        ).all()
    ]

    if (
        snap is None and grn.journal_entry_id is not None and grn_line.grni_credit_amount is None
    ) or any(
        rev.journal_entry_id is not None and rl.grni_qty_reversed is None
        for rev, rl in rev_rows
    ):
        await _verify_historical_grn_and_reversals(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            grn=grn,
            grn_line=grn_line,
            snap=snap,
            reversals=rev_rows,
        )

    posted_bill_lines = list(
        (
            await session.execute(
                select(ApBillLine)
                .join(
                    ApBill,
                    (ApBill.tenant_id == ApBillLine.tenant_id)
                    & (ApBill.id == ApBillLine.bill_id),
                )
                .where(
                    ApBillLine.tenant_id == tenant_id,
                    ApBillLine.grn_line_id == grn_line.id,
                    ApBill.deleted_at.is_(None),
                    ApBill.status == ApBillStatus.POSTED.value,
                )
            )
        )
        .scalars()
        .all()
    )
    rev_line_ids = [rl.id for _, rl in rev_rows]
    settled_map = await load_settled_qty_by_reversal_line_ids(
        session, tenant_id=tenant_id, reversal_line_ids=rev_line_ids
    )
    settled_credit_qty = quantize_qty(
        sum((settled_map.get(rl_id, ZERO_QTY) for rl_id in rev_line_ids), ZERO_QTY)
    )
    return _build_pool_state_from_rows(
        grn_line=grn_line,
        snap=snap,
        rev_rows=rev_rows,
        posted_bill_lines=posted_bill_lines,
        settled_credit_qty=settled_credit_qty,
        historical_verified=True,
    )


def compute_rts_line_allocation(
    *,
    pool: GrniLinePoolState,
    quantity_returned: Decimal,
    commercial_unit_cost: Decimal,
    return_attribution: ReturnAttribution = "auto",
) -> RtsLineAllocation:
    """Split an RTS quantity across unseeded -> opening_seeded -> already_billed (Option 1)."""
    qty = quantize_qty(quantity_returned)
    legacy_qty = ZERO_QTY
    grni_qty = ZERO_QTY
    billed_qty = ZERO_QTY

    if return_attribution == "unseeded":
        if qty > pool.unseeded_qty_remaining:
            raise ConflictError(
                f"Requested unseeded return ({qty}) exceeds remaining unseeded qty "
                f"({pool.unseeded_qty_remaining})."
            )
        legacy_qty = qty
    elif return_attribution == "opening_seeded":
        if pool.kind != "opening_seeded":
            raise AppError(
                "return_attribution='opening_seeded' is only valid on opening_seeded GRN lines.",
                code="validation_error",
                status_code=422,
            )
        if qty > pool.unbilled_grni_qty_remaining:
            raise ConflictError(
                f"Requested opening_seeded return ({qty}) exceeds remaining unbilled seeded qty "
                f"({pool.unbilled_grni_qty_remaining})."
            )
        grni_qty = qty
    elif return_attribution == "already_billed":
        if qty > pool.billed_returnable_qty_remaining:
            raise ConflictError(
                f"Requested already_billed return ({qty}) exceeds returnable billed qty "
                f"({pool.billed_returnable_qty_remaining})."
            )
        billed_qty = qty
    else:
        # Option 1 deterministic fallback: unseeded -> unbilled GRNI/seeded -> already_billed.
        rem = qty
        if pool.unseeded_qty_remaining > ZERO_QTY and rem > ZERO_QTY:
            take = min(rem, pool.unseeded_qty_remaining)
            legacy_qty = quantize_qty(take)
            rem = quantize_qty(rem - take)
        if pool.unbilled_grni_qty_remaining > ZERO_QTY and rem > ZERO_QTY:
            take = min(rem, pool.unbilled_grni_qty_remaining)
            grni_qty = quantize_qty(take)
            rem = quantize_qty(rem - take)
        if pool.billed_returnable_qty_remaining > ZERO_QTY and rem > ZERO_QTY:
            take = min(rem, pool.billed_returnable_qty_remaining)
            billed_qty = quantize_qty(take)
            rem = quantize_qty(rem - take)
        if rem > ZERO_QTY:
            raise ConflictError(
                f"Return quantity ({qty}) exceeds total available unseeded/GRNI/billed pool "
                f"on GRN line '{pool.grn_line_id}' (short by {rem})."
            )

    legacy_amt = round2(legacy_qty * commercial_unit_cost) if legacy_qty > ZERO_QTY else ZERO_MONEY
    unbilled_grni_amt = (
        allocate_cumulative(
            total_qty=pool.original_grni_qty,
            total_amount=pool.original_grni_amount,
            prior_qty=pool.prior_unbilled_grni_qty_consumed,
            prior_amount=pool.prior_unbilled_grni_amount_consumed,
            delta_qty=grni_qty,
        )
        if grni_qty > ZERO_QTY
        else ZERO_MONEY
    )
    billed_grni_amt = (
        allocate_cumulative(
            total_qty=pool.prior_billed_qty,
            total_amount=pool.prior_billed_grni_amount,
            prior_qty=pool.prior_billed_returned_qty,
            prior_amount=pool.prior_billed_returned_grni_amount,
            delta_qty=billed_qty,
        )
        if billed_qty > ZERO_QTY
        else ZERO_MONEY
    )
    return RtsLineAllocation(
        return_attribution=return_attribution,
        grni_qty_reversed=grni_qty,
        legacy_qty_reversed=legacy_qty,
        billed_qty_returned=billed_qty,
        grni_debit_amount=round2(unbilled_grni_amt + billed_grni_amt),
        billed_grni_debit_amount=billed_grni_amt,
        legacy_adj_debit_amount=legacy_amt,
    )
