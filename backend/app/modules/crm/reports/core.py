"""Shared report scope, UTC clock, and SQL execution budget."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, time
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from sqlalchemy import ColumnElement, Subquery, and_, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.exceptions import NotFoundError, ServiceUnavailableError
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.models import CrmActivity, CrmDeal, CrmLead, CrmLeadSource, CrmTask
from app.modules.crm.reports.schemas import ReportRead, ReportWindow
from app.modules.crm.visibility import (
    apply_crm_visibility_filter,
    child_parent_visible_expr,
    task_visible_expr,
)

NO_STORE = {"Cache-Control": "private, no-store"}


async def reject_repeated_filters(request: Request) -> None:
    errors = [
        {"loc": ("query", key), "type": "duplicate_parameter", "msg": "Repeated query parameter."}
        for key in request.query_params
        if len(request.query_params.getlist(key)) > 1
    ]
    if errors:
        raise RequestValidationError(errors)


@dataclass(frozen=True, slots=True)
class ReportClock:
    start: datetime
    end: datetime
    as_of: datetime

    @classmethod
    def capture(cls, filters: ReportWindow) -> "ReportClock":
        return cls(
            datetime.combine(filters.start_date, time.min, UTC),
            datetime.combine(filters.end_date_exclusive, time.min, UTC),
            datetime.now(UTC),
        )

    @property
    def cutoff(self) -> datetime:
        return min(self.end, self.as_of)

    def contains(
        self, timestamp: ColumnElement[datetime] | InstrumentedAttribute[datetime | None]
    ) -> ColumnElement[bool]:
        return and_(timestamp >= self.start, timestamp < self.cutoff)

    def response(self) -> ReportRead:
        return ReportRead(
            start_date=self.start.date(), end_date_exclusive=self.end.date(), as_of=self.as_of
        )


def percentage(numerator: int, denominator: int) -> str | None:
    if denominator == 0:
        return None
    ratio = Decimal(numerator) * 100 / Decimal(denominator)
    return format(ratio.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")


@asynccontextmanager
async def report_deadline(session: AsyncSession, *, export: bool = False) -> AsyncIterator[None]:
    try:
        if session.get_bind().dialect.name == "postgresql":
            await session.execute(
                text("SELECT set_config('statement_timeout', :budget, true)"),
                {"budget": "5s" if export else "2s"},
            )
        yield
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) != "57014":
            raise
        await session.rollback()
        message = "The report is temporarily unavailable. Retry shortly."
        raise ServiceUnavailableError(message) from None


def visible_leads(principal: TenantPrincipalContext) -> Subquery:
    stmt = select(
        CrmLead.tenant_id,
        CrmLead.created_at,
        CrmLead.status,
        CrmLead.converted_at,
        CrmLead.source_id,
    ).where(CrmLead.tenant_id == principal.active_organization_id, CrmLead.deleted_at.is_(None))
    return apply_crm_visibility_filter(
        stmt, CrmLead, principal, read_all_permission="crm:leads:read_all", allow_unassigned=True
    ).subquery("visible_leads")


def visible_deals(principal: TenantPrincipalContext) -> Subquery:
    stmt = select(
        CrmDeal.tenant_id,
        CrmDeal.pipeline_id,
        CrmDeal.stage_id,
        CrmDeal.created_at,
        CrmDeal.closed_at,
        CrmDeal.currency,
        CrmDeal.amount,
    ).where(CrmDeal.tenant_id == principal.active_organization_id, CrmDeal.deleted_at.is_(None))
    return apply_crm_visibility_filter(
        stmt, CrmDeal, principal, read_all_permission="crm:deals:read_all"
    ).subquery("visible_deals")


def visible_tasks(principal: TenantPrincipalContext) -> Subquery:
    return (
        select(CrmTask.status, CrmTask.completed_at, CrmTask.due_at)
        .where(
            CrmTask.tenant_id == principal.active_organization_id,
            CrmTask.deleted_at.is_(None),
            task_visible_expr(principal),
        )
        .subquery("visible_tasks")
    )


def visible_activities(principal: TenantPrincipalContext) -> Subquery:
    return (
        select(CrmActivity.activity_type, CrmActivity.occurred_at)
        .where(
            CrmActivity.tenant_id == principal.active_organization_id,
            CrmActivity.deleted_at.is_(None),
            child_parent_visible_expr(CrmActivity, principal),
        )
        .subquery("visible_activities")
    )


async def require_source_definition(
    session: AsyncSession, *, tenant_id: UUID, source_id: UUID
) -> None:
    found = await session.scalar(
        select(CrmLeadSource.id).where(
            CrmLeadSource.tenant_id == tenant_id,
            CrmLeadSource.id == source_id,
            CrmLeadSource.deleted_at.is_(None),
        )
    )
    if found is None:
        raise NotFoundError("Lead source not found.")
