"""API router for Sub-Phase 3C Core Finance & General Ledger (`/api/v1/finance/...`)."""

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.schemas import PaginatedResponse
from app.core.database import get_db_session
from app.core.security import require_csrf_protection
from app.modules.authentication.dependencies import TenantPrincipalContext, require_permission
from app.modules.finance.coa_service import (
    create_account,
    delete_account,
    get_account,
    get_finance_settings,
    initialize_finance,
    list_accounts,
    update_account,
)
from app.modules.finance.journals_service import (
    create_journal_entry,
    delete_journal_entry,
    get_journal_entry,
    list_journal_entries,
    update_journal_entry,
)
from app.modules.finance.models import (
    AccountType,
    FiscalPeriodStatus,
    JournalEntryStatus,
)
from app.modules.finance.periods_service import (
    close_fiscal_year,
    create_fiscal_year,
    hard_close_period,
    list_fiscal_years,
    list_periods,
    reopen_period,
    soft_close_period,
)
from app.modules.finance.posting_service import post_journal_entry, reverse_journal_entry
from app.modules.finance.reports_service import (
    export_journals_csv,
    export_trial_balance_csv,
    generate_balance_sheet,
    generate_general_ledger,
    generate_profit_and_loss,
    generate_trial_balance,
)
from app.modules.finance.schemas import (
    AccountCreate,
    AccountRead,
    AccountUpdate,
    BalanceSheetReport,
    FinanceInitializeRequest,
    FinanceInitializeResponse,
    FinanceSettingsRead,
    FiscalPeriodRead,
    FiscalYearCreate,
    FiscalYearRead,
    GeneralLedgerReport,
    JournalEntryCreate,
    JournalEntryDetailRead,
    JournalEntryRead,
    JournalEntryUpdate,
    JournalPostRequest,
    JournalReverseRequest,
    PeriodReopenRequest,
    ProfitAndLossReport,
    TrialBalanceReport,
    VersionActionRequest,
)

router = APIRouter(prefix="/finance", tags=["Finance & General Ledger"])


# --- Settings & Initialization ---


@router.get("/settings", response_model=FinanceSettingsRead)
async def get_settings_endpoint(
    principal: TenantPrincipalContext = Depends(require_permission("finance:settings:read")),
    session: AsyncSession = Depends(get_db_session),
) -> FinanceSettingsRead:
    return await get_finance_settings(session, principal=principal)


