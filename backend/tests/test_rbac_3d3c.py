"""Phase 3D-3c AR/AP Aging RBAC, readiness, and idempotent backfill tests."""

from __future__ import annotations

import uuid

import pytest
from app.common.models import Base
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.rbac.catalog import (
    AGING_3D3C_PERMISSION_CODES,
    AGING_3D3C_PERMISSIONS,
    ALL_PERMISSIONS,
    ORG_ADMIN_PERMISSION_CODES,
    ORG_MEMBER_PERMISSION_CODES,
    READ_ONLY_PERMISSION_CODES,
    SALES_MANAGER_PERMISSION_CODES,
    SALES_REP_PERMISSION_CODES,
)
from app.modules.rbac.models import Permission, Role, RolePermission
from app.modules.rbac.service import (
    aging_permissions_present,
    backfill_organization_rbac_3d3c,
    bootstrap_organization_roles,
    ensure_permissions_seeded,
)
from app.modules.users.models import OrganizationMembership, User
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


def test_aging_3d3c_permission_catalog_admin_only() -> None:
    expected = {
        "finance:ar_aging:read",
        "finance:ar_aging:export",
        "finance:ap_aging:read",
        "finance:ap_aging:export",
    }
    assert len(AGING_3D3C_PERMISSIONS) == 4
    assert AGING_3D3C_PERMISSION_CODES == expected
    all_codes = {p.code for p in ALL_PERMISSIONS}
    assert expected.issubset(all_codes)
    assert expected.issubset(set(ORG_ADMIN_PERMISSION_CODES))
    assert not expected.intersection(ORG_MEMBER_PERMISSION_CODES)
    assert not expected.intersection(SALES_MANAGER_PERMISSION_CODES)
    assert not expected.intersection(SALES_REP_PERMISSION_CODES)
    assert not expected.intersection(READ_ONLY_PERMISSION_CODES)


@pytest.mark.asyncio
async def test_3d3c_aging_backfill_is_idempotent_and_admin_only() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)
    try:
        async with factory.begin() as db:
            u = User(id=uuid.uuid4(), email="a@3d3c.local", password_hash="$x")
            org = Organization(id=uuid.uuid4(), name="Aging Org", slug="aging-org")
            db.add_all([u, org])
            await db.flush()
            db.add(OrganizationSetting(tenant_id=org.id, default_currency="INR"))
            db.add(OrganizationMembership(tenant_id=org.id, user_id=u.id, status="active"))
            await db.flush()

            assert await aging_permissions_present(db) is False
            await ensure_permissions_seeded(db)
            assert await aging_permissions_present(db) is True

            await bootstrap_organization_roles(db, tenant_id=org.id, actor_user_id=u.id)

            # Remove 3D-3c grants to simulate a pre-3D-3c tenant.
            perm_ids = list(
                (
                    await db.scalars(
                        select(Permission.id).where(
                            Permission.code.in_(AGING_3D3C_PERMISSION_CODES)
                        )
                    )
                ).all()
            )
            assert len(perm_ids) == 4
            await db.execute(
                delete(RolePermission).where(
                    RolePermission.tenant_id == org.id,
                    RolePermission.permission_id.in_(perm_ids),
                )
            )
            await db.flush()

            first = await backfill_organization_rbac_3d3c(db, tenant_id=org.id)
            assert first["grants_added"] == 4
            second = await backfill_organization_rbac_3d3c(db, tenant_id=org.id)
            assert second["grants_added"] == 0

            # Confirm ONLY organization_admin received the 4 grants.
            roles = {
                r.slug: r.id
                for r in (
                    await db.execute(select(Role).where(Role.tenant_id == org.id))
                )
                .scalars()
                .all()
            }
            admin_role_id = roles["organization_admin"]
            granted_role_ids = set(
                (
                    await db.scalars(
                        select(RolePermission.role_id).where(
                            RolePermission.tenant_id == org.id,
                            RolePermission.permission_id.in_(perm_ids),
                        )
                    )
                ).all()
            )
            assert granted_role_ids == {admin_role_id}
    finally:
        await engine.dispose()
