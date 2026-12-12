"""Service layer for Sub-Phase 2C CRM Tasks."""

from collections.abc import Sequence
from datetime import UTC, datetime
from functools import partial
from typing import Any, Literal
from uuid import UUID

from fastapi import Request
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    AppError,
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.activity_service import (
    _apply_parent_filter,
    validate_parent_for_child_write,
)
from app.modules.crm.common import (
    apply_patch_fields,
    escape_like_pattern,
    validate_active_membership,
)
from app.modules.crm.models import CrmEntityType, CrmTask, TaskPriority, TaskStatus
from app.modules.crm.schemas import (
    CrmParentSummaryRead,
    TaskActionRequest,
    TaskCreate,
    TaskRead,
    TaskUpdate,
)
from app.modules.crm.visibility import (
    extract_parent_ref,
    hydrate_parent_summaries,
    parent_fk_columns,
    parent_read_all_permission,
    resolve_visible_parent,
    task_visible_expr,
)
from app.modules.rbac.service import get_membership_effective_permissions

_PRIORITY_RANK = {
    TaskPriority.LOW.value: 1,
    TaskPriority.MEDIUM.value: 2,
    TaskPriority.HIGH.value: 3,
    TaskPriority.URGENT.value: 4,
}


def compute_is_overdue(row: CrmTask, *, now: datetime | None = None) -> bool:
    """Return True when an open/in-progress task has passed its due timestamp."""
    if row.due_at is None or row.status not in (
        TaskStatus.OPEN.value,
        TaskStatus.IN_PROGRESS.value,
    ):
        return False
    due = row.due_at if row.due_at.tzinfo is not None else row.due_at.replace(tzinfo=UTC)
    return due < (now or datetime.now(UTC))


def serialize_task(
    row: CrmTask,
    summary_map: dict[tuple[CrmEntityType, UUID], CrmParentSummaryRead],
    *,
    now: datetime | None = None,
) -> TaskRead:
    """Build TaskRead with computed `is_overdue` flag and embedded parent summary."""
    dto = TaskRead.model_validate(row)
    dto.is_overdue = compute_is_overdue(row, now=now)
    ref = extract_parent_ref(row)
    if ref is not None:
        dto.parent = summary_map.get(ref)
    return dto


async def _validate_task_assignee(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    assignee_id: UUID | None,
    entity_type: CrmEntityType | None,
    parent_row: Any,
) -> None:
    """Ensure assignee is active and can access any linked parent record without disclosure."""
    if assignee_id is None:
        return
    await validate_active_membership(session, tenant_id=tenant_id, membership_id=assignee_id)
    if entity_type is None or parent_row is None:
        return
    if parent_row.owner_membership_id == assignee_id:
        return
    _, assignee_perms = await get_membership_effective_permissions(
        session, tenant_id=tenant_id, membership_id=assignee_id
    )
    if parent_read_all_permission(entity_type) not in assignee_perms:
        raise BadRequestError("Target assignee cannot access the linked CRM record.")


async def _get_visible_task(
    session: AsyncSession,
    principal: TenantPrincipalContext,
    *,
    task_id: UUID,
    for_update: bool = False,
) -> CrmTask:
    stmt = select(CrmTask).where(
        CrmTask.tenant_id == principal.active_organization_id,
        CrmTask.id == task_id,
        CrmTask.deleted_at.is_(None),
        task_visible_expr(principal),
    )
    if for_update:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Task not found.")
    return row


async def _lock_task_for_write(
    session: AsyncSession, principal: TenantPrincipalContext, task_id: UUID
) -> tuple[CrmTask, Any]:
    """Lock the immutable parent before the task, matching parent deletion."""
    candidate = await _get_visible_task(session, principal, task_id=task_id)
    ref = extract_parent_ref(candidate)
    parent = None
    if ref is not None:
        try:
            parent, _ = await resolve_visible_parent(
                session,
                principal,
                entity_type=ref[0],
                entity_id=ref[1],
                lock_mode="share",
            )
        except NotFoundError:
            raise NotFoundError("Task not found.") from None
    task = await _get_visible_task(session, principal, task_id=task_id, for_update=True)
    return task, parent


