"""Lead and deal metrics for the CRM overview."""

from typing import Literal

from pydantic import BaseModel, NonNegativeInt
from sqlalchemy import ColumnElement, Subquery, and_, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ForbiddenError
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.models import CrmEntityType, CrmPipelineStage, LeadStatus
from app.modules.crm.reports.core import ReportClock, percentage, visible_deals, visible_leads
from app.modules.crm.reports.schemas import ReportRead
from app.modules.crm.visibility import has_parent_read_permission

DealOutcome = Literal["open", "won", "lost"]


class LeadOverviewRead(BaseModel):
    lead_count: NonNegativeInt
    converted_count: NonNegativeInt
    conversion_rate_pct: str | None


class DealAmountRead(BaseModel):
    outcome: DealOutcome
    currency: str
    deal_count: NonNegativeInt
    amount: str


class DealOverviewRead(BaseModel):
    deal_count: NonNegativeInt
    open_count: NonNegativeInt
    won_count: NonNegativeInt
    lost_count: NonNegativeInt
    win_rate_pct: str | None
    amounts: list[DealAmountRead]


class OverviewRead(ReportRead):
    leads: LeadOverviewRead | None
    deals: DealOverviewRead | None


def converted_in_cohort(leads: Subquery, clock: ReportClock) -> ColumnElement[bool]:
    return and_(
        leads.c.status == LeadStatus.CONVERTED.value,
        leads.c.converted_at >= leads.c.created_at,
        leads.c.converted_at < clock.cutoff,
    )


def overview_lead_totals(principal: TenantPrincipalContext, clock: ReportClock) -> Subquery:
    leads = visible_leads(principal)
    return (
        select(
            func.count().label("lead_count"),
            func.count().filter(converted_in_cohort(leads, clock)).label("converted_count"),
        )
        .select_from(leads)
        .where(clock.contains(leads.c.created_at))
        .subquery("lead_totals")
    )


def overview_deals_by_currency(principal: TenantPrincipalContext, clock: ReportClock) -> Subquery:
    deals = visible_deals(principal)
    stage = CrmPipelineStage
    intake = clock.contains(deals.c.created_at)
    open_now = and_(intake, deals.c.closed_at.is_(None), stage.is_closed.is_(False))
    closed = and_(clock.contains(deals.c.closed_at), stage.is_closed.is_(True))
    won = and_(closed, stage.is_won.is_(True))
    lost = and_(closed, stage.is_won.is_(False))
    return (
        select(
            deals.c.currency,
            func.count().filter(intake).label("deal_count"),
            func.count().filter(open_now).label("open_count"),
            func.count().filter(won).label("won_count"),
            func.count().filter(lost).label("lost_count"),
            func.sum(deals.c.amount).filter(open_now).label("open_amount"),
            func.sum(deals.c.amount).filter(won).label("won_amount"),
            func.sum(deals.c.amount).filter(lost).label("lost_amount"),
        )
        .select_from(deals)
        .outerjoin(
            stage,
            and_(
                stage.tenant_id == deals.c.tenant_id,
                stage.pipeline_id == deals.c.pipeline_id,
                stage.id == deals.c.stage_id,
                stage.deleted_at.is_(None),
            ),
        )
        .where(or_(intake, closed))
        .group_by(deals.c.currency)
        .subquery("deals_by_currency")
    )


async def read_overview(
    session: AsyncSession, principal: TenantPrincipalContext, clock: ReportClock
) -> OverviewRead:
    can_read_leads = has_parent_read_permission(principal, CrmEntityType.LEAD)
    can_read_deals = has_parent_read_permission(principal, CrmEntityType.DEAL)
    leads = overview_lead_totals(principal, clock) if can_read_leads else None
    deals = overview_deals_by_currency(principal, clock) if can_read_deals else None
    if leads is not None and deals is not None:
        stmt = select(leads, deals).select_from(leads.outerjoin(deals, true()))
    elif leads is not None:
        stmt = select(leads)
    elif deals is not None:
        stmt = select(deals)
    else:
        raise ForbiddenError()
    if deals is not None:
        stmt = stmt.order_by(deals.c.currency)
    rows = (await session.execute(stmt)).mappings().all()

    lead_read = None
    if leads is not None:
        row = rows[0]
        lead_read = LeadOverviewRead(
            lead_count=row["lead_count"],
            converted_count=row["converted_count"],
            conversion_rate_pct=percentage(row["converted_count"], row["lead_count"]),
        )

    deal_read = None
    if deals is not None:
        counts = dict.fromkeys(("deal_count", "open_count", "won_count", "lost_count"), 0)
        amounts: list[DealAmountRead] = []
        outcomes: tuple[DealOutcome, ...] = ("open", "won", "lost")
        for row in rows:
            if row["currency"] is None:
                continue
            for metric in counts:
                counts[metric] += row[metric]
            for outcome in outcomes:
                count = row[f"{outcome}_count"]
                if count:
                    amounts.append(
                        DealAmountRead(
                            outcome=outcome,
                            currency=row["currency"],
                            deal_count=count,
                            amount=format(row[f"{outcome}_amount"], "f"),
                        )
                    )
        closed_count = counts["won_count"] + counts["lost_count"]
        deal_read = DealOverviewRead(
            **counts,
            win_rate_pct=percentage(counts["won_count"], closed_count),
            amounts=amounts,
        )
    return OverviewRead(**clock.response().model_dump(), leads=lead_read, deals=deal_read)
