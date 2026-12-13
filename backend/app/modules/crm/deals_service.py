"""Service layer for Sub-Phase 2B CRM: pipelines, stages, deals, Kanban, and export."""

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal
from uuid import UUID

from fastapi import Request
from sqlalchemy import Select, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.authentication.rate_limit import _enforce_redis_window_limit
from app.modules.crm.common import (
    EXPORT_MAX_ROWS,
    apply_patch_fields,
    default_org_currency,
    render_csv_rows,
    validate_active_membership,
    validate_branch,
)
from app.modules.crm.models import (
    CrmAccount,
    CrmContact,
    CrmDeal,
    CrmDealTag,
    CrmEntityType,
    CrmPipeline,
    CrmPipelineStage,
)
from app.modules.crm.schemas import (
    MAX_ACTIVE_STAGES_PER_PIPELINE,
    CurrencyTotalRead,
    DealCloseRequest,
    DealCreate,
    DealMoveStageRequest,
    DealRead,
    DealReopenRequest,
    DealUpdate,
    KanbanBoardRead,
    KanbanColumnRead,
    PipelineCreate,
    PipelineRead,
    PipelineStageCreate,
    PipelineStageRead,
    PipelineStageReorderRequest,
    PipelineStageUpdate,
    PipelineUpdate,
)
from app.modules.crm.task_service import auto_cancel_open_tasks_for_parent
from app.modules.crm.visibility import apply_crm_visibility_filter
from app.modules.sales.models import SalesDealLine

_RANK_STEP = Decimal("1000.0000000000")
_MIN_RANK_GAP = Decimal("0.0001000000")
_RANK_QUANT = Decimal("0.0000000001")

DEFAULT_PIPELINE_NAME = "Standard Sales Pipeline"
DEFAULT_PIPELINE_STAGES: tuple[tuple[str, str, int, int, bool, bool, str], ...] = (
    ("New", "new", 0, 10, False, False, "slate"),
    ("Qualified", "qualified", 1, 25, False, False, "sky"),
    ("Proposal", "proposal", 2, 50, False, False, "indigo"),
    ("Negotiation", "negotiation", 3, 75, False, False, "amber"),
    ("Closed Won", "won", 4, 100, True, True, "emerald"),
    ("Closed Lost", "lost", 5, 0, True, False, "rose"),
)


def _quantize_rank(value: Decimal) -> Decimal:
    return value.quantize(_RANK_QUANT, rounding=ROUND_HALF_UP)


