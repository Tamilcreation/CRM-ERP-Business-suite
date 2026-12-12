"""Service layer for Sub-Phase 2C CRM Notes and Activities."""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import Request
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.common import apply_patch_fields, escape_like_pattern
from app.modules.crm.models import (
    CrmActivity,
    CrmEntityType,
    CrmNote,
    LeadStatus,
)
from app.modules.crm.schemas import (
    ActivityCreate,
    ActivityRead,
    ActivityUpdate,
    CrmParentSummaryRead,
    NoteCreate,
    NoteRead,
    NoteUpdate,
)
from app.modules.crm.visibility import (
    can_moderate_parent_child,
    child_parent_visible_expr,
    extract_parent_ref,
    hydrate_parent_summaries,
    parent_fk_columns,
    resolve_visible_parent,
)

_PARENT_COLUMN_BY_TYPE: dict[CrmEntityType, str] = {
    CrmEntityType.LEAD: "lead_id",
    CrmEntityType.ACCOUNT: "account_id",
    CrmEntityType.CONTACT: "contact_id",
    CrmEntityType.DEAL: "deal_id",
}


def serialize_note(
    row: CrmNote,
    summary_map: dict[tuple[CrmEntityType, UUID], CrmParentSummaryRead],
) -> NoteRead:
    """Build NoteRead with embedded parent summary."""
    dto = NoteRead.model_validate(row)
    ref = extract_parent_ref(row)
    if ref is not None:
        dto.parent = summary_map.get(ref)
    return dto


def serialize_activity(
    row: CrmActivity,
    summary_map: dict[tuple[CrmEntityType, UUID], CrmParentSummaryRead],
) -> ActivityRead:
    """Build ActivityRead with embedded parent summary."""
    dto = ActivityRead.model_validate(row)
    ref = extract_parent_ref(row)
    if ref is not None:
        dto.parent = summary_map.get(ref)
    return dto


async def validate_parent_for_child_write(
    session: AsyncSession,
    principal: TenantPrincipalContext,
    *,
    entity_type: CrmEntityType,
    entity_id: UUID,
    allow_converted_lead: bool,
) -> tuple[Any, CrmParentSummaryRead]:
    """Verify parent exists/visible (404 if not) and satisfies lead claim/conversion write rules."""
    parent_row, parent_summary = await resolve_visible_parent(
        session,
        principal,
        entity_type=entity_type,
        entity_id=entity_id,
        lock_mode="share",
    )
    if entity_type == CrmEntityType.LEAD:
        if (
            parent_row.owner_membership_id is None
            and "crm:leads:read_all" not in principal.permissions
        ):
            raise ConflictError(
                "Claim this unassigned lead before adding notes, activities, or tasks."
            )
        if not allow_converted_lead and parent_row.status == LeadStatus.CONVERTED.value:
            raise ConflictError(
                "Lead is converted; log new activities and tasks on the converted contact, "
                "company, or deal."
            )
    return parent_row, parent_summary


def ensure_child_author_or_manager(
    principal: TenantPrincipalContext,
    *,
    entity_type: CrmEntityType,
    owner_membership_id: UUID | None,
    resource_label: str,
) -> None:
    """Enforce author-only edit/delete for reps; managers/admins with parent read_all may edit."""
    if can_moderate_parent_child(principal, entity_type):
        return
    if owner_membership_id != principal.membership_id:
        raise ForbiddenError(f"You can only modify your own {resource_label}.")


def _apply_parent_filter(
    stmt: Any,
    model: type[Any],
    *,
    entity_type: CrmEntityType | None,
    entity_id: UUID | None,
) -> Any:
    if entity_type is None:
        return stmt
    fk_col = getattr(model, _PARENT_COLUMN_BY_TYPE[entity_type])
    if entity_id is not None:
        return stmt.where(fk_col == entity_id)
    return stmt.where(fk_col.is_not(None))


async def _get_visible_child(
    session: AsyncSession,
    principal: TenantPrincipalContext,
    model: Any,
    *,
    child_id: UUID,
    for_update: bool = False,
) -> Any:
    stmt = select(model).where(
        model.tenant_id == principal.active_organization_id,
        model.id == child_id,
        model.deleted_at.is_(None),
        child_parent_visible_expr(model, principal),
    )
    if for_update:
        stmt = stmt.with_for_update()
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        name = "Note" if model is CrmNote else "Activity"
        raise NotFoundError(f"{name} not found.")
    return row


