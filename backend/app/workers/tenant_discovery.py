"""Read-only multi-tenant discovery and per-tenant Celery sweep helpers.

SECURITY BOUNDARY:
- Connects ONLY via the dedicated `tenant_discovery` PostgreSQL role
  (`LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT BYPASSRLS`,
  `default_transaction_read_only = on`, granted `SELECT (id, status, deleted_at)`
  on `public.organizations` ONLY).
- This module MUST NEVER be imported by the FastAPI application.
"""

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings, get_settings
from app.core.database import _sanitize_db_error_detail, set_tenant_context
from app.modules.organizations.models import Organization, OrganizationStatus

logger = logging.getLogger(__name__)


class TenantDiscoveryError(RuntimeError):
    """Raised loudly whenever tenant discovery cannot securely enumerate active tenants."""


@dataclass(frozen=True, slots=True)
class TenantSweepResult:
    """Structured outcome across isolated per-tenant background sweeps."""

    organizations_discovered: int
    organizations_succeeded: int
    failed_tenant_ids: tuple[UUID, ...]
    processed_count: int


def _validated_discovery_url(settings: Settings) -> URL:
    username = settings.TENANT_DISCOVERY_DB_USER.strip()
    password = settings.TENANT_DISCOVERY_DB_PASSWORD.get_secret_value()
    if not username or not password or "replace-with" in password:
        logger.error(
            "Tenant discovery failed: %s credentials are missing or unconfigured.",
            username or "tenant_discovery",
        )
        raise TenantDiscoveryError(
            "Tenant discovery credentials are not configured (set TENANT_DISCOVERY_DB_PASSWORD)."
        )
    return URL.create(
        drivername="postgresql+psycopg",
        username=username,
        password=password,
        host=settings.POSTGRES_HOST,
        port=settings.POSTGRES_PORT,
        database=settings.POSTGRES_DB,
    )


async def discover_active_organization_ids(*, settings: Settings | None = None) -> list[UUID]:
    """Enumerate active non-deleted organization IDs using the read-only discovery role."""
    resolved_settings = settings or get_settings()
    url = _validated_discovery_url(resolved_settings)
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            async with conn.begin():
                read_only = await conn.scalar(text("SHOW transaction_read_only"))
                if str(read_only).lower() != "on":
                    logger.error(
                        "Tenant discovery refused non-read-only session for role %s.",
                        resolved_settings.TENANT_DISCOVERY_DB_USER,
                    )
                    raise TenantDiscoveryError(
                        "tenant_discovery role must execute with transaction_read_only = on."
                    )
                stmt = (
                    select(Organization.id)
                    .where(
                        Organization.status == OrganizationStatus.ACTIVE.value,
                        Organization.deleted_at.is_(None),
                    )
                    .order_by(Organization.id.asc())
                )
                return list((await conn.scalars(stmt)).all())
    except TenantDiscoveryError:
        raise
    except Exception as exc:
        sanitized = _sanitize_db_error_detail(exc)
        logger.error("Tenant discovery query failed: %s", sanitized)
        raise TenantDiscoveryError(f"Tenant discovery failed ({sanitized}).") from exc
    finally:
        await engine.dispose()


async def run_isolated_per_tenant_sweep(
    *,
    tenant_ids: Sequence[UUID],
    session_factory: async_sessionmaker[AsyncSession],
    operation: Callable[[AsyncSession, UUID], Awaitable[int]],
    operation_name: str,
) -> TenantSweepResult:
    """Run one transaction per tenant as `app_runtime`, isolating failures per tenant."""
    succeeded = 0
    processed_total = 0
    failed: list[UUID] = []
    for tid in tenant_ids:
        try:
            async with session_factory() as session:
                async with session.begin():
                    await set_tenant_context(session, tid)
                    processed_total += int(await operation(session, tid))
            succeeded += 1
        except Exception as exc:
            sanitized = _sanitize_db_error_detail(exc)
            logger.error(
                "Tenant sweep %s failed for tenant %s: %s",
                operation_name,
                tid,
                sanitized,
            )
            failed.append(tid)
    return TenantSweepResult(
        organizations_discovered=len(tenant_ids),
        organizations_succeeded=succeeded,
        failed_tenant_ids=tuple(failed),
        processed_count=processed_total,
    )