async def list_tasks(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    entity_type: CrmEntityType | None = None,
    entity_id: UUID | None = None,
    status: TaskStatus | None = None,
    priority: TaskPriority | None = None,
    assigned_to_membership_id: UUID | None = None,
    unassigned: bool | None = None,
    overdue: bool | None = None,
    due_before: datetime | None = None,
    q: str | None = None,
    sort_by: Literal["due_at", "created_at", "priority"] = "due_at",
    sort_dir: Literal["asc", "desc"] = "asc",
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[TaskRead], int]:
    """List visible CRM tasks with parent-inherited + task-level visibility filtering."""
    if unassigned is True and assigned_to_membership_id is not None:
        raise BadRequestError("Cannot combine unassigned=true with assigned_to_membership_id.")
    if entity_type is not None and entity_id is not None:
        await resolve_visible_parent(
            session, principal, entity_type=entity_type, entity_id=entity_id
        )

    now = datetime.now(UTC)
    stmt = select(CrmTask).where(
        CrmTask.tenant_id == principal.active_organization_id,
        CrmTask.deleted_at.is_(None),
        task_visible_expr(principal),
    )
    stmt = _apply_parent_filter(stmt, CrmTask, entity_type=entity_type, entity_id=entity_id)
    if status is not None:
        stmt = stmt.where(CrmTask.status == status.value)
    if priority is not None:
        stmt = stmt.where(CrmTask.priority == priority.value)
    if unassigned is True:
        stmt = stmt.where(CrmTask.assigned_to_membership_id.is_(None))
    elif unassigned is False:
        stmt = stmt.where(CrmTask.assigned_to_membership_id.is_not(None))
    if assigned_to_membership_id is not None:
        stmt = stmt.where(CrmTask.assigned_to_membership_id == assigned_to_membership_id)
    if overdue is True:
        stmt = stmt.where(
            CrmTask.due_at.is_not(None),
            CrmTask.due_at < now,
            CrmTask.status.in_((TaskStatus.OPEN.value, TaskStatus.IN_PROGRESS.value)),
        )
    elif overdue is False:
        stmt = stmt.where(
            or_(
                CrmTask.due_at.is_(None),
                CrmTask.due_at >= now,
                CrmTask.status.notin_((TaskStatus.OPEN.value, TaskStatus.IN_PROGRESS.value)),
            )
        )
    if due_before is not None:
        stmt = stmt.where(CrmTask.due_at.is_not(None), CrmTask.due_at <= due_before)
    if q and q.strip():
        pattern = escape_like_pattern(q)
        stmt = stmt.where(
            or_(
                CrmTask.title.ilike(pattern, escape="\\"),
                CrmTask.description.ilike(pattern, escape="\\"),
            )
        )

    total = int(
        (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    )

    if sort_by == "created_at":
        order_clauses = [
            CrmTask.created_at.asc() if sort_dir == "asc" else CrmTask.created_at.desc(),
            CrmTask.id.desc(),
        ]
    elif sort_by == "priority":
        prio_expr = case(_PRIORITY_RANK, value=CrmTask.priority, else_=0)
        order_clauses = [
            prio_expr.asc() if sort_dir == "asc" else prio_expr.desc(),
            CrmTask.due_at.is_(None).asc(),
            CrmTask.due_at.asc(),
            CrmTask.id.desc(),
        ]
    else:
        order_clauses = [
            CrmTask.due_at.is_(None).asc(),
            CrmTask.due_at.asc() if sort_dir == "asc" else CrmTask.due_at.desc(),
            CrmTask.created_at.desc(),
            CrmTask.id.desc(),
        ]

    rows: Sequence[CrmTask] = list(
        (
            await session.execute(
                stmt.order_by(*order_clauses).limit(limit).offset(offset)
            )
        )
        .scalars()
        .all()
    )
    summary_map = await hydrate_parent_summaries(
        session, tenant_id=principal.active_organization_id, rows=rows
    )
    return [serialize_task(row, summary_map, now=now) for row in rows], total


async def create_task(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: TaskCreate,
    idempotency_key: str | None = None,
    request: Request | None = None,
) -> TaskRead:
    """Create a CRM task (standalone or attached to a visible non-converted parent)."""
    tenant_id = principal.active_organization_id
    assignee_omitted = "assigned_to_membership_id" not in payload.model_fields_set
    assignee_id = (
        principal.membership_id if assignee_omitted else payload.assigned_to_membership_id
    )
    if (
        assignee_id is not None
        and assignee_id != principal.membership_id
        and "crm:tasks:assign" not in principal.permissions
    ):
        raise ForbiddenError("Assigning tasks to another member requires crm:tasks:assign.")

    parent_row: Any = None
    parent_summary: CrmParentSummaryRead | None = None
    if payload.entity_type is not None and payload.entity_id is not None:
        parent_row, parent_summary = await validate_parent_for_child_write(
            session,
            principal,
            entity_type=payload.entity_type,
            entity_id=payload.entity_id,
            allow_converted_lead=False,
        )

    await _validate_task_assignee(
        session,
        tenant_id=tenant_id,
        assignee_id=assignee_id,
        entity_type=payload.entity_type,
        parent_row=parent_row,
    )

    idem_id: UUID | None = None
    if idempotency_key:
        begin = partial(
            begin_idempotency,
            session,
            tenant_id=tenant_id,
            actor_user_id=principal.user_id,
            scope="crm.task.create",
            raw_key=idempotency_key,
        )
        fingerprint_payload = payload.model_dump(mode="json")
        if assignee_omitted:
            del fingerprint_payload["assigned_to_membership_id"]
        try:
            idem_id, replay = await begin(payload=fingerprint_payload)
        except AppError as exc:
            if not assignee_omitted or exc.code != "idempotency_payload_mismatch":
                raise
            # Older fingerprints encoded omission as null. The stored response
            # distinguishes assignment to the caller from an unassigned task.
            idem_id, replay = await begin(payload=payload.model_dump(mode="json"))
        if replay is not None:
            expected_assignee = str(assignee_id) if assignee_id is not None else None
            if replay.body.get("assigned_to_membership_id") != expected_assignee:
                raise AppError(
                    "Idempotency-Key was already used with a different request payload.",
                    code="idempotency_payload_mismatch",
                    status_code=422,
                )
            return TaskRead.model_validate(replay.body)

    fk_cols = parent_fk_columns(payload.entity_type, payload.entity_id)
    task = CrmTask(
        tenant_id=tenant_id,
        **fk_cols,
        assigned_to_membership_id=assignee_id,
        created_by_membership_id=principal.membership_id,
        completed_by_membership_id=None,
        title=payload.title,
        description=payload.description,
        status=payload.status.value,
        priority=payload.priority.value,
        due_at=payload.due_at,
        completed_at=None,
        version=1,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(task)
    await session.flush()
    await session.refresh(task)

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.task.created",
        resource_type="crm_task",
        resource_id=task.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "entity_type": payload.entity_type.value if payload.entity_type else None,
            "entity_id": str(payload.entity_id) if payload.entity_id else None,
            "status": task.status,
            "priority": task.priority,
            "assigned_to_membership_id": str(assignee_id) if assignee_id else None,
        },
    )

    dto = serialize_task(
        task,
        {
            (payload.entity_type, payload.entity_id): parent_summary
        }
        if payload.entity_type is not None
        and payload.entity_id is not None
        and parent_summary is not None
        else {},
    )
    if idem_id is not None:
        await complete_idempotency(
            session,
            idempotency_id=idem_id,
            response_status=201,
            response_body=dto.model_dump(mode="json"),
        )
    return dto


