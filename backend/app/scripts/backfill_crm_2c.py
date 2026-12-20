"""Idempotent backfill script for Sub-Phase 2C CRM RBAC permissions.

Usage:
    python -m app.scripts.backfill_crm_2c --tenant-id <ORG_UUID>
    python -m app.scripts.backfill_crm_2c --all-orgs

For --all-orgs, uses POSTGRES_USER and POSTGRES_PASSWORD for read-only
organization discovery on the migration database so active tenants are seen
despite FORCE ROW LEVEL SECURITY. Per-tenant writes set transaction-local
tenant context before syncing roles and grants.
"""

import argparse
import asyncio
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.database import set_tenant_context
from app.core.db_target_guard import (
    DatabaseTargetGuardError,
    is_target_guard_required,
    validate_single_url_for_role,
    verify_async_connection_target,
)
from app.core.windows_loop import configure_windows_event_loop
from app.modules.organizations.models import Organization
from app.modules.rbac.service import backfill_organization_rbac_2c
from app.scripts.backfill_crm_2b import (
    BackfillError,
    discover_active_organizations,
    seed_global_permission_catalog_2b,
)


async def run_backfill(*, tenant_ids: list[UUID], all_orgs: bool = False) -> dict[str, int]:
    """Run idempotent 2C RBAC permission backfill per tenant under FORCE RLS."""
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
                    res = await backfill_organization_rbac_2c(session, tenant_id=tid)
                    totals["roles_created"] += max(0, res["roles_created"])
                    totals["grants_added"] += max(0, res["grants_added"])
                totals["organizations_processed"] += 1
    finally:
        await engine.dispose()
    return totals


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill 2C CRM RBAC permissions.")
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
        parser.exit(1, f"Backfill 2C failed: {exc}\n")
    print(f"Backfill 2C complete: {result}")


if __name__ == "__main__":
    main()
