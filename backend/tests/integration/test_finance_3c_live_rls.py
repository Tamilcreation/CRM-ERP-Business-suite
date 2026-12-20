"""Live PostgreSQL acceptance tests for Phase 3C Finance GL RLS, triggers, and concurrency.

Executed only when RUN_LIVE_INFRA_TESTS=1 against an isolated PostgreSQL instance
initialized with database/schemas/001_init_roles.sh and Alembic head 20261216_0017.
All runtime queries connect strictly as `app_runtime` (NOBYPASSRLS).
"""

import asyncio
import os
import subprocess
import sys
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from app.core.config import get_settings
from app.core.database import set_tenant_context
from app.core.exceptions import AppError, ConflictError
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.finance.coa_service import initialize_finance, list_accounts
from app.modules.finance.journals_service import create_journal_entry
from app.modules.finance.models import JournalSourceModule
from app.modules.finance.periods_service import hard_close_period, list_periods
from app.modules.finance.posting_service import (
    post_journal_entry,
    post_system_journal_entry,
    reverse_journal_entry,
)
from app.modules.finance.schemas import (
    FinanceInitializeRequest,
    JournalEntryCreate,
    JournalLineInput,
    JournalPostRequest,
    JournalReverseRequest,
    VersionActionRequest,
)
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.rbac.catalog import FINANCE_3C_PERMISSION_CODES
from app.modules.users.models import OrganizationMembership, User
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_LIVE_INFRA_TESTS") != "1",
        reason="RUN_LIVE_INFRA_TESTS != 1; skipping live PostgreSQL Finance 3C tests.",
    ),
]


async def _seed_live_tenant(
    factory: async_sessionmaker[AsyncSession],
    *,
    currency: str,
    start_month: int = 1,
) -> tuple[Organization, TenantPrincipalContext, TenantPrincipalContext, dict[str, uuid.UUID]]:
    async with factory.begin() as db:
        org_id = uuid.uuid4()
        u1_id = uuid.uuid4()
        u2_id = uuid.uuid4()
        await set_tenant_context(db, org_id)
        u1 = User(id=u1_id, email=f"c-{uuid.uuid4().hex[:8]}@fin.test", password_hash="$stub")
        u2 = User(id=u2_id, email=f"p-{uuid.uuid4().hex[:8]}@fin.test", password_hash="$stub")
        org = Organization(
            id=org_id, name=f"Live Fin {currency}", slug=f"lf-{uuid.uuid4().hex[:8]}"
        )
        db.add_all([u1, u2, org])
        await db.flush()
        db.add(OrganizationSetting(tenant_id=org.id, default_currency=currency))
        m1 = OrganizationMembership(tenant_id=org.id, user_id=u1.id, status="active")
        m2 = OrganizationMembership(tenant_id=org.id, user_id=u2.id, status="active")
        db.add_all([m1, m2])
        await db.flush()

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
        await initialize_finance(
            db,
            principal=p1,
            payload=FinanceInitializeRequest(
                functional_currency=currency,
                fiscal_year_start_month=start_month,
                initial_fiscal_year_start_year=2026,
            ),
            idempotency_key=f"init-{org.id}",
        )
        accts = (await list_accounts(db, principal=p1, limit=100)).items
        by_code = {a.code: a.id for a in accts}
    return org, p1, p2, by_code


