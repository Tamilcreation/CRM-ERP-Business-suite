"""Financial reporting and formula-escaped CSV export services for Finance GL (Phase 3C)."""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.authentication.rate_limit import _enforce_redis_window_limit
from app.modules.finance.common import (
    EXPORT_MAX_ROWS,
    compute_normal_balance,
    get_finance_org_settings,
    quantize_money,
    render_csv_rows,
    unprocessable_entity,
)
from app.modules.finance.models import (
    AccountType,
    FinAccount,
    FinFiscalYear,
    FinJournalEntry,
    FinJournalLine,
    JournalEntryStatus,
    NormalBalance,
)
from app.modules.finance.schemas import (
    BalanceSheetReport,
    FinancialStatementRow,
    GeneralLedgerLineRow,
    GeneralLedgerReport,
    ProfitAndLossReport,
    TrialBalanceReport,
    TrialBalanceRow,
)

_REPORTABLE_STATUSES = (JournalEntryStatus.POSTED.value, JournalEntryStatus.REVERSED.value)
_EXPORT_WINDOW_SECONDS = 60
_EXPORT_MAX_ATTEMPTS = 20


def _split_debit_credit(net_debit_minus_credit: Decimal) -> tuple[Decimal, Decimal]:
    net = quantize_money(net_debit_minus_credit)
    if net >= Decimal("0.00"):
        return net, Decimal("0.00")
    return Decimal("0.00"), quantize_money(-net)


def _normal_signed_delta(
    debit: Decimal, credit: Decimal, normal_balance: NormalBalance
) -> Decimal:
    if normal_balance == NormalBalance.DEBIT:
        return quantize_money(debit - credit)
    return quantize_money(credit - debit)


async def _require_gl_currency(session: AsyncSession, *, tenant_id: UUID) -> tuple[str, int]:
    settings_row = await get_finance_org_settings(session, tenant_id=tenant_id)
    if settings_row.gl_initialized_at is None or not settings_row.gl_functional_currency:
        raise ConflictError("Finance GL must be initialized before generating reports.")
    return settings_row.gl_functional_currency, settings_row.fiscal_year_start_month


def _fallback_fy_start(as_of_date: date, start_month: int) -> date:
    if as_of_date.month >= start_month:
        return date(as_of_date.year, start_month, 1)
    return date(as_of_date.year - 1, start_month, 1)


async def _resolve_current_fy_start(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    as_of_date: date,
    start_month: int,
) -> date:
    fy_start = await session.scalar(
        select(FinFiscalYear.start_date)
        .where(
            FinFiscalYear.tenant_id == tenant_id,
            FinFiscalYear.start_date <= as_of_date,
            FinFiscalYear.end_date >= as_of_date,
        )
        .order_by(FinFiscalYear.start_date.desc())
        .limit(1)
    )
    if fy_start is not None:
        return fy_start
    return _fallback_fy_start(as_of_date, start_month)


async def _aggregate_account_sums(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    currency: str,
    from_date: date | None,
    to_date: date,
    strictly_before: date | None = None,
) -> dict[UUID, tuple[Decimal, Decimal]]:
    filters = [
        FinJournalEntry.tenant_id == tenant_id,
        FinJournalLine.tenant_id == tenant_id,
        FinJournalEntry.status.in_(_REPORTABLE_STATUSES),
        FinJournalEntry.currency == currency,
        FinJournalEntry.deleted_at.is_(None),
    ]
    if strictly_before is not None:
        filters.append(FinJournalEntry.posting_date < strictly_before)
    else:
        if from_date is not None:
            filters.append(FinJournalEntry.posting_date >= from_date)
        filters.append(FinJournalEntry.posting_date <= to_date)

    rows = (
        await session.execute(
            select(
                FinJournalLine.account_id,
                func.coalesce(func.sum(FinJournalLine.debit_amount), 0),
                func.coalesce(func.sum(FinJournalLine.credit_amount), 0),
            )
            .join(
                FinJournalEntry,
                (FinJournalEntry.tenant_id == FinJournalLine.tenant_id)
                & (FinJournalEntry.id == FinJournalLine.journal_entry_id),
            )
            .where(*filters)
            .group_by(FinJournalLine.account_id)
        )
    ).all()
    return {
        acct_id: (quantize_money(Decimal(str(d))), quantize_money(Decimal(str(c))))
        for acct_id, d, c in rows
    }


