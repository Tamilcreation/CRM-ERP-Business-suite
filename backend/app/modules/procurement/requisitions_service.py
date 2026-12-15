"""Service layer for Sub-Phase 3B Purchase Requisitions."""

from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from app.core.exceptions import AppError, ConflictError, ForbiddenError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.common import escape_like_pattern
from app.modules.inventory.models import InvWarehouse
from app.modules.procurement.common import (
    apply_pr_visibility_filter,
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
    require_visible_pr,
)
from app.modules.procurement.models import (
    ProcRequisition,
    ProcRequisitionLine,
    ProcSequenceDocType,
    ProcSupplier,
    RequisitionStatus,
)
from app.modules.procurement.numbering import allocate_procurement_document_number
from app.modules.procurement.schemas import (
    ProcurementVersionActionRequest,
    PurchaseRequisitionCreate,
    PurchaseRequisitionDetailRead,
    PurchaseRequisitionLineInput,
    PurchaseRequisitionLineRead,
    PurchaseRequisitionRead,
    PurchaseRequisitionRejectRequest,
    PurchaseRequisitionUpdate,
)
from fastapi import Request, status
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


async def _load_warehouse_labels(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    warehouse_ids: Sequence[UUID | None],
) -> dict[UUID, tuple[str, str]]:
    unique_ids = sorted({wh_id for wh_id in warehouse_ids if wh_id is not None})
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


async def _load_supplier_names(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    supplier_ids: Sequence[UUID | None],
) -> dict[UUID, str]:
    unique_ids = sorted({sup_id for sup_id in supplier_ids if sup_id is not None})
    if not unique_ids:
        return {}
    rows = (
        await session.execute(
            select(ProcSupplier.id, ProcSupplier.name).where(
                ProcSupplier.tenant_id == tenant_id,
                ProcSupplier.id.in_(unique_ids),
            )
        )
    ).all()
    return {sup_id: name for sup_id, name in rows}


def _to_pr_read(
    pr: ProcRequisition,
    *,
    member_names: dict[UUID, str],
    warehouse_labels: dict[UUID, tuple[str, str]],
) -> PurchaseRequisitionRead:
    wh_code, wh_name = (
        warehouse_labels.get(pr.warehouse_id, (None, None))
        if pr.warehouse_id is not None
        else (None, None)
    )
    return PurchaseRequisitionRead(
        id=pr.id,
        pr_number=pr.pr_number,
        requester_membership_id=pr.requester_membership_id,
        requester_name=member_names.get(pr.requester_membership_id, "Unknown member"),
        warehouse_id=pr.warehouse_id,
        warehouse_code=wh_code,
        warehouse_name=wh_name,
        status=pr.status,
        currency=pr.currency,
        needed_by_date=pr.needed_by_date,
        justification=pr.justification,
        estimated_total=pr.estimated_total,
        submitted_at=pr.submitted_at,
        approved_at=pr.approved_at,
        approved_by_membership_id=pr.approved_by_membership_id,
        approver_name=(
            member_names.get(pr.approved_by_membership_id)
            if pr.approved_by_membership_id is not None
            else None
        ),
        rejected_at=pr.rejected_at,
        rejected_by_membership_id=pr.rejected_by_membership_id,
        rejecter_name=(
            member_names.get(pr.rejected_by_membership_id)
            if pr.rejected_by_membership_id is not None
            else None
        ),
        rejection_reason=pr.rejection_reason,
        converted_at=pr.converted_at,
        version=pr.version,
        created_at=pr.created_at,
        updated_at=pr.updated_at,
    )


