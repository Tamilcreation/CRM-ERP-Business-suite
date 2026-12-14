"""Service layer for sales order stock reservations and non-disclosing shortfall checks."""

from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import Request
from sqlalchemy import Select, and_, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.inventory.common import (
    get_allow_negative_stock,
    quantize_qty,
    require_good_products_for_share,
)
from app.modules.inventory.models import (
    InvStockReservation,
    InvWarehouse,
    ReservationStatus,
)
from app.modules.inventory.schemas import StockReservationRead, StockReservationReleaseRequest
from app.modules.inventory.stock_service import ensure_and_lock_stock_balances
from app.modules.inventory.warehouses_service import get_warehouse
from app.modules.sales.common import apply_sales_document_visibility_filter
from app.modules.sales.models import ProductType, SalesOrder, SalesProduct


def _apply_order_reservation_visibility(
    stmt: Select[Any],
    principal: TenantPrincipalContext,
) -> Select[Any]:
    """Filter reservation queries to Sales Orders visible to the caller."""
    if (
        "sales:orders:read" not in principal.permissions
        and "sales:orders:read_all" not in principal.permissions
    ):
        return stmt.where(literal(False))
    return apply_sales_document_visibility_filter(
        stmt,
        SalesOrder,
        principal,
        read_all_permission="sales:orders:read_all",
    )


def _reservation_base_query(
    *,
    tenant_id: UUID,
    principal: TenantPrincipalContext,
) -> Select[tuple[InvStockReservation, SalesOrder, InvWarehouse, SalesProduct]]:
    stmt = (
        select(InvStockReservation, SalesOrder, InvWarehouse, SalesProduct)
        .join(
            SalesOrder,
            and_(
                SalesOrder.tenant_id == InvStockReservation.tenant_id,
                SalesOrder.id == InvStockReservation.order_id,
                SalesOrder.deleted_at.is_(None),
            ),
        )
        .join(
            InvWarehouse,
            and_(
                InvWarehouse.tenant_id == InvStockReservation.tenant_id,
                InvWarehouse.id == InvStockReservation.warehouse_id,
            ),
        )
        .join(
            SalesProduct,
            and_(
                SalesProduct.tenant_id == InvStockReservation.tenant_id,
                SalesProduct.id == InvStockReservation.product_id,
            ),
        )
        .where(
            InvStockReservation.tenant_id == tenant_id,
            InvStockReservation.deleted_at.is_(None),
        )
    )
    return _apply_order_reservation_visibility(stmt, principal)


