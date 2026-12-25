"""Service layer for Sub-Phase 3B Goods Receipt Notes (GRNs) and RTS Reversals."""

from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID, uuid4

from app.core.exceptions import AppError, BadRequestError, ConflictError, NotFoundError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.authentication.rate_limit import _enforce_redis_window_limit
from app.modules.crm.common import (
    EXPORT_MAX_ROWS,
    escape_like_pattern,
    render_csv_rows,
)
from app.modules.inventory.models import (
    InvWarehouse,
    StockMovementType,
    StockReferenceType,
    WacStatus,
)
from app.modules.inventory.stock_service import (
    apply_stock_movement,
    compute_next_wac_state,
    ensure_and_lock_stock_balances,
)
from app.modules.organizations.models import OrganizationSetting
from app.modules.procurement.common import (
    compute_max_receivable,
    load_membership_display_names,
    lock_active_products_for_share,
    lock_active_warehouse_for_share,
    quantize_cost,
    quantize_qty,
    require_idempotency_key,
    require_permission_code,
    require_visible_po,
    unprocessable_entity,
    visible_po_exists_expr,
)
from app.modules.procurement.grni_allocation import (
    GrniLinePoolResult,
    load_grni_line_pool_states_batch,
    load_settled_qty_by_reversal_line_ids,
)
from app.modules.procurement.models import (
    GoodsReceiptStatus,
    ProcGoodsReceipt,
    ProcGoodsReceiptLine,
    ProcGoodsReceiptReversal,
    ProcGoodsReceiptReversalLine,
    ProcPurchaseOrder,
    ProcPurchaseOrderLine,
    ProcSequenceDocType,
    ProcSupplier,
    PurchaseOrderStatus,
)
from app.modules.procurement.numbering import allocate_procurement_document_number
from app.modules.procurement.schemas import (
    GoodsReceiptCreate,
    GoodsReceiptDetailRead,
    GoodsReceiptLineInput,
    GoodsReceiptLineRead,
    GoodsReceiptRead,
    GoodsReceiptReversalLineRead,
    GoodsReceiptReversalRead,
    GoodsReceiptReverseRequest,
    GoodsReceiptUpdate,
    ProcurementVersionActionRequest,
)
from app.modules.sales.models import ProductType
from fastapi import Request, status
from sqlalchemy import ColumnElement, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


async def _get_org_settings_for_share(
    session: AsyncSession,
    *,
    tenant_id: UUID,
) -> OrganizationSetting | None:
    stmt = select(OrganizationSetting).where(OrganizationSetting.tenant_id == tenant_id)
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    return (await session.execute(stmt)).scalar_one_or_none()


async def _get_allow_negative_stock_for_share(
    session: AsyncSession,
    *,
    tenant_id: UUID,
) -> bool:
    row = await _get_org_settings_for_share(session, tenant_id=tenant_id)
    if row is None or row.inventory_gl_enabled:
        return False
    return bool(row.allow_negative_stock)


async def _load_supplier_labels(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    supplier_ids: Sequence[UUID],
) -> dict[UUID, tuple[str, str]]:
    unique_ids = sorted(set(supplier_ids))
    if not unique_ids:
        return {}
    rows = (
        await session.execute(
            select(ProcSupplier.id, ProcSupplier.code, ProcSupplier.name).where(
                ProcSupplier.tenant_id == tenant_id,
                ProcSupplier.id.in_(unique_ids),
            )
        )
    ).all()
    return {sup_id: (code, name) for sup_id, code, name in rows}


async def _load_warehouse_labels(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    warehouse_ids: Sequence[UUID],
) -> dict[UUID, tuple[str, str]]:
    unique_ids = sorted(set(warehouse_ids))
    if not unique_ids:
        return {}
    rows = (
        await session.execute(
            select(InvWarehouse.id, InvWarehouse.code, InvWarehouse.name).where(
                InvWarehouse.tenant_id == tenant_id,
                InvWarehouse.id.in_(unique_ids),
            )
        )
    ).all()
    return {wh_id: (code, name) for wh_id, code, name in rows}


async def _load_po_numbers(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    po_ids: Sequence[UUID],
) -> dict[UUID, str]:
    unique_ids = sorted(set(po_ids))
    if not unique_ids:
        return {}
    rows = (
        await session.execute(
            select(ProcPurchaseOrder.id, ProcPurchaseOrder.po_number).where(
                ProcPurchaseOrder.tenant_id == tenant_id,
                ProcPurchaseOrder.id.in_(unique_ids),
            )
        )
    ).all()
    return {po_id: po_number for po_id, po_number in rows}


def _to_grn_read(
    grn: ProcGoodsReceipt,
    *,
    po_numbers: dict[UUID, str],
    supplier_labels: dict[UUID, tuple[str, str]],
    warehouse_labels: dict[UUID, tuple[str, str]],
    member_names: dict[UUID, str],
) -> GoodsReceiptRead:
    sup_code, sup_name = supplier_labels.get(grn.supplier_id, ("UNKNOWN", "Unknown supplier"))
    wh_code, wh_name = warehouse_labels.get(grn.warehouse_id, ("UNKNOWN", "Unknown warehouse"))
    return GoodsReceiptRead(
        id=grn.id,
        grn_number=grn.grn_number,
        purchase_order_id=grn.purchase_order_id,
        po_number=po_numbers.get(grn.purchase_order_id, "UNKNOWN"),
        supplier_id=grn.supplier_id,
        supplier_code=sup_code,
        supplier_name=sup_name,
        warehouse_id=grn.warehouse_id,
        warehouse_code=wh_code,
        warehouse_name=wh_name,
        receiver_membership_id=grn.receiver_membership_id,
        receiver_name=member_names.get(grn.receiver_membership_id, "Unknown member"),
        status=grn.status,
        supplier_delivery_ref=grn.supplier_delivery_ref,
        received_date=grn.received_date,
        posted_at=grn.posted_at,
        posted_by_membership_id=grn.posted_by_membership_id,
        poster_name=(
            member_names.get(grn.posted_by_membership_id)
            if grn.posted_by_membership_id is not None
            else None
        ),
        notes=grn.notes,
        version=grn.version,
        created_at=grn.created_at,
        updated_at=grn.updated_at,
    )


def _as_return_attr(
    raw: str | None,
) -> str | None:
    if raw in ("auto", "unseeded", "opening_seeded", "already_billed"):
        return raw
    return None