@router.post(
    "/initialize",
    response_model=FinanceInitializeResponse,
    dependencies=[Depends(require_csrf_protection)],
)
async def initialize_endpoint(
    payload: FinanceInitializeRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:accounts:manage")),
    _periods_perm: TenantPrincipalContext = Depends(require_permission("finance:periods:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> FinanceInitializeResponse:
    result = await initialize_finance(
        session,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


# --- Chart of Accounts ---


@router.get("/accounts", response_model=PaginatedResponse[AccountRead])
async def list_accounts_endpoint(
    account_type: AccountType | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    is_group: bool | None = Query(default=None),
    currency: str | None = Query(default=None, min_length=3, max_length=3),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: TenantPrincipalContext = Depends(require_permission("finance:accounts:read")),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[AccountRead]:
    return await list_accounts(
        session,
        principal=principal,
        account_type=account_type,
        is_active=is_active,
        is_group=is_group,
        currency=currency,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/accounts",
    response_model=AccountRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def create_account_endpoint(
    payload: AccountCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:accounts:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> AccountRead:
    result = await create_account(
        session,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.get("/accounts/{account_id}", response_model=AccountRead)
async def get_account_endpoint(
    account_id: UUID,
    principal: TenantPrincipalContext = Depends(require_permission("finance:accounts:read")),
    session: AsyncSession = Depends(get_db_session),
) -> AccountRead:
    return await get_account(session, principal=principal, account_id=account_id)


@router.patch(
    "/accounts/{account_id}",
    response_model=AccountRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def update_account_endpoint(
    account_id: UUID,
    payload: AccountUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("finance:accounts:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> AccountRead:
    result = await update_account(
        session,
        principal=principal,
        account_id=account_id,
        payload=payload,
        request=request,
    )
    await session.commit()
    return result


@router.delete(
    "/accounts/{account_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def delete_account_endpoint(
    account_id: UUID,
    request: Request,
    expected_version: int = Query(ge=1),
    principal: TenantPrincipalContext = Depends(require_permission("finance:accounts:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    await delete_account(
        session,
        principal=principal,
        account_id=account_id,
        expected_version=expected_version,
        request=request,
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Fiscal Years & Periods ---


@router.get("/fiscal-years", response_model=list[FiscalYearRead])
async def list_fiscal_years_endpoint(
    include_periods: bool = Query(default=True),
    principal: TenantPrincipalContext = Depends(require_permission("finance:periods:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[FiscalYearRead]:
    return await list_fiscal_years(session, principal=principal, include_periods=include_periods)


@router.post(
    "/fiscal-years",
    response_model=FiscalYearRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def create_fiscal_year_endpoint(
    payload: FiscalYearCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:periods:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> FiscalYearRead:
    result = await create_fiscal_year(
        session,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.post(
    "/fiscal-years/{fy_id}/close",
    response_model=FiscalYearRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def close_fiscal_year_endpoint(
    fy_id: UUID,
    payload: VersionActionRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:periods:close")),
    session: AsyncSession = Depends(get_db_session),
) -> FiscalYearRead:
    result = await close_fiscal_year(
        session,
        principal=principal,
        fy_id=fy_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.get("/periods", response_model=list[FiscalPeriodRead])
async def list_periods_endpoint(
    fiscal_year_id: UUID | None = Query(default=None),
    period_status: FiscalPeriodStatus | None = Query(default=None, alias="status"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:periods:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[FiscalPeriodRead]:
    return await list_periods(
        session, principal=principal, fiscal_year_id=fiscal_year_id, status=period_status
    )


@router.post(
    "/periods/{period_id}/soft-close",
    response_model=FiscalPeriodRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def soft_close_period_endpoint(
    period_id: UUID,
    payload: VersionActionRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:periods:close")),
    session: AsyncSession = Depends(get_db_session),
) -> FiscalPeriodRead:
    result = await soft_close_period(
        session,
        principal=principal,
        period_id=period_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.post(
    "/periods/{period_id}/hard-close",
    response_model=FiscalPeriodRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def hard_close_period_endpoint(
    period_id: UUID,
    payload: VersionActionRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:periods:close")),
    session: AsyncSession = Depends(get_db_session),
) -> FiscalPeriodRead:
    result = await hard_close_period(
        session,
        principal=principal,
        period_id=period_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.post(
    "/periods/{period_id}/reopen",
    response_model=FiscalPeriodRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def reopen_period_endpoint(
    period_id: UUID,
    payload: PeriodReopenRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:periods:reopen")),
    session: AsyncSession = Depends(get_db_session),
) -> FiscalPeriodRead:
    result = await reopen_period(
        session,
        principal=principal,
        period_id=period_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


# --- Journal Entries ---


@router.get("/journals", response_model=PaginatedResponse[JournalEntryRead])
async def list_journals_endpoint(
    entry_status: JournalEntryStatus | None = Query(default=None, alias="status"),
    fiscal_period_id: UUID | None = Query(default=None),
    source_module: str | None = Query(default=None, max_length=32),
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: TenantPrincipalContext = Depends(require_permission("finance:journals:read")),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[JournalEntryRead]:
    return await list_journal_entries(
        session,
        principal=principal,
        status=entry_status,
        fiscal_period_id=fiscal_period_id,
        source_module=source_module,
        from_date=from_date,
        to_date=to_date,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.get("/journals/export")
async def export_journals_endpoint(
    request: Request,
    entry_status: JournalEntryStatus | None = Query(default=None, alias="status"),
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    principal: TenantPrincipalContext = Depends(require_permission("finance:journals:export")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    csv_body = await export_journals_csv(
        session,
        principal=principal,
        status=entry_status,
        from_date=from_date,
        to_date=to_date,
        request=request,
    )
    await session.commit()
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="journals.csv"'},
    )


@router.post(
    "/journals",
    response_model=JournalEntryDetailRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def create_journal_endpoint(
    payload: JournalEntryCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:journals:create")),
    session: AsyncSession = Depends(get_db_session),
) -> JournalEntryDetailRead:
    result = await create_journal_entry(
        session,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.get("/journals/{entry_id}", response_model=JournalEntryDetailRead)
async def get_journal_endpoint(
    entry_id: UUID,
    principal: TenantPrincipalContext = Depends(require_permission("finance:journals:read")),
    session: AsyncSession = Depends(get_db_session),
) -> JournalEntryDetailRead:
    return await get_journal_entry(session, principal=principal, entry_id=entry_id)


@router.patch(
    "/journals/{entry_id}",
    response_model=JournalEntryDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def update_journal_endpoint(
    entry_id: UUID,
    payload: JournalEntryUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("finance:journals:update")),
    session: AsyncSession = Depends(get_db_session),
) -> JournalEntryDetailRead:
    result = await update_journal_entry(
        session,
        principal=principal,
        entry_id=entry_id,
        payload=payload,
        request=request,
    )
    await session.commit()
    return result


@router.delete(
    "/journals/{entry_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def delete_journal_endpoint(
    entry_id: UUID,
    request: Request,
    expected_version: int = Query(ge=1),
    principal: TenantPrincipalContext = Depends(require_permission("finance:journals:update")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    await delete_journal_entry(
        session,
        principal=principal,
        entry_id=entry_id,
        expected_version=expected_version,
        request=request,
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/journals/{entry_id}/post",
    response_model=JournalEntryDetailRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_journal_endpoint(
    entry_id: UUID,
    payload: JournalPostRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:journals:post")),
    session: AsyncSession = Depends(get_db_session),
) -> JournalEntryDetailRead:
    result = await post_journal_entry(
        session,
        principal=principal,
        entry_id=entry_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.post(
    "/journals/{entry_id}/reverse",
    response_model=JournalEntryDetailRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def reverse_journal_endpoint(
    entry_id: UUID,
    payload: JournalReverseRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("finance:journals:reverse")),
    session: AsyncSession = Depends(get_db_session),
) -> JournalEntryDetailRead:
    result = await reverse_journal_entry(
        session,
        principal=principal,
        entry_id=entry_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


# --- Financial Reports ---


@router.get("/reports/trial-balance", response_model=TrialBalanceReport)
async def trial_balance_endpoint(
    to_date: date = Query(...),
    from_date: date | None = Query(default=None),
    principal: TenantPrincipalContext = Depends(require_permission("finance:reports:read")),
    session: AsyncSession = Depends(get_db_session),
) -> TrialBalanceReport:
    return await generate_trial_balance(
        session, principal=principal, to_date=to_date, from_date=from_date
    )


@router.get("/reports/trial-balance/export")
async def export_trial_balance_endpoint(
    request: Request,
    to_date: date = Query(...),
    from_date: date | None = Query(default=None),
    principal: TenantPrincipalContext = Depends(require_permission("finance:reports:export")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    csv_body = await export_trial_balance_csv(
        session, principal=principal, to_date=to_date, from_date=from_date, request=request
    )
    await session.commit()
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="trial-balance.csv"'},
    )


@router.get("/reports/general-ledger", response_model=GeneralLedgerReport)
async def general_ledger_endpoint(
    account_id: UUID = Query(...),
    from_date: date = Query(...),
    to_date: date = Query(...),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    principal: TenantPrincipalContext = Depends(require_permission("finance:reports:read")),
    session: AsyncSession = Depends(get_db_session),
) -> GeneralLedgerReport:
    return await generate_general_ledger(
        session,
        principal=principal,
        account_id=account_id,
        from_date=from_date,
        to_date=to_date,
        limit=limit,
        offset=offset,
    )


@router.get("/reports/profit-and-loss", response_model=ProfitAndLossReport)
async def profit_and_loss_endpoint(
    from_date: date = Query(...),
    to_date: date = Query(...),
    principal: TenantPrincipalContext = Depends(require_permission("finance:reports:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ProfitAndLossReport:
    return await generate_profit_and_loss(
        session, principal=principal, from_date=from_date, to_date=to_date
    )


@router.get("/reports/balance-sheet", response_model=BalanceSheetReport)
async def balance_sheet_endpoint(
    as_of_date: date = Query(...),
    principal: TenantPrincipalContext = Depends(require_permission("finance:reports:read")),
    session: AsyncSession = Depends(get_db_session),
) -> BalanceSheetReport:
    return await generate_balance_sheet(session, principal=principal, as_of_date=as_of_date)