async def get_task(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    task_id: UUID,
) -> TaskRead:
    """Return a single visible CRM task."""
    row = await _get_visible_task(session, principal, task_id=task_id)
    summary_map = await hydrate_parent_summaries(
        session, tenant_id=principal.active_organization_id, rows=[row]
    )
    return serialize_task(row, summary_map)


async def update_task(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    task_id: UUID,
    payload: TaskUpdate,
    request: Request | None = None,
) -> TaskRead:
    """Update open/in-progress task fields or cancel with expected_version and assignee guards."""
    task, parent_row = await _lock_task_for_write(session, principal, task_id)
    if payload.expected_version != task.version:
        raise ConflictError("Task was updated by another user; refresh and try again.")
    if task.status in (TaskStatus.COMPLETED.value, TaskStatus.CANCELLED.value):
        raise ConflictError("Completed or cancelled tasks must be reopened before editing.")

    ref = extract_parent_ref(task)

    assignee_changed = False
    if "assigned_to_membership_id" in payload.model_fields_set:
        new_assignee = payload.assigned_to_membership_id
        if new_assignee != task.assigned_to_membership_id:
            if "crm:tasks:assign" not in principal.permissions and (
                new_assignee != principal.membership_id
                or (
                    task.assigned_to_membership_id is not None
                    and task.assigned_to_membership_id != principal.membership_id
                )
            ):
                raise ForbiddenError("Reassigning tasks requires crm:tasks:assign.")
            await _validate_task_assignee(
                session,
                tenant_id=principal.active_organization_id,
                assignee_id=new_assignee,
                entity_type=ref[0] if ref else None,
                parent_row=parent_row,
            )
            assignee_changed = True

    changed = apply_patch_fields(
        task,
        payload,
        ("title", "description", "due_at", "assigned_to_membership_id"),
    )
    if "status" in payload.model_fields_set and payload.status is not None:
        task.status = payload.status.value
        changed.append("status")
    if "priority" in payload.model_fields_set and payload.priority is not None:
        task.priority = payload.priority.value
        changed.append("priority")

    task.version += 1
    task.updated_by = principal.user_id
    await session.flush()
    await session.refresh(task)

    meta = {
        "entity_type": ref[0].value if ref else None,
        "entity_id": str(ref[1]) if ref else None,
        "status": task.status,
        "priority": task.priority,
        "assigned_to_membership_id": (
            str(task.assigned_to_membership_id) if task.assigned_to_membership_id else None
        ),
        "changed_fields": changed,
    }
    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        action="crm.task.updated",
        resource_type="crm_task",
        resource_id=task.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata=meta,
    )
    if assignee_changed:
        await record_audit_event(
            session,
            tenant_id=principal.active_organization_id,
            action="crm.task.assigned",
            resource_type="crm_task",
            resource_id=task.id,
            actor_user_id=principal.user_id,
            actor_membership_id=principal.membership_id,
            request=request,
            metadata=meta,
        )

    summary_map = await hydrate_parent_summaries(
        session, tenant_id=principal.active_organization_id, rows=[task]
    )
    return serialize_task(task, summary_map)


