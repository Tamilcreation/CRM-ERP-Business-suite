"""Baseline Celery background tasks and worker health verification."""

import asyncio
from uuid import UUID

from app.core.celery_app import celery_app
from app.core.database import get_session_factory
from app.core.idempotency import cleanup_expired_idempotency_keys_for_tenant
from app.core.windows_loop import configure_windows_event_loop


# Celery 5.4 does not ship PEP 561 type stubs, making celery_app.task untyped under mypy --strict.
@celery_app.task(name="business_suite.system.ping")  # type: ignore[untyped-decorator]
def ping_worker() -> dict[str, str]:
    """Verify Celery worker responsiveness and Redis broker connectivity."""
    return {"status": "ok", "worker": "business_suite"}


async def _run_cleanup_for_tenant(tenant_id: UUID) -> int:
    async with get_session_factory()() as session:
        async with session.begin():
            return await cleanup_expired_idempotency_keys_for_tenant(
                session,
                tenant_id=tenant_id,
            )


@celery_app.task(  # type: ignore[untyped-decorator]
    name="business_suite.crm.cleanup_expired_idempotency_keys"
)
def cleanup_expired_idempotency_keys(tenant_id: str | None = None) -> dict[str, int]:
    """Delete expired idempotency_keys rows for a tenant under FORCE RLS."""
    if not tenant_id:
        return {"deleted": 0}
    configure_windows_event_loop()
    deleted = asyncio.run(_run_cleanup_for_tenant(UUID(tenant_id)))
    return {"deleted": deleted}