async def _serialize_pr_detail(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    pr: ProcRequisition,
    lines: Sequence[ProcRequisitionLine],
) -> PurchaseRequisitionDetailRead:
    tenant_id = principal.active_organization_id
    can_view_suppliers = "procurement:suppliers:read" in principal.permissions
    member_names = await load_membership_display_names(
        session,
        tenant_id=tenant_id,
        membership_ids=[
            pr.requester_membership_id,
            pr.approved_by_membership_id,
            pr.rejected_by_membership_id,
        ],
    )
    wh_labels = await _load_warehouse_labels(
        session,
        tenant_id=tenant_id,
        warehouse_ids=[pr.warehouse_id],
    )
    supplier_names = (
        await _load_supplier_names(
            session,
            tenant_id=tenant_id,
            supplier_ids=[line.suggested_supplier_id for line in lines],
        )
        if can_view_suppliers
        else {}
    )
    summary = _to_pr_read(pr, member_names=member_names, warehouse_labels=wh_labels)
    line_reads = [
        PurchaseRequisitionLineRead(
            id=line.id,
            requisition_id=line.requisition_id,
            product_id=line.product_id,
            suggested_supplier_id=(line.suggested_supplier_id if can_view_suppliers else None),
            suggested_supplier_name=(
                supplier_names.get(line.suggested_supplier_id)
                if can_view_suppliers and line.suggested_supplier_id is not None
                else None
            ),
            line_number=line.line_number,
            sku=line.sku_snapshot,
            product_name=line.name_snapshot,
            product_type=line.product_type_snapshot,
            unit_of_measure=line.unit_of_measure,
            quantity=line.quantity,
            estimated_unit_cost=line.estimated_unit_cost,
            line_total=line.line_total,
            currency=line.currency,
            notes=line.notes,
        )
        for line in lines
    ]
    return PurchaseRequisitionDetailRead(**summary.model_dump(), lines=line_reads)


def _check_suggested_supplier_permission(
    principal: TenantPrincipalContext,
    lines: Sequence[PurchaseRequisitionLineInput],
) -> None:
    if any(line.suggested_supplier_id is not None for line in lines):
        if "procurement:suppliers:read" not in principal.permissions:
            raise ForbiddenError(
                "Missing permission 'procurement:suppliers:read' to suggest suppliers."
            )


