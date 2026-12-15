"""API router for Sub-Phase 3B Procurement endpoints (`/api/v1/procurement/...`)."""

from uuid import UUID

from app.common.schemas import PaginatedMeta, PaginatedResponse
from app.core.database import get_db_session
from app.core.exceptions import ForbiddenError
from app.core.security import require_csrf_protection
from app.modules.authentication.dependencies import (
    TenantPrincipalContext,
    require_any_permission,
    require_permission,
)
from app.modules.procurement.models import (
    GoodsReceiptStatus,
    PurchaseOrderStatus,
    RequisitionStatus,
)
from app.modules.procurement.orders_service import (
    approve_purchase_order,
    cancel_purchase_order,
    close_purchase_order,
    convert_requisition_to_po,
    create_purchase_order,
    delete_purchase_order,
    export_purchase_orders_csv,
    get_purchase_order_detail,
    list_purchase_orders,
    send_purchase_order,
    update_purchase_order,
)
from app.modules.procurement.receipts_service import (
    create_goods_receipt,
    delete_goods_receipt,
    export_goods_receipts_csv,
    get_goods_receipt_detail,
    list_goods_receipts,
    post_goods_receipt,
    reverse_goods_receipt,
    update_goods_receipt,
)
from app.modules.procurement.requisitions_service import (
    approve_requisition,
    create_requisition,
    delete_requisition,
    get_requisition_detail,
    list_requisitions,
    reject_requisition,
    submit_requisition,
    update_requisition,
)
from app.modules.procurement.schemas import (
    GoodsReceiptCreate,
    GoodsReceiptDetailRead,
    GoodsReceiptRead,
    GoodsReceiptReverseRequest,
    GoodsReceiptUpdate,
    ProcurementVersionActionRequest,
    PurchaseOrderCreate,
    PurchaseOrderDetailRead,
    PurchaseOrderRead,
    PurchaseOrderReasonActionRequest,
    PurchaseOrderUpdate,
    PurchaseRequisitionConvertRequest,
    PurchaseRequisitionCreate,
    PurchaseRequisitionDetailRead,
    PurchaseRequisitionRead,
    PurchaseRequisitionRejectRequest,
    PurchaseRequisitionUpdate,
    SupplierCreate,
    SupplierRead,
    SupplierUpdate,
)
from app.modules.procurement.suppliers_service import (
    create_supplier,
    delete_supplier,
    export_suppliers_csv,
    get_supplier,
    list_suppliers,
    update_supplier,
)
from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/procurement", tags=["Procurement"])


async def _require_convert_pr_to_po(
    principal: TenantPrincipalContext = Depends(
        require_permission("procurement:requisitions:convert")
    ),
) -> TenantPrincipalContext:
    """Require both `procurement:requisitions:convert` and `procurement:orders:create`."""
    if "procurement:orders:create" not in principal.permissions:
        raise ForbiddenError("Missing permission: procurement:orders:create")
    return principal


# --- Suppliers ---


