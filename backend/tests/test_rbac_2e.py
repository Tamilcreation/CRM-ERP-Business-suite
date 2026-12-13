"""Tests for Sub-Phase 2E RBAC permissions, role mappings, readiness check, and backfill."""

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
    ORG_ADMIN_PERMISSION_CODES,
    ORG_MEMBER_PERMISSION_CODES,
    PHASE1_PERMISSIONS,
    READ_ONLY_PERMISSION_CODES,
    SALES_2E_PERMISSION_CODES,
    SALES_2E_PERMISSIONS,
    SALES_MANAGER_PERMISSION_CODES,
    SALES_REP_PERMISSION_CODES,
)
from app.modules.rbac.models import MembershipRoleAssignment, Permission, Role
from app.modules.rbac.service import (
    backfill_organization_rbac_2e,
    get_membership_effective_permissions,
    sales_permissions_present,
)
from app.modules.users.models import MembershipStatus, OrganizationMembership, User
from app.scripts.backfill_crm_2b import BackfillError
from app.scripts.backfill_sales_2e import run_backfill
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


def test_sales_2e_permission_catalog_and_role_grants() -> None:
    """Verify exact 2E permission catalog and Admin/Manager/Rep/Read-Only separation."""
    expected_2e_codes = {
        "sales:products:read",
        "sales:products:manage",
        "sales:price_books:read",
        "sales:price_books:manage",
        "sales:quotations:read",
        "sales:quotations:read_all",
        "sales:quotations:create",
        "sales:quotations:update",
        "sales:quotations:send",
        "sales:quotations:accept",
        "sales:quotations:reject",
        "sales:quotations:assign",
        "sales:quotations:override_price",
        "sales:quotations:delete",
        "sales:orders:read",
        "sales:orders:read_all",
        "sales:orders:create",
        "sales:orders:update",
        "sales:orders:confirm",
        "sales:orders:cancel",
        "sales:orders:assign",
        "sales:orders:handoff_invoice",
        "sales:orders:delete",
    }
    assert {spec.code for spec in SALES_2E_PERMISSIONS} == expected_2e_codes
    assert SALES_2E_PERMISSION_CODES == expected_2e_codes
    assert all(spec.module == "sales" for spec in SALES_2E_PERMISSIONS)

    for code in expected_2e_codes:
        assert code in ORG_ADMIN_PERMISSION_CODES
        assert code in SALES_MANAGER_PERMISSION_CODES
        assert code not in ORG_MEMBER_PERMISSION_CODES

    expected_rep_2e = {
        "sales:products:read",
        "sales:price_books:read",
        "sales:quotations:read",
        "sales:quotations:create",
        "sales:quotations:update",
        "sales:quotations:send",
        "sales:orders:read",
        "sales:orders:create",
        "sales:orders:update",
    }
    assert expected_rep_2e.issubset(SALES_REP_PERMISSION_CODES)
    for forbidden in expected_2e_codes - expected_rep_2e:
        assert forbidden not in SALES_REP_PERMISSION_CODES

    expected_ro_2e = {
        "sales:products:read",
        "sales:price_books:read",
        "sales:quotations:read",
        "sales:quotations:read_all",
        "sales:orders:read",
        "sales:orders:read_all",
    }
    assert expected_ro_2e.issubset(READ_ONLY_PERMISSION_CODES)
    for forbidden in expected_2e_codes - expected_ro_2e:
        assert forbidden not in READ_ONLY_PERMISSION_CODES

    # Verified Read-Only CRM parent visibility prerequisites remain granted.
    for crm_prereq in (
        "crm:accounts:read",
        "crm:accounts:read_all",
        "crm:contacts:read",
        "crm:contacts:read_all",
        "crm:deals:read",
        "crm:deals:read_all",
    ):
        assert crm_prereq in READ_ONLY_PERMISSION_CODES


