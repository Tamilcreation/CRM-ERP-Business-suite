"""Idempotent backfill script for Sub-Phase 2B RBAC permissions and default CRM pipeline.

Usage:
    python -m app.scripts.backfill_crm_2b --tenant-id <ORG_UUID>
    python -m app.scripts.backfill_crm_2b --all-orgs

For --all-orgs, use the database bootstrap credentials (POSTGRES_USER and
POSTGRES_PASSWORD) for read-only tenant discovery on the migration database.
The discovery role must be able to see every tenant despite FORCE RLS.
Writes use the migration connection with transaction-local tenant context.
Use --tenant-id if bootstrap credentials are unavailable.
"""

import argparse
import asyncio
import uuid
from uuid import UUID

from pydantic import SecretStr
from pydantic_settings import BaseSettings
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.core.database import set_tenant_context
from app.core.db_target_guard import (
    DatabaseTargetGuardError,
    is_dotenv_disabled,
    is_target_guard_required,
    validate_single_url_for_role,
    verify_async_connection_target,
)
from app.core.windows_loop import configure_windows_event_loop
from app.modules.crm.deals_service import seed_default_pipeline
from app.modules.organizations.models import Organization, OrganizationStatus
from app.modules.rbac.catalog import PRE_REPORT_PERMISSIONS, PermissionSpec
from app.modules.rbac.models import Permission
from app.modules.rbac.service import backfill_organization_rbac_2b


class DiscoverySettings(BaseSettings):
    """Bootstrap credentials are loaded only for the all-organizations command."""

    model_config = Settings.model_config
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: SecretStr = SecretStr("")


class BackfillError(RuntimeError):
    """A backfill precondition failed."""


async def discover_active_organizations(migration_url: str) -> list[UUID]:
    settings = DiscoverySettings(_env_file=None) if is_dotenv_disabled() else DiscoverySettings()
    url = make_url(migration_url).set(
        username=settings.POSTGRES_USER,
        password=settings.POSTGRES_PASSWORD.get_secret_value(),
    )
    guard_required = is_target_guard_required()
    if guard_required:
        validate_single_url_for_role(
            url.render_as_string(hide_password=False), role_kind="discovery"
        )
    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            if guard_required:
                await verify_async_connection_target(conn, role_kind="discovery")
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            # PostgreSQL errors if RLS would filter the query with row_security off.
            await conn.execute(text("SET LOCAL row_security = off"))
            ids = list(
                (
                    await conn.scalars(
                        select(Organization.id)
                        .where(
                            Organization.status == OrganizationStatus.ACTIVE.value,
                            Organization.deleted_at.is_(None),
                        )
                        .order_by(Organization.id)
                    )
                ).all()
            )
    except DatabaseTargetGuardError:
        raise
    except SQLAlchemyError:
        raise BackfillError(
            "Cannot enumerate organizations with --all-orgs. Configure POSTGRES_USER and "
            "POSTGRES_PASSWORD for a role that can read organizations despite FORCE RLS, "
            "or specify --tenant-id."
        ) from None
    finally:
        await engine.dispose()
    if not ids:
        raise BackfillError(
            "--all-orgs found zero active organizations. Check the database target."
        )
    return ids


async def seed_global_permission_catalog_2b(session: AsyncSession) -> int:
    return await seed_global_permissions(session, PRE_REPORT_PERMISSIONS)


async def seed_global_permissions(
    session: AsyncSession, specs: tuple[PermissionSpec, ...]
) -> int:
    """Insert missing permissions and count the rows PostgreSQL actually inserted."""
    stmt = (
        pg_insert(Permission)
        .values(
            [
                {
                    "id": uuid.uuid5(uuid.NAMESPACE_DNS, f"business-suite.perm.{spec.code}"),
                    "code": spec.code,
                    "module": spec.module,
                    "resource": spec.resource,
                    "action": spec.action,
                    "description": spec.description,
                }
                for spec in specs
            ]
        )
        .on_conflict_do_nothing(index_elements=["code"])
        .returning(Permission.id)
    )
    return len((await session.scalars(stmt)).all())


async def run_backfill(*, tenant_ids: list[UUID], all_orgs: bool = False) -> dict[str, int]:
    """Run idempotent 2B RBAC and default pipeline backfill per tenant under FORCE RLS."""
    settings = get_settings()
    migration_url = settings.migration_database_url
    guard_required = is_target_guard_required()
    if guard_required:
        validate_single_url_for_role(migration_url, role_kind="migration")
    ids = (
        await discover_active_organizations(migration_url)
        if all_orgs
        else list(dict.fromkeys(tenant_ids))
    )
    if not ids:
        raise BackfillError("No organizations specified.")
    engine = create_async_engine(migration_url)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)
    totals = {
        "organizations_processed": 0,
        "permissions_added": 0,
        "roles_created": 0,
        "grants_added": 0,
        "pipelines_seeded": 0,
    }
    try:
        if guard_required:
            async with engine.connect() as probe_conn:
                await verify_async_connection_target(probe_conn, role_kind="migration")
        async with factory() as session:
            async with session.begin():
                totals["permissions_added"] = await seed_global_permission_catalog_2b(session)

        for tid in ids:
            async with factory() as session:
                async with session.begin():
                    await set_tenant_context(session, tid)
                    org_id = await session.scalar(
                        select(Organization.id)
                        .where(Organization.id == tid, Organization.deleted_at.is_(None))
                        .with_for_update()
                    )
                    if org_id is None:
                        raise BackfillError(f"Organization {tid} is unavailable for backfill.")
                    res = await backfill_organization_rbac_2b(session, tenant_id=tid)
                    totals["roles_created"] += res["roles_created"]
                    totals["grants_added"] += res["grants_added"]
                    totals["pipelines_seeded"] += await seed_default_pipeline(
                        session, tenant_id=tid
                    )
                totals["organizations_processed"] += 1
    finally:
        await engine.dispose()
    return totals


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill 2B CRM permissions and pipelines.")
    parser.add_argument(
        "--tenant-id",
        action="append",
        default=[],
        help="Organization UUID to backfill (can be passed multiple times).",
    )
    parser.add_argument(
        "--all-orgs",
        action="store_true",
        help="Backfill all active organizations.",
    )
    args = parser.parse_args()
    if not args.all_orgs and not args.tenant_id:
        parser.error("Provide --tenant-id <UUID> or --all-orgs.")
    tenant_ids = [UUID(t) for t in args.tenant_id]
    configure_windows_event_loop()
    try:
        result = asyncio.run(run_backfill(tenant_ids=tenant_ids, all_orgs=args.all_orgs))
    except (BackfillError, DatabaseTargetGuardError) as exc:
        parser.exit(1, f"Backfill 2B failed: {exc}\n")
    print(f"Backfill 2B complete: {result}")


if __name__ == "__main__":
    main()
