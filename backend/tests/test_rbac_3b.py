"""Tests for Sub-Phase 3B Procurement RBAC permissions, role mappings, readiness, and backfill."""

import uuid

import pytest
from app.common.models import Base
from app.core.exceptions import ConflictError
from app.modules.organizations.models import Organization
from app.modules.rbac.catalog import (
    CRM_2A_PERMISSIONS,
    CRM_2B_PERMISSIONS,
    CRM_2C_PERMISSIONS,
    CRM_2D_PERMISSIONS,
    INVENTORY_3A_PERMISSIONS,
    ORG_ADMIN_PERMISSION_CODES,
    ORG_MEMBER_PERMISSION_CODES,
    PHASE1_PERMISSIONS,
    PROCUREMENT_3B_PERMISSION_CODES,
    PROCUREMENT_3B_PERMISSIONS,
    READ_ONLY_PERMISSION_CODES,
    SALES_2E_PERMISSIONS,
    SALES_MANAGER_PERMISSION_CODES,
    SALES_REP_PERMISSION_CODES,
)
from app.modules.rbac.models import MembershipRoleAssignment, Permission, Role
from app.modules.rbac.service import (
    backfill_organization_rbac_3b,
    get_membership_effective_permissions,
    procurement_permissions_present,
)
from app.modules.users.models import MembershipStatus, OrganizationMembership, User
from app.scripts.backfill_crm_2b import BackfillError
from app.scripts.backfill_procurement_3b import run_backfill
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


def test_procurement_3b_permission_catalog_and_role_grants() -> None:
    """Verify exact 25 3B permissions and Admin/Manager/Rep/Read-Only/Member separation."""
    expected_3b_codes = {
        "procurement:suppliers:read",
        "procurement:suppliers:manage",
        "procurement:suppliers:export",
        "procurement:requisitions:read",
        "procurement:requisitions:read_all",
        "procurement:requisitions:create",
        "procurement:requisitions:update",
        "procurement:requisitions:submit",
        "procurement:requisitions:approve",
        "procurement:requisitions:reject",
        "procurement:requisitions:convert",
        "procurement:orders:read",
        "procurement:orders:read_all",
        "procurement:orders:create",
        "procurement:orders:update",
        "procurement:orders:approve",
        "procurement:orders:send",
        "procurement:orders:cancel",
        "procurement:orders:close",
        "procurement:orders:export",
        "procurement:receipts:read",
        "procurement:receipts:create",
        "procurement:receipts:post",
        "procurement:receipts:reverse",
        "procurement:receipts:export",
    }
    assert len(expected_3b_codes) == 25
    assert {spec.code for spec in PROCUREMENT_3B_PERMISSIONS} == expected_3b_codes
    assert PROCUREMENT_3B_PERMISSION_CODES == expected_3b_codes
    assert all(spec.module == "procurement" for spec in PROCUREMENT_3B_PERMISSIONS)

    for code in expected_3b_codes:
        assert code in ORG_ADMIN_PERMISSION_CODES
        assert code in SALES_MANAGER_PERMISSION_CODES
        assert code not in ORG_MEMBER_PERMISSION_CODES

    expected_rep_3b = {
        "procurement:requisitions:read",
        "procurement:requisitions:create",
        "procurement:requisitions:update",
        "procurement:requisitions:submit",
    }
    assert expected_rep_3b.issubset(SALES_REP_PERMISSION_CODES)
    for forbidden in expected_3b_codes - expected_rep_3b:
        assert forbidden not in SALES_REP_PERMISSION_CODES

    expected_ro_3b = {
        "procurement:suppliers:read",
        "procurement:requisitions:read",
        "procurement:requisitions:read_all",
        "procurement:orders:read",
        "procurement:orders:read_all",
        "procurement:receipts:read",
    }
    assert expected_ro_3b.issubset(READ_ONLY_PERMISSION_CODES)
    for forbidden in expected_3b_codes - expected_ro_3b:
        assert forbidden not in READ_ONLY_PERMISSION_CODES


