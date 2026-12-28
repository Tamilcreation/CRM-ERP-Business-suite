"""FastAPI router for Phase 3D-3a Customer Receipts & Phase 3D-3b Supplier Payments."""

from __future__ import annotations

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.modules.authentication.dependencies import (
    TenantPrincipalContext,
    require_any_permission,
    require_permission,
)
from app.modules.payments.accounts_service import (
    activate_receipts,
    activate_supplier_payments,
    create_payment_account,
    get_receipts_settings,
    get_supplier_payments_settings,
    list_payment_accounts,
    update_payment_account,
)
from app.modules.payments.receipts_service import (
    allocate_receipt,
    cancel_receipt_draft,
    create_receipt_draft,
    export_receipts_csv,
    get_receipt_detail,
    list_receipts,
    post_receipt,
    reject_receipt,
    reverse_receipt,
    submit_receipt,
    unapply_receipt_allocation,
    update_receipt_draft,
)
from app.modules.payments.reconciliation_service import (
    get_ap_open_items,
    get_ar_open_items,
    get_customer_advances_reconciliation,
    get_customer_outstanding,
    get_supplier_advances_reconciliation,
)
from app.modules.payments.schemas import (
    ApOpenItemListRead,
    ArOpenItemListRead,
    CustomerAdvancesReconciliationRead,
    CustomerOutstandingRead,
    PaymentAccountCreateRequest,
    PaymentAccountListRead,
    PaymentAccountRead,
    PaymentAccountUpdateRequest,
    ReceiptAllocateRequest,
    ReceiptCreateRequest,
    ReceiptDetailRead,
    ReceiptListRead,
    ReceiptPostRequest,
    ReceiptRejectRequest,
    ReceiptReverseRequest,
    ReceiptsActivateRequest,
    ReceiptsSettingsRead,
    ReceiptUnapplyRequest,
    ReceiptUpdateRequest,
    ReceiptVersionActionRequest,
    SupplierAdvancesReconciliationRead,
    SupplierPaymentAllocateRequest,
    SupplierPaymentCreateRequest,
    SupplierPaymentDetailRead,
    SupplierPaymentListRead,
    SupplierPaymentPostRequest,
    SupplierPaymentRejectRequest,
    SupplierPaymentReverseRequest,
    SupplierPaymentsActivateRequest,
    SupplierPaymentsSettingsRead,
    SupplierPaymentUnapplyRequest,
    SupplierPaymentUpdateRequest,
    SupplierPaymentVersionActionRequest,
)
from app.modules.payments.supplier_payments_service import (
    allocate_supplier_payment,
    cancel_supplier_payment,
    create_supplier_payment_draft,
    export_supplier_payments_csv,
    get_supplier_payment_detail,
    list_supplier_payments,
    post_supplier_payment,
    reject_supplier_payment,
    reverse_supplier_payment,
    submit_supplier_payment,
    unapply_supplier_payment_allocation,
    update_supplier_payment_draft,
)

router = APIRouter(prefix="/finance", tags=["Finance Payments & Receipts"])


# --- Settings, Activation & Payment Accounts ---


