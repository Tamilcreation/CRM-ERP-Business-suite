"""Service layer for two-step inter-warehouse stock transfers (`TRF-YYYY-NNNNNN`)."""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import Request
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.common import escape_like_pattern
from app.modules.inventory.common import (
    get_allow_negative_stock,
    quantize_qty,
    require_good_products_for_share,
)
from app.modules.inventory.models import (
    InvSequenceDocType,
    InvStockTransfer,
    InvStockTransferLine,
    InvWarehouse,
    StockMovementType,
    StockReferenceType,
    TransferStatus,
    WacStatus,
)
from app.modules.inventory.numbering import allocate_inventory_document_number
from app.modules.inventory.schemas import (
    StockTransferCreate,
    StockTransferDetailRead,
    StockTransferLineRead,
    StockTransferRead,
    StockTransferUpdate,
)
from app.modules.inventory.stock_service import apply_stock_movement, ensure_and_lock_stock_balances
from app.modules.inventory.warehouses_service import get_warehouse
from app.modules.sales.models import SalesProduct


async def _load_transfer_detail(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    transfer: InvStockTransfer,
) -> StockTransferDetailRead:
    wh_rows = {
        wh.id: wh
        for wh in (
            await session.execute(
                select(InvWarehouse).where(
                    InvWarehouse.tenant_id == tenant_id,
                    InvWarehouse.id.in_(
                        [transfer.source_warehouse_id, transfer.destination_warehouse_id]
                    ),
                )
            )
        )
        .scalars()
        .all()
    }
    line_rows = (
        await session.execute(
            select(InvStockTransferLine, SalesProduct)
            .join(
                SalesProduct,
                (SalesProduct.tenant_id == InvStockTransferLine.tenant_id)
                & (SalesProduct.id == InvStockTransferLine.product_id),
            )
            .where(
                InvStockTransferLine.tenant_id == tenant_id,
                InvStockTransferLine.transfer_id == transfer.id,
            )
            .order_by(InvStockTransferLine.line_number.asc(), InvStockTransferLine.id.asc())
        )
    ).all()
    src = wh_rows[transfer.source_warehouse_id]
    dst = wh_rows[transfer.destination_warehouse_id]
    return StockTransferDetailRead(
        id=transfer.id,
        transfer_number=transfer.transfer_number,
        source_warehouse_id=transfer.source_warehouse_id,
        source_warehouse_code=src.code,
        destination_warehouse_id=transfer.destination_warehouse_id,
        destination_warehouse_code=dst.code,
        status=transfer.status,
        notes=transfer.notes,
        dispatched_at=transfer.dispatched_at,
        received_at=transfer.received_at,
        cancelled_at=transfer.cancelled_at,
        version=transfer.version,
        created_at=transfer.created_at,
        updated_at=transfer.updated_at,
        lines=[
            StockTransferLineRead(
                id=ln.id,
                transfer_id=ln.transfer_id,
                product_id=ln.product_id,
                sku=prod.sku,
                product_name=prod.name,
                unit_of_measure=prod.unit_of_measure,
                line_number=ln.line_number,
                quantity=ln.quantity,
                unit_cost=ln.unit_cost,
                currency=ln.currency,
            )
            for ln, prod in line_rows
        ],
    )


async def _get_transfer(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    transfer_id: UUID,
    for_update: bool = False,
) -> InvStockTransfer:
    stmt = select(InvStockTransfer).where(
        InvStockTransfer.tenant_id == tenant_id,
        InvStockTransfer.id == transfer_id,
        InvStockTransfer.deleted_at.is_(None),
    )
    if for_update:
        stmt = stmt.with_for_update()
    trf = (await session.execute(stmt)).scalar_one_or_none()
    if trf is None:
        raise NotFoundError("Stock transfer not found.")
    return trf


async def _lock_distinct_warehouses_for_share(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    wh_ids: tuple[UUID, UUID],
) -> dict[UUID, InvWarehouse]:
    ordered_ids = sorted(set(wh_ids), key=str)
    result: dict[UUID, InvWarehouse] = {}
    for wid in ordered_ids:
        wh = await get_warehouse(session, tenant_id=tenant_id, warehouse_id=wid, for_share=True)
        if not wh.is_active:
            raise ConflictError(f"Warehouse '{wh.code}' is inactive.")
        result[wid] = wh
    return result


