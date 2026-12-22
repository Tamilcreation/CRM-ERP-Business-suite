"""Seed the global Inventory-to-GL 3D-2a permission catalog or backfill active orgs.

- `--catalog-only`: upserts the 2 `INVENTORY_GL_3D2A_PERMISSIONS`.
- `--tenant-id` / `--all-orgs`: syncs Admin grants, adds missing `1310` (`inventory_in_transit`)
  and `5150` (`purchase_price_variance`) COA accounts for GL-initialized orgs, and promotes
  existing `5600` (`inventory_adjustment`) accounts to `is_system=True`.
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
from app.core.exceptions import ConflictError
from app.core.windows_loop import configure_windows_event_loop
from app.modules.finance.coa_template import GENERIC_SMB_COA_TEMPLATE
from app.modules.finance.models import AccountType, FinAccount, NormalBalance
from app.modules.organizations.models import Organization, OrganizationSetting, OrganizationStatus
from app.modules.rbac.catalog import INVENTORY_GL_3D2A_PERMISSIONS
from app.modules.rbac.service import (
    backfill_organization_rbac_3d2a,
    inventory_gl_permissions_present,
)
from app.scripts.backfill_crm_2b import (
    BackfillError,
    discover_active_organizations,
    seed_global_permissions,
)

# A8: Strictly 3D-2a COA subtypes only (1310, 5150). AP/ITC/RCM belong to 3D-2b.
_INV_GL_3D2A_COA_SUBTYPES: tuple[str, ...] = (
    "inventory_in_transit",
    "purchase_price_variance",
)


async def backfill_inventory_gl_coa_accounts(
    session: AsyncSession, *, tenant_id: UUID
) -> tuple[int, int, list[str]]:
    """Add missing `1310`/`5150` accounts & promote `5600` to `is_system=True` for GL-ready orgs.

    Returns `(accounts_added, accounts_promoted, collisions)`.
    """
    settings_row = (
        await session.execute(
            select(OrganizationSetting).where(OrganizationSetting.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if settings_row is None or settings_row.gl_initialized_at is None:
        return 0, 0, []

    existing = list(
        (
            await session.execute(
                select(FinAccount).where(
                    FinAccount.tenant_id == tenant_id,
                    FinAccount.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    by_subtype = {a.account_subtype: a for a in existing if a.account_subtype}
    by_lower_code = {a.code.lower(): a for a in existing}

    specs_by_subtype = {
        s.account_subtype: s
        for s in GENERIC_SMB_COA_TEMPLATE
        if s.account_subtype in _INV_GL_3D2A_COA_SUBTYPES
    }

    added = 0
    promoted = 0
    collisions: list[str] = []

    # Promote existing 5600 (inventory_adjustment) to is_system=True (approved decision).
    adj_acct = by_subtype.get("inventory_adjustment")
    if adj_acct is not None and not adj_acct.is_system:
        adj_acct.is_system = True
        promoted += 1

    for subtype in _INV_GL_3D2A_COA_SUBTYPES:
        if subtype in by_subtype:
            continue
        spec = specs_by_subtype[subtype]
        existing_code_row = by_lower_code.get(spec.code.lower())
        if existing_code_row is not None:
            collisions.append(
                f"org={tenant_id}: code '{spec.code}' already used by "
                f"'{existing_code_row.name}' (subtype={existing_code_row.account_subtype}); "
                f"cannot auto-create '{subtype}'."
            )
            continue

        parent_id: UUID | None = None
        if spec.parent_code is not None:
            parent_row = by_lower_code.get(spec.parent_code.lower())
            if parent_row is None:
                collisions.append(
                    f"org={tenant_id}: parent code '{spec.parent_code}' missing for '{subtype}'."
                )
                continue
            parent_id = parent_row.id

        is_debit = spec.account_type in (AccountType.ASSET, AccountType.EXPENSE)
        if spec.is_contra:
            is_debit = not is_debit
        acct = FinAccount(
            tenant_id=tenant_id,
            parent_account_id=parent_id,
            code=spec.code,
            name=spec.name,
            account_type=spec.account_type.value,
            account_subtype=spec.account_subtype,
            normal_balance=(
                NormalBalance.DEBIT.value if is_debit else NormalBalance.CREDIT.value
            ),
            is_contra=spec.is_contra,
            is_group=spec.is_group,
            is_system=spec.is_system,
            is_active=True,
            version=1,
        )
        session.add(acct)
        await session.flush()
        by_subtype[subtype] = acct
        by_lower_code[acct.code.lower()] = acct
        added += 1

    return added, promoted, collisions


async def run_backfill(
    *, catalog_only: bool = False, tenant_ids: tuple[UUID, ...] = (), all_orgs: bool = False
) -> dict[str, int]:
    """Seed 3D-2a permissions globally or sync Admin grants and `1310`/`5150`/`5600` COA."""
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
        coa_accounts_added=0,
        coa_accounts_promoted=0,
        coa_collisions=0,
    )
    all_collisions: list[str] = []
    try:
        if guard_required:
            async with engine.connect() as probe:
                await verify_async_connection_target(probe, role_kind="migration")

        if catalog_only:
            async with factory.begin() as session:
                totals["permissions_added"] = await seed_global_permissions(
                    session, INVENTORY_GL_3D2A_PERMISSIONS
                )
            return totals

        async with factory() as session:
            if not await inventory_gl_permissions_present(session):
                raise BackfillError(
                    "Run backfill_inventory_gl_3d2a --catalog-only before backfilling tenants."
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
                    rbac_res = await backfill_organization_rbac_3d2a(session, tenant_id=tid)
                except ConflictError as exc:
                    raise BackfillError(str(exc)) from exc

                added, promoted, collisions = await backfill_inventory_gl_coa_accounts(
                    session, tenant_id=tid
                )
                totals["organizations_processed"] += 1
                totals["roles_created"] += rbac_res["roles_created"]
                totals["grants_added"] += rbac_res["grants_added"]
                totals["coa_accounts_added"] += added
                totals["coa_accounts_promoted"] += promoted
                totals["coa_collisions"] += len(collisions)
                all_collisions.extend(collisions)

        for msg in all_collisions:
            print(f"COA COLLISION: {msg}", flush=True)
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
    print(f"Backfill 3D-2a complete: {res}", flush=True)


if __name__ == "__main__":
    main()
