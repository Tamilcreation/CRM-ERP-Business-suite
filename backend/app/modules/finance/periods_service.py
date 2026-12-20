"""Service layer for configurable fiscal years and 12 monthly accounting periods."""

import calendar
from datetime import UTC, date, datetime
from uuid import UUID

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.finance.common import (
    get_finance_org_settings,
    require_idempotency_key,
    require_permission_code,
)
from app.modules.finance.models import (
    FinFiscalPeriod,
    FinFiscalYear,
    FinJournalEntry,
    FiscalPeriodStatus,
    FiscalYearStatus,
    JournalEntryStatus,
)
from app.modules.finance.schemas import (
    FiscalPeriodRead,
    FiscalYearCreate,
    FiscalYearRead,
    PeriodReopenRequest,
    VersionActionRequest,
)


def _month_bounds(year: int, month: int) -> tuple[date, date]:
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)


def _default_fy_code_and_name(start_year: int, start_month: int) -> tuple[str, str]:
    if start_month == 1:
        return f"FY{start_year}", f"Fiscal Year {start_year}"
    end_year = start_year + 1
    return (
        f"FY{start_year}-{str(end_year)[-2:]}",
        f"Fiscal Year {start_year}-{str(end_year)[-2:]}",
    )


def _to_period_read(
    period: FinFiscalPeriod, *, fy_code: str | None = None
) -> FiscalPeriodRead:
    return FiscalPeriodRead(
        id=period.id,
        fiscal_year_id=period.fiscal_year_id,
        fiscal_year_code=fy_code,
        period_number=period.period_number,
        code=period.code,
        name=period.name,
        start_date=period.start_date,
        end_date=period.end_date,
        status=FiscalPeriodStatus(period.status),
        closed_at=period.closed_at,
        closed_by_membership_id=period.closed_by_membership_id,
        reopened_at=period.reopened_at,
        reopen_reason=period.reopen_reason,
        version=period.version,
        updated_at=period.updated_at,
    )


