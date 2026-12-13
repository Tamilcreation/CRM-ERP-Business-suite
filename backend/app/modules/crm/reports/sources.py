"""Acquisition source buckets derived from the visible lead cohort."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, NonNegativeInt
from sqlalchemy import CTE, and_, case, func, select, true
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ForbiddenError
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.models import CrmEntityType, CrmLeadSource
from app.modules.crm.reports.core import (
    ReportClock,
    percentage,
    require_source_definition,
    visible_leads,
)
from app.modules.crm.reports.overview import converted_in_cohort
from app.modules.crm.reports.schemas import ReportRead, SourcePageFilters
from app.modules.crm.visibility import has_parent_read_permission


class SourceBucketRead(BaseModel):
    source_id: UUID | None
    bucket: Literal["source", "no_source", "unavailable_source"]
    source_label: str
    lead_count: NonNegativeInt
    converted_count: NonNegativeInt
    conversion_rate_pct: str | None


class SourcePageMeta(BaseModel):
    limit: int
    offset: int
    total: NonNegativeInt


class LeadSourcesRead(ReportRead):
    items: list[SourceBucketRead]
    meta: SourcePageMeta


def source_buckets(
    principal: TenantPrincipalContext, clock: ReportClock, source_id: UUID | None
) -> CTE:
    leads = visible_leads(principal)
    source = CrmLeadSource
    bucket = case(
        (leads.c.source_id.is_(None), "no_source"),
        (source.id.is_(None), "unavailable_source"),
        else_="source",
    )
    label = case(
        (leads.c.source_id.is_(None), "No source"),
        (source.id.is_(None), "Unavailable source"),
        else_=source.name,
    )
    stmt = (
        select(
            source.id.label("source_id"),
            bucket.label("bucket"),
            label.label("source_label"),
            func.count().label("lead_count"),
            func.count().filter(converted_in_cohort(leads, clock)).label("converted_count"),
        )
        .select_from(leads)
        .outerjoin(
            source,
            and_(
                source.tenant_id == leads.c.tenant_id,
                source.id == leads.c.source_id,
                source.deleted_at.is_(None),
            ),
        )
        .where(clock.contains(leads.c.created_at))
        .group_by(source.id, bucket, label)
    )
    if source_id is not None:
        stmt = stmt.where(source.id == source_id)
    return stmt.cte("source_buckets")


def to_source_bucket(row: RowMapping) -> SourceBucketRead:
    return SourceBucketRead(
        source_id=row["source_id"],
        bucket=row["bucket"],
        source_label=row["source_label"],
        lead_count=row["lead_count"],
        converted_count=row["converted_count"],
        conversion_rate_pct=percentage(row["converted_count"], row["lead_count"]),
    )


async def check_source_access(
    session: AsyncSession, principal: TenantPrincipalContext, source_id: UUID | None
) -> None:
    if not has_parent_read_permission(principal, CrmEntityType.LEAD):
        raise ForbiddenError()
    if source_id is not None:
        await require_source_definition(
            session, tenant_id=principal.active_organization_id, source_id=source_id
        )


async def read_sources(
    session: AsyncSession,
    principal: TenantPrincipalContext,
    clock: ReportClock,
    filters: SourcePageFilters,
) -> LeadSourcesRead:
    await check_source_access(session, principal, filters.source_id)
    groups = source_buckets(principal, clock, filters.source_id)
    tally = select(func.count().label("total")).select_from(groups).subquery()
    page = (
        select(groups)
        .order_by(groups.c.lead_count.desc(), groups.c.bucket, groups.c.source_id)
        .limit(filters.limit)
        .offset(filters.offset)
        .subquery()
    )
    stmt = (
        select(tally.c.total, page)
        .select_from(tally.outerjoin(page, true()))
        .order_by(page.c.lead_count.desc(), page.c.bucket, page.c.source_id)
    )
    rows = (await session.execute(stmt)).mappings().all()
    return LeadSourcesRead(
        **clock.response().model_dump(),
        items=[to_source_bucket(row) for row in rows if row["bucket"] is not None],
        meta=SourcePageMeta(limit=filters.limit, offset=filters.offset, total=rows[0]["total"]),
    )
