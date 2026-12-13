"""HTTP endpoints for scoped CRM aggregates."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.modules.authentication.dependencies import TenantPrincipalContext, require_permission
from app.modules.crm.reports.core import (
    REPORT_PREFIX,
    ReportClock,
    reject_repeated_filters,
    report_deadline,
)
from app.modules.crm.reports.engagement import EngagementRead, read_engagement
from app.modules.crm.reports.exports import (
    begin_export,
    engagement_csv_rows,
    finish_export,
    funnel_csv_rows,
    overview_csv_rows,
    source_csv_rows,
)
from app.modules.crm.reports.funnel import PipelineFunnelRead, read_funnel
from app.modules.crm.reports.overview import OverviewRead, read_overview
from app.modules.crm.reports.schemas import (
    FunnelFilters,
    ReportWindow,
    SourceFilters,
    SourcePageFilters,
)
from app.modules.crm.reports.sources import LeadSourcesRead, read_sources
from app.modules.rbac.catalog import CRM_REPORT_READ

router = APIRouter(
    prefix=REPORT_PREFIX, tags=["CRM Reports"], dependencies=[Depends(reject_repeated_filters)]
)
ReportPrincipal = Annotated[TenantPrincipalContext, Depends(require_permission(CRM_REPORT_READ))]
ReportSession = Annotated[AsyncSession, Depends(get_db_session)]


@router.get("/overview")
async def overview(
    filters: Annotated[ReportWindow, Query()],
    principal: ReportPrincipal,
    db: ReportSession,
) -> OverviewRead:
    async with report_deadline(db):
        return await read_overview(db, principal, ReportClock.capture(filters))


@router.get("/lead-sources")
async def lead_sources(
    filters: Annotated[SourcePageFilters, Query()],
    principal: ReportPrincipal,
    db: ReportSession,
) -> LeadSourcesRead:
    async with report_deadline(db):
        return await read_sources(db, principal, ReportClock.capture(filters), filters)


@router.get("/pipeline-funnel")
async def pipeline_funnel(
    filters: Annotated[FunnelFilters, Query()],
    principal: ReportPrincipal,
    db: ReportSession,
) -> PipelineFunnelRead:
    async with report_deadline(db):
        return await read_funnel(db, principal, ReportClock.capture(filters), filters)


@router.get("/engagement")
async def engagement(
    filters: Annotated[ReportWindow, Query()],
    principal: ReportPrincipal,
    db: ReportSession,
) -> EngagementRead:
    async with report_deadline(db):
        return await read_engagement(db, principal, ReportClock.capture(filters))


class CsvResponse(Response):
    media_type = "text/csv"


@router.get("/overview/export", response_class=CsvResponse)
async def export_overview(
    filters: Annotated[ReportWindow, Query()],
    principal: ReportPrincipal,
    db: ReportSession,
    request: Request,
) -> Response:
    async with begin_export(db, principal, "overview", filters) as clock:
        report = await read_overview(db, principal, clock, export=True)
        return await finish_export(
            db, principal, "overview", clock, overview_csv_rows(report), request
        )


@router.get("/lead-sources/export", response_class=CsvResponse)
async def export_sources(
    filters: Annotated[SourceFilters, Query()],
    principal: ReportPrincipal,
    db: ReportSession,
    request: Request,
) -> Response:
    async with begin_export(db, principal, "lead-sources", filters) as clock:
        rows = await source_csv_rows(db, principal, clock, filters)
        return await finish_export(db, principal, "lead-sources", clock, rows, request)


@router.get("/pipeline-funnel/export", response_class=CsvResponse)
async def export_funnel(
    filters: Annotated[FunnelFilters, Query()],
    principal: ReportPrincipal,
    db: ReportSession,
    request: Request,
) -> Response:
    async with begin_export(db, principal, "pipeline-funnel", filters) as clock:
        rows = await funnel_csv_rows(db, principal, clock, filters)
        return await finish_export(db, principal, "pipeline-funnel", clock, rows, request)


@router.get("/engagement/export", response_class=CsvResponse)
async def export_engagement(
    filters: Annotated[ReportWindow, Query()],
    principal: ReportPrincipal,
    db: ReportSession,
    request: Request,
) -> Response:
    async with begin_export(db, principal, "engagement", filters) as clock:
        report = await read_engagement(db, principal, clock)
        return await finish_export(
            db, principal, "engagement", clock, engagement_csv_rows(report), request
        )