@pytest.mark.asyncio
async def test_existing_org_2e_rbac_backfill_is_idempotent() -> None:
    """Existing 2D org receives all 2E permissions idempotently while custom roles stay intact."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            pre_2e_specs = (
                PHASE1_PERMISSIONS
                + CRM_2A_PERMISSIONS
                + CRM_2B_PERMISSIONS
                + CRM_2C_PERMISSIONS
                + CRM_2D_PERMISSIONS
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
                    for spec in pre_2e_specs
                ]
            )
            await db.flush()
            assert await sales_permissions_present(db) is False

            admin_user = User(email="admin-2e@example.com", password_hash="$argon2id$stub")
            rep_user = User(email="rep-2e@example.com", password_hash="$argon2id$stub")
            ro_user = User(email="ro-2e@example.com", password_hash="$argon2id$stub")
            org = Organization(name="Existing 2D Org", slug="existing-2d-org")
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
            first = await backfill_organization_rbac_2e(db, tenant_id=org.id)
            assert first["roles_created"] == 1  # sales_manager provisioned
            assert await sales_permissions_present(db) is True
            assert first["grants_added"] >= len(SALES_2E_PERMISSIONS)
            await db.commit()

        async with factory() as db:
            second = await backfill_organization_rbac_2e(db, tenant_id=org.id)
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
            assert "sales:quotations:override_price" in admin_perms
            assert "sales:orders:handoff_invoice" in admin_perms
            assert "sales:quotations:send" in rep_perms
            assert "sales:quotations:override_price" not in rep_perms
            assert "sales:quotations:accept" not in rep_perms
            assert "sales:orders:confirm" not in rep_perms
            assert "sales:orders:read_all" in ro_perms
            assert "sales:orders:create" not in ro_perms
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_2e_backfill_rejects_custom_role_hijacking_system_slug() -> None:
    """Backfill fails cleanly when a non-system role occupies a canonical Sales role slug."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            org = Organization(name="Conflict Org", slug="conflict-org")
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
                await backfill_organization_rbac_2e(db, tenant_id=org.id)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_backfill_cli_validates_mutually_exclusive_modes() -> None:
    with pytest.raises(BackfillError):
        await run_backfill()
    with pytest.raises(BackfillError):
        await run_backfill(catalog_only=True, all_orgs=True)


def test_every_sales_route_required_permission_exists_in_catalog() -> None:
    """Assert every Sales 2E route and service permission requirement exists in ALL_PERMISSIONS."""
    import inspect
    import re
    from pathlib import Path

    from app.modules.crm.router import router as crm_router
    from app.modules.rbac.catalog import ALL_PERMISSIONS
    from app.modules.sales.router import router as sales_router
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
            src = inspect.getsource(call)
            found.update(re.findall(r'"((?:sales|crm):[a-z_]+:[a-z_]+)"', src))
        for sub in getattr(dep, "dependencies", []):
            found.update(_extract_dep_permissions(sub))
        return found

    sales_routes = [
        *[r for r in sales_router.routes if isinstance(r, APIRoute)],
        *[
            r
            for r in crm_router.routes
            if isinstance(r, APIRoute) and "/deals/{deal_id}/lines" in r.path
        ],
    ]
    assert len(sales_routes) == 44

    for route in sales_routes:
        perms: set[str] = set()
        for dep in route.dependant.dependencies:
            perms.update(_extract_dep_permissions(dep))
        if route.path == "/sales/ownership/reassign":
            # Permission checked dynamically inside ownership_service by entity_type
            assert perms == set()
        else:
            assert perms, f"Route {route.methods} {route.path} missing permission check"
            assert perms.issubset(catalog_codes), (
                f"Route {route.path} references unknown permissions: {perms - catalog_codes}"
            )

    # Also verify every permission string literal anywhere in app/modules/sales/*.py is in catalog
    sales_dir = Path(__file__).resolve().parents[1] / "app" / "modules" / "sales"
    for py_file in sales_dir.glob("*.py"):
        text_src = py_file.read_text(encoding="utf-8")
        for code in re.findall(r'"((?:sales|crm):[a-z_]+:[a-z_]+)"', text_src):
            assert code in catalog_codes, f"{py_file.name} references unknown permission {code}"
