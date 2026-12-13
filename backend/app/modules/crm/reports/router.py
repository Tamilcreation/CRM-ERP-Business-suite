"""HTTP endpoints for scoped CRM aggregates."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.modules.authentication.dependencies import TenantPrincipalContext, require_permission
from app.modules.crm.reports.core import (
    NO_STORE,
    ReportClock,
    reject_repeated_filters,
    report_deadline,
)
from app.modules.crm.reports.engagement import EngagementRead, read_engagement
from app.modules.crm.reports.funnel import PipelineFunnelRead, read_funnel
from app.modules.crm.reports.overview import OverviewRead, read_overview
from app.modules.crm.reports.schemas import FunnelFilters, ReportWindow, SourcePageFilters
from app.modules.crm.reports.sources import LeadSourcesRead, read_sources
from app.modules.rbac.catalog import CRM_REPORT_READ

router = APIRouter(
    prefix="/crm/reports", tags=["CRM Reports"], dependencies=[Depends(reject_repeated_filters)]
)
ReportPrincipal = Annotated[TenantPrincipalContext, Depends(require_permission(CRM_REPORT_READ))]
ReportSession = Annotated[AsyncSession, Depends(get_db_session)]


@router.get("/overview")
async def overview(
    filters: Annotated[ReportWindow, Query()],
    principal: ReportPrincipal,
    db: ReportSession,
    response: Response,
) -> OverviewRead:
    response.headers.update(NO_STORE)
    async with report_deadline(db):
        return await read_overview(db, principal, ReportClock.capture(filters))


@router.get("/lead-sources")
async def lead_sources(
    filters: Annotated[SourcePageFilters, Query()],
    principal: ReportPrincipal,
    db: ReportSession,
    response: Response,
) -> LeadSourcesRead:
    response.headers.update(NO_STORE)
    async with report_deadline(db):
        return await read_sources(db, principal, ReportClock.capture(filters), filters)


@router.get("/pipeline-funnel")
async def pipeline_funnel(
    filters: Annotated[FunnelFilters, Query()],
    principal: ReportPrincipal,
    db: ReportSession,
    response: Response,
) -> PipelineFunnelRead:
    response.headers.update(NO_STORE)
    async with report_deadline(db):
        return await read_funnel(db, principal, ReportClock.capture(filters), filters)


@router.get("/engagement")
async def engagement(
    filters: Annotated[ReportWindow, Query()],
    principal: ReportPrincipal,
    db: ReportSession,
    response: Response,
) -> EngagementRead:
    response.headers.update(NO_STORE)
    async with report_deadline(db):
        return await read_engagement(db, principal, ReportClock.capture(filters))