async def list_transfers(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    limit: int = 50,
    offset: int = 0,
    status: str | None = None,
    source_warehouse_id: UUID | None = None,
    destination_warehouse_id: UUID | None = None,
    q: str | None = None,
) -> tuple[list[StockTransferRead], int]:
    """List paginated stock transfers."""
    filters = [InvStockTransfer.tenant_id == tenant_id, InvStockTransfer.deleted_at.is_(None)]
    if status is not None:
        filters.append(InvStockTransfer.status == status)
    if source_warehouse_id is not None:
        filters.append(InvStockTransfer.source_warehouse_id == source_warehouse_id)
    if destination_warehouse_id is not None:
        filters.append(InvStockTransfer.destination_warehouse_id == destination_warehouse_id)
    if q and q.strip():
        pattern = f"%{escape_like_pattern(q.strip())}%"
        filters.append(InvStockTransfer.transfer_number.ilike(pattern, escape="\\"))

    total = int(
        (
            await session.execute(
                select(func.count()).select_from(InvStockTransfer).where(*filters)
            )
        ).scalar_one()
    )
    rows = list(
        (
            await session.execute(
                select(InvStockTransfer)
                .where(*filters)
                .order_by(InvStockTransfer.created_at.desc(), InvStockTransfer.id.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    wh_ids = {
        wid
        for row in rows
        for wid in (row.source_warehouse_id, row.destination_warehouse_id)
    }
    wh_map: dict[UUID, InvWarehouse] = {}
    if wh_ids:
        wh_map = {
            wh.id: wh
            for wh in (
                await session.execute(
                    select(InvWarehouse).where(
                        InvWarehouse.tenant_id == tenant_id, InvWarehouse.id.in_(wh_ids)
                    )
                )
            )
            .scalars()
            .all()
        }
    items = [
        StockTransferRead(
            id=row.id,
            transfer_number=row.transfer_number,
            source_warehouse_id=row.source_warehouse_id,
            source_warehouse_code=wh_map[row.source_warehouse_id].code,
            destination_warehouse_id=row.destination_warehouse_id,
            destination_warehouse_code=wh_map[row.destination_warehouse_id].code,
            status=row.status,
            notes=row.notes,
            dispatched_at=row.dispatched_at,
            received_at=row.received_at,
            cancelled_at=row.cancelled_at,
            version=row.version,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
        for row in rows
    ]
    return items, total


async def get_transfer_detail(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    transfer_id: UUID,
) -> StockTransferDetailRead:
    """Fetch a single stock transfer with ordered lines."""
    trf = await _get_transfer(session, tenant_id=tenant_id, transfer_id=transfer_id)
    return await _load_transfer_detail(session, tenant_id=tenant_id, transfer=trf)


async def create_transfer(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: StockTransferCreate,
    idempotency_key: str | None,
    request: Request | None = None,
) -> StockTransferDetailRead:
    """Create a draft stock transfer (`TRF-YYYY-NNNNNN`) with mandatory Idempotency-Key."""
    if not idempotency_key or not idempotency_key.strip():
        raise BadRequestError("Idempotency-Key header is required.")

    tenant_id = principal.active_organization_id
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="inventory.transfers.create",
        raw_key=idempotency_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        return StockTransferDetailRead.model_validate(replay.body)

    await _lock_distinct_warehouses_for_share(
        session,
        tenant_id=tenant_id,
        wh_ids=(payload.source_warehouse_id, payload.destination_warehouse_id),
    )
    await require_good_products_for_share(
        session,
        tenant_id=tenant_id,
        product_ids=[line.product_id for line in payload.lines],
        require_active=True,
    )

    transfer_number = await allocate_inventory_document_number(
        session, tenant_id=tenant_id, doc_type=InvSequenceDocType.TRANSFER
    )
    trf = InvStockTransfer(
        tenant_id=tenant_id,
        transfer_number=transfer_number,
        source_warehouse_id=payload.source_warehouse_id,
        destination_warehouse_id=payload.destination_warehouse_id,
        status=TransferStatus.DRAFT.value,
        notes=payload.notes.strip() if payload.notes else None,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(trf)
    await session.flush()

    for idx, line in enumerate(payload.lines, start=1):
        session.add(
            InvStockTransferLine(
                tenant_id=tenant_id,
                transfer_id=trf.id,
                product_id=line.product_id,
                line_number=idx,
                quantity=quantize_qty(line.quantity),
            )
        )
    await session.flush()
    await session.refresh(trf)

    detail = await _load_transfer_detail(session, tenant_id=tenant_id, transfer=trf)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="inventory.transfer.created",
        resource_type="inv_stock_transfer",
        resource_id=str(trf.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "transfer_number": trf.transfer_number,
            "line_count": len(detail.lines),
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=201,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def update_transfer(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    transfer_id: UUID,
    payload: StockTransferUpdate,
    request: Request | None = None,
) -> StockTransferDetailRead:
    """Update a draft stock transfer with optimistic locking."""
    tenant_id = principal.active_organization_id
    trf = await _get_transfer(
        session, tenant_id=tenant_id, transfer_id=transfer_id, for_update=True
    )
    if trf.version != payload.expected_version:
        raise ConflictError("Stock transfer was updated concurrently; refresh and retry.")
    if trf.status != TransferStatus.DRAFT.value:
        raise ConflictError("Only draft stock transfers can be modified.")

    fields_set = payload.model_fields_set
    src_id = (
        payload.source_warehouse_id
        if "source_warehouse_id" in fields_set and payload.source_warehouse_id is not None
        else trf.source_warehouse_id
    )
    dst_id = (
        payload.destination_warehouse_id
        if "destination_warehouse_id" in fields_set
        and payload.destination_warehouse_id is not None
        else trf.destination_warehouse_id
    )
    if src_id == dst_id:
        raise ConflictError("Source and destination warehouses must differ.")

    await _lock_distinct_warehouses_for_share(
        session, tenant_id=tenant_id, wh_ids=(src_id, dst_id)
    )
    trf.source_warehouse_id = src_id
    trf.destination_warehouse_id = dst_id
    if "notes" in fields_set:
        trf.notes = payload.notes.strip() if payload.notes else None
    if "lines" in fields_set and payload.lines is not None:
        await require_good_products_for_share(
            session,
            tenant_id=tenant_id,
            product_ids=[line.product_id for line in payload.lines],
            require_active=True,
        )
        await session.execute(
            delete(InvStockTransferLine).where(
                InvStockTransferLine.tenant_id == tenant_id,
                InvStockTransferLine.transfer_id == trf.id,
            )
        )
        for idx, line in enumerate(payload.lines, start=1):
            session.add(
                InvStockTransferLine(
                    tenant_id=tenant_id,
                    transfer_id=trf.id,
                    product_id=line.product_id,
                    line_number=idx,
                    quantity=quantize_qty(line.quantity),
                )
            )

    trf.version += 1
    trf.updated_by = principal.user_id
    trf.updated_at = datetime.now(UTC)
    await session.flush()
    await session.refresh(trf)

    detail = await _load_transfer_detail(session, tenant_id=tenant_id, transfer=trf)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="inventory.transfer.updated",
        resource_type="inv_stock_transfer",
        resource_id=str(trf.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"transfer_number": trf.transfer_number},
    )
    return detail


async def dispatch_transfer(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    transfer_id: UUID,
    expected_version: int,
    idempotency_key: str | None,
    request: Request | None = None,
) -> StockTransferDetailRead:
    """Transition draft -> in_transit, deducting source stock and appending transfer_out rows."""
    if not idempotency_key or not idempotency_key.strip():
        raise BadRequestError("Idempotency-Key header is required.")

    tenant_id = principal.active_organization_id
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"inv.trf.dispatch:{transfer_id}",
        raw_key=idempotency_key,
        payload={"transfer_id": str(transfer_id), "expected_version": expected_version},
    )
    if replay is not None:
        return StockTransferDetailRead.model_validate(replay.body)

    allow_negative, _ = await get_allow_negative_stock(session, tenant_id=tenant_id, for_share=True)
    trf = await _get_transfer(
        session, tenant_id=tenant_id, transfer_id=transfer_id, for_update=True
    )
    if trf.version != expected_version:
        raise ConflictError("Stock transfer was updated concurrently; refresh and retry.")
    if trf.status != TransferStatus.DRAFT.value:
        raise ConflictError("Only draft stock transfers can be dispatched.")

    wh_map = await _lock_distinct_warehouses_for_share(
        session,
        tenant_id=tenant_id,
        wh_ids=(trf.source_warehouse_id, trf.destination_warehouse_id),
    )
    src_wh = wh_map[trf.source_warehouse_id]

    lines = list(
        (
            await session.execute(
                select(InvStockTransferLine)
                .where(
                    InvStockTransferLine.tenant_id == tenant_id,
                    InvStockTransferLine.transfer_id == trf.id,
                )
                .order_by(InvStockTransferLine.product_id.asc())
            )
        )
        .scalars()
        .all()
    )
    if not lines:
        raise ConflictError("Stock transfer has no lines to dispatch.")

    products = await require_good_products_for_share(
        session,
        tenant_id=tenant_id,
        product_ids=[ln.product_id for ln in lines],
        require_active=False,
    )
    balances = await ensure_and_lock_stock_balances(
        session,
        tenant_id=tenant_id,
        pairs=[(src_wh.id, ln.product_id) for ln in lines],
    )

    now = datetime.now(UTC)
    for ln in lines:
        src_bal = balances[(src_wh.id, ln.product_id)]
        snap_cost = src_bal.wac_unit_cost if src_bal.wac_status == WacStatus.VALID.value else None
        snap_curr = src_bal.cost_currency if snap_cost is not None else None
        ln.unit_cost = snap_cost
        ln.currency = snap_curr
        await apply_stock_movement(
            session,
            tenant_id=tenant_id,
            balance=src_bal,
            warehouse=src_wh,
            product=products[ln.product_id],
            movement_type=StockMovementType.TRANSFER_OUT,
            quantity_delta=-ln.quantity,
            allow_negative_stock=allow_negative,
            unit_cost=snap_cost,
            currency=snap_curr,
            reference_type=StockReferenceType.TRANSFER,
            reference_id=trf.id,
            reference_number=trf.transfer_number,
            reason="Dispatched inter-warehouse transfer",
            actor_user_id=principal.user_id,
            actor_membership_id=principal.membership_id,
            occurred_at=now,
        )

    trf.status = TransferStatus.IN_TRANSIT.value
    trf.dispatched_at = now
    trf.updated_at = now
    trf.version += 1
    trf.updated_by = principal.user_id
    await session.flush()
    await session.refresh(trf)

    detail = await _load_transfer_detail(session, tenant_id=tenant_id, transfer=trf)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="inventory.transfer.dispatched",
        resource_type="inv_stock_transfer",
        resource_id=str(trf.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"transfer_number": trf.transfer_number, "status": trf.status},
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def receive_transfer(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    transfer_id: UUID,
    expected_version: int,
    idempotency_key: str | None,
    request: Request | None = None,
) -> StockTransferDetailRead:
    """Transition in_transit -> received, crediting destination stock via transfer_in rows."""
    if not idempotency_key or not idempotency_key.strip():
        raise BadRequestError("Idempotency-Key header is required.")

    tenant_id = principal.active_organization_id
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"inv.trf.receive:{transfer_id}",
        raw_key=idempotency_key,
        payload={"transfer_id": str(transfer_id), "expected_version": expected_version},
    )
    if replay is not None:
        return StockTransferDetailRead.model_validate(replay.body)

    allow_negative, _ = await get_allow_negative_stock(session, tenant_id=tenant_id, for_share=True)
    trf = await _get_transfer(
        session, tenant_id=tenant_id, transfer_id=transfer_id, for_update=True
    )
    if trf.version != expected_version:
        raise ConflictError("Stock transfer was updated concurrently; refresh and retry.")
    if trf.status != TransferStatus.IN_TRANSIT.value:
        raise ConflictError("Only in-transit stock transfers can be received.")

    wh_map = await _lock_distinct_warehouses_for_share(
        session,
        tenant_id=tenant_id,
        wh_ids=(trf.source_warehouse_id, trf.destination_warehouse_id),
    )
    dst_wh = wh_map[trf.destination_warehouse_id]

    lines = list(
        (
            await session.execute(
                select(InvStockTransferLine)
                .where(
                    InvStockTransferLine.tenant_id == tenant_id,
                    InvStockTransferLine.transfer_id == trf.id,
                )
                .order_by(InvStockTransferLine.product_id.asc())
            )
        )
        .scalars()
        .all()
    )
    products = await require_good_products_for_share(
        session,
        tenant_id=tenant_id,
        product_ids=[ln.product_id for ln in lines],
        require_active=False,
    )
    balances = await ensure_and_lock_stock_balances(
        session,
        tenant_id=tenant_id,
        pairs=[(dst_wh.id, ln.product_id) for ln in lines],
    )

    now = datetime.now(UTC)
    for ln in lines:
        await apply_stock_movement(
            session,
            tenant_id=tenant_id,
            balance=balances[(dst_wh.id, ln.product_id)],
            warehouse=dst_wh,
            product=products[ln.product_id],
            movement_type=StockMovementType.TRANSFER_IN,
            quantity_delta=ln.quantity,
            allow_negative_stock=allow_negative,
            unit_cost=ln.unit_cost,
            currency=ln.currency,
            reference_type=StockReferenceType.TRANSFER,
            reference_id=trf.id,
            reference_number=trf.transfer_number,
            reason="Received inter-warehouse transfer",
            actor_user_id=principal.user_id,
            actor_membership_id=principal.membership_id,
            occurred_at=now,
        )

    trf.status = TransferStatus.RECEIVED.value
    trf.received_at = now
    trf.updated_at = now
    trf.version += 1
    trf.updated_by = principal.user_id
    await session.flush()
    await session.refresh(trf)

    detail = await _load_transfer_detail(session, tenant_id=tenant_id, transfer=trf)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="inventory.transfer.received",
        resource_type="inv_stock_transfer",
        resource_id=str(trf.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"transfer_number": trf.transfer_number, "status": trf.status},
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def cancel_transfer(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    transfer_id: UUID,
    expected_version: int,
    request: Request | None = None,
) -> StockTransferDetailRead:
    """Cancel a draft or in-transit transfer; restores source stock when in_transit."""
    tenant_id = principal.active_organization_id
    allow_negative, _ = await get_allow_negative_stock(session, tenant_id=tenant_id, for_share=True)
    trf = await _get_transfer(
        session, tenant_id=tenant_id, transfer_id=transfer_id, for_update=True
    )
    if trf.version != expected_version:
        raise ConflictError("Stock transfer was updated concurrently; refresh and retry.")
    if trf.status in (TransferStatus.RECEIVED.value, TransferStatus.CANCELLED.value):
        raise ConflictError("Received or already cancelled stock transfers cannot be cancelled.")

    was_in_transit = trf.status == TransferStatus.IN_TRANSIT.value
    now = datetime.now(UTC)

    if was_in_transit:
        src_wh = await get_warehouse(
            session, tenant_id=tenant_id, warehouse_id=trf.source_warehouse_id, for_share=True
        )
        lines = list(
            (
                await session.execute(
                    select(InvStockTransferLine)
                    .where(
                        InvStockTransferLine.tenant_id == tenant_id,
                        InvStockTransferLine.transfer_id == trf.id,
                    )
                    .order_by(InvStockTransferLine.product_id.asc())
                )
            )
            .scalars()
            .all()
        )
        products = await require_good_products_for_share(
            session,
            tenant_id=tenant_id,
            product_ids=[ln.product_id for ln in lines],
            require_active=False,
        )
        balances = await ensure_and_lock_stock_balances(
            session,
            tenant_id=tenant_id,
            pairs=[(src_wh.id, ln.product_id) for ln in lines],
        )
        for ln in lines:
            await apply_stock_movement(
                session,
                tenant_id=tenant_id,
                balance=balances[(src_wh.id, ln.product_id)],
                warehouse=src_wh,
                product=products[ln.product_id],
                movement_type=StockMovementType.ADJUSTMENT_IN,
                quantity_delta=ln.quantity,
                allow_negative_stock=allow_negative,
                unit_cost=ln.unit_cost,
                currency=ln.currency,
                reference_type=StockReferenceType.TRANSFER,
                reference_id=trf.id,
                reference_number=trf.transfer_number,
                reason="Transfer cancelled while in transit",
                actor_user_id=principal.user_id,
                actor_membership_id=principal.membership_id,
                occurred_at=now,
            )

    trf.status = TransferStatus.CANCELLED.value
    trf.cancelled_at = now
    trf.updated_at = now
    trf.version += 1
    trf.updated_by = principal.user_id
    await session.flush()
    await session.refresh(trf)

    detail = await _load_transfer_detail(session, tenant_id=tenant_id, transfer=trf)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="inventory.transfer.cancelled",
        resource_type="inv_stock_transfer",
        resource_id=str(trf.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "transfer_number": trf.transfer_number,
            "was_in_transit": was_in_transit,
        },
    )
    return detail