async def complete_task(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    task_id: UUID,
    payload: TaskActionRequest,
    request: Request | None = None,
) -> TaskRead:
    """Atomically complete an open/in-progress task using expected_version + row lock."""
    task, _ = await _lock_task_for_write(session, principal, task_id)
    if payload.expected_version != task.version:
        raise ConflictError("Task was updated by another user; refresh and try again.")
    if task.status in (TaskStatus.COMPLETED.value, TaskStatus.CANCELLED.value):
        raise ConflictError("Only open or in-progress tasks can be completed.")

    task.status = TaskStatus.COMPLETED.value
    task.completed_at = datetime.now(UTC)
    task.completed_by_membership_id = principal.membership_id
    task.version += 1
    task.updated_by = principal.user_id
    await session.flush()
    await session.refresh(task)

    ref = extract_parent_ref(task)
    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        action="crm.task.completed",
        resource_type="crm_task",
        resource_id=task.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "entity_type": ref[0].value if ref else None,
            "entity_id": str(ref[1]) if ref else None,
            "status": task.status,
            "priority": task.priority,
            "assigned_to_membership_id": (
                str(task.assigned_to_membership_id) if task.assigned_to_membership_id else None
            ),
        },
    )
    summary_map = await hydrate_parent_summaries(
        session, tenant_id=principal.active_organization_id, rows=[task]
    )
    return serialize_task(task, summary_map)


