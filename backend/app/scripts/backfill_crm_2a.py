"""Idempotent backfill script for Sub-Phase 2A RBAC permissions and default CRM roles.

Usage:
    python -m app.scripts.backfill_crm_2a --tenant-id <ORG_UUID>
"""

import argparse
import asyncio
import uuid
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.modules.crm.service import seed_default_lead_sources
from app.modules.rbac.catalog import ALL_PERMISSIONS
from app.modules.rbac.models import Permission
from app.modules.rbac.service import backfill_organization_rbac_2a


async def seed_global_permission_catalog(session: AsyncSession) -> int:
    """Idempotently upsert all canonical permissions (requires db_migrator role)."""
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


async def run_backfill(*, tenant_ids: list[UUID]) -> dict[str, int]:
    """Run idempotent 2A RBAC backfill for each specified tenant under FORCE RLS."""
    settings = get_settings()
    engine = create_async_engine(settings.migration_database_url)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)
    totals = {
        "permissions_added": 0,
        "roles_created": 0,
        "grants_added": 0,
        "lead_sources_seeded": 0,
    }
    try:
        async with factory() as session:
            async with session.begin():
                totals["permissions_added"] = await seed_global_permission_catalog(session)
                for tid in tenant_ids:
                    res = await backfill_organization_rbac_2a(session, tenant_id=tid)
                    totals["roles_created"] += res["roles_created"]
                    totals["grants_added"] += res["grants_added"]
                    totals["lead_sources_seeded"] += await seed_default_lead_sources(
                        session, tenant_id=tid
                    )
    finally:
        await engine.dispose()
    return totals


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill 2A CRM permissions and roles.")
    parser.add_argument(
        "--tenant-id",
        action="append",
        required=True,
        help="Organization UUID to backfill (can be passed multiple times).",
    )
    args = parser.parse_args()
    tenant_ids = [UUID(t) for t in args.tenant_id]
    result = asyncio.run(run_backfill(tenant_ids=tenant_ids))
    print(f"Backfill complete: {result}")


if __name__ == "__main__":
    main()
