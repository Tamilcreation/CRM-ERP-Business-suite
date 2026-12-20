"""Comprehensive unit tests for Phase 3C Core Finance & General Ledger."""

import ast
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from app.common.models import Base
from app.core.exceptions import AppError, ConflictError
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.finance.coa_service import (
    create_account,
    delete_account,
    get_finance_settings,
    initialize_finance,
    list_accounts,
    update_account,
)
from app.modules.finance.common import (
    MAX_LINE_AMOUNT,
    compute_normal_balance,
    normalize_gl_currency_or_422,
    require_valid_inventory_cost,
)
from app.modules.finance.journals_service import (
    create_journal_entry,
    delete_journal_entry,
    update_journal_entry,
)
from app.modules.finance.models import (
    AccountType,
    FinAccount,
    FiscalPeriodStatus,
    JournalEntryStatus,
    JournalSourceModule,
    NormalBalance,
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
from app.modules.finance.posting_service import (
    post_journal_entry,
    post_system_journal_entry,
    reverse_journal_entry,
)
from app.modules.finance.reports_service import (
    generate_balance_sheet,
    generate_general_ledger,
    generate_profit_and_loss,
    generate_trial_balance,
)
from app.modules.finance.schemas import (
    AccountCreate,
    AccountUpdate,
    FinanceInitializeRequest,
    FiscalYearCreate,
    JournalEntryCreate,
    JournalLineInput,
    JournalPostRequest,
    JournalReverseRequest,
    PeriodReopenRequest,
    VersionActionRequest,
)
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.organizations.schemas import OrganizationSettingUpdate
from app.modules.organizations.service import update_organization_settings
from app.modules.rbac.catalog import FINANCE_3C_PERMISSION_CODES
from app.modules.users.models import OrganizationMembership, User
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


async def _setup_org() -> tuple[
    async_sessionmaker[AsyncSession],
    object,
    Organization,
    TenantPrincipalContext,
    TenantPrincipalContext,
]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    async with factory() as db:
        u1 = User(email="creator@fin.test", password_hash="$stub")
        u2 = User(email="poster@fin.test", password_hash="$stub")
        org = Organization(name="Fin Co", slug=f"fin-{uuid.uuid4().hex[:8]}")
        db.add_all([u1, u2, org])
        await db.flush()
        db.add(OrganizationSetting(tenant_id=org.id, default_currency="USD"))
        m1 = OrganizationMembership(tenant_id=org.id, user_id=u1.id, status="active")
        m2 = OrganizationMembership(tenant_id=org.id, user_id=u2.id, status="active")
        db.add_all([m1, m2])
        await db.commit()

        p1 = TenantPrincipalContext(
            user_id=u1.id,
            email=u1.email,
            session_id=uuid.uuid4(),
            active_organization_id=org.id,
            membership_id=m1.id,
            permissions=FINANCE_3C_PERMISSION_CODES,
        )
        p2 = TenantPrincipalContext(
            user_id=u2.id,
            email=u2.email,
            session_id=uuid.uuid4(),
            active_organization_id=org.id,
            membership_id=m2.id,
            permissions=FINANCE_3C_PERMISSION_CODES,
        )
    return factory, engine, org, p1, p2


def test_currency_precision_and_contra_rules() -> None:
    assert normalize_gl_currency_or_422("inr") == "INR"
    assert normalize_gl_currency_or_422("usd") == "USD"
    assert normalize_gl_currency_or_422("eur") == "EUR"
    for bad in ("JPY", "KRW", "BHD", "KWD"):
        with pytest.raises(AppError) as exc_info:
            normalize_gl_currency_or_422(bad)
        assert exc_info.value.status_code == 422

    assert compute_normal_balance(AccountType.ASSET, is_contra=False) == NormalBalance.DEBIT
    assert compute_normal_balance(AccountType.ASSET, is_contra=True) == NormalBalance.CREDIT
    assert compute_normal_balance(AccountType.REVENUE, is_contra=False) == NormalBalance.CREDIT
    assert compute_normal_balance(AccountType.REVENUE, is_contra=True) == NormalBalance.DEBIT
    assert compute_normal_balance(AccountType.EXPENSE, is_contra=True) == NormalBalance.CREDIT


def test_overflow_bounds_anti_forgery_and_cash_rejection() -> None:
    acct_id = uuid.uuid4()
    # Reject > MAX_LINE_AMOUNT
    with pytest.raises(ValidationError):
        JournalLineInput(account_id=acct_id, debit_amount=MAX_LINE_AMOUNT + Decimal("0.01"))
    # Reject both sides positive or both zero
    with pytest.raises(ValidationError):
        JournalLineInput(
            account_id=acct_id, debit_amount=Decimal("10.00"), credit_amount=Decimal("1.00")
        )
    with pytest.raises(ValidationError):
        JournalLineInput(account_id=acct_id)
    # Reject header overflow across 101 * MAX_LINE_AMOUNT > MAX_JOURNAL_TOTAL
    big_lines = [
        JournalLineInput(account_id=acct_id, debit_amount=MAX_LINE_AMOUNT) for _ in range(101)
    ]
    with pytest.raises(ValidationError, match="maximum allowed amount"):
        JournalEntryCreate(
            posting_date=date(2026, 1, 1),
            description="Overflow test",
            lines=big_lines,
        )
    # Reject source_* forgery
    with pytest.raises(ValidationError):
        JournalEntryCreate.model_validate(
            {
                "posting_date": "2026-01-01",
                "description": "Forge",
                "source_module": "sales",
                "source_id": str(uuid.uuid4()),
                "lines": [{"account_id": str(acct_id), "debit_amount": "10.00"}],
            }
        )
    # Reject cash accounting basis
    with pytest.raises(ValidationError):
        OrganizationSettingUpdate.model_validate({"accounting_basis": "cash"})


def test_unknown_inventory_cost_fails_closed() -> None:
    for status in ("incomplete", "uninitialized"):
        with pytest.raises(AppError) as exc_info:
            require_valid_inventory_cost(
                wac_status=status, wac_unit_cost=None, cost_currency=None
            )
        assert exc_info.value.status_code == 409
        assert exc_info.value.code == "incomplete_inventory_valuation"


def test_finance_3c_idempotency_scopes_and_audit_actions_fit_columns() -> None:
    fin_dir = Path(__file__).resolve().parents[1] / "app" / "modules" / "finance"
    sample_uuid = str(uuid.uuid4())
    for py_file in fin_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func_name = (
                node.func.id
                if isinstance(node.func, ast.Name)
                else node.func.attr if isinstance(node.func, ast.Attribute) else ""
            )
            if func_name == "begin_idempotency":
                for kw in node.keywords:
                    if kw.arg == "scope":
                        if isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                            assert len(kw.value.value) <= 64
                        elif isinstance(kw.value, ast.JoinedStr):
                            rendered = "".join(
                                p.value if isinstance(p, ast.Constant) else sample_uuid
                                for p in kw.value.values
                            )
                            assert len(rendered) <= 64, f"Scope too long: {rendered}"
            elif func_name == "record_audit_event":
                for kw in node.keywords:
                    if kw.arg == "action" and isinstance(kw.value, ast.Constant):
                        assert len(str(kw.value.value)) <= 100


@pytest.mark.asyncio
async def test_full_accounting_lifecycle_reports_reversal_and_retained_earnings() -> None:
    factory, engine, org, creator, poster = await _setup_org()
    try:
        async with factory() as db:
            # 1. Explicit initialization with INR + April fiscal year start (Decision #1, #3, #4)
            init = await initialize_finance(
                db,
                principal=creator,
                payload=FinanceInitializeRequest(
                    functional_currency="INR",
                    fiscal_year_start_month=4,
                    initial_fiscal_year_start_year=2026,
                ),
                idempotency_key="init-1",
            )
            assert init.settings.gl_functional_currency == "INR"
            assert init.fiscal_year_code == "FY2026-27"
            assert init.periods_created == 12
            assert init.accounts_created > 25

            # Cannot change fiscal_year_start_month after FY exists
            with pytest.raises(ConflictError):
                await update_organization_settings(
                    db,
                    tenant_id=org.id,
                    actor_user_id=creator.user_id,
                    actor_membership_id=creator.membership_id,
                    payload=OrganizationSettingUpdate(fiscal_year_start_month=1),
                )

            # Map template accounts by code
            accts = (await list_accounts(db, principal=creator, limit=100)).items
            by_code = {a.code: a for a in accts}
            cash = by_code["1110"]
            revenue = by_code["4100"]
            expense = by_code["5300"]
            retained = by_code["3200"]
            assets_grp = by_code["1000"]

            # 2. COA hierarchy: reject cross-type child & cycle
            with pytest.raises(AppError) as exc_cross:
                await create_account(
                    db,
                    principal=creator,
                    payload=AccountCreate(
                        code="9999",
                        name="Bad Cross Type",
                        account_type=AccountType.EXPENSE,
                        parent_account_id=assets_grp.id,
                    ),
                    idempotency_key="bad-acct",
                )
            assert exc_cross.value.status_code == 422

            grp_a = await create_account(
                db,
                principal=creator,
                payload=AccountCreate(
                    code="1800", name="Group A", account_type=AccountType.ASSET, is_group=True
                ),
                idempotency_key="grp-a",
            )
            grp_b = await create_account(
                db,
                principal=creator,
                payload=AccountCreate(
                    code="1810",
                    name="Group B",
                    account_type=AccountType.ASSET,
                    is_group=True,
                    parent_account_id=grp_a.id,
                ),
                idempotency_key="grp-b",
            )
            with pytest.raises(ConflictError, match="cycle"):
                await update_account(
                    db,
                    principal=creator,
                    account_id=grp_a.id,
                    payload=AccountUpdate(expected_version=1, parent_account_id=grp_b.id),
                )

            # 3. Unbalanced draft allowed (Decision #10), posting rejected (422)
            unbal = await create_journal_entry(
                db,
                principal=creator,
                payload=JournalEntryCreate(
                    posting_date=date(2026, 4, 15),
                    description="Unbalanced WIP draft",
                    lines=[JournalLineInput(account_id=cash.id, debit_amount=Decimal("500.00"))],
                ),
                idempotency_key="unbal-1",
            )
            assert unbal.is_balanced is False
            assert unbal.entry_number == "JE-2026-000001"
            with pytest.raises(AppError) as exc_post_unbal:
                await post_journal_entry(
                    db,
                    principal=poster,
                    entry_id=unbal.id,
                    payload=JournalPostRequest(expected_version=1),
                    idempotency_key="post-unbal",
                )
            assert exc_post_unbal.value.status_code == 422

            # Delete draft succeeds
            await delete_journal_entry(
                db, principal=creator, entry_id=unbal.id, expected_version=1
            )

            # 4. Create balanced Revenue entry in April 2026 (Dr Cash 1000 / Cr Revenue 1000)
            je_rev = await create_journal_entry(
                db,
                principal=creator,
                payload=JournalEntryCreate(
                    posting_date=date(2026, 4, 15),
                    description="April invoice revenue",
                    lines=[
                        JournalLineInput(account_id=cash.id, debit_amount=Decimal("1000.00")),
                        JournalLineInput(account_id=revenue.id, credit_amount=Decimal("1000.00")),
                    ],
                ),
                idempotency_key="je-rev-1",
            )
            # SoD blocks creator from posting own entry
            with pytest.raises(AppError) as exc_sod:
                await post_journal_entry(
                    db,
                    principal=creator,
                    entry_id=je_rev.id,
                    payload=JournalPostRequest(expected_version=1),
                    idempotency_key="sod-fail",
                )
            assert exc_sod.value.status_code == 403
            assert exc_sod.value.code == "segregation_of_duties_violation"

            # Second user posts cleanly
            posted_rev = await post_journal_entry(
                db,
                principal=poster,
                entry_id=je_rev.id,
                payload=JournalPostRequest(expected_version=1),
                idempotency_key="je-rev-post",
            )
            assert posted_rev.status == JournalEntryStatus.POSTED

            # Historical classification & delete locked post-posting
            with pytest.raises(AppError) as exc_lock:
                await delete_account(
                    db, principal=creator, account_id=cash.id, expected_version=1
                )
            assert exc_lock.value.status_code == 409

            # 5. Period close controls: soft-close override & hard-close draft blocker
            periods = await list_periods(db, principal=creator)
            apr_2026 = next(p for p in periods if p.code == "2026-04")
            may_2026 = next(p for p in periods if p.code == "2026-05")

            # Add draft in April -> blocks hard-close
            draft_apr = await create_journal_entry(
                db,
                principal=creator,
                payload=JournalEntryCreate(
                    posting_date=date(2026, 4, 20),
                    description="Rent expense",
                    lines=[
                        JournalLineInput(account_id=expense.id, debit_amount=Decimal("200.00")),
                        JournalLineInput(account_id=cash.id, credit_amount=Decimal("200.00")),
                    ],
                ),
                idempotency_key="je-exp-1",
            )
            with pytest.raises(AppError) as exc_hc:
                await hard_close_period(
                    db,
                    principal=creator,
                    period_id=apr_2026.id,
                    payload=VersionActionRequest(expected_version=apr_2026.version),
                    idempotency_key="hc-blocked",
                )
            assert exc_hc.value.code == "period_has_draft_journals"

            # Soft-close April, post with override reason
            apr_sc = await soft_close_period(
                db,
                principal=creator,
                period_id=apr_2026.id,
                payload=VersionActionRequest(expected_version=apr_2026.version),
                idempotency_key="sc-apr",
            )
            assert apr_sc.status == FiscalPeriodStatus.SOFT_CLOSED
            with pytest.raises(AppError) as exc_no_reason:
                await post_journal_entry(
                    db,
                    principal=poster,
                    entry_id=draft_apr.id,
                    payload=JournalPostRequest(expected_version=1),
                    idempotency_key="post-sc-noreason",
                )
            assert exc_no_reason.value.status_code == 422

            await post_journal_entry(
                db,
                principal=poster,
                entry_id=draft_apr.id,
                payload=JournalPostRequest(
                    expected_version=1,
                    closed_period_override_reason="Late April rent bill",
                ),
                idempotency_key="post-sc-ok",
            )

            # 6. Reverse April revenue entry in MAY 2026 (Correction A historical reporting test)
            rev_je = await reverse_journal_entry(
                db,
                principal=poster,
                entry_id=posted_rev.id,
                payload=JournalReverseRequest(
                    expected_version=posted_rev.version,
                    reversal_date=date(2026, 5, 10),
                    reason="Customer cancelled April order",
                ),
                idempotency_key="rev-1",
            )
            assert rev_je.reverses_entry_id == posted_rev.id
            assert rev_je.total_debit == Decimal("1000.00")

            # Double reversal rejected
            with pytest.raises(AppError) as exc_dup_rev:
                await reverse_journal_entry(
                    db,
                    principal=poster,
                    entry_id=posted_rev.id,
                    payload=JournalReverseRequest(
                        expected_version=posted_rev.version + 1,
                        reversal_date=date(2026, 5, 11),
                        reason="Second reverse",
                    ),
                    idempotency_key="rev-2",
                )
            assert exc_dup_rev.value.code == "already_reversed"

            # Reversing a reversal rejected
            with pytest.raises(AppError) as exc_rev_rev:
                await reverse_journal_entry(
                    db,
                    principal=poster,
                    entry_id=rev_je.id,
                    payload=JournalReverseRequest(
                        expected_version=rev_je.version,
                        reversal_date=date(2026, 5, 12),
                        reason="Nope",
                    ),
                    idempotency_key="rev-rev",
                )
            assert exc_rev_rev.value.code == "cannot_reverse_reversal"

            # April P&L STILL shows 1000 revenue, 200 expense, 800 net income
            pnl_apr = await generate_profit_and_loss(
                db, principal=creator, from_date=date(2026, 4, 1), to_date=date(2026, 4, 30)
            )
            assert pnl_apr.total_revenue == Decimal("1000.00")
            assert pnl_apr.total_expenses == Decimal("200.00")
            assert pnl_apr.net_income == Decimal("800.00")

            # May-only P&L shows -1000 revenue reversal
            pnl_may = await generate_profit_and_loss(
                db, principal=creator, from_date=date(2026, 5, 1), to_date=date(2026, 5, 31)
            )
            assert pnl_may.total_revenue == Decimal("-1000.00")
            assert pnl_may.net_income == Decimal("-1000.00")

            # Cumulative Trial Balance through May nets Cash = -200, Rev = 0, Exp = 200
            tb_may = await generate_trial_balance(
                db, principal=creator, from_date=date(2026, 4, 1), to_date=date(2026, 5, 31)
            )
            assert tb_may.is_balanced is True

            # General Ledger running balance pagination check
            gl_cash = await generate_general_ledger(
                db,
                principal=creator,
                account_id=cash.id,
                from_date=date(2026, 4, 1),
                to_date=date(2026, 5, 31),
                limit=2,
                offset=1,
            )
            assert gl_cash.total_rows == 3
            assert len(gl_cash.rows) == 2
            assert gl_cash.closing_balance == Decimal("-200.00")

            # 7. Multi-year retained earnings & explicit closing (Correction B)
            fy27 = await create_fiscal_year(
                db,
                principal=creator,
                payload=FiscalYearCreate(start_year=2027),
                idempotency_key="fy-2027",
            )
            assert fy27.code == "FY2027-28"
            assert len(fy27.periods) == 12

            # Post system entry in FY2026 (Decision #6 internal contract test)
            src_id = uuid.uuid4()
            sys_je = await post_system_journal_entry(
                db,
                tenant_id=org.id,
                source_module=JournalSourceModule.AR,
                source_type="sales_invoice",
                source_id=src_id,
                source_event="posted",
                posting_date=date(2026, 6, 1),
                description="System invoice test",
                lines=[
                    JournalLineInput(account_id=cash.id, debit_amount=Decimal("500.00")),
                    JournalLineInput(account_id=revenue.id, credit_amount=Decimal("500.00")),
                ],
                actor_membership_id=poster.membership_id,
                actor_user_id=poster.user_id,
            )
            assert sys_je.status == JournalEntryStatus.POSTED

            # Duplicate system posting blocked
            with pytest.raises(AppError) as exc_dup_sys:
                await post_system_journal_entry(
                    db,
                    tenant_id=org.id,
                    source_module=JournalSourceModule.AR,
                    source_type="sales_invoice",
                    source_id=src_id,
                    source_event="posted",
                    posting_date=date(2026, 6, 1),
                    description="Duplicate",
                    lines=[
                        JournalLineInput(account_id=cash.id, debit_amount=Decimal("500.00")),
                        JournalLineInput(account_id=revenue.id, credit_amount=Decimal("500.00")),
                    ],
                    actor_membership_id=poster.membership_id,
                    actor_user_id=poster.user_id,
                )
            assert exc_dup_sys.value.code == "duplicate_source_posting"

            # Before closing FY2026: FY2026 net income = 500 - 200 = 300.00
            bs_before = await generate_balance_sheet(
                db, principal=creator, as_of_date=date(2027, 4, 5)
            )
            assert bs_before.is_balanced is True
            assert bs_before.posted_equity == Decimal("0.00")
            assert bs_before.prior_years_unclosed_earnings == Decimal("300.00")
            assert bs_before.total_equity == Decimal("300.00")

            # Explicit closing JE on 2027-04-01 moves 300.00 to Retained Earnings (no double-count)
            close_draft = await create_journal_entry(
                db,
                principal=creator,
                payload=JournalEntryCreate(
                    posting_date=date(2027, 4, 1),
                    description="Close FY2026-27 to Retained Earnings",
                    lines=[
                        JournalLineInput(account_id=revenue.id, debit_amount=Decimal("500.00")),
                        JournalLineInput(account_id=expense.id, credit_amount=Decimal("200.00")),
                        JournalLineInput(account_id=retained.id, credit_amount=Decimal("300.00")),
                    ],
                ),
                idempotency_key="close-fy26",
            )
            await post_journal_entry(
                db,
                principal=poster,
                entry_id=close_draft.id,
                payload=JournalPostRequest(expected_version=1),
                idempotency_key="close-fy26-post",
            )
            bs_after = await generate_balance_sheet(
                db, principal=creator, as_of_date=date(2027, 4, 5)
            )
            assert bs_after.is_balanced is True
            assert bs_after.posted_equity == Decimal("300.00")
            # Current-year net income shifted by closing JE, total_equity remains exact 300.00!
            assert bs_after.total_equity == Decimal("300.00")
            assert bs_after.total_assets == bs_after.total_liabilities_and_equity

            # Verify hard-close & reopen of May 2026
            may_hc = await hard_close_period(
                db,
                principal=creator,
                period_id=may_2026.id,
                payload=VersionActionRequest(expected_version=may_2026.version),
                idempotency_key="hc-may",
            )
            assert may_hc.status == FiscalPeriodStatus.HARD_CLOSED
            may_re = await reopen_period(
                db,
                principal=creator,
                period_id=may_2026.id,
                payload=PeriodReopenRequest(
                    expected_version=may_hc.version, reason="Audit adjustment required"
                ),
                idempotency_key="reopen-may",
            )
            assert may_re.status == FiscalPeriodStatus.OPEN

            # Verify FY list & settings snapshot
            settings_after = await get_finance_settings(db, principal=creator)
            assert settings_after.has_fiscal_years is True
            assert settings_after.has_posted_journals is True
            assert len(await list_fiscal_years(db, principal=creator)) == 2

            # Close unused helper references cleanly
            _ = (close_fiscal_year, update_journal_entry, FinAccount)
    finally:
        await engine.dispose()