# --- Notes ---


async def list_notes(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    entity_type: CrmEntityType | None = None,
    entity_id: UUID | None = None,
    author_membership_id: UUID | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[NoteRead], int]:
    """List visible CRM notes scoped to caller-visible parent records."""
    if entity_type is not None and entity_id is not None:
        await resolve_visible_parent(
            session, principal, entity_type=entity_type, entity_id=entity_id
        )

    stmt = select(CrmNote).where(
        CrmNote.tenant_id == principal.active_organization_id,
        CrmNote.deleted_at.is_(None),
        child_parent_visible_expr(CrmNote, principal),
    )
    stmt = _apply_parent_filter(stmt, CrmNote, entity_type=entity_type, entity_id=entity_id)
    if author_membership_id is not None:
        stmt = stmt.where(CrmNote.author_membership_id == author_membership_id)
    if q and q.strip():
        pattern = escape_like_pattern(q)
        stmt = stmt.where(CrmNote.body.ilike(pattern, escape="\\"))

    total = int(
        (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    )
    rows: Sequence[CrmNote] = list(
        (
            await session.execute(
                stmt.order_by(CrmNote.created_at.desc(), CrmNote.id.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    summary_map = await hydrate_parent_summaries(
        session, tenant_id=principal.active_organization_id, rows=rows
    )
    return [serialize_note(row, summary_map) for row in rows], total


async def create_note(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: NoteCreate,
    idempotency_key: str | None = None,
    request: Request | None = None,
) -> NoteRead:
    """Create a note on a visible CRM parent with optional Idempotency-Key replay."""
    tenant_id = principal.active_organization_id
    idem_id: UUID | None = None
    if idempotency_key is not None and idempotency_key.strip():
        idem_id, replay = await begin_idempotency(
            session,
            tenant_id=tenant_id,
            actor_user_id=principal.user_id,
            scope="crm.note.create",
            raw_key=idempotency_key,
            payload=payload.model_dump(mode="json"),
        )
        if replay is not None:
            await resolve_visible_parent(
                session,
                principal,
                entity_type=payload.entity_type,
                entity_id=payload.entity_id,
                lock_mode="share",
            )
            return NoteRead.model_validate(replay.body)

    _, parent_summary = await validate_parent_for_child_write(
        session,
        principal,
        entity_type=payload.entity_type,
        entity_id=payload.entity_id,
        allow_converted_lead=True,
    )

    fk_cols = parent_fk_columns(payload.entity_type, payload.entity_id)
    note = CrmNote(
        tenant_id=tenant_id,
        **fk_cols,
        author_membership_id=principal.membership_id,
        body=payload.body,
        version=1,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(note)
    await session.flush()
    await session.refresh(note)

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.note.created",
        resource_type="crm_note",
        resource_id=note.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "entity_type": payload.entity_type.value,
            "entity_id": str(payload.entity_id),
            "body_length": len(note.body),
        },
    )

    dto = NoteRead.model_validate(note)
    dto.parent = parent_summary
    if idem_id is not None:
        await complete_idempotency(
            session,
            idempotency_id=idem_id,
            response_status=201,
            response_body=dto.model_dump(mode="json"),
        )
    return dto


async def get_note(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    note_id: UUID,
) -> NoteRead:
    """Return a single visible CRM note."""
    row: CrmNote = await _get_visible_child(session, principal, CrmNote, child_id=note_id)
    summary_map = await hydrate_parent_summaries(
        session, tenant_id=principal.active_organization_id, rows=[row]
    )
    return serialize_note(row, summary_map)


async def update_note(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    note_id: UUID,
    payload: NoteUpdate,
    request: Request | None = None,
) -> NoteRead:
    """Edit note body with expected_version guard and author/manager authorization."""
    note: CrmNote = await _get_visible_child(
        session, principal, CrmNote, child_id=note_id, for_update=True
    )
    ref = extract_parent_ref(note)
    if ref is None:
        raise NotFoundError("Note not found.")
    ensure_child_author_or_manager(
        principal,
        entity_type=ref[0],
        owner_membership_id=note.author_membership_id,
        resource_label="notes",
    )
    if payload.expected_version != note.version:
        raise ConflictError("Note was updated by another user; refresh and try again.")

    changed = apply_patch_fields(note, payload, ("body",))
    note.version += 1
    note.updated_by = principal.user_id
    await session.flush()
    await session.refresh(note)

    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        action="crm.note.updated",
        resource_type="crm_note",
        resource_id=note.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "entity_type": ref[0].value,
            "entity_id": str(ref[1]),
            "changed_fields": changed,
            "body_length": len(note.body),
        },
    )
    summary_map = await hydrate_parent_summaries(
        session, tenant_id=principal.active_organization_id, rows=[note]
    )
    return serialize_note(note, summary_map)


async def delete_note(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    note_id: UUID,
    request: Request | None = None,
) -> None:
    """Soft-delete a visible note with author/manager authorization."""
    note: CrmNote = await _get_visible_child(
        session, principal, CrmNote, child_id=note_id, for_update=True
    )
    ref = extract_parent_ref(note)
    if ref is None:
        raise NotFoundError("Note not found.")
    ensure_child_author_or_manager(
        principal,
        entity_type=ref[0],
        owner_membership_id=note.author_membership_id,
        resource_label="notes",
    )
    note.deleted_at = datetime.now(UTC)
    note.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        action="crm.note.deleted",
        resource_type="crm_note",
        resource_id=note.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "entity_type": ref[0].value,
            "entity_id": str(ref[1]),
        },
    )


