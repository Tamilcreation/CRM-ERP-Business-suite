"""Tests for Sub-Phase 3A Inventory RBAC permissions, role mappings, readiness, and backfill."""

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
    INVENTORY_3A_PERMISSION_CODES,
    INVENTORY_3A_PERMISSIONS,
    ORG_ADMIN_PERMISSION_CODES,
    ORG_MEMBER_PERMISSION_CODES,
    PHASE1_PERMISSIONS,
    READ_ONLY_PERMISSION_CODES,
    SALES_2E_PERMISSIONS,
    SALES_MANAGER_PERMISSION_CODES,
    SALES_REP_PERMISSION_CODES,
)
from app.modules.rbac.models import MembershipRoleAssignment, Permission, Role
from app.modules.rbac.service import (
    backfill_organization_rbac_3a,
    get_membership_effective_permissions,
    inventory_permissions_present,
)
from app.modules.users.models import MembershipStatus, OrganizationMembership, User
from app.scripts.backfill_crm_2b import BackfillError
from app.scripts.backfill_inventory_3a import run_backfill
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


def test_inventory_3a_permission_catalog_and_role_grants() -> None:
    """Verify exact 3A permission catalog and Admin/Manager/Rep/Read-Only separation."""
    expected_3a_codes = {
        "inventory:warehouses:read",
        "inventory:warehouses:manage",
        "inventory:stock:read",
        "inventory:stock:adjust",
        "inventory:stock:export",
        "inventory:transfers:read",
        "inventory:transfers:create",
        "inventory:transfers:dispatch",
        "inventory:transfers:receive",
        "inventory:transfers:cancel",
        "inventory:reservations:read",
        "inventory:reservations:manage",
    }
    assert {spec.code for spec in INVENTORY_3A_PERMISSIONS} == expected_3a_codes
    assert INVENTORY_3A_PERMISSION_CODES == expected_3a_codes
    assert all(spec.module == "inventory" for spec in INVENTORY_3A_PERMISSIONS)

    for code in expected_3a_codes:
        assert code in ORG_ADMIN_PERMISSION_CODES
        assert code in SALES_MANAGER_PERMISSION_CODES
        assert code not in ORG_MEMBER_PERMISSION_CODES

    expected_rep_3a = {
        "inventory:warehouses:read",
        "inventory:stock:read",
        "inventory:reservations:read",
    }
    assert expected_rep_3a.issubset(SALES_REP_PERMISSION_CODES)
    for forbidden in expected_3a_codes - expected_rep_3a:
        assert forbidden not in SALES_REP_PERMISSION_CODES

    expected_ro_3a = {
        "inventory:warehouses:read",
        "inventory:stock:read",
        "inventory:transfers:read",
        "inventory:reservations:read",
    }
    assert expected_ro_3a.issubset(READ_ONLY_PERMISSION_CODES)
    for forbidden in expected_3a_codes - expected_ro_3a:
        assert forbidden not in READ_ONLY_PERMISSION_CODES


@pytest.mark.asyncio
async def test_existing_org_3a_rbac_backfill_is_idempotent() -> None:
    """Existing 2E org receives all 3A permissions idempotently while custom roles stay intact."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            pre_3a_specs = (
                PHASE1_PERMISSIONS
                + CRM_2A_PERMISSIONS
                + CRM_2B_PERMISSIONS
                + CRM_2C_PERMISSIONS
                + CRM_2D_PERMISSIONS
                + SALES_2E_PERMISSIONS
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
                    for spec in pre_3a_specs
                ]
            )
            await db.flush()
            assert await inventory_permissions_present(db) is False

            admin_user = User(email="admin-3a@example.com", password_hash="$argon2id$stub")
            rep_user = User(email="rep-3a@example.com", password_hash="$argon2id$stub")
            ro_user = User(email="ro-3a@example.com", password_hash="$argon2id$stub")
            org = Organization(name="Existing 2E Org", slug="existing-2e-org")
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
                name="Custom Auditor",
                slug="custom_auditor",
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
            first = await backfill_organization_rbac_3a(db, tenant_id=org.id)
            assert first["roles_created"] == 1  # sales_manager provisioned
            assert await inventory_permissions_present(db) is True
            assert first["grants_added"] >= len(INVENTORY_3A_PERMISSIONS)
            await db.commit()

        async with factory() as db:
            second = await backfill_organization_rbac_3a(db, tenant_id=org.id)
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
            assert "inventory:warehouses:manage" in admin_perms
            assert "inventory:stock:export" in admin_perms
            assert "inventory:stock:read" in rep_perms
            assert "inventory:stock:adjust" not in rep_perms
            assert "inventory:transfers:read" in ro_perms
            assert "inventory:stock:export" not in ro_perms
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_3a_backfill_rejects_custom_role_hijacking_system_slug() -> None:
    """Backfill fails cleanly when a non-system role occupies a canonical system role slug."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            org = Organization(name="Conflict Org 3A", slug="conflict-org-3a")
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
                await backfill_organization_rbac_3a(db, tenant_id=org.id)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_3a_backfill_cli_validates_mutually_exclusive_modes() -> None:
    with pytest.raises(BackfillError):
        await run_backfill()
    with pytest.raises(BackfillError):
        await run_backfill(catalog_only=True, all_orgs=True)


def test_every_inventory_route_required_permission_exists_in_catalog() -> None:
    """Assert every Inventory 3A route and service permission requirement is in ALL_PERMISSIONS."""
    import inspect
    import re
    from pathlib import Path

    from app.modules.inventory.router import router as inventory_router
    from app.modules.rbac.catalog import ALL_PERMISSIONS
    from fastapi.routing import APIRoute

    catalog_codes = {spec.code for spec in ALL_PERMISSIONS}

    def _extract_dep_permissions(dep: object) -> set[str]:
        found: set[str] = set()
        call = getattr(dep, "call", None)
        if call is not None:
            cv = inspect.getclosurevars(call)
            for vals in (cv.nonlocals, cv.globals):
                for key, val in vals.items():
                    if key == "permission_code" and isinstance(val, str):
                        found.add(val)
                    elif key == "permission_codes" and isinstance(
                        val, (tuple, list, set, frozenset)
                    ):
                        found.update(str(item) for item in val)
        for sub in getattr(dep, "dependencies", []):
            found.update(_extract_dep_permissions(sub))
        return found

    inv_routes = [r for r in inventory_router.routes if isinstance(r, APIRoute)]
    assert len(inv_routes) == 21

    for route in inv_routes:
        perms: set[str] = set()
        for dep in route.dependant.dependencies:
            perms.update(_extract_dep_permissions(dep))
        assert perms, f"Route {route.methods} {route.path} missing permission check"
        assert perms.issubset(catalog_codes), (
            f"Route {route.path} references unknown permissions: {perms - catalog_codes}"
        )

    inv_dir = Path(__file__).resolve().parents[1] / "app" / "modules" / "inventory"
    for py_file in inv_dir.glob("*.py"):
        text_src = py_file.read_text(encoding="utf-8")
        for code in re.findall(r'"(inventory:[a-z_]+:[a-z_]+)"', text_src):
            assert code in catalog_codes, f"{py_file.name} references unknown permission {code}"
