"""Aggregate current task state and dated activity logs."""

from pydantic import BaseModel, NonNegativeInt
from sqlalchemy import Subquery, func, select, text, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ForbiddenError
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.models import ActivityType, TaskStatus
from app.modules.crm.reports.core import ReportClock, visible_activities, visible_tasks
from app.modules.crm.reports.schemas import ReportRead


class TasksRead(BaseModel):
    completed_count: NonNegativeInt
    open_now_count: NonNegativeInt
    overdue_now_count: NonNegativeInt


class ActivityCountRead(BaseModel):
    activity_type: ActivityType
    count: NonNegativeInt


class ActivitiesRead(BaseModel):
    activity_count: NonNegativeInt
    by_type: list[ActivityCountRead]


class EngagementRead(ReportRead):
    tasks: TasksRead | None
    activities: ActivitiesRead | None


def task_totals(principal: TenantPrincipalContext, clock: ReportClock) -> Subquery:
    tasks = visible_tasks(principal)
    open_now = tasks.c.status.in_((TaskStatus.OPEN.value, TaskStatus.IN_PROGRESS.value))
    return (
        select(
            func.count()
            .filter(
                tasks.c.status == TaskStatus.COMPLETED.value, clock.contains(tasks.c.completed_at)
            )
            .label("completed_count"),
            func.count().filter(open_now).label("open_now_count"),
            func.count().filter(open_now, tasks.c.due_at < clock.as_of).label("overdue_now_count"),
        )
        .select_from(tasks)
        .subquery("task_totals")
    )


def activity_totals(principal: TenantPrincipalContext, clock: ReportClock) -> Subquery:
    activities = visible_activities(principal)
    return (
        select(
            func.count().label("activity_count"),
            *(
                func.count().filter(activities.c.activity_type == kind.value).label(kind.value)
                for kind in ActivityType
            ),
        )
        .select_from(activities)
        .where(clock.contains(activities.c.occurred_at))
        .subquery("activity_totals")
    )


async def read_engagement(
    session: AsyncSession, principal: TenantPrincipalContext, clock: ReportClock
) -> EngagementRead:
    can_read_tasks = bool(principal.permissions & {"crm:tasks:read", "crm:tasks:read_all"})
    can_read_activities = "crm:activities:read" in principal.permissions
    tasks = task_totals(principal, clock) if can_read_tasks else None
    activities = activity_totals(principal, clock) if can_read_activities else None
    if tasks is not None and activities is not None:
        stmt = select(tasks, activities).select_from(tasks.join(activities, true()))
    elif tasks is not None:
        stmt = select(tasks)
    elif activities is not None:
        stmt = select(activities)
    else:
        raise ForbiddenError()
    if session.get_bind().dialect.name == "postgresql":
        # Compiling the inherited-visibility predicates dominates execution at report scale.
        await session.execute(text("SET LOCAL jit = off"))
    row = (await session.execute(stmt)).mappings().one()
    return EngagementRead(
        **clock.response().model_dump(),
        tasks=TasksRead.model_validate(row, from_attributes=True) if tasks is not None else None,
        activities=ActivitiesRead(
            activity_count=row["activity_count"],
            by_type=[
                ActivityCountRead(activity_type=kind, count=row[kind.value])
                for kind in ActivityType
            ],
        )
        if activities is not None
        else None,
    )