async def _serialize_grn_detail(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    grn: ProcGoodsReceipt,
    lines: Sequence[ProcGoodsReceiptLine],
    principal: TenantPrincipalContext | None = None,
    po_number: str | None = None,
) -> GoodsReceiptDetailRead:
    reversals = list(
        (
            await session.execute(
                select(ProcGoodsReceiptReversal)
                .where(
                    ProcGoodsReceiptReversal.tenant_id == tenant_id,
                    ProcGoodsReceiptReversal.goods_receipt_id == grn.id,
                )
                .order_by(
                    ProcGoodsReceiptReversal.created_at.asc(),
                    ProcGoodsReceiptReversal.id.asc(),
                )
            )
        )
        .scalars()
        .all()
    )
    reversal_ids = [rev.id for rev in reversals]
    rev_lines_by_rev: dict[UUID, list[ProcGoodsReceiptReversalLine]] = {}
    if reversal_ids:
        rev_line_rows = list(
            (
                await session.execute(
                    select(ProcGoodsReceiptReversalLine)
                    .where(
                        ProcGoodsReceiptReversalLine.tenant_id == tenant_id,
                        ProcGoodsReceiptReversalLine.reversal_id.in_(reversal_ids),
                    )
                    .order_by(
                        ProcGoodsReceiptReversalLine.line_number.asc(),
                        ProcGoodsReceiptReversalLine.id.asc(),
                    )
                )
            )
            .scalars()
            .all()
        )
        for rl in rev_line_rows:
            rev_lines_by_rev.setdefault(rl.reversal_id, []).append(rl)

    po_numbers = (
        {grn.purchase_order_id: po_number}
        if po_number is not None
        else await _load_po_numbers(session, tenant_id=tenant_id, po_ids=[grn.purchase_order_id])
    )
    supplier_labels = await _load_supplier_labels(
        session, tenant_id=tenant_id, supplier_ids=[grn.supplier_id]
    )
    warehouse_labels = await _load_warehouse_labels(
        session, tenant_id=tenant_id, warehouse_ids=[grn.warehouse_id]
    )
    member_ids: list[UUID | None] = [grn.receiver_membership_id, grn.posted_by_membership_id]
    member_ids.extend(rev.actor_membership_id for rev in reversals)
    member_names = await load_membership_display_names(
        session, tenant_id=tenant_id, membership_ids=member_ids
    )

    summary = _to_grn_read(
        grn,
        po_numbers=po_numbers,
        supplier_labels=supplier_labels,
        warehouse_labels=warehouse_labels,
        member_names=member_names,
    )
    grn_line_by_id = {line.id: line for line in lines}
    perms = principal.permissions if principal is not None else frozenset()
    can_read_ap_bills = "finance:ap_bills:read" in perms
    can_read_ap_settlement = can_read_ap_bills or ("finance:ap_notes:read" in perms)

    # Batch-load authoritative GRNI/AP pool summaries ONLY for authorized AP readers (no N+1).
    pool_results: dict[UUID, GrniLinePoolResult] = {}
    settings_row: OrganizationSetting | None = None
    if can_read_ap_bills and grn.status == GoodsReceiptStatus.POSTED.value and lines:
        settings_row = await session.scalar(
            select(OrganizationSetting).where(OrganizationSetting.tenant_id == tenant_id)
        )
        inv_gl_on = bool(settings_row.inventory_gl_enabled) if settings_row is not None else False
        if inv_gl_on:
            pool_results = await load_grni_line_pool_states_batch(
                session,
                tenant_id=tenant_id,
                settings_row=settings_row,
                pairs=[(grn, ln) for ln in lines],
            )

    all_rev_line_ids = [rl.id for rev in reversals for rl in rev_lines_by_rev.get(rev.id, [])]
    settled_by_rl: dict[UUID, Decimal] = {}
    if can_read_ap_settlement and all_rev_line_ids:
        settled_by_rl = await load_settled_qty_by_reversal_line_ids(
            session, tenant_id=tenant_id, reversal_line_ids=all_rev_line_ids
        )

    def _build_line_read(line: ProcGoodsReceiptLine) -> GoodsReceiptLineRead:
        ap_status: str
        ap_msg: str | None = None
        pool_kind: str | None = None
        grni_amt: Decimal | None = None
        billed_q: Decimal | None = None
        rem_q: Decimal | None = None
        pend_q: Decimal | None = None

        if not can_read_ap_bills:
            ap_status = "restricted"
        elif grn.status != GoodsReceiptStatus.POSTED.value:
            ap_status = "not_posted"
        elif settings_row is None or not settings_row.inventory_gl_enabled:
            ap_status = "unavailable"
            ap_msg = "Inventory GL is not enabled for this organization; GRNI billing pool is N/A."
        else:
            pr = pool_results.get(line.id)
            if pr is None:
                ap_status = "unavailable"
                ap_msg = "GRNI pool state unavailable."
            elif pr.availability_status == "historical_mismatch" or pr.pool is None:
                ap_status = "historical_mismatch"
                ap_msg = pr.availability_message
            else:
                ap_status = "available"
                pool_kind = pr.pool.kind
                grni_amt = (
                    pr.pool.original_grni_amount
                    if pr.pool.kind != "legacy_unposted"
                    else None
                )
                billed_q = pr.pool.prior_billed_qty
                rem_q = (
                    pr.pool.unbilled_grni_qty_remaining
                    if pr.pool.kind != "legacy_unposted"
                    else None
                )
                pend_q = pr.pool.pending_credit_qty

        return GoodsReceiptLineRead(
            id=line.id,
            goods_receipt_id=line.goods_receipt_id,
            po_line_id=line.po_line_id,
            product_id=line.product_id,
            line_number=line.line_number,
            sku=line.sku_snapshot,
            product_name=line.name_snapshot,
            unit_of_measure=line.unit_of_measure,
            quantity_received=line.quantity_received,
            returned_qty=line.returned_qty,
            unit_cost=line.unit_cost,
            currency=line.currency,
            ledger_entry_id=line.ledger_entry_id,
            ap_summary_status=ap_status,
            ap_summary_message=ap_msg,
            grni_pool_kind=pool_kind,
            grni_credit_amount=grni_amt,
            billed_qty=billed_q,
            remaining_billable_qty=rem_q,
            pending_credit_qty=pend_q,
        )

    def _build_rev_line_read(rl: ProcGoodsReceiptReversalLine) -> GoodsReceiptReversalLineRead:
        if not can_read_ap_settlement:
            return GoodsReceiptReversalLineRead(
                id=rl.id,
                reversal_id=rl.reversal_id,
                grn_line_id=rl.grn_line_id,
                po_line_id=rl.po_line_id,
                product_id=rl.product_id,
                line_number=rl.line_number,
                sku=grn_line_by_id[rl.grn_line_id].sku_snapshot,
                product_name=grn_line_by_id[rl.grn_line_id].name_snapshot,
                quantity_returned=rl.quantity_returned,
                commercial_unit_cost=rl.commercial_unit_cost,
                currency=rl.currency,
                valuation_unit_cost=rl.valuation_unit_cost,
                valuation_currency=rl.valuation_currency,
                ledger_entry_id=rl.ledger_entry_id,
                ap_summary_status="restricted",
            )
        has_alloc_meta = rl.grni_qty_reversed is not None
        if not has_alloc_meta:
            return GoodsReceiptReversalLineRead(
                id=rl.id,
                reversal_id=rl.reversal_id,
                grn_line_id=rl.grn_line_id,
                po_line_id=rl.po_line_id,
                product_id=rl.product_id,
                line_number=rl.line_number,
                sku=grn_line_by_id[rl.grn_line_id].sku_snapshot,
                product_name=grn_line_by_id[rl.grn_line_id].name_snapshot,
                quantity_returned=rl.quantity_returned,
                commercial_unit_cost=rl.commercial_unit_cost,
                currency=rl.currency,
                valuation_unit_cost=rl.valuation_unit_cost,
                valuation_currency=rl.valuation_currency,
                ledger_entry_id=rl.ledger_entry_id,
                ap_summary_status="historical_missing_metadata",
                ap_summary_message=(
                    "Historical RTS predates GRNI allocation metadata; "
                    "allocation amounts and settlement eligibility are unavailable."
                ),
            )
        billed_ret = rl.billed_qty_returned
        settled_q = settled_by_rl.get(rl.id, Decimal("0.0000"))
        pending_q = (
            max(Decimal("0.0000"), quantize_qty(billed_ret - settled_q))
            if billed_ret is not None
            else None
        )
        return GoodsReceiptReversalLineRead(
            id=rl.id,
            reversal_id=rl.reversal_id,
            grn_line_id=rl.grn_line_id,
            po_line_id=rl.po_line_id,
            product_id=rl.product_id,
            line_number=rl.line_number,
            sku=grn_line_by_id[rl.grn_line_id].sku_snapshot,
            product_name=grn_line_by_id[rl.grn_line_id].name_snapshot,
            quantity_returned=rl.quantity_returned,
            commercial_unit_cost=rl.commercial_unit_cost,
            currency=rl.currency,
            valuation_unit_cost=rl.valuation_unit_cost,
            valuation_currency=rl.valuation_currency,
            ledger_entry_id=rl.ledger_entry_id,
            ap_summary_status="available",
            return_attribution=_as_return_attr(rl.return_attribution),
            grni_qty_reversed=rl.grni_qty_reversed,
            legacy_qty_reversed=rl.legacy_qty_reversed,
            billed_qty_returned=rl.billed_qty_returned,
            grni_debit_amount=rl.grni_debit_amount,
            billed_grni_debit_amount=rl.billed_grni_debit_amount,
            legacy_adj_debit_amount=rl.legacy_adj_debit_amount,
            settled_credit_qty=settled_q,
            pending_credit_qty=pending_q,
        )

    line_reads = [_build_line_read(line) for line in lines]
    wh_code = warehouse_labels.get(grn.warehouse_id, ("UNKNOWN", "Unknown warehouse"))[0]
    resolved_po_number = po_numbers.get(grn.purchase_order_id, "UNKNOWN")
    reversal_reads = [
        GoodsReceiptReversalRead(
            id=rev.id,
            reversal_number=rev.reversal_number,
            goods_receipt_id=rev.goods_receipt_id,
            grn_number=grn.grn_number,
            purchase_order_id=rev.purchase_order_id,
            po_number=resolved_po_number,
            warehouse_id=rev.warehouse_id,
            warehouse_code=wh_code,
            actor_membership_id=rev.actor_membership_id,
            actor_name=member_names.get(rev.actor_membership_id, "Unknown member"),
            reason=rev.reason,
            posted_at=rev.posted_at,
            created_at=rev.created_at,
            lines=[_build_rev_line_read(rl) for rl in rev_lines_by_rev.get(rev.id, [])],
        )
        for rev in reversals
    ]
    return GoodsReceiptDetailRead(
        **summary.model_dump(),
        lines=line_reads,
        reversals=reversal_reads,
    )