async def generate_trial_balance(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    to_date: date,
    from_date: date | None = None,
) -> TrialBalanceReport:
    """Compute per-account opening, period, and closing balances strictly by posting_date."""
    tenant_id = principal.active_organization_id
    if from_date is not None and from_date > to_date:
        raise unprocessable_entity("from_date must not be after to_date.")
    currency, _ = await _require_gl_currency(session, tenant_id=tenant_id)

    accounts = list(
        (
            await session.execute(
                select(FinAccount)
                .where(
                    FinAccount.tenant_id == tenant_id,
                    FinAccount.deleted_at.is_(None),
                    FinAccount.is_group.is_(False),
                )
                .order_by(FinAccount.code.asc(), FinAccount.id.asc())
            )
        )
        .scalars()
        .all()
    )

    opening_sums: dict[UUID, tuple[Decimal, Decimal]] = {}
    if from_date is not None:
        opening_sums = await _aggregate_account_sums(
            session,
            tenant_id=tenant_id,
            currency=currency,
            from_date=None,
            to_date=to_date,
            strictly_before=from_date,
        )
    period_sums = await _aggregate_account_sums(
        session,
        tenant_id=tenant_id,
        currency=currency,
        from_date=from_date,
        to_date=to_date,
    )

    tb_rows: list[TrialBalanceRow] = []
    tot_open_d = tot_open_c = Decimal("0.00")
    tot_per_d = tot_per_c = Decimal("0.00")
    tot_close_d = tot_close_c = Decimal("0.00")

    for acct in accounts:
        od_raw, oc_raw = opening_sums.get(acct.id, (Decimal("0.00"), Decimal("0.00")))
        pd_raw, pc_raw = period_sums.get(acct.id, (Decimal("0.00"), Decimal("0.00")))
        if (
            od_raw == Decimal("0.00")
            and oc_raw == Decimal("0.00")
            and pd_raw == Decimal("0.00")
            and pc_raw == Decimal("0.00")
        ):
            continue

        open_d, open_c = _split_debit_credit(od_raw - oc_raw)
        close_d, close_c = _split_debit_credit((od_raw + pd_raw) - (oc_raw + pc_raw))
        tot_open_d = quantize_money(tot_open_d + open_d)
        tot_open_c = quantize_money(tot_open_c + open_c)
        tot_per_d = quantize_money(tot_per_d + pd_raw)
        tot_per_c = quantize_money(tot_per_c + pc_raw)
        tot_close_d = quantize_money(tot_close_d + close_d)
        tot_close_c = quantize_money(tot_close_c + close_c)

        acct_type = AccountType(acct.account_type)
        tb_rows.append(
            TrialBalanceRow(
                account_id=acct.id,
                account_code=acct.code,
                account_name=acct.name,
                account_type=acct_type,
                normal_balance=compute_normal_balance(acct_type, is_contra=acct.is_contra),
                is_contra=acct.is_contra,
                opening_debit=open_d,
                opening_credit=open_c,
                period_debit=pd_raw,
                period_credit=pc_raw,
                closing_debit=close_d,
                closing_credit=close_c,
            )
        )

    is_balanced = (
        tot_open_d == tot_open_c and tot_per_d == tot_per_c and tot_close_d == tot_close_c
    )
    return TrialBalanceReport(
        currency=currency,
        from_date=from_date,
        to_date=to_date,
        rows=tb_rows,
        total_opening_debit=tot_open_d,
        total_opening_credit=tot_open_c,
        total_period_debit=tot_per_d,
        total_period_credit=tot_per_c,
        total_closing_debit=tot_close_d,
        total_closing_credit=tot_close_c,
        is_balanced=is_balanced,
    )


