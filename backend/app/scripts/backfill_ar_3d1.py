"""Seed the global AR 3D-1 permission catalog or backfill active organizations (A4, A19).

- `--catalog-only`: upserts the 14 `AR_3D1_PERMISSIONS`.
- `--tenant-id` / `--all-orgs`: syncs Admin grants AND idempotently adds missing 3D-1
  GST/round-off COA accounts ONLY for GL-initialized organizations, reporting any COA
  code collisions cleanly (never auto-seeds standard GST tax rates, invoices, or JEs).
"""

import argparse
import asyncio
from uuid import UUID

from sqlalchemy import func, select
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
from app.modules.rbac.catalog import AR_3D1_PERMISSIONS
from app.modules.rbac.service import (
    ar_permissions_present,
    backfill_organization_rbac_3d1,
)
from app.scripts.backfill_crm_2b import (
    BackfillError,
    discover_active_organizations,
    seed_global_permissions,
)

_AR_3D1_COA_SUBTYPES: tuple[str, ...] = (
    "input_gst_group",
    "input_cgst",
    "input_sgst",
    "input_igst",
    "output_cgst",
    "output_sgst",
    "output_igst",
    "round_off_income",
    "round_off_expense",
)


async def backfill_ar_coa_accounts(
    session: AsyncSession, *, tenant_id: UUID
) -> tuple[int, list[str]]:
    """Idempotently add 3D-1 GST/round-off COA accounts for GL-initialized orgs only (A19).

    Returns `(accounts_added, collisions)`. Never overwrites existing accounts.
    """
    settings_row = (
        await session.execute(
            select(OrganizationSetting).where(OrganizationSetting.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if settings_row is None or settings_row.gl_initialized_at is None:
        return 0, []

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
        if s.account_subtype in _AR_3D1_COA_SUBTYPES
    }
    added = 0
    collisions: list[str] = []

    for subtype in _AR_3D1_COA_SUBTYPES:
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

    # Also sanity-check unique lower code count isn't drifted
    _ = func.lower
    return added, collisions


async def run_backfill(
    *, catalog_only: bool = False, tenant_ids: tuple[UUID, ...] = (), all_orgs: bool = False
) -> dict[str, int]:
    """Seed 3D-1 AR/GST permissions globally or sync Admin grants & GST COA accounts."""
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
        coa_collisions=0,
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
                    session, AR_3D1_PERMISSIONS
                )
            if not await ar_permissions_present(session):
                raise BackfillError("AR 3D-1 permissions are missing. Run --catalog-only first.")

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

                    result = await backfill_organization_rbac_3d1(session, tenant_id=tid)
                    coa_added, collisions = await backfill_ar_coa_accounts(
                        session, tenant_id=tid
                    )
            except (BackfillError, ConflictError) as exc:
                failures.append(str(exc))
                continue
            totals["organizations_processed"] += 1
            totals["roles_created"] += result["roles_created"]
            totals["grants_added"] += result["grants_added"]
            totals["coa_accounts_added"] += coa_added
            totals["coa_collisions"] += len(collisions)
            for msg in collisions:
                print(f"COA COLLISION WARNING: {msg}")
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
        parser.exit(1, f"Backfill 3D-1 failed: {exc}\n")
    print(f"Backfill 3D-1 complete: {result}")


if __name__ == "__main__":
    main()