def _compute_po_line_effective_cost(po_line: ProcPurchaseOrderLine) -> Decimal:
    if po_line.discount_pct > Decimal("0.00"):
        return (po_line.line_total / po_line.quantity).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )
    return quantize_cost(po_line.unit_cost)


def _validate_grn_line_inputs(
    *,
    line_inputs: Sequence[GoodsReceiptLineInput],
    po_lines_by_id: dict[UUID, ProcPurchaseOrderLine],
) -> list[tuple[ProcPurchaseOrderLine, Decimal, Decimal]]:
    seen_po_line_ids: set[UUID] = set()
    validated: list[tuple[ProcPurchaseOrderLine, Decimal, Decimal]] = []
    for item in line_inputs:
        if item.po_line_id in seen_po_line_ids:
            raise unprocessable_entity("Duplicate po_line_id in goods receipt lines.")
        seen_po_line_ids.add(item.po_line_id)

        po_line = po_lines_by_id.get(item.po_line_id)
        if po_line is None:
            raise unprocessable_entity(
                f"Purchase order line '{item.po_line_id}' does not belong to this purchase order."
            )
        if po_line.product_type_snapshot == ProductType.SERVICE.value:
            raise unprocessable_entity(
                f"Service product '{po_line.sku_snapshot}' cannot be received into inventory."
            )

        req_qty = quantize_qty(item.quantity_received)
        max_recv = compute_max_receivable(po_line.quantity, po_line.over_receipt_tolerance_pct)
        if quantize_qty(po_line.received_qty + req_qty) > max_recv:
            raise ConflictError(
                f"Receipt quantity for SKU '{po_line.sku_snapshot}' exceeds over-receipt "
                f"tolerance (received {po_line.received_qty}, requested {req_qty}, "
                f"max_receivable {max_recv})."
            )
        validated.append((po_line, req_qty, _compute_po_line_effective_cost(po_line)))
    return validated


def _check_po_receivable_status(po: ProcPurchaseOrder) -> None:
    if po.status == PurchaseOrderStatus.RECEIVED.value:
        raise ConflictError("Purchase order is already fully received.")
    if po.status not in (
        PurchaseOrderStatus.APPROVED.value,
        PurchaseOrderStatus.SENT.value,
        PurchaseOrderStatus.PARTIALLY_RECEIVED.value,
    ):
        raise ConflictError(
            "Goods receipts require an approved, sent, or partially received purchase order."
        )