async def generate_general_ledger(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    account_id: UUID,
    from_date: date,
    to_date: date,
    limit: int = 100,
    offset: int = 0,
) -> GeneralLedgerReport:
    """Compute paginated chronological General Ledger activity with exact running balance."""
    tenant_id = principal.active_organization_id
    if from_date > to_date:
        raise unprocessable_entity("from_date must not be after to_date.")
    currency, _ = await _require_gl_currency(session, tenant_id=tenant_id)

    account = (
        await session.execute(
            select(FinAccount).where(
                FinAccount.tenant_id == tenant_id,
                FinAccount.id == account_id,
                FinAccount.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if account is None:
        raise NotFoundError("GL account not found.")

    acct_type = AccountType(account.account_type)
    normal_bal = compute_normal_balance(acct_type, is_contra=account.is_contra)

    open_row = (
        await session.execute(
            select(
                func.coalesce(func.sum(FinJournalLine.debit_amount), 0),
                func.coalesce(func.sum(FinJournalLine.credit_amount), 0),
            )
            .join(
                FinJournalEntry,
                (FinJournalEntry.tenant_id == FinJournalLine.tenant_id)
                & (FinJournalEntry.id == FinJournalLine.journal_entry_id),
            )
            .where(
                FinJournalLine.tenant_id == tenant_id,
                FinJournalLine.account_id == account.id,
                FinJournalEntry.status.in_(_REPORTABLE_STATUSES),
                FinJournalEntry.currency == currency,
                FinJournalEntry.deleted_at.is_(None),
                FinJournalEntry.posting_date < from_date,
            )
        )
    ).one()
    opening_balance = _normal_signed_delta(
        Decimal(str(open_row[0])), Decimal(str(open_row[1])), normal_bal
    )

    period_filters = [
        FinJournalLine.tenant_id == tenant_id,
        FinJournalLine.account_id == account.id,
        FinJournalEntry.status.in_(_REPORTABLE_STATUSES),
        FinJournalEntry.currency == currency,
        FinJournalEntry.deleted_at.is_(None),
        FinJournalEntry.posting_date >= from_date,
        FinJournalEntry.posting_date <= to_date,
    ]
    period_totals = (
        await session.execute(
            select(
                func.count(FinJournalLine.id),
                func.coalesce(func.sum(FinJournalLine.debit_amount), 0),
                func.coalesce(func.sum(FinJournalLine.credit_amount), 0),
            )
            .join(
                FinJournalEntry,
                (FinJournalEntry.tenant_id == FinJournalLine.tenant_id)
                & (FinJournalEntry.id == FinJournalLine.journal_entry_id),
            )
            .where(*period_filters)
        )
    ).one()
    total_rows = int(period_totals[0])
    period_debit = quantize_money(Decimal(str(period_totals[1])))
    period_credit = quantize_money(Decimal(str(period_totals[2])))
    closing_balance = quantize_money(
        opening_balance + _normal_signed_delta(period_debit, period_credit, normal_bal)
    )

    all_period_rows = list(
        (
            await session.execute(
                select(
                    FinJournalEntry.id,
                    FinJournalEntry.entry_number,
                    FinJournalEntry.posting_date,
                    FinJournalEntry.status,
                    FinJournalEntry.source_module,
                    FinJournalEntry.description,
                    FinJournalEntry.reference,
                    FinJournalLine.memo,
                    FinJournalLine.debit_amount,
                    FinJournalLine.credit_amount,
                )
                .join(
                    FinJournalEntry,
                    (FinJournalEntry.tenant_id == FinJournalLine.tenant_id)
                    & (FinJournalEntry.id == FinJournalLine.journal_entry_id),
                )
                .where(*period_filters)
                .order_by(
                    FinJournalEntry.posting_date.asc(),
                    FinJournalEntry.created_at.asc(),
                    FinJournalEntry.id.asc(),
                    FinJournalLine.line_number.asc(),
                    FinJournalLine.id.asc(),
                )
                .limit(offset + limit)
            )
        ).all()
    )

    running = opening_balance
    page_rows: list[GeneralLedgerLineRow] = []
    for idx, row in enumerate(all_period_rows):
        d = quantize_money(Decimal(str(row[8])))
        c = quantize_money(Decimal(str(row[9])))
        running = quantize_money(running + _normal_signed_delta(d, c, normal_bal))
        if idx >= offset:
            page_rows.append(
                GeneralLedgerLineRow(
                    entry_id=row[0],
                    entry_number=str(row[1]),
                    posting_date=row[2],
                    status=JournalEntryStatus(str(row[3])),
                    source_module=str(row[4]),
                    description=str(row[5]),
                    reference=str(row[6]) if row[6] is not None else None,
                    memo=str(row[7]) if row[7] is not None else None,
                    debit_amount=d,
                    credit_amount=c,
                    running_balance=running,
                )
            )

    return GeneralLedgerReport(
        account_id=account.id,
        account_code=account.code,
        account_name=account.name,
        account_type=acct_type,
        normal_balance=normal_bal,
        currency=currency,
        from_date=from_date,
        to_date=to_date,
        opening_balance=opening_balance,
        closing_balance=closing_balance,
        period_debit=period_debit,
        period_credit=period_credit,
        rows=page_rows,
        total_rows=total_rows,
        limit=limit,
        offset=offset,
    )


async def generate_profit_and_loss(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    from_date: date,
    to_date: date,
) -> ProfitAndLossReport:
    """Compute accrual Profit & Loss statement strictly by posting_date."""
    tenant_id = principal.active_organization_id
    if from_date > to_date:
        raise unprocessable_entity("from_date must not be after to_date.")
    currency, _ = await _require_gl_currency(session, tenant_id=tenant_id)

    accounts = list(
        (
            await session.execute(
                select(FinAccount)
                .where(
                    FinAccount.tenant_id == tenant_id,
                    FinAccount.deleted_at.is_(None),
                    FinAccount.is_group.is_(False),
                    FinAccount.account_type.in_(
                        (AccountType.REVENUE.value, AccountType.EXPENSE.value)
                    ),
                )
                .order_by(FinAccount.code.asc(), FinAccount.id.asc())
            )
        )
        .scalars()
        .all()
    )
    sums = await _aggregate_account_sums(
        session,
        tenant_id=tenant_id,
        currency=currency,
        from_date=from_date,
        to_date=to_date,
    )

    revenue_rows: list[FinancialStatementRow] = []
    expense_rows: list[FinancialStatementRow] = []
    total_revenue = Decimal("0.00")
    total_expenses = Decimal("0.00")

    for acct in accounts:
        d, c = sums.get(acct.id, (Decimal("0.00"), Decimal("0.00")))
        if d == Decimal("0.00") and c == Decimal("0.00"):
            continue
        if acct.account_type == AccountType.REVENUE.value:
            # Contra revenue carries debit balance -> negative, reducing total_revenue.
            amt = quantize_money(c - d)
            total_revenue = quantize_money(total_revenue + amt)
            revenue_rows.append(
                FinancialStatementRow(
                    account_id=acct.id,
                    account_code=acct.code,
                    account_name=acct.name,
                    account_type=AccountType.REVENUE,
                    account_subtype=acct.account_subtype,
                    is_contra=acct.is_contra,
                    amount=amt,
                )
            )
        else:
            amt = quantize_money(d - c)
            total_expenses = quantize_money(total_expenses + amt)
            expense_rows.append(
                FinancialStatementRow(
                    account_id=acct.id,
                    account_code=acct.code,
                    account_name=acct.name,
                    account_type=AccountType.EXPENSE,
                    account_subtype=acct.account_subtype,
                    is_contra=acct.is_contra,
                    amount=amt,
                )
            )

    return ProfitAndLossReport(
        currency=currency,
        from_date=from_date,
        to_date=to_date,
        revenue_rows=revenue_rows,
        expense_rows=expense_rows,
        total_revenue=total_revenue,
        total_expenses=total_expenses,
        net_income=quantize_money(total_revenue - total_expenses),
    )


async def generate_balance_sheet(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    as_of_date: date,
) -> BalanceSheetReport:
    """Compute Balance Sheet with multi-year unclosed retained earnings (zero double-counting)."""
    tenant_id = principal.active_organization_id
    currency, start_month = await _require_gl_currency(session, tenant_id=tenant_id)
    current_fy_start = await _resolve_current_fy_start(
        session, tenant_id=tenant_id, as_of_date=as_of_date, start_month=start_month
    )

    accounts = list(
        (
            await session.execute(
                select(FinAccount)
                .where(
                    FinAccount.tenant_id == tenant_id,
                    FinAccount.deleted_at.is_(None),
                    FinAccount.is_group.is_(False),
                )
                .order_by(FinAccount.code.asc(), FinAccount.id.asc())
            )
        )
        .scalars()
        .all()
    )
    prior_sums = await _aggregate_account_sums(
        session,
        tenant_id=tenant_id,
        currency=currency,
        from_date=None,
        to_date=as_of_date,
        strictly_before=current_fy_start,
    )
    curr_sums = await _aggregate_account_sums(
        session,
        tenant_id=tenant_id,
        currency=currency,
        from_date=current_fy_start,
        to_date=as_of_date,
    )

    combined: dict[UUID, tuple[Decimal, Decimal]] = defaultdict(
        lambda: (Decimal("0.00"), Decimal("0.00"))
    )
    for aid, (d, c) in prior_sums.items():
        combined[aid] = (d, c)
    for aid, (d, c) in curr_sums.items():
        prev_d, prev_c = combined[aid]
        combined[aid] = (quantize_money(prev_d + d), quantize_money(prev_c + c))

    asset_rows: list[FinancialStatementRow] = []
    liability_rows: list[FinancialStatementRow] = []
    equity_rows: list[FinancialStatementRow] = []
    total_assets = Decimal("0.00")
    total_liabilities = Decimal("0.00")
    posted_equity = Decimal("0.00")
    prior_unclosed = Decimal("0.00")
    current_net_income = Decimal("0.00")

    for acct in accounts:
        d, c = combined.get(acct.id, (Decimal("0.00"), Decimal("0.00")))
        if acct.account_type == AccountType.ASSET.value:
            amt = quantize_money(d - c)
            if amt != Decimal("0.00"):
                total_assets = quantize_money(total_assets + amt)
                asset_rows.append(
                    FinancialStatementRow(
                        account_id=acct.id,
                        account_code=acct.code,
                        account_name=acct.name,
                        account_type=AccountType.ASSET,
                        account_subtype=acct.account_subtype,
                        is_contra=acct.is_contra,
                        amount=amt,
                    )
                )
        elif acct.account_type == AccountType.LIABILITY.value:
            amt = quantize_money(c - d)
            if amt != Decimal("0.00"):
                total_liabilities = quantize_money(total_liabilities + amt)
                liability_rows.append(
                    FinancialStatementRow(
                        account_id=acct.id,
                        account_code=acct.code,
                        account_name=acct.name,
                        account_type=AccountType.LIABILITY,
                        account_subtype=acct.account_subtype,
                        is_contra=acct.is_contra,
                        amount=amt,
                    )
                )
        elif acct.account_type == AccountType.EQUITY.value:
            amt = quantize_money(c - d)
            if amt != Decimal("0.00"):
                posted_equity = quantize_money(posted_equity + amt)
                equity_rows.append(
                    FinancialStatementRow(
                        account_id=acct.id,
                        account_code=acct.code,
                        account_name=acct.name,
                        account_type=AccountType.EQUITY,
                        account_subtype=acct.account_subtype,
                        is_contra=acct.is_contra,
                        amount=amt,
                    )
                )
        else:
            # Revenue & Expense: (credit - debit) sums naturally to Revenue - Expense.
            # Explicitly closed prior-year entries zero out R/E and land in posted_equity.
            pd, pc = prior_sums.get(acct.id, (Decimal("0.00"), Decimal("0.00")))
            cd, cc = curr_sums.get(acct.id, (Decimal("0.00"), Decimal("0.00")))
            prior_unclosed = quantize_money(prior_unclosed + (pc - pd))
            current_net_income = quantize_money(current_net_income + (cc - cd))

    total_equity = quantize_money(posted_equity + prior_unclosed + current_net_income)
    total_l_and_e = quantize_money(total_liabilities + total_equity)
    return BalanceSheetReport(
        currency=currency,
        as_of_date=as_of_date,
        current_fiscal_year_start=current_fy_start,
        asset_rows=asset_rows,
        liability_rows=liability_rows,
        equity_rows=equity_rows,
        total_assets=total_assets,
        total_liabilities=total_liabilities,
        posted_equity=posted_equity,
        prior_years_unclosed_earnings=prior_unclosed,
        current_year_net_income=current_net_income,
        total_equity=total_equity,
        total_liabilities_and_equity=total_l_and_e,
        is_balanced=(total_assets == total_l_and_e),
    )


async def export_trial_balance_csv(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    to_date: date,
    from_date: date | None = None,
    request: Request | None = None,
) -> str:
    """Export formula-escaped Trial Balance CSV with rate limit and audit event."""
    tenant_id = principal.active_organization_id
    await _enforce_redis_window_limit(
        key=f"ratelimit:finance_export:{tenant_id}:{principal.user_id}",
        max_attempts=_EXPORT_MAX_ATTEMPTS,
        window_sec=_EXPORT_WINDOW_SECONDS,
        message="Too many finance CSV exports. Please retry shortly.",
    )
    report = await generate_trial_balance(
        session, principal=principal, to_date=to_date, from_date=from_date
    )
    headers = [
        "account_code",
        "account_name",
        "account_type",
        "normal_balance",
        "currency",
        "opening_debit",
        "opening_credit",
        "period_debit",
        "period_credit",
        "closing_debit",
        "closing_credit",
    ]
    if len(report.rows) > EXPORT_MAX_ROWS:
        raise BadRequestError(
            f"Export exceeds the {EXPORT_MAX_ROWS}-row limit. Narrow filters."
        )
    rows: list[list[object]] = [
        [
            r.account_code,
            r.account_name,
            r.account_type.value,
            r.normal_balance.value,
            report.currency,
            str(r.opening_debit),
            str(r.opening_credit),
            str(r.period_debit),
            str(r.period_credit),
            str(r.closing_debit),
            str(r.closing_credit),
        ]
        for r in report.rows
    ]
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.report.exported",
        resource_type="fin_report",
        resource_id=None,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "report": "trial_balance",
            "currency": report.currency,
            "exported_count": len(rows),
        },
    )
    return render_csv_rows(headers, rows)


async def export_journals_csv(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    status: JournalEntryStatus | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    request: Request | None = None,
) -> str:
    """Export formula-escaped Journal Register CSV capped at EXPORT_MAX_ROWS."""
    tenant_id = principal.active_organization_id
    await _enforce_redis_window_limit(
        key=f"ratelimit:finance_export:{tenant_id}:{principal.user_id}",
        max_attempts=_EXPORT_MAX_ATTEMPTS,
        window_sec=_EXPORT_WINDOW_SECONDS,
        message="Too many finance CSV exports. Please retry shortly.",
    )
    filters = [FinJournalEntry.tenant_id == tenant_id, FinJournalEntry.deleted_at.is_(None)]
    if status is not None:
        filters.append(FinJournalEntry.status == status.value)
    if from_date is not None:
        filters.append(FinJournalEntry.posting_date >= from_date)
    if to_date is not None:
        filters.append(FinJournalEntry.posting_date <= to_date)

    rows_db = list(
        (
            await session.execute(
                select(FinJournalEntry)
                .where(*filters)
                .order_by(FinJournalEntry.posting_date.asc(), FinJournalEntry.entry_number.asc())
                .limit(EXPORT_MAX_ROWS + 1)
            )
        )
        .scalars()
        .all()
    )
    if len(rows_db) > EXPORT_MAX_ROWS:
        raise BadRequestError(
            f"Export exceeds the {EXPORT_MAX_ROWS}-row limit. Narrow filters."
        )
    headers = [
        "entry_number",
        "posting_date",
        "status",
        "source_module",
        "currency",
        "total_debit",
        "total_credit",
        "description",
        "reference",
    ]
    rows: list[list[object]] = [
        [
            e.entry_number,
            e.posting_date.isoformat(),
            e.status,
            e.source_module,
            e.currency,
            str(e.total_debit),
            str(e.total_credit),
            e.description,
            e.reference or "",
        ]
        for e in rows_db
    ]
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.journal.exported",
        resource_type="fin_journal_entry",
        resource_id=None,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"exported_count": len(rows)},
    )
    return render_csv_rows(headers, rows)
