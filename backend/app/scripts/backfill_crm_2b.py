"""Idempotent backfill script for Sub-Phase 2B RBAC permissions and default CRM pipeline.

Usage:
    python -m app.scripts.backfill_crm_2b --tenant-id <ORG_UUID>
    python -m app.scripts.backfill_crm_2b --all-orgs
"""

import argparse
import asyncio
import uuid
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.database import set_tenant_context
from app.core.windows_loop import configure_windows_event_loop
from app.modules.crm.deals_service import seed_default_pipeline
from app.modules.organizations.models import Organization
from app.modules.rbac.catalog import ALL_PERMISSIONS
from app.modules.rbac.models import Permission
from app.modules.rbac.service import backfill_organization_rbac_2b


async def seed_global_permission_catalog_2b(session: AsyncSession) -> int:
    """Idempotently upsert all canonical permissions including 2B (requires db_migrator role)."""
    inserted = 0
    for spec in ALL_PERMISSIONS:
        perm_id = uuid.uuid5(uuid.NAMESPACE_DNS, f"business-suite.perm.{spec.code}")
        stmt = (
            pg_insert(Permission)
            .values(
                id=perm_id,
                code=spec.code,
                module=spec.module,
                resource=spec.resource,
                action=spec.action,
                description=spec.description,
            )
            .on_conflict_do_nothing(index_elements=["code"])
        )
        res = await session.execute(stmt)
        inserted += int(res.rowcount or 0)  # type: ignore[attr-defined]
    await session.flush()
    return inserted


async def run_backfill(*, tenant_ids: list[UUID], all_orgs: bool = False) -> dict[str, int]:
    """Run idempotent 2B RBAC and default pipeline backfill per tenant under FORCE RLS."""
    settings = get_settings()
    engine = create_async_engine(settings.migration_database_url)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)
    totals = {
        "permissions_added": 0,
        "roles_created": 0,
        "grants_added": 0,
        "pipelines_seeded": 0,
    }
    try:
        async with factory() as session:
            async with session.begin():
                totals["permissions_added"] = await seed_global_permission_catalog_2b(session)
                if all_orgs:
                    org_rows = (
                        (
                            await session.execute(
                                select(Organization.id).where(Organization.deleted_at.is_(None))
                            )
                        )
                        .scalars()
                        .all()
                    )
                    tenant_ids = list(org_rows)

        for tid in tenant_ids:
            async with factory() as session:
                async with session.begin():
                    await set_tenant_context(session, tid)
                    res = await backfill_organization_rbac_2b(session, tenant_id=tid)
                    totals["roles_created"] += res["roles_created"]
                    totals["grants_added"] += res["grants_added"]
                    totals["pipelines_seeded"] += await seed_default_pipeline(
                        session, tenant_id=tid
                    )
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
    result = asyncio.run(run_backfill(tenant_ids=tenant_ids, all_orgs=args.all_orgs))
    print(f"Backfill 2B complete: {result}")


if __name__ == "__main__":
    main()
