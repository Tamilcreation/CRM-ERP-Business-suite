"""Live PostgreSQL 16 verification for `tenant_discovery` RLS isolation and Celery fan-out."""

import asyncio
import logging
import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from app.core.celery_app import celery_app
from app.core.config import Settings, get_settings
from app.core.database import (
    dispose_database_engine,
    get_session_factory,
    set_tenant_context,
)
from app.core.idempotency import (
    IdempotencyKey,
    cleanup_expired_idempotency_keys_for_tenant,
    compute_idempotency_key_hash,
    compute_request_hash,
)
from app.modules.audit.models import AuditLog
from app.modules.crm.models import CrmAccount
from app.modules.organizations.models import Organization
from app.modules.sales.models import QuotationStatus, SalesProduct, SalesQuotation
from app.modules.sales.quotations_service import expire_overdue_quotations_for_tenant
from app.workers import tasks as worker_tasks
from app.workers.tenant_discovery import (
    TenantDiscoveryError,
    discover_active_organization_ids,
    run_isolated_per_tenant_sweep,
)
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from integration.test_crm_2c_live_rls import crm_2c_live_client as crm_2c_live_client
from integration.test_crm_2c_live_rls import csrf

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LIVE_INFRA_TESTS") != "1",
    reason="RUN_LIVE_INFRA_TESTS != 1; skipping live tenant_discovery PostgreSQL tests.",
)


def _discovery_engine():
    settings = get_settings()
    pw = settings.TENANT_DISCOVERY_DB_PASSWORD.get_secret_value()
    assert pw and "replace-with" not in pw, "TENANT_DISCOVERY_DB_PASSWORD must be configured"
    url = URL.create(
        drivername="postgresql+psycopg",
        username=settings.TENANT_DISCOVERY_DB_USER,
        password=pw,
        host=settings.POSTGRES_HOST,
        port=settings.POSTGRES_PORT,
        database=settings.POSTGRES_DB,
    )
    return create_async_engine(url, poolclass=NullPool)


@pytest.mark.asyncio
async def test_tenant_discovery_role_privileges_and_strict_least_privilege(
    crm_2c_live_client: AsyncClient,
) -> None:
    """Confirm tenant_discovery attributes, pg_default_acl isolation, and column boundaries."""
    del crm_2c_live_client
    get_settings.cache_clear()
    app_engine = create_async_engine(get_settings().sqlalchemy_database_url, poolclass=NullPool)
    disc_engine = _discovery_engine()
    try:
        async with app_engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT rolcanlogin, rolsuper, rolbypassrls, rolcreatedb, "
                        "rolcreaterole, rolinherit, rolconfig "
                        "FROM pg_roles WHERE rolname = 'tenant_discovery'"
                    )
                )
            ).one()
            assert row[0] is True
            assert row[1] is False
            assert row[2] is True
            assert row[3] is False
            assert row[4] is False
            assert row[5] is False
            assert row[6] is not None and "default_transaction_read_only=on" in list(row[6])

            # Ensure no default ACL grants future tables to tenant_discovery (or SELECT to PUBLIC)
            acl_leaks = (
                await conn.execute(
                    text(
                        "SELECT defaclobjtype, defaclacl::text FROM pg_default_acl "
                        "WHERE defaclacl::text LIKE '%tenant_discovery%' "
                        "   OR (defaclobjtype = 'r' AND defaclacl::text LIKE '%=r/%')"
                    )
                )
            ).all()
            assert acl_leaks == []

        async with disc_engine.connect() as conn:
            assert (await conn.execute(text("SHOW transaction_read_only"))).scalar_one() == "on"

            # CAN read id, status, deleted_at from organizations across tenants
            rows = (
                await conn.execute(
                    text("SELECT id, status, deleted_at FROM public.organizations LIMIT 5")
                )
            ).all()
            assert isinstance(rows, list)

            # CANNOT read any other organization column or tenant business/security tables
            for forbidden_sql in (
                "SELECT name FROM public.organizations LIMIT 1",
                "SELECT slug FROM public.organizations LIMIT 1",
                "SELECT id FROM public.crm_leads LIMIT 1",
                "SELECT id FROM public.users LIMIT 1",
                "SELECT id FROM public.audit_logs LIMIT 1",
                "SELECT id FROM public.idempotency_keys LIMIT 1",
            ):
                with pytest.raises(ProgrammingError) as exc_info:
                    async with conn.begin_nested():
                        await conn.execute(text(forbidden_sql))
                assert exc_info.value.orig is not None
                assert exc_info.value.orig.__class__.__name__ == "InsufficientPrivilege"

            # CANNOT write (even if attempting to toggle transaction read-write)
            for write_sql in (
                "UPDATE public.organizations SET status = 'suspended' WHERE false",
                "SET TRANSACTION READ WRITE; "
                "UPDATE public.organizations SET status = 'suspended' WHERE false",
            ):
                with pytest.raises(DBAPIError):
                    async with conn.begin_nested():
                        await conn.execute(text(write_sql))
    finally:
        await disc_engine.dispose()
        await app_engine.dispose()
        await dispose_database_engine()


