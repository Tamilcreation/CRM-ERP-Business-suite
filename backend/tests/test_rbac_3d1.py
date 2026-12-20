"""Unit tests for Phase 3D-1 AR/GST RBAC catalog, zero-grant defaults, and idempotent backfill."""

import uuid

import pytest
from app.common.models import Base
from app.modules.organizations.models import Organization, OrganizationStatus
from app.modules.rbac.catalog import (
    ALL_PERMISSIONS,
    AR_3D1_PERMISSION_CODES,
    AR_3D1_PERMISSIONS,
    CRM_2A_PERMISSIONS,
    CRM_2B_PERMISSIONS,
    CRM_2C_PERMISSIONS,
    CRM_2D_PERMISSIONS,
    FINANCE_3C_PERMISSIONS,
    INVENTORY_3A_PERMISSIONS,
    ORG_ADMIN_PERMISSION_CODES,
    ORG_MEMBER_PERMISSION_CODES,
    PHASE1_PERMISSIONS,
    PROCUREMENT_3B_PERMISSIONS,
    READ_ONLY_PERMISSION_CODES,
    SALES_2E_PERMISSIONS,
    SALES_MANAGER_PERMISSION_CODES,
    SALES_REP_PERMISSION_CODES,
)
from app.modules.rbac.models import Permission, Role, RolePermission
from app.modules.rbac.service import (
    ar_permissions_present,
    backfill_organization_rbac_3d1,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


def test_ar_3d1_permission_catalog_and_role_defaults() -> None:
    expected = {
        "finance:taxes:read",
        "finance:taxes:manage",
        "finance:invoices:read",
        "finance:invoices:create",
        "finance:invoices:update",
        "finance:invoices:issue",
        "finance:invoices:void",
        "finance:invoices:export",
        "finance:notes:read",
        "finance:notes:create",
        "finance:notes:update",
        "finance:notes:issue",
        "finance:notes:void",
        "finance:reconciliation:read",
    }
    assert {spec.code for spec in AR_3D1_PERMISSIONS} == expected
    assert len(AR_3D1_PERMISSIONS) == 14
    assert all(spec.module == "finance" for spec in AR_3D1_PERMISSIONS)
    assert expected.issubset({spec.code for spec in ALL_PERMISSIONS})

    # Decision #9: Org Admin gets all 14; zero default grants for non-Admin roles.
    assert expected.issubset(set(ORG_ADMIN_PERMISSION_CODES))
    assert not expected.intersection(SALES_MANAGER_PERMISSION_CODES)
    assert not expected.intersection(SALES_REP_PERMISSION_CODES)
    assert not expected.intersection(READ_ONLY_PERMISSION_CODES)
    assert not expected.intersection(ORG_MEMBER_PERMISSION_CODES)


@pytest.mark.asyncio
async def test_backfill_organization_rbac_3d1_idempotent_admin_only() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            pre_3d1_specs = (
                PHASE1_PERMISSIONS
                + CRM_2A_PERMISSIONS
                + CRM_2B_PERMISSIONS
                + CRM_2C_PERMISSIONS
                + CRM_2D_PERMISSIONS
                + SALES_2E_PERMISSIONS
                + INVENTORY_3A_PERMISSIONS
                + PROCUREMENT_3B_PERMISSIONS
                + FINANCE_3C_PERMISSIONS
            )
            db.add_all(
                [
                    Permission(
                        id=uuid.uuid5(uuid.NAMESPACE_DNS, f"business-suite.perm.{spec.code}"),
                        code=spec.code,
                        module=spec.module,
                        resource=spec.resource,
                        action=spec.action,
                        description=spec.description,
                    )
                    for spec in pre_3d1_specs
                ]
            )
            org = Organization(
                id=uuid.uuid4(),
                name="AR Backfill Co",
                slug=f"ar-bf-{uuid.uuid4().hex[:8]}",
                status=OrganizationStatus.ACTIVE.value,
            )
            db.add(org)
            await db.flush()

            existing_admin = Role(
                tenant_id=org.id,
                name="Organization Admin",
                slug="organization_admin",
                description="Admin",
                is_system=True,
            )
            existing_mgr = Role(
                tenant_id=org.id,
                name="Sales Manager",
                slug="sales_manager",
                description="Mgr",
                is_system=True,
            )
            existing_rep = Role(
                tenant_id=org.id,
                name="Sales Rep",
                slug="sales_rep",
                description="Rep",
                is_system=True,
            )
            existing_ro = Role(
                tenant_id=org.id,
                name="Read-Only",
                slug="read_only",
                description="Read-Only",
                is_system=True,
            )
            db.add_all([existing_admin, existing_mgr, existing_rep, existing_ro])
            await db.flush()

            assert await ar_permissions_present(db) is False

            first = await backfill_organization_rbac_3d1(db, tenant_id=org.id)
            assert await ar_permissions_present(db) is True
            assert first["grants_added"] == len(AR_3D1_PERMISSIONS)
            assert first["roles_created"] == 0

            second = await backfill_organization_rbac_3d1(db, tenant_id=org.id)
            assert second["grants_added"] == 0
            assert second["roles_created"] == 0

            for non_admin_role in (existing_mgr, existing_rep, existing_ro):
                other_codes = set(
                    (
                        await db.execute(
                            select(Permission.code)
                            .join(RolePermission, RolePermission.permission_id == Permission.id)
                            .where(
                                RolePermission.tenant_id == org.id,
                                RolePermission.role_id == non_admin_role.id,
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                assert not other_codes.intersection(AR_3D1_PERMISSION_CODES)

            granted_codes = set(
                (
                    await db.execute(
                        select(Permission.code)
                        .join(RolePermission, RolePermission.permission_id == Permission.id)
                        .where(
                            RolePermission.tenant_id == org.id,
                            RolePermission.role_id == existing_admin.id,
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert granted_codes == AR_3D1_PERMISSION_CODES
    finally:
        await engine.dispose()
