"""CSV projections and transactional audit for aggregate reports."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import BadRequestError, ForbiddenError
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.authentication.rate_limit import _enforce_redis_window_limit
from app.modules.crm.common import EXPORT_MAX_ROWS, render_csv_rows
from app.modules.crm.reports.core import ReportClock, report_deadline
from app.modules.crm.reports.engagement import EngagementRead
from app.modules.crm.reports.funnel import funnel_rows, stage_outcome
from app.modules.crm.reports.overview import DEAL_COUNT_METRICS, LEAD_COUNT_METRICS, OverviewRead
from app.modules.crm.reports.schemas import FunnelFilters, ReportWindow, SourceFilters
from app.modules.crm.reports.sources import check_source_access, source_buckets, to_source_bucket
from app.modules.rbac.catalog import CRM_REPORT_EXPORT

ReportKind = Literal["overview", "lead-sources", "pipeline-funnel", "engagement"]
LEAD_READ = frozenset({"crm:leads:read", "crm:leads:read_all"})
DEAL_READ = frozenset({"crm:deals:read", "crm:deals:read_all"})
DOMAIN_PERMISSIONS: dict[ReportKind, frozenset[str]] = {
    "overview": LEAD_READ | DEAL_READ,
    "lead-sources": LEAD_READ,
    "pipeline-funnel": DEAL_READ,
    "engagement": frozenset({"crm:tasks:read", "crm:tasks:read_all", "crm:activities:read"}),
}
EXPORT_COLUMNS: dict[ReportKind, list[str]] = {
    "overview": ["section", "metric", "currency", "count", "amount", "rate_pct"],
    "lead-sources": [
        "source_id",
        "bucket",
        "source_label",
        "lead_count",
        "converted_count",
        "conversion_rate_pct",
    ],
    "pipeline-funnel": [
        "pipeline_id",
        "stage_id",
        "stage_label",
        "position",
        "outcome",
        "currency",
        "deal_count",
        "amount",
    ],
    "engagement": ["section", "metric", "activity_type", "count"],
}


@asynccontextmanager
async def begin_export(
    session: AsyncSession,
    principal: TenantPrincipalContext,
    kind: ReportKind,
    filters: ReportWindow,
) -> AsyncIterator[ReportClock]:
    if CRM_REPORT_EXPORT not in principal.permissions:
        raise ForbiddenError(f"Missing required permission: {CRM_REPORT_EXPORT}")
    if not principal.permissions & DOMAIN_PERMISSIONS[kind]:
        raise ForbiddenError()
    settings = get_settings()
    await _enforce_redis_window_limit(
        key=f"ratelimit:crm_report_export:{principal.active_organization_id}:{principal.user_id}",
        max_attempts=10,
        window_sec=300,
        message="Too many CRM report export requests. Please try again later.",
        require_redis=settings.APP_ENV == "production" or settings.CRM_REPORT_EXPORT_REQUIRE_REDIS,
    )
    async with report_deadline(session, export=True):
        yield ReportClock.capture(filters)


async def finish_export(
    session: AsyncSession,
    principal: TenantPrincipalContext,
    kind: ReportKind,
    clock: ReportClock,
    rows: list[list[object]],
    request: Request,
) -> Response:
    if len(rows) > EXPORT_MAX_ROWS:
        raise BadRequestError(f"Export exceeds the {EXPORT_MAX_ROWS}-row limit. Narrow filters.")
    header = ["start_date", "end_date_exclusive", "as_of", *EXPORT_COLUMNS[kind]]
    start, end = clock.start.date().isoformat(), clock.end.date().isoformat()
    prefix = [start, end, clock.as_of.isoformat()]
    body = render_csv_rows(header, [[*prefix, *row] for row in rows]).encode("utf-8")
    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        action="crm.report.exported",
        resource_type="crm_report",
        request=request,
        metadata={
            "report_kind": kind,
            "start_date": start,
            "end_date_exclusive": end,
            "row_count": len(rows),
        },
    )
    await session.commit()
    return Response(
        content=body,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="crm-{kind}.csv"'},
    )


def overview_csv_rows(report: OverviewRead) -> list[list[object]]:
    rows: list[list[object]] = []
    if report.leads is not None:
        leads = report.leads.model_dump()
        rows.extend([["leads", name, None, leads[name], None, None] for name in LEAD_COUNT_METRICS])
        rows.append(
            ["leads", "conversion_rate_pct", None, None, None, leads["conversion_rate_pct"]]
        )
    if report.deals is not None:
        deals = report.deals.model_dump()
        rows.extend([["deals", name, None, deals[name], None, None] for name in DEAL_COUNT_METRICS])
        rows.append(["deals", "win_rate_pct", None, None, None, deals["win_rate_pct"]])
        rows.extend(
            ["deals", f"{row.outcome}_value", row.currency, row.deal_count, row.amount, None]
            for row in report.deals.amounts
        )
    return rows


async def source_csv_rows(
    session: AsyncSession,
    principal: TenantPrincipalContext,
    clock: ReportClock,
    filters: SourceFilters,
) -> list[list[object]]:
    await check_source_access(session, principal, filters.source_id)
    groups = source_buckets(principal, clock, filters.source_id)
    stmt = (
        select(groups)
        .order_by(groups.c.lead_count.desc(), groups.c.bucket, groups.c.source_id)
        .limit(EXPORT_MAX_ROWS + 1)
    )
    return [
        [getattr(bucket, field) for field in EXPORT_COLUMNS["lead-sources"]]
        for bucket in map(to_source_bucket, (await session.execute(stmt)).mappings())
    ]


async def funnel_csv_rows(
    session: AsyncSession,
    principal: TenantPrincipalContext,
    clock: ReportClock,
    filters: FunnelFilters,
) -> list[list[object]]:
    rows = await funnel_rows(session, principal, clock, filters, limit=EXPORT_MAX_ROWS + 1)
    return [
        [
            row["pipeline_id"],
            row["stage_id"],
            row["stage_label"],
            row["position"],
            stage_outcome(row),
            row["currency"],
            row["deal_count"] or 0,
            format(row["amount"], "f") if row["amount"] is not None else None,
        ]
        for row in rows
        if row["stage_id"] is not None
    ]


def engagement_csv_rows(report: EngagementRead) -> list[list[object]]:
    rows: list[list[object]] = []
    if report.tasks is not None:
        rows.extend(
            ["tasks", name, None, count] for name, count in report.tasks.model_dump().items()
        )
    if report.activities is not None:
        rows.append(["activities", "activity_count", None, report.activities.activity_count])
        rows.extend(
            ["activities", "activity_count", row.activity_type, row.count]
            for row in report.activities.by_type
        )
    return rows
