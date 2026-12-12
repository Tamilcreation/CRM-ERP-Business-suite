"""Sub-Phase 2C CRM tests using the PostgreSQL app_runtime role."""

import asyncio
import os
from collections.abc import AsyncIterator
from contextvars import ContextVar
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from app.core.config import get_settings
from app.core.database import dispose_database_engine, get_session_factory, set_tenant_context
from app.core.redis import close_redis_client
from app.main import create_app
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Select, text
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LIVE_INFRA_TESTS") != "1",
    reason="RUN_LIVE_INFRA_TESTS != 1; skipping live 2C PostgreSQL/RLS tests.",
)


@pytest_asyncio.fixture
async def crm_2c_live_client() -> AsyncIterator[AsyncClient]:
    await dispose_database_engine()
    await close_redis_client()
    get_settings.cache_clear()
    app = create_app()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app, client=(f"2001:db8::{uuid4().hex[:4]}", 12345)),
            base_url="http://testserver",
        ) as client:
            yield client
    finally:
        await close_redis_client()
        await dispose_database_engine()


async def test_bulk_reassignment_checks_each_requested_record_live(
    crm_2c_live_client, check_bulk_crm_visibility
) -> None:
    await check_bulk_crm_visibility(crm_2c_live_client, get_session_factory(), live=True)


async def test_crm_create_rechecks_parent_visibility_on_replay_live(
    crm_2c_live_client, check_crm_2c_replay_visibility
) -> None:
    await check_crm_2c_replay_visibility(crm_2c_live_client)

def csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies["bs_csrf_token"]}


@pytest_asyncio.fixture
async def crm_2c_live_admin(crm_2c_live_client: AsyncClient) -> tuple[AsyncClient, UUID]:
    client = crm_2c_live_client
    suffix = uuid4().hex[:12]
    credentials = {"email": f"crm-2c-{suffix}@example.com", "password": "Enterprise#Pass2026!"}
    registered = await client.post(
        "/api/v1/auth/register", json={**credentials, "full_name": "CRM 2C Test Admin"}
    )
    assert registered.status_code == 201, registered.text
    logged_in = await client.post("/api/v1/auth/login", json=credentials)
    assert logged_in.status_code == 200, logged_in.text
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "CRM 2C Integration Tests", "slug": f"crm-2c-{suffix}"},
        headers=csrf(client),
    )
    assert org.status_code == 201, org.text
    return client, UUID(org.json()["id"])


async def test_task_patch_locks_parent_before_deal_delete(
    crm_2c_live_admin: tuple[AsyncClient, UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, tenant_id = crm_2c_live_admin
    base = "/api/v1/crm"
    deal = await client.post(f"{base}/deals", json={"title": "Lock order"}, headers=csrf(client))
    assert deal.status_code == 201, deal.text
    deal_id = deal.json()["id"]
    task = await client.post(
        f"{base}/tasks",
        json={"title": "Related task", "entity_type": "deal", "entity_id": deal_id},
        headers=csrf(client),
    )
    assert task.status_code == 201, task.text
    task_id = task.json()["id"]

    operation: ContextVar[str] = ContextVar("operation", default="")
    patch_locked = asyncio.Event()
    delete_attempted = asyncio.Event()
    resume_patch = asyncio.Event()
    first_patch_lock = ""
    delete_pid = None
    execute = AsyncSession.execute

    async def observe_lock(session, statement, *args, **kwargs):
        nonlocal first_patch_lock, delete_pid
        if isinstance(statement, Select) and statement._for_update_arg is not None:
            if operation.get() == "delete" and not delete_attempted.is_set():
                connection = await session.connection()
                delete_pid = await connection.scalar(text("SELECT pg_backend_pid()"))
                delete_attempted.set()
            elif operation.get() == "patch" and not patch_locked.is_set():
                result = await execute(session, statement, *args, **kwargs)
                first_patch_lock = str(statement.compile(dialect=session.get_bind().dialect))
                patch_locked.set()
                await resume_patch.wait()
                return result
        return await execute(session, statement, *args, **kwargs)

    monkeypatch.setattr(AsyncSession, "execute", observe_lock)

    async def patch_task():
        operation.set("patch")
        return await client.patch(
            f"{base}/tasks/{task_id}",
            json={"title": "Patched before delete", "expected_version": 1},
            headers=csrf(client),
        )

    async def delete_deal():
        operation.set("delete")
        return await client.delete(f"{base}/deals/{deal_id}", headers=csrf(client))

    async with asyncio.timeout(20), asyncio.TaskGroup() as group:
        patched = group.create_task(patch_task())
        try:
            await patch_locked.wait()
            assert "FROM crm_deals" in first_patch_lock
            assert first_patch_lock.rstrip().endswith("FOR SHARE")
            deleted = group.create_task(delete_deal())
            await delete_attempted.wait()
            async with get_session_factory()() as session:
                assert await session.scalar(text("SELECT current_user")) == "app_runtime"
                for _ in range(100):
                    if await session.scalar(
                        text("SELECT cardinality(pg_blocking_pids(:pid)) > 0"), {"pid": delete_pid}
                    ):
                        break
                    await asyncio.sleep(0.03)
                else:
                    pytest.fail("Deal deletion did not wait for the task PATCH's parent lock.")
        finally:
            resume_patch.set()

    assert patched.result().status_code == 200, patched.result().text
    assert deleted.result().status_code == 204, deleted.result().text
    async with get_session_factory()() as session:
        await set_tenant_context(session, tenant_id)
        updated = (
            await session.execute(
                text("SELECT title, status, version FROM crm_tasks WHERE id = :task_id"),
                {"task_id": UUID(task_id)},
            )
        ).one()
    assert updated == ("Patched before delete", "cancelled", 3)


async def test_task_create_distinguishes_omitted_and_null_assignee_live(
    crm_2c_live_admin, check_crm_2c_task_fingerprint
) -> None:
    client, tenant_id = crm_2c_live_admin
    await check_crm_2c_task_fingerprint(client, get_session_factory(), tenant_id)
