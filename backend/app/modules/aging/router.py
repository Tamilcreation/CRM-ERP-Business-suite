"""FastAPI router for Phase 3D-3c Historical AR & AP Aging reports and CSV exports."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.modules.aging.schemas import (
    AgingBucketLiteral,
    AgingDetailReportRead,
    AgingSummaryReportRead,
)
from app.modules.aging.service import (
    export_ap_aging_csv,
    export_ar_aging_csv,
    get_ap_aging_details,
    get_ap_aging_summary,
    get_ar_aging_details,
    get_ar_aging_summary,
)
from app.modules.authentication.dependencies import TenantPrincipalContext, require_permission

router = APIRouter(prefix="/finance/reports", tags=["Finance Aging Reports"])


@router.get("/ar-aging", response_model=AgingSummaryReportRead)
async def api_get_ar_aging_summary(
    as_of_date: date | None = Query(default=None),
    customer_id: UUID | None = Query(default=None),
    bucket: AgingBucketLiteral | None = Query(default=None),
    overdue_only: bool = Query(default=False),
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: TenantPrincipalContext = Depends(require_permission("finance:ar_aging:read")),
    session: AsyncSession = Depends(get_db_session),
) -> AgingSummaryReportRead:
    return await get_ar_aging_summary(
        session,
        principal=principal,
        as_of_date=as_of_date,
        customer_id=customer_id,
        bucket=bucket,
        overdue_only=overdue_only,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.get("/ar-aging/details", response_model=AgingDetailReportRead)
async def api_get_ar_aging_details(
    as_of_date: date | None = Query(default=None),
    customer_id: UUID | None = Query(default=None),
    bucket: AgingBucketLiteral | None = Query(default=None),
    overdue_only: bool = Query(default=False),
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: TenantPrincipalContext = Depends(require_permission("finance:ar_aging:read")),
    session: AsyncSession = Depends(get_db_session),
) -> AgingDetailReportRead:
    return await get_ar_aging_details(
        session,
        principal=principal,
        as_of_date=as_of_date,
        customer_id=customer_id,
        bucket=bucket,
        overdue_only=overdue_only,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.get("/ar-aging/export")
async def api_export_ar_aging_csv(
    request: Request,
    as_of_date: date | None = Query(default=None),
    customer_id: UUID | None = Query(default=None),
    bucket: AgingBucketLiteral | None = Query(default=None),
    overdue_only: bool = Query(default=False),
    q: str | None = Query(default=None, max_length=120),
    principal: TenantPrincipalContext = Depends(require_permission("finance:ar_aging:export")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    csv_text = await export_ar_aging_csv(
        session,
        principal=principal,
        as_of_date=as_of_date,
        customer_id=customer_id,
        bucket=bucket,
        overdue_only=overdue_only,
        q=q,
        request=request,
    )
    await session.commit()
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="ar-aging.csv"'},
    )


@router.get("/ap-aging", response_model=AgingSummaryReportRead)
async def api_get_ap_aging_summary(
    as_of_date: date | None = Query(default=None),
    supplier_id: UUID | None = Query(default=None),
    bucket: AgingBucketLiteral | None = Query(default=None),
    overdue_only: bool = Query(default=False),
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_aging:read")),
    session: AsyncSession = Depends(get_db_session),
) -> AgingSummaryReportRead:
    return await get_ap_aging_summary(
        session,
        principal=principal,
        as_of_date=as_of_date,
        supplier_id=supplier_id,
        bucket=bucket,
        overdue_only=overdue_only,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.get("/ap-aging/details", response_model=AgingDetailReportRead)
async def api_get_ap_aging_details(
    as_of_date: date | None = Query(default=None),
    supplier_id: UUID | None = Query(default=None),
    bucket: AgingBucketLiteral | None = Query(default=None),
    overdue_only: bool = Query(default=False),
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_aging:read")),
    session: AsyncSession = Depends(get_db_session),
) -> AgingDetailReportRead:
    return await get_ap_aging_details(
        session,
        principal=principal,
        as_of_date=as_of_date,
        supplier_id=supplier_id,
        bucket=bucket,
        overdue_only=overdue_only,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.get("/ap-aging/export")
async def api_export_ap_aging_csv(
    request: Request,
    as_of_date: date | None = Query(default=None),
    supplier_id: UUID | None = Query(default=None),
    bucket: AgingBucketLiteral | None = Query(default=None),
    overdue_only: bool = Query(default=False),
    q: str | None = Query(default=None, max_length=120),
    principal: TenantPrincipalContext = Depends(require_permission("finance:ap_aging:export")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    csv_text = await export_ap_aging_csv(
        session,
        principal=principal,
        as_of_date=as_of_date,
        supplier_id=supplier_id,
        bucket=bucket,
        overdue_only=overdue_only,
        q=q,
        request=request,
    )
    await session.commit()
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="ap-aging.csv"'},
    )