async def generate_fiscal_year_with_periods(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    start_year: int,
    start_month: int,
    actor_user_id: UUID,
    code: str | None = None,
    name: str | None = None,
) -> tuple[FinFiscalYear, list[FinFiscalPeriod]]:
    """Create a fiscal year and exactly 12 contiguous monthly accounting periods."""
    default_code, default_name = _default_fy_code_and_name(start_year, start_month)
    fy_code = code or default_code
    fy_name = name or default_name

    period_specs: list[tuple[int, date, date, str, str]] = []
    for idx in range(12):
        total_month = (start_month - 1) + idx
        cal_year = start_year + (total_month // 12)
        cal_month = (total_month % 12) + 1
        p_start, p_end = _month_bounds(cal_year, cal_month)
        p_code = f"{cal_year:04d}-{cal_month:02d}"
        p_name = f"{calendar.month_name[cal_month]} {cal_year}"
        period_specs.append((idx + 1, p_start, p_end, p_code, p_name))

    fy_start = period_specs[0][1]
    fy_end = period_specs[-1][2]

    overlap = await session.scalar(
        select(FinFiscalYear.id)
        .where(
            FinFiscalYear.tenant_id == tenant_id,
            FinFiscalYear.start_date <= fy_end,
            FinFiscalYear.end_date >= fy_start,
        )
        .limit(1)
    )
    if overlap is not None:
        raise ConflictError(
            f"Fiscal year date range {fy_start}..{fy_end} overlaps an existing fiscal year."
        )

    fy = FinFiscalYear(
        tenant_id=tenant_id,
        code=fy_code,
        name=fy_name,
        start_date=fy_start,
        end_date=fy_end,
        status=FiscalYearStatus.OPEN.value,
        version=1,
        created_by=actor_user_id,
        updated_by=actor_user_id,
    )
    session.add(fy)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(f"Fiscal year code '{fy_code}' already exists.") from exc

    periods: list[FinFiscalPeriod] = []
    for p_num, p_start, p_end, p_code, p_name in period_specs:
        period = FinFiscalPeriod(
            tenant_id=tenant_id,
            fiscal_year_id=fy.id,
            period_number=p_num,
            code=p_code,
            name=p_name,
            start_date=p_start,
            end_date=p_end,
            status=FiscalPeriodStatus.OPEN.value,
            version=1,
            created_by=actor_user_id,
            updated_by=actor_user_id,
        )
        session.add(period)
        periods.append(period)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError("Fiscal period code collides with an existing period.") from exc
    return fy, periods


async def list_fiscal_years(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    include_periods: bool = True,
) -> list[FiscalYearRead]:
    """Return all fiscal years for the tenant ordered by start_date descending."""
    tenant_id = principal.active_organization_id
    years = list(
        (
            await session.execute(
                select(FinFiscalYear)
                .where(FinFiscalYear.tenant_id == tenant_id)
                .order_by(FinFiscalYear.start_date.desc(), FinFiscalYear.id.asc())
            )
        )
        .scalars()
        .all()
    )
    periods_by_fy: dict[UUID, list[FiscalPeriodRead]] = {}
    if include_periods and years:
        fy_codes = {y.id: y.code for y in years}
        for period in (
            await session.execute(
                select(FinFiscalPeriod)
                .where(
                    FinFiscalPeriod.tenant_id == tenant_id,
                    FinFiscalPeriod.fiscal_year_id.in_(list(fy_codes)),
                )
                .order_by(
                    FinFiscalPeriod.fiscal_year_id.asc(),
                    FinFiscalPeriod.period_number.asc(),
                )
            )
        ).scalars():
            periods_by_fy.setdefault(period.fiscal_year_id, []).append(
                _to_period_read(period, fy_code=fy_codes[period.fiscal_year_id])
            )

    return [
        FiscalYearRead(
            id=fy.id,
            code=fy.code,
            name=fy.name,
            start_date=fy.start_date,
            end_date=fy.end_date,
            status=FiscalYearStatus(fy.status),
            version=fy.version,
            periods=periods_by_fy.get(fy.id, []),
            created_at=fy.created_at,
            updated_at=fy.updated_at,
        )
        for fy in years
    ]


async def create_fiscal_year(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: FiscalYearCreate,
    idempotency_key: str | None,
    request: Request | None = None,
) -> FiscalYearRead:
    """Create a fiscal year honoring organization_settings.fiscal_year_start_month."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="fin.fy.create",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission_code(principal, "finance:periods:manage")
        return FiscalYearRead.model_validate(replay.body)

    # Lock settings row to serialize against fiscal_year_start_month changes.
    settings_row = await get_finance_org_settings(session, tenant_id=tenant_id, for_update=True)
    fy, periods = await generate_fiscal_year_with_periods(
        session,
        tenant_id=tenant_id,
        start_year=payload.start_year,
        start_month=settings_row.fiscal_year_start_month,
        actor_user_id=principal.user_id,
        code=payload.code,
        name=payload.name,
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.fiscal_year.created",
        resource_type="fin_fiscal_year",
        resource_id=fy.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "fiscal_year_code": fy.code,
            "start_date": fy.start_date.isoformat(),
            "end_date": fy.end_date.isoformat(),
            "periods_created": len(periods),
        },
    )
    dto = FiscalYearRead(
        id=fy.id,
        code=fy.code,
        name=fy.name,
        start_date=fy.start_date,
        end_date=fy.end_date,
        status=FiscalYearStatus(fy.status),
        version=fy.version,
        periods=[_to_period_read(p, fy_code=fy.code) for p in periods],
        created_at=fy.created_at,
        updated_at=fy.updated_at,
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=201,
        response_body=dto.model_dump(mode="json"),
    )
    return dto


async def close_fiscal_year(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    fy_id: UUID,
    payload: VersionActionRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> FiscalYearRead:
    """Close a fiscal year only when all 12 monthly periods are hard-closed."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"fin.fy.close:{fy_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission_code(principal, "finance:periods:close")
        return FiscalYearRead.model_validate(replay.body)

    fy = (
        await session.execute(
            select(FinFiscalYear)
            .where(FinFiscalYear.tenant_id == tenant_id, FinFiscalYear.id == fy_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if fy is None:
        raise NotFoundError("Fiscal year not found.")
    if fy.version != payload.expected_version:
        raise ConflictError("Fiscal year was modified concurrently. Reload and retry.")
    if fy.status == FiscalYearStatus.CLOSED.value:
        raise ConflictError("Fiscal year is already closed.")

    periods = list(
        (
            await session.execute(
                select(FinFiscalPeriod)
                .where(
                    FinFiscalPeriod.tenant_id == tenant_id,
                    FinFiscalPeriod.fiscal_year_id == fy.id,
                )
                .order_by(FinFiscalPeriod.period_number.asc())
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    if len(periods) != 12 or any(
        p.status != FiscalPeriodStatus.HARD_CLOSED.value for p in periods
    ):
        raise ConflictError(
            "All 12 accounting periods must be hard-closed before closing the fiscal year."
        )

    fy.status = FiscalYearStatus.CLOSED.value
    fy.version += 1
    fy.updated_by = principal.user_id
    await session.flush()
    await session.refresh(fy, attribute_names=["updated_at"])

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.fiscal_year.closed",
        resource_type="fin_fiscal_year",
        resource_id=fy.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"fiscal_year_code": fy.code, "status": fy.status},
    )
    dto = FiscalYearRead(
        id=fy.id,
        code=fy.code,
        name=fy.name,
        start_date=fy.start_date,
        end_date=fy.end_date,
        status=FiscalYearStatus(fy.status),
        version=fy.version,
        periods=[_to_period_read(p, fy_code=fy.code) for p in periods],
        created_at=fy.created_at,
        updated_at=fy.updated_at,
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=dto.model_dump(mode="json"),
    )
    return dto


async def list_periods(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    fiscal_year_id: UUID | None = None,
    status: FiscalPeriodStatus | None = None,
) -> list[FiscalPeriodRead]:
    """List tenant monthly accounting periods ordered chronologically."""
    tenant_id = principal.active_organization_id
    filters = [FinFiscalPeriod.tenant_id == tenant_id]
    if fiscal_year_id is not None:
        filters.append(FinFiscalPeriod.fiscal_year_id == fiscal_year_id)
    if status is not None:
        filters.append(FinFiscalPeriod.status == status.value)

    rows = list(
        (
            await session.execute(
                select(FinFiscalPeriod, FinFiscalYear.code)
                .join(
                    FinFiscalYear,
                    (FinFiscalYear.tenant_id == FinFiscalPeriod.tenant_id)
                    & (FinFiscalYear.id == FinFiscalPeriod.fiscal_year_id),
                )
                .where(*filters)
                .order_by(FinFiscalPeriod.start_date.asc(), FinFiscalPeriod.id.asc())
            )
        ).all()
    )
    return [_to_period_read(period, fy_code=str(fy_code)) for period, fy_code in rows]


async def _load_period_and_fy_for_update(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    period_id: UUID,
) -> tuple[FinFiscalPeriod, FinFiscalYear]:
    fy_id = await session.scalar(
        select(FinFiscalPeriod.fiscal_year_id).where(
            FinFiscalPeriod.tenant_id == tenant_id,
            FinFiscalPeriod.id == period_id,
        )
    )
    if fy_id is None:
        raise NotFoundError("Fiscal period not found.")

    # Global lock order: fin_fiscal_years before fin_fiscal_periods.
    fy = (
        await session.execute(
            select(FinFiscalYear)
            .where(FinFiscalYear.tenant_id == tenant_id, FinFiscalYear.id == fy_id)
            .with_for_update()
        )
    ).scalar_one()
    period = (
        await session.execute(
            select(FinFiscalPeriod)
            .where(FinFiscalPeriod.tenant_id == tenant_id, FinFiscalPeriod.id == period_id)
            .with_for_update()
        )
    ).scalar_one()
    return period, fy


async def soft_close_period(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    period_id: UUID,
    payload: VersionActionRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> FiscalPeriodRead:
    """Transition an open period to soft_closed (override posts allowed with permission+reason)."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"fin.per.sclose:{period_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission_code(principal, "finance:periods:close")
        return FiscalPeriodRead.model_validate(replay.body)

    period, fy = await _load_period_and_fy_for_update(
        session, tenant_id=tenant_id, period_id=period_id
    )
    if period.version != payload.expected_version:
        raise ConflictError("Fiscal period was modified concurrently. Reload and retry.")
    if period.status != FiscalPeriodStatus.OPEN.value:
        raise ConflictError("Only open periods can be soft-closed.")

    now = datetime.now(UTC)
    period.status = FiscalPeriodStatus.SOFT_CLOSED.value
    period.closed_at = now
    period.closed_by_membership_id = principal.membership_id
    period.version += 1
    period.updated_by = principal.user_id
    await session.flush()
    await session.refresh(period, attribute_names=["updated_at"])

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.fiscal_period.soft_closed",
        resource_type="fin_fiscal_period",
        resource_id=period.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"period_code": period.code, "status": period.status},
    )
    dto = _to_period_read(period, fy_code=fy.code)
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=dto.model_dump(mode="json"),
    )
    return dto


async def hard_close_period(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    period_id: UUID,
    payload: VersionActionRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> FiscalPeriodRead:
    """Transition open/soft_closed period to hard_closed; blocked if draft JEs exist."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"fin.per.hclose:{period_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission_code(principal, "finance:periods:close")
        return FiscalPeriodRead.model_validate(replay.body)

    period, fy = await _load_period_and_fy_for_update(
        session, tenant_id=tenant_id, period_id=period_id
    )
    if period.version != payload.expected_version:
        raise ConflictError("Fiscal period was modified concurrently. Reload and retry.")
    if period.status == FiscalPeriodStatus.HARD_CLOSED.value:
        raise ConflictError("Fiscal period is already hard-closed.")

    draft_count = int(
        (
            await session.execute(
                select(func.count(FinJournalEntry.id)).where(
                    FinJournalEntry.tenant_id == tenant_id,
                    FinJournalEntry.fiscal_period_id == period.id,
                    FinJournalEntry.status == JournalEntryStatus.DRAFT.value,
                    FinJournalEntry.deleted_at.is_(None),
                )
            )
        ).scalar_one()
    )
    if draft_count > 0:
        raise AppError(
            f"Cannot hard-close period '{period.code}' while {draft_count} draft "
            "journal entries remain unposted.",
            code="period_has_draft_journals",
            status_code=409,
        )

    now = datetime.now(UTC)
    period.status = FiscalPeriodStatus.HARD_CLOSED.value
    period.closed_at = now
    period.closed_by_membership_id = principal.membership_id
    period.version += 1
    period.updated_by = principal.user_id
    await session.flush()
    await session.refresh(period, attribute_names=["updated_at"])

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.fiscal_period.hard_closed",
        resource_type="fin_fiscal_period",
        resource_id=period.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"period_code": period.code, "status": period.status},
    )
    dto = _to_period_read(period, fy_code=fy.code)
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=dto.model_dump(mode="json"),
    )
    return dto


async def reopen_period(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    period_id: UUID,
    payload: PeriodReopenRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> FiscalPeriodRead:
    """Reopen a soft_closed or hard_closed period with mandatory audit reason."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"fin.per.reopen:{period_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission_code(principal, "finance:periods:reopen")
        return FiscalPeriodRead.model_validate(replay.body)

    period, fy = await _load_period_and_fy_for_update(
        session, tenant_id=tenant_id, period_id=period_id
    )
    if period.version != payload.expected_version:
        raise ConflictError("Fiscal period was modified concurrently. Reload and retry.")
    if period.status == FiscalPeriodStatus.OPEN.value:
        raise ConflictError("Fiscal period is already open.")

    now = datetime.now(UTC)
    period.status = FiscalPeriodStatus.OPEN.value
    period.closed_at = None
    period.closed_by_membership_id = None
    period.reopened_at = now
    period.reopen_reason = payload.reason
    period.version += 1
    period.updated_by = principal.user_id

    if fy.status == FiscalYearStatus.CLOSED.value:
        fy.status = FiscalYearStatus.OPEN.value
        fy.version += 1
        fy.updated_by = principal.user_id
    await session.flush()
    await session.refresh(period, attribute_names=["updated_at"])

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.fiscal_period.reopened",
        resource_type="fin_fiscal_period",
        resource_id=period.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "period_code": period.code,
            "status": period.status,
            "fiscal_year_code": fy.code,
        },
    )
    dto = _to_period_read(period, fy_code=fy.code)
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=dto.model_dump(mode="json"),
    )
    return dto
