"""Celery background tasks, multi-tenant discovery dispatchers, and worker health probe."""

import asyncio
import logging
from typing import Any
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from app.core.celery_app import celery_app
from app.core.database import dispose_database_engine, get_session_factory
from app.core.idempotency import cleanup_expired_idempotency_keys_for_tenant
from app.core.windows_loop import configure_windows_event_loop
from app.modules.sales.quotations_service import expire_overdue_quotations_for_tenant
from app.workers.tenant_discovery import TenantDiscoveryError, discover_active_organization_ids

logger = logging.getLogger(__name__)


# Celery 5.4 does not ship PEP 561 type stubs, making celery_app.task untyped under mypy --strict.
@celery_app.task(name="business_suite.system.ping")  # type: ignore[untyped-decorator]
def ping_worker() -> dict[str, str]:
    """Verify Celery worker responsiveness and Redis broker connectivity."""
    return {"status": "ok", "worker": "business_suite"}


async def _run_cleanup_for_tenant(tenant_id: UUID) -> int:
    try:
        async with get_session_factory()() as session:
            async with session.begin():
                return await cleanup_expired_idempotency_keys_for_tenant(
                    session,
                    tenant_id=tenant_id,
                )
    finally:
        await dispose_database_engine()


async def _run_expire_quotations_for_tenant(tenant_id: UUID) -> int:
    try:
        async with get_session_factory()() as session:
            async with session.begin():
                return await expire_overdue_quotations_for_tenant(session, tenant_id=tenant_id)
    finally:
        await dispose_database_engine()


async def _discover_tenants_with_loop() -> list[UUID]:
    return await discover_active_organization_ids()


def _fan_out_per_tenant(*, task: Any, task_name: str) -> dict[str, Any]:
    configure_windows_event_loop()
    tenant_ids = asyncio.run(_discover_tenants_with_loop())
    enqueued = 0
    failed_tenants: list[str] = []
    for tid in tenant_ids:
        tid_str = str(tid)
        try:
            task.delay(tid_str)
            enqueued += 1
        except Exception as exc:
            logger.error(
                "Task %s failed dispatching tenant %s: %s",
                task_name,
                tid_str,
                exc.__class__.__name__,
            )
            failed_tenants.append(tid_str)
    if failed_tenants:
        raise TenantDiscoveryError(
            f"{task_name} failed for {len(failed_tenants)} of {len(tenant_ids)} tenant(s): "
            f"{', '.join(failed_tenants)}"
        )
    return {
        "organizations_discovered": len(tenant_ids),
        "tasks_enqueued": enqueued,
    }


@celery_app.task(  # type: ignore[untyped-decorator]
    name="crm.cleanup_expired_idempotency_keys_for_tenant",
    bind=True,
    autoretry_for=(SQLAlchemyError, OSError),
    retry_backoff=True,
    max_retries=3,
)
def cleanup_expired_idempotency_keys_for_tenant_task(
    self: Any, tenant_id: str
) -> dict[str, Any]:
    """Delete expired idempotency keys for one tenant as app_runtime under FORCE RLS."""
    del self
    configure_windows_event_loop()
    deleted = asyncio.run(_run_cleanup_for_tenant(UUID(tenant_id)))
    return {"tenant_id": tenant_id, "deleted": deleted}


@celery_app.task(  # type: ignore[untyped-decorator]
    name="crm.dispatch_cleanup_expired_idempotency_keys",
)
def dispatch_cleanup_expired_idempotency_keys() -> dict[str, Any]:
    """Discover active tenants read-only and enqueue per-tenant idempotency cleanup tasks."""
    return _fan_out_per_tenant(
        task=cleanup_expired_idempotency_keys_for_tenant_task,
        task_name="crm.cleanup_expired_idempotency_keys_for_tenant",
    )


@celery_app.task(  # type: ignore[untyped-decorator]
    name="sales.expire_overdue_quotations_for_tenant",
    bind=True,
    autoretry_for=(SQLAlchemyError, OSError),
    retry_backoff=True,
    max_retries=3,
)
def expire_overdue_quotations_for_tenant_task(
    self: Any, tenant_id: str
) -> dict[str, Any]:
    """Expire overdue sent quotations for one tenant as app_runtime under FORCE RLS."""
    del self
    configure_windows_event_loop()
    expired = asyncio.run(_run_expire_quotations_for_tenant(UUID(tenant_id)))
    return {"tenant_id": tenant_id, "expired": expired}


@celery_app.task(  # type: ignore[untyped-decorator]
    name="sales.dispatch_expire_overdue_quotations",
)
def dispatch_expire_overdue_quotations() -> dict[str, Any]:
    """Discover active tenants read-only and enqueue per-tenant quotation expiry tasks."""
    return _fan_out_per_tenant(
        task=expire_overdue_quotations_for_tenant_task,
        task_name="sales.expire_overdue_quotations_for_tenant",
    )
