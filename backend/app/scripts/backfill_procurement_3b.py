"""Seed the global Procurement 3B permission catalog or backfill active organizations."""

import argparse
import asyncio
from decimal import Decimal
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
from app.modules.inventory.common import quantize_qty
from app.modules.inventory.models import (
    InvStockBalance,
    InvStockLedger,
    StockMovementType,
    WacStatus,
)
from app.modules.inventory.stock_service import compute_next_wac_state
from app.modules.organizations.models import Organization, OrganizationStatus
from app.modules.rbac.catalog import PROCUREMENT_3B_PERMISSIONS
from app.modules.rbac.service import (
    backfill_organization_rbac_3b,
    procurement_permissions_present,
)
from app.scripts.backfill_crm_2b import (
    BackfillError,
    discover_active_organizations,
    seed_global_permissions,
)


async def initialize_existing_wac_for_tenant(
    session: AsyncSession,
    *,
    tenant_id: UUID,
) -> dict[str, int]:
    """Safely initialize WAC on untouched pre-3B stock balances without overwriting newer WAC."""
    balances = list(
        (
            await session.execute(
                select(InvStockBalance)
                .where(
                    InvStockBalance.tenant_id == tenant_id,
                    InvStockBalance.wac_status == WacStatus.UNINITIALIZED.value,
                )
                .order_by(InvStockBalance.warehouse_id.asc(), InvStockBalance.product_id.asc())
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )

    valid_count = 0
    incomplete_count = 0
    for bal in balances:
        if bal.on_hand_qty <= Decimal("0.0000"):
            continue

        ledger_rows = list(
            (
                await session.execute(
                    select(InvStockLedger)
                    .where(
                        InvStockLedger.tenant_id == tenant_id,
                        InvStockLedger.warehouse_id == bal.warehouse_id,
                        InvStockLedger.product_id == bal.product_id,
                    )
                    .order_by(
                        InvStockLedger.occurred_at.asc(),
                        InvStockLedger.created_at.asc(),
                        InvStockLedger.id.asc(),
                    )
                )
            )
            .scalars()
            .all()
        )
        if not ledger_rows:
            bal.wac_status = WacStatus.INCOMPLETE.value
            bal.wac_unit_cost = None
            bal.cost_currency = None
            incomplete_count += 1
            continue

        sim_qty = Decimal("0.0000")
        sim_wac: Decimal | None = None
        sim_curr: str | None = None
        sim_status = WacStatus.UNINITIALIZED.value
        replay_failed = False

        for row in ledger_rows:
            try:
                next_wac, next_curr, next_status, _, _ = compute_next_wac_state(
                    old_on_hand=sim_qty,
                    old_wac=sim_wac,
                    old_currency=sim_curr,
                    old_status=sim_status,
                    movement_type=StockMovementType(row.movement_type),
                    quantity_delta=row.quantity_delta,
                    unit_cost=row.unit_cost,
                    currency=row.currency,
                    warehouse_code=str(bal.warehouse_id),
                    product_sku=str(bal.product_id),
                )
            except ConflictError:
                replay_failed = True
                break
            sim_qty = quantize_qty(sim_qty + row.quantity_delta)
            sim_wac = next_wac
            sim_curr = next_curr
            sim_status = next_status

        if (
            replay_failed
            or sim_qty != quantize_qty(bal.on_hand_qty)
            or sim_status != WacStatus.VALID.value
        ):
            bal.wac_status = WacStatus.INCOMPLETE.value
            bal.wac_unit_cost = None
            bal.cost_currency = None
            incomplete_count += 1
        else:
            bal.wac_status = WacStatus.VALID.value
            bal.wac_unit_cost = sim_wac
            bal.cost_currency = sim_curr
            valid_count += 1

    await session.flush()
    return {
        "wac_valid_initialized": valid_count,
        "wac_incomplete_marked": incomplete_count,
    }


async def run_backfill(
    *, catalog_only: bool = False, tenant_ids: tuple[UUID, ...] = (), all_orgs: bool = False
) -> dict[str, int]:
    """Seed 3B permissions globally or backfill canonical Procurement grants & safe 3A WAC."""
    if sum((catalog_only, bool(tenant_ids), all_orgs)) != 1:
        raise BackfillError("Choose exactly one backfill mode.")

    url = get_settings().migration_database_url
    guard_required = is_target_guard_required()
    if guard_required:
        validate_single_url_for_role(url, role_kind="migration")
    ids = await discover_active_organizations(url) if all_orgs else list(dict.fromkeys(tenant_ids))
    engine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    totals = dict(
        organizations_processed=0,
        permissions_added=0,
        roles_created=0,
        grants_added=0,
        wac_valid_initialized=0,
        wac_incomplete_marked=0,
    )
    failures: list[str] = []
    try:
        if guard_required:
            async with engine.connect() as probe_conn:
                await verify_async_connection_target(probe_conn, role_kind="migration")
        async with factory.begin() as session:
            if catalog_only:
                totals["permissions_added"] = await seed_global_permissions(
                    session, PROCUREMENT_3B_PERMISSIONS
                )
            if not await procurement_permissions_present(session):
                raise BackfillError(
                    "Procurement 3B permissions are missing. Run --catalog-only first."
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

                    result = await backfill_organization_rbac_3b(session, tenant_id=tid)
                    wac_res = await initialize_existing_wac_for_tenant(session, tenant_id=tid)
            except (BackfillError, ConflictError) as exc:
                failures.append(str(exc))
                continue
            totals["organizations_processed"] += 1
            totals["roles_created"] += result["roles_created"]
            totals["grants_added"] += result["grants_added"]
            totals["wac_valid_initialized"] += wac_res["wac_valid_initialized"]
            totals["wac_incomplete_marked"] += wac_res["wac_incomplete_marked"]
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
        parser.exit(1, f"Backfill 3B failed: {exc}\n")
    print(f"Backfill 3B complete: {result}")


if __name__ == "__main__":
    main()