async def test_finance_3c_force_rls_triggers_concurrency_and_safe_downgrade() -> None:
    """Verify FORCE RLS, direct SQL immutability/deferred balance triggers, races, and downgrade."""
    get_settings.cache_clear()
    settings = get_settings()
    engine = create_async_engine(settings.sqlalchemy_database_url, pool_size=6, max_overflow=4)
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    try:
        # 1. Fail-closed FORCE RLS with no tenant context
        async with engine.connect() as conn:
            for query in (
                "SELECT COUNT(*) FROM fin_number_sequences",
                "SELECT COUNT(*) FROM fin_accounts",
                "SELECT COUNT(*) FROM fin_fiscal_years",
                "SELECT COUNT(*) FROM fin_fiscal_periods",
                "SELECT COUNT(*) FROM fin_journal_entries",
                "SELECT COUNT(*) FROM fin_journal_lines",
            ):
                cnt = (await conn.execute(text(query))).scalar_one()
                assert cnt == 0, f"Expected 0 rows under FORCE RLS without context: {query}"

        org_a, a_creator, a_poster, a_accts = await _seed_live_tenant(
            factory, currency="USD", start_month=1
        )
        org_b, b_creator, b_poster, b_accts = await _seed_live_tenant(
            factory, currency="INR", start_month=4
        )

        # 2. Cross-tenant isolation check
        async with factory() as db:
            await set_tenant_context(db, org_b.id)
            b_items = (await list_accounts(db, principal=b_creator, limit=100)).items
            assert all(a.id not in set(a_accts.values()) for a in b_items)
            assert all(a.currency in (None, "INR") for a in b_items)

        # 3. Direct SQL cross-tenant composite FK violation
        with pytest.raises(IntegrityError):
            async with factory.begin() as db:
                await set_tenant_context(db, org_a.id)
                await db.execute(
                    text(
                        "INSERT INTO fin_accounts "
                        "(id, tenant_id, parent_account_id, code, name, account_type, "
                        "normal_balance, is_contra, is_group, is_system, is_active, version) "
                        "VALUES (:id, :tid, :parent, '9888', 'XTenant', 'asset', "
                        "'debit', false, false, false, true, 1)"
                    ),
                    {"id": uuid.uuid4(), "tid": org_a.id, "parent": b_accts["1000"]},
                )

        # 4. Concurrent double-post race -> exactly [200, 409]
        async with factory.begin() as db:
            await set_tenant_context(db, org_a.id)
            je = await create_journal_entry(
                db,
                principal=a_creator,
                payload=JournalEntryCreate(
                    posting_date=date(2026, 2, 10),
                    description="Live race test",
                    lines=[
                        JournalLineInput(
                            account_id=a_accts["1110"], debit_amount=Decimal("250.00")
                        ),
                        JournalLineInput(
                            account_id=a_accts["4100"], credit_amount=Decimal("250.00")
                        ),
                    ],
                ),
                idempotency_key=f"race-create-{uuid.uuid4()}",
            )

        async def _try_post(key: str) -> str:
            async with factory.begin() as db:
                await set_tenant_context(db, org_a.id)
                try:
                    await post_journal_entry(
                        db,
                        principal=a_poster,
                        entry_id=je.id,
                        payload=JournalPostRequest(expected_version=1),
                        idempotency_key=key,
                    )
                    return "ok"
                except (AppError, ConflictError):
                    return "conflict"

        post_results = await asyncio.gather(_try_post("p-race-1"), _try_post("p-race-2"))
        assert sorted(post_results) == ["conflict", "ok"]

        # 5. Direct SQL immutability triggers block UPDATE/DELETE on posted entry & lines
        with pytest.raises(DBAPIError, match="immutable"):
            async with factory.begin() as db:
                await set_tenant_context(db, org_a.id)
                await db.execute(
                    text("UPDATE fin_journal_entries SET description = 'HACKED' WHERE id = :id"),
                    {"id": je.id},
                )

        with pytest.raises(DBAPIError, match="cannot be modified"):
            async with factory.begin() as db:
                await set_tenant_context(db, org_a.id)
                await db.execute(
                    text("DELETE FROM fin_journal_lines WHERE journal_entry_id = :id"),
                    {"id": je.id},
                )

        with pytest.raises(DBAPIError, match="cannot be modified"):
            async with factory.begin() as db:
                await set_tenant_context(db, org_a.id)
                await db.execute(
                    text(
                        "INSERT INTO fin_journal_lines "
                        "(id, tenant_id, journal_entry_id, line_number, account_id, "
                        "currency, debit_amount, credit_amount) "
                        "VALUES (:id, :tid, :eid, 99, :aid, 'USD', 1.00, 0.00)"
                    ),
                    {
                        "id": uuid.uuid4(),
                        "tid": org_a.id,
                        "eid": je.id,
                        "aid": a_accts["1110"],
                    },
                )

        # 6. Direct SQL deferred balance trigger rejects unbalanced posted entry on COMMIT
        with pytest.raises(DBAPIError, match="at least 2 lines|unbalanced"):
            async with factory.begin() as db:
                await set_tenant_context(db, org_a.id)
                bad_je_id = uuid.uuid4()
                periods = await list_periods(db, principal=a_creator)
                feb_id = next(p.id for p in periods if p.code == "2026-02")
                await db.execute(
                    text(
                        "INSERT INTO fin_journal_entries "
                        "(id, tenant_id, entry_number, fiscal_period_id, posting_date, status, "
                        "currency, total_debit, total_credit, description, source_module, "
                        "creator_membership_id, posted_at, posted_by_membership_id, version) "
                        "VALUES (:id, :tid, 'JE-BAD-1', :pid, '2026-02-11', 'posted', "
                        "'USD', 10.00, 10.00, 'Bad raw SQL', 'manual', :cm, now(), :pm, 1)"
                    ),
                    {
                        "id": bad_je_id,
                        "tid": org_a.id,
                        "pid": feb_id,
                        "cm": a_creator.membership_id,
                        "pm": a_poster.membership_id,
                    },
                )

        # 7. Concurrent double-reverse race -> exactly [ok, conflict]
        async def _try_reverse(key: str) -> str:
            async with factory.begin() as db:
                await set_tenant_context(db, org_a.id)
                try:
                    await reverse_journal_entry(
                        db,
                        principal=a_poster,
                        entry_id=je.id,
                        payload=JournalReverseRequest(
                            expected_version=2,
                            reversal_date=date(2026, 3, 5),
                            reason="Concurrent reversal test",
                        ),
                        idempotency_key=key,
                    )
                    return "ok"
                except (AppError, ConflictError):
                    return "conflict"

        rev_results = await asyncio.gather(_try_reverse("r-race-1"), _try_reverse("r-race-2"))
        assert sorted(rev_results) == ["conflict", "ok"]

        # 8. Concurrent post vs hard-close race on April 2026
        async with factory.begin() as db:
            await set_tenant_context(db, org_a.id)
            periods = await list_periods(db, principal=a_creator)
            apr = next(p for p in periods if p.code == "2026-04")
            apr_je = await create_journal_entry(
                db,
                principal=a_creator,
                payload=JournalEntryCreate(
                    posting_date=date(2026, 4, 10),
                    description="Period close race",
                    lines=[
                        JournalLineInput(
                            account_id=a_accts["1110"], debit_amount=Decimal("50.00")
                        ),
                        JournalLineInput(
                            account_id=a_accts["4100"], credit_amount=Decimal("50.00")
                        ),
                    ],
                ),
                idempotency_key=f"apr-race-{uuid.uuid4()}",
            )

        async def _close_apr() -> str:
            async with factory.begin() as db:
                await set_tenant_context(db, org_a.id)
                try:
                    await hard_close_period(
                        db,
                        principal=a_creator,
                        period_id=apr.id,
                        payload=VersionActionRequest(expected_version=apr.version),
                        idempotency_key="hc-race-apr",
                    )
                    return "closed"
                except (AppError, ConflictError):
                    return "blocked"

        async def _post_apr() -> str:
            async with factory.begin() as db:
                await set_tenant_context(db, org_a.id)
                try:
                    await post_journal_entry(
                        db,
                        principal=a_poster,
                        entry_id=apr_je.id,
                        payload=JournalPostRequest(expected_version=1),
                        idempotency_key="post-race-apr",
                    )
                    return "posted"
                except (AppError, ConflictError):
                    return "blocked"

        close_res, post_res = await asyncio.gather(_close_apr(), _post_apr())
        assert not (close_res == "closed" and post_res == "blocked")
        async with factory() as db:
            await set_tenant_context(db, org_a.id)
            apr_final = next(
                p for p in await list_periods(db, principal=a_creator) if p.code == "2026-04"
            )
            je_final_status = await db.scalar(
                text("SELECT status FROM fin_journal_entries WHERE id = :id"),
                {"id": apr_je.id},
            )
            if apr_final.status.value == "hard_closed":
                assert je_final_status == "posted"

        # 9. System posting duplicate guard on live PostgreSQL
        src_id = uuid.uuid4()
        async with factory.begin() as db:
            await set_tenant_context(db, org_b.id)
            await post_system_journal_entry(
                db,
                tenant_id=org_b.id,
                source_module=JournalSourceModule.AR,
                source_type="sales_invoice",
                source_id=src_id,
                source_event="posted",
                posting_date=date(2026, 4, 15),
                description="Live INR system JE",
                lines=[
                    JournalLineInput(account_id=b_accts["1110"], debit_amount=Decimal("1000.00")),
                    JournalLineInput(account_id=b_accts["4100"], credit_amount=Decimal("1000.00")),
                ],
                actor_membership_id=b_poster.membership_id,
                actor_user_id=b_poster.user_id,
            )
        with pytest.raises(AppError) as exc_dup:
            async with factory.begin() as db:
                await set_tenant_context(db, org_b.id)
                await post_system_journal_entry(
                    db,
                    tenant_id=org_b.id,
                    source_module=JournalSourceModule.AR,
                    source_type="sales_invoice",
                    source_id=src_id,
                    source_event="posted",
                    posting_date=date(2026, 4, 15),
                    description="Dup",
                    lines=[
                        JournalLineInput(
                            account_id=b_accts["1110"], debit_amount=Decimal("1000.00")
                        ),
                        JournalLineInput(
                            account_id=b_accts["4100"], credit_amount=Decimal("1000.00")
                        ),
                    ],
                    actor_membership_id=b_poster.membership_id,
                    actor_user_id=b_poster.user_id,
                )
        assert exc_dup.value.code == "duplicate_source_posting"

        # 10. Global fail-closed downgrade guard aborts atomically on populated DB (Correction H)
        proc = await asyncio.to_thread(_run_populated_downgrade_attempt)
        assert proc.returncode != 0, "Downgrade MUST abort on populated Finance GL tables!"
        assert "CheckViolation" in proc.stderr or "check constraint" in proc.stderr.lower()
    finally:
        await engine.dispose()


def _run_populated_downgrade_attempt() -> subprocess.CompletedProcess[str]:
    backend_dir = Path(__file__).resolve().parents[2]
    return subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "20261215_0016"],
        cwd=backend_dir,
        capture_output=True,
        text=True,
        check=False,
    )
