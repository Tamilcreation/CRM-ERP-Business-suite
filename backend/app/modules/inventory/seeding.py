"""Idempotent default warehouse seeding for organization bootstrap and 3A backfill."""

from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import set_tenant_context
from app.modules.inventory.models import InvWarehouse


async def seed_default_warehouse(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID | None = None,
) -> tuple[InvWarehouse, bool]:
    """Ensure the tenant has a default warehouse (`MAIN`), returning `(warehouse, created)`."""
    await set_tenant_context(session, tenant_id)
    existing = (
        await session.execute(
            select(InvWarehouse)
            .where(
                InvWarehouse.tenant_id == tenant_id,
                InvWarehouse.deleted_at.is_(None),
                or_(
                    InvWarehouse.is_default.is_(True),
                    func.lower(InvWarehouse.code) == "main",
                ),
            )
            .order_by(InvWarehouse.is_default.desc(), InvWarehouse.created_at.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing, False

    warehouse = InvWarehouse(
        tenant_id=tenant_id,
        code="MAIN",
        name="Main Warehouse",
        is_default=True,
        is_active=True,
        created_by=actor_user_id,
        updated_by=actor_user_id,
    )
    session.add(warehouse)
    await session.flush()
    return warehouse, True
