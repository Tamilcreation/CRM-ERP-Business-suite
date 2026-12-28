"""Phase 3D-3b Supplier Payments RBAC, readiness, and 1410 COA backfill tests."""

from __future__ import annotations

import uuid

import pytest
from app.common.models import Base
from app.modules.finance.coa_service import initialize_finance
from app.modules.finance.models import AccountType, FinAccount, NormalBalance
from app.modules.finance.schemas import FinanceInitializeRequest
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.rbac.catalog import (
    ALL_PERMISSIONS,
    ORG_ADMIN_PERMISSION_CODES,
    READ_ONLY_PERMISSION_CODES,
    SALES_MANAGER_PERMISSION_CODES,
    SALES_REP_PERMISSION_CODES,
    SUPPLIER_PAYMENTS_3D3B_PERMISSION_CODES,
    SUPPLIER_PAYMENTS_3D3B_PERMISSIONS,
)
from app.modules.rbac.models import Role
from app.modules.rbac.service import (
    backfill_organization_rbac_3d3b,
    bootstrap_organization_roles,
    ensure_permissions_seeded,
    supplier_payments_permissions_present,
)
from app.modules.users.models import OrganizationMembership, User
from app.scripts.backfill_supplier_payments_3d3b import backfill_supplier_payments_coa_accounts
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


def test_supplier_payments_3d3b_permission_catalog_admin_only() -> None:
    assert len(SUPPLIER_PAYMENTS_3D3B_PERMISSIONS) == 10
    assert len(SUPPLIER_PAYMENTS_3D3B_PERMISSION_CODES) == 10
    all_codes = {p.code for p in ALL_PERMISSIONS}
    assert SUPPLIER_PAYMENTS_3D3B_PERMISSION_CODES.issubset(all_codes)
    assert SUPPLIER_PAYMENTS_3D3B_PERMISSION_CODES.issubset(set(ORG_ADMIN_PERMISSION_CODES))
    assert not SUPPLIER_PAYMENTS_3D3B_PERMISSION_CODES.intersection(SALES_MANAGER_PERMISSION_CODES)
    assert not SUPPLIER_PAYMENTS_3D3B_PERMISSION_CODES.intersection(SALES_REP_PERMISSION_CODES)
    assert not SUPPLIER_PAYMENTS_3D3B_PERMISSION_CODES.intersection(READ_ONLY_PERMISSION_CODES)


@pytest.mark.asyncio
async def test_3d3b_backfill_idempotent_and_reports_1410_collision() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)
    try:
        async with factory.begin() as db:
            u = User(id=uuid.uuid4(), email="a@3d3b.com", password_hash="$x")
            org_ok = Organization(id=uuid.uuid4(), name="Org OK", slug="org-ok")
            org_col = Organization(id=uuid.uuid4(), name="Org Col", slug="org-col")
            db.add_all([u, org_ok, org_col])
            await db.flush()
            db.add_all(
                [
                    OrganizationSetting(tenant_id=org_ok.id, default_currency="INR"),
                    OrganizationSetting(tenant_id=org_col.id, default_currency="INR"),
                ]
            )
            m_ok = OrganizationMembership(tenant_id=org_ok.id, user_id=u.id, status="active")
            m_col = OrganizationMembership(tenant_id=org_col.id, user_id=u.id, status="active")
            db.add_all([m_ok, m_col])
            await db.flush()
            from app.modules.authentication.dependencies import TenantPrincipalContext

            perms = frozenset(p.code for p in ALL_PERMISSIONS)
            for oid, mid in ((org_ok.id, m_ok.id), (org_col.id, m_col.id)):
                p_ctx = TenantPrincipalContext(
                    user_id=u.id,
                    email=u.email,
                    session_id=uuid.uuid4(),
                    active_organization_id=oid,
                    membership_id=mid,
                    permissions=perms,
                )
                await initialize_finance(
                    db,
                    principal=p_ctx,
                    payload=FinanceInitializeRequest(
                        functional_currency="INR",
                        fiscal_year_start_month=1,
                        initial_fiscal_year_start_year=2026,
                    ),
                    idempotency_key=f"init-{oid}",
                )
            assert await supplier_payments_permissions_present(db) is False
            await ensure_permissions_seeded(db)
            assert await supplier_payments_permissions_present(db) is True

            # Simulate pre-3D-3b org by removing the 10 3D-3b grants, then backfill twice
            from app.modules.rbac.models import Permission, RolePermission
            from sqlalchemy import delete

            await bootstrap_organization_roles(db, tenant_id=org_ok.id, actor_user_id=u.id)
            p_ids = list(
                (
                    await db.scalars(
                        select(Permission.id).where(
                            Permission.code.in_(SUPPLIER_PAYMENTS_3D3B_PERMISSION_CODES)
                        )
                    )
                ).all()
            )
            await db.execute(
                delete(RolePermission).where(
                    RolePermission.tenant_id == org_ok.id,
                    RolePermission.permission_id.in_(p_ids),
                )
            )
            await db.flush()
            r1 = await backfill_organization_rbac_3d3b(db, tenant_id=org_ok.id)
            assert r1["grants_added"] == 10
            r2 = await backfill_organization_rbac_3d3b(db, tenant_id=org_ok.id)
            assert r2["grants_added"] == 0
            roles = list(
                (await db.execute(select(Role).where(Role.tenant_id == org_ok.id))).scalars().all()
            )
            assert "organization_admin" in {r.slug for r in roles}

            # Drop 1410 on org_ok to test backfill adds it; replace on org_col to test collision
            adv_ok = await db.scalar(
                select(FinAccount).where(
                    FinAccount.tenant_id == org_ok.id,
                    FinAccount.account_subtype == "supplier_advances",
                )
            )
            assert adv_ok is not None
            await db.delete(adv_ok)
            await db.flush()

            added1, col1 = await backfill_supplier_payments_coa_accounts(db, tenant_id=org_ok.id)
            assert added1 == 1 and col1 == []
            added2, col2 = await backfill_supplier_payments_coa_accounts(db, tenant_id=org_ok.id)
            assert added2 == 0 and col2 == []

            adv_col = await db.scalar(
                select(FinAccount).where(
                    FinAccount.tenant_id == org_col.id,
                    FinAccount.account_subtype == "supplier_advances",
                )
            )
            assert adv_col is not None
            await db.delete(adv_col)
            await db.flush()
            db.add(
                FinAccount(
                    tenant_id=org_col.id,
                    code="1410",
                    name="Custom Prepayment",
                    account_type=AccountType.ASSET.value,
                    account_subtype="custom_prepaid",
                    normal_balance=NormalBalance.DEBIT.value,
                    is_group=False,
                    is_contra=False,
                    is_system=False,
                    is_active=True,
                    version=1,
                )
            )
            await db.flush()
            added_c, col_c = await backfill_supplier_payments_coa_accounts(db, tenant_id=org_col.id)
            assert added_c == 0 and len(col_c) == 1
            assert "1410" in col_c[0]
            custom_still = await db.scalar(
                select(FinAccount).where(
                    FinAccount.tenant_id == org_col.id, FinAccount.code == "1410"
                )
            )
            assert custom_still is not None and custom_still.name == "Custom Prepayment"
    finally:
        await engine.dispose()
