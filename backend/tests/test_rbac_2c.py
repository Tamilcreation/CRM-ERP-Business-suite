"""Tests for Sub-Phase 2C RBAC permissions, role mappings, and idempotent backfill."""

import uuid

import pytest
from app.common.models import Base
from app.modules.organizations.models import Organization
from app.modules.rbac.catalog import (
    CRM_2A_PERMISSIONS,
    CRM_2B_PERMISSIONS,
    CRM_2C_PERMISSIONS,
    ORG_ADMIN_PERMISSION_CODES,
    PHASE1_PERMISSIONS,
    READ_ONLY_PERMISSION_CODES,
    SALES_MANAGER_PERMISSION_CODES,
    SALES_REP_PERMISSION_CODES,
)
from app.modules.rbac.models import MembershipRoleAssignment, Permission, Role
from app.modules.rbac.service import (
    backfill_organization_rbac_2c,
    get_membership_effective_permissions,
)
from app.modules.users.models import MembershipStatus, OrganizationMembership, User
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


def test_crm_2c_permission_catalog_and_role_grants() -> None:
    """Verify exact 2C permission catalog and role-level separations."""
    expected_2c_codes = {
        "crm:activities:read",
        "crm:activities:create",
        "crm:activities:update",
        "crm:activities:delete",
        "crm:tasks:read",
        "crm:tasks:read_all",
        "crm:tasks:create",
        "crm:tasks:update",
        "crm:tasks:delete",
        "crm:tasks:assign",
        "crm:notes:read",
        "crm:notes:create",
        "crm:notes:update",
        "crm:notes:delete",
    }
    assert {spec.code for spec in CRM_2C_PERMISSIONS} == expected_2c_codes

    # Organization Admin and Sales Manager receive the full 2C set
    for code in expected_2c_codes:
        assert code in ORG_ADMIN_PERMISSION_CODES
        assert code in SALES_MANAGER_PERMISSION_CODES

    # Sales Rep can read, create, and update own items (never read_all/delete/assign)
    expected_rep_2c = {
        "crm:activities:read",
        "crm:activities:create",
        "crm:activities:update",
        "crm:tasks:read",
        "crm:tasks:create",
        "crm:tasks:update",
        "crm:notes:read",
        "crm:notes:create",
        "crm:notes:update",
    }
    assert expected_rep_2c.issubset(SALES_REP_PERMISSION_CODES)
    for forbidden in (
        "crm:activities:delete",
        "crm:tasks:read_all",
        "crm:tasks:delete",
        "crm:tasks:assign",
        "crm:notes:delete",
    ):
        assert forbidden not in SALES_REP_PERMISSION_CODES

    # Read-Only keeps read + tasks:read_all only
    expected_ro_2c = {
        "crm:activities:read",
        "crm:tasks:read",
        "crm:tasks:read_all",
        "crm:notes:read",
    }
    assert expected_ro_2c.issubset(READ_ONLY_PERMISSION_CODES)
    for forbidden in (
        "crm:activities:create",
        "crm:activities:update",
        "crm:activities:delete",
        "crm:tasks:create",
        "crm:tasks:update",
        "crm:tasks:delete",
        "crm:tasks:assign",
        "crm:notes:create",
        "crm:notes:update",
        "crm:notes:delete",
    ):
        assert forbidden not in READ_ONLY_PERMISSION_CODES


@pytest.mark.asyncio
async def test_existing_org_2c_rbac_backfill_is_idempotent() -> None:
    """Existing 2B organization receives all 2C permissions across system roles idempotently."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            # Pre-populate Phase 1 + 2A + 2B permissions (pre-2C DB state)
            pre_2c_perms = [
                Permission(
                    id=uuid.uuid5(uuid.NAMESPACE_DNS, f"business-suite.perm.{spec.code}"),
                    code=spec.code,
                    module=spec.module,
                    resource=spec.resource,
                    action=spec.action,
                    description=spec.description,
                )
                for spec in PHASE1_PERMISSIONS + CRM_2A_PERMISSIONS + CRM_2B_PERMISSIONS
            ]
            db.add_all(pre_2c_perms)

            admin_user = User(email="admin-2c@example.com", password_hash="$argon2id$stub")
            rep_user = User(email="rep-2c@example.com", password_hash="$argon2id$stub")
            ro_user = User(email="ro-2c@example.com", password_hash="$argon2id$stub")
            org = Organization(name="Existing 2B Org", slug="existing-2b-org")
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
            db.add_all([admin_mem, rep_mem, ro_mem, admin_role, rep_role, ro_role])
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
            first = await backfill_organization_rbac_2c(
                db, tenant_id=org.id, actor_user_id=admin_user.id
            )
            assert first["roles_created"] == 1  # sales_manager
            assert first["grants_added"] > len(CRM_2C_PERMISSIONS)
            await db.commit()

        async with factory() as db:
            second = await backfill_organization_rbac_2c(
                db, tenant_id=org.id, actor_user_id=admin_user.id
            )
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
            assert "crm:tasks:assign" in admin_perms
            assert "crm:notes:update" in rep_perms
            assert "crm:notes:delete" not in rep_perms
            assert "crm:tasks:read_all" in ro_perms
            assert "crm:tasks:create" not in ro_perms
    finally:
        await engine.dispose()
