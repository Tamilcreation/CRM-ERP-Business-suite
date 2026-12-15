"""Service layer for Sub-Phase 3B Purchase Orders."""

from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from app.core.exceptions import (
    AppError,
    BadRequestError,
    ConflictError,
)
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.authentication.rate_limit import _enforce_redis_window_limit
from app.modules.crm.common import (
    EXPORT_MAX_ROWS,
    escape_like_pattern,
    render_csv_rows,
)
from app.modules.inventory.models import InvWarehouse
from app.modules.procurement.common import (
    apply_po_visibility_filter,
    check_po_action_visibility,
    check_pr_action_visibility,
    compute_document_totals,
    compute_line_amounts,
    get_procurement_org_policy,
    load_membership_display_names,
    lock_active_products_for_share,
    lock_active_suppliers_for_share,
    lock_active_warehouse_for_share,
    require_idempotency_key,
    require_permission_code,
    require_visible_po,
    require_visible_pr,
)
from app.modules.procurement.models import (
    GoodsReceiptStatus,
    ProcGoodsReceipt,
    ProcPurchaseOrder,
    ProcPurchaseOrderLine,
    ProcRequisitionLine,
    ProcSequenceDocType,
    ProcSupplier,
    PurchaseOrderStatus,
    RequisitionStatus,
)
from app.modules.procurement.numbering import allocate_procurement_document_number
from app.modules.procurement.schemas import (
    ProcurementVersionActionRequest,
    PurchaseOrderCreate,
    PurchaseOrderDetailRead,
    PurchaseOrderLineRead,
    PurchaseOrderRead,
    PurchaseOrderReasonActionRequest,
    PurchaseOrderUpdate,
    PurchaseRequisitionConvertRequest,
)
from app.modules.sales.models import ProductType
from fastapi import Request, status
from sqlalchemy import ColumnElement, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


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


def _to_po_read(
    po: ProcPurchaseOrder,
    *,
    supplier_labels: dict[UUID, tuple[str, str]],
    warehouse_labels: dict[UUID, tuple[str, str]],
    member_names: dict[UUID, str],
) -> PurchaseOrderRead:
    sup_code, sup_name = supplier_labels.get(po.supplier_id, ("UNKNOWN", "Unknown supplier"))
    wh_code, wh_name = warehouse_labels.get(po.warehouse_id, ("UNKNOWN", "Unknown warehouse"))
    return PurchaseOrderRead(
        id=po.id,
        po_number=po.po_number,
        supplier_id=po.supplier_id,
        supplier_code=sup_code,
        supplier_name=sup_name,
        requisition_id=po.requisition_id,
        warehouse_id=po.warehouse_id,
        warehouse_code=wh_code,
        warehouse_name=wh_name,
        creator_membership_id=po.creator_membership_id,
        creator_name=member_names.get(po.creator_membership_id, "Unknown member"),
        status=po.status,
        currency=po.currency,
        payment_terms_days=po.payment_terms_days,
        expected_delivery_date=po.expected_delivery_date,
        subtotal_amount=po.subtotal_amount,
        discount_total=po.discount_total,
        grand_total=po.grand_total,
        approved_at=po.approved_at,
        approved_by_membership_id=po.approved_by_membership_id,
        approver_name=(
            member_names.get(po.approved_by_membership_id)
            if po.approved_by_membership_id is not None
            else None
        ),
        sent_at=po.sent_at,
        closed_at=po.closed_at,
        closed_reason=po.closed_reason,
        cancelled_at=po.cancelled_at,
        cancellation_reason=po.cancellation_reason,
        notes=po.notes,
        version=po.version,
        created_at=po.created_at,
        updated_at=po.updated_at,
    )


async def _serialize_po_detail(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    po: ProcPurchaseOrder,
    lines: Sequence[ProcPurchaseOrderLine],
) -> PurchaseOrderDetailRead:
    supplier_labels = await _load_supplier_labels(
        session, tenant_id=tenant_id, supplier_ids=[po.supplier_id]
    )
    warehouse_labels = await _load_warehouse_labels(
        session, tenant_id=tenant_id, warehouse_ids=[po.warehouse_id]
    )
    member_names = await load_membership_display_names(
        session,
        tenant_id=tenant_id,
        membership_ids=[po.creator_membership_id, po.approved_by_membership_id],
    )
    summary = _to_po_read(
        po,
        supplier_labels=supplier_labels,
        warehouse_labels=warehouse_labels,
        member_names=member_names,
    )
    line_reads = [
        PurchaseOrderLineRead(
            id=line.id,
            purchase_order_id=line.purchase_order_id,
            requisition_line_id=line.requisition_line_id,
            product_id=line.product_id,
            line_number=line.line_number,
            sku=line.sku_snapshot,
            product_name=line.name_snapshot,
            product_type=line.product_type_snapshot,
            unit_of_measure=line.unit_of_measure,
            quantity=line.quantity,
            received_qty=line.received_qty,
            over_receipt_tolerance_pct=line.over_receipt_tolerance_pct,
            unit_cost=line.unit_cost,
            discount_pct=line.discount_pct,
            line_total=line.line_total,
            currency=line.currency,
        )
        for line in lines
    ]
    return PurchaseOrderDetailRead(**summary.model_dump(), lines=line_reads)