async def _resolve_target_warehouse(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    warehouse_id: UUID | None,
) -> InvWarehouse:
    if warehouse_id is not None:
        wh = await get_warehouse(
            session, tenant_id=tenant_id, warehouse_id=warehouse_id, for_share=True
        )
        if not wh.is_active:
            raise ConflictError(f"Warehouse '{wh.code}' is inactive.")
        return wh

    stmt = select(InvWarehouse).where(
        InvWarehouse.tenant_id == tenant_id,
        InvWarehouse.is_default.is_(True),
        InvWarehouse.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    default_wh = (await session.execute(stmt)).scalar_one_or_none()
    if default_wh is None or not default_wh.is_active:
        raise ConflictError(
            "No active default warehouse is configured for stock reservation."
        )
    return default_wh


async def reserve_stock_for_confirmed_order(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    order_id: UUID,
    order_number: str,
    lines: Sequence[tuple[UUID, UUID | None, Decimal]],
    warehouse_id: UUID | None = None,
    actor_user_id: UUID | None = None,
    actor_membership_id: UUID | None = None,
    request: Request | None = None,
) -> list[InvStockReservation]:
    """Synchronously reserve `good` order lines in one ACID transaction."""
    target_wh: InvWarehouse | None = None
    if warehouse_id is not None:
        # Validate explicit warehouse even if order has only service lines
        target_wh = await _resolve_target_warehouse(
            session, tenant_id=tenant_id, warehouse_id=warehouse_id
        )

    catalog_lines = [
        (line_id, prod_id, qty)
        for line_id, prod_id, qty in lines
        if prod_id is not None
    ]
    if not catalog_lines:
        return []

    prod_ids = sorted({prod_id for _, prod_id, _ in catalog_lines}, key=str)
    prod_stmt = (
        select(SalesProduct)
        .where(
            SalesProduct.tenant_id == tenant_id,
            SalesProduct.id.in_(prod_ids),
            SalesProduct.deleted_at.is_(None),
        )
        .order_by(SalesProduct.id.asc())
    )
    if session.get_bind().dialect.name == "postgresql":
        prod_stmt = prod_stmt.with_for_update(read=True)
    products_by_id = {
        p.id: p for p in (await session.execute(prod_stmt)).scalars().all()
    }

    good_lines = [
        (line_id, prod_id, quantize_qty(qty))
        for line_id, prod_id, qty in catalog_lines
        if prod_id in products_by_id
        and products_by_id[prod_id].product_type == ProductType.GOOD.value
    ]
    if not good_lines:
        return []

    allow_negative, _ = await get_allow_negative_stock(session, tenant_id=tenant_id, for_share=True)
    if target_wh is None:
        target_wh = await _resolve_target_warehouse(
            session, tenant_id=tenant_id, warehouse_id=None
        )

    good_product_ids = sorted({prod_id for _, prod_id, _ in good_lines}, key=str)
    balances = await ensure_and_lock_stock_balances(
        session,
        tenant_id=tenant_id,
        pairs=[(target_wh.id, pid) for pid in good_product_ids],
    )

    required_by_product: dict[UUID, Decimal] = defaultdict(lambda: Decimal("0.0000"))
    for _, pid, qty in good_lines:
        required_by_product[pid] = quantize_qty(required_by_product[pid] + qty)

    if not allow_negative:
        shortages: list[dict[str, str]] = []
        for pid in good_product_ids:
            bal = balances[(target_wh.id, pid)]
            available = quantize_qty(bal.on_hand_qty - bal.reserved_qty)
            required = required_by_product[pid]
            if available < required:
                shortfall = quantize_qty(required - available)
                shortages.append(
                    {
                        "product_id": str(pid),
                        "sku": products_by_id[pid].sku,
                        "warehouse_code": target_wh.code,
                        "required_qty": str(required),
                        "available_qty": str(available),
                        "shortfall_qty": str(shortfall),
                    }
                )
        if shortages:
            summary = ", ".join(
                f"{item['sku']} (required {item['required_qty']}, "
                f"available {item['available_qty']}, short {item['shortfall_qty']})"
                for item in shortages
            )
            raise ConflictError(
                f"Insufficient available stock in warehouse '{target_wh.code}': {summary}.",
                details={"shortages": shortages},
            )

    for pid in good_product_ids:
        bal = balances[(target_wh.id, pid)]
        bal.reserved_qty = quantize_qty(bal.reserved_qty + required_by_product[pid])
        bal.version += 1

    reservations: list[InvStockReservation] = []
    for line_id, pid, qty in good_lines:
        res = InvStockReservation(
            tenant_id=tenant_id,
            order_id=order_id,
            order_line_id=line_id,
            warehouse_id=target_wh.id,
            product_id=pid,
            reserved_qty=qty,
            status=ReservationStatus.ACTIVE.value,
            created_by=actor_user_id,
            updated_by=actor_user_id,
        )
        session.add(res)
        reservations.append(res)

    await session.flush()
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="inventory.reservation.created",
        resource_type="sales_order",
        resource_id=str(order_id),
        actor_user_id=actor_user_id,
        actor_membership_id=actor_membership_id,
        request=request,
        metadata={
            "order_number": order_number,
            "warehouse_code": target_wh.code,
            "reservation_count": len(reservations),
        },
    )
    return reservations