@pytest.mark.asyncio
async def test_existing_org_3b_rbac_backfill_is_idempotent() -> None:
    """Existing 3A org receives all 3B permissions idempotently while custom roles stay intact."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            pre_3b_specs = (
                PHASE1_PERMISSIONS
                + CRM_2A_PERMISSIONS
                + CRM_2B_PERMISSIONS
                + CRM_2C_PERMISSIONS
                + CRM_2D_PERMISSIONS
                + SALES_2E_PERMISSIONS
                + INVENTORY_3A_PERMISSIONS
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
                    for spec in pre_3b_specs
                ]
            )
            await db.flush()
            assert await procurement_permissions_present(db) is False

            admin_user = User(email="admin-3b@example.com", password_hash="$argon2id$stub")
            rep_user = User(email="rep-3b@example.com", password_hash="$argon2id$stub")
            ro_user = User(email="ro-3b@example.com", password_hash="$argon2id$stub")
            org = Organization(name="Existing 3A Org", slug="existing-3a-org")
            db.add_all([admin_user, rep_user, ro_user, org])
            await db.flush()

            admin_mem = OrganizationMembership(
                tenant_id=org.id,
                user_id=admin_user.id,
                status=MembershipStatus.ACTIVE.value,
                is_default=True,
            )
            rep_mem = OrganizationMembership(
                tenant_id=org.id,
                user_id=rep_user.id,
                status=MembershipStatus.ACTIVE.value,
                is_default=True,
            )
            ro_mem = OrganizationMembership(
                tenant_id=org.id,
                user_id=ro_user.id,
                status=MembershipStatus.ACTIVE.value,
                is_default=True,
            )
            admin_role = Role(
                tenant_id=org.id,
                name="Organization Admin",
                slug="organization_admin",
                is_system=True,
            )
            rep_role = Role(
                tenant_id=org.id,
                name="Sales Rep",
                slug="sales_rep",
                is_system=True,
            )
            ro_role = Role(
                tenant_id=org.id,
                name="Read-Only",
                slug="read_only",
                is_system=True,
            )
            custom_role = Role(
                tenant_id=org.id,
                name="Custom Buyer",
                slug="custom_buyer",
                is_system=False,
            )
            db.add_all([admin_mem, rep_mem, ro_mem, admin_role, rep_role, ro_role, custom_role])
            await db.flush()
            db.add_all(
                [
                    MembershipRoleAssignment(
                        tenant_id=org.id, membership_id=admin_mem.id, role_id=admin_role.id
                    ),
                    MembershipRoleAssignment(
                        tenant_id=org.id, membership_id=rep_mem.id, role_id=rep_role.id
                    ),
                    MembershipRoleAssignment(
                        tenant_id=org.id, membership_id=ro_mem.id, role_id=ro_role.id
                    ),
                ]
            )
            await db.commit()

        async with factory() as db:
            first = await backfill_organization_rbac_3b(db, tenant_id=org.id)
            assert first["roles_created"] == 1  # sales_manager provisioned
            assert await procurement_permissions_present(db) is True
            assert first["grants_added"] >= len(PROCUREMENT_3B_PERMISSIONS)
            await db.commit()

        async with factory() as db:
            second = await backfill_organization_rbac_3b(db, tenant_id=org.id)
            assert second == {"roles_created": 0, "grants_added": 0}

            _, admin_perms = await get_membership_effective_permissions(
                db, tenant_id=org.id, membership_id=admin_mem.id
            )
            _, rep_perms = await get_membership_effective_permissions(
                db, tenant_id=org.id, membership_id=rep_mem.id
            )
            _, ro_perms = await get_membership_effective_permissions(
                db, tenant_id=org.id, membership_id=ro_mem.id
            )
            assert "procurement:suppliers:manage" in admin_perms
            assert "procurement:receipts:reverse" in admin_perms
            assert "procurement:requisitions:submit" in rep_perms
            assert "procurement:requisitions:approve" not in rep_perms
            assert "procurement:orders:read_all" in ro_perms
            assert "procurement:orders:export" not in ro_perms
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_3b_backfill_rejects_custom_role_hijacking_system_slug() -> None:
    """Backfill fails cleanly when a non-system role occupies a canonical system role slug."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            org = Organization(name="Conflict Org 3B", slug="conflict-org-3b")
            db.add(org)
            await db.flush()
            db.add(
                Role(
                    tenant_id=org.id,
                    name="Custom Sales Manager",
                    slug="sales_manager",
                    is_system=False,
                )
            )
            await db.commit()

        async with factory() as db:
            with pytest.raises(ConflictError):
                await backfill_organization_rbac_3b(db, tenant_id=org.id)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_3b_backfill_cli_validates_mutually_exclusive_modes() -> None:
    with pytest.raises(BackfillError):
        await run_backfill()
    with pytest.raises(BackfillError):
        await run_backfill(catalog_only=True, all_orgs=True)