# --- Activities ---


async def list_activities(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    entity_type: CrmEntityType | None = None,
    entity_id: UUID | None = None,
    activity_type: str | None = None,
    actor_membership_id: UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[ActivityRead], int]:
    """List visible CRM activities scoped to caller-visible parent records."""
    if entity_type is not None and entity_id is not None:
        await resolve_visible_parent(
            session, principal, entity_type=entity_type, entity_id=entity_id
        )

    stmt = select(CrmActivity).where(
        CrmActivity.tenant_id == principal.active_organization_id,
        CrmActivity.deleted_at.is_(None),
        child_parent_visible_expr(CrmActivity, principal),
    )
    stmt = _apply_parent_filter(
        stmt, CrmActivity, entity_type=entity_type, entity_id=entity_id
    )
    if activity_type is not None:
        stmt = stmt.where(CrmActivity.activity_type == activity_type)
    if actor_membership_id is not None:
        stmt = stmt.where(CrmActivity.actor_membership_id == actor_membership_id)
    if date_from is not None:
        stmt = stmt.where(CrmActivity.occurred_at >= date_from)
    if date_to is not None:
        stmt = stmt.where(CrmActivity.occurred_at <= date_to)
    if q and q.strip():
        pattern = escape_like_pattern(q)
        stmt = stmt.where(
            or_(
                CrmActivity.subject.ilike(pattern, escape="\\"),
                CrmActivity.summary.ilike(pattern, escape="\\"),
                CrmActivity.outcome.ilike(pattern, escape="\\"),
            )
        )

    total = int(
        (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    )
    rows: Sequence[CrmActivity] = list(
        (
            await session.execute(
                stmt.order_by(
                    CrmActivity.occurred_at.desc(),
                    CrmActivity.created_at.desc(),
                    CrmActivity.id.desc(),
                )
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    summary_map = await hydrate_parent_summaries(
        session, tenant_id=principal.active_organization_id, rows=rows
    )
    return [serialize_activity(row, summary_map) for row in rows], total


async def create_activity(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: ActivityCreate,
    idempotency_key: str | None = None,
    request: Request | None = None,
) -> ActivityRead:
    """Log an activity on a visible CRM parent with optional Idempotency-Key replay."""
    tenant_id = principal.active_organization_id
    idem_id: UUID | None = None
    if idempotency_key is not None and idempotency_key.strip():
        idem_id, replay = await begin_idempotency(
            session,
            tenant_id=tenant_id,
            actor_user_id=principal.user_id,
            scope="crm.activity.create",
            raw_key=idempotency_key,
            payload=payload.model_dump(mode="json"),
        )
        if replay is not None:
            await resolve_visible_parent(
                session,
                principal,
                entity_type=payload.entity_type,
                entity_id=payload.entity_id,
                lock_mode="share",
            )
            return ActivityRead.model_validate(replay.body)

    _, parent_summary = await validate_parent_for_child_write(
        session,
        principal,
        entity_type=payload.entity_type,
        entity_id=payload.entity_id,
        allow_converted_lead=False,
    )

    fk_cols = parent_fk_columns(payload.entity_type, payload.entity_id)
    occurred = payload.occurred_at or datetime.now(UTC)
    activity = CrmActivity(
        tenant_id=tenant_id,
        **fk_cols,
        actor_membership_id=principal.membership_id,
        activity_type=payload.activity_type.value,
        subject=payload.subject,
        summary=payload.summary,
        outcome=payload.outcome,
        occurred_at=occurred,
        duration_minutes=payload.duration_minutes,
        version=1,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(activity)
    await session.flush()
    await session.refresh(activity)

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.activity.created",
        resource_type="crm_activity",
        resource_id=activity.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "entity_type": payload.entity_type.value,
            "entity_id": str(payload.entity_id),
            "activity_type": activity.activity_type,
        },
    )

    dto = ActivityRead.model_validate(activity)
    dto.parent = parent_summary
    if idem_id is not None:
        await complete_idempotency(
            session,
            idempotency_id=idem_id,
            response_status=201,
            response_body=dto.model_dump(mode="json"),
        )
    return dto


async def get_activity(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    activity_id: UUID,
) -> ActivityRead:
    """Return a single visible CRM activity."""
    row: CrmActivity = await _get_visible_child(
        session, principal, CrmActivity, child_id=activity_id
    )
    summary_map = await hydrate_parent_summaries(
        session, tenant_id=principal.active_organization_id, rows=[row]
    )
    return serialize_activity(row, summary_map)


async def update_activity(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    activity_id: UUID,
    payload: ActivityUpdate,
    request: Request | None = None,
) -> ActivityRead:
    """Update a visible CRM activity with expected_version guard and author/manager checks."""
    activity: CrmActivity = await _get_visible_child(
        session, principal, CrmActivity, child_id=activity_id, for_update=True
    )
    ref = extract_parent_ref(activity)
    if ref is None:
        raise NotFoundError("Activity not found.")
    ensure_child_author_or_manager(
        principal,
        entity_type=ref[0],
        owner_membership_id=activity.actor_membership_id,
        resource_label="activities",
    )
    if payload.expected_version != activity.version:
        raise ConflictError("Activity was updated by another user; refresh and try again.")

    changed: list[str] = []
    if (
        "activity_type" in payload.model_fields_set
        and payload.activity_type is not None
    ):
        activity.activity_type = payload.activity_type.value
        changed.append("activity_type")
    changed.extend(
        apply_patch_fields(
            activity,
            payload,
            ("subject", "summary", "outcome", "occurred_at", "duration_minutes"),
        )
    )
    activity.version += 1
    activity.updated_by = principal.user_id
    await session.flush()
    await session.refresh(activity)

    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        action="crm.activity.updated",
        resource_type="crm_activity",
        resource_id=activity.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "entity_type": ref[0].value,
            "entity_id": str(ref[1]),
            "activity_type": activity.activity_type,
            "changed_fields": changed,
        },
    )
    summary_map = await hydrate_parent_summaries(
        session, tenant_id=principal.active_organization_id, rows=[activity]
    )
    return serialize_activity(activity, summary_map)


async def delete_activity(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    activity_id: UUID,
    request: Request | None = None,
) -> None:
    """Soft-delete a visible CRM activity with author/manager authorization."""
    activity: CrmActivity = await _get_visible_child(
        session, principal, CrmActivity, child_id=activity_id, for_update=True
    )
    ref = extract_parent_ref(activity)
    if ref is None:
        raise NotFoundError("Activity not found.")
    ensure_child_author_or_manager(
        principal,
        entity_type=ref[0],
        owner_membership_id=activity.actor_membership_id,
        resource_label="activities",
    )
    activity.deleted_at = datetime.now(UTC)
    activity.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        action="crm.activity.deleted",
        resource_type="crm_activity",
        resource_id=activity.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "entity_type": ref[0].value,
            "entity_id": str(ref[1]),
            "activity_type": activity.activity_type,
        },
    )
