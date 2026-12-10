"""Tests for Sub-Phase 2A permission catalog, default roles, and existing-org backfill."""

import uuid

import pytest
from app.common.models import Base
from app.modules.organizations.models import Organization
from app.modules.rbac.catalog import (
    CRM_2A_PERMISSIONS,
    PHASE1_PERMISSIONS,
    SALES_MANAGER_PERMISSION_CODES,
    SALES_REP_PERMISSION_CODES,
)
from app.modules.rbac.models import MembershipRoleAssignment, Permission, Role, RolePermission
from app.modules.rbac.service import (
    backfill_organization_rbac_2a,
    get_membership_effective_permissions,
)
from app.modules.users.models import MembershipStatus, OrganizationMembership, User
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


@pytest.mark.asyncio
async def test_existing_org_backfill_grants_2a_permissions_idempotently() -> None:
    """Existing Phase 1 org receives 2A permissions and CRM roles without breaking."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            # Seed only Phase 1 permissions initially to simulate pre-2A database
            phase1_perms = []
            for spec in PHASE1_PERMISSIONS:
                p = Permission(
                    id=uuid.uuid5(uuid.NAMESPACE_DNS, f"business-suite.perm.{spec.code}"),
                    code=spec.code,
                    module=spec.module,
                    resource=spec.resource,
                    action=spec.action,
                    description=spec.description,
                )
                phase1_perms.append(p)
            db.add_all(phase1_perms)

            user = User(email="legacy-admin@example.com", password_hash="$argon2id$stub")
            org = Organization(name="Legacy Org", slug="legacy-org")
            db.add_all([user, org])
            await db.flush()

            membership = OrganizationMembership(
                tenant_id=org.id,
                user_id=user.id,
                status=MembershipStatus.ACTIVE.value,
                is_default=True,
            )
            admin_role = Role(
                tenant_id=org.id,
                name="Organization Admin",
                slug="organization_admin",
                is_system=True,
            )
            db.add_all([membership, admin_role])
            await db.flush()

            for p in phase1_perms:
                db.add(RolePermission(tenant_id=org.id, role_id=admin_role.id, permission_id=p.id))
            db.add(
                MembershipRoleAssignment(
                    tenant_id=org.id,
                    membership_id=membership.id,
                    role_id=admin_role.id,
                )
            )
            await db.commit()

        # Run backfill twice -> idempotent
        async with factory() as db:
            first = await backfill_organization_rbac_2a(db, tenant_id=org.id, actor_user_id=user.id)
            assert first["roles_created"] == 3  # sales_manager, sales_rep, read_only
            assert first["grants_added"] > len(CRM_2A_PERMISSIONS)
            await db.commit()

        async with factory() as db:
            second = await backfill_organization_rbac_2a(
                db, tenant_id=org.id, actor_user_id=user.id
            )
            assert second == {"roles_created": 0, "grants_added": 0}

            _roles, effective = await get_membership_effective_permissions(
                db,
                tenant_id=org.id,
                membership_id=membership.id,
            )
            for spec in CRM_2A_PERMISSIONS:
                assert spec.code in effective
            assert "organizations:organization:read" in effective

        assert "crm:leads:export" in SALES_MANAGER_PERMISSION_CODES
        assert "crm:leads:export" not in SALES_REP_PERMISSION_CODES
        assert "crm:leads:claim" in SALES_REP_PERMISSION_CODES
    finally:
        await engine.dispose()