@pytest.mark.asyncio
async def test_celery_fanout_discovers_two_tenants_processes_isolates_and_fails_loudly(
    crm_2c_live_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify multi-tenant discovery, Celery fan-out, no-op reruns, isolation, and loud failures."""
    get_settings.cache_clear()
    suffix = uuid4().hex[:8]
    created_tenants: list[UUID] = []

    for idx in (1, 2):
        email = f"fanout-{idx}-{suffix}@example.com"
        reg = await crm_2c_live_client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": "Enterprise#Pass2026!",
                "full_name": f"Fanout Admin {idx}",
            },
        )
        assert reg.status_code == 201, reg.text
        login = await crm_2c_live_client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "Enterprise#Pass2026!"},
        )
        assert login.status_code == 200, login.text
        org = await crm_2c_live_client.post(
            "/api/v1/organizations",
            json={"name": f"Fanout Org {idx}", "slug": f"fanout-{idx}-{suffix}"},
            headers=csrf(crm_2c_live_client),
        )
        assert org.status_code == 201, org.text
        created_tenants.append(UUID(org.json()["id"]))

    t1, t2 = created_tenants
    factory = get_session_factory()
    now = datetime.now(UTC)
    yesterday_date = (now - timedelta(days=1)).date()
    future_date = (now + timedelta(days=10)).date()

    q_expired_ids: dict[UUID, UUID] = {}
    q_fresh_id: UUID | None = None
    expired_idem_ids: dict[UUID, UUID] = {}
    fresh_idem_id: UUID | None = None

    for tid in (t1, t2):
        async with factory.begin() as db:
            await set_tenant_context(db, tid)
            acc = CrmAccount(tenant_id=tid, name=f"Fanout Acct {tid}")
            prod = SalesProduct(
                tenant_id=tid, sku=f"FAN-{tid.hex[:6]}", name="Widget", currency="USD"
            )
            db.add_all([acc, prod])
            await db.flush()

            exp_q = SalesQuotation(
                tenant_id=tid,
                quote_number=f"QT-2026-E{tid.hex[:5]}",
                account_id=acc.id,
                status=QuotationStatus.SENT.value,
                currency="USD",
                valid_until=yesterday_date,
                sent_at=now - timedelta(days=2),
            )
            db.add(exp_q)
            if tid == t1:
                fresh_q = SalesQuotation(
                    tenant_id=tid,
                    quote_number=f"QT-2026-F{tid.hex[:5]}",
                    account_id=acc.id,
                    status=QuotationStatus.SENT.value,
                    currency="USD",
                    valid_until=future_date,
                    sent_at=now,
                )
                db.add(fresh_q)
                await db.flush()
                q_fresh_id = fresh_q.id
            await db.flush()
            q_expired_ids[tid] = exp_q.id

            actor = uuid4()
            exp_idem = IdempotencyKey(
                tenant_id=tid,
                actor_user_id=actor,
                scope="sales.orders.create",
                key_hash=compute_idempotency_key_hash(f"exp-{tid}-{uuid4()}"),
                request_hash=compute_request_hash({"t": str(tid)}),
                status="completed",
                response_status=201,
                response_body={"ok": True},
                expires_at=now - timedelta(minutes=10),
            )
            db.add(exp_idem)
            if tid == t1:
                fresh_idem = IdempotencyKey(
                    tenant_id=tid,
                    actor_user_id=actor,
                    scope="sales.orders.create",
                    key_hash=compute_idempotency_key_hash(f"fresh-{tid}-{uuid4()}"),
                    request_hash=compute_request_hash({"fresh": True}),
                    status="completed",
                    response_status=201,
                    response_body={"ok": True},
                    expires_at=now + timedelta(hours=12),
                )
                db.add(fresh_idem)
                await db.flush()
                fresh_idem_id = fresh_idem.id
            await db.flush()
            expired_idem_ids[tid] = exp_idem.id

    # 1. Reconfirm app_runtime without tenant context sees 0 organizations (fail-closed)
    async with factory() as db:
        visible = list((await db.scalars(select(Organization.id))).all())
        assert visible == []

    # 2. tenant_discovery returns BOTH newly created active tenants
    discovered = await discover_active_organization_ids()
    assert t1 in discovered and t2 in discovered

    # Dispose app engine before sync Celery tasks use asyncio.run() in eager mode
    await dispose_database_engine()

    prev_eager = celery_app.conf.task_always_eager
    prev_prop = celery_app.conf.task_eager_propagates
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = True
    try:
        # 3. Run dispatchers -> expire & clean both tenants as app_runtime
        q_dispatch_1 = await asyncio.to_thread(worker_tasks.dispatch_expire_overdue_quotations)
        assert q_dispatch_1["organizations_discovered"] >= 2
        assert q_dispatch_1["tasks_enqueued"] == q_dispatch_1["organizations_discovered"]

        idem_dispatch_1 = await asyncio.to_thread(
            worker_tasks.dispatch_cleanup_expired_idempotency_keys
        )
        assert idem_dispatch_1["organizations_discovered"] >= 2
        assert idem_dispatch_1["tasks_enqueued"] == idem_dispatch_1["organizations_discovered"]

        # Verify both tenants updated + system actor audit logs + fresh rows intact
        for tid in (t1, t2):
            async with factory() as db:
                await set_tenant_context(db, tid)
                q_row = (
                    await db.execute(
                        select(SalesQuotation).where(SalesQuotation.id == q_expired_ids[tid])
                    )
                ).scalar_one()
                assert q_row.status == QuotationStatus.EXPIRED.value

                deleted_row = (
                    await db.execute(
                        select(IdempotencyKey).where(IdempotencyKey.id == expired_idem_ids[tid])
                    )
                ).scalar_one_or_none()
                assert deleted_row is None

                q_logs = (
                    await db.execute(
                        select(AuditLog).where(
                            AuditLog.tenant_id == tid,
                            AuditLog.action == "sales.quotation.expired",
                            AuditLog.resource_id == str(q_expired_ids[tid]),
                        )
                    )
                ).scalars().all()
                assert len(q_logs) == 1
                assert q_logs[0].actor_user_id is None
                assert q_logs[0].actor_membership_id is None

                idem_logs = (
                    await db.execute(
                        select(AuditLog).where(
                            AuditLog.tenant_id == tid,
                            AuditLog.action == "system.idempotency_keys.cleaned_up",
                        )
                    )
                ).scalars().all()
                assert len(idem_logs) == 1
                assert idem_logs[0].actor_user_id is None
                assert idem_logs[0].actor_membership_id is None
                assert idem_logs[0].metadata_json["deleted_count"] == 1

        async with factory() as db:
            await set_tenant_context(db, t1)
            assert (
                await db.execute(select(SalesQuotation).where(SalesQuotation.id == q_fresh_id))
            ).scalar_one().status == QuotationStatus.SENT.value
            assert (
                await db.execute(select(IdempotencyKey).where(IdempotencyKey.id == fresh_idem_id))
            ).scalar_one_or_none() is not None

        # 4. Second run is a clean no-op with zero extra audit rows
        for tid in (t1, t2):
            async with factory.begin() as db:
                assert await expire_overdue_quotations_for_tenant(db, tenant_id=tid) == 0
            async with factory.begin() as db:
                assert await cleanup_expired_idempotency_keys_for_tenant(db, tenant_id=tid) == 0
            async with factory() as db:
                await set_tenant_context(db, tid)
                assert (
                    len(
                        (
                            await db.execute(
                                select(AuditLog).where(
                                    AuditLog.tenant_id == tid,
                                    AuditLog.action == "system.idempotency_keys.cleaned_up",
                                )
                            )
                        )
                        .scalars()
                        .all()
                    )
                    == 1
                )

        # 5. One failing tenant does not stop the other tenant (seed new rows in both t1 & t2)
        second_q_ids: dict[UUID, UUID] = {}
        second_idem_ids: dict[UUID, UUID] = {}
        for tid in (t1, t2):
            async with factory.begin() as db:
                await set_tenant_context(db, tid)
                acc_id = (
                    await db.execute(select(CrmAccount.id).where(CrmAccount.tenant_id == tid))
                ).scalar_one()
                new_q = SalesQuotation(
                    tenant_id=tid,
                    quote_number=f"QT-2026-2{tid.hex[:5]}",
                    account_id=acc_id,
                    status=QuotationStatus.SENT.value,
                    currency="USD",
                    valid_until=yesterday_date,
                    sent_at=now - timedelta(days=2),
                )
                new_idem = IdempotencyKey(
                    tenant_id=tid,
                    actor_user_id=uuid4(),
                    scope="sales.orders.confirm",
                    key_hash=compute_idempotency_key_hash(f"exp2-{tid}-{uuid4()}"),
                    request_hash=compute_request_hash({"retry": True}),
                    status="completed",
                    response_status=200,
                    response_body={"ok": True},
                    expires_at=now - timedelta(minutes=5),
                )
                db.add_all([new_q, new_idem])
                await db.flush()
                second_q_ids[tid] = new_q.id
                second_idem_ids[tid] = new_idem.id

        async def _flaky_expire(session, tenant_id: UUID) -> int:
            if tenant_id == t1:
                raise RuntimeError("Simulated failure for tenant 1")
            return await expire_overdue_quotations_for_tenant(session, tenant_id=tenant_id)

        async def _flaky_cleanup(session, tenant_id: UUID) -> int:
            if tenant_id == t1:
                raise RuntimeError("Simulated cleanup failure for tenant 1")
            return await cleanup_expired_idempotency_keys_for_tenant(session, tenant_id=tenant_id)

        q_iso = await run_isolated_per_tenant_sweep(
            tenant_ids=[t1, t2],
            session_factory=factory,
            operation=_flaky_expire,
            operation_name="sales.expire_overdue_quotations",
        )
        assert q_iso.failed_tenant_ids == (t1,)
        assert q_iso.organizations_succeeded == 1
        assert q_iso.processed_count == 1

        c_iso = await run_isolated_per_tenant_sweep(
            tenant_ids=[t1, t2],
            session_factory=factory,
            operation=_flaky_cleanup,
            operation_name="crm.cleanup_expired_idempotency_keys",
        )
        assert c_iso.failed_tenant_ids == (t1,)
        assert c_iso.organizations_succeeded == 1
        assert c_iso.processed_count == 1

        # Verify t1 stayed untouched while t2 succeeded cleanly
        async with factory() as db:
            await set_tenant_context(db, t1)
            t1_q = await db.execute(
                select(SalesQuotation).where(SalesQuotation.id == second_q_ids[t1])
            )
            assert t1_q.scalar_one().status == QuotationStatus.SENT.value
            t1_i = await db.execute(
                select(IdempotencyKey).where(IdempotencyKey.id == second_idem_ids[t1])
            )
            assert t1_i.scalar_one_or_none() is not None

        async with factory() as db:
            await set_tenant_context(db, t2)
            t2_q = await db.execute(
                select(SalesQuotation).where(SalesQuotation.id == second_q_ids[t2])
            )
            assert t2_q.scalar_one().status == QuotationStatus.EXPIRED.value
            t2_i = await db.execute(
                select(IdempotencyKey).where(IdempotencyKey.id == second_idem_ids[t2])
            )
            assert t2_i.scalar_one_or_none() is None

        # 6. Missing or invalid creds fail loudly (never "0 processed") without secrets
        caplog.clear()
        caplog.set_level(logging.ERROR)
        bad_secret = "SecretDiscoveryFailureCheck!99"
        base_settings = get_settings()
        bad_settings = Settings(
            APP_ENV="test",
            DEBUG=False,
            POSTGRES_HOST=base_settings.POSTGRES_HOST,
            POSTGRES_PORT=base_settings.POSTGRES_PORT,
            POSTGRES_DB=base_settings.POSTGRES_DB,
            TENANT_DISCOVERY_DB_USER="tenant_discovery",
            TENANT_DISCOVERY_DB_PASSWORD=SecretStr(bad_secret),
        )
        with pytest.raises(TenantDiscoveryError):
            await discover_active_organization_ids(settings=bad_settings)
        assert bad_secret not in caplog.text

        monkeypatch.setenv("TENANT_DISCOVERY_DB_PASSWORD", "")
        get_settings.cache_clear()
        with pytest.raises(TenantDiscoveryError):
            await asyncio.to_thread(worker_tasks.dispatch_expire_overdue_quotations)
        with pytest.raises(TenantDiscoveryError):
            await asyncio.to_thread(worker_tasks.dispatch_cleanup_expired_idempotency_keys)
        assert any(rec.levelno >= logging.ERROR for rec in caplog.records)
    finally:
        celery_app.conf.task_always_eager = prev_eager
        celery_app.conf.task_eager_propagates = prev_prop
        monkeypatch.undo()
        get_settings.cache_clear()
        await dispose_database_engine()