async def release_reservations_for_cancelled_order(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    order_id: UUID,
    order_number: str,
    actor_user_id: UUID | None = None,
    actor_membership_id: UUID | None = None,
    request: Request | None = None,
) -> int:
    """Release all active reservations held for a cancelled sales order."""
    active_res = list(
        (
            await session.execute(
                select(InvStockReservation)
                .where(
                    InvStockReservation.tenant_id == tenant_id,
                    InvStockReservation.order_id == order_id,
                    InvStockReservation.status == ReservationStatus.ACTIVE.value,
                    InvStockReservation.deleted_at.is_(None),
                )
                .order_by(InvStockReservation.id.asc())
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    if not active_res:
        return 0

    balances = await ensure_and_lock_stock_balances(
        session,
        tenant_id=tenant_id,
        pairs=[(res.warehouse_id, res.product_id) for res in active_res],
    )
    now = datetime.now(UTC)
    for res in active_res:
        bal = balances[(res.warehouse_id, res.product_id)]
        bal.reserved_qty = max(
            Decimal("0.0000"), quantize_qty(bal.reserved_qty - res.reserved_qty)
        )
        bal.version += 1
        res.status = ReservationStatus.RELEASED.value
        res.released_reason = "sales_order_cancelled"
        res.released_at = now
        res.version += 1
        res.updated_by = actor_user_id

    await session.flush()
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="inventory.reservation.released",
        resource_type="sales_order",
        resource_id=str(order_id),
        actor_user_id=actor_user_id,
        actor_membership_id=actor_membership_id,
        request=request,
        metadata={
            "order_number": order_number,
            "released_count": len(active_res),
            "released_reason": "sales_order_cancelled",
        },
    )
    return len(active_res)


def _to_reservation_read(
    res: InvStockReservation,
    order: SalesOrder,
    wh: InvWarehouse,
    prod: SalesProduct,
) -> StockReservationRead:
    return StockReservationRead(
        id=res.id,
        order_id=res.order_id,
        order_number=order.order_number,
        order_line_id=res.order_line_id,
        warehouse_id=res.warehouse_id,
        warehouse_code=wh.code,
        product_id=res.product_id,
        sku=prod.sku,
        product_name=prod.name,
        reserved_qty=res.reserved_qty,
        status=res.status,
        released_reason=res.released_reason,
        released_at=res.released_at,
        version=res.version,
        created_at=res.created_at,
        updated_at=res.updated_at,
    )


async def list_reservations(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    limit: int = 50,
    offset: int = 0,
    order_id: UUID | None = None,
    warehouse_id: UUID | None = None,
    product_id: UUID | None = None,
    status: str | None = None,
) -> tuple[list[StockReservationRead], int]:
    """List paginated stock reservations scoped to caller-visible sales orders."""
    base = _reservation_base_query(
        tenant_id=principal.active_organization_id,
        principal=principal,
    )
    if order_id is not None:
        base = base.where(InvStockReservation.order_id == order_id)
    if warehouse_id is not None:
        base = base.where(InvStockReservation.warehouse_id == warehouse_id)
    if product_id is not None:
        base = base.where(InvStockReservation.product_id == product_id)
    if status is not None:
        base = base.where(InvStockReservation.status == status)

    total = int(
        (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    )
    rows = (
        await session.execute(
            base.order_by(InvStockReservation.created_at.desc(), InvStockReservation.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return [
        _to_reservation_read(res, order, wh, prod) for res, order, wh, prod in rows
    ], total


async def get_reservation_detail(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    reservation_id: UUID,
) -> StockReservationRead:
    """Fetch a single reservation or raise 404 if missing or linked order is hidden."""
    stmt = _reservation_base_query(
        tenant_id=principal.active_organization_id,
        principal=principal,
    ).where(InvStockReservation.id == reservation_id)
    row = (await session.execute(stmt)).first()
    if row is None:
        raise NotFoundError("Stock reservation not found.")
    res, order, wh, prod = row
    return _to_reservation_read(res, order, wh, prod)


async def manual_release_reservation(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    reservation_id: UUID,
    payload: StockReservationReleaseRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> StockReservationRead:
    """Manually release an active reservation (Admin/Manager) with mandatory Idempotency-Key."""
    if not idempotency_key or not idempotency_key.strip():
        raise BadRequestError("Idempotency-Key header is required.")

    tenant_id = principal.active_organization_id
    # Enforce sales order visibility before touching idempotency or row locks
    await get_reservation_detail(session, principal=principal, reservation_id=reservation_id)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"inv.res.release:{reservation_id}",
        raw_key=idempotency_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        return StockReservationRead.model_validate(replay.body)

    res = (
        await session.execute(
            select(InvStockReservation)
            .where(
                InvStockReservation.tenant_id == tenant_id,
                InvStockReservation.id == reservation_id,
                InvStockReservation.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if res is None:
        raise NotFoundError("Stock reservation not found.")
    if res.version != payload.expected_version:
        raise ConflictError("Stock reservation was updated concurrently; refresh and retry.")
    if res.status != ReservationStatus.ACTIVE.value:
        raise ConflictError("Only active stock reservations can be released.")

    wh = await get_warehouse(
        session, tenant_id=tenant_id, warehouse_id=res.warehouse_id, for_share=True
    )
    prod = (
        await require_good_products_for_share(
            session, tenant_id=tenant_id, product_ids=[res.product_id], require_active=False
        )
    )[res.product_id]
    order = (
        await session.execute(
            select(SalesOrder).where(
                SalesOrder.tenant_id == tenant_id, SalesOrder.id == res.order_id
            )
        )
    ).scalar_one()

    balances = await ensure_and_lock_stock_balances(
        session, tenant_id=tenant_id, pairs=[(res.warehouse_id, res.product_id)]
    )
    bal = balances[(res.warehouse_id, res.product_id)]
    bal.reserved_qty = max(Decimal("0.0000"), quantize_qty(bal.reserved_qty - res.reserved_qty))
    bal.version += 1

    now = datetime.now(UTC)
    res.status = ReservationStatus.RELEASED.value
    res.released_reason = payload.reason
    res.released_at = now
    res.updated_at = now
    res.version += 1
    res.updated_by = principal.user_id
    await session.flush()
    await session.refresh(res)

    result = _to_reservation_read(res, order, wh, prod)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="inventory.reservation.released",
        resource_type="inv_stock_reservation",
        resource_id=str(res.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "order_number": order.order_number,
            "warehouse_code": wh.code,
            "sku": prod.sku,
            "reserved_qty": str(res.reserved_qty),
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=result.model_dump(mode="json"),
    )
    return result
