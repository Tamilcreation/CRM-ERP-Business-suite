"""Current stage distribution for one readable pipeline."""

from collections.abc import Sequence
from uuid import UUID

from pydantic import BaseModel, NonNegativeInt
from sqlalchemy import Select, and_, func, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ForbiddenError, NotFoundError
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.models import CrmEntityType, CrmPipeline, CrmPipelineStage
from app.modules.crm.reports.core import ReportClock, visible_deals
from app.modules.crm.reports.overview import DealOutcome
from app.modules.crm.reports.schemas import FunnelFilters, ReportRead
from app.modules.crm.visibility import has_parent_read_permission


class FunnelAmountRead(BaseModel):
    currency: str
    deal_count: NonNegativeInt
    amount: str


class FunnelStageRead(BaseModel):
    stage_id: UUID
    stage_label: str
    position: NonNegativeInt
    outcome: DealOutcome
    deal_count: NonNegativeInt
    amounts: list[FunnelAmountRead]


class PipelineFunnelRead(ReportRead):
    pipeline_id: UUID
    pipeline_label: str
    archived: bool
    stages: list[FunnelStageRead]


def funnel_statement(
    principal: TenantPrincipalContext, clock: ReportClock, filters: FunnelFilters
) -> Select[tuple[UUID, str, bool, UUID, str, int, bool, bool, str, int, object]]:
    deals = visible_deals(principal)
    pipeline, stage = CrmPipeline, CrmPipelineStage
    grouped = (
        select(
            deals.c.tenant_id,
            deals.c.pipeline_id,
            deals.c.stage_id,
            deals.c.currency,
            func.count().label("deal_count"),
            func.sum(deals.c.amount).label("amount"),
        )
        .where(deals.c.pipeline_id == filters.pipeline_id, clock.contains(deals.c.created_at))
        .group_by(deals.c.tenant_id, deals.c.pipeline_id, deals.c.stage_id, deals.c.currency)
    )
    if filters.currency is not None:
        grouped = grouped.where(deals.c.currency == filters.currency)
    totals = grouped.subquery("stage_amounts")
    return (
        select(
            pipeline.id.label("pipeline_id"),
            pipeline.name.label("pipeline_label"),
            pipeline.is_active,
            stage.id.label("stage_id"),
            stage.name.label("stage_label"),
            stage.position,
            stage.is_closed,
            stage.is_won,
            totals.c.currency,
            totals.c.deal_count,
            totals.c.amount,
        )
        .select_from(pipeline)
        .outerjoin(
            stage,
            and_(
                stage.tenant_id == pipeline.tenant_id,
                stage.pipeline_id == pipeline.id,
                stage.deleted_at.is_(None),
            ),
        )
        .outerjoin(
            totals,
            and_(
                totals.c.tenant_id == stage.tenant_id,
                totals.c.pipeline_id == stage.pipeline_id,
                totals.c.stage_id == stage.id,
            ),
        )
        .where(
            pipeline.tenant_id == principal.active_organization_id,
            pipeline.id == filters.pipeline_id,
            pipeline.deleted_at.is_(None),
        )
        .order_by(stage.position, stage.id, totals.c.currency)
    )


def stage_outcome(row: RowMapping) -> DealOutcome:
    if not row["is_closed"]:
        return "open"
    return "won" if row["is_won"] else "lost"


async def funnel_rows(
    session: AsyncSession,
    principal: TenantPrincipalContext,
    clock: ReportClock,
    filters: FunnelFilters,
    *,
    limit: int | None = None,
) -> Sequence[RowMapping]:
    if not has_parent_read_permission(principal, CrmEntityType.DEAL):
        raise ForbiddenError()
    rows = (
        await session.execute(funnel_statement(principal, clock, filters).limit(limit))
    ).mappings().all()
    if not rows:
        raise NotFoundError("Pipeline not found.")
    return rows


async def read_funnel(
    session: AsyncSession,
    principal: TenantPrincipalContext,
    clock: ReportClock,
    filters: FunnelFilters,
) -> PipelineFunnelRead:
    rows = await funnel_rows(session, principal, clock, filters)
    definition = rows[0]
    stages: dict[UUID, FunnelStageRead] = {}
    for row in rows:
        stage_id = row["stage_id"]
        if stage_id is None:
            continue
        if stage_id not in stages:
            stages[stage_id] = FunnelStageRead(
                stage_id=stage_id,
                stage_label=row["stage_label"],
                position=row["position"],
                outcome=stage_outcome(row),
                deal_count=0,
                amounts=[],
            )
        if row["currency"] is not None:
            stages[stage_id].deal_count += row["deal_count"]
            stages[stage_id].amounts.append(
                FunnelAmountRead(
                    currency=row["currency"],
                    deal_count=row["deal_count"],
                    amount=format(row["amount"], "f"),
                )
            )
    return PipelineFunnelRead(
        **clock.response().model_dump(),
        pipeline_id=definition["pipeline_id"],
        pipeline_label=definition["pipeline_label"],
        archived=not definition["is_active"],
        stages=list(stages.values()),
    )