def _po_filtered_conditions(
    *,
    tenant_id: UUID,
    status_filter: str | None = None,
    supplier_id: UUID | None = None,
    warehouse_id: UUID | None = None,
    q: str | None = None,
) -> list[ColumnElement[bool]]:
    filters: list[ColumnElement[bool]] = [
        ProcPurchaseOrder.tenant_id == tenant_id,
        ProcPurchaseOrder.deleted_at.is_(None),
    ]
    if status_filter:
        filters.append(ProcPurchaseOrder.status == status_filter)
    if supplier_id is not None:
        filters.append(ProcPurchaseOrder.supplier_id == supplier_id)
    if warehouse_id is not None:
        filters.append(ProcPurchaseOrder.warehouse_id == warehouse_id)
    if q and q.strip():
        pattern = escape_like_pattern(q)
        filters.append(
            or_(
                ProcPurchaseOrder.po_number.ilike(pattern, escape="\\"),
                ProcPurchaseOrder.notes.ilike(pattern, escape="\\"),
            )
        )
    return filters


async def list_purchase_orders(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    limit: int = 50,
    offset: int = 0,
    status_filter: str | None = None,
    supplier_id: UUID | None = None,
    warehouse_id: UUID | None = None,
    q: str | None = None,
) -> tuple[list[PurchaseOrderRead], int]:
    """List tenant purchase orders filtered by caller visibility."""
    tenant_id = principal.active_organization_id
    filters = _po_filtered_conditions(
        tenant_id=tenant_id,
        status_filter=status_filter,
        supplier_id=supplier_id,
        warehouse_id=warehouse_id,
        q=q,
    )
    base_stmt = apply_po_visibility_filter(select(ProcPurchaseOrder).where(*filters), principal)
    count_stmt = apply_po_visibility_filter(
        select(func.count()).select_from(ProcPurchaseOrder).where(*filters),
        principal,
    )
    total = int((await session.execute(count_stmt)).scalar_one())
    rows = list(
        (
            await session.execute(
                base_stmt.order_by(ProcPurchaseOrder.created_at.desc(), ProcPurchaseOrder.id.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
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
            mid
            for row in rows
            for mid in (row.creator_membership_id, row.approved_by_membership_id)
        ],
    )
    return [
        _to_po_read(
            row,
            supplier_labels=supplier_labels,
            warehouse_labels=warehouse_labels,
            member_names=member_names,
        )
        for row in rows
    ], total


async def get_purchase_order_detail(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    po_id: UUID,
) -> PurchaseOrderDetailRead:
    """Return purchase order header with lines (404 if hidden or missing)."""
    tenant_id = principal.active_organization_id
    po = await require_visible_po(session, principal=principal, po_id=po_id)
    lines = list(
        (
            await session.execute(
                select(ProcPurchaseOrderLine)
                .where(
                    ProcPurchaseOrderLine.tenant_id == tenant_id,
                    ProcPurchaseOrderLine.purchase_order_id == po.id,
                )
                .order_by(ProcPurchaseOrderLine.line_number.asc(), ProcPurchaseOrderLine.id.asc())
            )
        )
        .scalars()
        .all()
    )
    return await _serialize_po_detail(session, tenant_id=tenant_id, po=po, lines=lines)


async def create_purchase_order(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: PurchaseOrderCreate,
    idempotency_key: str | None,
    request: Request | None = None,
) -> PurchaseOrderDetailRead:
    """Create a draft purchase order (`PO-YYYY-NNNNNN`)."""
    require_permission_code(principal, "procurement:orders:create")
    raw_key = require_idempotency_key(idempotency_key)
    tenant_id = principal.active_organization_id

    idempotency_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="proc.po.create",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission_code(principal, "procurement:orders:create")
        return PurchaseOrderDetailRead.model_validate(replay.body)

    _, default_tolerance_pct, default_currency = await get_procurement_org_policy(
        session,
        tenant_id=tenant_id,
        for_share=True,
    )
    suppliers = await lock_active_suppliers_for_share(
        session,
        tenant_id=tenant_id,
        supplier_ids=[payload.supplier_id],
    )
    supplier = suppliers[payload.supplier_id]
    await lock_active_warehouse_for_share(
        session,
        tenant_id=tenant_id,
        warehouse_id=payload.warehouse_id,
    )
    products = await lock_active_products_for_share(
        session,
        tenant_id=tenant_id,
        product_ids=[line.product_id for line in payload.lines],
    )

    currency = payload.currency or supplier.currency or default_currency
    payment_terms_days = (
        payload.payment_terms_days
        if payload.payment_terms_days is not None
        else supplier.payment_terms_days
    )
    computed_lines = [
        compute_line_amounts(
            quantity=line.quantity,
            unit_cost=line.unit_cost,
            discount_pct=line.discount_pct,
        )
        for line in payload.lines
    ]
    totals = compute_document_totals(computed_lines)

    po_number = await allocate_procurement_document_number(
        session,
        tenant_id=tenant_id,
        doc_type=ProcSequenceDocType.PURCHASE_ORDER,
    )
    po = ProcPurchaseOrder(
        tenant_id=tenant_id,
        po_number=po_number,
        supplier_id=supplier.id,
        requisition_id=None,
        warehouse_id=payload.warehouse_id,
        creator_membership_id=principal.membership_id,
        status=PurchaseOrderStatus.DRAFT.value,
        currency=currency,
        payment_terms_days=payment_terms_days,
        expected_delivery_date=payload.expected_delivery_date,
        subtotal_amount=totals.subtotal_amount,
        discount_total=totals.discount_total,
        grand_total=totals.grand_total,
        notes=payload.notes.strip() if payload.notes else None,
        version=1,
    )
    session.add(po)
    await session.flush()

    created_lines: list[ProcPurchaseOrderLine] = []
    for idx, (line_input, amounts) in enumerate(zip(payload.lines, computed_lines, strict=True), 1):
        product = products[line_input.product_id]
        tol = (
            Decimal("0.00")
            if product.product_type == ProductType.SERVICE.value
            else (
                line_input.over_receipt_tolerance_pct
                if line_input.over_receipt_tolerance_pct is not None
                else default_tolerance_pct
            )
        )
        po_line = ProcPurchaseOrderLine(
            tenant_id=tenant_id,
            purchase_order_id=po.id,
            requisition_line_id=None,
            product_id=product.id,
            line_number=idx,
            sku_snapshot=product.sku,
            name_snapshot=product.name,
            product_type_snapshot=product.product_type,
            unit_of_measure=product.unit_of_measure,
            quantity=line_input.quantity,
            received_qty=Decimal("0.0000"),
            over_receipt_tolerance_pct=tol,
            unit_cost=line_input.unit_cost,
            discount_pct=line_input.discount_pct,
            line_total=amounts.line_total,
            currency=currency,
        )
        session.add(po_line)
        created_lines.append(po_line)
    await session.flush()

    detail = await _serialize_po_detail(session, tenant_id=tenant_id, po=po, lines=created_lines)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.purchase_order.created",
        resource_type="proc_purchase_order",
        resource_id=str(po.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "id": str(po.id),
            "po_number": po.po_number,
            "currency": po.currency,
            "grand_total": str(po.grand_total),
            "status": po.status,
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idempotency_id,
        response_status=status.HTTP_201_CREATED,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def convert_requisition_to_po(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    pr_id: UUID,
    payload: PurchaseRequisitionConvertRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> PurchaseOrderDetailRead:
    """Convert an approved purchase requisition into a draft PO under dual permissions & locks."""
    require_permission_code(principal, "procurement:requisitions:convert")
    require_permission_code(principal, "procurement:orders:create")
    tenant_id = principal.active_organization_id

    pre_pr = await require_visible_pr(session, principal=principal, pr_id=pr_id)
    check_pr_action_visibility(pre_pr, principal, action_perm="procurement:requisitions:convert")
    raw_key = require_idempotency_key(idempotency_key)

    idempotency_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"proc.pr.convert:{pr_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission_code(principal, "procurement:requisitions:convert")
        require_permission_code(principal, "procurement:orders:create")
        recheck_pr = await require_visible_pr(session, principal=principal, pr_id=pr_id)
        check_pr_action_visibility(
            recheck_pr, principal, action_perm="procurement:requisitions:convert"
        )
        return PurchaseOrderDetailRead.model_validate(replay.body)

    _, default_tolerance_pct, _ = await get_procurement_org_policy(
        session,
        tenant_id=tenant_id,
        for_share=True,
    )
    suppliers = await lock_active_suppliers_for_share(
        session,
        tenant_id=tenant_id,
        supplier_ids=[payload.supplier_id],
    )
    supplier = suppliers[payload.supplier_id]

    pr = await require_visible_pr(session, principal=principal, pr_id=pr_id, for_update=True)
    check_pr_action_visibility(pr, principal, action_perm="procurement:requisitions:convert")
    if pr.status != RequisitionStatus.APPROVED.value:
        raise ConflictError("Only approved purchase requisitions can be converted.")
    if pr.version != payload.expected_version:
        raise ConflictError(
            "Purchase requisition was modified by another request. Reload and retry."
        )

    existing_po = (
        await session.execute(
            select(ProcPurchaseOrder.id).where(
                ProcPurchaseOrder.tenant_id == tenant_id,
                ProcPurchaseOrder.requisition_id == pr.id,
                ProcPurchaseOrder.status != PurchaseOrderStatus.CANCELLED.value,
                ProcPurchaseOrder.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if existing_po is not None:
        raise ConflictError("Purchase requisition has already been converted to a purchase order.")

    pr_lines = list(
        (
            await session.execute(
                select(ProcRequisitionLine)
                .where(
                    ProcRequisitionLine.tenant_id == tenant_id,
                    ProcRequisitionLine.requisition_id == pr.id,
                )
                .order_by(ProcRequisitionLine.line_number.asc(), ProcRequisitionLine.id.asc())
            )
        )
        .scalars()
        .all()
    )
    if not pr_lines:
        raise ConflictError("Cannot convert a purchase requisition without lines.")

    target_wh_id = payload.warehouse_id or pr.warehouse_id
    if target_wh_id is None:
        raise BadRequestError("Warehouse is required when converting a requisition.")

    await lock_active_warehouse_for_share(
        session,
        tenant_id=tenant_id,
        warehouse_id=target_wh_id,
    )
    products = await lock_active_products_for_share(
        session,
        tenant_id=tenant_id,
        product_ids=[line.product_id for line in pr_lines],
    )

    computed_lines = [
        compute_line_amounts(
            quantity=pr_line.quantity,
            unit_cost=pr_line.estimated_unit_cost,
            discount_pct=Decimal("0.00"),
        )
        for pr_line in pr_lines
    ]
    totals = compute_document_totals(computed_lines)

    pr.status = RequisitionStatus.CONVERTED.value
    pr.converted_at = datetime.now(UTC)
    pr.version += 1

    po_number = await allocate_procurement_document_number(
        session,
        tenant_id=tenant_id,
        doc_type=ProcSequenceDocType.PURCHASE_ORDER,
    )
    po = ProcPurchaseOrder(
        tenant_id=tenant_id,
        po_number=po_number,
        supplier_id=supplier.id,
        requisition_id=pr.id,
        warehouse_id=target_wh_id,
        creator_membership_id=principal.membership_id,
        status=PurchaseOrderStatus.DRAFT.value,
        currency=pr.currency,
        payment_terms_days=supplier.payment_terms_days,
        expected_delivery_date=payload.expected_delivery_date or pr.needed_by_date,
        subtotal_amount=totals.subtotal_amount,
        discount_total=totals.discount_total,
        grand_total=totals.grand_total,
        notes=payload.notes.strip() if payload.notes else None,
        version=1,
    )
    session.add(po)
    await session.flush()

    created_lines: list[ProcPurchaseOrderLine] = []
    for idx, (pr_line, amounts) in enumerate(zip(pr_lines, computed_lines, strict=True), 1):
        product = products[pr_line.product_id]
        tol = (
            Decimal("0.00")
            if product.product_type == ProductType.SERVICE.value
            else default_tolerance_pct
        )
        po_line = ProcPurchaseOrderLine(
            tenant_id=tenant_id,
            purchase_order_id=po.id,
            requisition_line_id=pr_line.id,
            product_id=product.id,
            line_number=idx,
            sku_snapshot=product.sku,
            name_snapshot=product.name,
            product_type_snapshot=product.product_type,
            unit_of_measure=product.unit_of_measure,
            quantity=pr_line.quantity,
            received_qty=Decimal("0.0000"),
            over_receipt_tolerance_pct=tol,
            unit_cost=pr_line.estimated_unit_cost,
            discount_pct=Decimal("0.00"),
            line_total=amounts.line_total,
            currency=po.currency,
        )
        session.add(po_line)
        created_lines.append(po_line)
    await session.flush()
    await session.refresh(pr)

    detail = await _serialize_po_detail(session, tenant_id=tenant_id, po=po, lines=created_lines)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.requisition.converted_to_po",
        resource_type="proc_requisition",
        resource_id=str(pr.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "id": str(pr.id),
            "pr_number": pr.pr_number,
            "po_id": str(po.id),
            "po_number": po.po_number,
            "status": pr.status,
        },
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.purchase_order.created",
        resource_type="proc_purchase_order",
        resource_id=str(po.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "id": str(po.id),
            "po_number": po.po_number,
            "currency": po.currency,
            "grand_total": str(po.grand_total),
            "status": po.status,
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idempotency_id,
        response_status=status.HTTP_201_CREATED,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def update_purchase_order(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    po_id: UUID,
    payload: PurchaseOrderUpdate,
    request: Request | None = None,
) -> PurchaseOrderDetailRead:
    """Update a draft purchase order with optimistic version check."""
    require_permission_code(principal, "procurement:orders:update")
    tenant_id = principal.active_organization_id

    pre_po = await require_visible_po(session, principal=principal, po_id=po_id)
    check_po_action_visibility(pre_po, principal, action_perm="procurement:orders:update")

    default_tolerance_pct = Decimal("0.00")
    if payload.lines is not None:
        _, default_tolerance_pct, _ = await get_procurement_org_policy(
            session,
            tenant_id=tenant_id,
            for_share=True,
        )

    updates = payload.model_dump(exclude_unset=True, exclude={"expected_version", "lines"})
    if "supplier_id" in updates:
        await lock_active_suppliers_for_share(
            session,
            tenant_id=tenant_id,
            supplier_ids=[updates["supplier_id"]],
        )

    po = await require_visible_po(session, principal=principal, po_id=po_id, for_update=True)
    check_po_action_visibility(po, principal, action_perm="procurement:orders:update")
    if po.status != PurchaseOrderStatus.DRAFT.value:
        raise ConflictError("Only draft purchase orders can be edited.")
    if po.version != payload.expected_version:
        raise ConflictError("Purchase order was modified by another request. Reload and retry.")

    if "warehouse_id" in updates:
        await lock_active_warehouse_for_share(
            session,
            tenant_id=tenant_id,
            warehouse_id=updates["warehouse_id"],
        )
    products = (
        await lock_active_products_for_share(
            session,
            tenant_id=tenant_id,
            product_ids=[line.product_id for line in payload.lines],
        )
        if payload.lines is not None
        else {}
    )

    if "supplier_id" in updates:
        po.supplier_id = updates["supplier_id"]
    if "warehouse_id" in updates:
        po.warehouse_id = updates["warehouse_id"]
    if "currency" in updates:
        po.currency = updates["currency"]
    if "payment_terms_days" in updates:
        po.payment_terms_days = updates["payment_terms_days"]
    if "expected_delivery_date" in updates:
        po.expected_delivery_date = updates["expected_delivery_date"]
    if "notes" in updates:
        po.notes = updates["notes"].strip() or None if isinstance(updates["notes"], str) else None

    if payload.lines is not None:
        await session.execute(
            delete(ProcPurchaseOrderLine).where(
                ProcPurchaseOrderLine.tenant_id == tenant_id,
                ProcPurchaseOrderLine.purchase_order_id == po.id,
            )
        )
        computed_lines = [
            compute_line_amounts(
                quantity=line.quantity,
                unit_cost=line.unit_cost,
                discount_pct=line.discount_pct,
            )
            for line in payload.lines
        ]
        totals = compute_document_totals(computed_lines)
        po.subtotal_amount = totals.subtotal_amount
        po.discount_total = totals.discount_total
        po.grand_total = totals.grand_total

        current_lines: list[ProcPurchaseOrderLine] = []
        for idx, (line_input, amounts) in enumerate(
            zip(payload.lines, computed_lines, strict=True), 1
        ):
            product = products[line_input.product_id]
            tol = (
                Decimal("0.00")
                if product.product_type == ProductType.SERVICE.value
                else (
                    line_input.over_receipt_tolerance_pct
                    if line_input.over_receipt_tolerance_pct is not None
                    else default_tolerance_pct
                )
            )
            po_line = ProcPurchaseOrderLine(
                tenant_id=tenant_id,
                purchase_order_id=po.id,
                requisition_line_id=None,
                product_id=product.id,
                line_number=idx,
                sku_snapshot=product.sku,
                name_snapshot=product.name,
                product_type_snapshot=product.product_type,
                unit_of_measure=product.unit_of_measure,
                quantity=line_input.quantity,
                received_qty=Decimal("0.0000"),
                over_receipt_tolerance_pct=tol,
                unit_cost=line_input.unit_cost,
                discount_pct=line_input.discount_pct,
                line_total=amounts.line_total,
                currency=po.currency,
            )
            session.add(po_line)
            current_lines.append(po_line)
    else:
        current_lines = list(
            (
                await session.execute(
                    select(ProcPurchaseOrderLine)
                    .where(
                        ProcPurchaseOrderLine.tenant_id == tenant_id,
                        ProcPurchaseOrderLine.purchase_order_id == po.id,
                    )
                    .order_by(
                        ProcPurchaseOrderLine.line_number.asc(), ProcPurchaseOrderLine.id.asc()
                    )
                )
            )
            .scalars()
            .all()
        )
        if "currency" in updates:
            for existing_line in current_lines:
                existing_line.currency = po.currency

    po.version += 1
    await session.flush()
    await session.refresh(po)

    detail = await _serialize_po_detail(session, tenant_id=tenant_id, po=po, lines=current_lines)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.purchase_order.updated",
        resource_type="proc_purchase_order",
        resource_id=str(po.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "id": str(po.id),
            "po_number": po.po_number,
            "changed_fields": sorted(
                list(updates.keys()) + (["lines"] if payload.lines is not None else [])
            ),
            "currency": po.currency,
            "grand_total": str(po.grand_total),
        },
    )
    return detail


async def delete_purchase_order(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    po_id: UUID,
    request: Request | None = None,
) -> None:
    """Soft-delete a draft or cancelled purchase order with zero goods receipts."""
    require_permission_code(principal, "procurement:orders:update")
    tenant_id = principal.active_organization_id

    await require_visible_po(session, principal=principal, po_id=po_id)
    po = await require_visible_po(session, principal=principal, po_id=po_id, for_update=True)
    if po.status not in (
        PurchaseOrderStatus.DRAFT.value,
        PurchaseOrderStatus.CANCELLED.value,
    ):
        raise ConflictError("Only draft or cancelled purchase orders can be deleted.")

    grn_count = int(
        (
            await session.execute(
                select(func.count())
                .select_from(ProcGoodsReceipt)
                .where(
                    ProcGoodsReceipt.tenant_id == tenant_id,
                    ProcGoodsReceipt.purchase_order_id == po.id,
                    ProcGoodsReceipt.deleted_at.is_(None),
                )
            )
        ).scalar_one()
    )
    if grn_count > 0:
        raise ConflictError("Cannot delete a purchase order that has goods receipts.")

    po.deleted_at = datetime.now(UTC)
    po.version += 1
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.purchase_order.deleted",
        resource_type="proc_purchase_order",
        resource_id=str(po.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"id": str(po.id), "po_number": po.po_number, "status": po.status},
    )


async def approve_purchase_order(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    po_id: UUID,
    payload: ProcurementVersionActionRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> PurchaseOrderDetailRead:
    """Approve a draft purchase order while enforcing Segregation of Duties (SoD)."""
    require_permission_code(principal, "procurement:orders:approve")
    tenant_id = principal.active_organization_id

    pre_po = await require_visible_po(session, principal=principal, po_id=po_id)
    check_po_action_visibility(pre_po, principal, action_perm="procurement:orders:approve")
    raw_key = require_idempotency_key(idempotency_key)

    idempotency_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"proc.po.approve:{po_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        recheck_po = await require_visible_po(session, principal=principal, po_id=po_id)
        check_po_action_visibility(recheck_po, principal, action_perm="procurement:orders:approve")
        allow_self, _, _ = await get_procurement_org_policy(
            session, tenant_id=tenant_id, for_share=False
        )
        if not allow_self and recheck_po.creator_membership_id == principal.membership_id:
            raise AppError(
                "Creator cannot approve their own purchase order.",
                code="segregation_of_duties_violation",
                status_code=status.HTTP_403_FORBIDDEN,
            )
        return PurchaseOrderDetailRead.model_validate(replay.body)

    allow_self, _, _ = await get_procurement_org_policy(
        session,
        tenant_id=tenant_id,
        for_share=True,
    )
    po = await require_visible_po(session, principal=principal, po_id=po_id, for_update=True)
    check_po_action_visibility(po, principal, action_perm="procurement:orders:approve")

    await lock_active_suppliers_for_share(
        session,
        tenant_id=tenant_id,
        supplier_ids=[po.supplier_id],
    )
    await lock_active_warehouse_for_share(
        session,
        tenant_id=tenant_id,
        warehouse_id=po.warehouse_id,
    )
    lines = list(
        (
            await session.execute(
                select(ProcPurchaseOrderLine)
                .where(
                    ProcPurchaseOrderLine.tenant_id == tenant_id,
                    ProcPurchaseOrderLine.purchase_order_id == po.id,
                )
                .order_by(ProcPurchaseOrderLine.line_number.asc(), ProcPurchaseOrderLine.id.asc())
            )
        )
        .scalars()
        .all()
    )
    if not lines:
        raise ConflictError("Cannot approve a purchase order without line items.")
    await lock_active_products_for_share(
        session,
        tenant_id=tenant_id,
        product_ids=[line.product_id for line in lines],
    )

    if not allow_self and po.creator_membership_id == principal.membership_id:
        raise AppError(
            "Creator cannot approve their own purchase order.",
            code="segregation_of_duties_violation",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    if po.status != PurchaseOrderStatus.DRAFT.value:
        raise ConflictError("Only draft purchase orders can be approved.")
    if po.version != payload.expected_version:
        raise ConflictError("Purchase order was modified by another request. Reload and retry.")

    po.status = PurchaseOrderStatus.APPROVED.value
    po.approved_at = datetime.now(UTC)
    po.approved_by_membership_id = principal.membership_id
    po.version += 1
    await session.flush()
    await session.refresh(po)

    detail = await _serialize_po_detail(session, tenant_id=tenant_id, po=po, lines=lines)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.purchase_order.approved",
        resource_type="proc_purchase_order",
        resource_id=str(po.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "id": str(po.id),
            "po_number": po.po_number,
            "status": po.status,
            "currency": po.currency,
            "grand_total": str(po.grand_total),
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idempotency_id,
        response_status=status.HTTP_200_OK,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def send_purchase_order(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    po_id: UUID,
    payload: ProcurementVersionActionRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> PurchaseOrderDetailRead:
    """Mark an approved purchase order as sent."""
    require_permission_code(principal, "procurement:orders:send")
    tenant_id = principal.active_organization_id

    pre_po = await require_visible_po(session, principal=principal, po_id=po_id)
    check_po_action_visibility(pre_po, principal, action_perm="procurement:orders:send")
    raw_key = require_idempotency_key(idempotency_key)

    idempotency_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"proc.po.send:{po_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        recheck_po = await require_visible_po(session, principal=principal, po_id=po_id)
        check_po_action_visibility(recheck_po, principal, action_perm="procurement:orders:send")
        return PurchaseOrderDetailRead.model_validate(replay.body)

    po = await require_visible_po(session, principal=principal, po_id=po_id, for_update=True)
    check_po_action_visibility(po, principal, action_perm="procurement:orders:send")
    if po.status != PurchaseOrderStatus.APPROVED.value:
        raise ConflictError("Only approved purchase orders can be marked as sent.")
    if po.version != payload.expected_version:
        raise ConflictError("Purchase order was modified by another request. Reload and retry.")

    po.status = PurchaseOrderStatus.SENT.value
    po.sent_at = datetime.now(UTC)
    po.version += 1
    await session.flush()
    await session.refresh(po)

    lines = list(
        (
            await session.execute(
                select(ProcPurchaseOrderLine)
                .where(
                    ProcPurchaseOrderLine.tenant_id == tenant_id,
                    ProcPurchaseOrderLine.purchase_order_id == po.id,
                )
                .order_by(ProcPurchaseOrderLine.line_number.asc(), ProcPurchaseOrderLine.id.asc())
            )
        )
        .scalars()
        .all()
    )
    detail = await _serialize_po_detail(session, tenant_id=tenant_id, po=po, lines=lines)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.purchase_order.sent",
        resource_type="proc_purchase_order",
        resource_id=str(po.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"id": str(po.id), "po_number": po.po_number, "status": po.status},
    )
    await complete_idempotency(
        session,
        idempotency_id=idempotency_id,
        response_status=status.HTTP_200_OK,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def cancel_purchase_order(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    po_id: UUID,
    payload: PurchaseOrderReasonActionRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> PurchaseOrderDetailRead:
    """Cancel an unreceived PO (blocked if any non-deleted draft/posted GRN or receipt exists)."""
    require_permission_code(principal, "procurement:orders:cancel")
    tenant_id = principal.active_organization_id

    pre_po = await require_visible_po(session, principal=principal, po_id=po_id)
    check_po_action_visibility(pre_po, principal, action_perm="procurement:orders:cancel")
    raw_key = require_idempotency_key(idempotency_key)

    idempotency_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"proc.po.cancel:{po_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        recheck_po = await require_visible_po(session, principal=principal, po_id=po_id)
        check_po_action_visibility(recheck_po, principal, action_perm="procurement:orders:cancel")
        return PurchaseOrderDetailRead.model_validate(replay.body)

    po = await require_visible_po(session, principal=principal, po_id=po_id, for_update=True)
    check_po_action_visibility(po, principal, action_perm="procurement:orders:cancel")
    if po.status not in (
        PurchaseOrderStatus.DRAFT.value,
        PurchaseOrderStatus.APPROVED.value,
        PurchaseOrderStatus.SENT.value,
    ):
        raise ConflictError("Only draft, approved, or sent purchase orders can be cancelled.")
    if po.version != payload.expected_version:
        raise ConflictError("Purchase order was modified by another request. Reload and retry.")

    lines = list(
        (
            await session.execute(
                select(ProcPurchaseOrderLine)
                .where(
                    ProcPurchaseOrderLine.tenant_id == tenant_id,
                    ProcPurchaseOrderLine.purchase_order_id == po.id,
                )
                .order_by(ProcPurchaseOrderLine.line_number.asc(), ProcPurchaseOrderLine.id.asc())
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    if any(line.received_qty > Decimal("0") for line in lines):
        raise ConflictError("Cannot cancel a purchase order with received quantities.")

    grn_exists = (
        await session.execute(
            select(ProcGoodsReceipt.id)
            .where(
                ProcGoodsReceipt.tenant_id == tenant_id,
                ProcGoodsReceipt.purchase_order_id == po.id,
                ProcGoodsReceipt.deleted_at.is_(None),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if grn_exists is not None:
        raise ConflictError("Cannot cancel a purchase order that has goods receipts.")

    po.status = PurchaseOrderStatus.CANCELLED.value
    po.cancelled_at = datetime.now(UTC)
    po.cancellation_reason = payload.reason
    po.version += 1
    await session.flush()
    await session.refresh(po)

    detail = await _serialize_po_detail(session, tenant_id=tenant_id, po=po, lines=lines)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.purchase_order.cancelled",
        resource_type="proc_purchase_order",
        resource_id=str(po.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"id": str(po.id), "po_number": po.po_number, "status": po.status},
    )
    await complete_idempotency(
        session,
        idempotency_id=idempotency_id,
        response_status=status.HTTP_200_OK,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def close_purchase_order(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    po_id: UUID,
    payload: PurchaseOrderReasonActionRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> PurchaseOrderDetailRead:
    """Close an approved/sent/partially received PO (forfeits unreceived remainder)."""
    require_permission_code(principal, "procurement:orders:close")
    tenant_id = principal.active_organization_id

    pre_po = await require_visible_po(session, principal=principal, po_id=po_id)
    check_po_action_visibility(pre_po, principal, action_perm="procurement:orders:close")
    raw_key = require_idempotency_key(idempotency_key)

    idempotency_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"proc.po.close:{po_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        recheck_po = await require_visible_po(session, principal=principal, po_id=po_id)
        check_po_action_visibility(recheck_po, principal, action_perm="procurement:orders:close")
        return PurchaseOrderDetailRead.model_validate(replay.body)

    po = await require_visible_po(session, principal=principal, po_id=po_id, for_update=True)
    check_po_action_visibility(po, principal, action_perm="procurement:orders:close")
    if po.status not in (
        PurchaseOrderStatus.APPROVED.value,
        PurchaseOrderStatus.SENT.value,
        PurchaseOrderStatus.PARTIALLY_RECEIVED.value,
    ):
        raise ConflictError(
            "Only approved, sent, or partially received purchase orders can be closed."
        )
    if po.version != payload.expected_version:
        raise ConflictError("Purchase order was modified by another request. Reload and retry.")

    draft_grn = (
        await session.execute(
            select(ProcGoodsReceipt.id)
            .where(
                ProcGoodsReceipt.tenant_id == tenant_id,
                ProcGoodsReceipt.purchase_order_id == po.id,
                ProcGoodsReceipt.status == GoodsReceiptStatus.DRAFT.value,
                ProcGoodsReceipt.deleted_at.is_(None),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if draft_grn is not None:
        raise ConflictError(
            "Post or delete draft goods receipts before closing the purchase order."
        )

    po.status = PurchaseOrderStatus.CLOSED.value
    po.closed_at = datetime.now(UTC)
    po.closed_reason = payload.reason
    po.version += 1
    await session.flush()
    await session.refresh(po)

    lines = list(
        (
            await session.execute(
                select(ProcPurchaseOrderLine)
                .where(
                    ProcPurchaseOrderLine.tenant_id == tenant_id,
                    ProcPurchaseOrderLine.purchase_order_id == po.id,
                )
                .order_by(ProcPurchaseOrderLine.line_number.asc(), ProcPurchaseOrderLine.id.asc())
            )
        )
        .scalars()
        .all()
    )
    detail = await _serialize_po_detail(session, tenant_id=tenant_id, po=po, lines=lines)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.purchase_order.closed",
        resource_type="proc_purchase_order",
        resource_id=str(po.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"id": str(po.id), "po_number": po.po_number, "status": po.status},
    )
    await complete_idempotency(
        session,
        idempotency_id=idempotency_id,
        response_status=status.HTTP_200_OK,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def export_purchase_orders_csv(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    status_filter: str | None = None,
    supplier_id: UUID | None = None,
    warehouse_id: UUID | None = None,
    q: str | None = None,
    request: Request | None = None,
) -> str:
    """Export visible purchase orders as formula-neutralized CSV (5,000-row cap, Redis limit)."""
    require_permission_code(principal, "procurement:orders:export")
    tenant_id = principal.active_organization_id
    await _enforce_redis_window_limit(
        key=f"ratelimit:proc_orders_export:{tenant_id}:{principal.user_id}",
        max_attempts=10,
        window_sec=300,
        message="Too many purchase order export requests. Please try again later.",
    )
    filters = _po_filtered_conditions(
        tenant_id=tenant_id,
        status_filter=status_filter,
        supplier_id=supplier_id,
        warehouse_id=warehouse_id,
        q=q,
    )
    stmt = apply_po_visibility_filter(
        select(ProcPurchaseOrder)
        .where(*filters)
        .order_by(ProcPurchaseOrder.created_at.desc(), ProcPurchaseOrder.id.desc())
        .limit(EXPORT_MAX_ROWS + 1),
        principal,
    )
    rows = list((await session.execute(stmt)).scalars().all())
    if len(rows) > EXPORT_MAX_ROWS:
        raise BadRequestError(f"Export exceeds the {EXPORT_MAX_ROWS}-row limit. Narrow filters.")

    supplier_labels = await _load_supplier_labels(
        session, tenant_id=tenant_id, supplier_ids=[row.supplier_id for row in rows]
    )
    warehouse_labels = await _load_warehouse_labels(
        session, tenant_id=tenant_id, warehouse_ids=[row.warehouse_id for row in rows]
    )

    csv_text = render_csv_rows(
        [
            "po_number",
            "status",
            "supplier_code",
            "supplier_name",
            "warehouse_code",
            "currency",
            "payment_terms_days",
            "expected_delivery_date",
            "subtotal_amount",
            "discount_total",
            "grand_total",
        ],
        [
            [
                row.po_number,
                row.status,
                supplier_labels.get(row.supplier_id, ("", ""))[0],
                supplier_labels.get(row.supplier_id, ("", ""))[1],
                warehouse_labels.get(row.warehouse_id, ("", ""))[0],
                row.currency,
                row.payment_terms_days,
                row.expected_delivery_date.isoformat() if row.expected_delivery_date else "",
                row.subtotal_amount,
                row.discount_total,
                row.grand_total,
            ]
            for row in rows
        ],
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.purchase_order.exported",
        resource_type="proc_purchase_order",
        resource_id=str(tenant_id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"exported_count": len(rows)},
    )
    return csv_text
