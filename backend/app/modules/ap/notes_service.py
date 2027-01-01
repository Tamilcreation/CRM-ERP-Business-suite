"""Service layer for Phase 3D-2b AP Debit & Credit Notes (B1, B2, B5, B8).

Buyer-perspective AP semantics (B1):
- `debit_note` (`DNAP-`): DECREASES `2100 AP` (`Dr 2100 AP | Cr offset/GRNI, Cr input GST/5650`).
- `credit_note` (`CNAP-`): INCREASES `2100 AP` (`Dr offset/PPV, Dr input GST/5650 | Cr 2100 AP`).

RTS-after-billing settlement (B5):
- `is_quantity_settlement=True` requires `note_type='debit_note'`, `reason_code='purchase_return'`,
  and `grn_reversal_line_id` referencing a reversal line with `billed_qty_returned > 0`.
- Serializes on `proc_goods_receipt_reversal_lines FOR UPDATE` and caps cumulative settled qty
  and GRNI credit at `billed_qty_returned` / `billed_grni_debit_amount`.
- Price-only notes (`is_quantity_settlement=False`) never restore billable stock.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import Request
from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.ap.bills_service import (
    _consolidate_je_lines,
    _load_tax_rates,
    post_exact_reciprocal_reversal_je,
)
from app.modules.ap.common import (
    ASSET_TYPES,
    EXPENSE_TYPES,
    LIABILITY_TYPES,
    REVENUE_TYPES,
    STANDALONE_DEBIT_TYPES,
    ap_conflict,
    ap_unprocessable,
    assert_standalone_account_not_controlled,
    compute_supplier_doc_fy_code,
    find_optional_fiscal_year_id,
    load_org_settings_ap,
    lock_and_validate_posting_account,
    normalize_supplier_doc_number,
    reject_if_rcm_requested,
    require_ap_gl_ready,
    require_ap_idem_key,
    require_ap_permission,
    resolve_ap_system_account,
    validate_itc_and_tax_regime,
    validate_purchase_hsn,
)
from app.modules.ap.models import (
    ApBill,
    ApBillLine,
    ApBillStatus,
    ApCreditDebitNote,
    ApCreditDebitNoteLine,
    ApNoteReasonCode,
    ApNoteStatus,
    ApNoteType,
    ApSequenceDocType,
    ItcEligibility,
)
from app.modules.ap.numbering import allocate_ap_document_number
from app.modules.ap.schemas import (
    ApNoteCreate,
    ApNoteDetailRead,
    ApNoteLineInput,
    ApNoteLineRead,
    ApNoteListRead,
    ApNoteRead,
    ApNoteUpdate,
    ApPostRequest,
    ApVoidRequest,
)
from app.modules.ar.common import resolve_fiscal_year_and_period
from app.modules.ar.money import (
    ZERO,
    ZERO_QTY,
    ArLineAmounts,
    RoundingMode,
    compute_ar_document_totals,
    compute_ar_line_amounts,
    round2,
    round4,
)
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.authentication.rate_limit import _enforce_redis_window_limit
from app.modules.crm.common import EXPORT_MAX_ROWS, escape_like_pattern, render_csv_rows
from app.modules.finance.models import JournalSourceModule, PartnerType
from app.modules.finance.posting_service import check_period_postable, post_system_journal_entry
from app.modules.finance.schemas import JournalLineInput
from app.modules.organizations.models import OrganizationSetting
from app.modules.procurement.grni_allocation import allocate_cumulative, quantize_qty
from app.modules.procurement.models import ProcGoodsReceiptReversalLine


async def _load_note_lines(
    session: AsyncSession, *, tenant_id: UUID, note_id: UUID, for_update: bool = False
) -> list[ApCreditDebitNoteLine]:
    stmt = (
        select(ApCreditDebitNoteLine)
        .where(
            ApCreditDebitNoteLine.tenant_id == tenant_id,
            ApCreditDebitNoteLine.note_id == note_id,
        )
        .order_by(ApCreditDebitNoteLine.line_number.asc(), ApCreditDebitNoteLine.id.asc())
    )
    if for_update and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    return list((await session.execute(stmt)).scalars().all())


async def _serialize_note_detail(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    note: ApCreditDebitNote,
    lines: Sequence[ApCreditDebitNoteLine] | None = None,
) -> ApNoteDetailRead:
    rows = (
        list(lines)
        if lines is not None
        else await _load_note_lines(session, tenant_id=tenant_id, note_id=note.id)
    )
    header = ApNoteRead.model_validate(note)
    return ApNoteDetailRead(
        **header.model_dump(),
        creator_membership_id=note.creator_membership_id,
        posted_by_membership_id=note.posted_by_membership_id,
        voided_by_membership_id=note.voided_by_membership_id,
        notes=note.notes,
        lines=[ApNoteLineRead.model_validate(ln) for ln in rows],
    )


async def _settled_on_reversal_line(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    reversal_line_id: UUID,
    exclude_note_id: UUID | None = None,
) -> tuple[Decimal, Decimal]:
    conds = [
        ApCreditDebitNoteLine.tenant_id == tenant_id,
        ApCreditDebitNoteLine.grn_reversal_line_id == reversal_line_id,
        ApCreditDebitNoteLine.is_quantity_settlement.is_(True),
        ApCreditDebitNote.deleted_at.is_(None),
        ApCreditDebitNote.status == ApNoteStatus.POSTED.value,
        ApCreditDebitNote.note_type == ApNoteType.DEBIT_NOTE.value,
    ]
    if exclude_note_id is not None:
        conds.append(ApCreditDebitNote.id != exclude_note_id)
    row = (
        await session.execute(
            select(
                func.coalesce(func.sum(ApCreditDebitNoteLine.quantity), ZERO_QTY),
                func.coalesce(func.sum(ApCreditDebitNoteLine.grni_amount), ZERO),
            )
            .join(
                ApCreditDebitNote,
                (ApCreditDebitNote.tenant_id == ApCreditDebitNoteLine.tenant_id)
                & (ApCreditDebitNote.id == ApCreditDebitNoteLine.note_id),
            )
            .where(*conds)
        )
    ).one()
    return quantize_qty(Decimal(row[0] or ZERO_QTY)), round2(Decimal(row[1] or ZERO))


async def _build_and_validate_note_lines(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting,
    note_type: ApNoteType,
    reason_code: ApNoteReasonCode,
    orig_bill: ApBill,
    orig_lines_by_id: dict[UUID, ApBillLine],
    line_inputs: list[ApNoteLineInput],
    exclude_note_id: UUID | None,
    for_posting: bool,
) -> tuple[list[ApCreditDebitNoteLine], dict[str, Decimal]]:
    tax_rate_ids = {li.tax_rate_id for li in line_inputs if li.tax_rate_id is not None}
    tax_rates = await _load_tax_rates(session, tenant_id=tenant_id, rate_ids=tax_rate_ids)

    rev_line_ids = sorted(
        {li.grn_reversal_line_id for li in line_inputs if li.grn_reversal_line_id is not None}
    )
    if len(rev_line_ids) != sum(1 for li in line_inputs if li.grn_reversal_line_id is not None):
        raise ap_unprocessable("Duplicate grn_reversal_line_id in a single AP note.")
    rev_lines_map: dict[UUID, ProcGoodsReceiptReversalLine] = {}
    if rev_line_ids:
        # proc_goods_receipt_reversal_lines is append-only (no UPDATE grant for app_runtime),
        # so SELECT ... FOR UPDATE fails with InsufficientPrivilege. Serialize concurrent RTS
        # credit settlements using sorted transaction-scoped advisory locks instead.
        if for_posting and session.get_bind().dialect.name == "postgresql":
            for rl_id in rev_line_ids:
                await session.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                    {"k": f"ap_rts_settle:{tenant_id}:{rl_id}"},
                )
        rl_stmt = (
            select(ProcGoodsReceiptReversalLine)
            .where(
                ProcGoodsReceiptReversalLine.tenant_id == tenant_id,
                ProcGoodsReceiptReversalLine.id.in_(rev_line_ids),
            )
            .order_by(ProcGoodsReceiptReversalLine.id.asc())
        )
        rev_lines_map = {
            r.id: r for r in (await session.execute(rl_stmt)).scalars().all()
        }

    grni_acct = None
    if any(li.is_quantity_settlement for li in line_inputs):
        grni_acct = await resolve_ap_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="grni",
            expected_types=LIABILITY_TYPES,
            for_share=for_posting,
        )

    built_lines: list[ApCreditDebitNoteLine] = []
    line_amts: list[ArLineAmounts] = []
    eligible_itc_total = ZERO
    ineligible_itc_total = ZERO
    ppv_total = ZERO

    for idx, li in enumerate(line_inputs, 1):
        orig_line = orig_lines_by_id.get(li.original_bill_line_id)
        if orig_line is None:
            raise ap_unprocessable(
                f"Line {idx}: original_bill_line_id does not belong to bill '{orig_bill.id}'."
            )
        tr = tax_rates.get(li.tax_rate_id) if li.tax_rate_id is not None else None
        hsn = validate_purchase_hsn(
            li.hsn_sac_code or orig_line.hsn_sac_code_snapshot,
            settings_row=settings_row,
            has_positive_tax=bool(tr is not None and tr.rate_pct > ZERO),
            line_label=f"note line {idx}",
        )
        try:
            calc = compute_ar_line_amounts(
                quantity=li.quantity,
                unit_price=li.unit_price,
                discount_pct=ZERO,
                price_mode="exclusive",
                supply_type=orig_bill.supply_type,  # type: ignore[arg-type]
                tax_regime=tr.tax_regime if tr is not None else "non_gst",
                rate_pct=tr.rate_pct if tr is not None else ZERO,
                cgst_rate_pct=tr.cgst_rate_pct if tr is not None else ZERO,
                sgst_rate_pct=tr.sgst_rate_pct if tr is not None else ZERO,
                igst_rate_pct=tr.igst_rate_pct if tr is not None else ZERO,
            )
        except ValueError as exc:
            raise ap_unprocessable(str(exc)) from exc

        is_inv_cap = bool(li.is_quantity_settlement and orig_line.grn_line_id is not None)
        itc_val = validate_itc_and_tax_regime(
            tax_regime=tr.tax_regime if tr is not None else None,
            tax_amount=calc.tax_amount,
            itc_eligibility=li.itc_eligibility,
            is_inventory_or_capital_line=is_inv_cap,
        )
        if itc_val == ItcEligibility.ELIGIBLE.value:
            eligible_itc_total = round2(eligible_itc_total + calc.tax_amount)
        elif itc_val == ItcEligibility.INELIGIBLE.value:
            ineligible_itc_total = round2(ineligible_itc_total + calc.tax_amount)

        grni_amt = ZERO
        ppv_amt = ZERO
        offset_acct_id: UUID

        if li.is_quantity_settlement:
            if (
                note_type != ApNoteType.DEBIT_NOTE
                or reason_code != ApNoteReasonCode.PURCHASE_RETURN
            ):
                raise ap_unprocessable(
                    f"Line {idx}: quantity settlement requires debit_note + purchase_return."
                )
            if li.grn_reversal_line_id is None:
                raise ap_unprocessable(
                    f"Line {idx}: grn_reversal_line_id is required for RTS settlement."
                )
            rl = rev_lines_map.get(li.grn_reversal_line_id)
            if rl is None:
                raise NotFoundError(f"Line {idx}: GRN reversal line not found.")
            if rl.grn_line_id != orig_line.grn_line_id:
                raise ap_conflict(
                    f"Line {idx}: GRN reversal line does not match original bill line GRN.",
                    code="rts_settlement_mismatch",
                )
            billed_ret_qty = rl.billed_qty_returned or ZERO_QTY
            billed_ret_amt = rl.billed_grni_debit_amount or ZERO
            if billed_ret_qty <= ZERO_QTY:
                raise ap_conflict(
                    f"Line {idx}: GRN reversal line has zero already-billed returned qty "
                    "eligible for supplier-credit settlement.",
                    code="rts_not_already_billed",
                )
            prior_q, prior_a = await _settled_on_reversal_line(
                session,
                tenant_id=tenant_id,
                reversal_line_id=rl.id,
                exclude_note_id=exclude_note_id,
            )
            qty_s = quantize_qty(li.quantity)
            if quantize_qty(prior_q + qty_s) > billed_ret_qty:
                rem = quantize_qty(billed_ret_qty - prior_q)
                raise ap_conflict(
                    f"Line {idx}: settled qty ({qty_s}) exceeds pending RTS credit qty ({rem}).",
                    code="rts_over_settlement_blocked",
                )
            grni_amt = allocate_cumulative(
                total_qty=billed_ret_qty,
                total_amount=billed_ret_amt,
                prior_qty=prior_q,
                prior_amount=prior_a,
                delta_qty=qty_s,
            )
            # Sign for debit_note: taxable > grni => credit PPV less (favorable/unfavorable offset)
            ppv_amt = round2(calc.taxable_amount - grni_amt)
            ppv_total = round2(ppv_total + ppv_amt)
            if grni_acct is None:
                raise ap_conflict(
                    "GRNI account mapping missing.", code="invalid_account_mapping"
                )
            offset_acct_id = grni_acct.id
        else:
            if li.grn_reversal_line_id is not None:
                raise ap_unprocessable(
                    f"Line {idx}: grn_reversal_line_id requires is_quantity_settlement=true."
                )
            if li.offset_account_id is None:
                raise ap_unprocessable(
                    f"Line {idx}: offset_account_id is required for non-settlement note lines."
                )
            await assert_standalone_account_not_controlled(
                session,
                tenant_id=tenant_id,
                settings_row=settings_row,
                account_id=li.offset_account_id,
            )
            await lock_and_validate_posting_account(
                session,
                tenant_id=tenant_id,
                account_id=li.offset_account_id,
                expected_types=STANDALONE_DEBIT_TYPES,
                label=f"note line {idx}",
                for_share=for_posting,
            )
            offset_acct_id = li.offset_account_id

        line_amts.append(calc)
        built_lines.append(
            ApCreditDebitNoteLine(
                id=uuid4(),
                tenant_id=tenant_id,
                note_id=uuid4(),
                line_number=idx,
                original_bill_line_id=orig_line.id,
                grn_reversal_line_id=li.grn_reversal_line_id,
                is_quantity_settlement=li.is_quantity_settlement,
                offset_account_id=offset_acct_id,
                tax_rate_id=tr.id if tr is not None else None,
                description=li.description.strip(),
                hsn_sac_code_snapshot=hsn,
                quantity=quantize_qty(li.quantity),
                unit_price=round4(li.unit_price),
                taxable_amount=calc.taxable_amount,
                grni_amount=grni_amt,
                ppv_amount=ppv_amt,
                itc_eligibility=itc_val,
                cgst_rate_pct_snapshot=(
                    tr.cgst_rate_pct
                    if tr is not None
                    and orig_bill.supply_type == "intra_state"
                    and tr.tax_regime == "gst"
                    else ZERO
                ),
                sgst_rate_pct_snapshot=(
                    tr.sgst_rate_pct
                    if tr is not None
                    and orig_bill.supply_type == "intra_state"
                    and tr.tax_regime == "gst"
                    else ZERO
                ),
                igst_rate_pct_snapshot=(
                    tr.igst_rate_pct
                    if tr is not None
                    and orig_bill.supply_type == "inter_state"
                    and tr.tax_regime == "gst"
                    else ZERO
                ),
                cgst_amount=calc.cgst_amount,
                sgst_amount=calc.sgst_amount,
                igst_amount=calc.igst_amount,
                tax_amount=calc.tax_amount,
                line_total=calc.line_total,
            )
        )

    rounding_mode: RoundingMode = (
        "rupee_nearest" if settings_row.invoice_rounding_mode == "rupee_nearest" else "none"
    )
    doc_totals = compute_ar_document_totals(line_amts, rounding_mode=rounding_mode)

    # Cap total cumulative posted debit notes against original bill grand_total (B1/B5).
    if note_type == ApNoteType.DEBIT_NOTE:
        dn_conds = [
            ApCreditDebitNote.tenant_id == tenant_id,
            ApCreditDebitNote.original_bill_id == orig_bill.id,
            ApCreditDebitNote.deleted_at.is_(None),
            ApCreditDebitNote.status == ApNoteStatus.POSTED.value,
            ApCreditDebitNote.note_type == ApNoteType.DEBIT_NOTE.value,
        ]
        if exclude_note_id is not None:
            dn_conds.append(ApCreditDebitNote.id != exclude_note_id)
        existing_dn_total = Decimal(
            (
                await session.scalar(
                    select(func.coalesce(func.sum(ApCreditDebitNote.grand_total), ZERO)).where(
                        *dn_conds
                    )
                )
            )
            or ZERO
        )
        if round2(existing_dn_total + doc_totals.grand_total) > orig_bill.grand_total:
            rem_amt = round2(orig_bill.grand_total - existing_dn_total)
            raise ap_conflict(
                f"Debit note total ({doc_totals.grand_total}) exceeds remaining bill balance "
                f"eligible for reduction ({rem_amt}).",
                code="over_credit_blocked",
            )

    totals_dict = {
        "taxable_subtotal": doc_totals.taxable_subtotal,
        "cgst_total": doc_totals.cgst_total,
        "sgst_total": doc_totals.sgst_total,
        "igst_total": doc_totals.igst_total,
        "tax_total": doc_totals.tax_total,
        "eligible_itc_total": eligible_itc_total,
        "ineligible_itc_total": ineligible_itc_total,
        "ppv_total": ppv_total,
        "round_off_amount": doc_totals.round_off_amount,
        "grand_total": doc_totals.grand_total,
    }
    return built_lines, totals_dict


async def create_ap_note(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: ApNoteCreate,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ApNoteDetailRead:
    require_ap_permission(principal, "finance:ap_notes:create")
    reject_if_rcm_requested(payload.reverse_charge)
    idem_key = require_ap_idem_key(idempotency_key)
    tenant_id = principal.active_organization_id

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="ap.note.create",
        raw_key=idem_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        return ApNoteDetailRead.model_validate(replay.body)

    settings_row = await load_org_settings_ap(session, tenant_id=tenant_id, for_share=True)
    require_ap_gl_ready(settings_row)

    orig_bill = await session.scalar(
        select(ApBill).where(
            ApBill.tenant_id == tenant_id,
            ApBill.id == payload.original_bill_id,
            ApBill.deleted_at.is_(None),
        )
    )
    if orig_bill is None:
        raise NotFoundError("Original supplier bill not found.")
    if orig_bill.status != ApBillStatus.POSTED.value:
        raise ap_conflict("AP notes can only reference posted supplier bills.")

    orig_lines = {
        ln.id: ln
        for ln in (
            await session.execute(
                select(ApBillLine).where(
                    ApBillLine.tenant_id == tenant_id, ApBillLine.bill_id == orig_bill.id
                )
            )
        )
        .scalars()
        .all()
    }
    built_lines, totals = await _build_and_validate_note_lines(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        note_type=payload.note_type,
        reason_code=payload.reason_code,
        orig_bill=orig_bill,
        orig_lines_by_id=orig_lines,
        line_inputs=payload.lines,
        exclude_note_id=None,
        for_posting=False,
    )

    norm_no = normalize_supplier_doc_number(payload.supplier_note_number)
    fy_code = compute_supplier_doc_fy_code(
        payload.supplier_note_date, settings_row.fiscal_year_start_month
    )
    note_fy_id = await find_optional_fiscal_year_id(
        session, tenant_id=tenant_id, target_date=payload.supplier_note_date
    )
    gl_fy_id = await find_optional_fiscal_year_id(
        session, tenant_id=tenant_id, target_date=payload.posting_date
    )
    prefix = "DNAP" if payload.note_type == ApNoteType.DEBIT_NOTE else "CNAP"
    now = datetime.now(UTC)
    note = ApCreditDebitNote(
        id=uuid4(),
        tenant_id=tenant_id,
        note_number=None,
        series_prefix=prefix,
        note_type=payload.note_type.value,
        original_bill_id=orig_bill.id,
        supplier_id=orig_bill.supplier_id,
        supplier_note_number=payload.supplier_note_number.strip(),
        normalized_supplier_note_number=norm_no,
        supplier_note_date=payload.supplier_note_date,
        supplier_note_fy_code=fy_code,
        supplier_note_fy_id=note_fy_id,
        posting_date=payload.posting_date,
        fiscal_year_id=gl_fy_id,
        status=ApNoteStatus.DRAFT.value,
        reason_code=payload.reason_code.value,
        reason_text=payload.reason_text,
        restores_qty=False,
        reverse_charge=False,
        currency=orig_bill.currency,
        supply_type=orig_bill.supply_type,
        creator_membership_id=principal.membership_id,
        notes=payload.notes,
        version=1,
        created_at=now,
        updated_at=now,
        created_by=principal.user_id,
        updated_by=principal.user_id,
        **totals,
    )
    session.add(note)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ap_conflict(
            f"Duplicate supplier {payload.note_type.value} '{norm_no}' in {fy_code}.",
            code="duplicate_supplier_note",
        ) from exc
    for ln in built_lines:
        ln.note_id = note.id
        session.add(ln)
    await session.flush()

    detail = await _serialize_note_detail(
        session, tenant_id=tenant_id, note=note, lines=built_lines
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.ap_note.created",
        resource_type="ap_credit_debit_note",
        resource_id=str(note.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "note_type": note.note_type,
            "reason_code": note.reason_code,
            "grand_total": str(note.grand_total),
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=201,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


def _note_filter_conds(
    *,
    tenant_id: UUID,
    note_type: ApNoteType | None = None,
    status: ApNoteStatus | None = None,
    original_bill_id: UUID | None = None,
    q: str | None = None,
) -> list[object]:
    """Shared tenant-scoped filters for AP note list and CSV export parity."""
    conds: list[object] = [
        ApCreditDebitNote.tenant_id == tenant_id,
        ApCreditDebitNote.deleted_at.is_(None),
    ]
    if note_type is not None:
        conds.append(ApCreditDebitNote.note_type == note_type.value)
    if status is not None:
        conds.append(ApCreditDebitNote.status == status.value)
    if original_bill_id is not None:
        conds.append(ApCreditDebitNote.original_bill_id == original_bill_id)
    if q is not None and q.strip():
        pattern = f"%{escape_like_pattern(q.strip().lower())}%"
        conds.append(
            or_(
                func.lower(func.coalesce(ApCreditDebitNote.note_number, "")).like(
                    pattern, escape="\\"
                ),
                func.lower(ApCreditDebitNote.supplier_note_number).like(pattern, escape="\\"),
                func.lower(ApCreditDebitNote.normalized_supplier_note_number).like(
                    pattern, escape="\\"
                ),
            )
        )
    return conds


async def list_ap_notes(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    note_type: ApNoteType | None = None,
    status: ApNoteStatus | None = None,
    original_bill_id: UUID | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> ApNoteListRead:
    require_ap_permission(principal, "finance:ap_notes:read")
    tenant_id = principal.active_organization_id
    conds = _note_filter_conds(
        tenant_id=tenant_id,
        note_type=note_type,
        status=status,
        original_bill_id=original_bill_id,
        q=q,
    )
    total = int(
        (await session.scalar(select(func.count(ApCreditDebitNote.id)).where(*conds))) or 0  # type: ignore[arg-type]
    )
    rows = list(
        (
            await session.execute(
                select(ApCreditDebitNote)
                .where(*conds)  # type: ignore[arg-type]
                .order_by(ApCreditDebitNote.created_at.desc(), ApCreditDebitNote.id.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return ApNoteListRead(
        items=[ApNoteRead.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


async def get_ap_note(
    session: AsyncSession, *, principal: TenantPrincipalContext, note_id: UUID
) -> ApNoteDetailRead:
    require_ap_permission(principal, "finance:ap_notes:read")
    tenant_id = principal.active_organization_id
    note = await session.scalar(
        select(ApCreditDebitNote).where(
            ApCreditDebitNote.tenant_id == tenant_id,
            ApCreditDebitNote.id == note_id,
            ApCreditDebitNote.deleted_at.is_(None),
        )
    )
    if note is None:
        raise NotFoundError("AP note not found.")
    return await _serialize_note_detail(session, tenant_id=tenant_id, note=note)


async def update_ap_note(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    note_id: UUID,
    payload: ApNoteUpdate,
    request: Request | None = None,
) -> ApNoteDetailRead:
    require_ap_permission(principal, "finance:ap_notes:update")
    if payload.reverse_charge is not None:
        reject_if_rcm_requested(payload.reverse_charge)
    tenant_id = principal.active_organization_id
    settings_row = await load_org_settings_ap(session, tenant_id=tenant_id, for_share=True)
    require_ap_gl_ready(settings_row)

    stmt = select(ApCreditDebitNote).where(
        ApCreditDebitNote.tenant_id == tenant_id,
        ApCreditDebitNote.id == note_id,
        ApCreditDebitNote.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    note = (await session.execute(stmt)).scalar_one_or_none()
    if note is None:
        raise NotFoundError("AP note not found.")
    if note.status != ApNoteStatus.DRAFT.value:
        raise ap_conflict("Only draft AP notes can be edited.")
    if note.version != payload.expected_version:
        raise ConflictError("AP note was modified by another request. Reload and retry.")

    new_no = (
        payload.supplier_note_number.strip()
        if payload.supplier_note_number is not None
        else note.supplier_note_number
    )
    new_norm = normalize_supplier_doc_number(new_no)
    new_date = (
        payload.supplier_note_date
        if payload.supplier_note_date is not None
        else note.supplier_note_date
    )
    new_fy_code = compute_supplier_doc_fy_code(new_date, settings_row.fiscal_year_start_month)
    note.supplier_note_number = new_no
    note.normalized_supplier_note_number = new_norm
    note.supplier_note_date = new_date
    note.supplier_note_fy_code = new_fy_code
    note.supplier_note_fy_id = await find_optional_fiscal_year_id(
        session, tenant_id=tenant_id, target_date=new_date
    )
    if payload.posting_date is not None:
        note.posting_date = payload.posting_date
        note.fiscal_year_id = await find_optional_fiscal_year_id(
            session, tenant_id=tenant_id, target_date=payload.posting_date
        )
    if payload.reason_code is not None:
        note.reason_code = payload.reason_code.value
    if payload.reason_text is not None:
        note.reason_text = payload.reason_text
    if payload.notes is not None:
        note.notes = payload.notes

    existing_lines = await _load_note_lines(
        session, tenant_id=tenant_id, note_id=note.id, for_update=True
    )
    if payload.lines is not None or payload.reason_code is not None:
        orig_bill = await session.scalar(
            select(ApBill).where(
                ApBill.tenant_id == tenant_id, ApBill.id == note.original_bill_id
            )
        )
        if orig_bill is None:
            raise NotFoundError("Original supplier bill not found.")
        orig_lines = {
            ln.id: ln
            for ln in (
                await session.execute(
                    select(ApBillLine).where(
                        ApBillLine.tenant_id == tenant_id, ApBillLine.bill_id == orig_bill.id
                    )
                )
            )
            .scalars()
            .all()
        }
        line_inputs = (
            payload.lines
            if payload.lines is not None
            else [
                ApNoteLineInput(
                    original_bill_line_id=ln.original_bill_line_id,
                    grn_reversal_line_id=ln.grn_reversal_line_id,
                    is_quantity_settlement=ln.is_quantity_settlement,
                    offset_account_id=ln.offset_account_id,
                    tax_rate_id=ln.tax_rate_id,
                    description=ln.description,
                    hsn_sac_code=ln.hsn_sac_code_snapshot,
                    quantity=ln.quantity,
                    unit_price=ln.unit_price,
                    itc_eligibility=ItcEligibility(ln.itc_eligibility),
                )
                for ln in existing_lines
            ]
        )
        rebuilt, totals = await _build_and_validate_note_lines(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            note_type=ApNoteType(note.note_type),
            reason_code=ApNoteReasonCode(note.reason_code),
            orig_bill=orig_bill,
            orig_lines_by_id=orig_lines,
            line_inputs=line_inputs,
            exclude_note_id=note.id,
            for_posting=False,
        )
        for k, v in totals.items():
            setattr(note, k, v)
        await session.execute(
            delete(ApCreditDebitNoteLine).where(
                ApCreditDebitNoteLine.tenant_id == tenant_id,
                ApCreditDebitNoteLine.note_id == note.id,
            )
        )
        for ln in rebuilt:
            ln.note_id = note.id
            session.add(ln)
        existing_lines = rebuilt

    note.version += 1
    note.updated_at = datetime.now(UTC)
    note.updated_by = principal.user_id
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ap_conflict(
            f"Duplicate supplier {note.note_type} '{new_norm}' in {new_fy_code}.",
            code="duplicate_supplier_note",
        ) from exc

    detail = await _serialize_note_detail(
        session, tenant_id=tenant_id, note=note, lines=existing_lines
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.ap_note.updated",
        resource_type="ap_credit_debit_note",
        resource_id=str(note.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"version": note.version},
    )
    return detail


async def delete_ap_note(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    note_id: UUID,
    expected_version: int,
    request: Request | None = None,
) -> dict[str, bool]:
    require_ap_permission(principal, "finance:ap_notes:update")
    tenant_id = principal.active_organization_id
    stmt = select(ApCreditDebitNote).where(
        ApCreditDebitNote.tenant_id == tenant_id,
        ApCreditDebitNote.id == note_id,
        ApCreditDebitNote.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    note = (await session.execute(stmt)).scalar_one_or_none()
    if note is None:
        raise NotFoundError("AP note not found.")
    if note.status != ApNoteStatus.DRAFT.value:
        raise ap_conflict("Only draft AP notes can be deleted.")
    if note.version != expected_version:
        raise ConflictError("AP note was modified by another request. Reload and retry.")
    note.deleted_at = datetime.now(UTC)
    note.updated_by = principal.user_id
    note.version += 1
    await session.flush()
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.ap_note.deleted",
        resource_type="ap_credit_debit_note",
        resource_id=str(note.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
    )
    return {"deleted": True}


async def post_ap_note(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    note_id: UUID,
    payload: ApPostRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ApNoteDetailRead:
    """Post buyer-perspective AP Debit Note (Dr 2100) or Credit Note (Cr 2100)."""
    require_ap_permission(principal, "finance:ap_notes:post")
    idem_key = require_ap_idem_key(idempotency_key)
    tenant_id = principal.active_organization_id

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="ap.note.post",
        raw_key=idem_key,
        payload={"note_id": str(note_id), **payload.model_dump(mode="json")},
    )
    if replay is not None:
        return ApNoteDetailRead.model_validate(replay.body)

    settings_row = await load_org_settings_ap(session, tenant_id=tenant_id, for_share=True)
    require_ap_gl_ready(settings_row)

    pre_note = await session.scalar(
        select(ApCreditDebitNote).where(
            ApCreditDebitNote.tenant_id == tenant_id,
            ApCreditDebitNote.id == note_id,
            ApCreditDebitNote.deleted_at.is_(None),
        )
    )
    if pre_note is None:
        raise NotFoundError("AP note not found.")
    if pre_note.status != ApNoteStatus.DRAFT.value:
        raise ap_conflict("Only draft AP notes can be posted.")

    bill_stmt = select(ApBill).where(
        ApBill.tenant_id == tenant_id,
        ApBill.id == pre_note.original_bill_id,
        ApBill.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        bill_stmt = bill_stmt.with_for_update()
    orig_bill = (await session.execute(bill_stmt)).scalar_one()
    if orig_bill.status != ApBillStatus.POSTED.value:
        raise ap_conflict("Original supplier bill must remain posted to post AP notes.")

    pre_lines = await _load_note_lines(session, tenant_id=tenant_id, note_id=pre_note.id)
    orig_lines = {
        ln.id: ln
        for ln in (
            await session.execute(
                select(ApBillLine).where(
                    ApBillLine.tenant_id == tenant_id, ApBillLine.bill_id == orig_bill.id
                )
            )
        )
        .scalars()
        .all()
    }
    line_inputs = [
        ApNoteLineInput(
            original_bill_line_id=ln.original_bill_line_id,
            grn_reversal_line_id=ln.grn_reversal_line_id,
            is_quantity_settlement=ln.is_quantity_settlement,
            offset_account_id=ln.offset_account_id,
            tax_rate_id=ln.tax_rate_id,
            description=ln.description,
            hsn_sac_code=ln.hsn_sac_code_snapshot,
            quantity=ln.quantity,
            unit_price=ln.unit_price,
            itc_eligibility=ItcEligibility(ln.itc_eligibility),
        )
        for ln in pre_lines
    ]
    rebuilt, totals = await _build_and_validate_note_lines(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        note_type=ApNoteType(pre_note.note_type),
        reason_code=ApNoteReasonCode(pre_note.reason_code),
        orig_bill=orig_bill,
        orig_lines_by_id=orig_lines,
        line_inputs=line_inputs,
        exclude_note_id=pre_note.id,
        for_posting=True,
    )

    # populate_existing=True avoids stale identity-map values from pre_note under READ COMMITTED.
    note_stmt = (
        select(ApCreditDebitNote)
        .where(
            ApCreditDebitNote.tenant_id == tenant_id,
            ApCreditDebitNote.id == note_id,
            ApCreditDebitNote.deleted_at.is_(None),
        )
        .execution_options(populate_existing=True)
    )
    if session.get_bind().dialect.name == "postgresql":
        note_stmt = note_stmt.with_for_update()
    note = (await session.execute(note_stmt)).scalar_one()
    if note.status != ApNoteStatus.DRAFT.value:
        raise ap_conflict("AP note is no longer draft.")
    if note.version != payload.expected_version:
        raise ConflictError("AP note was modified by another request. Reload and retry.")
    reject_if_rcm_requested(note.reverse_charge)

    if (
        not settings_row.ap_allow_self_issue_bill
        and note.creator_membership_id == principal.membership_id
    ):
        raise ForbiddenError(
            "Segregation of duties violation: AP note creator cannot post their own note."
        )
    if totals["grand_total"] <= ZERO:
        raise ap_unprocessable("Posted AP note grand_total must be > 0.")

    # Guard reducing AP Debit Note so it cannot consume already-paid capacity (B7/B8)
    if note.note_type == ApNoteType.DEBIT_NOTE.value:
        from app.modules.payments.common import get_bill_effective_totals

        _, _, net_applied_at_date, open_at_date = await get_bill_effective_totals(
            session, tenant_id=tenant_id, bill_id=orig_bill.id, as_of_date=note.posting_date
        )
        _, _, net_applied_all, open_all = await get_bill_effective_totals(
            session, tenant_id=tenant_id, bill_id=orig_bill.id, as_of_date=date(9999, 12, 31)
        )
        if (net_applied_at_date > ZERO and open_at_date - totals["grand_total"] < ZERO) or (
            net_applied_all > ZERO and open_all - totals["grand_total"] < ZERO
        ):
            raise ap_conflict(
                "AP debit note exceeds remaining unpaid bill balance. Unapply payments first.",
                code="debit_note_exceeds_unpaid_balance",
            )

    fy, period = await resolve_fiscal_year_and_period(
        session, tenant_id=tenant_id, doc_date=note.posting_date, for_share=True
    )
    check_period_postable(
        period,
        has_post_closed_permission="finance:periods:post_closed" in principal.permissions,
        override_reason=payload.closed_period_override_reason,
    )

    await session.execute(
        delete(ApCreditDebitNoteLine).where(
            ApCreditDebitNoteLine.tenant_id == tenant_id, ApCreditDebitNoteLine.note_id == note.id
        )
    )
    for ln in rebuilt:
        ln.note_id = note.id
        session.add(ln)
    await session.flush()

    ap_acct = await resolve_ap_system_account(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        subtype="accounts_payable",
        expected_types=LIABILITY_TYPES,
    )
    ppv_acct = (
        await resolve_ap_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="purchase_price_variance",
            expected_types=EXPENSE_TYPES,
        )
        if any(ln.ppv_amount != ZERO for ln in rebuilt)
        else None
    )
    blocked_itc_acct = (
        await resolve_ap_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="blocked_itc_expense",
            expected_types=EXPENSE_TYPES,
        )
        if totals["ineligible_itc_total"] > ZERO
        else None
    )
    tax_rates_map = await _load_tax_rates(
        session,
        tenant_id=tenant_id,
        rate_ids={ln.tax_rate_id for ln in rebuilt if ln.tax_rate_id is not None},
    )

    # Buyer perspective (B1):
    # - debit_note: Dr 2100 AP | Cr offset/GRNI, Cr PPV (or Dr if taxable < grni), Cr input GST/5650
    # - credit_note: Cr 2100 AP | Dr offset, Dr input GST/5650
    is_dn = note.note_type == ApNoteType.DEBIT_NOTE.value
    je_lines: list[JournalLineInput] = []

    if is_dn:
        je_lines.append(
            JournalLineInput(
                account_id=ap_acct.id,
                debit_amount=totals["grand_total"],
                credit_amount=ZERO,
                partner_type=PartnerType.SUPPLIER,
                partner_id=note.supplier_id,
            )
        )
    else:
        je_lines.append(
            JournalLineInput(
                account_id=ap_acct.id,
                debit_amount=ZERO,
                credit_amount=totals["grand_total"],
                partner_type=PartnerType.SUPPLIER,
                partner_id=note.supplier_id,
            )
        )

    for ln in rebuilt:
        if ln.is_quantity_settlement:
            # is_dn is guaranteed True
            if ln.grni_amount > ZERO:
                je_lines.append(
                    JournalLineInput(
                        account_id=ln.offset_account_id,
                        debit_amount=ZERO,
                        credit_amount=ln.grni_amount,
                        partner_type=PartnerType.SUPPLIER,
                        partner_id=note.supplier_id,
                    )
                )
            if ln.ppv_amount != ZERO:
                if ppv_acct is None:
                    raise ap_conflict(
                        "PPV account mapping missing.", code="invalid_account_mapping"
                    )
                if ln.ppv_amount > ZERO:
                    je_lines.append(
                        JournalLineInput(
                            account_id=ppv_acct.id,
                            debit_amount=ZERO,
                            credit_amount=ln.ppv_amount,
                            memo="RTS debit note variance vs GRNI",
                        )
                    )
                else:
                    je_lines.append(
                        JournalLineInput(
                            account_id=ppv_acct.id,
                            debit_amount=-ln.ppv_amount,
                            credit_amount=ZERO,
                            memo="RTS debit note variance vs GRNI",
                        )
                    )
        else:
            if ln.taxable_amount > ZERO:
                je_lines.append(
                    JournalLineInput(
                        account_id=ln.offset_account_id,
                        debit_amount=ZERO if is_dn else ln.taxable_amount,
                        credit_amount=ln.taxable_amount if is_dn else ZERO,
                    )
                )

        if ln.tax_amount > ZERO:
            if ln.itc_eligibility == ItcEligibility.INELIGIBLE.value:
                if blocked_itc_acct is None:
                    raise ap_conflict(
                        "Blocked ITC account mapping missing.", code="invalid_account_mapping"
                    )
                je_lines.append(
                    JournalLineInput(
                        account_id=blocked_itc_acct.id,
                        debit_amount=ZERO if is_dn else ln.tax_amount,
                        credit_amount=ln.tax_amount if is_dn else ZERO,
                        memo="Blocked ITC adjustment (Sec 17(5))",
                    )
                )
            else:
                tr = tax_rates_map.get(ln.tax_rate_id) if ln.tax_rate_id is not None else None
                for amt, subtype, override_attr in (
                    (ln.cgst_amount, "input_cgst", "input_cgst_account_id"),
                    (ln.sgst_amount, "input_sgst", "input_sgst_account_id"),
                    (ln.igst_amount, "input_igst", "input_igst_account_id"),
                ):
                    if amt <= ZERO:
                        continue
                    tr_acct_id = getattr(tr, override_attr, None) if tr is not None else None
                    if tr_acct_id is not None:
                        tax_acct = await lock_and_validate_posting_account(
                            session,
                            tenant_id=tenant_id,
                            account_id=tr_acct_id,
                            expected_types=ASSET_TYPES,
                            label=subtype,
                        )
                    else:
                        tax_acct = await resolve_ap_system_account(
                            session,
                            tenant_id=tenant_id,
                            settings_row=settings_row,
                            subtype=subtype,
                            expected_types=ASSET_TYPES,
                        )
                    je_lines.append(
                        JournalLineInput(
                            account_id=tax_acct.id,
                            debit_amount=ZERO if is_dn else amt,
                            credit_amount=amt if is_dn else ZERO,
                        )
                    )

    round_off = totals["round_off_amount"]
    if round_off != ZERO:
        if round_off > ZERO:
            re_acct = await resolve_ap_system_account(
                session,
                tenant_id=tenant_id,
                settings_row=settings_row,
                subtype="round_off_expense",
                expected_types=EXPENSE_TYPES,
            )
            je_lines.append(
                JournalLineInput(
                    account_id=re_acct.id,
                    debit_amount=ZERO if is_dn else round_off,
                    credit_amount=round_off if is_dn else ZERO,
                )
            )
        else:
            ri_acct = await resolve_ap_system_account(
                session,
                tenant_id=tenant_id,
                settings_row=settings_row,
                subtype="round_off_income",
                expected_types=REVENUE_TYPES,
            )
            je_lines.append(
                JournalLineInput(
                    account_id=ri_acct.id,
                    debit_amount=-round_off if is_dn else ZERO,
                    credit_amount=ZERO if is_dn else -round_off,
                )
            )

    je_lines = _consolidate_je_lines(je_lines)
    doc_type = ApSequenceDocType.DEBIT_NOTE if is_dn else ApSequenceDocType.CREDIT_NOTE
    note_number = await allocate_ap_document_number(
        session,
        tenant_id=tenant_id,
        doc_type=doc_type,
        fiscal_year=fy,
        posting_date=note.posting_date,
    )
    src_type = "ap_debit_note" if is_dn else "ap_credit_note"
    je = await post_system_journal_entry(
        session,
        tenant_id=tenant_id,
        source_module=JournalSourceModule.AP,
        source_type=src_type,
        source_id=note.id,
        source_event="posted",
        posting_date=note.posting_date,
        description=f"AP {note.note_type} {note_number} ({note.supplier_note_number})"[:500],
        reference=note_number,
        lines=je_lines,
        actor_membership_id=principal.membership_id,
        actor_user_id=principal.user_id,
        closed_period_override_reason=payload.closed_period_override_reason,
    )

    now = datetime.now(UTC)
    note.note_number = note_number
    note.fiscal_year_id = fy.id
    note.fiscal_period_id = period.id
    note.journal_entry_id = je.id
    note.status = ApNoteStatus.POSTED.value
    note.posted_at = now
    note.posted_by_membership_id = principal.membership_id
    note.closed_period_override_reason = payload.closed_period_override_reason
    for k, v in totals.items():
        setattr(note, k, v)
    note.version += 1
    note.updated_at = now
    note.updated_by = principal.user_id
    await session.flush()

    from app.modules.payments.common import bump_bill_settlement_version

    await bump_bill_settlement_version(session, tenant_id=tenant_id, bill_id=orig_bill.id)

    detail = await _serialize_note_detail(session, tenant_id=tenant_id, note=note, lines=rebuilt)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.ap_note.posted",
        resource_type="ap_credit_debit_note",
        resource_id=str(note.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "note_number": note.note_number,
            "note_type": note.note_type,
            "journal_entry_id": str(je.id),
            "grand_total": str(note.grand_total),
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def void_ap_note(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    note_id: UUID,
    payload: ApVoidRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ApNoteDetailRead:
    """Safeguard #2: Reverse exact stored AP note GL journal lines within original period."""
    require_ap_permission(principal, "finance:ap_notes:void")
    idem_key = require_ap_idem_key(idempotency_key)
    tenant_id = principal.active_organization_id

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="ap.note.void",
        raw_key=idem_key,
        payload={"note_id": str(note_id), **payload.model_dump(mode="json")},
    )
    if replay is not None:
        return ApNoteDetailRead.model_validate(replay.body)

    # Parent-first lock order: pre-read original_bill_id and lock parent ApBill BEFORE note!
    pre_orig_bill_id = await session.scalar(
        select(ApCreditDebitNote.original_bill_id).where(
            ApCreditDebitNote.tenant_id == tenant_id,
            ApCreditDebitNote.id == note_id,
            ApCreditDebitNote.deleted_at.is_(None),
        )
    )
    if pre_orig_bill_id is None:
        raise NotFoundError("AP note not found.")
    bill_stmt = select(ApBill).where(
        ApBill.tenant_id == tenant_id,
        ApBill.id == pre_orig_bill_id,
        ApBill.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        bill_stmt = bill_stmt.with_for_update()
    await session.execute(bill_stmt)

    stmt = (
        select(ApCreditDebitNote)
        .where(
            ApCreditDebitNote.tenant_id == tenant_id,
            ApCreditDebitNote.id == note_id,
            ApCreditDebitNote.deleted_at.is_(None),
        )
        .execution_options(populate_existing=True)
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    note = (await session.execute(stmt)).scalar_one_or_none()
    if note is None:
        raise NotFoundError("AP note not found.")
    if note.status != ApNoteStatus.POSTED.value:
        raise ap_conflict("Only posted AP notes can be voided.")
    if note.version != payload.expected_version:
        raise ConflictError("AP note was modified by another request. Reload and retry.")
    if payload.void_date < note.posting_date:
        raise ap_unprocessable("void_date cannot precede note posting_date.")

    # Guard voiding increasing AP Credit Note when applied payments depend on its capacity
    if note.note_type == ApNoteType.CREDIT_NOTE.value:
        from app.modules.payments.common import get_bill_effective_totals

        _, _, net_applied_at_date, open_at_date = await get_bill_effective_totals(
            session, tenant_id=tenant_id, bill_id=pre_orig_bill_id, as_of_date=payload.void_date
        )
        _, _, net_applied_all, open_all = await get_bill_effective_totals(
            session, tenant_id=tenant_id, bill_id=pre_orig_bill_id, as_of_date=date(9999, 12, 31)
        )
        if (net_applied_at_date > ZERO and open_at_date - note.grand_total < ZERO) or (
            net_applied_all > ZERO and open_all - note.grand_total < ZERO
        ):
            raise ap_conflict(
                "Cannot void AP credit note because applied payments depend on it. "
                "Unapply payments first.",
                code="note_void_exceeds_unpaid_balance",
            )

    _fy, void_period = await resolve_fiscal_year_and_period(
        session, tenant_id=tenant_id, doc_date=payload.void_date, for_share=True
    )
    if void_period.id != note.fiscal_period_id:
        raise ap_conflict(
            "AP notes can only be voided within their original fiscal period.",
            code="void_outside_original_period",
        )
    check_period_postable(
        void_period,
        has_post_closed_permission="finance:periods:post_closed" in principal.permissions,
        override_reason=payload.closed_period_override_reason,
    )

    if note.journal_entry_id is None or note.note_number is None:
        raise ap_conflict("Posted AP note missing journal link or note number.")
    src_type = (
        "ap_debit_note" if note.note_type == ApNoteType.DEBIT_NOTE.value else "ap_credit_note"
    )
    rev_je = await post_exact_reciprocal_reversal_je(
        session,
        tenant_id=tenant_id,
        original_je_id=note.journal_entry_id,
        source_type=src_type,
        source_id=note.id,
        posting_date=payload.void_date,
        reference=note.note_number,
        description=f"Void AP note {note.note_number}: {payload.reason}",
        actor_membership_id=principal.membership_id,
        actor_user_id=principal.user_id,
        closed_period_override_reason=payload.closed_period_override_reason,
    )

    now = datetime.now(UTC)
    note.status = ApNoteStatus.VOID.value
    note.void_date = payload.void_date
    note.voided_at = now
    note.voided_by_membership_id = principal.membership_id
    note.void_reason = payload.reason.strip()
    note.reversal_journal_entry_id = rev_je.id
    note.version += 1
    note.updated_at = now
    note.updated_by = principal.user_id
    await session.flush()

    from app.modules.payments.common import bump_bill_settlement_version

    await bump_bill_settlement_version(session, tenant_id=tenant_id, bill_id=pre_orig_bill_id)

    detail = await _serialize_note_detail(session, tenant_id=tenant_id, note=note)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.ap_note.voided",
        resource_type="ap_credit_debit_note",
        resource_id=str(note.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "note_number": note.note_number,
            "reversal_journal_entry_id": str(rev_je.id),
            "reason": note.void_reason,
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def export_ap_notes_csv(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    note_type: ApNoteType | None = None,
    status: ApNoteStatus | None = None,
    original_bill_id: UUID | None = None,
    q: str | None = None,
    request: Request | None = None,
) -> str:
    require_ap_permission(principal, "finance:ap_notes:export")
    tenant_id = principal.active_organization_id
    await _enforce_redis_window_limit(
        key=f"ratelimit:ap_notes_export:{tenant_id}:{principal.user_id}",
        max_attempts=10,
        window_sec=300,
        message="Too many AP note exports. Try again shortly.",
    )
    conds = _note_filter_conds(
        tenant_id=tenant_id,
        note_type=note_type,
        status=status,
        original_bill_id=original_bill_id,
        q=q,
    )
    rows = list(
        (
            await session.execute(
                select(ApCreditDebitNote)
                .where(*conds)  # type: ignore[arg-type]
                .order_by(ApCreditDebitNote.posting_date.desc(), ApCreditDebitNote.id.desc())
                .limit(EXPORT_MAX_ROWS + 1)
            )
        )
        .scalars()
        .all()
    )
    if len(rows) > EXPORT_MAX_ROWS:
        raise BadRequestError(
            f"Export exceeds the {EXPORT_MAX_ROWS}-row limit. Narrow filters."
        )
    header = [
        "note_number",
        "note_type",
        "supplier_note_number",
        "supplier_note_fy_code",
        "reason_code",
        "status",
        "posting_date",
        "currency",
        "taxable_subtotal",
        "tax_total",
        "grand_total",
    ]
    data: list[list[object]] = [
        [
            r.note_number or "",
            r.note_type,
            r.supplier_note_number,
            r.supplier_note_fy_code,
            r.reason_code,
            r.status,
            r.posting_date.isoformat(),
            r.currency,
            str(r.taxable_subtotal),
            str(r.tax_total),
            str(r.grand_total),
        ]
        for r in rows
    ]
    body = render_csv_rows(header, data)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.ap_notes.exported",
        resource_type="ap_credit_debit_note",
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"row_count": len(rows)},
    )
    return body
