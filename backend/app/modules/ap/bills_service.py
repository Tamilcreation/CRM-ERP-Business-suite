"""Service layer for Phase 3D-2b AP Supplier Bills, 3-Way Match, Atomic Posting & Voids.

Enforces:
- B2: Non-null `supplier_invoice_fy_code` + normalized invoice number independent of GL FY.
- B3/B4: Exact cumulative GRNI clearing via `grni_allocation.py` (`0.00` final residual).
- B6: Standalone bills require classification + justification; never 1300/1310/2150.
- B7: Effective tax-excl price after discounts; zero-cost safe; override reset on edit.
- #4/#9/#11: No RCM posting; blocked ITC expense allowed on expense/service lines only.
- #6: Price-variance tolerance default 0%; overbilling hard-blocked (no override).
- B8: SoD, fiscal periods, immutable posted bills, exact reciprocal void JE, idempotency.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import Request
from sqlalchemy import delete, exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.ap.common import (
    ASSET_TYPES,
    EXPENSE_TYPES,
    LIABILITY_TYPES,
    REVENUE_TYPES,
    STANDALONE_DEBIT_TYPES,
    ap_conflict,
    ap_unprocessable,
    assert_standalone_account_not_controlled,
    compute_effective_excl_unit_price,
    compute_supplier_doc_fy_code,
    evaluate_price_match,
    find_optional_fiscal_year_id,
    load_org_settings_ap,
    lock_and_validate_posting_account,
    normalize_supplier_doc_number,
    reject_if_rcm_requested,
    require_ap_gl_ready,
    require_ap_idem_key,
    require_ap_permission,
    resolve_ap_system_account,
    resolve_purchase_supply_and_validate_supplier,
    validate_itc_and_tax_regime,
    validate_purchase_hsn,
)
from app.modules.ap.models import (
    ApBill,
    ApBillKind,
    ApBillLine,
    ApBillStatus,
    ApCreditDebitNote,
    ApMatchStatus,
    ApNoteStatus,
    ApSequenceDocType,
    ApStandaloneClassification,
    ItcEligibility,
)
from app.modules.ap.numbering import allocate_ap_document_number
from app.modules.ap.schemas import (
    ApBillCreate,
    ApBillDetailRead,
    ApBillFromGrnRequest,
    ApBillLineInput,
    ApBillLineMatchDetailRead,
    ApBillLineRead,
    ApBillListRead,
    ApBillMatchDetailsRead,
    ApBillRead,
    ApBillUpdate,
    ApMatchOverrideRequest,
    ApPostRequest,
    ApVoidRequest,
)
from app.modules.ar.common import resolve_fiscal_year_and_period
from app.modules.ar.gst import SupplyType
from app.modules.ar.models import FinTaxRate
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
from app.modules.finance.models import (
    FinJournalLine,
    JournalSourceModule,
    PartnerType,
)
from app.modules.finance.posting_service import check_period_postable, post_system_journal_entry
from app.modules.finance.schemas import JournalEntryDetailRead, JournalLineInput
from app.modules.organizations.models import OrganizationSetting
from app.modules.procurement.grni_allocation import (
    GrniLinePoolResult,
    allocate_cumulative,
    load_grni_line_pool_state,
    load_grni_line_pool_states_batch,
    quantize_qty,
)
from app.modules.procurement.models import (
    GoodsReceiptStatus,
    ProcGoodsReceipt,
    ProcGoodsReceiptLine,
    ProcPurchaseOrder,
    ProcPurchaseOrderLine,
    ProcSupplier,
    PurchaseOrderStatus,
)
from app.modules.procurement.receipts_service import _compute_po_line_effective_cost
from app.modules.sales.models import ProductType


def _consolidate_je_lines(lines: list[JournalLineInput]) -> list[JournalLineInput]:
    """Keep partner-tagged control lines distinct; merge plain non-partner account lines."""
    merged: dict[tuple[UUID, PartnerType | None, UUID | None, str | None], JournalLineInput] = {}
    for ln in lines:
        if ln.debit_amount == ZERO and ln.credit_amount == ZERO:
            continue
        key = (ln.account_id, ln.partner_type, ln.partner_id, ln.memo)
        prev = merged.get(key)
        if prev is None:
            merged[key] = ln
        else:
            dr = round2(prev.debit_amount + ln.debit_amount)
            cr = round2(prev.credit_amount + ln.credit_amount)
            net = round2(dr - cr)
            if net == ZERO:
                merged.pop(key)
            elif net > ZERO:
                merged[key] = JournalLineInput(
                    account_id=ln.account_id,
                    debit_amount=net,
                    credit_amount=ZERO,
                    partner_type=ln.partner_type,
                    partner_id=ln.partner_id,
                    memo=ln.memo,
                )
            else:
                merged[key] = JournalLineInput(
                    account_id=ln.account_id,
                    debit_amount=ZERO,
                    credit_amount=-net,
                    partner_type=ln.partner_type,
                    partner_id=ln.partner_id,
                    memo=ln.memo,
                )
    return list(merged.values())


async def _load_bill_lines(
    session: AsyncSession, *, tenant_id: UUID, bill_id: UUID, for_update: bool = False
) -> list[ApBillLine]:
    stmt = (
        select(ApBillLine)
        .where(ApBillLine.tenant_id == tenant_id, ApBillLine.bill_id == bill_id)
        .order_by(ApBillLine.line_number.asc(), ApBillLine.id.asc())
    )
    if for_update and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    return list((await session.execute(stmt)).scalars().all())


async def _serialize_bill_detail(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    bill: ApBill,
    lines: Sequence[ApBillLine] | None = None,
) -> ApBillDetailRead:
    rows = (
        list(lines)
        if lines is not None
        else await _load_bill_lines(session, tenant_id=tenant_id, bill_id=bill.id)
    )
    header = ApBillRead.model_validate(bill)
    from app.modules.payments.common import get_net_applied_by_bill

    paid_map = await get_net_applied_by_bill(session, tenant_id=tenant_id, bill_ids=[bill.id])
    derived_paid = paid_map.get(bill.id, ZERO)
    if derived_paid != header.amount_paid:
        header = header.model_copy(update={"amount_paid": derived_paid})
    return ApBillDetailRead(
        **header.model_dump(),
        creator_membership_id=bill.creator_membership_id,
        posted_by_membership_id=bill.posted_by_membership_id,
        voided_by_membership_id=bill.voided_by_membership_id,
        match_override_by_membership_id=bill.match_override_by_membership_id,
        match_override_at=bill.match_override_at,
        notes=bill.notes,
        lines=[ApBillLineRead.model_validate(ln) for ln in rows],
    )


async def _lock_supplier_for_share(
    session: AsyncSession, *, tenant_id: UUID, supplier_id: UUID
) -> ProcSupplier:
    stmt = select(ProcSupplier).where(
        ProcSupplier.tenant_id == tenant_id,
        ProcSupplier.id == supplier_id,
        ProcSupplier.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    sup = (await session.execute(stmt)).scalar_one_or_none()
    if sup is None:
        raise NotFoundError("Supplier not found.")
    return sup


async def _lock_po_and_lines(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    po_id: UUID,
    supplier_id: UUID,
    func_currency: str,
    for_update: bool = True,
) -> tuple[ProcPurchaseOrder, dict[UUID, ProcPurchaseOrderLine]]:
    po_stmt = select(ProcPurchaseOrder).where(
        ProcPurchaseOrder.tenant_id == tenant_id,
        ProcPurchaseOrder.id == po_id,
        ProcPurchaseOrder.deleted_at.is_(None),
    )
    if for_update and session.get_bind().dialect.name == "postgresql":
        po_stmt = po_stmt.with_for_update()
    po = (await session.execute(po_stmt)).scalar_one_or_none()
    if po is None:
        raise NotFoundError("Purchase order not found.")
    if po.supplier_id != supplier_id:
        raise ap_conflict(
            "Purchase order supplier does not match bill supplier.",
            code="po_supplier_mismatch",
        )
    if po.currency != func_currency:
        raise ap_conflict(
            f"PO currency '{po.currency}' does not match GL functional currency '{func_currency}'.",
            code="currency_mismatch_functional_gl",
        )
    if po.status == PurchaseOrderStatus.CANCELLED.value:
        raise ap_conflict("Cancelled purchase orders cannot be billed.", code="po_cancelled")
    if po.status == PurchaseOrderStatus.DRAFT.value:
        raise ap_conflict(
            "Purchase order must be approved/sent/received before billing.",
            code="po_not_billable",
        )
    line_stmt = (
        select(ProcPurchaseOrderLine)
        .where(
            ProcPurchaseOrderLine.tenant_id == tenant_id,
            ProcPurchaseOrderLine.purchase_order_id == po.id,
        )
        .order_by(ProcPurchaseOrderLine.id.asc())
    )
    if for_update and session.get_bind().dialect.name == "postgresql":
        line_stmt = line_stmt.with_for_update()
    po_lines = {ln.id: ln for ln in (await session.execute(line_stmt)).scalars().all()}
    return po, po_lines


async def _load_tax_rates(
    session: AsyncSession, *, tenant_id: UUID, rate_ids: set[UUID], for_share: bool = True
) -> dict[UUID, FinTaxRate]:
    if not rate_ids:
        return {}
    stmt = (
        select(FinTaxRate)
        .where(
            FinTaxRate.tenant_id == tenant_id,
            FinTaxRate.id.in_(sorted(rate_ids)),
            FinTaxRate.deleted_at.is_(None),
        )
        .order_by(FinTaxRate.id.asc())
    )
    if for_share and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    rows = list((await session.execute(stmt)).scalars().all())
    if len(rows) != len(rate_ids):
        raise NotFoundError("One or more referenced tax rates were not found.")
    for tr in rows:
        if not tr.is_active:
            raise ap_conflict(f"Tax rate '{tr.code}' is inactive.", code="tax_rate_inactive")
    return {tr.id: tr for tr in rows}


async def _already_billed_po_service_qty(
    session: AsyncSession, *, tenant_id: UUID, po_line_id: UUID
) -> Decimal:
    val = await session.scalar(
        select(func.coalesce(func.sum(ApBillLine.quantity), ZERO_QTY))
        .join(
            ApBill,
            (ApBill.tenant_id == ApBillLine.tenant_id) & (ApBill.id == ApBillLine.bill_id),
        )
        .where(
            ApBillLine.tenant_id == tenant_id,
            ApBillLine.po_line_id == po_line_id,
            ApBill.deleted_at.is_(None),
            ApBill.status == ApBillStatus.POSTED.value,
        )
    )
    return quantize_qty(Decimal(val or ZERO_QTY))


async def _build_and_validate_bill_lines(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting,
    bill_kind: ApBillKind,
    standalone_classification: ApStandaloneClassification | None,
    standalone_justification: str | None,
    supplier: ProcSupplier,
    po: ProcPurchaseOrder | None,
    po_lines: dict[UUID, ProcPurchaseOrderLine],
    currency: str,
    price_mode: str,
    place_of_supply_override: str | None,
    line_inputs: list[ApBillLineInput],
    supplier_invoice_date: object,
    for_posting: bool,
) -> tuple[
    SupplyType,
    str | None,
    str,
    str | None,
    str | None,
    ApMatchStatus,
    list[ApBillLine],
    dict[str, Decimal],
]:
    if bill_kind == ApBillKind.STANDALONE:
        if standalone_classification is None:
            raise ap_unprocessable(
                "standalone_classification is required for standalone bills."
            )
        if (
            standalone_classification == ApStandaloneClassification.LEGACY_PRE_CUTOVER_GOODS
            and (not standalone_justification or not standalone_justification.strip())
        ):
            raise ap_unprocessable(
                "standalone_justification is required when billing legacy_pre_cutover_goods."
            )
        if po is not None:
            raise ap_unprocessable("Standalone bills cannot reference a purchase_order_id.")
    else:
        if po is None:
            raise ap_unprocessable(f"purchase_order_id is required for bill_kind='{bill_kind}'.")
        if standalone_classification is not None:
            raise ap_unprocessable("standalone_classification is only valid for standalone bills.")
        if bill_kind == ApBillKind.PO_GRN and not settings_row.inventory_gl_enabled:
            raise ap_conflict(
                "Inventory GL posting is not enabled for this organization. GRN-linked bills "
                "debiting 2150 GRNI are blocked until cutover is activated.",
                code="inventory_gl_not_enabled_for_grn_bill",
            )

    tax_rate_ids = {li.tax_rate_id for li in line_inputs if li.tax_rate_id is not None}
    tax_rates = await _load_tax_rates(session, tenant_id=tenant_id, rate_ids=tax_rate_ids)
    has_positive_tax = any(
        (tr := tax_rates.get(li.tax_rate_id)) is not None and tr.rate_pct > ZERO
        for li in line_inputs
        if li.tax_rate_id is not None
    )

    supply_type, pos_state, pos_rule, sup_gstin, sup_state = (
        resolve_purchase_supply_and_validate_supplier(
            settings_row=settings_row,
            supplier=supplier,
            place_of_supply_override=place_of_supply_override,
            has_positive_tax=has_positive_tax,
        )
    )

    # Pre-lock GRNs and GRN lines in deterministic order for po_grn bills.
    grn_line_ids = sorted({li.grn_line_id for li in line_inputs if li.grn_line_id is not None})
    if len(grn_line_ids) != sum(1 for li in line_inputs if li.grn_line_id is not None):
        raise ap_unprocessable("Duplicate grn_line_id within a single supplier bill.")

    grn_lines_map: dict[UUID, ProcGoodsReceiptLine] = {}
    grns_map: dict[UUID, ProcGoodsReceipt] = {}
    if grn_line_ids:
        # First read GRN ids to lock headers before lines (global lock order).
        grn_ids = sorted(
            set(
                (
                    await session.scalars(
                        select(ProcGoodsReceiptLine.goods_receipt_id).where(
                            ProcGoodsReceiptLine.tenant_id == tenant_id,
                            ProcGoodsReceiptLine.id.in_(grn_line_ids),
                        )
                    )
                ).all()
            )
        )
        grn_stmt = (
            select(ProcGoodsReceipt)
            .where(
                ProcGoodsReceipt.tenant_id == tenant_id,
                ProcGoodsReceipt.id.in_(grn_ids),
                ProcGoodsReceipt.deleted_at.is_(None),
            )
            .order_by(ProcGoodsReceipt.id.asc())
        )
        if for_posting and session.get_bind().dialect.name == "postgresql":
            grn_stmt = grn_stmt.with_for_update()
        grns_map = {g.id: g for g in (await session.execute(grn_stmt)).scalars().all()}

        gl_stmt = (
            select(ProcGoodsReceiptLine)
            .where(
                ProcGoodsReceiptLine.tenant_id == tenant_id,
                ProcGoodsReceiptLine.id.in_(grn_line_ids),
            )
            .order_by(ProcGoodsReceiptLine.id.asc())
        )
        if for_posting and session.get_bind().dialect.name == "postgresql":
            gl_stmt = gl_stmt.with_for_update()
        grn_lines_map = {gl.id: gl for gl in (await session.execute(gl_stmt)).scalars().all()}

    grni_acct = None
    if bill_kind == ApBillKind.PO_GRN:
        grni_acct = await resolve_ap_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="grni",
            expected_types=LIABILITY_TYPES,
            for_share=for_posting,
        )

    bill_lines: list[ApBillLine] = []
    line_amounts_list: list[ArLineAmounts] = []
    eligible_itc_total = ZERO
    ineligible_itc_total = ZERO
    ppv_total = ZERO
    any_mismatch = False
    po_service_qty_in_bill: dict[UUID, Decimal] = {}

    for idx, li in enumerate(line_inputs, 1):
        tr = tax_rates.get(li.tax_rate_id) if li.tax_rate_id is not None else None
        if tr is not None and tr.tax_regime == "gst" and tr.rate_pct > ZERO:
            if not settings_row.gst_registered:
                raise ap_unprocessable(
                    "Organization is not GST-registered.", code="gst_not_registered"
                )
        hsn = validate_purchase_hsn(
            li.hsn_sac_code,
            settings_row=settings_row,
            has_positive_tax=bool(tr is not None and tr.rate_pct > ZERO),
            line_label=f"line {idx}",
        )
        # Validate line effective date against tax rate when provided
        try:
            calc = compute_ar_line_amounts(
                quantity=li.quantity,
                unit_price=li.unit_price,
                discount_pct=li.discount_pct,
                price_mode=price_mode,  # type: ignore[arg-type]
                supply_type=supply_type,
                tax_regime=tr.tax_regime if tr is not None else "non_gst",
                rate_pct=tr.rate_pct if tr is not None else ZERO,
                cgst_rate_pct=tr.cgst_rate_pct if tr is not None else ZERO,
                sgst_rate_pct=tr.sgst_rate_pct if tr is not None else ZERO,
                igst_rate_pct=tr.igst_rate_pct if tr is not None else ZERO,
            )
        except ValueError as exc:
            raise ap_unprocessable(str(exc)) from exc

        is_inv_or_cap = bill_kind == ApBillKind.PO_GRN or (
            standalone_classification
            in (
                ApStandaloneClassification.ASSET,
                ApStandaloneClassification.LEGACY_PRE_CUTOVER_GOODS,
            )
        )
        itc_val = validate_itc_and_tax_regime(
            tax_regime=tr.tax_regime if tr is not None else None,
            tax_amount=calc.tax_amount,
            itc_eligibility=li.itc_eligibility,
            is_inventory_or_capital_line=is_inv_or_cap,
        )
        if itc_val == ItcEligibility.ELIGIBLE.value:
            eligible_itc_total = round2(eligible_itc_total + calc.tax_amount)
        elif itc_val == ItcEligibility.INELIGIBLE.value:
            ineligible_itc_total = round2(ineligible_itc_total + calc.tax_amount)

        eff_price = compute_effective_excl_unit_price(
            taxable_amount=calc.taxable_amount, quantity=li.quantity
        )

        debit_account_id: UUID
        product_id: UUID | None = None
        po_line_id: UUID | None = None
        grn_line_id: UUID | None = None
        expected_cost: Decimal | None = None
        grni_source: str | None = None
        grni_amt = ZERO
        ppv_amt = ZERO

        if bill_kind == ApBillKind.PO_GRN:
            if li.grn_line_id is None:
                raise ap_unprocessable(f"Line {idx}: grn_line_id is required for po_grn bills.")
            gl = grn_lines_map.get(li.grn_line_id)
            if gl is None:
                raise NotFoundError(f"Line {idx}: GRN line not found.")
            grn = grns_map.get(gl.goods_receipt_id)
            if grn is None or grn.status != GoodsReceiptStatus.POSTED.value:
                raise ap_conflict(
                    f"Line {idx}: Goods receipt must be posted before billing.",
                    code="grn_not_posted",
                )
            if po is None:
                raise ap_unprocessable("purchase_order_id is required for po_grn bills.")
            if grn.purchase_order_id != po.id or grn.supplier_id != supplier.id:
                raise ap_conflict(
                    f"Line {idx}: GRN does not match bill purchase order and supplier.",
                    code="grn_po_supplier_mismatch",
                )
            if gl.currency != currency:
                raise ap_conflict(
                    f"Line {idx}: GRN currency '{gl.currency}' differs from bill currency.",
                    code="currency_mismatch_functional_gl",
                )
            po_line = po_lines.get(gl.po_line_id)
            if po_line is None or (li.po_line_id is not None and li.po_line_id != po_line.id):
                raise ap_conflict(
                    f"Line {idx}: po_line_id does not match GRN line.",
                    code="grn_po_line_mismatch",
                )
            if po_line.product_id != gl.product_id:
                raise ap_conflict(
                    f"Line {idx}: product mismatch between PO line and GRN line.",
                    code="grn_product_mismatch",
                )
            pool = await load_grni_line_pool_state(
                session,
                tenant_id=tenant_id,
                settings_row=settings_row,
                grn=grn,
                grn_line=gl,
            )
            if pool.kind == "legacy_unposted":
                raise ap_conflict(
                    f"Line {idx}: GRN line '{gl.id}' is legacy_unposted and cannot debit 2150 "
                    "GRNI. Record it as a standalone bill with legacy_pre_cutover_goods.",
                    code="legacy_unposted_grn_blocked",
                )
            qty_b = quantize_qty(li.quantity)
            if qty_b > pool.unbilled_grni_qty_remaining:
                raise ap_conflict(
                    f"Line {idx}: billed qty ({qty_b}) exceeds unbilled net received GRNI qty "
                    f"({pool.unbilled_grni_qty_remaining}). Overbilling cannot be overridden.",
                    code="over_billing_blocked",
                )
            grni_source = pool.kind
            grni_amt = allocate_cumulative(
                total_qty=pool.original_grni_qty,
                total_amount=pool.original_grni_amount,
                prior_qty=pool.prior_unbilled_grni_qty_consumed,
                prior_amount=pool.prior_unbilled_grni_amount_consumed,
                delta_qty=qty_b,
            )
            ppv_amt = round2(calc.taxable_amount - grni_amt)
            ppv_total = round2(ppv_total + ppv_amt)
            # B7: Compare effective excl unit price after discounts vs PO effective unit cost.
            expected_cost = _compute_po_line_effective_cost(po_line)
            if not evaluate_price_match(
                effective_unit_price=eff_price,
                expected_unit_cost=expected_cost,
                tolerance_pct=Decimal(settings_row.ap_price_variance_tolerance_pct),
            ):
                any_mismatch = True

            if grni_acct is None:
                raise ap_conflict(
                    "GRNI account mapping missing.", code="invalid_account_mapping"
                )
            debit_account_id = grni_acct.id
            po_line_id = po_line.id
            grn_line_id = gl.id
            product_id = gl.product_id

        elif bill_kind == ApBillKind.PO_SERVICE:
            if li.grn_line_id is not None:
                raise ap_unprocessable(
                    f"Line {idx}: po_service lines cannot reference grn_line_id."
                )
            if li.po_line_id is None or li.po_line_id not in po_lines:
                raise ap_unprocessable(f"Line {idx}: valid po_line_id required for po_service.")
            if li.debit_account_id is None:
                raise ap_unprocessable(f"Line {idx}: debit_account_id required for po_service.")
            po_line = po_lines[li.po_line_id]
            if po_line.product_type_snapshot != ProductType.SERVICE.value:
                raise ap_conflict(
                    f"Line {idx}: PO line is not a service line; use po_grn for goods.",
                    code="po_line_not_service",
                )
            already = await _already_billed_po_service_qty(
                session, tenant_id=tenant_id, po_line_id=po_line.id
            )
            in_bill = po_service_qty_in_bill.get(po_line.id, ZERO_QTY)
            new_tot = quantize_qty(already + in_bill + li.quantity)
            if new_tot > po_line.quantity:
                raise ap_conflict(
                    f"Line {idx}: billed service qty ({new_tot}) exceeds PO qty "
                    f"({po_line.quantity}). Overbilling cannot be overridden.",
                    code="over_billing_blocked",
                )
            po_service_qty_in_bill[po_line.id] = quantize_qty(in_bill + li.quantity)
            await assert_standalone_account_not_controlled(
                session,
                tenant_id=tenant_id,
                settings_row=settings_row,
                account_id=li.debit_account_id,
            )
            await lock_and_validate_posting_account(
                session,
                tenant_id=tenant_id,
                account_id=li.debit_account_id,
                expected_types=STANDALONE_DEBIT_TYPES,
                label=f"line {idx}",
                for_share=for_posting,
            )
            expected_cost = _compute_po_line_effective_cost(po_line)
            if not evaluate_price_match(
                effective_unit_price=eff_price,
                expected_unit_cost=expected_cost,
                tolerance_pct=Decimal(settings_row.ap_price_variance_tolerance_pct),
            ):
                any_mismatch = True
            debit_account_id = li.debit_account_id
            po_line_id = po_line.id
            product_id = po_line.product_id

        else:
            # Standalone bill (B6: never controlled 1300/1310/2150)
            if li.po_line_id is not None or li.grn_line_id is not None:
                raise ap_unprocessable(
                    f"Line {idx}: standalone bills cannot link PO or GRN lines."
                )
            if li.debit_account_id is None:
                raise ap_unprocessable(
                    f"Line {idx}: debit_account_id is required for standalone bills."
                )
            await assert_standalone_account_not_controlled(
                session,
                tenant_id=tenant_id,
                settings_row=settings_row,
                account_id=li.debit_account_id,
            )
            await lock_and_validate_posting_account(
                session,
                tenant_id=tenant_id,
                account_id=li.debit_account_id,
                expected_types=STANDALONE_DEBIT_TYPES,
                label=f"line {idx}",
                for_share=for_posting,
            )
            debit_account_id = li.debit_account_id

        line_amounts_list.append(calc)
        bill_lines.append(
            ApBillLine(
                id=uuid4(),
                tenant_id=tenant_id,
                bill_id=uuid4(),  # replaced by caller
                line_number=idx,
                po_line_id=po_line_id,
                grn_line_id=grn_line_id,
                product_id=product_id,
                debit_account_id=debit_account_id,
                tax_rate_id=tr.id if tr is not None else None,
                description=li.description.strip(),
                hsn_sac_code_snapshot=hsn,
                quantity=quantize_qty(li.quantity),
                unit_price=round4(li.unit_price),
                discount_pct=round2(li.discount_pct),
                line_gross=calc.line_gross,
                discount_amount=calc.discount_amount,
                taxable_amount=calc.taxable_amount,
                effective_unit_price=eff_price,
                expected_unit_cost=expected_cost,
                grni_source=grni_source,
                grni_amount=grni_amt,
                ppv_amount=ppv_amt,
                itc_eligibility=itc_val,
                cgst_rate_pct_snapshot=(
                    tr.cgst_rate_pct
                    if tr is not None and supply_type == "intra_state" and tr.tax_regime == "gst"
                    else ZERO
                ),
                sgst_rate_pct_snapshot=(
                    tr.sgst_rate_pct
                    if tr is not None and supply_type == "intra_state" and tr.tax_regime == "gst"
                    else ZERO
                ),
                igst_rate_pct_snapshot=(
                    tr.igst_rate_pct
                    if tr is not None and supply_type == "inter_state" and tr.tax_regime == "gst"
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
    try:
        doc_totals = compute_ar_document_totals(line_amounts_list, rounding_mode=rounding_mode)
    except ValueError as exc:
        raise ap_unprocessable(str(exc)) from exc

    if bill_kind == ApBillKind.STANDALONE:
        match_status = ApMatchStatus.NOT_APPLICABLE
    elif any_mismatch:
        match_status = ApMatchStatus.MISMATCH_PENDING_OVERRIDE
    else:
        match_status = ApMatchStatus.MATCHED

    totals_dict = {
        "taxable_subtotal": doc_totals.taxable_subtotal,
        "discount_total": doc_totals.discount_total,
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
    _ = supplier_invoice_date
    return (
        supply_type,
        pos_state,
        pos_rule,
        sup_gstin,
        sup_state,
        match_status,
        bill_lines,
        totals_dict,
    )


async def create_bill(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: ApBillCreate,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ApBillDetailRead:
    require_ap_permission(principal, "finance:ap_bills:create")
    reject_if_rcm_requested(payload.reverse_charge)
    idem_key = require_ap_idem_key(idempotency_key)
    tenant_id = principal.active_organization_id

    if payload.due_date < payload.supplier_invoice_date:
        raise ap_unprocessable("due_date cannot precede supplier_invoice_date.")

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="ap.bill.create",
        raw_key=idem_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        return ApBillDetailRead.model_validate(replay.body)

    settings_row = await load_org_settings_ap(session, tenant_id=tenant_id, for_share=True)
    func_currency = require_ap_gl_ready(settings_row)
    supplier = await _lock_supplier_for_share(
        session, tenant_id=tenant_id, supplier_id=payload.supplier_id
    )
    po: ProcPurchaseOrder | None = None
    po_lines: dict[UUID, ProcPurchaseOrderLine] = {}
    if payload.purchase_order_id is not None:
        po, po_lines = await _lock_po_and_lines(
            session,
            tenant_id=tenant_id,
            po_id=payload.purchase_order_id,
            supplier_id=supplier.id,
            func_currency=func_currency,
            for_update=False,
        )

    norm_inv_no = normalize_supplier_doc_number(payload.supplier_invoice_number)
    inv_fy_code = compute_supplier_doc_fy_code(
        payload.supplier_invoice_date, settings_row.fiscal_year_start_month
    )
    inv_fy_id = await find_optional_fiscal_year_id(
        session, tenant_id=tenant_id, target_date=payload.supplier_invoice_date
    )
    gl_fy_id = await find_optional_fiscal_year_id(
        session, tenant_id=tenant_id, target_date=payload.posting_date
    )

    (
        supply_type,
        pos_state,
        pos_rule,
        sup_gstin,
        sup_state,
        match_status,
        built_lines,
        totals,
    ) = await _build_and_validate_bill_lines(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        bill_kind=payload.bill_kind,
        standalone_classification=payload.standalone_classification,
        standalone_justification=payload.standalone_justification,
        supplier=supplier,
        po=po,
        po_lines=po_lines,
        currency=func_currency,
        price_mode=payload.price_mode,
        place_of_supply_override=payload.place_of_supply_state_code,
        line_inputs=payload.lines,
        supplier_invoice_date=payload.supplier_invoice_date,
        for_posting=False,
    )

    now = datetime.now(UTC)
    bill_id = uuid4()
    bill = ApBill(
        id=bill_id,
        tenant_id=tenant_id,
        bill_number=None,
        series_prefix="BILL",
        bill_kind=payload.bill_kind.value,
        standalone_classification=(
            payload.standalone_classification.value
            if payload.standalone_classification is not None
            else None
        ),
        standalone_justification=(
            payload.standalone_justification.strip()
            if payload.standalone_justification is not None
            and payload.standalone_justification.strip()
            else None
        ),
        supplier_invoice_number=payload.supplier_invoice_number.strip(),
        normalized_supplier_invoice_number=norm_inv_no,
        supplier_invoice_date=payload.supplier_invoice_date,
        supplier_invoice_fy_code=inv_fy_code,
        supplier_invoice_fy_id=inv_fy_id,
        posting_date=payload.posting_date,
        due_date=payload.due_date,
        supplier_id=supplier.id,
        purchase_order_id=po.id if po is not None else None,
        branch_id=payload.branch_id,
        fiscal_year_id=gl_fy_id,
        status=(
            ApBillStatus.PENDING_APPROVAL.value
            if match_status == ApMatchStatus.MISMATCH_PENDING_OVERRIDE
            else ApBillStatus.DRAFT.value
        ),
        match_status=match_status.value,
        currency=func_currency,
        supply_type=supply_type,
        price_mode=payload.price_mode,
        reverse_charge=False,
        place_of_supply_state_code=pos_state,
        place_of_supply_rule=pos_rule,
        place_of_supply_override_reason=payload.place_of_supply_override_reason,
        supplier_name_snapshot=supplier.name,
        supplier_gstin_snapshot=sup_gstin,
        supplier_state_code_snapshot=sup_state,
        supplier_tax_reg_type_snapshot=supplier.tax_registration_type,
        creator_membership_id=principal.membership_id,
        notes=payload.notes,
        version=1,
        created_at=now,
        updated_at=now,
        created_by=principal.user_id,
        updated_by=principal.user_id,
        **totals,
    )
    session.add(bill)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ap_conflict(
            f"Duplicate supplier invoice '{norm_inv_no}' for supplier in {inv_fy_code}.",
            code="duplicate_supplier_invoice",
        ) from exc

    for ln in built_lines:
        ln.bill_id = bill.id
        session.add(ln)
    await session.flush()

    detail = await _serialize_bill_detail(
        session, tenant_id=tenant_id, bill=bill, lines=built_lines
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.ap_bill.created",
        resource_type="ap_bill",
        resource_id=str(bill.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "bill_kind": bill.bill_kind,
            "standalone_classification": bill.standalone_classification,
            "standalone_justification": bill.standalone_justification,
            "supplier_invoice_number": bill.supplier_invoice_number,
            "supplier_invoice_fy_code": bill.supplier_invoice_fy_code,
            "match_status": bill.match_status,
            "grand_total": str(bill.grand_total),
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=201,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def create_bill_from_grn(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    grn_id: UUID,
    payload: ApBillFromGrnRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ApBillDetailRead:
    require_ap_permission(principal, "finance:ap_bills:create")
    tenant_id = principal.active_organization_id
    settings_row = await load_org_settings_ap(session, tenant_id=tenant_id, for_share=True)
    if not settings_row.inventory_gl_enabled:
        raise ap_conflict(
            "Inventory GL posting is not enabled; cannot create GRN-linked bill draft.",
            code="inventory_gl_not_enabled_for_grn_bill",
        )
    grn = await session.scalar(
        select(ProcGoodsReceipt).where(
            ProcGoodsReceipt.tenant_id == tenant_id,
            ProcGoodsReceipt.id == grn_id,
            ProcGoodsReceipt.deleted_at.is_(None),
        )
    )
    if grn is None:
        raise NotFoundError("Goods receipt not found.")
    if grn.status != GoodsReceiptStatus.POSTED.value:
        raise ap_conflict("Only posted goods receipts can be billed.", code="grn_not_posted")
    grn_lines = list(
        (
            await session.execute(
                select(ProcGoodsReceiptLine)
                .where(
                    ProcGoodsReceiptLine.tenant_id == tenant_id,
                    ProcGoodsReceiptLine.goods_receipt_id == grn.id,
                )
                .order_by(ProcGoodsReceiptLine.line_number.asc())
            )
        )
        .scalars()
        .all()
    )
    line_inputs: list[ApBillLineInput] = []
    for gl in grn_lines:
        pool = await load_grni_line_pool_state(
            session, tenant_id=tenant_id, settings_row=settings_row, grn=grn, grn_line=gl
        )
        if pool.kind == "legacy_unposted" or pool.unbilled_grni_qty_remaining <= ZERO_QTY:
            continue
        unit_price = pool.seeded_unit_cost if pool.seeded_unit_cost is not None else gl.unit_cost
        line_inputs.append(
            ApBillLineInput(
                po_line_id=gl.po_line_id,
                grn_line_id=gl.id,
                description=f"{gl.sku_snapshot} - {gl.name_snapshot}"[:240],
                quantity=pool.unbilled_grni_qty_remaining,
                unit_price=unit_price,
                itc_eligibility=ItcEligibility.NOT_APPLICABLE,
            )
        )
    if not line_inputs:
        raise ap_conflict(
            "Goods receipt has no unbilled GRNI-eligible lines remaining.",
            code="grn_nothing_to_bill",
        )
    return await create_bill(
        session,
        principal=principal,
        payload=ApBillCreate(
            bill_kind=ApBillKind.PO_GRN,
            supplier_id=grn.supplier_id,
            purchase_order_id=grn.purchase_order_id,
            supplier_invoice_number=payload.supplier_invoice_number,
            supplier_invoice_date=payload.supplier_invoice_date,
            posting_date=payload.posting_date,
            due_date=payload.due_date,
            price_mode=payload.price_mode,
            notes=payload.notes,
            lines=line_inputs,
        ),
        idempotency_key=idempotency_key,
        request=request,
    )


def _bill_filter_conds(
    *,
    tenant_id: UUID,
    status: ApBillStatus | None = None,
    supplier_id: UUID | None = None,
    purchase_order_id: UUID | None = None,
    goods_receipt_id: UUID | None = None,
    q: str | None = None,
) -> list[object]:
    """Shared tenant-scoped filters for bill list and CSV export parity."""
    conds: list[object] = [ApBill.tenant_id == tenant_id, ApBill.deleted_at.is_(None)]
    if status is not None:
        conds.append(ApBill.status == status.value)
    if supplier_id is not None:
        conds.append(ApBill.supplier_id == supplier_id)
    if purchase_order_id is not None:
        conds.append(ApBill.purchase_order_id == purchase_order_id)
    if goods_receipt_id is not None:
        conds.append(
            exists(
                select(1)
                .select_from(ApBillLine)
                .join(
                    ProcGoodsReceiptLine,
                    (ProcGoodsReceiptLine.tenant_id == ApBillLine.tenant_id)
                    & (ProcGoodsReceiptLine.id == ApBillLine.grn_line_id),
                )
                .where(
                    ApBillLine.tenant_id == tenant_id,
                    ApBillLine.bill_id == ApBill.id,
                    ProcGoodsReceiptLine.goods_receipt_id == goods_receipt_id,
                )
            )
        )
    if q is not None and q.strip():
        pattern = f"%{escape_like_pattern(q.strip().lower())}%"
        conds.append(
            or_(
                func.lower(func.coalesce(ApBill.bill_number, "")).like(pattern, escape="\\"),
                func.lower(ApBill.supplier_invoice_number).like(pattern, escape="\\"),
                func.lower(ApBill.normalized_supplier_invoice_number).like(pattern, escape="\\"),
                func.lower(ApBill.supplier_name_snapshot).like(pattern, escape="\\"),
            )
        )
    return conds


async def list_bills(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    status: ApBillStatus | None = None,
    supplier_id: UUID | None = None,
    purchase_order_id: UUID | None = None,
    goods_receipt_id: UUID | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> ApBillListRead:
    require_ap_permission(principal, "finance:ap_bills:read")
    tenant_id = principal.active_organization_id
    conds = _bill_filter_conds(
        tenant_id=tenant_id,
        status=status,
        supplier_id=supplier_id,
        purchase_order_id=purchase_order_id,
        goods_receipt_id=goods_receipt_id,
        q=q,
    )
    total = int((await session.scalar(select(func.count(ApBill.id)).where(*conds))) or 0)  # type: ignore[arg-type]
    rows = list(
        (
            await session.execute(
                select(ApBill)
                .where(*conds)  # type: ignore[arg-type]
                .order_by(ApBill.created_at.desc(), ApBill.id.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    from app.modules.payments.common import get_net_applied_by_bill

    paid_map = await get_net_applied_by_bill(
        session, tenant_id=tenant_id, bill_ids=[r.id for r in rows]
    )
    items: list[ApBillRead] = []
    for r in rows:
        dto = ApBillRead.model_validate(r)
        derived_paid = paid_map.get(r.id, ZERO)
        if derived_paid != dto.amount_paid:
            dto = dto.model_copy(update={"amount_paid": derived_paid})
        items.append(dto)
    return ApBillListRead(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
    )


async def get_bill_match_details(
    session: AsyncSession, *, principal: TenantPrincipalContext, bill_id: UUID
) -> ApBillMatchDetailsRead:
    """Return authoritative 3-way match comparison separating stored snapshots from live pools."""
    require_ap_permission(principal, "finance:ap_bills:read")
    tenant_id = principal.active_organization_id
    settings_row = await load_org_settings_ap(session, tenant_id=tenant_id)
    tolerance_pct = Decimal(settings_row.ap_price_variance_tolerance_pct)

    bill = await session.scalar(
        select(ApBill).where(
            ApBill.tenant_id == tenant_id, ApBill.id == bill_id, ApBill.deleted_at.is_(None)
        )
    )
    if bill is None:
        raise NotFoundError("Supplier bill not found.")
    bill_lines = await _load_bill_lines(session, tenant_id=tenant_id, bill_id=bill.id)
    is_draft = bill.status in (ApBillStatus.DRAFT.value, ApBillStatus.PENDING_APPROVAL.value)

    po_number: str | None = None
    po_lines_map: dict[UUID, ProcPurchaseOrderLine] = {}
    if bill.purchase_order_id is not None:
        po_row = await session.scalar(
            select(ProcPurchaseOrder).where(
                ProcPurchaseOrder.tenant_id == tenant_id,
                ProcPurchaseOrder.id == bill.purchase_order_id,
                ProcPurchaseOrder.deleted_at.is_(None),
            )
        )
        if po_row is not None:
            po_number = po_row.po_number
        po_lines_map = {
            pl.id: pl
            for pl in (
                await session.execute(
                    select(ProcPurchaseOrderLine).where(
                        ProcPurchaseOrderLine.tenant_id == tenant_id,
                        ProcPurchaseOrderLine.purchase_order_id == bill.purchase_order_id,
                    )
                )
            )
            .scalars()
            .all()
        }

    grn_line_ids = sorted({ln.grn_line_id for ln in bill_lines if ln.grn_line_id is not None})
    grn_lines_map: dict[UUID, ProcGoodsReceiptLine] = {}
    grns_map: dict[UUID, ProcGoodsReceipt] = {}
    pool_results: dict[UUID, GrniLinePoolResult] = {}
    if grn_line_ids:
        grn_lines_map = {
            gl.id: gl
            for gl in (
                await session.execute(
                    select(ProcGoodsReceiptLine).where(
                        ProcGoodsReceiptLine.tenant_id == tenant_id,
                        ProcGoodsReceiptLine.id.in_(grn_line_ids),
                    )
                )
            )
            .scalars()
            .all()
        }
        grn_ids = sorted({gl.goods_receipt_id for gl in grn_lines_map.values()})
        if grn_ids:
            grns_map = {
                g.id: g
                for g in (
                    await session.execute(
                        select(ProcGoodsReceipt).where(
                            ProcGoodsReceipt.tenant_id == tenant_id,
                            ProcGoodsReceipt.id.in_(grn_ids),
                            ProcGoodsReceipt.deleted_at.is_(None),
                        )
                    )
                )
                .scalars()
                .all()
            }
        pairs = [
            (grns_map[gl.goods_receipt_id], gl)
            for gl in grn_lines_map.values()
            if gl.goods_receipt_id in grns_map
        ]
        if settings_row.inventory_gl_enabled and pairs:
            pool_results = await load_grni_line_pool_states_batch(
                session,
                tenant_id=tenant_id,
                settings_row=settings_row,
                pairs=pairs,
            )

    # Batch-load OTHER posted bills qty for PO service lines (excluding current bill!)
    svc_po_line_ids = sorted(
        {
            ln.po_line_id
            for ln in bill_lines
            if bill.bill_kind == ApBillKind.PO_SERVICE.value and ln.po_line_id is not None
        }
    )
    svc_other_billed: dict[UUID, Decimal] = {}
    if svc_po_line_ids:
        for pl_id, qty_sum in (
            await session.execute(
                select(
                    ApBillLine.po_line_id,
                    func.coalesce(func.sum(ApBillLine.quantity), ZERO_QTY),
                )
                .join(
                    ApBill,
                    (ApBill.tenant_id == ApBillLine.tenant_id)
                    & (ApBill.id == ApBillLine.bill_id),
                )
                .where(
                    ApBillLine.tenant_id == tenant_id,
                    ApBillLine.po_line_id.in_(svc_po_line_ids),
                    ApBill.id != bill.id,
                    ApBill.deleted_at.is_(None),
                    ApBill.status == ApBillStatus.POSTED.value,
                )
                .group_by(ApBillLine.po_line_id)
            )
        ).all():
            if pl_id is not None:
                svc_other_billed[pl_id] = quantize_qty(Decimal(qty_sum or ZERO_QTY))

    # For posted bills, also exclude the current bill's qty from prior_billed_qty for PO_GRN lines!
    detail_lines: list[ApBillLineMatchDetailRead] = []
    for ln in bill_lines:
        po_line = po_lines_map.get(ln.po_line_id) if ln.po_line_id is not None else None
        po_eff_cost = _compute_po_line_effective_cost(po_line) if po_line is not None else None
        po_qty = po_line.quantity if po_line is not None else None

        price_var_unit: Decimal | None = None
        price_var_pct: Decimal | None = None
        price_ok: bool | None = None
        ref_cost = po_eff_cost if po_eff_cost is not None else ln.expected_unit_cost
        if ref_cost is not None and bill.bill_kind != ApBillKind.STANDALONE.value:
            price_var_unit = round4(ln.effective_unit_price - ref_cost)
            if ref_cost > ZERO:
                price_var_pct = round2((abs(price_var_unit) * Decimal("100")) / ref_cost)
            price_ok = evaluate_price_match(
                effective_unit_price=ln.effective_unit_price,
                expected_unit_cost=ref_cost,
                tolerance_pct=tolerance_pct,
            )

        if bill.bill_kind == ApBillKind.STANDALONE.value:
            detail_lines.append(
                ApBillLineMatchDetailRead(
                    bill_line_id=ln.id,
                    line_number=ln.line_number,
                    description=ln.description,
                    po_line_id=None,
                    grn_line_id=None,
                    current_bill_qty=ln.quantity,
                    bill_unit_price=ln.unit_price,
                    bill_discount_pct=ln.discount_pct,
                    bill_effective_unit_price=ln.effective_unit_price,
                    stored_expected_unit_cost=ln.expected_unit_cost,
                    stored_grni_source=ln.grni_source,
                    stored_grni_amount=ln.grni_amount,
                    stored_ppv_amount=ln.ppv_amount,
                    availability_status="not_applicable",
                    availability_message="Standalone bill is not linked to a PO or GRN.",
                )
            )
            continue

        if bill.bill_kind == ApBillKind.PO_SERVICE.value:
            other_billed = (
                svc_other_billed.get(ln.po_line_id, ZERO_QTY)
                if ln.po_line_id is not None
                else ZERO_QTY
            )
            rem_qty = (
                max(ZERO_QTY, quantize_qty(po_qty - other_billed))
                if po_qty is not None
                else None
            )
            over_q = (
                max(ZERO_QTY, quantize_qty(ln.quantity - rem_qty))
                if rem_qty is not None and is_draft
                else ZERO_QTY
            )
            detail_lines.append(
                ApBillLineMatchDetailRead(
                    bill_line_id=ln.id,
                    line_number=ln.line_number,
                    description=ln.description,
                    po_line_id=ln.po_line_id,
                    grn_line_id=None,
                    current_bill_qty=ln.quantity,
                    bill_unit_price=ln.unit_price,
                    bill_discount_pct=ln.discount_pct,
                    bill_effective_unit_price=ln.effective_unit_price,
                    stored_expected_unit_cost=ln.expected_unit_cost,
                    stored_grni_source=ln.grni_source,
                    stored_grni_amount=ln.grni_amount,
                    stored_ppv_amount=ln.ppv_amount,
                    availability_status="available" if po_line is not None else "unavailable",
                    availability_message=(
                        None if po_line is not None else "Linked PO line not found."
                    ),
                    po_qty=po_qty,
                    po_effective_unit_cost=po_eff_cost,
                    previously_billed_qty=other_billed,
                    current_draft_qty=ln.quantity if is_draft else ZERO_QTY,
                    remaining_billable_qty=rem_qty,
                    over_billed_qty=over_q if rem_qty is not None else None,
                    price_variance_per_unit=price_var_unit,
                    price_variance_pct=price_var_pct,
                    price_within_tolerance=price_ok,
                    qty_within_limit=(
                        (ln.quantity <= rem_qty) if rem_qty is not None and is_draft else True
                    ),
                )
            )
            continue

        # po_grn line
        gl = grn_lines_map.get(ln.grn_line_id) if ln.grn_line_id is not None else None
        grn = grns_map.get(gl.goods_receipt_id) if gl is not None else None
        if gl is None or grn is None:
            detail_lines.append(
                ApBillLineMatchDetailRead(
                    bill_line_id=ln.id,
                    line_number=ln.line_number,
                    description=ln.description,
                    po_line_id=ln.po_line_id,
                    grn_line_id=ln.grn_line_id,
                    current_bill_qty=ln.quantity,
                    bill_unit_price=ln.unit_price,
                    bill_discount_pct=ln.discount_pct,
                    bill_effective_unit_price=ln.effective_unit_price,
                    stored_expected_unit_cost=ln.expected_unit_cost,
                    stored_grni_source=ln.grni_source,
                    stored_grni_amount=ln.grni_amount,
                    stored_ppv_amount=ln.ppv_amount,
                    availability_status="unavailable",
                    availability_message="Linked GRN line could not be loaded.",
                    po_qty=po_qty,
                    po_effective_unit_cost=po_eff_cost,
                    price_variance_per_unit=price_var_unit,
                    price_variance_pct=price_var_pct,
                    price_within_tolerance=price_ok,
                )
            )
            continue

        if not settings_row.inventory_gl_enabled:
            detail_lines.append(
                ApBillLineMatchDetailRead(
                    bill_line_id=ln.id,
                    line_number=ln.line_number,
                    description=ln.description,
                    po_line_id=ln.po_line_id,
                    grn_line_id=ln.grn_line_id,
                    current_bill_qty=ln.quantity,
                    bill_unit_price=ln.unit_price,
                    bill_discount_pct=ln.discount_pct,
                    bill_effective_unit_price=ln.effective_unit_price,
                    stored_expected_unit_cost=ln.expected_unit_cost,
                    stored_grni_source=ln.grni_source,
                    stored_grni_amount=ln.grni_amount,
                    stored_ppv_amount=ln.ppv_amount,
                    availability_status="unavailable",
                    availability_message=(
                        "Inventory GL is not enabled; live GRNI pool availability is unavailable."
                    ),
                    po_qty=po_qty,
                    po_effective_unit_cost=po_eff_cost,
                    grn_id=grn.id,
                    grn_number=grn.grn_number,
                    grn_qty_received=gl.quantity_received,
                    grn_returned_qty=gl.returned_qty,
                    price_variance_per_unit=price_var_unit,
                    price_variance_pct=price_var_pct,
                    price_within_tolerance=price_ok,
                )
            )
            continue

        pr = pool_results.get(gl.id)
        if pr is None or pr.availability_status == "historical_mismatch" or pr.pool is None:
            detail_lines.append(
                ApBillLineMatchDetailRead(
                    bill_line_id=ln.id,
                    line_number=ln.line_number,
                    description=ln.description,
                    po_line_id=ln.po_line_id,
                    grn_line_id=ln.grn_line_id,
                    current_bill_qty=ln.quantity,
                    bill_unit_price=ln.unit_price,
                    bill_discount_pct=ln.discount_pct,
                    bill_effective_unit_price=ln.effective_unit_price,
                    stored_expected_unit_cost=ln.expected_unit_cost,
                    stored_grni_source=ln.grni_source,
                    stored_grni_amount=ln.grni_amount,
                    stored_ppv_amount=ln.ppv_amount,
                    availability_status=(
                        "historical_mismatch"
                        if pr is not None and pr.availability_status == "historical_mismatch"
                        else "unavailable"
                    ),
                    availability_message=(
                        pr.availability_message if pr is not None else "GRNI pool unavailable."
                    ),
                    po_qty=po_qty,
                    po_effective_unit_cost=po_eff_cost,
                    grn_id=grn.id,
                    grn_number=grn.grn_number,
                    grn_qty_received=gl.quantity_received,
                    grn_returned_qty=gl.returned_qty,
                    price_variance_per_unit=price_var_unit,
                    price_variance_pct=price_var_pct,
                    price_within_tolerance=price_ok,
                )
            )
            continue

        pool = pr.pool
        # Exclude THIS bill's qty if already POSTED (drafts aren't in prior_billed_qty).
        other_billed_q = (
            max(ZERO_QTY, quantize_qty(pool.prior_billed_qty - ln.quantity))
            if bill.status == ApBillStatus.POSTED.value
            else pool.prior_billed_qty
        )
        rem_q = pool.unbilled_grni_qty_remaining if pool.kind != "legacy_unposted" else None
        over_q = (
            max(ZERO_QTY, quantize_qty(ln.quantity - rem_q))
            if rem_q is not None and is_draft
            else ZERO_QTY
        )
        detail_lines.append(
            ApBillLineMatchDetailRead(
                bill_line_id=ln.id,
                line_number=ln.line_number,
                description=ln.description,
                po_line_id=ln.po_line_id,
                grn_line_id=ln.grn_line_id,
                current_bill_qty=ln.quantity,
                bill_unit_price=ln.unit_price,
                bill_discount_pct=ln.discount_pct,
                bill_effective_unit_price=ln.effective_unit_price,
                stored_expected_unit_cost=ln.expected_unit_cost,
                stored_grni_source=ln.grni_source,
                stored_grni_amount=ln.grni_amount,
                stored_ppv_amount=ln.ppv_amount,
                availability_status="available",
                po_qty=po_qty,
                po_effective_unit_cost=po_eff_cost,
                grn_id=grn.id,
                grn_number=grn.grn_number,
                grn_qty_received=gl.quantity_received,
                grn_returned_qty=gl.returned_qty,
                grni_pool_kind=pool.kind,
                grni_credit_amount=(
                    pool.original_grni_amount if pool.kind != "legacy_unposted" else None
                ),
                previously_billed_qty=other_billed_q,
                current_draft_qty=ln.quantity if is_draft else ZERO_QTY,
                remaining_billable_qty=rem_q,
                pending_credit_qty=pool.pending_credit_qty,
                over_billed_qty=over_q if rem_q is not None else None,
                price_variance_per_unit=price_var_unit,
                price_variance_pct=price_var_pct,
                price_within_tolerance=price_ok,
                qty_within_limit=(
                    (ln.quantity <= rem_q) if rem_q is not None and is_draft else True
                ),
            )
        )

    return ApBillMatchDetailsRead(
        bill_id=bill.id,
        bill_number=bill.bill_number,
        bill_kind=ApBillKind(bill.bill_kind),
        bill_status=ApBillStatus(bill.status),
        purchase_order_id=bill.purchase_order_id,
        po_number=po_number,
        currency=bill.currency,
        match_status=ApMatchStatus(bill.match_status),
        match_override_reason=bill.match_override_reason,
        match_override_by_membership_id=bill.match_override_by_membership_id,
        match_override_at=bill.match_override_at,
        price_tolerance_pct=tolerance_pct,
        lines=detail_lines,
    )


async def get_bill(
    session: AsyncSession, *, principal: TenantPrincipalContext, bill_id: UUID
) -> ApBillDetailRead:
    require_ap_permission(principal, "finance:ap_bills:read")
    tenant_id = principal.active_organization_id
    bill = await session.scalar(
        select(ApBill).where(
            ApBill.tenant_id == tenant_id, ApBill.id == bill_id, ApBill.deleted_at.is_(None)
        )
    )
    if bill is None:
        raise NotFoundError("Supplier bill not found.")
    return await _serialize_bill_detail(session, tenant_id=tenant_id, bill=bill)


async def update_bill(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    bill_id: UUID,
    payload: ApBillUpdate,
    request: Request | None = None,
) -> ApBillDetailRead:
    require_ap_permission(principal, "finance:ap_bills:update")
    if payload.reverse_charge is not None:
        reject_if_rcm_requested(payload.reverse_charge)
    tenant_id = principal.active_organization_id

    settings_row = await load_org_settings_ap(session, tenant_id=tenant_id, for_share=True)
    func_currency = require_ap_gl_ready(settings_row)

    stmt = select(ApBill).where(
        ApBill.tenant_id == tenant_id, ApBill.id == bill_id, ApBill.deleted_at.is_(None)
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    bill = (await session.execute(stmt)).scalar_one_or_none()
    if bill is None:
        raise NotFoundError("Supplier bill not found.")
    if bill.status not in (ApBillStatus.DRAFT.value, ApBillStatus.PENDING_APPROVAL.value):
        raise ap_conflict("Only draft or pending_approval bills can be edited.")
    if bill.version != payload.expected_version:
        raise ConflictError("Supplier bill was modified by another request. Reload and retry.")

    new_inv_no = (
        payload.supplier_invoice_number.strip()
        if payload.supplier_invoice_number is not None
        else bill.supplier_invoice_number
    )
    new_norm_no = normalize_supplier_doc_number(new_inv_no)
    new_inv_date = (
        payload.supplier_invoice_date
        if payload.supplier_invoice_date is not None
        else bill.supplier_invoice_date
    )
    new_posting_date = (
        payload.posting_date if payload.posting_date is not None else bill.posting_date
    )
    new_due_date = payload.due_date if payload.due_date is not None else bill.due_date
    if new_due_date < new_inv_date:
        raise ap_unprocessable("due_date cannot precede supplier_invoice_date.")

    new_fy_code = compute_supplier_doc_fy_code(new_inv_date, settings_row.fiscal_year_start_month)
    new_fy_id = await find_optional_fiscal_year_id(
        session, tenant_id=tenant_id, target_date=new_inv_date
    )
    bill.supplier_invoice_number = new_inv_no
    bill.normalized_supplier_invoice_number = new_norm_no
    bill.supplier_invoice_date = new_inv_date
    bill.supplier_invoice_fy_code = new_fy_code
    bill.supplier_invoice_fy_id = new_fy_id
    bill.posting_date = new_posting_date
    bill.due_date = new_due_date
    bill.fiscal_year_id = await find_optional_fiscal_year_id(
        session, tenant_id=tenant_id, target_date=new_posting_date
    )
    if payload.notes is not None:
        bill.notes = payload.notes

    relevant_change = (
        payload.lines is not None
        or payload.price_mode is not None
        or payload.place_of_supply_state_code is not None
        or payload.standalone_classification is not None
        or payload.standalone_justification is not None
    )
    existing_lines = await _load_bill_lines(
        session, tenant_id=tenant_id, bill_id=bill.id, for_update=True
    )
    if relevant_change:
        supplier = await _lock_supplier_for_share(
            session, tenant_id=tenant_id, supplier_id=bill.supplier_id
        )
        po: ProcPurchaseOrder | None = None
        po_lines: dict[UUID, ProcPurchaseOrderLine] = {}
        if bill.purchase_order_id is not None:
            po, po_lines = await _lock_po_and_lines(
                session,
                tenant_id=tenant_id,
                po_id=bill.purchase_order_id,
                supplier_id=supplier.id,
                func_currency=func_currency,
                for_update=False,
            )
        line_inputs = (
            payload.lines
            if payload.lines is not None
            else [
                ApBillLineInput(
                    po_line_id=ln.po_line_id,
                    grn_line_id=ln.grn_line_id,
                    debit_account_id=ln.debit_account_id,
                    tax_rate_id=ln.tax_rate_id,
                    description=ln.description,
                    hsn_sac_code=ln.hsn_sac_code_snapshot,
                    quantity=ln.quantity,
                    unit_price=ln.unit_price,
                    discount_pct=ln.discount_pct,
                    itc_eligibility=ItcEligibility(ln.itc_eligibility),
                )
                for ln in existing_lines
            ]
        )
        new_class = (
            payload.standalone_classification
            if payload.standalone_classification is not None
            else (
                ApStandaloneClassification(bill.standalone_classification)
                if bill.standalone_classification is not None
                else None
            )
        )
        new_just = (
            payload.standalone_justification
            if payload.standalone_justification is not None
            else bill.standalone_justification
        )
        new_price_mode = payload.price_mode if payload.price_mode is not None else bill.price_mode
        new_pos = (
            payload.place_of_supply_state_code
            if payload.place_of_supply_state_code is not None
            else bill.place_of_supply_state_code
        )
        (
            supply_type,
            pos_state,
            pos_rule,
            sup_gstin,
            sup_state,
            match_status,
            rebuilt,
            totals,
        ) = await _build_and_validate_bill_lines(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            bill_kind=ApBillKind(bill.bill_kind),
            standalone_classification=new_class,
            standalone_justification=new_just,
            supplier=supplier,
            po=po,
            po_lines=po_lines,
            currency=func_currency,
            price_mode=new_price_mode,
            place_of_supply_override=new_pos,
            line_inputs=line_inputs,
            supplier_invoice_date=new_inv_date,
            for_posting=False,
        )
        bill.standalone_classification = new_class.value if new_class is not None else None
        bill.standalone_justification = new_just.strip() if new_just and new_just.strip() else None
        bill.price_mode = new_price_mode
        bill.supply_type = supply_type
        bill.place_of_supply_state_code = pos_state
        bill.place_of_supply_rule = pos_rule
        if payload.place_of_supply_override_reason is not None:
            bill.place_of_supply_override_reason = payload.place_of_supply_override_reason
        bill.supplier_gstin_snapshot = sup_gstin
        bill.supplier_state_code_snapshot = sup_state
        # B7: Relevant draft change INVALIDATES any prior match override approval!
        bill.match_status = match_status.value
        bill.match_override_reason = None
        bill.match_override_by_membership_id = None
        bill.match_override_at = None
        bill.status = (
            ApBillStatus.PENDING_APPROVAL.value
            if match_status == ApMatchStatus.MISMATCH_PENDING_OVERRIDE
            else ApBillStatus.DRAFT.value
        )
        for k, v in totals.items():
            setattr(bill, k, v)
        await session.execute(
            delete(ApBillLine).where(
                ApBillLine.tenant_id == tenant_id, ApBillLine.bill_id == bill.id
            )
        )
        for ln in rebuilt:
            ln.bill_id = bill.id
            session.add(ln)
        existing_lines = rebuilt

    bill.version += 1
    bill.updated_at = datetime.now(UTC)
    bill.updated_by = principal.user_id
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ap_conflict(
            f"Duplicate supplier invoice '{new_norm_no}' for supplier in {new_fy_code}.",
            code="duplicate_supplier_invoice",
        ) from exc

    detail = await _serialize_bill_detail(
        session, tenant_id=tenant_id, bill=bill, lines=existing_lines
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.ap_bill.updated",
        resource_type="ap_bill",
        resource_id=str(bill.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"match_status": bill.match_status, "version": bill.version},
    )
    return detail


async def delete_bill(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    bill_id: UUID,
    expected_version: int,
    request: Request | None = None,
) -> dict[str, bool]:
    require_ap_permission(principal, "finance:ap_bills:update")
    tenant_id = principal.active_organization_id
    stmt = select(ApBill).where(
        ApBill.tenant_id == tenant_id, ApBill.id == bill_id, ApBill.deleted_at.is_(None)
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    bill = (await session.execute(stmt)).scalar_one_or_none()
    if bill is None:
        raise NotFoundError("Supplier bill not found.")
    if bill.status not in (ApBillStatus.DRAFT.value, ApBillStatus.PENDING_APPROVAL.value):
        raise ap_conflict("Only draft or pending_approval bills can be deleted.")
    if bill.version != expected_version:
        raise ConflictError("Supplier bill was modified by another request. Reload and retry.")
    bill.deleted_at = datetime.now(UTC)
    bill.updated_by = principal.user_id
    bill.version += 1
    await session.flush()
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.ap_bill.deleted",
        resource_type="ap_bill",
        resource_id=str(bill.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
    )
    return {"deleted": True}


async def approve_bill_match_override(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    bill_id: UUID,
    payload: ApMatchOverrideRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ApBillDetailRead:
    require_ap_permission(principal, "finance:ap_bills:override_match")
    idem_key = require_ap_idem_key(idempotency_key)
    tenant_id = principal.active_organization_id

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="ap.bill.override_match",
        raw_key=idem_key,
        payload={"bill_id": str(bill_id), **payload.model_dump(mode="json")},
    )
    if replay is not None:
        return ApBillDetailRead.model_validate(replay.body)

    stmt = select(ApBill).where(
        ApBill.tenant_id == tenant_id, ApBill.id == bill_id, ApBill.deleted_at.is_(None)
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    bill = (await session.execute(stmt)).scalar_one_or_none()
    if bill is None:
        raise NotFoundError("Supplier bill not found.")
    if bill.status not in (ApBillStatus.DRAFT.value, ApBillStatus.PENDING_APPROVAL.value):
        raise ap_conflict("Match override is only allowed before posting.")
    if bill.version != payload.expected_version:
        raise ConflictError("Supplier bill was modified by another request. Reload and retry.")
    if bill.match_status != ApMatchStatus.MISMATCH_PENDING_OVERRIDE.value:
        raise ap_conflict("Bill does not have a pending price-variance mismatch.")

    now = datetime.now(UTC)
    bill.match_status = ApMatchStatus.OVERRIDE_APPROVED.value
    bill.match_override_reason = payload.reason.strip()
    bill.match_override_by_membership_id = principal.membership_id
    bill.match_override_at = now
    bill.status = ApBillStatus.DRAFT.value
    bill.version += 1
    bill.updated_at = now
    bill.updated_by = principal.user_id
    await session.flush()

    detail = await _serialize_bill_detail(session, tenant_id=tenant_id, bill=bill)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.ap_bill.match_override_approved",
        resource_type="ap_bill",
        resource_id=str(bill.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"reason": bill.match_override_reason},
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def post_bill(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    bill_id: UUID,
    payload: ApPostRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ApBillDetailRead:
    require_ap_permission(principal, "finance:ap_bills:post")
    idem_key = require_ap_idem_key(idempotency_key)
    tenant_id = principal.active_organization_id

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="ap.bill.post",
        raw_key=idem_key,
        payload={"bill_id": str(bill_id), **payload.model_dump(mode="json")},
    )
    if replay is not None:
        return ApBillDetailRead.model_validate(replay.body)

    settings_row = await load_org_settings_ap(session, tenant_id=tenant_id, for_share=True)
    func_currency = require_ap_gl_ready(settings_row)

    # Pre-read bill IDs for strict acyclic lock order (supplier -> PO -> GRN -> bill).
    pre_bill = await session.scalar(
        select(ApBill).where(
            ApBill.tenant_id == tenant_id, ApBill.id == bill_id, ApBill.deleted_at.is_(None)
        )
    )
    if pre_bill is None:
        raise NotFoundError("Supplier bill not found.")
    if pre_bill.status == ApBillStatus.POSTED.value:
        raise ap_conflict("Supplier bill is already posted.", code="bill_already_posted")
    if pre_bill.status == ApBillStatus.VOID.value:
        raise ap_conflict("Voided supplier bill cannot be posted.", code="bill_void")

    supplier = await _lock_supplier_for_share(
        session, tenant_id=tenant_id, supplier_id=pre_bill.supplier_id
    )
    po: ProcPurchaseOrder | None = None
    po_lines: dict[UUID, ProcPurchaseOrderLine] = {}
    if pre_bill.purchase_order_id is not None:
        po, po_lines = await _lock_po_and_lines(
            session,
            tenant_id=tenant_id,
            po_id=pre_bill.purchase_order_id,
            supplier_id=supplier.id,
            func_currency=func_currency,
            for_update=True,
        )

    pre_lines = await _load_bill_lines(session, tenant_id=tenant_id, bill_id=pre_bill.id)
    if not pre_lines:
        raise ap_unprocessable("Cannot post a bill with zero lines.")

    # Lock GRNs/lines inside _build_and_validate_bill_lines (for_posting=True).
    line_inputs = [
        ApBillLineInput(
            po_line_id=ln.po_line_id,
            grn_line_id=ln.grn_line_id,
            debit_account_id=ln.debit_account_id,
            tax_rate_id=ln.tax_rate_id,
            description=ln.description,
            hsn_sac_code=ln.hsn_sac_code_snapshot,
            quantity=ln.quantity,
            unit_price=ln.unit_price,
            discount_pct=ln.discount_pct,
            itc_eligibility=ItcEligibility(ln.itc_eligibility),
        )
        for ln in pre_lines
    ]
    (
        supply_type,
        pos_state,
        pos_rule,
        sup_gstin,
        sup_state,
        recomputed_match,
        rebuilt_lines,
        totals,
    ) = await _build_and_validate_bill_lines(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        bill_kind=ApBillKind(pre_bill.bill_kind),
        standalone_classification=(
            ApStandaloneClassification(pre_bill.standalone_classification)
            if pre_bill.standalone_classification is not None
            else None
        ),
        standalone_justification=pre_bill.standalone_justification,
        supplier=supplier,
        po=po,
        po_lines=po_lines,
        currency=func_currency,
        price_mode=pre_bill.price_mode,
        place_of_supply_override=pre_bill.place_of_supply_state_code,
        line_inputs=line_inputs,
        supplier_invoice_date=pre_bill.supplier_invoice_date,
        for_posting=True,
    )

    # Lock bill row after PO/GRN locks (global lock order).
    # populate_existing=True avoids stale identity-map values from pre_bill under READ COMMITTED.
    bill_stmt = (
        select(ApBill)
        .where(ApBill.tenant_id == tenant_id, ApBill.id == bill_id, ApBill.deleted_at.is_(None))
        .execution_options(populate_existing=True)
    )
    if session.get_bind().dialect.name == "postgresql":
        bill_stmt = bill_stmt.with_for_update()
    bill = (await session.execute(bill_stmt)).scalar_one()
    if bill.status not in (ApBillStatus.DRAFT.value, ApBillStatus.PENDING_APPROVAL.value):
        raise ap_conflict("Supplier bill is no longer postable.")
    if bill.version != payload.expected_version:
        raise ConflictError("Supplier bill was modified by another request. Reload and retry.")
    reject_if_rcm_requested(bill.reverse_charge)

    # SoD check (B8)
    if (
        not settings_row.ap_allow_self_issue_bill
        and bill.creator_membership_id == principal.membership_id
    ):
        raise ForbiddenError(
            "Segregation of duties violation: bill creator cannot post their own bill."
        )

    # Match check (B7 + #6): require override_approved when mismatch exists!
    if (
        recomputed_match == ApMatchStatus.MISMATCH_PENDING_OVERRIDE
        and bill.match_status != ApMatchStatus.OVERRIDE_APPROVED.value
    ):
        raise ap_conflict(
            "Price variance exceeds org tolerance. Approve match override before posting.",
            code="match_tolerance_exceeded",
        )

    if totals["grand_total"] <= ZERO:
        raise ap_unprocessable("Posted supplier bill grand_total must be > 0.")

    fy, period = await resolve_fiscal_year_and_period(
        session, tenant_id=tenant_id, doc_date=bill.posting_date, for_share=True
    )
    check_period_postable(
        period,
        has_post_closed_permission="finance:periods:post_closed" in principal.permissions,
        override_reason=payload.closed_period_override_reason,
    )

    # Persist freshly recomputed cumulative GRNI/PPV/GST amounts BEFORE posting JE.
    await session.execute(
        delete(ApBillLine).where(ApBillLine.tenant_id == tenant_id, ApBillLine.bill_id == bill.id)
    )
    for ln in rebuilt_lines:
        ln.bill_id = bill.id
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
        if any(ln.ppv_amount != ZERO for ln in rebuilt_lines)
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
        rate_ids={ln.tax_rate_id for ln in rebuilt_lines if ln.tax_rate_id is not None},
    )

    je_lines: list[JournalLineInput] = []
    for ln in rebuilt_lines:
        if bill.bill_kind == ApBillKind.PO_GRN.value:
            if ln.grni_amount > ZERO:
                je_lines.append(
                    JournalLineInput(
                        account_id=ln.debit_account_id,
                        debit_amount=ln.grni_amount,
                        credit_amount=ZERO,
                        partner_type=PartnerType.SUPPLIER,
                        partner_id=supplier.id,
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
                            debit_amount=ln.ppv_amount,
                            credit_amount=ZERO,
                            memo="Purchase price variance (unfavorable)",
                        )
                    )
                else:
                    je_lines.append(
                        JournalLineInput(
                            account_id=ppv_acct.id,
                            debit_amount=ZERO,
                            credit_amount=-ln.ppv_amount,
                            memo="Purchase price variance (favorable)",
                        )
                    )
        else:
            if ln.taxable_amount > ZERO:
                je_lines.append(
                    JournalLineInput(
                        account_id=ln.debit_account_id,
                        debit_amount=ln.taxable_amount,
                        credit_amount=ZERO,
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
                        debit_amount=ln.tax_amount,
                        credit_amount=ZERO,
                        memo="Blocked ITC expense (Sec 17(5))",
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
                            debit_amount=amt,
                            credit_amount=ZERO,
                        )
                    )

    round_off = totals["round_off_amount"]
    if round_off > ZERO:
        re_acct = await resolve_ap_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="round_off_expense",
            expected_types=EXPENSE_TYPES,
        )
        je_lines.append(
            JournalLineInput(account_id=re_acct.id, debit_amount=round_off, credit_amount=ZERO)
        )
    elif round_off < ZERO:
        ri_acct = await resolve_ap_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="round_off_income",
            expected_types=REVENUE_TYPES,
        )
        je_lines.append(
            JournalLineInput(account_id=ri_acct.id, debit_amount=ZERO, credit_amount=-round_off)
        )

    je_lines.append(
        JournalLineInput(
            account_id=ap_acct.id,
            debit_amount=ZERO,
            credit_amount=totals["grand_total"],
            partner_type=PartnerType.SUPPLIER,
            partner_id=supplier.id,
        )
    )
    je_lines = _consolidate_je_lines(je_lines)

    # Gapless number allocated LAST inside the commit tx.
    bill_number = await allocate_ap_document_number(
        session,
        tenant_id=tenant_id,
        doc_type=ApSequenceDocType.BILL,
        fiscal_year=fy,
        posting_date=bill.posting_date,
    )
    je = await post_system_journal_entry(
        session,
        tenant_id=tenant_id,
        source_module=JournalSourceModule.AP,
        source_type="ap_bill",
        source_id=bill.id,
        source_event="posted",
        posting_date=bill.posting_date,
        description=f"Supplier bill {bill_number} ({bill.supplier_invoice_number})"[:500],
        reference=bill_number,
        lines=je_lines,
        actor_membership_id=principal.membership_id,
        actor_user_id=principal.user_id,
        closed_period_override_reason=payload.closed_period_override_reason,
    )

    now = datetime.now(UTC)
    bill.bill_number = bill_number
    bill.fiscal_year_id = fy.id
    bill.fiscal_period_id = period.id
    bill.journal_entry_id = je.id
    bill.status = ApBillStatus.POSTED.value
    bill.supply_type = supply_type
    bill.place_of_supply_state_code = pos_state
    bill.place_of_supply_rule = pos_rule
    bill.supplier_gstin_snapshot = sup_gstin
    bill.supplier_state_code_snapshot = sup_state
    bill.posted_at = now
    bill.posted_by_membership_id = principal.membership_id
    bill.closed_period_override_reason = payload.closed_period_override_reason
    for k, v in totals.items():
        setattr(bill, k, v)
    bill.version += 1
    bill.updated_at = now
    bill.updated_by = principal.user_id
    await session.flush()

    detail = await _serialize_bill_detail(
        session, tenant_id=tenant_id, bill=bill, lines=rebuilt_lines
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.ap_bill.posted",
        resource_type="ap_bill",
        resource_id=str(bill.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "bill_number": bill.bill_number,
            "journal_entry_id": str(je.id),
            "grand_total": str(bill.grand_total),
            "match_status": bill.match_status,
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def post_exact_reciprocal_reversal_je(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    original_je_id: UUID,
    source_type: str,
    source_id: UUID,
    posting_date: object,
    reference: str,
    description: str,
    actor_membership_id: UUID,
    actor_user_id: UUID | None,
    closed_period_override_reason: str | None = None,
) -> JournalEntryDetailRead:
    """Safeguard #2: Reverse the exact stored GL journal lines (never recalculate)."""
    orig_lines = list(
        (
            await session.execute(
                select(FinJournalLine)
                .where(
                    FinJournalLine.tenant_id == tenant_id,
                    FinJournalLine.journal_entry_id == original_je_id,
                )
                .order_by(FinJournalLine.line_number.asc())
            )
        )
        .scalars()
        .all()
    )
    rev_lines = [
        JournalLineInput(
            account_id=ln.account_id,
            debit_amount=ln.credit_amount,
            credit_amount=ln.debit_amount,
            partner_type=PartnerType(ln.partner_type) if ln.partner_type is not None else None,
            partner_id=ln.partner_id,
            memo=f"Void reversal of {reference}",
        )
        for ln in orig_lines
    ]
    return await post_system_journal_entry(
        session,
        tenant_id=tenant_id,
        source_module=JournalSourceModule.AP,
        source_type=source_type,
        source_id=source_id,
        source_event="voided",
        posting_date=posting_date,  # type: ignore[arg-type]
        description=description[:500],
        reference=f"VOID-{reference}"[:64],
        lines=rev_lines,
        actor_membership_id=actor_membership_id,
        actor_user_id=actor_user_id,
        closed_period_override_reason=closed_period_override_reason,
    )