@router.get("/receipts/settings", response_model=ReceiptsSettingsRead)
async def route_get_receipts_settings(
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:receipts:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ReceiptsSettingsRead:
    return await get_receipts_settings(session, principal=principal)


@router.post("/receipts/activate", response_model=ReceiptsSettingsRead)
async def route_activate_receipts(
    payload: ReceiptsActivateRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:receipts:manage_settings"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ReceiptsSettingsRead:
    return await activate_receipts(
        session,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )


@router.get("/payment-accounts", response_model=PaymentAccountListRead)
async def route_list_payment_accounts(
    principal: Annotated[
        TenantPrincipalContext,
        Depends(
            require_any_permission(
                "finance:receipts:read", "finance:supplier_payments:read"
            )
        ),
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    is_active: bool | None = Query(default=None),
) -> PaymentAccountListRead:
    return await list_payment_accounts(session, principal=principal, is_active=is_active)


@router.post(
    "/payment-accounts",
    response_model=PaymentAccountRead,
    status_code=status.HTTP_201_CREATED,
)
async def route_create_payment_account(
    payload: PaymentAccountCreateRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext,
        Depends(
            require_any_permission(
                "finance:receipts:manage_settings",
                "finance:supplier_payments:manage_settings",
            )
        ),
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> PaymentAccountRead:
    return await create_payment_account(
        session,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )


@router.patch("/payment-accounts/{account_id}", response_model=PaymentAccountRead)
async def route_update_payment_account(
    account_id: UUID,
    payload: PaymentAccountUpdateRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext,
        Depends(
            require_any_permission(
                "finance:receipts:manage_settings",
                "finance:supplier_payments:manage_settings",
            )
        ),
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> PaymentAccountRead:
    return await update_payment_account(
        session,
        principal=principal,
        account_id=account_id,
        payload=payload,
        request=request,
    )


# --- Customer Receipts Lifecycle ---


@router.get("/receipts", response_model=ReceiptListRead)
async def route_list_receipts(
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:receipts:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    status_filter: str | None = Query(default=None, alias="status"),
    crm_account_id: UUID | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> ReceiptListRead:
    return await list_receipts(
        session,
        principal=principal,
        status=status_filter,
        crm_account_id=crm_account_id,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.get("/receipts/export")
async def route_export_receipts_csv(
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:receipts:export"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    status_filter: str | None = Query(default=None, alias="status"),
    crm_account_id: UUID | None = Query(default=None),
    q: str | None = Query(default=None),
) -> Response:
    csv_text = await export_receipts_csv(
        session,
        principal=principal,
        status=status_filter,
        crm_account_id=crm_account_id,
        q=q,
        request=request,
    )
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="customer-receipts.csv"'},
    )


@router.post(
    "/receipts",
    response_model=ReceiptDetailRead,
    status_code=status.HTTP_201_CREATED,
)
async def route_create_receipt(
    payload: ReceiptCreateRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:receipts:create"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ReceiptDetailRead:
    return await create_receipt_draft(
        session,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )


@router.get("/receipts/{receipt_id}", response_model=ReceiptDetailRead)
async def route_get_receipt(
    receipt_id: UUID,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:receipts:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ReceiptDetailRead:
    return await get_receipt_detail(session, principal=principal, receipt_id=receipt_id)


@router.patch("/receipts/{receipt_id}", response_model=ReceiptDetailRead)
async def route_update_receipt(
    receipt_id: UUID,
    payload: ReceiptUpdateRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:receipts:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ReceiptDetailRead:
    return await update_receipt_draft(
        session,
        principal=principal,
        receipt_id=receipt_id,
        payload=payload,
        request=request,
    )


@router.post("/receipts/{receipt_id}/submit", response_model=ReceiptDetailRead)
async def route_submit_receipt(
    receipt_id: UUID,
    payload: ReceiptVersionActionRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:receipts:submit"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ReceiptDetailRead:
    return await submit_receipt(
        session,
        principal=principal,
        receipt_id=receipt_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )


@router.post("/receipts/{receipt_id}/reject", response_model=ReceiptDetailRead)
async def route_reject_receipt(
    receipt_id: UUID,
    payload: ReceiptRejectRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:receipts:post"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ReceiptDetailRead:
    return await reject_receipt(
        session,
        principal=principal,
        receipt_id=receipt_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )


@router.post("/receipts/{receipt_id}/cancel", response_model=ReceiptDetailRead)
async def route_cancel_receipt(
    receipt_id: UUID,
    payload: ReceiptVersionActionRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:receipts:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ReceiptDetailRead:
    return await cancel_receipt_draft(
        session,
        principal=principal,
        receipt_id=receipt_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )


@router.post("/receipts/{receipt_id}/post", response_model=ReceiptDetailRead)
async def route_post_receipt(
    receipt_id: UUID,
    payload: ReceiptPostRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:receipts:post"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ReceiptDetailRead:
    return await post_receipt(
        session,
        principal=principal,
        receipt_id=receipt_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )


@router.post("/receipts/{receipt_id}/allocations", response_model=ReceiptDetailRead)
async def route_allocate_receipt(
    receipt_id: UUID,
    payload: ReceiptAllocateRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:receipts:allocate"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ReceiptDetailRead:
    return await allocate_receipt(
        session,
        principal=principal,
        receipt_id=receipt_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )


@router.post(
    "/receipts/{receipt_id}/allocations/{allocation_id}/unapply",
    response_model=ReceiptDetailRead,
)
async def route_unapply_receipt_allocation(
    receipt_id: UUID,
    allocation_id: UUID,
    payload: ReceiptUnapplyRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:receipts:unapply"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ReceiptDetailRead:
    return await unapply_receipt_allocation(
        session,
        principal=principal,
        receipt_id=receipt_id,
        allocation_id=allocation_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )


@router.post("/receipts/{receipt_id}/reverse", response_model=ReceiptDetailRead)
async def route_reverse_receipt(
    receipt_id: UUID,
    payload: ReceiptReverseRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:receipts:reverse"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ReceiptDetailRead:
    return await reverse_receipt(
        session,
        principal=principal,
        receipt_id=receipt_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )


# --- Open Items, Customer Outstanding & Advance Reconciliation ---


@router.get("/open-items/ar", response_model=ArOpenItemListRead)
async def route_get_ar_open_items(
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:receipts:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    as_of_date: date = Query(...),
    crm_account_id: UUID | None = Query(default=None),
    include_settled: bool = Query(default=False),
) -> ArOpenItemListRead:
    return await get_ar_open_items(
        session,
        principal=principal,
        as_of_date=as_of_date,
        crm_account_id=crm_account_id,
        include_settled=include_settled,
    )


@router.get(
    "/customers/{crm_account_id}/outstanding",
    response_model=CustomerOutstandingRead,
)
async def route_get_customer_outstanding(
    crm_account_id: UUID,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:receipts:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    as_of_date: date = Query(...),
) -> CustomerOutstandingRead:
    return await get_customer_outstanding(
        session,
        principal=principal,
        crm_account_id=crm_account_id,
        as_of_date=as_of_date,
    )


@router.get(
    "/reconciliation/customer-advances",
    response_model=CustomerAdvancesReconciliationRead,
)
async def route_get_customer_advances_reconciliation(
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:reconciliation:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    as_of_date: date = Query(...),
) -> CustomerAdvancesReconciliationRead:
    return await get_customer_advances_reconciliation(
        session,
        principal=principal,
        as_of_date=as_of_date,
    )


# --- Phase 3D-3b Supplier Payments Settings, Lifecycle & Reconciliation ---


@router.get("/supplier-payments/settings", response_model=SupplierPaymentsSettingsRead)
async def route_get_supplier_payments_settings(
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:supplier_payments:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> SupplierPaymentsSettingsRead:
    return await get_supplier_payments_settings(session, principal=principal)


@router.post("/supplier-payments/activate", response_model=SupplierPaymentsSettingsRead)
async def route_activate_supplier_payments(
    payload: SupplierPaymentsActivateRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext,
        Depends(require_permission("finance:supplier_payments:manage_settings")),
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SupplierPaymentsSettingsRead:
    return await activate_supplier_payments(
        session,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )


@router.get("/supplier-payments", response_model=SupplierPaymentListRead)
async def route_list_supplier_payments(
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:supplier_payments:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    status_filter: str | None = Query(default=None, alias="status"),
    supplier_id: UUID | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> SupplierPaymentListRead:
    return await list_supplier_payments(
        session,
        principal=principal,
        status=status_filter,
        supplier_id=supplier_id,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.get("/supplier-payments/export")
async def route_export_supplier_payments_csv(
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:supplier_payments:export"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    status_filter: str | None = Query(default=None, alias="status"),
    supplier_id: UUID | None = Query(default=None),
    q: str | None = Query(default=None),
) -> Response:
    csv_body = await export_supplier_payments_csv(
        session,
        principal=principal,
        status=status_filter,
        supplier_id=supplier_id,
        q=q,
        request=request,
    )
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="supplier-payments.csv"'},
    )


@router.post(
    "/supplier-payments",
    response_model=SupplierPaymentDetailRead,
    status_code=status.HTTP_201_CREATED,
)
async def route_create_supplier_payment(
    payload: SupplierPaymentCreateRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:supplier_payments:create"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SupplierPaymentDetailRead:
    return await create_supplier_payment_draft(
        session,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )


@router.get("/supplier-payments/{payment_id}", response_model=SupplierPaymentDetailRead)
async def route_get_supplier_payment(
    payment_id: UUID,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:supplier_payments:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> SupplierPaymentDetailRead:
    return await get_supplier_payment_detail(session, principal=principal, payment_id=payment_id)


@router.patch("/supplier-payments/{payment_id}", response_model=SupplierPaymentDetailRead)
async def route_update_supplier_payment(
    payment_id: UUID,
    payload: SupplierPaymentUpdateRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:supplier_payments:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> SupplierPaymentDetailRead:
    return await update_supplier_payment_draft(
        session,
        principal=principal,
        payment_id=payment_id,
        payload=payload,
        request=request,
    )


@router.post("/supplier-payments/{payment_id}/submit", response_model=SupplierPaymentDetailRead)
async def route_submit_supplier_payment(
    payment_id: UUID,
    payload: SupplierPaymentVersionActionRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:supplier_payments:submit"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SupplierPaymentDetailRead:
    return await submit_supplier_payment(
        session,
        principal=principal,
        payment_id=payment_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )


@router.post("/supplier-payments/{payment_id}/reject", response_model=SupplierPaymentDetailRead)
async def route_reject_supplier_payment(
    payment_id: UUID,
    payload: SupplierPaymentRejectRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:supplier_payments:post"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SupplierPaymentDetailRead:
    return await reject_supplier_payment(
        session,
        principal=principal,
        payment_id=payment_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )


@router.post("/supplier-payments/{payment_id}/cancel", response_model=SupplierPaymentDetailRead)
async def route_cancel_supplier_payment(
    payment_id: UUID,
    payload: SupplierPaymentVersionActionRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:supplier_payments:update"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SupplierPaymentDetailRead:
    return await cancel_supplier_payment(
        session,
        principal=principal,
        payment_id=payment_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )


@router.post("/supplier-payments/{payment_id}/post", response_model=SupplierPaymentDetailRead)
async def route_post_supplier_payment(
    payment_id: UUID,
    payload: SupplierPaymentPostRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:supplier_payments:post"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SupplierPaymentDetailRead:
    return await post_supplier_payment(
        session,
        principal=principal,
        payment_id=payment_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )


@router.post(
    "/supplier-payments/{payment_id}/allocations", response_model=SupplierPaymentDetailRead
)
async def route_allocate_supplier_payment(
    payment_id: UUID,
    payload: SupplierPaymentAllocateRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:supplier_payments:allocate"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SupplierPaymentDetailRead:
    return await allocate_supplier_payment(
        session,
        principal=principal,
        payment_id=payment_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )


@router.post(
    "/supplier-payments/{payment_id}/allocations/{allocation_id}/unapply",
    response_model=SupplierPaymentDetailRead,
)
async def route_unapply_supplier_payment_allocation(
    payment_id: UUID,
    allocation_id: UUID,
    payload: SupplierPaymentUnapplyRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:supplier_payments:unapply"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SupplierPaymentDetailRead:
    return await unapply_supplier_payment_allocation(
        session,
        principal=principal,
        payment_id=payment_id,
        allocation_id=allocation_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )


@router.post("/supplier-payments/{payment_id}/reverse", response_model=SupplierPaymentDetailRead)
async def route_reverse_supplier_payment(
    payment_id: UUID,
    payload: SupplierPaymentReverseRequest,
    request: Request,
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:supplier_payments:reverse"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SupplierPaymentDetailRead:
    return await reverse_supplier_payment(
        session,
        principal=principal,
        payment_id=payment_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )


@router.get("/open-items/ap", response_model=ApOpenItemListRead)
async def route_get_ap_open_items(
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:supplier_payments:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    as_of_date: date = Query(...),
    supplier_id: UUID | None = Query(default=None),
    include_settled: bool = Query(default=False),
) -> ApOpenItemListRead:
    return await get_ap_open_items(
        session,
        principal=principal,
        as_of_date=as_of_date,
        supplier_id=supplier_id,
        include_settled=include_settled,
    )


@router.get(
    "/reconciliation/supplier-advances",
    response_model=SupplierAdvancesReconciliationRead,
)
async def route_get_supplier_advances_reconciliation(
    principal: Annotated[
        TenantPrincipalContext, Depends(require_permission("finance:ap_reconciliation:read"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    as_of_date: date = Query(...),
) -> SupplierAdvancesReconciliationRead:
    return await get_supplier_advances_reconciliation(
        session,
        principal=principal,
        as_of_date=as_of_date,
    )
