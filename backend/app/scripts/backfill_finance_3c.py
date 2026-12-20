"""Seed the global Finance 3C permission catalog or backfill active organizations."""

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
from app.modules.rbac.catalog import FINANCE_3C_PERMISSIONS
from app.modules.rbac.service import (
    backfill_organization_rbac_3c,
    finance_permissions_present,
)
from app.scripts.backfill_crm_2b import (
    BackfillError,
    discover_active_organizations,
    seed_global_permissions,
)


async def run_backfill(
    *, catalog_only: bool = False, tenant_ids: tuple[UUID, ...] = (), all_orgs: bool = False
) -> dict[str, int]:
    """Seed 3C Finance permissions globally or sync canonical Admin grants per organization.

    Never auto-seeds COA, fiscal years, journals, or flips `gl_posting_enabled`.
    """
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
    failures: list[str] = []
    try:
        if guard_required:
            async with engine.connect() as probe_conn:
                await verify_async_connection_target(probe_conn, role_kind="migration")

        ids = (
            await discover_active_organizations(url)
            if all_orgs
            else list(dict.fromkeys(tenant_ids))
        )

        async with factory.begin() as session:
            if catalog_only:
                totals["permissions_added"] = await seed_global_permissions(
                    session, FINANCE_3C_PERMISSIONS
                )
            if not await finance_permissions_present(session):
                raise BackfillError(
                    "Finance 3C permissions are missing. Run --catalog-only first."
                )

        for tid in ids:
            try:
                async with factory.begin() as session:
                    await set_tenant_context(session, tid)
                    organization = await session.scalar(
                        select(Organization.id)
                        .where(
                            Organization.id == tid,
                            Organization.status == OrganizationStatus.ACTIVE.value,
                            Organization.deleted_at.is_(None),
                        )
                        .with_for_update()
                    )
                    if organization is None:
                        raise BackfillError(f"Organization {tid} is unavailable for backfill.")

                    result = await backfill_organization_rbac_3c(session, tenant_id=tid)
            except (BackfillError, ConflictError) as exc:
                failures.append(str(exc))
                continue
            totals["organizations_processed"] += 1
            totals["roles_created"] += result["roles_created"]
            totals["grants_added"] += result["grants_added"]
    finally:
        await engine.dispose()
    if failures:
        raise BackfillError(f"{totals}\n" + "\n".join(failures))
    return totals


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--catalog-only", action="store_true")
    modes.add_argument("--tenant-id", action="append", type=UUID, default=[])
    modes.add_argument("--all-orgs", action="store_true")
    args = parser.parse_args()
    configure_windows_event_loop()
    try:
        result = asyncio.run(
            run_backfill(
                catalog_only=args.catalog_only,
                tenant_ids=tuple(args.tenant_id),
                all_orgs=args.all_orgs,
            )
        )
    except (BackfillError, DatabaseTargetGuardError) as exc:
        parser.exit(1, f"Backfill 3C failed: {exc}\n")
    print(f"Backfill 3C complete: {result}")


if __name__ == "__main__":
    main()