async def void_bill(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    bill_id: UUID,
    payload: ApVoidRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ApBillDetailRead:
    require_ap_permission(principal, "finance:ap_bills:void")
    idem_key = require_ap_idem_key(idempotency_key)
    tenant_id = principal.active_organization_id

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="ap.bill.void",
        raw_key=idem_key,
        payload={"bill_id": str(bill_id), **payload.model_dump(mode="json")},
    )
    if replay is not None:
        return ApBillDetailRead.model_validate(replay.body)

    # Pre-read bill metadata for strict acyclic lock order
    # (org_settings FOR SHARE -> GRN -> GRN line -> bill).
    pre_bill = await session.scalar(
        select(ApBill).where(
            ApBill.tenant_id == tenant_id, ApBill.id == bill_id, ApBill.deleted_at.is_(None)
        )
    )
    if pre_bill is None:
        raise NotFoundError("Supplier bill not found.")
    if pre_bill.status != ApBillStatus.POSTED.value:
        raise ap_conflict("Only posted supplier bills can be voided.")

    settings_row = await load_org_settings_ap(session, tenant_id=tenant_id, for_share=True)
    locked_grns_map: dict[UUID, ProcGoodsReceipt] = {}
    locked_gls_map: dict[UUID, ProcGoodsReceiptLine] = {}
    pre_bill_lines: list[ApBillLine] = []
    if pre_bill.bill_kind == ApBillKind.PO_GRN.value:
        pre_bill_lines = await _load_bill_lines(
            session, tenant_id=tenant_id, bill_id=pre_bill.id
        )
        grn_line_ids = sorted(
            {ln.grn_line_id for ln in pre_bill_lines if ln.grn_line_id is not None}
        )
        if grn_line_ids:
            grn_ids = sorted(
                set(
                    (
                        await session.scalars(
                            select(ProcGoodsReceiptLine.goods_receipt_id).where(
                                ProcGoodsReceiptLine.tenant_id == tenant_id,
                                ProcGoodsReceiptLine.id.in_(grn_line_ids),
                            )
                        )
                    ).all()
                )
            )
            grn_stmt = (
                select(ProcGoodsReceipt)
                .where(
                    ProcGoodsReceipt.tenant_id == tenant_id,
                    ProcGoodsReceipt.id.in_(grn_ids),
                )
                .order_by(ProcGoodsReceipt.id.asc())
            )
            if session.get_bind().dialect.name == "postgresql":
                grn_stmt = grn_stmt.with_for_update()
            locked_grns_map = {
                g.id: g for g in (await session.execute(grn_stmt)).scalars().all()
            }
            gl_stmt = (
                select(ProcGoodsReceiptLine)
                .where(
                    ProcGoodsReceiptLine.tenant_id == tenant_id,
                    ProcGoodsReceiptLine.id.in_(grn_line_ids),
                )
                .order_by(ProcGoodsReceiptLine.id.asc())
            )
            if session.get_bind().dialect.name == "postgresql":
                gl_stmt = gl_stmt.with_for_update()
            locked_gls_map = {
                gl.id: gl for gl in (await session.execute(gl_stmt)).scalars().all()
            }

    stmt = (
        select(ApBill)
        .where(ApBill.tenant_id == tenant_id, ApBill.id == bill_id, ApBill.deleted_at.is_(None))
        .execution_options(populate_existing=True)
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    bill = (await session.execute(stmt)).scalar_one_or_none()
    if bill is None:
        raise NotFoundError("Supplier bill not found.")
    if bill.status != ApBillStatus.POSTED.value:
        raise ap_conflict("Only posted supplier bills can be voided.")
    if bill.version != payload.expected_version:
        raise ConflictError("Supplier bill was modified by another request. Reload and retry.")
    from app.modules.payments.common import get_max_bill_settlement_date, get_net_applied_by_bill

    paid_map = await get_net_applied_by_bill(session, tenant_id=tenant_id, bill_ids=[bill.id])
    net_applied = paid_map.get(bill.id, ZERO)
    if bill.amount_paid != ZERO or net_applied > ZERO:
        raise ap_conflict(
            "Cannot void a supplier bill with applied payments. Unapply payments first.",
            code="bill_has_payments",
        )
    max_settle_dt = await get_max_bill_settlement_date(
        session, tenant_id=tenant_id, bill_id=bill.id
    )
    if max_settle_dt is not None and payload.void_date < max_settle_dt:
        raise ap_conflict(
            "Cannot void a supplier bill before its latest payment settlement event date.",
            code="void_before_settlement_event",
        )
    if payload.void_date < bill.posting_date:
        raise ap_unprocessable("void_date cannot precede bill posting_date.")

    active_note_id = await session.scalar(
        select(ApCreditDebitNote.id).where(
            ApCreditDebitNote.tenant_id == tenant_id,
            ApCreditDebitNote.original_bill_id == bill.id,
            ApCreditDebitNote.deleted_at.is_(None),
            ApCreditDebitNote.status != ApNoteStatus.VOID.value,
        )
    )
    if active_note_id is not None:
        raise ap_conflict(
            "Cannot void a supplier bill that has active draft or posted AP notes.",
            code="bill_has_active_notes",
        )

    # Guard against voiding a po_grn bill whose GRN lines have already-billed RTS returns.
    if bill.bill_kind == ApBillKind.PO_GRN.value:
        for ln in pre_bill_lines:
            if ln.grn_line_id is None:
                continue
            gl = locked_gls_map.get(ln.grn_line_id)
            grn = locked_grns_map.get(gl.goods_receipt_id) if gl is not None else None
            if gl is None or grn is None:
                continue
            pool = await load_grni_line_pool_state(
                session,
                tenant_id=tenant_id,
                settings_row=settings_row,
                grn=grn,
                grn_line=gl,
            )
            if quantize_qty(pool.prior_billed_qty - ln.quantity) < (
                pool.prior_billed_returned_qty
            ):
                raise ap_conflict(
                    "Cannot void supplier bill because goods received against it have "
                    "already-billed returns (RTS). Settle via AP Debit Note instead.",
                    code="bill_has_billed_returns",
                )

    _fy, void_period = await resolve_fiscal_year_and_period(
        session, tenant_id=tenant_id, doc_date=payload.void_date, for_share=True
    )
    if void_period.id != bill.fiscal_period_id:
        raise ap_conflict(
            "Bills can only be voided within their original fiscal period. Use AP notes instead.",
            code="void_outside_original_period",
        )
    check_period_postable(
        void_period,
        has_post_closed_permission="finance:periods:post_closed" in principal.permissions,
        override_reason=payload.closed_period_override_reason,
    )

    if bill.journal_entry_id is None or bill.bill_number is None:
        raise ap_conflict("Posted bill missing journal link or bill number.")
    rev_je = await post_exact_reciprocal_reversal_je(
        session,
        tenant_id=tenant_id,
        original_je_id=bill.journal_entry_id,
        source_type="ap_bill",
        source_id=bill.id,
        posting_date=payload.void_date,
        reference=bill.bill_number,
        description=f"Void supplier bill {bill.bill_number}: {payload.reason}",
        actor_membership_id=principal.membership_id,
        actor_user_id=principal.user_id,
        closed_period_override_reason=payload.closed_period_override_reason,
    )

    now = datetime.now(UTC)
    bill.status = ApBillStatus.VOID.value
    bill.void_date = payload.void_date
    bill.voided_at = now
    bill.voided_by_membership_id = principal.membership_id
    bill.void_reason = payload.reason.strip()
    bill.reversal_journal_entry_id = rev_je.id
    bill.version += 1
    bill.updated_at = now
    bill.updated_by = principal.user_id
    await session.flush()

    detail = await _serialize_bill_detail(session, tenant_id=tenant_id, bill=bill)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.ap_bill.voided",
        resource_type="ap_bill",
        resource_id=str(bill.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "bill_number": bill.bill_number,
            "reversal_journal_entry_id": str(rev_je.id),
            "void_date": payload.void_date.isoformat(),
            "reason": bill.void_reason,
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def export_bills_csv(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    status: ApBillStatus | None = None,
    supplier_id: UUID | None = None,
    purchase_order_id: UUID | None = None,
    goods_receipt_id: UUID | None = None,
    q: str | None = None,
    request: Request | None = None,
) -> str:
    require_ap_permission(principal, "finance:ap_bills:export")
    tenant_id = principal.active_organization_id
    await _enforce_redis_window_limit(
        key=f"ratelimit:ap_bills_export:{tenant_id}:{principal.user_id}",
        max_attempts=10,
        window_sec=300,
        message="Too many supplier bill exports. Try again shortly.",
    )
    conds = _bill_filter_conds(
        tenant_id=tenant_id,
        status=status,
        supplier_id=supplier_id,
        purchase_order_id=purchase_order_id,
        goods_receipt_id=goods_receipt_id,
        q=q,
    )
    rows = list(
        (
            await session.execute(
                select(ApBill)
                .where(*conds)  # type: ignore[arg-type]
                .order_by(ApBill.posting_date.desc(), ApBill.id.desc())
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
        "bill_number",
        "supplier_invoice_number",
        "supplier_invoice_fy_code",
        "supplier_name",
        "bill_kind",
        "status",
        "match_status",
        "posting_date",
        "due_date",
        "currency",
        "taxable_subtotal",
        "tax_total",
        "ppv_total",
        "grand_total",
    ]
    data: list[list[object]] = [
        [
            r.bill_number or "",
            r.supplier_invoice_number,
            r.supplier_invoice_fy_code,
            r.supplier_name_snapshot,
            r.bill_kind,
            r.status,
            r.match_status,
            r.posting_date.isoformat(),
            r.due_date.isoformat(),
            r.currency,
            str(r.taxable_subtotal),
            str(r.tax_total),
            str(r.ppv_total),
            str(r.grand_total),
        ]
        for r in rows
    ]
    body = render_csv_rows(header, data)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.ap_bills.exported",
        resource_type="ap_bill",
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"row_count": len(rows)},
    )
    return body
