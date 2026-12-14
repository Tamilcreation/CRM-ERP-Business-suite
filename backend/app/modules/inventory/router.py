"""API router for Sub-Phase 3A Inventory Core endpoints (`/api/v1/inventory/...`)."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.schemas import PaginatedMeta, PaginatedResponse
from app.core.database import get_db_session
from app.core.security import require_csrf_protection
from app.modules.authentication.dependencies import TenantPrincipalContext, require_permission
from app.modules.inventory.models import ReservationStatus, StockMovementType, TransferStatus
from app.modules.inventory.reservations_service import (
    get_reservation_detail,
    list_reservations,
    manual_release_reservation,
)
from app.modules.inventory.schemas import (
    StockAdjustmentCreate,
    StockAdjustmentResult,
    StockBalanceRead,
    StockLedgerRead,
    StockReorderPointUpdate,
    StockReservationRead,
    StockReservationReleaseRequest,
    StockTransferActionRequest,
    StockTransferCreate,
    StockTransferDetailRead,
    StockTransferRead,
    StockTransferUpdate,
    WarehouseCreate,
    WarehouseRead,
    WarehouseUpdate,
)
from app.modules.inventory.stock_service import (
    create_stock_adjustment,
    export_stock_balances_csv,
    export_stock_ledger_csv,
    list_stock_balances,
    list_stock_ledger,
    update_reorder_point,
)
from app.modules.inventory.transfers_service import (
    cancel_transfer,
    create_transfer,
    dispatch_transfer,
    get_transfer_detail,
    list_transfers,
    receive_transfer,
    update_transfer,
)
from app.modules.inventory.warehouses_service import (
    create_warehouse,
    delete_warehouse,
    get_warehouse,
    list_warehouses,
    update_warehouse,
)

router = APIRouter(prefix="/inventory", tags=["Inventory"])


# --- Warehouses ---


@router.get("/warehouses", response_model=PaginatedResponse[WarehouseRead])
async def get_warehouses(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    is_active: bool | None = None,
    branch_id: UUID | None = None,
    q: str | None = Query(default=None, max_length=200),
    principal: TenantPrincipalContext = Depends(require_permission("inventory:warehouses:read")),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[WarehouseRead]:
    items, total = await list_warehouses(
        db,
        tenant_id=principal.active_organization_id,
        limit=limit,
        offset=offset,
        is_active=is_active,
        branch_id=branch_id,
        q=q,
    )
    return PaginatedResponse(
        items=items,
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.post(
    "/warehouses",
    response_model=WarehouseRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_warehouse(
    payload: WarehouseCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("inventory:warehouses:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> WarehouseRead:
    result = await create_warehouse(
        db,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.get("/warehouses/{warehouse_id}", response_model=WarehouseRead)
async def get_warehouse_by_id(
    warehouse_id: UUID,
    principal: TenantPrincipalContext = Depends(require_permission("inventory:warehouses:read")),
    db: AsyncSession = Depends(get_db_session),
) -> WarehouseRead:
    wh = await get_warehouse(
        db,
        tenant_id=principal.active_organization_id,
        warehouse_id=warehouse_id,
    )
    return WarehouseRead.model_validate(wh)


@router.patch(
    "/warehouses/{warehouse_id}",
    response_model=WarehouseRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_warehouse(
    warehouse_id: UUID,
    payload: WarehouseUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("inventory:warehouses:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> WarehouseRead:
    result = await update_warehouse(
        db,
        principal=principal,
        warehouse_id=warehouse_id,
        payload=payload,
        request=request,
    )
    await db.commit()
    return result


@router.delete(
    "/warehouses/{warehouse_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_warehouse(
    warehouse_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("inventory:warehouses:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_warehouse(
        db,
        principal=principal,
        warehouse_id=warehouse_id,
        request=request,
    )
    await db.commit()


# --- Stock Balances, Reorder Points, Ledger & Adjustments ---


@router.get("/stock", response_model=PaginatedResponse[StockBalanceRead])
async def get_stock_balances(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    warehouse_id: UUID | None = None,
    product_id: UUID | None = None,
    low_stock_only: bool = False,
    q: str | None = Query(default=None, max_length=200),
    principal: TenantPrincipalContext = Depends(require_permission("inventory:stock:read")),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[StockBalanceRead]:
    items, total = await list_stock_balances(
        db,
        tenant_id=principal.active_organization_id,
        limit=limit,
        offset=offset,
        warehouse_id=warehouse_id,
        product_id=product_id,
        low_stock_only=low_stock_only,
        q=q,
    )
    return PaginatedResponse(
        items=items,
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.get("/stock/export")
async def export_stock_balances(
    request: Request,
    warehouse_id: UUID | None = None,
    product_id: UUID | None = None,
    low_stock_only: bool = False,
    q: str | None = Query(default=None, max_length=200),
    principal: TenantPrincipalContext = Depends(require_permission("inventory:stock:export")),
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    csv_body = await export_stock_balances_csv(
        db,
        principal=principal,
        warehouse_id=warehouse_id,
        product_id=product_id,
        low_stock_only=low_stock_only,
        q=q,
        request=request,
    )
    await db.commit()
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="inventory-stock.csv"'},
    )


@router.patch(
    "/stock/{balance_id}/reorder-point",
    response_model=StockBalanceRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_reorder_point(
    balance_id: UUID,
    payload: StockReorderPointUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("inventory:stock:adjust")),
    db: AsyncSession = Depends(get_db_session),
) -> StockBalanceRead:
    result = await update_reorder_point(
        db,
        principal=principal,
        balance_id=balance_id,
        payload=payload,
        request=request,
    )
    await db.commit()
    return result


@router.get("/ledger", response_model=PaginatedResponse[StockLedgerRead])
async def get_stock_ledger(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    warehouse_id: UUID | None = None,
    product_id: UUID | None = None,
    movement_type: StockMovementType | None = None,
    from_dt: datetime | None = None,
    to_dt: datetime | None = None,
    principal: TenantPrincipalContext = Depends(require_permission("inventory:stock:read")),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[StockLedgerRead]:
    items, total = await list_stock_ledger(
        db,
        tenant_id=principal.active_organization_id,
        limit=limit,
        offset=offset,
        warehouse_id=warehouse_id,
        product_id=product_id,
        movement_type=movement_type.value if movement_type else None,
        from_dt=from_dt,
        to_dt=to_dt,
    )
    return PaginatedResponse(
        items=items,
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.get("/ledger/export")
async def export_stock_ledger(
    request: Request,
    warehouse_id: UUID | None = None,
    product_id: UUID | None = None,
    movement_type: StockMovementType | None = None,
    from_dt: datetime | None = None,
    to_dt: datetime | None = None,
    principal: TenantPrincipalContext = Depends(require_permission("inventory:stock:export")),
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    csv_body = await export_stock_ledger_csv(
        db,
        principal=principal,
        warehouse_id=warehouse_id,
        product_id=product_id,
        movement_type=movement_type.value if movement_type else None,
        from_dt=from_dt,
        to_dt=to_dt,
        request=request,
    )
    await db.commit()
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="inventory-ledger.csv"'},
    )


@router.post(
    "/adjustments",
    response_model=StockAdjustmentResult,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_stock_adjustment(
    payload: StockAdjustmentCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("inventory:stock:adjust")),
    db: AsyncSession = Depends(get_db_session),
) -> StockAdjustmentResult:
    result = await create_stock_adjustment(
        db,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


# --- Inter-Warehouse Transfers ---


@router.get("/transfers", response_model=PaginatedResponse[StockTransferRead])
async def get_transfers(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    transfer_status: TransferStatus | None = Query(default=None, alias="status"),
    source_warehouse_id: UUID | None = None,
    destination_warehouse_id: UUID | None = None,
    q: str | None = Query(default=None, max_length=200),
    principal: TenantPrincipalContext = Depends(require_permission("inventory:transfers:read")),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[StockTransferRead]:
    items, total = await list_transfers(
        db,
        tenant_id=principal.active_organization_id,
        limit=limit,
        offset=offset,
        status=transfer_status.value if transfer_status else None,
        source_warehouse_id=source_warehouse_id,
        destination_warehouse_id=destination_warehouse_id,
        q=q,
    )
    return PaginatedResponse(
        items=items,
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.post(
    "/transfers",
    response_model=StockTransferDetailRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_transfer(
    payload: StockTransferCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("inventory:transfers:create")),
    db: AsyncSession = Depends(get_db_session),
) -> StockTransferDetailRead:
    result = await create_transfer(
        db,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.get("/transfers/{transfer_id}", response_model=StockTransferDetailRead)
async def get_transfer_by_id(
    transfer_id: UUID,
    principal: TenantPrincipalContext = Depends(require_permission("inventory:transfers:read")),
    db: AsyncSession = Depends(get_db_session),
) -> StockTransferDetailRead:
    return await get_transfer_detail(
        db,
        tenant_id=principal.active_organization_id,
        transfer_id=transfer_id,
    )


@router.patch(
    "/transfers/{transfer_id}",
    response_model=StockTransferDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_transfer(
    transfer_id: UUID,
    payload: StockTransferUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("inventory:transfers:create")),
    db: AsyncSession = Depends(get_db_session),
) -> StockTransferDetailRead:
    result = await update_transfer(
        db,
        principal=principal,
        transfer_id=transfer_id,
        payload=payload,
        request=request,
    )
    await db.commit()
    return result


@router.post(
    "/transfers/{transfer_id}/dispatch",
    response_model=StockTransferDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_dispatch_transfer(
    transfer_id: UUID,
    payload: StockTransferActionRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("inventory:transfers:dispatch")),
    db: AsyncSession = Depends(get_db_session),
) -> StockTransferDetailRead:
    result = await dispatch_transfer(
        db,
        principal=principal,
        transfer_id=transfer_id,
        expected_version=payload.expected_version,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.post(
    "/transfers/{transfer_id}/receive",
    response_model=StockTransferDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_receive_transfer(
    transfer_id: UUID,
    payload: StockTransferActionRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("inventory:transfers:receive")),
    db: AsyncSession = Depends(get_db_session),
) -> StockTransferDetailRead:
    result = await receive_transfer(
        db,
        principal=principal,
        transfer_id=transfer_id,
        expected_version=payload.expected_version,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.post(
    "/transfers/{transfer_id}/cancel",
    response_model=StockTransferDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_cancel_transfer(
    transfer_id: UUID,
    payload: StockTransferActionRequest,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("inventory:transfers:cancel")),
    db: AsyncSession = Depends(get_db_session),
) -> StockTransferDetailRead:
    result = await cancel_transfer(
        db,
        principal=principal,
        transfer_id=transfer_id,
        expected_version=payload.expected_version,
        request=request,
    )
    await db.commit()
    return result


# --- Reservations ---


@router.get("/reservations", response_model=PaginatedResponse[StockReservationRead])
async def get_reservations(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    order_id: UUID | None = None,
    warehouse_id: UUID | None = None,
    product_id: UUID | None = None,
    res_status: ReservationStatus | None = Query(default=None, alias="status"),
    principal: TenantPrincipalContext = Depends(require_permission("inventory:reservations:read")),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[StockReservationRead]:
    items, total = await list_reservations(
        db,
        principal=principal,
        limit=limit,
        offset=offset,
        order_id=order_id,
        warehouse_id=warehouse_id,
        product_id=product_id,
        status=res_status.value if res_status else None,
    )
    return PaginatedResponse(
        items=items,
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.get("/reservations/{reservation_id}", response_model=StockReservationRead)
async def get_reservation_by_id(
    reservation_id: UUID,
    principal: TenantPrincipalContext = Depends(require_permission("inventory:reservations:read")),
    db: AsyncSession = Depends(get_db_session),
) -> StockReservationRead:
    return await get_reservation_detail(
        db,
        principal=principal,
        reservation_id=reservation_id,
    )


@router.post(
    "/reservations/{reservation_id}/release",
    response_model=StockReservationRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_release_reservation(
    reservation_id: UUID,
    payload: StockReservationReleaseRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(
        require_permission("inventory:reservations:manage")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> StockReservationRead:
    result = await manual_release_reservation(
        db,
        principal=principal,
        reservation_id=reservation_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result