async def _require_visible_grn_parent_po_id(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    grn_id: UUID,
) -> UUID:
    row = (
        await session.execute(
            select(ProcGoodsReceipt.purchase_order_id).where(
                ProcGoodsReceipt.tenant_id == principal.active_organization_id,
                ProcGoodsReceipt.id == grn_id,
                ProcGoodsReceipt.deleted_at.is_(None),
                visible_po_exists_expr(ProcGoodsReceipt, principal),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Goods receipt not found.")
    return row


def _grn_filtered_conditions(
    *,
    tenant_id: UUID,
    status_filter: str | None = None,
    purchase_order_id: UUID | None = None,
    supplier_id: UUID | None = None,
    warehouse_id: UUID | None = None,
    q: str | None = None,
) -> list[ColumnElement[bool]]:
    filters: list[ColumnElement[bool]] = [
        ProcGoodsReceipt.tenant_id == tenant_id,
        ProcGoodsReceipt.deleted_at.is_(None),
    ]
    if status_filter:
        filters.append(ProcGoodsReceipt.status == status_filter)
    if purchase_order_id is not None:
        filters.append(ProcGoodsReceipt.purchase_order_id == purchase_order_id)
    if supplier_id is not None:
        filters.append(ProcGoodsReceipt.supplier_id == supplier_id)
    if warehouse_id is not None:
        filters.append(ProcGoodsReceipt.warehouse_id == warehouse_id)
    if q and q.strip():
        pattern = escape_like_pattern(q)
        filters.append(
            or_(
                ProcGoodsReceipt.grn_number.ilike(pattern, escape="\\"),
                ProcGoodsReceipt.supplier_delivery_ref.ilike(pattern, escape="\\"),
            )
        )
    return filters


async def list_goods_receipts(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    limit: int = 50,
    offset: int = 0,
    status_filter: str | None = None,
    purchase_order_id: UUID | None = None,
    supplier_id: UUID | None = None,
    warehouse_id: UUID | None = None,
    q: str | None = None,
) -> tuple[list[GoodsReceiptRead], int]:
    """List goods receipts scoped by parent PO visibility."""
    tenant_id = principal.active_organization_id
    filters = _grn_filtered_conditions(
        tenant_id=tenant_id,
        status_filter=status_filter,
        purchase_order_id=purchase_order_id,
        supplier_id=supplier_id,
        warehouse_id=warehouse_id,
        q=q,
    )
    visibility_clause = visible_po_exists_expr(ProcGoodsReceipt, principal)

    total = int(
        (
            await session.execute(
                select(func.count())
                .select_from(ProcGoodsReceipt)
                .where(*filters, visibility_clause)
            )
        ).scalar_one()
    )
    rows = list(
        (
            await session.execute(
                select(ProcGoodsReceipt)
                .where(*filters, visibility_clause)
                .order_by(ProcGoodsReceipt.created_at.desc(), ProcGoodsReceipt.id.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    po_numbers = await _load_po_numbers(
        session, tenant_id=tenant_id, po_ids=[row.purchase_order_id for row in rows]
    )
    supplier_labels = await _load_supplier_labels(
        session, tenant_id=tenant_id, supplier_ids=[row.supplier_id for row in rows]
    )
    warehouse_labels = await _load_warehouse_labels(
        session, tenant_id=tenant_id, warehouse_ids=[row.warehouse_id for row in rows]
    )
    member_names = await load_membership_display_names(
        session,
        tenant_id=tenant_id,
        membership_ids=[
            mid for row in rows for mid in (row.receiver_membership_id, row.posted_by_membership_id)
        ],
    )
    return [
        _to_grn_read(
            row,
            po_numbers=po_numbers,
            supplier_labels=supplier_labels,
            warehouse_labels=warehouse_labels,
            member_names=member_names,
        )
        for row in rows
    ], total


async def get_goods_receipt_detail(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    grn_id: UUID,
) -> GoodsReceiptDetailRead:
    """Return GRN header, lines, and immutable RTS reversals (404 if hidden PO)."""
    tenant_id = principal.active_organization_id
    grn = (
        await session.execute(
            select(ProcGoodsReceipt).where(
                ProcGoodsReceipt.tenant_id == tenant_id,
                ProcGoodsReceipt.id == grn_id,
                ProcGoodsReceipt.deleted_at.is_(None),
                visible_po_exists_expr(ProcGoodsReceipt, principal),
            )
        )
    ).scalar_one_or_none()
    if grn is None:
        raise NotFoundError("Goods receipt not found.")
    lines = list(
        (
            await session.execute(
                select(ProcGoodsReceiptLine)
                .where(
                    ProcGoodsReceiptLine.tenant_id == tenant_id,
                    ProcGoodsReceiptLine.goods_receipt_id == grn.id,
                )
                .order_by(ProcGoodsReceiptLine.line_number.asc(), ProcGoodsReceiptLine.id.asc())
            )
        )
        .scalars()
        .all()
    )
    return await _serialize_grn_detail(
        session, tenant_id=tenant_id, grn=grn, lines=lines, principal=principal
    )


async def create_goods_receipt(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: GoodsReceiptCreate,
    idempotency_key: str | None,
    request: Request | None = None,
) -> GoodsReceiptDetailRead:
    """Create a draft goods receipt note (`GRN-YYYY-NNNNNN`) against an eligible PO."""
    require_permission_code(principal, "procurement:receipts:create")
    raw_key = require_idempotency_key(idempotency_key)
    tenant_id = principal.active_organization_id

    await require_visible_po(session, principal=principal, po_id=payload.purchase_order_id)

    idempotency_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="proc.grn.create",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission_code(principal, "procurement:receipts:create")
        await require_visible_po(session, principal=principal, po_id=payload.purchase_order_id)
        return GoodsReceiptDetailRead.model_validate(replay.body)

    po = await require_visible_po(
        session,
        principal=principal,
        po_id=payload.purchase_order_id,
        for_update=True,
    )
    _check_po_receivable_status(po)

    po_lines = list(
        (
            await session.execute(
                select(ProcPurchaseOrderLine)
                .where(
                    ProcPurchaseOrderLine.tenant_id == tenant_id,
                    ProcPurchaseOrderLine.purchase_order_id == po.id,
                )
                .order_by(ProcPurchaseOrderLine.id.asc())
            )
        )
        .scalars()
        .all()
    )
    if not any(line.product_type_snapshot == ProductType.GOOD.value for line in po_lines):
        raise unprocessable_entity("Service-only purchase orders cannot have goods receipts.")

    po_lines_by_id = {line.id: line for line in po_lines}
    validated = _validate_grn_line_inputs(
        line_inputs=payload.lines,
        po_lines_by_id=po_lines_by_id,
    )

    await lock_active_warehouse_for_share(
        session, tenant_id=tenant_id, warehouse_id=po.warehouse_id
    )
    await lock_active_products_for_share(
        session,
        tenant_id=tenant_id,
        product_ids=[po_line.product_id for po_line, _, _ in validated],
        allow_inactive=True,
    )

    grn_number = await allocate_procurement_document_number(
        session,
        tenant_id=tenant_id,
        doc_type=ProcSequenceDocType.GOODS_RECEIPT,
    )
    grn = ProcGoodsReceipt(
        tenant_id=tenant_id,
        grn_number=grn_number,
        purchase_order_id=po.id,
        supplier_id=po.supplier_id,
        warehouse_id=po.warehouse_id,
        receiver_membership_id=principal.membership_id,
        status=GoodsReceiptStatus.DRAFT.value,
        supplier_delivery_ref=(
            payload.supplier_delivery_ref.strip() if payload.supplier_delivery_ref else None
        ),
        received_date=payload.received_date,
        notes=payload.notes.strip() if payload.notes else None,
        version=1,
    )
    session.add(grn)
    await session.flush()

    created_lines: list[ProcGoodsReceiptLine] = []
    for idx, (po_line, req_qty, eff_cost) in enumerate(validated, 1):
        grn_line = ProcGoodsReceiptLine(
            tenant_id=tenant_id,
            goods_receipt_id=grn.id,
            po_line_id=po_line.id,
            product_id=po_line.product_id,
            line_number=idx,
            sku_snapshot=po_line.sku_snapshot,
            name_snapshot=po_line.name_snapshot,
            unit_of_measure=po_line.unit_of_measure,
            quantity_received=req_qty,
            returned_qty=Decimal("0.0000"),
            unit_cost=eff_cost,
            currency=po.currency,
            ledger_entry_id=None,
        )
        session.add(grn_line)
        created_lines.append(grn_line)
    await session.flush()

    detail = await _serialize_grn_detail(
        session,
        tenant_id=tenant_id,
        grn=grn,
        lines=created_lines,
        principal=principal,
        po_number=po.po_number,
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.goods_receipt.created",
        resource_type="proc_goods_receipt",
        resource_id=str(grn.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "id": str(grn.id),
            "grn_number": grn.grn_number,
            "po_number": po.po_number,
            "status": grn.status,
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idempotency_id,
        response_status=status.HTTP_201_CREATED,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def update_goods_receipt(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    grn_id: UUID,
    payload: GoodsReceiptUpdate,
    request: Request | None = None,
) -> GoodsReceiptDetailRead:
    """Update a draft goods receipt note (409 once posted)."""
    require_permission_code(principal, "procurement:receipts:create")
    tenant_id = principal.active_organization_id

    po_id = await _require_visible_grn_parent_po_id(session, principal=principal, grn_id=grn_id)
    po = await require_visible_po(session, principal=principal, po_id=po_id, for_update=True)

    grn = (
        await session.execute(
            select(ProcGoodsReceipt)
            .where(
                ProcGoodsReceipt.tenant_id == tenant_id,
                ProcGoodsReceipt.id == grn_id,
                ProcGoodsReceipt.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if grn is None:
        raise NotFoundError("Goods receipt not found.")
    if grn.status != GoodsReceiptStatus.DRAFT.value:
        raise ConflictError("Posted goods receipts are immutable and cannot be edited.")
    if grn.version != payload.expected_version:
        raise ConflictError("Goods receipt was modified by another request. Reload and retry.")

    _check_po_receivable_status(po)

    updates = payload.model_dump(exclude_unset=True, exclude={"expected_version", "lines"})
    if "received_date" in updates:
        grn.received_date = updates["received_date"]
    if "supplier_delivery_ref" in updates:
        grn.supplier_delivery_ref = (
            updates["supplier_delivery_ref"].strip() or None
            if isinstance(updates["supplier_delivery_ref"], str)
            else None
        )
    if "notes" in updates:
        grn.notes = updates["notes"].strip() or None if isinstance(updates["notes"], str) else None

    if payload.lines is not None:
        po_lines = list(
            (
                await session.execute(
                    select(ProcPurchaseOrderLine)
                    .where(
                        ProcPurchaseOrderLine.tenant_id == tenant_id,
                        ProcPurchaseOrderLine.purchase_order_id == po.id,
                    )
                    .order_by(ProcPurchaseOrderLine.id.asc())
                )
            )
            .scalars()
            .all()
        )
        po_lines_by_id = {line.id: line for line in po_lines}
        validated = _validate_grn_line_inputs(
            line_inputs=payload.lines,
            po_lines_by_id=po_lines_by_id,
        )
        await lock_active_warehouse_for_share(
            session, tenant_id=tenant_id, warehouse_id=po.warehouse_id
        )
        await lock_active_products_for_share(
            session,
            tenant_id=tenant_id,
            product_ids=[po_line.product_id for po_line, _, _ in validated],
            allow_inactive=True,
        )
        await session.execute(
            delete(ProcGoodsReceiptLine).where(
                ProcGoodsReceiptLine.tenant_id == tenant_id,
                ProcGoodsReceiptLine.goods_receipt_id == grn.id,
            )
        )
        current_lines: list[ProcGoodsReceiptLine] = []
        for idx, (po_line, req_qty, eff_cost) in enumerate(validated, 1):
            grn_line = ProcGoodsReceiptLine(
                tenant_id=tenant_id,
                goods_receipt_id=grn.id,
                po_line_id=po_line.id,
                product_id=po_line.product_id,
                line_number=idx,
                sku_snapshot=po_line.sku_snapshot,
                name_snapshot=po_line.name_snapshot,
                unit_of_measure=po_line.unit_of_measure,
                quantity_received=req_qty,
                returned_qty=Decimal("0.0000"),
                unit_cost=eff_cost,
                currency=po.currency,
                ledger_entry_id=None,
            )
            session.add(grn_line)
            current_lines.append(grn_line)
    else:
        current_lines = list(
            (
                await session.execute(
                    select(ProcGoodsReceiptLine)
                    .where(
                        ProcGoodsReceiptLine.tenant_id == tenant_id,
                        ProcGoodsReceiptLine.goods_receipt_id == grn.id,
                    )
                    .order_by(ProcGoodsReceiptLine.line_number.asc(), ProcGoodsReceiptLine.id.asc())
                )
            )
            .scalars()
            .all()
        )

    grn.version += 1
    await session.flush()
    await session.refresh(grn)

    detail = await _serialize_grn_detail(
        session,
        tenant_id=tenant_id,
        grn=grn,
        lines=current_lines,
        principal=principal,
        po_number=po.po_number,
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.goods_receipt.updated",
        resource_type="proc_goods_receipt",
        resource_id=str(grn.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "id": str(grn.id),
            "grn_number": grn.grn_number,
            "changed_fields": sorted(
                list(updates.keys()) + (["lines"] if payload.lines is not None else [])
            ),
        },
    )
    return detail


async def delete_goods_receipt(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    grn_id: UUID,
    request: Request | None = None,
) -> None:
    """Soft-delete a draft goods receipt note (409 once posted)."""
    require_permission_code(principal, "procurement:receipts:create")
    tenant_id = principal.active_organization_id

    await _require_visible_grn_parent_po_id(session, principal=principal, grn_id=grn_id)
    grn = (
        await session.execute(
            select(ProcGoodsReceipt)
            .where(
                ProcGoodsReceipt.tenant_id == tenant_id,
                ProcGoodsReceipt.id == grn_id,
                ProcGoodsReceipt.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if grn is None:
        raise NotFoundError("Goods receipt not found.")
    if grn.status != GoodsReceiptStatus.DRAFT.value:
        raise ConflictError("Posted goods receipts are immutable and cannot be deleted.")

    grn.deleted_at = datetime.now(UTC)
    grn.version += 1
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.goods_receipt.deleted",
        resource_type="proc_goods_receipt",
        resource_id=str(grn.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"id": str(grn.id), "grn_number": grn.grn_number, "status": grn.status},
    )


async def post_goods_receipt(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    grn_id: UUID,
    payload: ProcurementVersionActionRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> GoodsReceiptDetailRead:
    """Post a draft GRN into 3A stock ledger & WAC, updating PO line receipts and PO version."""
    require_permission_code(principal, "procurement:receipts:post")
    tenant_id = principal.active_organization_id
    po_id = await _require_visible_grn_parent_po_id(session, principal=principal, grn_id=grn_id)
    raw_key = require_idempotency_key(idempotency_key)

    idempotency_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"proc.grn.post:{grn_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission_code(principal, "procurement:receipts:post")
        await require_visible_po(session, principal=principal, po_id=po_id)
        return GoodsReceiptDetailRead.model_validate(replay.body)

    settings_row = await _get_org_settings_for_share(session, tenant_id=tenant_id)
    inv_gl_enabled = bool(settings_row.inventory_gl_enabled) if settings_row is not None else False
    allow_negative_stock = (
        False
        if inv_gl_enabled
        else (bool(settings_row.allow_negative_stock) if settings_row is not None else False)
    )
    po = await require_visible_po(session, principal=principal, po_id=po_id, for_update=True)
    po_lines = list(
        (
            await session.execute(
                select(ProcPurchaseOrderLine)
                .where(
                    ProcPurchaseOrderLine.tenant_id == tenant_id,
                    ProcPurchaseOrderLine.purchase_order_id == po.id,
                )
                .order_by(ProcPurchaseOrderLine.id.asc())
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )

    grn = (
        await session.execute(
            select(ProcGoodsReceipt)
            .where(
                ProcGoodsReceipt.tenant_id == tenant_id,
                ProcGoodsReceipt.id == grn_id,
                ProcGoodsReceipt.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if grn is None:
        raise NotFoundError("Goods receipt not found.")
    if grn.status != GoodsReceiptStatus.DRAFT.value:
        raise ConflictError("Goods receipt has already been posted.")
    if grn.version != payload.expected_version:
        raise ConflictError("Goods receipt was modified by another request. Reload and retry.")

    _check_po_receivable_status(po)

    grn_lines = list(
        (
            await session.execute(
                select(ProcGoodsReceiptLine)
                .where(
                    ProcGoodsReceiptLine.tenant_id == tenant_id,
                    ProcGoodsReceiptLine.goods_receipt_id == grn.id,
                )
                .order_by(ProcGoodsReceiptLine.line_number.asc(), ProcGoodsReceiptLine.id.asc())
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    if not grn_lines:
        raise ConflictError("Cannot post a goods receipt without lines.")

    po_lines_by_id = {line.id: line for line in po_lines}
    for grn_line in grn_lines:
        po_line = po_lines_by_id.get(grn_line.po_line_id)
        if po_line is None or po_line.product_type_snapshot == ProductType.SERVICE.value:
            raise unprocessable_entity("Goods receipt contains invalid or non-receivable PO lines.")
        max_recv = compute_max_receivable(po_line.quantity, po_line.over_receipt_tolerance_pct)
        if quantize_qty(po_line.received_qty + grn_line.quantity_received) > max_recv:
            raise ConflictError(
                f"Receipt quantity for SKU '{po_line.sku_snapshot}' exceeds over-receipt "
                f"tolerance (received {po_line.received_qty}, requested "
                f"{grn_line.quantity_received}, max_receivable {max_recv})."
            )

    warehouse = await lock_active_warehouse_for_share(
        session, tenant_id=tenant_id, warehouse_id=grn.warehouse_id
    )
    products = await lock_active_products_for_share(
        session,
        tenant_id=tenant_id,
        product_ids=[line.product_id for line in grn_lines],
        allow_inactive=True,
    )
    # Deduplicate and lock stock balances in sorted (warehouse_id, product_id) order.
    balances = await ensure_and_lock_stock_balances(
        session,
        tenant_id=tenant_id,
        pairs=sorted({(grn.warehouse_id, line.product_id) for line in grn_lines}),
    )

    now = datetime.now(UTC)
    grn_je_id: UUID | None = None
    line_value_deltas: dict[UUID, Decimal] = {}
    line_grni_credits: dict[UUID, Decimal] = {}
    if inv_gl_enabled and settings_row is not None:
        from app.modules.inventory_gl.posting import (
            ZERO,
            compute_value_delta,
            post_grn_receipt_gl,
            require_inv_gl_preconditions,
            round2,
        )

        require_inv_gl_preconditions(
            settings_row=settings_row, posting_date=grn.received_date, currency=po.currency
        )
        # Simulate sequential per-(warehouse, product) balance updates for exact A5 value_delta.
        sim_state: dict[tuple[UUID, UUID], tuple[Decimal, Decimal | None, str | None, str]] = {
            k: (b.on_hand_qty, b.wac_unit_cost, b.cost_currency, b.wac_status)
            for k, b in balances.items()
        }
        total_inv_delta = ZERO
        total_grni_amt = ZERO
        for grn_line in grn_lines:
            po_line = po_lines_by_id[grn_line.po_line_id]
            eff_cost = _compute_po_line_effective_cost(po_line)
            key = (grn.warehouse_id, grn_line.product_id)
            old_qty, old_wac, old_curr, old_status = sim_state[key]
            if old_qty > Decimal("0.0000") and old_status != WacStatus.VALID.value:
                raise AppError(
                    f"Cannot post GRN for SKU '{po_line.sku_snapshot}' while WAC is "
                    f"'{old_status}' and inventory GL posting is active.",
                    code="incomplete_wac_blocked",
                    status_code=409,
                )
            next_wac, next_curr, next_status, _lc, _lcur = compute_next_wac_state(
                old_on_hand=old_qty,
                old_wac=old_wac,
                old_currency=old_curr,
                old_status=old_status,
                movement_type=StockMovementType.RECEIPT,
                quantity_delta=grn_line.quantity_received,
                unit_cost=eff_cost,
                currency=po.currency,
                warehouse_code=warehouse.code,
                product_sku=po_line.sku_snapshot,
            )
            new_qty = quantize_qty(old_qty + grn_line.quantity_received)
            if new_qty > Decimal("0.0000") and next_status != WacStatus.VALID.value:
                raise AppError(
                    f"GRN would leave SKU '{po_line.sku_snapshot}' with '{next_status}' WAC "
                    "while inventory GL posting is active.",
                    code="incomplete_wac_blocked",
                    status_code=409,
                )
            vd = compute_value_delta(
                qty_before=old_qty,
                wac_before=old_wac,
                qty_after=new_qty,
                wac_after=next_wac,
            )
            line_value_deltas[grn_line.id] = vd
            line_grni_amt = round2(grn_line.quantity_received * eff_cost)
            line_grni_credits[grn_line.id] = line_grni_amt
            sim_state[key] = (new_qty, next_wac, next_curr, next_status)
            total_inv_delta = round2(total_inv_delta + vd)
            total_grni_amt = round2(total_grni_amt + line_grni_amt)

        grn_je_id = await post_grn_receipt_gl(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            grn_id=grn.id,
            grn_number=grn.grn_number,
            supplier_id=grn.supplier_id,
            inv_value_delta=total_inv_delta,
            grni_amount=total_grni_amt,
            posting_date=grn.received_date,
            actor_membership_id=principal.membership_id,
            actor_user_id=principal.user_id,
            description=f"Goods receipt {grn.grn_number} ({po.po_number})",
        )

    for grn_line in grn_lines:
        po_line = po_lines_by_id[grn_line.po_line_id]
        eff_cost = _compute_po_line_effective_cost(po_line)
        grn_line.unit_cost = eff_cost
        grn_line.currency = po.currency
        grn_line.grni_credit_amount = line_grni_credits.get(grn_line.id)
        ledger = await apply_stock_movement(
            session,
            tenant_id=tenant_id,
            balance=balances[(grn.warehouse_id, grn_line.product_id)],
            warehouse=warehouse,
            product=products[grn_line.product_id],
            movement_type=StockMovementType.RECEIPT,
            quantity_delta=grn_line.quantity_received,
            allow_negative_stock=allow_negative_stock,
            unit_cost=eff_cost,
            currency=po.currency,
            reference_type=StockReferenceType.GOODS_RECEIPT,
            reference_id=grn.id,
            reference_number=grn.grn_number,
            actor_user_id=principal.user_id,
            actor_membership_id=principal.membership_id,
            occurred_at=now,
            is_post_cutover=inv_gl_enabled,
            gl_posting_date=grn.received_date if inv_gl_enabled else None,
            value_delta=line_value_deltas.get(grn_line.id),
            journal_entry_id=grn_je_id,
        )
        grn_line.ledger_entry_id = ledger.id
        po_line.received_qty = quantize_qty(po_line.received_qty + grn_line.quantity_received)

    grn.status = GoodsReceiptStatus.POSTED.value
    grn.posted_at = now
    grn.posted_by_membership_id = principal.membership_id
    grn.journal_entry_id = grn_je_id
    grn.version += 1

    good_po_lines = [
        line for line in po_lines if line.product_type_snapshot == ProductType.GOOD.value
    ]
    if good_po_lines and all(line.received_qty >= line.quantity for line in good_po_lines):
        po.status = PurchaseOrderStatus.RECEIVED.value
    else:
        po.status = PurchaseOrderStatus.PARTIALLY_RECEIVED.value
    po.version += 1

    await session.flush()
    await session.refresh(grn)
    await session.refresh(po)

    detail = await _serialize_grn_detail(
        session,
        tenant_id=tenant_id,
        grn=grn,
        lines=grn_lines,
        principal=principal,
        po_number=po.po_number,
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.goods_receipt.posted",
        resource_type="proc_goods_receipt",
        resource_id=str(grn.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "id": str(grn.id),
            "grn_number": grn.grn_number,
            "po_number": po.po_number,
            "status": grn.status,
            "currency": po.currency,
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idempotency_id,
        response_status=status.HTTP_200_OK,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def reverse_goods_receipt(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    grn_id: UUID,
    payload: GoodsReceiptReverseRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> GoodsReceiptDetailRead:
    """Create an immutable RTS-YYYY-NNNNNN reversal backing out inventory at current WAC."""
    require_permission_code(principal, "procurement:receipts:reverse")
    tenant_id = principal.active_organization_id
    po_id = await _require_visible_grn_parent_po_id(session, principal=principal, grn_id=grn_id)
    raw_key = require_idempotency_key(idempotency_key)

    idempotency_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"proc.grn.rev:{grn_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission_code(principal, "procurement:receipts:reverse")
        await require_visible_po(session, principal=principal, po_id=po_id)
        return GoodsReceiptDetailRead.model_validate(replay.body)

    settings_row = await _get_org_settings_for_share(session, tenant_id=tenant_id)
    inv_gl_enabled = bool(settings_row.inventory_gl_enabled) if settings_row is not None else False
    allow_negative_stock = (
        False
        if inv_gl_enabled
        else (bool(settings_row.allow_negative_stock) if settings_row is not None else False)
    )
    po = await require_visible_po(session, principal=principal, po_id=po_id, for_update=True)
    po_lines = list(
        (
            await session.execute(
                select(ProcPurchaseOrderLine)
                .where(
                    ProcPurchaseOrderLine.tenant_id == tenant_id,
                    ProcPurchaseOrderLine.purchase_order_id == po.id,
                )
                .order_by(ProcPurchaseOrderLine.id.asc())
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )

    grn = (
        await session.execute(
            select(ProcGoodsReceipt)
            .where(
                ProcGoodsReceipt.tenant_id == tenant_id,
                ProcGoodsReceipt.id == grn_id,
                ProcGoodsReceipt.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if grn is None:
        raise NotFoundError("Goods receipt not found.")
    if grn.status != GoodsReceiptStatus.POSTED.value:
        raise ConflictError("Only posted goods receipts can be reversed.")
    if grn.version != payload.expected_version:
        raise ConflictError("Goods receipt was modified by another request. Reload and retry.")

    grn_lines = list(
        (
            await session.execute(
                select(ProcGoodsReceiptLine)
                .where(
                    ProcGoodsReceiptLine.tenant_id == tenant_id,
                    ProcGoodsReceiptLine.goods_receipt_id == grn.id,
                )
                .order_by(ProcGoodsReceiptLine.line_number.asc(), ProcGoodsReceiptLine.id.asc())
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    grn_lines_by_id = {line.id: line for line in grn_lines}
    po_lines_by_id = {line.id: line for line in po_lines}

    seen_grn_line_ids: set[UUID] = set()
    return_requests: list[tuple[ProcGoodsReceiptLine, ProcPurchaseOrderLine, Decimal]] = []
    attr_by_line = {item.grn_line_id: item.return_attribution for item in payload.lines}
    for item in payload.lines:
        if item.grn_line_id in seen_grn_line_ids:
            raise unprocessable_entity("Duplicate grn_line_id in goods receipt reversal lines.")
        seen_grn_line_ids.add(item.grn_line_id)

        grn_line = grn_lines_by_id.get(item.grn_line_id)
        if grn_line is None:
            raise unprocessable_entity(
                f"Goods receipt line '{item.grn_line_id}' does not belong to this goods receipt."
            )
        qty_ret = quantize_qty(item.quantity_returned)
        returnable = quantize_qty(grn_line.quantity_received - grn_line.returned_qty)
        if qty_ret > returnable:
            raise ConflictError(
                f"Return quantity for SKU '{grn_line.sku_snapshot}' exceeds remaining "
                f"returnable quantity ({returnable} remaining, requested {qty_ret})."
            )
        po_line = po_lines_by_id[grn_line.po_line_id]
        if po_line.received_qty < qty_ret:
            raise ConflictError(
                f"Cannot reduce received quantity below zero for SKU '{po_line.sku_snapshot}'."
            )
        return_requests.append((grn_line, po_line, qty_ret))

    warehouse = await lock_active_warehouse_for_share(
        session, tenant_id=tenant_id, warehouse_id=grn.warehouse_id
    )
    products = await lock_active_products_for_share(
        session,
        tenant_id=tenant_id,
        product_ids=[grn_line.product_id for grn_line, _, _ in return_requests],
        allow_inactive=True,
    )
    balances = await ensure_and_lock_stock_balances(
        session,
        tenant_id=tenant_id,
        pairs=sorted(
            {(grn.warehouse_id, grn_line.product_id) for grn_line, _, _ in return_requests}
        ),
    )

    now = datetime.now(UTC)
    reversal_number = await allocate_procurement_document_number(
        session,
        tenant_id=tenant_id,
        doc_type=ProcSequenceDocType.GRN_REVERSAL,
    )
    reversal_id = uuid4()

    from app.modules.procurement.grni_allocation import RtsLineAllocation

    rts_je_id: UUID | None = None
    rts_gl_posting_date = None
    rts_value_deltas: dict[UUID, Decimal] = {}
    rts_allocations: dict[UUID, RtsLineAllocation] = {}
    if inv_gl_enabled and settings_row is not None:
        from app.modules.inventory_gl.posting import (
            ZERO,
            compute_value_delta,
            org_today,
            post_grn_rts_gl,
            require_inv_gl_preconditions,
            round2,
        )
        from app.modules.procurement.grni_allocation import (
            compute_rts_line_allocation,
            load_grni_line_pool_state,
        )

        rts_gl_posting_date = org_today(settings_row, now)
        require_inv_gl_preconditions(
            settings_row=settings_row, posting_date=rts_gl_posting_date, currency=po.currency
        )
        sim_state = {
            k: (b.on_hand_qty, b.wac_unit_cost, b.cost_currency, b.wac_status)
            for k, b in balances.items()
        }
        total_inv_cr = ZERO
        total_grni_dr = ZERO
        total_legacy_adj_dr = ZERO
        for grn_line, _po_line, qty_ret in return_requests:
            key = (grn.warehouse_id, grn_line.product_id)
            old_qty, old_wac, old_curr, old_status = sim_state[key]
            if old_status != WacStatus.VALID.value or old_wac is None:
                raise AppError(
                    f"Cannot reverse GRN line for SKU '{grn_line.sku_snapshot}' while WAC is "
                    f"'{old_status}' and inventory GL posting is active.",
                    code="incomplete_wac_blocked",
                    status_code=409,
                )
            new_qty = quantize_qty(old_qty - qty_ret)
            if new_qty < balances[key].reserved_qty:
                available = quantize_qty(old_qty - balances[key].reserved_qty)
                raise ConflictError(
                    f"Insufficient available stock for SKU '{grn_line.sku_snapshot}' in warehouse "
                    f"'{warehouse.code}': available {available}, requested {qty_ret}."
                )
            next_wac, next_curr, next_status, _lc, _lcur = compute_next_wac_state(
                old_on_hand=old_qty,
                old_wac=old_wac,
                old_currency=old_curr,
                old_status=old_status,
                movement_type=StockMovementType.RETURN_TO_SUPPLIER,
                quantity_delta=-qty_ret,
                unit_cost=None,
                currency=None,
                warehouse_code=warehouse.code,
                product_sku=grn_line.sku_snapshot,
            )
            vd = compute_value_delta(
                qty_before=old_qty,
                wac_before=old_wac,
                qty_after=new_qty,
                wac_after=next_wac,
            )
            rts_value_deltas[grn_line.id] = vd
            sim_state[key] = (new_qty, next_wac, next_curr, next_status)
            total_inv_cr = round2(total_inv_cr + (-vd))

            # Approved 3D-2a Option 1 prerequisite (B3/B4/B5):
            # unseeded -> opening_seeded (frozen seeded_amount/cost) -> already_billed.
            pool = await load_grni_line_pool_state(
                session,
                tenant_id=tenant_id,
                settings_row=settings_row,
                grn=grn,
                grn_line=grn_line,
            )
            alloc = compute_rts_line_allocation(
                pool=pool,
                quantity_returned=qty_ret,
                commercial_unit_cost=grn_line.unit_cost,
                return_attribution=attr_by_line[grn_line.id],
            )
            rts_allocations[grn_line.id] = alloc
            total_grni_dr = round2(total_grni_dr + alloc.grni_debit_amount)
            total_legacy_adj_dr = round2(total_legacy_adj_dr + alloc.legacy_adj_debit_amount)

        rts_je_id = await post_grn_rts_gl(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            reversal_id=reversal_id,
            reversal_number=reversal_number,
            supplier_id=grn.supplier_id,
            inv_credit_amount=total_inv_cr,
            grni_debit_amount=total_grni_dr,
            legacy_adj_debit_amount=total_legacy_adj_dr,
            posting_date=rts_gl_posting_date,
            actor_membership_id=principal.membership_id,
            actor_user_id=principal.user_id,
            description=f"RTS {reversal_number} against {grn.grn_number}",
        )

    # Insert append-only reversal ONCE with journal_entry_id already set (never UPDATE).
    reversal = ProcGoodsReceiptReversal(
        id=reversal_id,
        tenant_id=tenant_id,
        reversal_number=reversal_number,
        goods_receipt_id=grn.id,
        purchase_order_id=po.id,
        warehouse_id=grn.warehouse_id,
        actor_membership_id=principal.membership_id,
        reason=payload.reason,
        posted_at=now,
        created_at=now,
        created_by=principal.user_id,
        journal_entry_id=rts_je_id,
    )
    session.add(reversal)
    await session.flush()

    for idx, (grn_line, po_line, qty_ret) in enumerate(return_requests, 1):
        ledger = await apply_stock_movement(
            session,
            tenant_id=tenant_id,
            balance=balances[(grn.warehouse_id, grn_line.product_id)],
            warehouse=warehouse,
            product=products[grn_line.product_id],
            movement_type=StockMovementType.RETURN_TO_SUPPLIER,
            quantity_delta=-qty_ret,
            allow_negative_stock=allow_negative_stock,
            unit_cost=None,
            currency=None,
            reference_type=StockReferenceType.GRN_REVERSAL,
            reference_id=reversal.id,
            reference_number=reversal.reversal_number,
            reason=payload.reason,
            actor_user_id=principal.user_id,
            actor_membership_id=principal.membership_id,
            occurred_at=now,
            is_post_cutover=inv_gl_enabled,
            gl_posting_date=rts_gl_posting_date,
            value_delta=rts_value_deltas.get(grn_line.id),
            journal_entry_id=rts_je_id,
        )
        line_alloc = rts_allocations.get(grn_line.id)
        rev_line = ProcGoodsReceiptReversalLine(
            tenant_id=tenant_id,
            reversal_id=reversal.id,
            grn_line_id=grn_line.id,
            po_line_id=po_line.id,
            product_id=grn_line.product_id,
            line_number=idx,
            quantity_returned=qty_ret,
            commercial_unit_cost=grn_line.unit_cost,
            currency=grn_line.currency,
            valuation_unit_cost=ledger.unit_cost,
            valuation_currency=ledger.currency,
            ledger_entry_id=ledger.id,
            return_attribution=line_alloc.return_attribution if line_alloc is not None else None,
            grni_qty_reversed=line_alloc.grni_qty_reversed if line_alloc is not None else None,
            legacy_qty_reversed=line_alloc.legacy_qty_reversed if line_alloc is not None else None,
            billed_qty_returned=line_alloc.billed_qty_returned if line_alloc is not None else None,
            grni_debit_amount=line_alloc.grni_debit_amount if line_alloc is not None else None,
            billed_grni_debit_amount=(
                line_alloc.billed_grni_debit_amount if line_alloc is not None else None
            ),
            legacy_adj_debit_amount=(
                line_alloc.legacy_adj_debit_amount if line_alloc is not None else None
            ),
        )
        session.add(rev_line)
        grn_line.returned_qty = quantize_qty(grn_line.returned_qty + qty_ret)
        po_line.received_qty = quantize_qty(po_line.received_qty - qty_ret)

    grn.version += 1
    if po.status != PurchaseOrderStatus.CLOSED.value:
        good_po_lines = [
            line for line in po_lines if line.product_type_snapshot == ProductType.GOOD.value
        ]
        if good_po_lines and all(line.received_qty >= line.quantity for line in good_po_lines):
            po.status = PurchaseOrderStatus.RECEIVED.value
        elif any(line.received_qty > Decimal("0.0000") for line in good_po_lines):
            po.status = PurchaseOrderStatus.PARTIALLY_RECEIVED.value
        elif po.sent_at is not None:
            po.status = PurchaseOrderStatus.SENT.value
        else:
            po.status = PurchaseOrderStatus.APPROVED.value
    po.version += 1

    await session.flush()
    await session.refresh(grn)
    await session.refresh(po)

    detail = await _serialize_grn_detail(
        session,
        tenant_id=tenant_id,
        grn=grn,
        lines=grn_lines,
        principal=principal,
        po_number=po.po_number,
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.goods_receipt.reversed",
        resource_type="proc_goods_receipt",
        resource_id=str(grn.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "id": str(grn.id),
            "grn_number": grn.grn_number,
            "reversal_number": reversal.reversal_number,
            "po_number": po.po_number,
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idempotency_id,
        response_status=status.HTTP_200_OK,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def export_goods_receipts_csv(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    status_filter: str | None = None,
    purchase_order_id: UUID | None = None,
    supplier_id: UUID | None = None,
    warehouse_id: UUID | None = None,
    q: str | None = None,
    request: Request | None = None,
) -> str:
    """Export visible goods receipts as formula-neutralized CSV (5,000-row cap, Redis limit)."""
    require_permission_code(principal, "procurement:receipts:export")
    tenant_id = principal.active_organization_id
    await _enforce_redis_window_limit(
        key=f"ratelimit:proc_receipts_export:{tenant_id}:{principal.user_id}",
        max_attempts=10,
        window_sec=300,
        message="Too many goods receipt export requests. Please try again later.",
    )
    filters = _grn_filtered_conditions(
        tenant_id=tenant_id,
        status_filter=status_filter,
        purchase_order_id=purchase_order_id,
        supplier_id=supplier_id,
        warehouse_id=warehouse_id,
        q=q,
    )
    visibility_clause = visible_po_exists_expr(ProcGoodsReceipt, principal)
    rows = list(
        (
            await session.execute(
                select(ProcGoodsReceipt)
                .where(*filters, visibility_clause)
                .order_by(ProcGoodsReceipt.created_at.desc(), ProcGoodsReceipt.id.desc())
                .limit(EXPORT_MAX_ROWS + 1)
            )
        )
        .scalars()
        .all()
    )
    if len(rows) > EXPORT_MAX_ROWS:
        raise BadRequestError(f"Export exceeds the {EXPORT_MAX_ROWS}-row limit. Narrow filters.")

    po_numbers = await _load_po_numbers(
        session, tenant_id=tenant_id, po_ids=[row.purchase_order_id for row in rows]
    )
    supplier_labels = await _load_supplier_labels(
        session, tenant_id=tenant_id, supplier_ids=[row.supplier_id for row in rows]
    )
    warehouse_labels = await _load_warehouse_labels(
        session, tenant_id=tenant_id, warehouse_ids=[row.warehouse_id for row in rows]
    )

    csv_text = render_csv_rows(
        [
            "grn_number",
            "status",
            "po_number",
            "supplier_code",
            "supplier_name",
            "warehouse_code",
            "received_date",
            "supplier_delivery_ref",
            "posted_at",
        ],
        [
            [
                row.grn_number,
                row.status,
                po_numbers.get(row.purchase_order_id, ""),
                supplier_labels.get(row.supplier_id, ("", ""))[0],
                supplier_labels.get(row.supplier_id, ("", ""))[1],
                warehouse_labels.get(row.warehouse_id, ("", ""))[0],
                row.received_date.isoformat(),
                row.supplier_delivery_ref or "",
                row.posted_at.isoformat() if row.posted_at else "",
            ]
            for row in rows
        ],
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.goods_receipt.exported",
        resource_type="proc_goods_receipt",
        resource_id=str(tenant_id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"exported_count": len(rows)},
    )
    return csv_text
