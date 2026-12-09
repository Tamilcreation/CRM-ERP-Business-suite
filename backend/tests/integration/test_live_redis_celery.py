"""Live Redis and Celery worker execution integration tests."""

import os
import uuid

import pytest
from app.core.celery_app import celery_app
from app.core.config import get_settings
from app.core.redis import (
    check_redis_connectivity,
    close_redis_client,
    get_redis_client,
    tenant_cache_key,
)
from app.workers.tasks import ping_worker

pytestmark = [
    pytest.mark.skipif(
        os.getenv("RUN_LIVE_INFRA_TESTS") != "1",
        reason="RUN_LIVE_INFRA_TESTS != 1; skipping live Redis and Celery worker tests.",
    ),
]


@pytest.mark.asyncio
async def test_live_redis_ping_and_tenant_key_cleanup() -> None:
    """Verify live Redis PING and tenant-scoped key round-trip with cleanup."""
    get_settings.cache_clear()
    key = tenant_cache_key(uuid.uuid4(), "phase0", "smoke")
    try:
        ok, detail = await check_redis_connectivity()
        assert ok is True, f"Redis PING failed: {detail}"

        client = get_redis_client()
        try:
            await client.set(key, "ok", ex=30)
            assert await client.get(key) == "ok"
        finally:
            await client.delete(key)
    finally:
        await close_redis_client()


def test_live_celery_worker_ping_execution() -> None:
    """Verify Celery broker connectivity, task registration, and live worker execution."""
    get_settings.cache_clear()
    assert "business_suite.system.ping" in celery_app.tasks

    inspector = celery_app.control.inspect(timeout=5.0)
    ping_responses = inspector.ping()
    assert ping_responses, "No live Celery worker responded to control.inspect().ping()"

    registered = inspector.registered() or {}
    registered_tasks = {
        task_name
        for worker_tasks in registered.values()
        for task_name in worker_tasks
    }
    assert "business_suite.system.ping" in registered_tasks

    async_result = ping_worker.delay()
    try:
        output = async_result.get(timeout=15)
        assert output == {"status": "ok", "worker": "business_suite"}
    finally:
        async_result.forget()
