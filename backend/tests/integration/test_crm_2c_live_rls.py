"""Sub-Phase 2C CRM tests using the PostgreSQL app_runtime role."""

import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from app.core.config import get_settings
from app.core.database import dispose_database_engine, get_session_factory
from app.core.redis import close_redis_client
from app.main import create_app
from httpx import ASGITransport, AsyncClient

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
            transport=ASGITransport(app=app), base_url="http://testserver"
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