@router.get("/suppliers", response_model=PaginatedResponse[SupplierRead])
async def get_suppliers(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    is_active: bool | None = None,
    currency: str | None = Query(default=None, min_length=3, max_length=3),
    q: str | None = Query(default=None, max_length=200),
    principal: TenantPrincipalContext = Depends(require_permission("procurement:suppliers:read")),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[SupplierRead]:
    items, total = await list_suppliers(
        db,
        tenant_id=principal.active_organization_id,
        limit=limit,
        offset=offset,
        is_active=is_active,
        currency=currency,
        q=q,
    )
    return PaginatedResponse(
        items=items,
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.get("/suppliers/export")
async def get_suppliers_export(
    request: Request,
    is_active: bool | None = None,
    currency: str | None = Query(default=None, min_length=3, max_length=3),
    q: str | None = Query(default=None, max_length=200),
    principal: TenantPrincipalContext = Depends(require_permission("procurement:suppliers:export")),
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    csv_body = await export_suppliers_csv(
        db,
        principal=principal,
        is_active=is_active,
        currency=currency,
        q=q,
        request=request,
    )
    await db.commit()
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="procurement-suppliers.csv"'},
    )


@router.post(
    "/suppliers",
    response_model=SupplierRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_supplier(
    payload: SupplierCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("procurement:suppliers:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> SupplierRead:
    result = await create_supplier(
        db,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.get("/suppliers/{supplier_id}", response_model=SupplierRead)
async def get_supplier_by_id(
    supplier_id: UUID,
    principal: TenantPrincipalContext = Depends(require_permission("procurement:suppliers:read")),
    db: AsyncSession = Depends(get_db_session),
) -> SupplierRead:
    return await get_supplier(
        db, tenant_id=principal.active_organization_id, supplier_id=supplier_id
    )


@router.patch(
    "/suppliers/{supplier_id}",
    response_model=SupplierRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_supplier(
    supplier_id: UUID,
    payload: SupplierUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("procurement:suppliers:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> SupplierRead:
    result = await update_supplier(
        db,
        principal=principal,
        supplier_id=supplier_id,
        payload=payload,
        request=request,
    )
    await db.commit()
    return result


@router.delete(
    "/suppliers/{supplier_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_supplier(
    supplier_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("procurement:suppliers:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_supplier(
        db,
        principal=principal,
        supplier_id=supplier_id,
        request=request,
    )
    await db.commit()


# --- Purchase Requisitions ---


@router.get("/requisitions", response_model=PaginatedResponse[PurchaseRequisitionRead])
async def get_requisitions(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    requisition_status: RequisitionStatus | None = Query(default=None, alias="status"),
    warehouse_id: UUID | None = None,
    requester_membership_id: UUID | None = None,
    q: str | None = Query(default=None, max_length=200),
    principal: TenantPrincipalContext = Depends(
        require_any_permission("procurement:requisitions:read", "procurement:requisitions:read_all")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[PurchaseRequisitionRead]:
    items, total = await list_requisitions(
        db,
        principal=principal,
        limit=limit,
        offset=offset,
        status_filter=requisition_status.value if requisition_status else None,
        warehouse_id=warehouse_id,
        requester_membership_id=requester_membership_id,
        q=q,
    )
    return PaginatedResponse(
        items=items,
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.post(
    "/requisitions",
    response_model=PurchaseRequisitionDetailRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_requisition(
    payload: PurchaseRequisitionCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(
        require_permission("procurement:requisitions:create")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> PurchaseRequisitionDetailRead:
    result = await create_requisition(
        db,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.get("/requisitions/{pr_id}", response_model=PurchaseRequisitionDetailRead)
async def get_requisition_by_id(
    pr_id: UUID,
    principal: TenantPrincipalContext = Depends(
        require_any_permission("procurement:requisitions:read", "procurement:requisitions:read_all")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> PurchaseRequisitionDetailRead:
    return await get_requisition_detail(db, principal=principal, pr_id=pr_id)


@router.patch(
    "/requisitions/{pr_id}",
    response_model=PurchaseRequisitionDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_requisition(
    pr_id: UUID,
    payload: PurchaseRequisitionUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(
        require_permission("procurement:requisitions:update")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> PurchaseRequisitionDetailRead:
    result = await update_requisition(
        db,
        principal=principal,
        pr_id=pr_id,
        payload=payload,
        request=request,
    )
    await db.commit()
    return result


@router.delete(
    "/requisitions/{pr_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_requisition(
    pr_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(
        require_permission("procurement:requisitions:update")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_requisition(
        db,
        principal=principal,
        pr_id=pr_id,
        request=request,
    )
    await db.commit()


@router.post(
    "/requisitions/{pr_id}/submit",
    response_model=PurchaseRequisitionDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_submit_requisition(
    pr_id: UUID,
    payload: ProcurementVersionActionRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(
        require_permission("procurement:requisitions:submit")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> PurchaseRequisitionDetailRead:
    result = await submit_requisition(
        db,
        principal=principal,
        pr_id=pr_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.post(
    "/requisitions/{pr_id}/approve",
    response_model=PurchaseRequisitionDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_approve_requisition(
    pr_id: UUID,
    payload: ProcurementVersionActionRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(
        require_permission("procurement:requisitions:approve")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> PurchaseRequisitionDetailRead:
    result = await approve_requisition(
        db,
        principal=principal,
        pr_id=pr_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.post(
    "/requisitions/{pr_id}/reject",
    response_model=PurchaseRequisitionDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_reject_requisition(
    pr_id: UUID,
    payload: PurchaseRequisitionRejectRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(
        require_permission("procurement:requisitions:reject")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> PurchaseRequisitionDetailRead:
    result = await reject_requisition(
        db,
        principal=principal,
        pr_id=pr_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.post(
    "/requisitions/{pr_id}/convert-to-po",
    response_model=PurchaseOrderDetailRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_convert_requisition_to_po(
    pr_id: UUID,
    payload: PurchaseRequisitionConvertRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(_require_convert_pr_to_po),
    db: AsyncSession = Depends(get_db_session),
) -> PurchaseOrderDetailRead:
    result = await convert_requisition_to_po(
        db,
        principal=principal,
        pr_id=pr_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


# --- Purchase Orders ---


@router.get("/orders", response_model=PaginatedResponse[PurchaseOrderRead])
async def get_purchase_orders(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    order_status: PurchaseOrderStatus | None = Query(default=None, alias="status"),
    supplier_id: UUID | None = None,
    warehouse_id: UUID | None = None,
    q: str | None = Query(default=None, max_length=200),
    principal: TenantPrincipalContext = Depends(
        require_any_permission("procurement:orders:read", "procurement:orders:read_all")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[PurchaseOrderRead]:
    items, total = await list_purchase_orders(
        db,
        principal=principal,
        limit=limit,
        offset=offset,
        status_filter=order_status.value if order_status else None,
        supplier_id=supplier_id,
        warehouse_id=warehouse_id,
        q=q,
    )
    return PaginatedResponse(
        items=items,
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.get("/orders/export")
async def get_purchase_orders_export(
    request: Request,
    order_status: PurchaseOrderStatus | None = Query(default=None, alias="status"),
    supplier_id: UUID | None = None,
    warehouse_id: UUID | None = None,
    q: str | None = Query(default=None, max_length=200),
    principal: TenantPrincipalContext = Depends(require_permission("procurement:orders:export")),
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    csv_body = await export_purchase_orders_csv(
        db,
        principal=principal,
        status_filter=order_status.value if order_status else None,
        supplier_id=supplier_id,
        warehouse_id=warehouse_id,
        q=q,
        request=request,
    )
    await db.commit()
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="procurement-orders.csv"'},
    )


@router.post(
    "/orders",
    response_model=PurchaseOrderDetailRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_purchase_order(
    payload: PurchaseOrderCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("procurement:orders:create")),
    db: AsyncSession = Depends(get_db_session),
) -> PurchaseOrderDetailRead:
    result = await create_purchase_order(
        db,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.get("/orders/{po_id}", response_model=PurchaseOrderDetailRead)
async def get_purchase_order_by_id(
    po_id: UUID,
    principal: TenantPrincipalContext = Depends(
        require_any_permission("procurement:orders:read", "procurement:orders:read_all")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> PurchaseOrderDetailRead:
    return await get_purchase_order_detail(db, principal=principal, po_id=po_id)


@router.patch(
    "/orders/{po_id}",
    response_model=PurchaseOrderDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_purchase_order(
    po_id: UUID,
    payload: PurchaseOrderUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("procurement:orders:update")),
    db: AsyncSession = Depends(get_db_session),
) -> PurchaseOrderDetailRead:
    result = await update_purchase_order(
        db,
        principal=principal,
        po_id=po_id,
        payload=payload,
        request=request,
    )
    await db.commit()
    return result


@router.delete(
    "/orders/{po_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_purchase_order(
    po_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("procurement:orders:update")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_purchase_order(
        db,
        principal=principal,
        po_id=po_id,
        request=request,
    )
    await db.commit()


@router.post(
    "/orders/{po_id}/approve",
    response_model=PurchaseOrderDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_approve_purchase_order(
    po_id: UUID,
    payload: ProcurementVersionActionRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("procurement:orders:approve")),
    db: AsyncSession = Depends(get_db_session),
) -> PurchaseOrderDetailRead:
    result = await approve_purchase_order(
        db,
        principal=principal,
        po_id=po_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.post(
    "/orders/{po_id}/send",
    response_model=PurchaseOrderDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_send_purchase_order(
    po_id: UUID,
    payload: ProcurementVersionActionRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("procurement:orders:send")),
    db: AsyncSession = Depends(get_db_session),
) -> PurchaseOrderDetailRead:
    result = await send_purchase_order(
        db,
        principal=principal,
        po_id=po_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.post(
    "/orders/{po_id}/cancel",
    response_model=PurchaseOrderDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_cancel_purchase_order(
    po_id: UUID,
    payload: PurchaseOrderReasonActionRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("procurement:orders:cancel")),
    db: AsyncSession = Depends(get_db_session),
) -> PurchaseOrderDetailRead:
    result = await cancel_purchase_order(
        db,
        principal=principal,
        po_id=po_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.post(
    "/orders/{po_id}/close",
    response_model=PurchaseOrderDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_close_purchase_order(
    po_id: UUID,
    payload: PurchaseOrderReasonActionRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("procurement:orders:close")),
    db: AsyncSession = Depends(get_db_session),
) -> PurchaseOrderDetailRead:
    result = await close_purchase_order(
        db,
        principal=principal,
        po_id=po_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


# --- Goods Receipts & Return-to-Supplier Reversals ---


@router.get("/receipts", response_model=PaginatedResponse[GoodsReceiptRead])
async def get_goods_receipts(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    receipt_status: GoodsReceiptStatus | None = Query(default=None, alias="status"),
    purchase_order_id: UUID | None = None,
    supplier_id: UUID | None = None,
    warehouse_id: UUID | None = None,
    q: str | None = Query(default=None, max_length=200),
    principal: TenantPrincipalContext = Depends(require_permission("procurement:receipts:read")),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[GoodsReceiptRead]:
    items, total = await list_goods_receipts(
        db,
        principal=principal,
        limit=limit,
        offset=offset,
        status_filter=receipt_status.value if receipt_status else None,
        purchase_order_id=purchase_order_id,
        supplier_id=supplier_id,
        warehouse_id=warehouse_id,
        q=q,
    )
    return PaginatedResponse(
        items=items,
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.get("/receipts/export")
async def get_goods_receipts_export(
    request: Request,
    receipt_status: GoodsReceiptStatus | None = Query(default=None, alias="status"),
    purchase_order_id: UUID | None = None,
    supplier_id: UUID | None = None,
    warehouse_id: UUID | None = None,
    q: str | None = Query(default=None, max_length=200),
    principal: TenantPrincipalContext = Depends(require_permission("procurement:receipts:export")),
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    csv_body = await export_goods_receipts_csv(
        db,
        principal=principal,
        status_filter=receipt_status.value if receipt_status else None,
        purchase_order_id=purchase_order_id,
        supplier_id=supplier_id,
        warehouse_id=warehouse_id,
        q=q,
        request=request,
    )
    await db.commit()
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="procurement-receipts.csv"'},
    )


@router.post(
    "/receipts",
    response_model=GoodsReceiptDetailRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_create_goods_receipt(
    payload: GoodsReceiptCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("procurement:receipts:create")),
    db: AsyncSession = Depends(get_db_session),
) -> GoodsReceiptDetailRead:
    result = await create_goods_receipt(
        db,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.get("/receipts/{grn_id}", response_model=GoodsReceiptDetailRead)
async def get_goods_receipt_by_id(
    grn_id: UUID,
    principal: TenantPrincipalContext = Depends(require_permission("procurement:receipts:read")),
    db: AsyncSession = Depends(get_db_session),
) -> GoodsReceiptDetailRead:
    return await get_goods_receipt_detail(db, principal=principal, grn_id=grn_id)


@router.patch(
    "/receipts/{grn_id}",
    response_model=GoodsReceiptDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_goods_receipt(
    grn_id: UUID,
    payload: GoodsReceiptUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("procurement:receipts:create")),
    db: AsyncSession = Depends(get_db_session),
) -> GoodsReceiptDetailRead:
    result = await update_goods_receipt(
        db,
        principal=principal,
        grn_id=grn_id,
        payload=payload,
        request=request,
    )
    await db.commit()
    return result


@router.delete(
    "/receipts/{grn_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_goods_receipt(
    grn_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("procurement:receipts:create")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_goods_receipt(
        db,
        principal=principal,
        grn_id=grn_id,
        request=request,
    )
    await db.commit()


@router.post(
    "/receipts/{grn_id}/post",
    response_model=GoodsReceiptDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_confirm_goods_receipt(
    grn_id: UUID,
    payload: ProcurementVersionActionRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("procurement:receipts:post")),
    db: AsyncSession = Depends(get_db_session),
) -> GoodsReceiptDetailRead:
    result = await post_goods_receipt(
        db,
        principal=principal,
        grn_id=grn_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.post(
    "/receipts/{grn_id}/reverse",
    response_model=GoodsReceiptDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_reverse_goods_receipt(
    grn_id: UUID,
    payload: GoodsReceiptReverseRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("procurement:receipts:reverse")),
    db: AsyncSession = Depends(get_db_session),
) -> GoodsReceiptDetailRead:
    result = await reverse_goods_receipt(
        db,
        principal=principal,
        grn_id=grn_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result
