"""FastAPI router for Phase 3D-1 AR Invoicing, Tax/GST, Credit/Debit Notes & AR Control."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.core.security import require_csrf_protection
from app.modules.ar.invoices_service import (
    create_invoice,
    create_invoice_from_order,
    delete_invoice,
    get_invoice_detail,
    issue_invoice,
    list_invoices,
    update_invoice,
    void_invoice,
)
from app.modules.ar.models import InvoiceStatus, NoteType, TaxRegime
from app.modules.ar.notes_service import (
    create_note,
    delete_note,
    get_note_detail,
    issue_note,
    list_notes,
    update_note,
    void_note,
)
from app.modules.ar.reconciliation_service import (
    export_invoices_csv,
    get_ar_control_reconciliation,
)
from app.modules.ar.schemas import (
    ArControlReconciliationRead,
    ArInvoiceCreate,
    ArInvoiceDetailRead,
    ArInvoiceFromOrderRequest,
    ArInvoiceListRead,
    ArInvoiceUpdate,
    ArIssueRequest,
    ArNoteCreate,
    ArNoteDetailRead,
    ArNoteListRead,
    ArNoteUpdate,
    ArVoidRequest,
    TaxRateCreate,
    TaxRateListRead,
    TaxRateRead,
    TaxRateUpdate,
)
from app.modules.ar.tax_rates_service import (
    create_tax_rate,
    delete_tax_rate,
    list_tax_rates,
    update_tax_rate,
)
from app.modules.authentication.dependencies import TenantPrincipalContext, require_permission

router = APIRouter(prefix="/finance", tags=["Finance AR & GST"])


# --- Tax Rates ---


@router.get("/tax-rates", response_model=TaxRateListRead)
async def api_list_tax_rates(
    q: str | None = Query(default=None, max_length=120),
    tax_regime: TaxRegime | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: TenantPrincipalContext = Depends(require_permission("finance:taxes:read")),
    session: AsyncSession = Depends(get_db_session),
) -> TaxRateListRead:
    return await list_tax_rates(
        session,
        principal=principal,
        q=q,
        tax_regime=tax_regime,
        is_active=is_active,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/tax-rates",
    response_model=TaxRateRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def api_create_tax_rate(
    payload: TaxRateCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:taxes:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> TaxRateRead:
    result = await create_tax_rate(
        session,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.patch(
    "/tax-rates/{rate_id}",
    response_model=TaxRateRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def api_update_tax_rate(
    rate_id: UUID,
    payload: TaxRateUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("finance:taxes:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> TaxRateRead:
    result = await update_tax_rate(
        session, principal=principal, rate_id=rate_id, payload=payload, request=request
    )
    await session.commit()
    return result


@router.delete(
    "/tax-rates/{rate_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def api_delete_tax_rate(
    rate_id: UUID,
    request: Request,
    expected_version: int = Query(ge=1),
    principal: TenantPrincipalContext = Depends(require_permission("finance:taxes:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    await delete_tax_rate(
        session,
        principal=principal,
        rate_id=rate_id,
        expected_version=expected_version,
        request=request,
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- AR Invoices ---


@router.get("/invoices", response_model=ArInvoiceListRead)
async def api_list_invoices(
    q: str | None = Query(default=None, max_length=120),
    invoice_status: InvoiceStatus | None = Query(default=None, alias="status"),
    crm_account_id: UUID | None = Query(default=None),
    sales_order_id: UUID | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: TenantPrincipalContext = Depends(require_permission("finance:invoices:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ArInvoiceListRead:
    return await list_invoices(
        session,
        principal=principal,
        q=q,
        status=invoice_status,
        crm_account_id=crm_account_id,
        sales_order_id=sales_order_id,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )


@router.get("/invoices/export")
async def api_export_invoices_csv(
    request: Request,
    invoice_status: InvoiceStatus | None = Query(default=None, alias="status"),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    principal: TenantPrincipalContext = Depends(require_permission("finance:invoices:export")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    csv_text, _ = await export_invoices_csv(
        session,
        principal=principal,
        status=invoice_status,
        date_from=date_from,
        date_to=date_to,
        request=request,
    )
    await session.commit()
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="ar-invoices.csv"'},
    )


@router.post(
    "/invoices",
    response_model=ArInvoiceDetailRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def api_create_invoice(
    payload: ArInvoiceCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:invoices:create")),
    session: AsyncSession = Depends(get_db_session),
) -> ArInvoiceDetailRead:
    result = await create_invoice(
        session,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.post(
    "/invoices/from-order/{order_id}",
    response_model=ArInvoiceDetailRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def api_create_invoice_from_order(
    order_id: UUID,
    payload: ArInvoiceFromOrderRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:invoices:create")),
    session: AsyncSession = Depends(get_db_session),
) -> ArInvoiceDetailRead:
    result = await create_invoice_from_order(
        session,
        principal=principal,
        order_id=order_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.get("/invoices/{invoice_id}", response_model=ArInvoiceDetailRead)
async def api_get_invoice(
    invoice_id: UUID,
    principal: TenantPrincipalContext = Depends(require_permission("finance:invoices:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ArInvoiceDetailRead:
    return await get_invoice_detail(session, principal=principal, invoice_id=invoice_id)


@router.patch(
    "/invoices/{invoice_id}",
    response_model=ArInvoiceDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def api_update_invoice(
    invoice_id: UUID,
    payload: ArInvoiceUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("finance:invoices:update")),
    session: AsyncSession = Depends(get_db_session),
) -> ArInvoiceDetailRead:
    result = await update_invoice(
        session, principal=principal, invoice_id=invoice_id, payload=payload, request=request
    )
    await session.commit()
    return result


@router.delete(
    "/invoices/{invoice_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def api_delete_invoice(
    invoice_id: UUID,
    request: Request,
    expected_version: int = Query(ge=1),
    principal: TenantPrincipalContext = Depends(require_permission("finance:invoices:update")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    await delete_invoice(
        session,
        principal=principal,
        invoice_id=invoice_id,
        expected_version=expected_version,
        request=request,
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/invoices/{invoice_id}/issue",
    response_model=ArInvoiceDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def api_issue_invoice(
    invoice_id: UUID,
    payload: ArIssueRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:invoices:issue")),
    session: AsyncSession = Depends(get_db_session),
) -> ArInvoiceDetailRead:
    result = await issue_invoice(
        session,
        principal=principal,
        invoice_id=invoice_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.post(
    "/invoices/{invoice_id}/void",
    response_model=ArInvoiceDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def api_void_invoice(
    invoice_id: UUID,
    payload: ArVoidRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:invoices:void")),
    session: AsyncSession = Depends(get_db_session),
) -> ArInvoiceDetailRead:
    result = await void_invoice(
        session,
        principal=principal,
        invoice_id=invoice_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


# --- AR Credit / Debit Notes ---


@router.get("/notes", response_model=ArNoteListRead)
async def api_list_notes(
    note_type: NoteType | None = Query(default=None),
    note_status: InvoiceStatus | None = Query(default=None, alias="status"),
    original_invoice_id: UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: TenantPrincipalContext = Depends(require_permission("finance:notes:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ArNoteListRead:
    return await list_notes(
        session,
        principal=principal,
        note_type=note_type,
        status=note_status,
        original_invoice_id=original_invoice_id,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/notes",
    response_model=ArNoteDetailRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def api_create_note(
    payload: ArNoteCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:notes:create")),
    session: AsyncSession = Depends(get_db_session),
) -> ArNoteDetailRead:
    result = await create_note(
        session,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.get("/notes/{note_id}", response_model=ArNoteDetailRead)
async def api_get_note(
    note_id: UUID,
    principal: TenantPrincipalContext = Depends(require_permission("finance:notes:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ArNoteDetailRead:
    return await get_note_detail(session, principal=principal, note_id=note_id)


@router.patch(
    "/notes/{note_id}",
    response_model=ArNoteDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def api_update_note(
    note_id: UUID,
    payload: ArNoteUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("finance:notes:update")),
    session: AsyncSession = Depends(get_db_session),
) -> ArNoteDetailRead:
    result = await update_note(
        session, principal=principal, note_id=note_id, payload=payload, request=request
    )
    await session.commit()
    return result


@router.delete(
    "/notes/{note_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def api_delete_note(
    note_id: UUID,
    request: Request,
    expected_version: int = Query(ge=1),
    principal: TenantPrincipalContext = Depends(require_permission("finance:notes:update")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    await delete_note(
        session,
        principal=principal,
        note_id=note_id,
        expected_version=expected_version,
        request=request,
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/notes/{note_id}/issue",
    response_model=ArNoteDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def api_issue_note(
    note_id: UUID,
    payload: ArIssueRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:notes:issue")),
    session: AsyncSession = Depends(get_db_session),
) -> ArNoteDetailRead:
    result = await issue_note(
        session,
        principal=principal,
        note_id=note_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.post(
    "/notes/{note_id}/void",
    response_model=ArNoteDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def api_void_note(
    note_id: UUID,
    payload: ArVoidRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:notes:void")),
    session: AsyncSession = Depends(get_db_session),
) -> ArNoteDetailRead:
    result = await void_note(
        session,
        principal=principal,
        note_id=note_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


# --- Reconciliation ---


@router.get("/reconciliation/ar-control", response_model=ArControlReconciliationRead)
async def api_get_ar_control_reconciliation(
    request: Request,
    as_of_date: date = Query(...),
    principal: TenantPrincipalContext = Depends(require_permission("finance:reconciliation:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ArControlReconciliationRead:
    result = await get_ar_control_reconciliation(
        session, principal=principal, as_of_date=as_of_date, request=request
    )
    await session.commit()
    return result
