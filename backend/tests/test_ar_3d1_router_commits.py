"""Regression tests verifying AR 3D-1 mutating HTTP endpoints commit DB transactions.

Reproduces live QA P0 bug: `get_db_session()` does not auto-commit, so omitting
`await session.commit()` in `ar/router.py` caused POST/PATCH/DELETE handlers to
return 200/201/204 while silently rolling back all writes.
"""

from __future__ import annotations

import uuid
from datetime import date

import pytest
from app.common.models import Base
from app.core.database import get_db_session
from app.core.security import require_csrf_protection
from app.main import create_app
from app.modules.authentication.dependencies import (
    TenantPrincipalContext,
    require_active_organization,
)
from app.modules.crm.models import CrmAccount
from app.modules.finance.coa_service import initialize_finance
from app.modules.finance.schemas import FinanceInitializeRequest
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.rbac.catalog import ALL_PERMISSIONS
from app.modules.users.models import OrganizationMembership, User
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


@pytest.mark.asyncio
async def test_ar_router_mutations_persist_across_sessions() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    async with factory.begin() as db:
        u = User(id=uuid.uuid4(), email="ar-commit@test.local", password_hash="$x")
        org = Organization(id=uuid.uuid4(), name="Commit Test", slug="commit-test")
        db.add_all([u, org])
        await db.flush()
        db.add(OrganizationSetting(tenant_id=org.id, default_currency="INR"))
        m = OrganizationMembership(tenant_id=org.id, user_id=u.id, status="active")
        db.add(m)
        await db.flush()
        principal = TenantPrincipalContext(
            user_id=u.id,
            email=u.email,
            session_id=uuid.uuid4(),
            active_organization_id=org.id,
            membership_id=m.id,
            permissions=frozenset(spec.code for spec in ALL_PERMISSIONS),
        )
        await initialize_finance(
            db,
            principal=principal,
            payload=FinanceInitializeRequest(
                functional_currency="INR",
                fiscal_year_start_month=4,
                initial_fiscal_year_start_year=2026,
            ),
            idempotency_key=f"init-{org.id}",
        )
        buyer = CrmAccount(
            id=uuid.uuid4(),
            tenant_id=org.id,
            name="Buyer Co",
            currency="INR",
            tax_registration_type="unregistered",
        )
        db.add(buyer)
        await db.flush()

    app = create_app()

    async def _override_session():  # type: ignore[no-untyped-def]
        async with factory() as s:
            try:
                yield s
            except Exception:
                await s.rollback()
                raise

    async def _override_org() -> TenantPrincipalContext:
        return principal

    async def _noop_csrf() -> None:
        return None

    app.dependency_overrides[get_db_session] = _override_session
    app.dependency_overrides[require_csrf_protection] = _noop_csrf
    app.dependency_overrides[require_active_organization] = _override_org

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            r_tr = await client.post(
                "/api/v1/finance/tax-rates",
                json={
                    "code": "ZERO",
                    "name": "Zero test",
                    "tax_regime": "exempt",
                    "rate_pct": "0.000",
                    "effective_from": str(date(2026, 4, 1)),
                },
                headers={"Idempotency-Key": "commit-tr-1"},
            )
            assert r_tr.status_code == 201, r_tr.text
            tr_id = r_tr.json()["id"]

            # Second independent request MUST see the committed row!
            r_list = await client.get("/api/v1/finance/tax-rates")
            assert r_list.status_code == 200
            assert any(item["id"] == tr_id for item in r_list.json()["items"]), (
                "Created tax rate was NOT committed to the database!"
            )

            # Create invoice draft and verify persistence in next request
            r_inv = await client.post(
                "/api/v1/finance/invoices",
                json={
                    "crm_account_id": str(buyer.id),
                    "invoice_date": "2026-04-10",
                    "due_date": "2026-04-30",
                    "lines": [
                        {
                            "description": "Persist check",
                            "product_type": "service",
                            "tax_rate_id": tr_id,
                            "quantity": "1",
                            "unit_price": "10.00",
                        }
                    ],
                },
                headers={"Idempotency-Key": "commit-inv-1"},
            )
            assert r_inv.status_code == 201, r_inv.text
            inv_id = r_inv.json()["id"]

            r_get = await client.get(f"/api/v1/finance/invoices/{inv_id}")
            assert r_get.status_code == 200, "Created AR invoice was NOT committed!"

            # Delete draft and verify deletion commits
            r_del = await client.delete(
                f"/api/v1/finance/invoices/{inv_id}", params={"expected_version": 1}
            )
            assert r_del.status_code == 204
            r_get2 = await client.get(f"/api/v1/finance/invoices/{inv_id}")
            assert r_get2.status_code == 404, "Deleted AR invoice delete was NOT committed!"
    finally:
        await engine.dispose()
