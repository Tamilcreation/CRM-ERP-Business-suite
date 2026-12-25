"""FastAPI router for Phase 3D-2b Accounts Payable, Supplier Bills, Notes & Reconciliations.

Every mutating, export, and audit-writing GET endpoint explicitly commits its DB session
(verified by `tests/test_router_commits_generic.py`).
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.modules.ap.bills_service import (
    approve_bill_match_override,
    create_bill,
    create_bill_from_grn,
    delete_bill,
    export_bills_csv,
    get_bill,
    get_bill_match_details,
    list_bills,
    post_bill,
    update_bill,
    void_bill,
)
from app.modules.ap.models import ApBillStatus, ApNoteStatus, ApNoteType
from app.modules.ap.notes_service import (
    create_ap_note,
    delete_ap_note,
    export_ap_notes_csv,
    get_ap_note,
    list_ap_notes,
    post_ap_note,
    update_ap_note,
    void_ap_note,
)
from app.modules.ap.reconciliation_service import (
    get_ap_control_reconciliation,
    get_grni_control_reconciliation,
    get_supplier_outstanding,
)
from app.modules.ap.schemas import (
    ApBillCreate,
    ApBillDetailRead,
    ApBillFromGrnRequest,
    ApBillListRead,
    ApBillMatchDetailsRead,
    ApBillUpdate,
    ApControlReconciliationRead,
    ApMatchOverrideRequest,
    ApNoteCreate,
    ApNoteDetailRead,
    ApNoteListRead,
    ApNoteUpdate,
    ApPostRequest,
    ApVoidRequest,
    GrniControlReconciliationRead,
    SupplierOutstandingRead,
)
from app.modules.authentication.dependencies import TenantPrincipalContext, require_permission

router = APIRouter(prefix="/finance", tags=["Finance AP"])


@router.get("/bills/export")
async def api_export_bills_csv(
    request: Request,
    bill_status: ApBillStatus | None = Query(default=None, alias="status"),
    supplier_id: UUID | None = Query(default=None),
    purchase_order_id: UUID | None = Query(default=None),
    goods_receipt_id: UUID | None = Query(default=None),
    q: str | None = Query(default=None, max_length=120),
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_bills:export")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    csv_text = await export_bills_csv(
        session,
        principal=principal,
        status=bill_status,
        supplier_id=supplier_id,
        purchase_order_id=purchase_order_id,
        goods_receipt_id=goods_receipt_id,
        q=q,
        request=request,
    )
    await session.commit()
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="ap-bills.csv"'},
    )


@router.get("/bills", response_model=ApBillListRead)
async def api_list_bills(
    bill_status: ApBillStatus | None = Query(default=None, alias="status"),
    supplier_id: UUID | None = Query(default=None),
    purchase_order_id: UUID | None = Query(default=None),
    goods_receipt_id: UUID | None = Query(default=None),
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_bills:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApBillListRead:
    return await list_bills(
        session,
        principal=principal,
        status=bill_status,
        supplier_id=supplier_id,
        purchase_order_id=purchase_order_id,
        goods_receipt_id=goods_receipt_id,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.post("/bills", response_model=ApBillDetailRead, status_code=status.HTTP_201_CREATED)
async def api_create_bill(
    request: Request,
    payload: ApBillCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_bills:create")),
    session: AsyncSession = Depends(get_db_session),
) -> ApBillDetailRead:
    result = await create_bill(
        session,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.post(
    "/bills/from-grn/{grn_id}",
    response_model=ApBillDetailRead,
    status_code=status.HTTP_201_CREATED,
)
async def api_create_bill_from_grn(
    request: Request,
    grn_id: UUID,
    payload: ApBillFromGrnRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_bills:create")),
    session: AsyncSession = Depends(get_db_session),
) -> ApBillDetailRead:
    result = await create_bill_from_grn(
        session,
        principal=principal,
        grn_id=grn_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.get("/bills/{bill_id}", response_model=ApBillDetailRead)
async def api_get_bill(
    bill_id: UUID,
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_bills:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApBillDetailRead:
    return await get_bill(session, principal=principal, bill_id=bill_id)


@router.get("/bills/{bill_id}/match-details", response_model=ApBillMatchDetailsRead)
async def api_get_bill_match_details(
    bill_id: UUID,
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_bills:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApBillMatchDetailsRead:
    return await get_bill_match_details(session, principal=principal, bill_id=bill_id)


@router.patch("/bills/{bill_id}", response_model=ApBillDetailRead)
async def api_update_bill(
    request: Request,
    bill_id: UUID,
    payload: ApBillUpdate,
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_bills:update")),
    session: AsyncSession = Depends(get_db_session),
) -> ApBillDetailRead:
    result = await update_bill(
        session, principal=principal, bill_id=bill_id, payload=payload, request=request
    )
    await session.commit()
    return result


@router.delete("/bills/{bill_id}")
async def api_delete_bill(
    request: Request,
    bill_id: UUID,
    expected_version: int = Query(..., ge=1),
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_bills:update")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, bool]:
    result = await delete_bill(
        session,
        principal=principal,
        bill_id=bill_id,
        expected_version=expected_version,
        request=request,
    )
    await session.commit()
    return result


@router.post("/bills/{bill_id}/approve-override", response_model=ApBillDetailRead)
async def api_approve_bill_override(
    request: Request,
    bill_id: UUID,
    payload: ApMatchOverrideRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(
        require_permission("finance:ap_bills:override_match")
    ),
    session: AsyncSession = Depends(get_db_session),
) -> ApBillDetailRead:
    result = await approve_bill_match_override(
        session,
        principal=principal,
        bill_id=bill_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.post("/bills/{bill_id}/post", response_model=ApBillDetailRead)
async def api_post_bill(
    request: Request,
    bill_id: UUID,
    payload: ApPostRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_bills:post")),
    session: AsyncSession = Depends(get_db_session),
) -> ApBillDetailRead:
    result = await post_bill(
        session,
        principal=principal,
        bill_id=bill_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.post("/bills/{bill_id}/void", response_model=ApBillDetailRead)
async def api_void_bill(
    request: Request,
    bill_id: UUID,
    payload: ApVoidRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_bills:void")),
    session: AsyncSession = Depends(get_db_session),
) -> ApBillDetailRead:
    result = await void_bill(
        session,
        principal=principal,
        bill_id=bill_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.get("/ap-notes/export")
async def api_export_ap_notes_csv(
    request: Request,
    note_type: ApNoteType | None = Query(default=None),
    note_status: ApNoteStatus | None = Query(default=None, alias="status"),
    original_bill_id: UUID | None = Query(default=None),
    q: str | None = Query(default=None, max_length=120),
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_notes:export")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    csv_text = await export_ap_notes_csv(
        session,
        principal=principal,
        note_type=note_type,
        status=note_status,
        original_bill_id=original_bill_id,
        q=q,
        request=request,
    )
    await session.commit()
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="ap-notes.csv"'},
    )


@router.get("/ap-notes", response_model=ApNoteListRead)
async def api_list_ap_notes(
    note_type: ApNoteType | None = Query(default=None),
    note_status: ApNoteStatus | None = Query(default=None, alias="status"),
    original_bill_id: UUID | None = Query(default=None),
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_notes:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApNoteListRead:
    return await list_ap_notes(
        session,
        principal=principal,
        note_type=note_type,
        status=note_status,
        original_bill_id=original_bill_id,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.post("/ap-notes", response_model=ApNoteDetailRead, status_code=status.HTTP_201_CREATED)
async def api_create_ap_note(
    request: Request,
    payload: ApNoteCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_notes:create")),
    session: AsyncSession = Depends(get_db_session),
) -> ApNoteDetailRead:
    result = await create_ap_note(
        session,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.get("/ap-notes/{note_id}", response_model=ApNoteDetailRead)
async def api_get_ap_note(
    note_id: UUID,
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_notes:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApNoteDetailRead:
    return await get_ap_note(session, principal=principal, note_id=note_id)


@router.patch("/ap-notes/{note_id}", response_model=ApNoteDetailRead)
async def api_update_ap_note(
    request: Request,
    note_id: UUID,
    payload: ApNoteUpdate,
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_notes:update")),
    session: AsyncSession = Depends(get_db_session),
) -> ApNoteDetailRead:
    result = await update_ap_note(
        session, principal=principal, note_id=note_id, payload=payload, request=request
    )
    await session.commit()
    return result


@router.delete("/ap-notes/{note_id}")
async def api_delete_ap_note(
    request: Request,
    note_id: UUID,
    expected_version: int = Query(..., ge=1),
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_notes:update")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, bool]:
    result = await delete_ap_note(
        session,
        principal=principal,
        note_id=note_id,
        expected_version=expected_version,
        request=request,
    )
    await session.commit()
    return result


@router.post("/ap-notes/{note_id}/post", response_model=ApNoteDetailRead)
async def api_post_ap_note(
    request: Request,
    note_id: UUID,
    payload: ApPostRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_notes:post")),
    session: AsyncSession = Depends(get_db_session),
) -> ApNoteDetailRead:
    result = await post_ap_note(
        session,
        principal=principal,
        note_id=note_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.post("/ap-notes/{note_id}/void", response_model=ApNoteDetailRead)
async def api_void_ap_note(
    request: Request,
    note_id: UUID,
    payload: ApVoidRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_notes:void")),
    session: AsyncSession = Depends(get_db_session),
) -> ApNoteDetailRead:
    result = await void_ap_note(
        session,
        principal=principal,
        note_id=note_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.get("/reconciliation/ap-control", response_model=ApControlReconciliationRead)
async def api_get_ap_control_reconciliation(
    request: Request,
    as_of_date: date = Query(...),
    principal: TenantPrincipalContext = Depends(
        require_permission("finance:ap_reconciliation:read")
    ),
    session: AsyncSession = Depends(get_db_session),
) -> ApControlReconciliationRead:
    result = await get_ap_control_reconciliation(
        session, principal=principal, as_of_date=as_of_date, request=request
    )
    await session.commit()
    return result


@router.get("/reconciliation/grni-control", response_model=GrniControlReconciliationRead)
async def api_get_grni_control_reconciliation(
    request: Request,
    as_of_date: date = Query(...),
    principal: TenantPrincipalContext = Depends(
        require_permission("finance:ap_reconciliation:read")
    ),
    session: AsyncSession = Depends(get_db_session),
) -> GrniControlReconciliationRead:
    result = await get_grni_control_reconciliation(
        session, principal=principal, as_of_date=as_of_date, request=request
    )
    await session.commit()
    return result


@router.get(
    "/suppliers/{supplier_id}/outstanding", response_model=SupplierOutstandingRead
)
async def api_get_supplier_outstanding(
    supplier_id: UUID,
    as_of_date: date = Query(...),
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_bills:read")),
    session: AsyncSession = Depends(get_db_session),
) -> SupplierOutstandingRead:
    return await get_supplier_outstanding(
        session, principal=principal, supplier_id=supplier_id, as_of_date=as_of_date
    )
