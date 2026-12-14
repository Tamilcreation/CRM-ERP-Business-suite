"""API router for Sub-Phase 2E Sales endpoints (`/api/v1/sales/...`)."""

from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.schemas import PaginatedMeta, PaginatedResponse
from app.core.database import get_db_session
from app.core.exceptions import ForbiddenError
from app.core.security import require_csrf_protection
from app.modules.authentication.dependencies import (
    TenantPrincipalContext,
    require_active_organization,
    require_any_permission,
    require_permission,
)
from app.modules.sales.catalog_service import (
    create_price_book,
    create_price_book_entry,
    create_product,
    delete_price_book,
    delete_price_book_entry,
    delete_product,
    get_price_book_detail,
    get_product,
    list_price_books,
    list_products,
    update_price_book,
    update_price_book_entry,
    update_product,
)
from app.modules.sales.models import (
    FulfillmentStatus,
    InvoicingStatus,
    ProductType,
    QuotationStatus,
    SalesOrderStatus,
)
from app.modules.sales.orders_service import (
    add_order_line,
    cancel_order,
    confirm_order,
    convert_quotation_to_order,
    create_order,
    delete_order,
    delete_order_line,
    get_order_detail,
    handoff_order_invoice,
    list_orders,
    update_order,
    update_order_line,
)
from app.modules.sales.ownership_service import bulk_reassign_sales_ownership
from app.modules.sales.pricing import resolve_product_price
from app.modules.sales.quotations_service import (
    accept_quotation,
    add_quotation_line,
    cancel_quotation,
    create_quotation,
    delete_quotation,
    delete_quotation_line,
    get_quotation_detail,
    list_quotations,
    reject_quotation,
    revise_quotation,
    send_quotation,
    update_quotation,
    update_quotation_line,
)
from app.modules.sales.schemas import (
    PriceBookCreate,
    PriceBookDetailRead,
    PriceBookEntryCreate,
    PriceBookEntryRead,
    PriceBookEntryUpdate,
    PriceBookRead,
    PriceBookUpdate,
    PriceResolveRead,
    ProductCreate,
    ProductRead,
    ProductUpdate,
    QuotationConvertToOrderRequest,
    QuotationCreate,
    QuotationDetailRead,
    QuotationLineInput,
    QuotationLineUpdate,
    QuotationRead,
    QuotationRejectRequest,
    QuotationReviseRequest,
    QuotationUpdate,
    QuotationVersionActionRequest,
    SalesOrderActionRequest,
    SalesOrderConfirmRequest,
    SalesOrderCreate,
    SalesOrderDetailRead,
    SalesOrderInvoiceHandoffRead,
    SalesOrderLineInput,
    SalesOrderLineUpdate,
    SalesOrderRead,
    SalesOrderUpdate,
    SalesOwnershipReassignRequest,
    SalesOwnershipReassignResponse,
)

router = APIRouter(prefix="/sales", tags=["Sales"])


async def _require_quote_convert_permissions(
    principal: TenantPrincipalContext = Depends(
        require_any_permission("sales:quotations:read", "sales:quotations:read_all")
    ),
) -> TenantPrincipalContext:
    """Require quotation visibility plus `sales:orders:create` for quote-to-order conversion."""
    if "sales:orders:create" not in principal.permissions:
        raise ForbiddenError("Missing permission: sales:orders:create")
    return principal


async def require_pricing_read_permissions(
    principal: TenantPrincipalContext = Depends(require_active_organization),
) -> TenantPrincipalContext:
    """Require both product and price book read permissions for `/sales/pricing/resolve`."""
    if (
        "sales:products:read" not in principal.permissions
        or "sales:price_books:read" not in principal.permissions
    ):
        raise ForbiddenError(
            "Both sales:products:read and sales:price_books:read permissions are required."
        )
    return principal


# --- Products ---


