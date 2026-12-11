"""Tests for Sub-Phase 2B RBAC permissions, default role mappings, and idempotent backfill."""

import uuid

import pytest
from app.common.models import Base
from app.modules.organizations.models import Organization
from app.modules.rbac.catalog import (
    CRM_2A_PERMISSIONS,
    CRM_2B_PERMISSIONS,
    ORG_ADMIN_PERMISSION_CODES,
    PHASE1_PERMISSIONS,
    READ_ONLY_PERMISSION_CODES,
    SALES_MANAGER_PERMISSION_CODES,
    SALES_REP_PERMISSION_CODES,
)
from app.modules.rbac.models import MembershipRoleAssignment, Permission, Role
from app.modules.rbac.service import (
    backfill_organization_rbac_2b,
    get_membership_effective_permissions,
)
from app.modules.users.models import MembershipStatus, OrganizationMembership, User
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


def test_crm_2b_permission_catalog_and_role_grants() -> None:
    """Verify exact 2B permission catalog and close/reopen/export separation."""
    expected_2b_codes = {
        "crm:pipelines:manage",
        "crm:deals:read",
        "crm:deals:read_all",
        "crm:deals:create",
        "crm:deals:update",
        "crm:deals:delete",
        "crm:deals:assign",
        "crm:deals:move_stage",
        "crm:deals:close",
        "crm:deals:reopen",
        "crm:deals:export",
    }
    assert {spec.code for spec in CRM_2B_PERMISSIONS} == expected_2b_codes

    # Admin & Sales Manager get full 2B set including reopen and export
    for code in expected_2b_codes:
        assert code in ORG_ADMIN_PERMISSION_CODES
        assert code in SALES_MANAGER_PERMISSION_CODES

    # Sales Rep can read, create, update, move open stages, and close own deals
    # (never reopen, export, assign, delete, read_all, or manage pipelines)
    assert {
        "crm:deals:read",
        "crm:deals:create",
        "crm:deals:update",
        "crm:deals:move_stage",
        "crm:deals:close",
    }.issubset(SALES_REP_PERMISSION_CODES)
    for forbidden in (
        "crm:deals:read_all",
        "crm:deals:delete",
        "crm:deals:assign",
        "crm:deals:reopen",
        "crm:deals:export",
        "crm:pipelines:manage",
    ):
        assert forbidden not in SALES_REP_PERMISSION_CODES

    # Read-Only gets read + read_all only
    assert "crm:deals:read" in READ_ONLY_PERMISSION_CODES
    assert "crm:deals:read_all" in READ_ONLY_PERMISSION_CODES
    assert "crm:deals:close" not in READ_ONLY_PERMISSION_CODES
    assert "crm:deals:reopen" not in READ_ONLY_PERMISSION_CODES
    assert "crm:deals:export" not in READ_ONLY_PERMISSION_CODES


@pytest.mark.asyncio
async def test_existing_org_2b_rbac_backfill_is_idempotent() -> None:
    """Existing 2A organization receives all 2B permissions across system roles idempotently."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            # Pre-populate only Phase 1 + 2A permissions (simulating pre-2B database)
            pre_2b_perms: list[Permission] = []
            for spec in PHASE1_PERMISSIONS + CRM_2A_PERMISSIONS:
                p = Permission(
                    id=uuid.uuid5(uuid.NAMESPACE_DNS, f"business-suite.perm.{spec.code}"),
                    code=spec.code,
                    module=spec.module,
                    resource=spec.resource,
                    action=spec.action,
                    description=spec.description,
                )
                pre_2b_perms.append(p)
            db.add_all(pre_2b_perms)

            admin_user = User(email="admin-2b@example.com", password_hash="$argon2id$stub")
            rep_user = User(email="rep-2b@example.com", password_hash="$argon2id$stub")
            org = Organization(name="Existing 2A Org", slug="existing-2a-org")
            db.add_all([admin_user, rep_user, org])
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
            db.add_all([admin_mem, rep_mem, admin_role, rep_role])
            await db.flush()

            db.add_all(
                [
                    MembershipRoleAssignment(
                        tenant_id=org.id, membership_id=admin_mem.id, role_id=admin_role.id
                    ),
                    MembershipRoleAssignment(
                        tenant_id=org.id, membership_id=rep_mem.id, role_id=rep_role.id
                    ),
                ]
            )
            await db.commit()

        async with factory() as db:
            first = await backfill_organization_rbac_2b(
                db, tenant_id=org.id, actor_user_id=admin_user.id
            )
            assert first["roles_created"] == 2  # sales_manager, read_only
            assert first["grants_added"] > len(CRM_2B_PERMISSIONS)
            await db.commit()

        async with factory() as db:
            second = await backfill_organization_rbac_2b(
                db, tenant_id=org.id, actor_user_id=admin_user.id
            )
            assert second == {"roles_created": 0, "grants_added": 0}

            _, admin_perms = await get_membership_effective_permissions(
                db, tenant_id=org.id, membership_id=admin_mem.id
            )
            _, rep_perms = await get_membership_effective_permissions(
                db, tenant_id=org.id, membership_id=rep_mem.id
            )
            assert "crm:deals:reopen" in admin_perms
            assert "crm:deals:export" in admin_perms
            assert "crm:deals:close" in rep_perms
            assert "crm:deals:reopen" not in rep_perms
            assert "crm:deals:export" not in rep_perms
    finally:
        await engine.dispose()