async def reopen_task(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    task_id: UUID,
    payload: TaskActionRequest,
    request: Request | None = None,
) -> TaskRead:
    """Reopen a completed or cancelled task back to open status."""
    task, _ = await _lock_task_for_write(session, principal, task_id)
    if payload.expected_version != task.version:
        raise ConflictError("Task was updated by another user; refresh and try again.")
    if task.status not in (TaskStatus.COMPLETED.value, TaskStatus.CANCELLED.value):
        raise ConflictError("Only completed or cancelled tasks can be reopened.")

    task.status = TaskStatus.OPEN.value
    task.completed_at = None
    task.completed_by_membership_id = None
    task.version += 1
    task.updated_by = principal.user_id
    await session.flush()
    await session.refresh(task)

    ref = extract_parent_ref(task)
    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        action="crm.task.reopened",
        resource_type="crm_task",
        resource_id=task.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "entity_type": ref[0].value if ref else None,
            "entity_id": str(ref[1]) if ref else None,
            "status": task.status,
            "priority": task.priority,
            "assigned_to_membership_id": (
                str(task.assigned_to_membership_id) if task.assigned_to_membership_id else None
            ),
        },
    )
    summary_map = await hydrate_parent_summaries(
        session, tenant_id=principal.active_organization_id, rows=[task]
    )
    return serialize_task(task, summary_map)


async def delete_task(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    task_id: UUID,
    request: Request | None = None,
) -> None:
    """Soft-delete a visible CRM task."""
    task, _ = await _lock_task_for_write(session, principal, task_id)
    task.deleted_at = datetime.now(UTC)
    task.updated_by = principal.user_id
    await session.flush()

    ref = extract_parent_ref(task)
    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        action="crm.task.deleted",
        resource_type="crm_task",
        resource_id=task.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "entity_type": ref[0].value if ref else None,
            "entity_id": str(ref[1]) if ref else None,
            "status": task.status,
            "priority": task.priority,
        },
    )


async def auto_cancel_open_tasks_for_parent(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    entity_type: CrmEntityType,
    entity_id: UUID,
    request: Request | None = None,
) -> int:
    """Auto-cancel active tasks after the caller locks and soft-deletes the parent."""
    fk_attr = getattr(CrmTask, f"{entity_type.value}_id")
    tasks = list(
        (
            await session.execute(
                select(CrmTask)
                .where(
                    CrmTask.tenant_id == principal.active_organization_id,
                    fk_attr == entity_id,
                    CrmTask.deleted_at.is_(None),
                    CrmTask.status.in_((TaskStatus.OPEN.value, TaskStatus.IN_PROGRESS.value)),
                )
                .order_by(CrmTask.id.asc())
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    if not tasks:
        return 0

    for task in tasks:
        task.status = TaskStatus.CANCELLED.value
        task.version += 1
        task.updated_by = principal.user_id
    await session.flush()

    for task in tasks:
        await record_audit_event(
            session,
            tenant_id=principal.active_organization_id,
            action="crm.task.auto_cancelled",
            resource_type="crm_task",
            resource_id=task.id,
            actor_user_id=principal.user_id,
            actor_membership_id=principal.membership_id,
            request=request,
            metadata={
                "entity_type": entity_type.value,
                "entity_id": str(entity_id),
                "status": task.status,
                "priority": task.priority,
                "assigned_to_membership_id": (
                    str(task.assigned_to_membership_id)
                    if task.assigned_to_membership_id
                    else None
                ),
            },
        )
    return len(tasks)
