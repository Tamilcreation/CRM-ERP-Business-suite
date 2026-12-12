"""Combined chronological CRM timeline service (SQL UNION ALL + batch hydration)."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import status
from sqlalchemy import Select, func, literal, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.activity_service import serialize_activity, serialize_note
from app.modules.crm.models import CrmActivity, CrmEntityType, CrmNote, CrmTask
from app.modules.crm.schemas import TimelineEntryRead
from app.modules.crm.task_service import serialize_task
from app.modules.crm.visibility import resolve_visible_parent, task_visible_expr

_VALID_TIMELINE_KINDS = ("activity", "note", "task")
_PARENT_FK_COLUMN = {
    CrmEntityType.LEAD: "lead_id",
    CrmEntityType.ACCOUNT: "account_id",
    CrmEntityType.CONTACT: "contact_id",
    CrmEntityType.DEAL: "deal_id",
}


def _parse_timeline_kinds(kinds_raw: str | None) -> list[str]:
    if kinds_raw is None:
        return list(_VALID_TIMELINE_KINDS)
    parts = [part.strip() for part in kinds_raw.split(",") if part.strip()]
    if not parts or any(part not in _VALID_TIMELINE_KINDS for part in parts):
        raise AppError(
            "Invalid kinds parameter; expected a comma-separated subset of activity, note, task.",
            code="validation_error",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    deduped: list[str] = []
    for part in parts:
        if part not in deduped:
            deduped.append(part)
    return deduped


def _permitted_kinds(principal: TenantPrincipalContext, requested: list[str]) -> list[str]:
    permitted: list[str] = []
    for kind in requested:
        if kind == "activity" and "crm:activities:read" in principal.permissions:
            permitted.append(kind)
        elif kind == "note" and "crm:notes:read" in principal.permissions:
            permitted.append(kind)
        elif kind == "task" and (
            "crm:tasks:read" in principal.permissions
            or "crm:tasks:read_all" in principal.permissions
        ):
            permitted.append(kind)
    return permitted


async def list_timeline(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    entity_type: CrmEntityType,
    entity_id: UUID,
    kinds: str | None = None,
    limit: int = 25,
    offset: int = 0,
) -> tuple[list[TimelineEntryRead], int]:
    """Return combined timeline for one caller-visible parent CRM record."""
    requested = _parse_timeline_kinds(kinds)
    _, parent_summary = await resolve_visible_parent(
        session, principal, entity_type=entity_type, entity_id=entity_id
    )
    active_kinds = _permitted_kinds(principal, requested)
    if not active_kinds:
        return [], 0

    tenant_id = principal.active_organization_id
    fk_col = _PARENT_FK_COLUMN[entity_type]
    branches: list[Select[Any]] = []
    if "activity" in active_kinds:
        branches.append(
            select(
                literal("activity").label("kind"),
                CrmActivity.id.label("item_id"),
                CrmActivity.occurred_at.label("event_at"),
                CrmActivity.created_at.label("created_at"),
            ).where(
                CrmActivity.tenant_id == tenant_id,
                getattr(CrmActivity, fk_col) == entity_id,
                CrmActivity.deleted_at.is_(None),
            )
        )
    if "note" in active_kinds:
        branches.append(
            select(
                literal("note").label("kind"),
                CrmNote.id.label("item_id"),
                CrmNote.created_at.label("event_at"),
                CrmNote.created_at.label("created_at"),
            ).where(
                CrmNote.tenant_id == tenant_id,
                getattr(CrmNote, fk_col) == entity_id,
                CrmNote.deleted_at.is_(None),
            )
        )
    if "task" in active_kinds:
        branches.append(
            select(
                literal("task").label("kind"),
                CrmTask.id.label("item_id"),
                func.coalesce(CrmTask.completed_at, CrmTask.created_at).label("event_at"),
                CrmTask.created_at.label("created_at"),
            ).where(
                CrmTask.tenant_id == tenant_id,
                getattr(CrmTask, fk_col) == entity_id,
                CrmTask.deleted_at.is_(None),
                task_visible_expr(principal),
            )
        )

    combined = (
        branches[0].subquery()
        if len(branches) == 1
        else union_all(*branches).subquery()
    )
    total = int(
        (await session.execute(select(func.count()).select_from(combined))).scalar_one()
    )
    if total == 0:
        return [], 0

    page_keys = (
        await session.execute(
            select(combined.c.kind, combined.c.item_id)
            .order_by(
                combined.c.event_at.desc(),
                combined.c.created_at.desc(),
                combined.c.item_id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )
    ).all()

    activity_ids = [row.item_id for row in page_keys if row.kind == "activity"]
    note_ids = [row.item_id for row in page_keys if row.kind == "note"]
    task_ids = [row.item_id for row in page_keys if row.kind == "task"]

    summary_map = {(entity_type, entity_id): parent_summary}
    now = datetime.now(UTC)

    activities_by_id: dict[UUID, CrmActivity] = {}
    if activity_ids:
        act_rows = (
            await session.execute(
                select(CrmActivity).where(
                    CrmActivity.tenant_id == tenant_id, CrmActivity.id.in_(activity_ids)
                )
            )
        ).scalars().all()
        activities_by_id = {row.id: row for row in act_rows}

    notes_by_id: dict[UUID, CrmNote] = {}
    if note_ids:
        note_rows = (
            await session.execute(
                select(CrmNote).where(CrmNote.tenant_id == tenant_id, CrmNote.id.in_(note_ids))
            )
        ).scalars().all()
        notes_by_id = {row.id: row for row in note_rows}

    tasks_by_id: dict[UUID, CrmTask] = {}
    if task_ids:
        task_rows = (
            await session.execute(
                select(CrmTask).where(CrmTask.tenant_id == tenant_id, CrmTask.id.in_(task_ids))
            )
        ).scalars().all()
        tasks_by_id = {row.id: row for row in task_rows}

    entries: list[TimelineEntryRead] = []
    for row in page_keys:
        if row.kind == "activity":
            act_row = activities_by_id.get(row.item_id)
            if act_row is not None:
                entries.append(
                    TimelineEntryRead(
                        kind="activity",
                        event_at=act_row.occurred_at,
                        activity=serialize_activity(act_row, summary_map),
                    )
                )
        elif row.kind == "note":
            note_row = notes_by_id.get(row.item_id)
            if note_row is not None:
                entries.append(
                    TimelineEntryRead(
                        kind="note",
                        event_at=note_row.created_at,
                        note=serialize_note(note_row, summary_map),
                    )
                )
        elif row.kind == "task":
            task_row = tasks_by_id.get(row.item_id)
            if task_row is not None:
                entries.append(
                    TimelineEntryRead(
                        kind="task",
                        event_at=task_row.completed_at or task_row.created_at,
                        task=serialize_task(task_row, summary_map, now=now),
                    )
                )

    return entries, total