async def list_requisitions(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    limit: int = 50,
    offset: int = 0,
    status_filter: str | None = None,
    warehouse_id: UUID | None = None,
    requester_membership_id: UUID | None = None,
    q: str | None = None,
) -> tuple[list[PurchaseRequisitionRead], int]:
    """List tenant purchase requisitions filtered by caller visibility."""
    tenant_id = principal.active_organization_id
    filters = [ProcRequisition.tenant_id == tenant_id, ProcRequisition.deleted_at.is_(None)]
    if status_filter:
        filters.append(ProcRequisition.status == status_filter)
    if warehouse_id is not None:
        filters.append(ProcRequisition.warehouse_id == warehouse_id)
    if requester_membership_id is not None:
        filters.append(ProcRequisition.requester_membership_id == requester_membership_id)
    if q and q.strip():
        pattern = escape_like_pattern(q)
        filters.append(
            or_(
                ProcRequisition.pr_number.ilike(pattern, escape="\\"),
                ProcRequisition.justification.ilike(pattern, escape="\\"),
            )
        )

    base_stmt = apply_pr_visibility_filter(select(ProcRequisition).where(*filters), principal)
    count_stmt = apply_pr_visibility_filter(
        select(func.count()).select_from(ProcRequisition).where(*filters),
        principal,
    )
    total = int((await session.execute(count_stmt)).scalar_one())
    rows = list(
        (
            await session.execute(
                base_stmt.order_by(ProcRequisition.created_at.desc(), ProcRequisition.id.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    member_names = await load_membership_display_names(
        session,
        tenant_id=tenant_id,
        membership_ids=[
            mid
            for row in rows
            for mid in (
                row.requester_membership_id,
                row.approved_by_membership_id,
                row.rejected_by_membership_id,
            )
        ],
    )
    wh_labels = await _load_warehouse_labels(
        session,
        tenant_id=tenant_id,
        warehouse_ids=[row.warehouse_id for row in rows],
    )
    return [
        _to_pr_read(row, member_names=member_names, warehouse_labels=wh_labels) for row in rows
    ], total


async def get_requisition_detail(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    pr_id: UUID,
) -> PurchaseRequisitionDetailRead:
    """Return a purchase requisition header with lines (404 if hidden or missing)."""
    tenant_id = principal.active_organization_id
    pr = await require_visible_pr(session, principal=principal, pr_id=pr_id)
    lines = list(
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
    return await _serialize_pr_detail(session, principal=principal, pr=pr, lines=lines)


async def create_requisition(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: PurchaseRequisitionCreate,
    idempotency_key: str | None,
    request: Request | None = None,
) -> PurchaseRequisitionDetailRead:
    """Create a draft purchase requisition (PR-YYYY-NNNNNN) under strict lock ordering."""
    require_permission_code(principal, "procurement:requisitions:create")
    _check_suggested_supplier_permission(principal, payload.lines)
    raw_key = require_idempotency_key(idempotency_key)
    tenant_id = principal.active_organization_id

    idempotency_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="proc.pr.create",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission_code(principal, "procurement:requisitions:create")
        _check_suggested_supplier_permission(principal, payload.lines)
        return PurchaseRequisitionDetailRead.model_validate(replay.body)

    _, _, default_currency = await get_procurement_org_policy(
        session,
        tenant_id=tenant_id,
        for_share=True,
    )
    supplier_ids = [
        line.suggested_supplier_id
        for line in payload.lines
        if line.suggested_supplier_id is not None
    ]
    await lock_active_suppliers_for_share(session, tenant_id=tenant_id, supplier_ids=supplier_ids)
    if payload.warehouse_id is not None:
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

    currency = payload.currency or default_currency
    computed_lines = [
        compute_line_amounts(
            quantity=line.quantity,
            unit_cost=line.estimated_unit_cost,
            discount_pct=Decimal("0.00"),
        )
        for line in payload.lines
    ]
    totals = compute_document_totals(computed_lines)

    pr_number = await allocate_procurement_document_number(
        session,
        tenant_id=tenant_id,
        doc_type=ProcSequenceDocType.REQUISITION,
    )
    pr = ProcRequisition(
        tenant_id=tenant_id,
        pr_number=pr_number,
        requester_membership_id=principal.membership_id,
        warehouse_id=payload.warehouse_id,
        status=RequisitionStatus.DRAFT.value,
        currency=currency,
        needed_by_date=payload.needed_by_date,
        justification=payload.justification.strip() if payload.justification else None,
        estimated_total=totals.grand_total,
        version=1,
    )
    session.add(pr)
    await session.flush()

    created_lines: list[ProcRequisitionLine] = []
    for idx, (line_input, amounts) in enumerate(zip(payload.lines, computed_lines, strict=True), 1):
        product = products[line_input.product_id]
        pr_line = ProcRequisitionLine(
            tenant_id=tenant_id,
            requisition_id=pr.id,
            product_id=product.id,
            suggested_supplier_id=line_input.suggested_supplier_id,
            line_number=idx,
            sku_snapshot=product.sku,
            name_snapshot=product.name,
            product_type_snapshot=product.product_type,
            unit_of_measure=product.unit_of_measure,
            quantity=line_input.quantity,
            estimated_unit_cost=line_input.estimated_unit_cost,
            line_total=amounts.line_total,
            currency=currency,
            notes=line_input.notes.strip() if line_input.notes else None,
        )
        session.add(pr_line)
        created_lines.append(pr_line)
    await session.flush()

    detail = await _serialize_pr_detail(session, principal=principal, pr=pr, lines=created_lines)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.requisition.created",
        resource_type="proc_requisition",
        resource_id=str(pr.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "id": str(pr.id),
            "pr_number": pr.pr_number,
            "currency": pr.currency,
            "grand_total": str(pr.estimated_total),
            "status": pr.status,
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idempotency_id,
        response_status=status.HTTP_201_CREATED,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def update_requisition(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    pr_id: UUID,
    payload: PurchaseRequisitionUpdate,
    request: Request | None = None,
) -> PurchaseRequisitionDetailRead:
    """Update a draft purchase requisition with optimistic locking."""
    require_permission_code(principal, "procurement:requisitions:update")
    if payload.lines is not None:
        _check_suggested_supplier_permission(principal, payload.lines)
    tenant_id = principal.active_organization_id

    pr = await require_visible_pr(session, principal=principal, pr_id=pr_id)
    check_pr_action_visibility(pr, principal, action_perm="procurement:requisitions:update")

    pr = await require_visible_pr(
        session,
        principal=principal,
        pr_id=pr_id,
        for_update=True,
    )
    if pr.status != RequisitionStatus.DRAFT.value:
        raise ConflictError("Only draft purchase requisitions can be edited.")
    if pr.version != payload.expected_version:
        raise ConflictError(
            "Purchase requisition was modified by another request. Reload and retry."
        )

    updates = payload.model_dump(exclude_unset=True, exclude={"expected_version", "lines"})

    if payload.lines is not None:
        supplier_ids = [
            line.suggested_supplier_id
            for line in payload.lines
            if line.suggested_supplier_id is not None
        ]
        await lock_active_suppliers_for_share(
            session,
            tenant_id=tenant_id,
            supplier_ids=supplier_ids,
        )
    if "warehouse_id" in updates and updates["warehouse_id"] is not None:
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

    if "warehouse_id" in updates:
        pr.warehouse_id = updates["warehouse_id"]
    if "currency" in updates:
        pr.currency = updates["currency"]
    if "needed_by_date" in updates:
        pr.needed_by_date = updates["needed_by_date"]
    if "justification" in updates:
        pr.justification = (
            updates["justification"].strip() or None
            if isinstance(updates["justification"], str)
            else None
        )

    if payload.lines is not None:
        await session.execute(
            delete(ProcRequisitionLine).where(
                ProcRequisitionLine.tenant_id == tenant_id,
                ProcRequisitionLine.requisition_id == pr.id,
            )
        )
        computed_lines = [
            compute_line_amounts(
                quantity=line.quantity,
                unit_cost=line.estimated_unit_cost,
                discount_pct=Decimal("0.00"),
            )
            for line in payload.lines
        ]
        totals = compute_document_totals(computed_lines)
        pr.estimated_total = totals.grand_total
        current_lines: list[ProcRequisitionLine] = []
        for idx, (line_input, amounts) in enumerate(
            zip(payload.lines, computed_lines, strict=True), 1
        ):
            product = products[line_input.product_id]
            new_line = ProcRequisitionLine(
                tenant_id=tenant_id,
                requisition_id=pr.id,
                product_id=product.id,
                suggested_supplier_id=line_input.suggested_supplier_id,
                line_number=idx,
                sku_snapshot=product.sku,
                name_snapshot=product.name,
                product_type_snapshot=product.product_type,
                unit_of_measure=product.unit_of_measure,
                quantity=line_input.quantity,
                estimated_unit_cost=line_input.estimated_unit_cost,
                line_total=amounts.line_total,
                currency=pr.currency,
                notes=line_input.notes.strip() if line_input.notes else None,
            )
            session.add(new_line)
            current_lines.append(new_line)
    else:
        current_lines = list(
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
        if "currency" in updates:
            for existing_line in current_lines:
                existing_line.currency = pr.currency

    pr.version += 1
    await session.flush()
    await session.refresh(pr)

    detail = await _serialize_pr_detail(session, principal=principal, pr=pr, lines=current_lines)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.requisition.updated",
        resource_type="proc_requisition",
        resource_id=str(pr.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "id": str(pr.id),
            "pr_number": pr.pr_number,
            "changed_fields": sorted(
                list(updates.keys()) + (["lines"] if payload.lines is not None else [])
            ),
            "currency": pr.currency,
            "grand_total": str(pr.estimated_total),
        },
    )
    return detail


async def delete_requisition(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    pr_id: UUID,
    request: Request | None = None,
) -> None:
    """Soft-delete a draft or rejected purchase requisition."""
    require_permission_code(principal, "procurement:requisitions:update")
    tenant_id = principal.active_organization_id

    await require_visible_pr(session, principal=principal, pr_id=pr_id)
    pr = await require_visible_pr(
        session,
        principal=principal,
        pr_id=pr_id,
        for_update=True,
    )
    if pr.status not in (RequisitionStatus.DRAFT.value, RequisitionStatus.REJECTED.value):
        raise ConflictError("Only draft or rejected purchase requisitions can be deleted.")

    pr.deleted_at = datetime.now(UTC)
    pr.version += 1
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.requisition.deleted",
        resource_type="proc_requisition",
        resource_id=str(pr.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"id": str(pr.id), "pr_number": pr.pr_number, "status": pr.status},
    )


async def submit_requisition(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    pr_id: UUID,
    payload: ProcurementVersionActionRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> PurchaseRequisitionDetailRead:
    """Transition a draft purchase requisition to submitted."""
    require_permission_code(principal, "procurement:requisitions:submit")
    tenant_id = principal.active_organization_id
    await require_visible_pr(session, principal=principal, pr_id=pr_id)
    raw_key = require_idempotency_key(idempotency_key)

    idempotency_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"proc.pr.submit:{pr_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission_code(principal, "procurement:requisitions:submit")
        await require_visible_pr(session, principal=principal, pr_id=pr_id)
        return PurchaseRequisitionDetailRead.model_validate(replay.body)

    pr = await require_visible_pr(
        session,
        principal=principal,
        pr_id=pr_id,
        for_update=True,
    )
    if pr.status != RequisitionStatus.DRAFT.value:
        raise ConflictError("Only draft purchase requisitions can be submitted.")
    if pr.version != payload.expected_version:
        raise ConflictError(
            "Purchase requisition was modified by another request. Reload and retry."
        )

    lines = list(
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
    if not lines:
        raise ConflictError("Cannot submit a purchase requisition without line items.")

    pr.status = RequisitionStatus.SUBMITTED.value
    pr.submitted_at = datetime.now(UTC)
    pr.version += 1
    await session.flush()
    await session.refresh(pr)

    detail = await _serialize_pr_detail(session, principal=principal, pr=pr, lines=lines)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.requisition.submitted",
        resource_type="proc_requisition",
        resource_id=str(pr.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "id": str(pr.id),
            "pr_number": pr.pr_number,
            "status": pr.status,
            "currency": pr.currency,
            "grand_total": str(pr.estimated_total),
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idempotency_id,
        response_status=status.HTTP_200_OK,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def approve_requisition(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    pr_id: UUID,
    payload: ProcurementVersionActionRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> PurchaseRequisitionDetailRead:
    """Approve a submitted PR while enforcing Segregation of Duties (SoD)."""
    require_permission_code(principal, "procurement:requisitions:approve")
    tenant_id = principal.active_organization_id
    pre_pr = await require_visible_pr(session, principal=principal, pr_id=pr_id)
    check_pr_action_visibility(pre_pr, principal, action_perm="procurement:requisitions:approve")
    raw_key = require_idempotency_key(idempotency_key)

    idempotency_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"proc.pr.approve:{pr_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        recheck_pr = await require_visible_pr(session, principal=principal, pr_id=pr_id)
        check_pr_action_visibility(
            recheck_pr, principal, action_perm="procurement:requisitions:approve"
        )
        allow_self, _, _ = await get_procurement_org_policy(
            session, tenant_id=tenant_id, for_share=False
        )
        if not allow_self and recheck_pr.requester_membership_id == principal.membership_id:
            raise AppError(
                "Requester cannot approve their own purchase requisition.",
                code="segregation_of_duties_violation",
                status_code=status.HTTP_403_FORBIDDEN,
            )
        return PurchaseRequisitionDetailRead.model_validate(replay.body)

    allow_self, _, _ = await get_procurement_org_policy(
        session,
        tenant_id=tenant_id,
        for_share=True,
    )
    pr = await require_visible_pr(
        session,
        principal=principal,
        pr_id=pr_id,
        for_update=True,
    )
    check_pr_action_visibility(pr, principal, action_perm="procurement:requisitions:approve")
    if not allow_self and pr.requester_membership_id == principal.membership_id:
        raise AppError(
            "Requester cannot approve their own purchase requisition.",
            code="segregation_of_duties_violation",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    if pr.status != RequisitionStatus.SUBMITTED.value:
        raise ConflictError("Only submitted purchase requisitions can be approved.")
    if pr.version != payload.expected_version:
        raise ConflictError(
            "Purchase requisition was modified by another request. Reload and retry."
        )

    pr.status = RequisitionStatus.APPROVED.value
    pr.approved_at = datetime.now(UTC)
    pr.approved_by_membership_id = principal.membership_id
    pr.version += 1
    await session.flush()
    await session.refresh(pr)

    lines = list(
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
    detail = await _serialize_pr_detail(session, principal=principal, pr=pr, lines=lines)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.requisition.approved",
        resource_type="proc_requisition",
        resource_id=str(pr.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "id": str(pr.id),
            "pr_number": pr.pr_number,
            "status": pr.status,
            "currency": pr.currency,
            "grand_total": str(pr.estimated_total),
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idempotency_id,
        response_status=status.HTTP_200_OK,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def reject_requisition(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    pr_id: UUID,
    payload: PurchaseRequisitionRejectRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> PurchaseRequisitionDetailRead:
    """Reject a submitted purchase requisition with mandatory reason."""
    require_permission_code(principal, "procurement:requisitions:reject")
    tenant_id = principal.active_organization_id
    pre_pr = await require_visible_pr(session, principal=principal, pr_id=pr_id)
    check_pr_action_visibility(pre_pr, principal, action_perm="procurement:requisitions:reject")
    raw_key = require_idempotency_key(idempotency_key)

    idempotency_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"proc.pr.reject:{pr_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        recheck_pr = await require_visible_pr(session, principal=principal, pr_id=pr_id)
        check_pr_action_visibility(
            recheck_pr, principal, action_perm="procurement:requisitions:reject"
        )
        return PurchaseRequisitionDetailRead.model_validate(replay.body)

    pr = await require_visible_pr(
        session,
        principal=principal,
        pr_id=pr_id,
        for_update=True,
    )
    check_pr_action_visibility(pr, principal, action_perm="procurement:requisitions:reject")
    if pr.status != RequisitionStatus.SUBMITTED.value:
        raise ConflictError("Only submitted purchase requisitions can be rejected.")
    if pr.version != payload.expected_version:
        raise ConflictError(
            "Purchase requisition was modified by another request. Reload and retry."
        )

    pr.status = RequisitionStatus.REJECTED.value
    pr.rejected_at = datetime.now(UTC)
    pr.rejected_by_membership_id = principal.membership_id
    pr.rejection_reason = payload.rejection_reason
    pr.version += 1
    await session.flush()
    await session.refresh(pr)

    lines = list(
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
    detail = await _serialize_pr_detail(session, principal=principal, pr=pr, lines=lines)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.requisition.rejected",
        resource_type="proc_requisition",
        resource_id=str(pr.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "id": str(pr.id),
            "pr_number": pr.pr_number,
            "status": pr.status,
            "currency": pr.currency,
            "grand_total": str(pr.estimated_total),
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idempotency_id,
        response_status=status.HTTP_200_OK,
        response_body=detail.model_dump(mode="json"),
    )
    return detail