@router.get("/products", response_model=PaginatedResponse[ProductRead])
async def get_products(
    q: str | None = Query(default=None, max_length=200),
    is_active: bool | None = None,
    product_type: ProductType | None = None,
    currency: str | None = Query(default=None, max_length=8),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    principal: TenantPrincipalContext = Depends(require_permission("sales:products:read")),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[ProductRead]:
    items, total = await list_products(
        db,
        tenant_id=principal.active_organization_id,
        q=q,
        is_active=is_active,
        product_type=product_type,
        currency=currency,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=[ProductRead.model_validate(item) for item in items],
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.post(
    "/products",
    response_model=ProductRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_product(
    payload: ProductCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("sales:products:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> ProductRead:
    result = await create_product(
        db,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.get("/products/{product_id}", response_model=ProductRead)
async def get_single_product(
    product_id: UUID,
    principal: TenantPrincipalContext = Depends(require_permission("sales:products:read")),
    db: AsyncSession = Depends(get_db_session),
) -> ProductRead:
    product = await get_product(
        db, tenant_id=principal.active_organization_id, product_id=product_id
    )
    return ProductRead.model_validate(product)


@router.patch(
    "/products/{product_id}",
    response_model=ProductRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_product(
    product_id: UUID,
    payload: ProductUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("sales:products:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> ProductRead:
    result = await update_product(
        db, principal=principal, product_id=product_id, payload=payload, request=request
    )
    await db.commit()
    return result


@router.delete(
    "/products/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_product(
    product_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("sales:products:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_product(db, principal=principal, product_id=product_id, request=request)
    await db.commit()


# --- Price Books & Entries ---


@router.get("/price-books", response_model=PaginatedResponse[PriceBookRead])
async def get_price_books(
    q: str | None = Query(default=None, max_length=200),
    is_active: bool | None = None,
    is_default: bool | None = None,
    currency: str | None = Query(default=None, max_length=8),
    account_id: UUID | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    principal: TenantPrincipalContext = Depends(require_permission("sales:price_books:read")),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[PriceBookRead]:
    items, total = await list_price_books(
        db,
        principal=principal,
        q=q,
        is_active=is_active,
        is_default=is_default,
        currency=currency,
        account_id=account_id,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=[PriceBookRead.model_validate(item) for item in items],
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.post(
    "/price-books",
    response_model=PriceBookRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_price_book(
    payload: PriceBookCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("sales:price_books:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> PriceBookRead:
    result = await create_price_book(
        db,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.get("/price-books/{price_book_id}", response_model=PriceBookDetailRead)
async def get_single_price_book(
    price_book_id: UUID,
    principal: TenantPrincipalContext = Depends(require_permission("sales:price_books:read")),
    db: AsyncSession = Depends(get_db_session),
) -> PriceBookDetailRead:
    return await get_price_book_detail(
        db, principal=principal, price_book_id=price_book_id
    )


@router.patch(
    "/price-books/{price_book_id}",
    response_model=PriceBookRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_price_book(
    price_book_id: UUID,
    payload: PriceBookUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("sales:price_books:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> PriceBookRead:
    result = await update_price_book(
        db, principal=principal, price_book_id=price_book_id, payload=payload, request=request
    )
    await db.commit()
    return result


@router.delete(
    "/price-books/{price_book_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_price_book(
    price_book_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("sales:price_books:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_price_book(db, principal=principal, price_book_id=price_book_id, request=request)
    await db.commit()


@router.post(
    "/price-books/{price_book_id}/entries",
    response_model=PriceBookEntryRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_price_book_entry(
    price_book_id: UUID,
    payload: PriceBookEntryCreate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("sales:price_books:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> PriceBookEntryRead:
    result = await create_price_book_entry(
        db, principal=principal, price_book_id=price_book_id, payload=payload, request=request
    )
    await db.commit()
    return result


@router.patch(
    "/price-books/{price_book_id}/entries/{entry_id}",
    response_model=PriceBookEntryRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_price_book_entry(
    price_book_id: UUID,
    entry_id: UUID,
    payload: PriceBookEntryUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("sales:price_books:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> PriceBookEntryRead:
    result = await update_price_book_entry(
        db,
        principal=principal,
        price_book_id=price_book_id,
        entry_id=entry_id,
        payload=payload,
        request=request,
    )
    await db.commit()
    return result


@router.delete(
    "/price-books/{price_book_id}/entries/{entry_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_price_book_entry(
    price_book_id: UUID,
    entry_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("sales:price_books:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_price_book_entry(
        db,
        principal=principal,
        price_book_id=price_book_id,
        entry_id=entry_id,
        request=request,
    )
    await db.commit()


# --- Pricing Resolution ---


@router.get("/pricing/resolve", response_model=PriceResolveRead)
async def get_resolved_price(
    product_id: UUID,
    currency: str = Query(min_length=3, max_length=3),
    quantity: Decimal = Query(default=Decimal("1.0000"), gt=0, le=1_000_000),
    account_id: UUID | None = None,
    price_book_id: UUID | None = None,
    principal: TenantPrincipalContext = Depends(require_pricing_read_permissions),
    db: AsyncSession = Depends(get_db_session),
) -> PriceResolveRead:
    resolved = await resolve_product_price(
        db,
        tenant_id=principal.active_organization_id,
        principal=principal,
        product_id=product_id,
        currency=currency,
        quantity=quantity,
        account_id=account_id,
        price_book_id=price_book_id,
        require_active_product=True,
    )
    return PriceResolveRead(
        product_id=resolved.product_id,
        sku=resolved.sku,
        name=resolved.name,
        description=resolved.description,
        unit_of_measure=resolved.unit_of_measure,
        product_type=resolved.product_type,
        price_book_id=resolved.price_book_id,
        price_book_entry_id=resolved.price_book_entry_id,
        source=resolved.source,
        currency=resolved.currency,
        unit_price=resolved.resolved_unit_price,
        max_discount_pct=resolved.max_discount_pct,
    )


# --- Quotations ---


@router.get("/quotations", response_model=PaginatedResponse[QuotationRead])
async def get_quotations(
    status_filter: QuotationStatus | None = Query(default=None, alias="status"),
    account_id: UUID | None = None,
    deal_id: UUID | None = None,
    owner_membership_id: UUID | None = None,
    unassigned: bool = False,
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    principal: TenantPrincipalContext = Depends(
        require_any_permission("sales:quotations:read", "sales:quotations:read_all")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[QuotationRead]:
    items, total = await list_quotations(
        db,
        principal=principal,
        status_filter=status_filter,
        account_id=account_id,
        deal_id=deal_id,
        owner_membership_id=owner_membership_id,
        unassigned=unassigned,
        q=q,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=items,
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.post(
    "/quotations",
    response_model=QuotationDetailRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_quotation(
    payload: QuotationCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("sales:quotations:create")),
    db: AsyncSession = Depends(get_db_session),
) -> QuotationDetailRead:
    result = await create_quotation(
        db,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.get("/quotations/{quotation_id}", response_model=QuotationDetailRead)
async def get_single_quotation(
    quotation_id: UUID,
    principal: TenantPrincipalContext = Depends(
        require_any_permission("sales:quotations:read", "sales:quotations:read_all")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> QuotationDetailRead:
    return await get_quotation_detail(db, principal=principal, quotation_id=quotation_id)


@router.patch(
    "/quotations/{quotation_id}",
    response_model=QuotationDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_quotation(
    quotation_id: UUID,
    payload: QuotationUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("sales:quotations:update")),
    db: AsyncSession = Depends(get_db_session),
) -> QuotationDetailRead:
    result = await update_quotation(
        db, principal=principal, quotation_id=quotation_id, payload=payload, request=request
    )
    await db.commit()
    return result


@router.post(
    "/quotations/{quotation_id}/lines",
    response_model=QuotationDetailRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_quotation_line(
    quotation_id: UUID,
    payload: QuotationLineInput,
    request: Request,
    expected_version: int = Query(..., ge=1),
    principal: TenantPrincipalContext = Depends(require_permission("sales:quotations:update")),
    db: AsyncSession = Depends(get_db_session),
) -> QuotationDetailRead:
    result = await add_quotation_line(
        db,
        principal=principal,
        quotation_id=quotation_id,
        expected_version=expected_version,
        payload=payload,
        request=request,
    )
    await db.commit()
    return result


@router.patch(
    "/quotations/{quotation_id}/lines/{line_id}",
    response_model=QuotationDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_quotation_line(
    quotation_id: UUID,
    line_id: UUID,
    payload: QuotationLineUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("sales:quotations:update")),
    db: AsyncSession = Depends(get_db_session),
) -> QuotationDetailRead:
    result = await update_quotation_line(
        db,
        principal=principal,
        quotation_id=quotation_id,
        line_id=line_id,
        payload=payload,
        request=request,
    )
    await db.commit()
    return result


@router.delete(
    "/quotations/{quotation_id}/lines/{line_id}",
    response_model=QuotationDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_quotation_line(
    quotation_id: UUID,
    line_id: UUID,
    request: Request,
    expected_version: int = Query(..., ge=1),
    principal: TenantPrincipalContext = Depends(require_permission("sales:quotations:update")),
    db: AsyncSession = Depends(get_db_session),
) -> QuotationDetailRead:
    result = await delete_quotation_line(
        db,
        principal=principal,
        quotation_id=quotation_id,
        line_id=line_id,
        expected_version=expected_version,
        request=request,
    )
    await db.commit()
    return result


@router.post(
    "/quotations/{quotation_id}/send",
    response_model=QuotationDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_send_quotation(
    quotation_id: UUID,
    payload: QuotationVersionActionRequest,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("sales:quotations:send")),
    db: AsyncSession = Depends(get_db_session),
) -> QuotationDetailRead:
    result = await send_quotation(
        db,
        principal=principal,
        quotation_id=quotation_id,
        expected_version=payload.expected_version,
        request=request,
    )
    await db.commit()
    return result


@router.post(
    "/quotations/{quotation_id}/accept",
    response_model=QuotationDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_accept_quotation(
    quotation_id: UUID,
    payload: QuotationVersionActionRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("sales:quotations:accept")),
    db: AsyncSession = Depends(get_db_session),
) -> QuotationDetailRead:
    result = await accept_quotation(
        db,
        principal=principal,
        quotation_id=quotation_id,
        expected_version=payload.expected_version,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.post(
    "/quotations/{quotation_id}/reject",
    response_model=QuotationDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_reject_quotation(
    quotation_id: UUID,
    payload: QuotationRejectRequest,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("sales:quotations:reject")),
    db: AsyncSession = Depends(get_db_session),
) -> QuotationDetailRead:
    result = await reject_quotation(
        db, principal=principal, quotation_id=quotation_id, payload=payload, request=request
    )
    await db.commit()
    return result


@router.post(
    "/quotations/{quotation_id}/revise",
    response_model=QuotationDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_revise_quotation(
    quotation_id: UUID,
    payload: QuotationReviseRequest,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("sales:quotations:update")),
    db: AsyncSession = Depends(get_db_session),
) -> QuotationDetailRead:
    result = await revise_quotation(
        db, principal=principal, quotation_id=quotation_id, payload=payload, request=request
    )
    await db.commit()
    return result


@router.post(
    "/quotations/{quotation_id}/cancel",
    response_model=QuotationDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_cancel_quotation(
    quotation_id: UUID,
    payload: QuotationVersionActionRequest,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("sales:quotations:reject")),
    db: AsyncSession = Depends(get_db_session),
) -> QuotationDetailRead:
    result = await cancel_quotation(
        db,
        principal=principal,
        quotation_id=quotation_id,
        expected_version=payload.expected_version,
        request=request,
    )
    await db.commit()
    return result


@router.delete(
    "/quotations/{quotation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_quotation(
    quotation_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("sales:quotations:delete")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_quotation(db, principal=principal, quotation_id=quotation_id, request=request)
    await db.commit()


@router.post(
    "/quotations/{quotation_id}/convert-to-order",
    response_model=SalesOrderDetailRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_convert_quotation_to_order(
    quotation_id: UUID,
    payload: QuotationConvertToOrderRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(_require_quote_convert_permissions),
    db: AsyncSession = Depends(get_db_session),
) -> SalesOrderDetailRead:
    result = await convert_quotation_to_order(
        db,
        principal=principal,
        quotation_id=quotation_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


# --- Sales Orders ---


@router.get("/orders", response_model=PaginatedResponse[SalesOrderRead])
async def get_orders(
    status_filter: SalesOrderStatus | None = Query(default=None, alias="status"),
    invoicing_status: InvoicingStatus | None = None,
    fulfillment_status: FulfillmentStatus | None = None,
    account_id: UUID | None = None,
    deal_id: UUID | None = None,
    quotation_id: UUID | None = None,
    owner_membership_id: UUID | None = None,
    unassigned: bool = False,
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    principal: TenantPrincipalContext = Depends(
        require_any_permission("sales:orders:read", "sales:orders:read_all")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[SalesOrderRead]:
    items, total = await list_orders(
        db,
        principal=principal,
        status_filter=status_filter,
        invoicing_status=invoicing_status,
        fulfillment_status=fulfillment_status,
        account_id=account_id,
        deal_id=deal_id,
        quotation_id=quotation_id,
        owner_membership_id=owner_membership_id,
        unassigned=unassigned,
        q=q,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=items,
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.post(
    "/orders",
    response_model=SalesOrderDetailRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_order(
    payload: SalesOrderCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("sales:orders:create")),
    db: AsyncSession = Depends(get_db_session),
) -> SalesOrderDetailRead:
    result = await create_order(
        db,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.get("/orders/{order_id}", response_model=SalesOrderDetailRead)
async def get_single_order(
    order_id: UUID,
    principal: TenantPrincipalContext = Depends(
        require_any_permission("sales:orders:read", "sales:orders:read_all")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> SalesOrderDetailRead:
    return await get_order_detail(db, principal=principal, order_id=order_id)


@router.patch(
    "/orders/{order_id}",
    response_model=SalesOrderDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_order(
    order_id: UUID,
    payload: SalesOrderUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("sales:orders:update")),
    db: AsyncSession = Depends(get_db_session),
) -> SalesOrderDetailRead:
    result = await update_order(
        db, principal=principal, order_id=order_id, payload=payload, request=request
    )
    await db.commit()
    return result


@router.post(
    "/orders/{order_id}/lines",
    response_model=SalesOrderDetailRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_order_line(
    order_id: UUID,
    payload: SalesOrderLineInput,
    request: Request,
    expected_version: int = Query(..., ge=1),
    principal: TenantPrincipalContext = Depends(require_permission("sales:orders:update")),
    db: AsyncSession = Depends(get_db_session),
) -> SalesOrderDetailRead:
    result = await add_order_line(
        db,
        principal=principal,
        order_id=order_id,
        expected_version=expected_version,
        payload=payload,
        request=request,
    )
    await db.commit()
    return result


@router.patch(
    "/orders/{order_id}/lines/{line_id}",
    response_model=SalesOrderDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_order_line(
    order_id: UUID,
    line_id: UUID,
    payload: SalesOrderLineUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("sales:orders:update")),
    db: AsyncSession = Depends(get_db_session),
) -> SalesOrderDetailRead:
    result = await update_order_line(
        db,
        principal=principal,
        order_id=order_id,
        line_id=line_id,
        payload=payload,
        request=request,
    )
    await db.commit()
    return result


@router.delete(
    "/orders/{order_id}/lines/{line_id}",
    response_model=SalesOrderDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_order_line(
    order_id: UUID,
    line_id: UUID,
    request: Request,
    expected_version: int = Query(..., ge=1),
    principal: TenantPrincipalContext = Depends(require_permission("sales:orders:update")),
    db: AsyncSession = Depends(get_db_session),
) -> SalesOrderDetailRead:
    result = await delete_order_line(
        db,
        principal=principal,
        order_id=order_id,
        line_id=line_id,
        expected_version=expected_version,
        request=request,
    )
    await db.commit()
    return result


@router.post(
    "/orders/{order_id}/confirm",
    response_model=SalesOrderDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_confirm_order(
    order_id: UUID,
    payload: SalesOrderConfirmRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("sales:orders:confirm")),
    db: AsyncSession = Depends(get_db_session),
) -> SalesOrderDetailRead:
    result = await confirm_order(
        db,
        principal=principal,
        order_id=order_id,
        expected_version=payload.expected_version,
        warehouse_id=payload.warehouse_id,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.post(
    "/orders/{order_id}/cancel",
    response_model=SalesOrderDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_cancel_order(
    order_id: UUID,
    payload: SalesOrderActionRequest,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("sales:orders:cancel")),
    db: AsyncSession = Depends(get_db_session),
) -> SalesOrderDetailRead:
    result = await cancel_order(
        db,
        principal=principal,
        order_id=order_id,
        expected_version=payload.expected_version,
        request=request,
    )
    await db.commit()
    return result


@router.post(
    "/orders/{order_id}/handoff-invoice",
    response_model=SalesOrderInvoiceHandoffRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_handoff_order_invoice(
    order_id: UUID,
    payload: SalesOrderActionRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("sales:orders:handoff_invoice")),
    db: AsyncSession = Depends(get_db_session),
) -> SalesOrderInvoiceHandoffRead:
    result = await handoff_order_invoice(
        db,
        principal=principal,
        order_id=order_id,
        expected_version=payload.expected_version,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.delete(
    "/orders/{order_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_order(
    order_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("sales:orders:delete")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_order(db, principal=principal, order_id=order_id, request=request)
    await db.commit()


# --- Bulk Ownership Reassignment ---


@router.post(
    "/ownership/reassign",
    response_model=SalesOwnershipReassignResponse,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_sales_bulk_reassign_ownership(
    payload: SalesOwnershipReassignRequest,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_active_organization),
    db: AsyncSession = Depends(get_db_session),
) -> SalesOwnershipReassignResponse:
    result = await bulk_reassign_sales_ownership(
        db, principal=principal, payload=payload, request=request
    )
    await db.commit()
    return result
