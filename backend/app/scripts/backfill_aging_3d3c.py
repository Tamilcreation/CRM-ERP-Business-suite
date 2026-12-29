"""Seed the global Aging 3D-3c permission catalog or backfill active organizations.

- `--catalog-only`: upserts the 4 `AGING_3D3C_PERMISSIONS`.
- `--tenant-id` / `--all-orgs`: syncs Admin-only grants for active organizations.

Validates every database and discovery URL target BEFORE opening a connection.
No COA accounts or migrations are added by Phase 3D-3c.
"""

from __future__ import annotations

import argparse
import asyncio
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.database import set_tenant_context
from app.core.db_target_guard import (
    DatabaseTargetGuardError,
    is_target_guard_required,
    validate_single_url_for_role,
    verify_async_connection_target,
)
from app.core.exceptions import ConflictError
from app.core.windows_loop import configure_windows_event_loop
from app.modules.organizations.models import Organization, OrganizationStatus
from app.modules.rbac.catalog import AGING_3D3C_PERMISSIONS
from app.modules.rbac.service import (
    aging_permissions_present,
    backfill_organization_rbac_3d3c,
)
from app.scripts.backfill_crm_2b import (
    BackfillError,
    discover_active_organizations,
    seed_global_permissions,
)


async def run_backfill(
    *, catalog_only: bool = False, tenant_ids: tuple[UUID, ...] = (), all_orgs: bool = False
) -> dict[str, int]:
    """Seed Aging 3D-3c permissions globally or sync Admin-only grants per tenant."""
    if sum((catalog_only, bool(tenant_ids), all_orgs)) != 1:
        raise BackfillError("Choose exactly one backfill mode.")

    url = get_settings().migration_database_url
    guard_required = is_target_guard_required()
    if guard_required:
        validate_single_url_for_role(url, role_kind="migration")

    engine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    totals = dict(
        organizations_processed=0,
        permissions_added=0,
        roles_created=0,
        grants_added=0,
    )
    try:
        if guard_required:
            async with engine.connect() as probe:
                await verify_async_connection_target(probe, role_kind="migration")

        if catalog_only:
            async with factory.begin() as session:
                totals["permissions_added"] = await seed_global_permissions(
                    session, AGING_3D3C_PERMISSIONS
                )
            return totals

        async with factory() as session:
            if not await aging_permissions_present(session):
                raise BackfillError(
                    "Run backfill_aging_3d3c --catalog-only before backfilling tenants."
                )

        if all_orgs:
            targets = await discover_active_organizations(url)
        else:
            targets = list(tenant_ids)

        for tid in targets:
            async with factory.begin() as session:
                await set_tenant_context(session, tid)
                org = await session.scalar(
                    select(Organization).where(
                        Organization.id == tid,
                        Organization.deleted_at.is_(None),
                        Organization.status == OrganizationStatus.ACTIVE.value,
                    )
                )
                if org is None:
                    if not all_orgs:
                        raise BackfillError(f"Active organization not found: {tid}")
                    continue

                try:
                    rbac_res = await backfill_organization_rbac_3d3c(session, tenant_id=tid)
                except ConflictError as exc:
                    raise BackfillError(str(exc)) from exc

                totals["organizations_processed"] += 1
                totals["roles_created"] += rbac_res["roles_created"]
                totals["grants_added"] += rbac_res["grants_added"]

        return totals
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--catalog-only", action="store_true")
    mode.add_argument("--tenant-id", action="append", type=UUID, dest="tenant_ids")
    mode.add_argument("--all-orgs", action="store_true")
    args = parser.parse_args()
    configure_windows_event_loop()
    try:
        res = asyncio.run(
            run_backfill(
                catalog_only=args.catalog_only,
                tenant_ids=tuple(args.tenant_ids or ()),
                all_orgs=args.all_orgs,
            )
        )
    except (BackfillError, DatabaseTargetGuardError) as exc:
        parser.exit(1, f"{exc}\n")
    print(f"Backfill 3D-3c complete: {res}", flush=True)


if __name__ == "__main__":
    main()