async def seed_default_pipeline(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID | None = None,
) -> int:
    """Idempotently seed the default CRM pipeline and 6 standard stages for a tenant."""
    existing = (
        await session.execute(
            select(CrmPipeline.id)
            .where(CrmPipeline.tenant_id == tenant_id, CrmPipeline.deleted_at.is_(None))
            .limit(1)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return 0

    pipeline = CrmPipeline(
        tenant_id=tenant_id,
        name=DEFAULT_PIPELINE_NAME,
        description="Default B2B sales pipeline from initial opportunity through closed outcome.",
        is_default=True,
        is_active=True,
        created_by=actor_user_id,
        updated_by=actor_user_id,
    )
    session.add(pipeline)
    await session.flush()

    for name, slug, position, prob, is_closed, is_won, color in DEFAULT_PIPELINE_STAGES:
        session.add(
            CrmPipelineStage(
                tenant_id=tenant_id,
                pipeline_id=pipeline.id,
                name=name,
                slug=slug,
                position=position,
                probability_pct=prob,
                is_closed=is_closed,
                is_won=is_won,
                color=color,
                created_by=actor_user_id,
                updated_by=actor_user_id,
            )
        )
    await session.flush()
    return 1


# --- Pipelines & Stages ---


async def _load_stages_for_pipelines(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    pipeline_ids: list[UUID],
) -> dict[UUID, list[PipelineStageRead]]:
    if not pipeline_ids:
        return {}
    rows = (
        (
            await session.execute(
                select(CrmPipelineStage)
                .where(
                    CrmPipelineStage.tenant_id == tenant_id,
                    CrmPipelineStage.pipeline_id.in_(pipeline_ids),
                    CrmPipelineStage.deleted_at.is_(None),
                )
                .order_by(CrmPipelineStage.position.asc(), CrmPipelineStage.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    grouped: dict[UUID, list[PipelineStageRead]] = {pid: [] for pid in pipeline_ids}
    for row in rows:
        grouped.setdefault(row.pipeline_id, []).append(PipelineStageRead.model_validate(row))
    return grouped


def _to_pipeline_read(
    pipeline: CrmPipeline,
    stages: list[PipelineStageRead],
) -> PipelineRead:
    return PipelineRead(
        id=pipeline.id,
        tenant_id=pipeline.tenant_id,
        name=pipeline.name,
        description=pipeline.description,
        is_default=pipeline.is_default,
        is_active=pipeline.is_active,
        stages=stages,
        created_at=pipeline.created_at,
        updated_at=pipeline.updated_at,
    )


async def list_pipelines(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    active_only: bool = False,
) -> list[PipelineRead]:
    stmt = select(CrmPipeline).where(
        CrmPipeline.tenant_id == tenant_id,
        CrmPipeline.deleted_at.is_(None),
    )
    if active_only:
        stmt = stmt.where(CrmPipeline.is_active.is_(True))
    pipelines = list(
        (
            await session.execute(
                stmt.order_by(CrmPipeline.is_default.desc(), CrmPipeline.name.asc())
            )
        )
        .scalars()
        .all()
    )
    stage_map = await _load_stages_for_pipelines(
        session, tenant_id=tenant_id, pipeline_ids=[p.id for p in pipelines]
    )
    return [_to_pipeline_read(p, stage_map.get(p.id, [])) for p in pipelines]


async def get_pipeline(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    pipeline_id: UUID,
    for_update: bool = False,
) -> CrmPipeline:
    stmt = select(CrmPipeline).where(
        CrmPipeline.tenant_id == tenant_id,
        CrmPipeline.id == pipeline_id,
        CrmPipeline.deleted_at.is_(None),
    )
    if for_update:
        stmt = stmt.with_for_update()
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Pipeline not found.")
    return row


async def get_pipeline_read(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    pipeline_id: UUID,
) -> PipelineRead:
    pipeline = await get_pipeline(session, tenant_id=tenant_id, pipeline_id=pipeline_id)
    stage_map = await _load_stages_for_pipelines(
        session, tenant_id=tenant_id, pipeline_ids=[pipeline.id]
    )
    return _to_pipeline_read(pipeline, stage_map.get(pipeline.id, []))


async def create_pipeline(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: PipelineCreate,
    request: Request | None = None,
) -> PipelineRead:
    tenant_id = principal.active_organization_id
    if payload.is_default and not payload.is_active:
        raise BadRequestError("Default pipeline must be active.")

    if payload.is_default:
        await session.execute(
            update(CrmPipeline)
            .where(
                CrmPipeline.tenant_id == tenant_id,
                CrmPipeline.is_default.is_(True),
                CrmPipeline.deleted_at.is_(None),
            )
            .values(is_default=False, updated_by=principal.user_id)
        )
        await session.flush()

    pipeline = CrmPipeline(
        tenant_id=tenant_id,
        name=payload.name.strip(),
        description=payload.description.strip() if payload.description else None,
        is_default=payload.is_default,
        is_active=payload.is_active,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(pipeline)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(f"Pipeline '{pipeline.name}' already exists.") from exc

    if payload.stages:
        # The new pipeline row is exclusively owned by this transaction until commit.
        await _check_stage_capacity(session, tenant_id, pipeline.id, adding=len(payload.stages))
        for st in payload.stages:
            session.add(
                CrmPipelineStage(
                    tenant_id=tenant_id,
                    pipeline_id=pipeline.id,
                    name=st.name.strip(),
                    slug=st.slug.strip().lower(),
                    position=st.position,
                    probability_pct=st.probability_pct,
                    is_closed=st.is_closed,
                    is_won=st.is_won,
                    color=st.color.strip().lower(),
                    created_by=principal.user_id,
                    updated_by=principal.user_id,
                )
            )
        try:
            await session.flush()
        except IntegrityError as exc:
            raise ConflictError("Duplicate stage name, slug, or position in pipeline.") from exc

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.pipeline.created",
        resource_type="crm_pipeline",
        resource_id=pipeline.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"name": pipeline.name, "is_default": pipeline.is_default},
    )
    return await get_pipeline_read(session, tenant_id=tenant_id, pipeline_id=pipeline.id)


async def update_pipeline(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    pipeline_id: UUID,
    payload: PipelineUpdate,
    request: Request | None = None,
) -> PipelineRead:
    tenant_id = principal.active_organization_id
    pipeline = await get_pipeline(
        session, tenant_id=tenant_id, pipeline_id=pipeline_id, for_update=True
    )

    was_active = pipeline.is_active
    target_is_active = (
        payload.is_active if "is_active" in payload.model_fields_set else pipeline.is_active
    )
    target_is_default = (
        payload.is_default if "is_default" in payload.model_fields_set else pipeline.is_default
    )

    if target_is_active and not was_active:
        await _check_stage_capacity(session, tenant_id, pipeline_id, adding=0)

    if target_is_default and not target_is_active:
        raise ConflictError("Cannot archive the default pipeline. Assign another default first.")
    if pipeline.is_default and target_is_default is False:
        raise ConflictError(
            "Cannot clear default pipeline directly; promote another pipeline as default first."
        )

    if target_is_default and not pipeline.is_default:
        await session.execute(
            update(CrmPipeline)
            .where(
                CrmPipeline.tenant_id == tenant_id,
                CrmPipeline.id != pipeline.id,
                CrmPipeline.is_default.is_(True),
                CrmPipeline.deleted_at.is_(None),
            )
            .values(is_default=False, updated_by=principal.user_id)
        )
        await session.flush()

    changed = apply_patch_fields(
        pipeline, payload, ("name", "description", "is_default", "is_active")
    )
    pipeline.updated_by = principal.user_id
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError("A pipeline with this name already exists.") from exc

    action = (
        "crm.pipeline.archived"
        if was_active and not pipeline.is_active
        else "crm.pipeline.updated"
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action=action,
        resource_type="crm_pipeline",
        resource_id=pipeline.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"changed_fields": changed},
    )
    return await get_pipeline_read(session, tenant_id=tenant_id, pipeline_id=pipeline.id)


async def delete_pipeline(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    pipeline_id: UUID,
    request: Request | None = None,
) -> None:
    tenant_id = principal.active_organization_id
    pipeline = await get_pipeline(
        session, tenant_id=tenant_id, pipeline_id=pipeline_id, for_update=True
    )
    if pipeline.is_default:
        raise ConflictError("Cannot delete the default pipeline.")

    deal_count = int(
        (
            await session.execute(
                select(func.count())
                .select_from(CrmDeal)
                .where(
                    CrmDeal.tenant_id == tenant_id,
                    CrmDeal.pipeline_id == pipeline.id,
                    CrmDeal.deleted_at.is_(None),
                )
            )
        ).scalar_one()
    )
    if deal_count > 0:
        raise ConflictError(
            f"Cannot delete pipeline while {deal_count} deal(s) remain in this pipeline."
        )

    now = datetime.now(UTC)
    pipeline.deleted_at = now
    pipeline.updated_by = principal.user_id
    await session.execute(
        update(CrmPipelineStage)
        .where(
            CrmPipelineStage.tenant_id == tenant_id,
            CrmPipelineStage.pipeline_id == pipeline.id,
            CrmPipelineStage.deleted_at.is_(None),
        )
        .values(deleted_at=now, updated_by=principal.user_id)
    )
    await session.flush()
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.pipeline.deleted",
        resource_type="crm_pipeline",
        resource_id=pipeline.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
    )


async def _check_stage_capacity(
    session: AsyncSession, tenant_id: UUID, pipeline_id: UUID, *, adding: int
) -> None:
    """Check capacity while the caller holds the parent pipeline lock."""
    count = await session.scalar(
        select(func.count()).select_from(CrmPipelineStage).where(
            CrmPipelineStage.tenant_id == tenant_id,
            CrmPipelineStage.pipeline_id == pipeline_id,
            CrmPipelineStage.deleted_at.is_(None),
        )
    )
    if (count or 0) + adding > MAX_ACTIVE_STAGES_PER_PIPELINE:
        raise ConflictError(f"A pipeline may have at most {MAX_ACTIVE_STAGES_PER_PIPELINE} stages.")


async def create_stage(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    pipeline_id: UUID,
    payload: PipelineStageCreate,
    request: Request | None = None,
) -> CrmPipelineStage:
    tenant_id = principal.active_organization_id
    await get_pipeline(session, tenant_id=tenant_id, pipeline_id=pipeline_id, for_update=True)
    await _check_stage_capacity(session, tenant_id, pipeline_id, adding=1)
    stage = CrmPipelineStage(
        tenant_id=tenant_id,
        pipeline_id=pipeline_id,
        name=payload.name.strip(),
        slug=payload.slug.strip().lower(),
        position=payload.position,
        probability_pct=payload.probability_pct,
        is_closed=payload.is_closed,
        is_won=payload.is_won,
        color=payload.color.strip().lower(),
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(stage)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(
            "Stage slug, name, or position conflicts with an existing stage in this pipeline."
        ) from exc

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.pipeline_stage.created",
        resource_type="crm_pipeline_stage",
        resource_id=stage.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"pipeline_id": str(pipeline_id), "slug": stage.slug},
    )
    return stage


async def update_stage(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    pipeline_id: UUID,
    stage_id: UUID,
    payload: PipelineStageUpdate,
    request: Request | None = None,
) -> CrmPipelineStage:
    tenant_id = principal.active_organization_id
    stage = (
        await session.execute(
            select(CrmPipelineStage)
            .where(
                CrmPipelineStage.tenant_id == tenant_id,
                CrmPipelineStage.pipeline_id == pipeline_id,
                CrmPipelineStage.id == stage_id,
                CrmPipelineStage.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if stage is None:
        raise NotFoundError("Pipeline stage not found.")

    next_closed = (
        payload.is_closed if "is_closed" in payload.model_fields_set else stage.is_closed
    )
    next_won = payload.is_won if "is_won" in payload.model_fields_set else stage.is_won
    if next_won and not next_closed:
        raise BadRequestError("A won stage must also set is_closed=true.")

    if next_closed != stage.is_closed or next_won != stage.is_won:
        deals_in_stage = int(
            (
                await session.execute(
                    select(func.count())
                    .select_from(CrmDeal)
                    .where(
                        CrmDeal.tenant_id == tenant_id,
                        CrmDeal.stage_id == stage.id,
                        CrmDeal.deleted_at.is_(None),
                    )
                )
            ).scalar_one()
        )
        if deals_in_stage > 0:
            raise ConflictError(
                f"Cannot change closed/won flags while {deals_in_stage} deal(s) "
                "reside in this stage."
            )

    changed = apply_patch_fields(
        stage,
        payload,
        ("name", "position", "probability_pct", "is_closed", "is_won", "color"),
    )
    stage.updated_by = principal.user_id
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError("Stage name or position conflicts with an existing stage.") from exc

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.pipeline_stage.updated",
        resource_type="crm_pipeline_stage",
        resource_id=stage.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"changed_fields": changed},
    )
    return stage


async def reorder_stages(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    pipeline_id: UUID,
    payload: PipelineStageReorderRequest,
    request: Request | None = None,
) -> list[PipelineStageRead]:
    tenant_id = principal.active_organization_id
    await get_pipeline(session, tenant_id=tenant_id, pipeline_id=pipeline_id, for_update=True)
    stages = list(
        (
            await session.execute(
                select(CrmPipelineStage)
                .where(
                    CrmPipelineStage.tenant_id == tenant_id,
                    CrmPipelineStage.pipeline_id == pipeline_id,
                    CrmPipelineStage.deleted_at.is_(None),
                )
                .order_by(CrmPipelineStage.id.asc())
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    stage_by_id = {s.id: s for s in stages}
    requested_ids = set(payload.stage_ids)
    if len(requested_ids) != len(payload.stage_ids) or requested_ids != stage_by_id.keys():
        raise ConflictError(
            "stage_ids must contain every active stage in the pipeline exactly once."
        )
    if not stages:
        return []

    offset = max(stage.position for stage in stages) + len(stages) + 1
    if offset + len(stages) - 1 > 2**31 - 1:
        # Legacy INTEGER positions can already reach the database maximum.
        # Find a free contiguous range above the final positions in that case.
        offset = len(stages)
        for position in sorted(stage.position for stage in stages):
            if position >= offset + len(stages):
                break
            offset = max(offset, position + 1)
    for idx, st in enumerate(stages):
        st.position = offset + idx
    await session.flush()

    for idx, sid in enumerate(payload.stage_ids):
        st = stage_by_id[sid]
        st.position = idx
        st.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.pipeline_stage.reordered",
        resource_type="crm_pipeline",
        resource_id=pipeline_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"stage_count": len(stages)},
    )
    ordered = sorted(stages, key=lambda item: item.position)
    for item in ordered:
        await session.refresh(item)
    return [PipelineStageRead.model_validate(item) for item in ordered]


async def delete_stage(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    pipeline_id: UUID,
    stage_id: UUID,
    request: Request | None = None,
) -> None:
    tenant_id = principal.active_organization_id
    await get_pipeline(session, tenant_id=tenant_id, pipeline_id=pipeline_id, for_update=True)
    stage = (
        await session.execute(
            select(CrmPipelineStage)
            .where(
                CrmPipelineStage.tenant_id == tenant_id,
                CrmPipelineStage.pipeline_id == pipeline_id,
                CrmPipelineStage.id == stage_id,
                CrmPipelineStage.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if stage is None:
        raise NotFoundError("Pipeline stage not found.")

    deal_count = int(
        (
            await session.execute(
                select(func.count())
                .select_from(CrmDeal)
                .where(
                    CrmDeal.tenant_id == tenant_id,
                    CrmDeal.stage_id == stage.id,
                    CrmDeal.deleted_at.is_(None),
                )
            )
        ).scalar_one()
    )
    if deal_count > 0:
        raise ConflictError(
            f"Cannot delete stage while {deal_count} deal(s) are assigned to it. "
            "Move those deals first."
        )

    if not stage.is_closed:
        other_open = int(
            (
                await session.execute(
                    select(func.count())
                    .select_from(CrmPipelineStage)
                    .where(
                        CrmPipelineStage.tenant_id == tenant_id,
                        CrmPipelineStage.pipeline_id == pipeline_id,
                        CrmPipelineStage.id != stage.id,
                        CrmPipelineStage.is_closed.is_(False),
                        CrmPipelineStage.deleted_at.is_(None),
                    )
                )
            ).scalar_one()
        )
        if other_open < 1:
            raise ConflictError("Cannot delete the last open stage in a pipeline.")

    stage.deleted_at = datetime.now(UTC)
    stage.updated_by = principal.user_id
    await session.flush()
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.pipeline_stage.deleted",
        resource_type="crm_pipeline_stage",
        resource_id=stage.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"pipeline_id": str(pipeline_id)},
    )


# --- Deals & Kanban ---


async def resolve_open_pipeline_and_stage(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    pipeline_id: UUID | None,
    stage_id: UUID | None,
) -> tuple[CrmPipeline, CrmPipelineStage]:
    """Resolve active pipeline and open initial stage (defaults to org default pipeline)."""
    if pipeline_id is not None:
        pipeline = await get_pipeline(session, tenant_id=tenant_id, pipeline_id=pipeline_id)
    else:
        found_default = (
            await session.execute(
                select(CrmPipeline).where(
                    CrmPipeline.tenant_id == tenant_id,
                    CrmPipeline.is_default.is_(True),
                    CrmPipeline.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if found_default is None:
            raise BadRequestError("No active default pipeline is configured for this organization.")
        pipeline = found_default

    if not pipeline.is_active:
        raise ConflictError("Target pipeline is archived and cannot accept new or incoming deals.")

    if stage_id is not None:
        stage = (
            await session.execute(
                select(CrmPipelineStage).where(
                    CrmPipelineStage.tenant_id == tenant_id,
                    CrmPipelineStage.pipeline_id == pipeline.id,
                    CrmPipelineStage.id == stage_id,
                    CrmPipelineStage.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if stage is None:
            raise NotFoundError("Stage not found in target pipeline.")
        if stage.is_closed:
            raise BadRequestError("Deals cannot start in or transfer into a closed stage.")
        return pipeline, stage

    stage = (
        await session.execute(
            select(CrmPipelineStage)
            .where(
                CrmPipelineStage.tenant_id == tenant_id,
                CrmPipelineStage.pipeline_id == pipeline.id,
                CrmPipelineStage.is_closed.is_(False),
                CrmPipelineStage.deleted_at.is_(None),
            )
            .order_by(CrmPipelineStage.position.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if stage is None:
        raise BadRequestError("Target pipeline has no open stages.")
    return pipeline, stage


async def next_stage_bottom_rank(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    pipeline_id: UUID,
    stage_id: UUID,
) -> Decimal:
    """Compute bottom kanban_rank using ALL non-deleted deals in the stage."""
    max_rank = (
        await session.execute(
            select(func.max(CrmDeal.kanban_rank)).where(
                CrmDeal.tenant_id == tenant_id,
                CrmDeal.pipeline_id == pipeline_id,
                CrmDeal.stage_id == stage_id,
                CrmDeal.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if max_rank is None:
        return _RANK_STEP
    return _quantize_rank(Decimal(max_rank) + _RANK_STEP)


async def validate_deal_linked_entities(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    account_id: UUID | None,
    primary_contact_id: UUID | None,
    branch_id: UUID | None,
) -> None:
    """Enforce caller visibility on linked account/contact and match contact's account_id."""
    tenant_id = principal.active_organization_id
    if branch_id is not None:
        await validate_branch(session, tenant_id=tenant_id, branch_id=branch_id)

    if account_id is not None:
        acct_stmt = select(CrmAccount).where(
            CrmAccount.tenant_id == tenant_id,
            CrmAccount.id == account_id,
            CrmAccount.deleted_at.is_(None),
        )
        acct_stmt = apply_crm_visibility_filter(
            acct_stmt, CrmAccount, principal, read_all_permission="crm:accounts:read_all"
        )
        if (await session.execute(acct_stmt)).scalar_one_or_none() is None:
            raise NotFoundError("Account not found.")

    if primary_contact_id is not None:
        contact_stmt = select(CrmContact).where(
            CrmContact.tenant_id == tenant_id,
            CrmContact.id == primary_contact_id,
            CrmContact.deleted_at.is_(None),
        )
        contact_stmt = apply_crm_visibility_filter(
            contact_stmt, CrmContact, principal, read_all_permission="crm:contacts:read_all"
        )
        contact = (await session.execute(contact_stmt)).scalar_one_or_none()
        if contact is None:
            raise NotFoundError("Contact not found.")
        if contact.account_id is not None and contact.account_id != account_id:
            raise BadRequestError("Primary contact belongs to a different account than the deal.")


async def get_deal(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    deal_id: UUID,
    for_update: bool = False,
) -> CrmDeal:
    stmt = select(CrmDeal).where(
        CrmDeal.tenant_id == principal.active_organization_id,
        CrmDeal.id == deal_id,
        CrmDeal.deleted_at.is_(None),
    )
    stmt = apply_crm_visibility_filter(
        stmt, CrmDeal, principal, read_all_permission="crm:deals:read_all"
    )
    if for_update:
        stmt = stmt.with_for_update()
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Deal not found.")
    return row


def _deal_filtered_query(
    *,
    principal: TenantPrincipalContext,
    pipeline_id: UUID | None = None,
    stage_id: UUID | None = None,
    owner_membership_id: UUID | None = None,
    unassigned: bool = False,
    account_id: UUID | None = None,
    status: Literal["open", "won", "lost"] | None = None,
    tag_id: UUID | None = None,
    q: str | None = None,
) -> Select[tuple[CrmDeal]]:
    if unassigned and owner_membership_id is not None:
        raise BadRequestError("Cannot combine unassigned=true with owner_membership_id.")

    tenant_id = principal.active_organization_id
    stmt = select(CrmDeal).where(
        CrmDeal.tenant_id == tenant_id,
        CrmDeal.deleted_at.is_(None),
    )
    stmt = apply_crm_visibility_filter(
        stmt,
        CrmDeal,
        principal,
        read_all_permission="crm:deals:read_all",
        allow_unassigned=False,
    )
    if pipeline_id is not None:
        stmt = stmt.where(CrmDeal.pipeline_id == pipeline_id)
    if stage_id is not None:
        stmt = stmt.where(CrmDeal.stage_id == stage_id)
    if unassigned:
        stmt = stmt.where(CrmDeal.owner_membership_id.is_(None))
    elif owner_membership_id is not None:
        stmt = stmt.where(CrmDeal.owner_membership_id == owner_membership_id)
    if account_id is not None:
        stmt = stmt.where(CrmDeal.account_id == account_id)
    if status is not None:
        stmt = stmt.join(
            CrmPipelineStage,
            (CrmPipelineStage.id == CrmDeal.stage_id)
            & (CrmPipelineStage.tenant_id == CrmDeal.tenant_id),
        )
        if status == "open":
            stmt = stmt.where(CrmPipelineStage.is_closed.is_(False))
        elif status == "won":
            stmt = stmt.where(CrmPipelineStage.is_won.is_(True))
        else:
            stmt = stmt.where(
                CrmPipelineStage.is_closed.is_(True), CrmPipelineStage.is_won.is_(False)
            )
    if tag_id is not None:
        stmt = stmt.join(
            CrmDealTag,
            (CrmDealTag.deal_id == CrmDeal.id) & (CrmDealTag.tenant_id == CrmDeal.tenant_id),
        ).where(CrmDealTag.tag_id == tag_id)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(CrmDeal.title.ilike(pattern))
    return stmt


async def list_deals(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    pipeline_id: UUID | None = None,
    stage_id: UUID | None = None,
    owner_membership_id: UUID | None = None,
    unassigned: bool = False,
    account_id: UUID | None = None,
    status: Literal["open", "won", "lost"] | None = None,
    tag_id: UUID | None = None,
    q: str | None = None,
    sort_by: Literal[
        "created_at", "updated_at", "amount", "expected_close_date", "kanban_rank"
    ] = "created_at",
    sort_dir: Literal["asc", "desc"] = "desc",
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[CrmDeal], int]:
    base = _deal_filtered_query(
        principal=principal,
        pipeline_id=pipeline_id,
        stage_id=stage_id,
        owner_membership_id=owner_membership_id,
        unassigned=unassigned,
        account_id=account_id,
        status=status,
        tag_id=tag_id,
        q=q,
    )
    total = int(
        (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    )
    sort_col: Any = getattr(CrmDeal, sort_by)
    order_clause = sort_col.asc() if sort_dir == "asc" else sort_col.desc()
    stmt = base.order_by(order_clause, CrmDeal.id.asc()).limit(limit).offset(offset)
    rows = list((await session.execute(stmt)).scalars().all())
    return rows, total


async def export_deals_csv(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    pipeline_id: UUID | None = None,
    stage_id: UUID | None = None,
    owner_membership_id: UUID | None = None,
    unassigned: bool = False,
    account_id: UUID | None = None,
    status: Literal["open", "won", "lost"] | None = None,
    tag_id: UUID | None = None,
    q: str | None = None,
    request: Request | None = None,
) -> str:
    tenant_id = principal.active_organization_id
    await _enforce_redis_window_limit(
        key=f"ratelimit:crm_deals_export:{tenant_id}:{principal.user_id}",
        max_attempts=10,
        window_sec=300,
        message="Too many CRM deal export requests. Please try again later.",
    )

    base = _deal_filtered_query(
        principal=principal,
        pipeline_id=pipeline_id,
        stage_id=stage_id,
        owner_membership_id=owner_membership_id,
        unassigned=unassigned,
        account_id=account_id,
        status=status,
        tag_id=tag_id,
        q=q,
    )
    stmt = base.order_by(CrmDeal.created_at.desc()).limit(EXPORT_MAX_ROWS + 1)
    rows = list((await session.scalars(stmt)).all())
    if len(rows) > EXPORT_MAX_ROWS:
        raise BadRequestError(f"Export exceeds the {EXPORT_MAX_ROWS}-row limit. Narrow filters.")

    csv_text = render_csv_rows(
        [
            "id",
            "title",
            "pipeline_id",
            "stage_id",
            "amount",
            "currency",
            "expected_close_date",
            "closed_at",
            "win_loss_reason",
            "created_at",
        ],
        [
            [
                row.id,
                row.title,
                row.pipeline_id,
                row.stage_id,
                row.amount,
                row.currency,
                row.expected_close_date.isoformat() if row.expected_close_date else "",
                row.closed_at.isoformat() if row.closed_at else "",
                row.win_loss_reason,
                row.created_at.isoformat(),
            ]
            for row in rows
        ],
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.deal.exported",
        resource_type="crm_deal",
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"row_count": len(rows), "status_filter": status},
    )
    return csv_text


async def create_deal(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: DealCreate,
    idempotency_key: str | None = None,
    request: Request | None = None,
) -> DealRead:
    tenant_id = principal.active_organization_id
    idem_id: UUID | None = None
    if idempotency_key is not None and idempotency_key.strip():
        idem_id, replay = await begin_idempotency(
            session,
            tenant_id=tenant_id,
            actor_user_id=principal.user_id,
            scope="crm.deal.create",
            raw_key=idempotency_key,
            payload=payload.model_dump(mode="json"),
        )
        if replay is not None:
            return DealRead.model_validate(replay.body)

    owner_id = principal.membership_id
    if payload.owner_membership_id is not None and payload.owner_membership_id != owner_id:
        if "crm:deals:assign" not in principal.permissions:
            raise ForbiddenError("Assigning deals to other users requires crm:deals:assign.")
        await validate_active_membership(
            session, tenant_id=tenant_id, membership_id=payload.owner_membership_id
        )
        owner_id = payload.owner_membership_id

    pipeline, stage = await resolve_open_pipeline_and_stage(
        session,
        tenant_id=tenant_id,
        pipeline_id=payload.pipeline_id,
        stage_id=payload.stage_id,
    )
    await validate_deal_linked_entities(
        session,
        principal=principal,
        account_id=payload.account_id,
        primary_contact_id=payload.primary_contact_id,
        branch_id=payload.branch_id,
    )
    currency = payload.currency or await default_org_currency(session, tenant_id)
    rank = await next_stage_bottom_rank(
        session, tenant_id=tenant_id, pipeline_id=pipeline.id, stage_id=stage.id
    )

    deal = CrmDeal(
        tenant_id=tenant_id,
        pipeline_id=pipeline.id,
        stage_id=stage.id,
        account_id=payload.account_id,
        primary_contact_id=payload.primary_contact_id,
        owner_membership_id=owner_id,
        branch_id=payload.branch_id,
        title=payload.title.strip(),
        amount=payload.amount,
        currency=currency,
        expected_close_date=payload.expected_close_date,
        kanban_rank=rank,
        version=1,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(deal)
    await session.flush()
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.deal.created",
        resource_type="crm_deal",
        resource_id=deal.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"pipeline_id": str(pipeline.id), "stage_id": str(stage.id)},
    )
    await session.refresh(deal)
    result = DealRead.model_validate(deal)
    if idem_id is not None:
        await complete_idempotency(
            session,
            idempotency_id=idem_id,
            response_status=201,
            response_body=result.model_dump(mode="json"),
        )
    return result


async def update_deal(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    deal_id: UUID,
    payload: DealUpdate,
    request: Request | None = None,
) -> CrmDeal:
    tenant_id = principal.active_organization_id
    deal = await get_deal(session, principal=principal, deal_id=deal_id, for_update=True)

    current_stage = (
        await session.execute(
            select(CrmPipelineStage).where(
                CrmPipelineStage.tenant_id == tenant_id,
                CrmPipelineStage.id == deal.stage_id,
            )
        )
    ).scalar_one()
    if deal.closed_at is not None or current_stage.is_closed:
        raise ConflictError("Closed deals cannot be edited via PATCH; use /reopen first.")

    if "expected_version" in payload.model_fields_set and payload.expected_version is not None:
        if deal.version != payload.expected_version:
            raise ConflictError("Deal was modified concurrently; refresh and retry.")

    fields_set = payload.model_fields_set
    previous_owner = deal.owner_membership_id
    next_owner = payload.owner_membership_id
    owner_changed = "owner_membership_id" in fields_set and next_owner != previous_owner
    if owner_changed:
        if "crm:deals:assign" not in principal.permissions:
            raise ForbiddenError("Missing permission: crm:deals:assign")
        if next_owner is not None:
            try:
                await validate_active_membership(
                    session, tenant_id=tenant_id, membership_id=next_owner
                )
            except BadRequestError:
                raise NotFoundError("Deal owner not found.") from None

    editable_fields = (
        "title", "amount", "currency", "account_id", "primary_contact_id",
        "branch_id", "expected_close_date",
    )
    changed_fields = tuple(
        field for field in editable_fields
        if field in fields_set and getattr(payload, field) != getattr(deal, field)
    )
    transferring_pipeline = "pipeline_id" in fields_set and payload.pipeline_id != deal.pipeline_id
    if transferring_pipeline:
        if "stage_id" not in fields_set or "expected_version" not in fields_set:
            raise BadRequestError(
                "Cross-pipeline transfer requires pipeline_id, stage_id, and expected_version."
            )
        if payload.expected_version is None or deal.version != payload.expected_version:
            raise ConflictError("Deal was modified concurrently; refresh and retry.")
        previous_pipeline_id = deal.pipeline_id
        target_pipeline, target_stage = await resolve_open_pipeline_and_stage(
            session,
            tenant_id=tenant_id,
            pipeline_id=payload.pipeline_id,
            stage_id=payload.stage_id,
        )
        deal.pipeline_id = target_pipeline.id
        deal.stage_id = target_stage.id
        deal.kanban_rank = await next_stage_bottom_rank(
            session,
            tenant_id=tenant_id,
            pipeline_id=target_pipeline.id,
            stage_id=target_stage.id,
        )
        await record_audit_event(
            session,
            tenant_id=tenant_id,
            action="crm.deal.pipeline_transferred",
            resource_type="crm_deal",
            resource_id=deal.id,
            actor_user_id=principal.user_id,
            actor_membership_id=principal.membership_id,
            request=request,
            metadata={
                "from_pipeline_id": str(previous_pipeline_id),
                "to_pipeline_id": str(target_pipeline.id),
                "to_stage_id": str(target_stage.id),
            },
        )
    elif "stage_id" in fields_set and payload.stage_id != deal.stage_id:
        raise BadRequestError(
            "Cannot change stage via PATCH without a pipeline transfer; "
            "use /move-stage, /close, or /reopen."
        )

    if {"amount", "currency"}.intersection(changed_fields):
        active_line_count = int(
            (
                await session.execute(
                    select(func.count())
                    .select_from(SalesDealLine)
                    .where(
                        SalesDealLine.tenant_id == tenant_id,
                        SalesDealLine.deal_id == deal.id,
                        SalesDealLine.deleted_at.is_(None),
                    )
                )
            ).scalar_one()
        )
        if active_line_count > 0:
            raise ConflictError(
                "Deal amount and currency are managed by active deal line items; "
                "edit or remove the line items instead."
            )

    next_account_id = payload.account_id if "account_id" in fields_set else deal.account_id
    next_contact_id = (
        payload.primary_contact_id
        if "primary_contact_id" in fields_set
        else deal.primary_contact_id
    )
    next_branch_id = payload.branch_id if "branch_id" in fields_set else deal.branch_id
    if {"account_id", "primary_contact_id", "branch_id"}.intersection(changed_fields):
        await validate_deal_linked_entities(
            session,
            principal=principal,
            account_id=next_account_id,
            primary_contact_id=next_contact_id,
            branch_id=next_branch_id,
        )

    changed = apply_patch_fields(deal, payload, changed_fields)
    metadata: dict[str, Any] = {"changed_fields": changed}
    if owner_changed:
        deal.owner_membership_id = next_owner
        changed.append("owner_membership_id")
        metadata["old_owner_membership_id"] = str(previous_owner) if previous_owner else None
        metadata["new_owner_membership_id"] = str(next_owner) if next_owner else None
    if transferring_pipeline:
        changed.extend(["pipeline_id", "stage_id"])
    if not changed:
        return deal

    deal.version += 1
    deal.updated_by = principal.user_id
    await session.flush()
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.deal.updated",
        resource_type="crm_deal",
        resource_id=deal.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata=metadata,
    )
    await session.refresh(deal)
    return deal


async def delete_deal(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    deal_id: UUID,
    request: Request | None = None,
) -> None:
    deal = await get_deal(session, principal=principal, deal_id=deal_id, for_update=True)
    deal.deleted_at = datetime.now(UTC)
    deal.updated_by = principal.user_id
    await session.flush()
    await auto_cancel_open_tasks_for_parent(
        session,
        principal=principal,
        entity_type=CrmEntityType.DEAL,
        entity_id=deal.id,
        request=request,
    )
    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        action="crm.deal.deleted",
        resource_type="crm_deal",
        resource_id=deal.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
    )


async def _load_visible_neighbor(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    neighbor_id: UUID,
    moved_deal_id: UUID,
    pipeline_id: UUID,
    target_stage_id: UUID,
) -> CrmDeal:
    if neighbor_id == moved_deal_id:
        raise BadRequestError("after_deal_id/before_deal_id cannot equal the moved deal id.")
    stmt = select(CrmDeal).where(
        CrmDeal.tenant_id == principal.active_organization_id,
        CrmDeal.id == neighbor_id,
        CrmDeal.deleted_at.is_(None),
    )
    stmt = apply_crm_visibility_filter(
        stmt, CrmDeal, principal, read_all_permission="crm:deals:read_all"
    )
    neighbor = (await session.execute(stmt)).scalar_one_or_none()
    if neighbor is None:
        raise NotFoundError("Neighbor deal not found.")
    if neighbor.pipeline_id != pipeline_id or neighbor.stage_id != target_stage_id:
        raise ConflictError("Neighbor deal is no longer in the target stage; refresh and retry.")
    return neighbor


async def _rebalance_stage_ranks(
    session: AsyncSession,
    *,
    stage_deals: list[CrmDeal],
) -> None:
    """Re-space ALL non-deleted deals in a stage cleanly on 1000-unit steps."""
    for idx, d in enumerate(stage_deals, start=1):
        d.kanban_rank = _quantize_rank(_RANK_STEP * idx)
    await session.flush()


def _compute_bounds_in_stage(
    stage_deals: list[CrmDeal],
    *,
    after_deal_id: UUID | None,
    before_deal_id: UUID | None,
) -> tuple[Decimal, Decimal | None]:
    """Resolve adjacent DB ranks in the stage, accounting for any interleaved hidden deals."""
    pos_by_id = {d.id: idx for idx, d in enumerate(stage_deals)}
    if after_deal_id is not None and after_deal_id not in pos_by_id:
        raise ConflictError("Neighbor deal is no longer in the target stage; refresh and retry.")
    if before_deal_id is not None and before_deal_id not in pos_by_id:
        raise ConflictError("Neighbor deal is no longer in the target stage; refresh and retry.")

    if after_deal_id is not None and before_deal_id is not None:
        after_idx = pos_by_id[after_deal_id]
        before_idx = pos_by_id[before_deal_id]
        if after_idx >= before_idx:
            raise ConflictError("Stage card order changed concurrently; refresh and retry.")
        # Take the immediate DB successor of after_deal so interleaved hidden deals never collide
        return Decimal(stage_deals[after_idx].kanban_rank), Decimal(
            stage_deals[after_idx + 1].kanban_rank
        )

    if after_deal_id is not None:
        after_idx = pos_by_id[after_deal_id]
        lower = Decimal(stage_deals[after_idx].kanban_rank)
        upper = (
            Decimal(stage_deals[after_idx + 1].kanban_rank)
            if after_idx + 1 < len(stage_deals)
            else None
        )
        return lower, upper

    if before_deal_id is not None:
        before_idx = pos_by_id[before_deal_id]
        upper = Decimal(stage_deals[before_idx].kanban_rank)
        lower = Decimal(stage_deals[before_idx - 1].kanban_rank) if before_idx > 0 else Decimal("0")
        return lower, upper

    if not stage_deals:
        return Decimal("0"), None
    return Decimal(stage_deals[-1].kanban_rank), None


async def move_deal_stage(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    deal_id: UUID,
    payload: DealMoveStageRequest,
    request: Request | None = None,
) -> CrmDeal:
    """Move an open deal across open stages with optimistic versioning and stage-wide ranking."""
    tenant_id = principal.active_organization_id
    deal = await get_deal(session, principal=principal, deal_id=deal_id, for_update=True)
    if deal.version != payload.expected_version:
        raise ConflictError("Deal was updated concurrently; refresh the board and retry.")

    current_stage = (
        await session.execute(
            select(CrmPipelineStage).where(
                CrmPipelineStage.tenant_id == tenant_id,
                CrmPipelineStage.id == deal.stage_id,
            )
        )
    ).scalar_one()
    if deal.closed_at is not None or current_stage.is_closed:
        raise ConflictError("Use /reopen before moving a closed deal.")

    pipeline = await get_pipeline(session, tenant_id=tenant_id, pipeline_id=deal.pipeline_id)
    if not pipeline.is_active:
        raise ConflictError("Pipeline is archived and deals cannot be moved.")

    target_stage = (
        await session.execute(
            select(CrmPipelineStage)
            .where(
                CrmPipelineStage.tenant_id == tenant_id,
                CrmPipelineStage.pipeline_id == deal.pipeline_id,
                CrmPipelineStage.id == payload.target_stage_id,
                CrmPipelineStage.deleted_at.is_(None),
            )
            .with_for_update(read=True)
        )
    ).scalar_one_or_none()
    if target_stage is None:
        raise NotFoundError("Target stage not found in this pipeline.")
    if target_stage.is_closed:
        raise BadRequestError("Use /close to transition a deal into a closed stage.")

    if payload.after_deal_id is not None:
        await _load_visible_neighbor(
            session,
            principal=principal,
            neighbor_id=payload.after_deal_id,
            moved_deal_id=deal.id,
            pipeline_id=deal.pipeline_id,
            target_stage_id=target_stage.id,
        )
    if payload.before_deal_id is not None:
        await _load_visible_neighbor(
            session,
            principal=principal,
            neighbor_id=payload.before_deal_id,
            moved_deal_id=deal.id,
            pipeline_id=deal.pipeline_id,
            target_stage_id=target_stage.id,
        )

    # Lock ALL non-deleted deals in target stage regardless of visibility for collision-free ranking
    all_stage_deals = list(
        (
            await session.execute(
                select(CrmDeal)
                .where(
                    CrmDeal.tenant_id == tenant_id,
                    CrmDeal.pipeline_id == deal.pipeline_id,
                    CrmDeal.stage_id == target_stage.id,
                    CrmDeal.deleted_at.is_(None),
                    CrmDeal.id != deal.id,
                )
                .order_by(CrmDeal.kanban_rank.asc(), CrmDeal.id.asc())
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )

    lower_rank, upper_rank = _compute_bounds_in_stage(
        all_stage_deals,
        after_deal_id=payload.after_deal_id,
        before_deal_id=payload.before_deal_id,
    )
    if upper_rank is not None and (upper_rank - lower_rank) < _MIN_RANK_GAP:
        await _rebalance_stage_ranks(session, stage_deals=all_stage_deals)
        lower_rank, upper_rank = _compute_bounds_in_stage(
            all_stage_deals,
            after_deal_id=payload.after_deal_id,
            before_deal_id=payload.before_deal_id,
        )

    new_rank = (
        _quantize_rank(lower_rank + _RANK_STEP)
        if upper_rank is None
        else _quantize_rank((lower_rank + upper_rank) / Decimal("2"))
    )

    previous_stage_id = deal.stage_id
    deal.stage_id = target_stage.id
    deal.kanban_rank = new_rank
    deal.version += 1
    deal.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.deal.stage_moved",
        resource_type="crm_deal",
        resource_id=deal.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "from_stage_id": str(previous_stage_id),
            "to_stage_id": str(target_stage.id),
        },
    )
    await session.refresh(deal)
    return deal


async def close_deal(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    deal_id: UUID,
    payload: DealCloseRequest,
    request: Request | None = None,
) -> CrmDeal:
    """Close an open deal into a won or lost stage with mandatory win_loss_reason."""
    tenant_id = principal.active_organization_id
    deal = await get_deal(session, principal=principal, deal_id=deal_id, for_update=True)
    if deal.version != payload.expected_version:
        raise ConflictError("Deal was updated concurrently; refresh and retry.")

    current_stage = (
        await session.execute(
            select(CrmPipelineStage).where(
                CrmPipelineStage.tenant_id == tenant_id,
                CrmPipelineStage.id == deal.stage_id,
            )
        )
    ).scalar_one()
    if deal.closed_at is not None or current_stage.is_closed:
        raise ConflictError("Deal is already closed.")

    target_stage = (
        await session.execute(
            select(CrmPipelineStage)
            .where(
                CrmPipelineStage.tenant_id == tenant_id,
                CrmPipelineStage.pipeline_id == deal.pipeline_id,
                CrmPipelineStage.id == payload.target_stage_id,
                CrmPipelineStage.deleted_at.is_(None),
            )
            .with_for_update(read=True)
        )
    ).scalar_one_or_none()
    if target_stage is None:
        raise NotFoundError("Target stage not found in this pipeline.")
    if not target_stage.is_closed:
        raise BadRequestError("Target stage for /close must be a closed (won or lost) stage.")

    previous_stage_id = deal.stage_id
    deal.stage_id = target_stage.id
    deal.closed_at = datetime.now(UTC)
    deal.win_loss_reason = payload.win_loss_reason
    deal.kanban_rank = await next_stage_bottom_rank(
        session, tenant_id=tenant_id, pipeline_id=deal.pipeline_id, stage_id=target_stage.id
    )
    deal.version += 1
    deal.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.deal.closed",
        resource_type="crm_deal",
        resource_id=deal.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "from_stage_id": str(previous_stage_id),
            "to_stage_id": str(target_stage.id),
            "outcome": "won" if target_stage.is_won else "lost",
        },
    )
    await session.refresh(deal)
    return deal


async def reopen_deal(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    deal_id: UUID,
    payload: DealReopenRequest,
    request: Request | None = None,
) -> CrmDeal:
    """Reopen a closed deal back into an open stage (Manager / Admin only)."""
    tenant_id = principal.active_organization_id
    deal = await get_deal(session, principal=principal, deal_id=deal_id, for_update=True)
    if deal.version != payload.expected_version:
        raise ConflictError("Deal was updated concurrently; refresh and retry.")

    current_stage = (
        await session.execute(
            select(CrmPipelineStage).where(
                CrmPipelineStage.tenant_id == tenant_id,
                CrmPipelineStage.id == deal.stage_id,
            )
        )
    ).scalar_one()
    if deal.closed_at is None and not current_stage.is_closed:
        raise ConflictError("Deal is already open.")

    pipeline = await get_pipeline(session, tenant_id=tenant_id, pipeline_id=deal.pipeline_id)
    if not pipeline.is_active:
        raise ConflictError("Pipeline is archived; reactivate it before reopening deals.")

    target_stage = (
        await session.execute(
            select(CrmPipelineStage)
            .where(
                CrmPipelineStage.tenant_id == tenant_id,
                CrmPipelineStage.pipeline_id == deal.pipeline_id,
                CrmPipelineStage.id == payload.target_stage_id,
                CrmPipelineStage.deleted_at.is_(None),
            )
            .with_for_update(read=True)
        )
    ).scalar_one_or_none()
    if target_stage is None:
        raise NotFoundError("Target stage not found in this pipeline.")
    if target_stage.is_closed:
        raise BadRequestError("Target stage for /reopen must be an open stage.")

    previous_stage_id = deal.stage_id
    deal.stage_id = target_stage.id
    deal.closed_at = None
    deal.win_loss_reason = None
    deal.kanban_rank = await next_stage_bottom_rank(
        session, tenant_id=tenant_id, pipeline_id=deal.pipeline_id, stage_id=target_stage.id
    )
    deal.version += 1
    deal.updated_by = principal.user_id
    await session.flush()

    meta: dict[str, Any] = {
        "from_stage_id": str(previous_stage_id),
        "to_stage_id": str(target_stage.id),
    }
    if payload.reason and payload.reason.strip():
        meta["reason"] = payload.reason.strip()
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.deal.reopened",
        resource_type="crm_deal",
        resource_id=deal.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata=meta,
    )
    await session.refresh(deal)
    return deal


async def get_kanban_board(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    pipeline_id: UUID,
    per_stage_limit: int = 20,
    owner_membership_id: UUID | None = None,
    unassigned: bool = False,
    tag_id: UUID | None = None,
    q: str | None = None,
) -> KanbanBoardRead:
    """Load bounded Kanban columns with strictly visible counts, cards, and currency totals."""
    tenant_id = principal.active_organization_id
    pipeline_read = await get_pipeline_read(
        session, tenant_id=tenant_id, pipeline_id=pipeline_id
    )

    visible_subq = _deal_filtered_query(
        principal=principal,
        pipeline_id=pipeline_id,
        owner_membership_id=owner_membership_id,
        unassigned=unassigned,
        tag_id=tag_id,
        q=q,
    ).subquery()

    # Window query returning up to `per_stage_limit` visible deals per stage
    ranked = select(
        visible_subq.c.id.label("deal_id"),
        func.row_number()
        .over(
            partition_by=visible_subq.c.stage_id,
            order_by=(visible_subq.c.kanban_rank.asc(), visible_subq.c.id.asc()),
        )
        .label("rn"),
    ).subquery()

    card_rows = (
        (
            await session.execute(
                select(CrmDeal)
                .join(ranked, CrmDeal.id == ranked.c.deal_id)
                .where(ranked.c.rn <= per_stage_limit)
                .order_by(CrmDeal.kanban_rank.asc(), CrmDeal.id.asc())
            )
        )
        .scalars()
        .all()
    )

    cards_by_stage: dict[UUID, list[DealRead]] = {}
    for d in card_rows:
        cards_by_stage.setdefault(d.stage_id, []).append(DealRead.model_validate(d))

    # Visible-only counts and sums grouped by (stage_id, currency)
    agg_rows = (
        await session.execute(
            select(
                visible_subq.c.stage_id,
                visible_subq.c.currency,
                func.count().label("deal_count"),
                func.coalesce(func.sum(visible_subq.c.amount), Decimal("0.00")).label(
                    "total_amount"
                ),
            ).group_by(visible_subq.c.stage_id, visible_subq.c.currency)
        )
    ).all()

    totals_by_stage: dict[UUID, list[CurrencyTotalRead]] = {}
    counts_by_stage: dict[UUID, int] = {}
    for row in agg_rows:
        sid = row.stage_id
        cnt = int(row.deal_count)
        counts_by_stage[sid] = counts_by_stage.get(sid, 0) + cnt
        totals_by_stage.setdefault(sid, []).append(
            CurrencyTotalRead(
                currency=str(row.currency),
                total_amount=Decimal(row.total_amount),
                deal_count=cnt,
            )
        )

    columns: list[KanbanColumnRead] = []
    for stage in pipeline_read.stages:
        stage_cards = cards_by_stage.get(stage.id, [])
        total_cnt = counts_by_stage.get(stage.id, 0)
        stage_totals = sorted(totals_by_stage.get(stage.id, []), key=lambda t: t.currency)
        columns.append(
            KanbanColumnRead(
                stage=stage,
                deals=stage_cards,
                total_count=total_cnt,
                has_more=total_cnt > len(stage_cards),
                totals_by_currency=stage_totals,
            )
        )
    return KanbanBoardRead(pipeline=pipeline_read, columns=columns)
