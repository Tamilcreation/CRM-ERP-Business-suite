"""Live PostgreSQL tests for Phase 3D-2a Inventory-to-GL RLS, triggers, races & backfill.

Executed only when RUN_LIVE_INFRA_TESTS=1 against an isolated PostgreSQL instance.
All runtime queries connect strictly as `app_runtime` (NOBYPASSRLS).
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import date
from decimal import Decimal

import pytest
from app.core.config import get_settings
from app.core.database import set_tenant_context
from app.core.db_target_guard import is_target_guard_required, verify_async_connection_target
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.finance.coa_service import initialize_finance, list_accounts
from app.modules.finance.models import FinAccount, FinNumberSequence
from app.modules.finance.schemas import FinanceInitializeRequest
from app.modules.inventory.models import InvNumberSequence, InvWarehouse
from app.modules.inventory.schemas import StockAdjustmentCreate
from app.modules.inventory.stock_service import create_stock_adjustment
from app.modules.inventory_gl.models import (
    InvGlOpeningSnapshot,
)
from app.modules.inventory_gl.posting import org_today
from app.modules.inventory_gl.schemas import InventoryGlActivateRequest
from app.modules.inventory_gl.service import (
    activate_inventory_gl,
    get_inventory_control_reconciliation,
)
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.rbac.catalog import ALL_PERMISSIONS
from app.modules.sales.models import ProductType, SalesProduct
from app.modules.users.models import OrganizationMembership, User
from app.scripts.backfill_inventory_gl_3d2a import backfill_inventory_gl_coa_accounts
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_INFRA_TESTS") != "1",
    reason="Set RUN_LIVE_INFRA_TESTS=1 to run live PostgreSQL 3D-2a tests.",
)


async def _bootstrap_org(
    factory: async_sessionmaker,  # type: ignore[type-arg]
    *,
    slug_prefix: str,
    currency: str = "INR",
) -> tuple[uuid.UUID, TenantPrincipalContext, OrganizationSetting, InvWarehouse, SalesProduct]:
    async with factory.begin() as db:
        if is_target_guard_required():
            await verify_async_connection_target(await db.connection(), role_kind="runtime")
        org_id = uuid.uuid4()
        await set_tenant_context(db, org_id)
        u = User(
            id=uuid.uuid4(),
            email=f"{slug_prefix}-{uuid.uuid4().hex[:6]}@live.local",
            password_hash="$x",
            status="active",
            is_email_verified=True,
        )
        org = Organization(
            id=org_id,
            name=f"Live {slug_prefix}",
            slug=f"{slug_prefix}-{uuid.uuid4().hex[:8]}",
            status="active",
        )
        db.add_all([u, org])
        await db.flush()
        settings = OrganizationSetting(
            tenant_id=org.id,
            default_currency=currency,
            timezone="UTC",
            allow_self_posting_journal=True,
        )
        m = OrganizationMembership(tenant_id=org.id, user_id=u.id, status="active")
        wh = InvWarehouse(tenant_id=org.id, code="MAIN", name="Main", is_default=True)
        prod = SalesProduct(
            tenant_id=org.id,
            sku=f"SKU-{uuid.uuid4().hex[:6]}",
            name="Live Widget",
            product_type=ProductType.GOOD.value,
            unit_of_measure="unit",
            currency=currency,
            default_unit_price=Decimal("50.00"),
        )
        db.add_all([settings, m, wh, prod])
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
                functional_currency=currency,
                fiscal_year_start_month=1,
                initial_fiscal_year_start_year=date.today().year,
            ),
            idempotency_key=f"init-{org.id}",
        )
        return org.id, principal, settings, wh, prod


@pytest.mark.asyncio
async def test_live_rls_immutable_snapshots_race_and_backfill() -> None:
    url = get_settings().sqlalchemy_database_url
    engine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        org_a, pa, sa, wha, proda = await _bootstrap_org(factory, slug_prefix="invgla")
        org_b, pb, sb, whb, prodb = await _bootstrap_org(factory, slug_prefix="invglb")
        today_a = org_today(sa)

        # 1. Seed pre-cutover stock in Org A, then race activation vs adjustment (A2)
        async with factory.begin() as db:
            await set_tenant_context(db, org_a)
            await create_stock_adjustment(
                db,
                principal=pa,
                payload=StockAdjustmentCreate(
                    warehouse_id=wha.id,
                    product_id=proda.id,
                    movement_type="opening_balance",
                    quantity=Decimal("10.0000"),
                    unit_cost=Decimal("25.0000"),
                    reason="live pre-cutover",
                ),
                idempotency_key=str(uuid.uuid4()),
            )

        async def _do_activate() -> str:
            async with factory.begin() as db:
                await set_tenant_context(db, org_a)
                res = await activate_inventory_gl(
                    db,
                    principal=pa,
                    payload=InventoryGlActivateRequest(cutover_date=today_a),
                    idempotency_key=str(uuid.uuid4()),
                )
                return f"activated:{res.inventory_gl_enabled}"

        async def _do_adjust() -> str:
            async with factory.begin() as db:
                await set_tenant_context(db, org_a)
                await create_stock_adjustment(
                    db,
                    principal=pa,
                    payload=StockAdjustmentCreate(
                        warehouse_id=wha.id,
                        product_id=proda.id,
                        movement_type="adjustment_in",
                        quantity=Decimal("4.0000"),
                        unit_cost=Decimal("30.0000"),
                        reason="live race adj",
                    ),
                    idempotency_key=str(uuid.uuid4()),
                )
                return "adjusted"

        # Serialized cleanly on organization_settings FOR UPDATE vs FOR SHARE -> BOTH succeed
        # AND final reconciliation has EXACT 0.00 variance!
        outcomes = await asyncio.gather(_do_activate(), _do_adjust())
        assert "activated:True" in outcomes and "adjusted" in outcomes

        async with factory.begin() as db:
            await set_tenant_context(db, org_a)
            recon = await get_inventory_control_reconciliation(
                db, principal=pa, as_of_date=today_a
            )
            assert recon.is_reconciled is True
            assert recon.variance_on_hand == Decimal("0.00")
            assert recon.variance_in_transit == Decimal("0.00")

        # 2. Cross-tenant RLS isolation: Org B sees 0 Org A snapshots
        async with factory.begin() as db:
            await set_tenant_context(db, org_b)
            leaked = list(
                (
                    await db.execute(
                        select(InvGlOpeningSnapshot).where(
                            InvGlOpeningSnapshot.tenant_id == org_a
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(leaked) == 0

        # 3. Immutable snapshot trigger rejects UPDATE/DELETE as app_runtime
        with pytest.raises(DBAPIError):
            async with factory.begin() as db:
                await set_tenant_context(db, org_a)
                await db.execute(
                    text("UPDATE inv_gl_opening_snapshots SET value_amount = 0")
                )

        # 4. Forced rollback leaves zero number sequence gaps
        async with factory.begin() as db:
            await set_tenant_context(db, org_a)
            before_fin = await db.scalar(
                select(FinNumberSequence.last_number).where(
                    FinNumberSequence.tenant_id == org_a
                )
            )
            before_inv = await db.scalar(
                select(InvNumberSequence.last_number).where(
                    InvNumberSequence.tenant_id == org_a
                )
            )
        with pytest.raises(RuntimeError, match="forced_rollback"):
            async with factory.begin() as db:
                await set_tenant_context(db, org_a)
                await create_stock_adjustment(
                    db,
                    principal=pa,
                    payload=StockAdjustmentCreate(
                        warehouse_id=wha.id,
                        product_id=proda.id,
                        movement_type="adjustment_in",
                        quantity=Decimal("1.0000"),
                        unit_cost=Decimal("25.0000"),
                        reason="rollback probe",
                    ),
                    idempotency_key=str(uuid.uuid4()),
                )
                raise RuntimeError("forced_rollback")
        async with factory.begin() as db:
            await set_tenant_context(db, org_a)
            after_fin = await db.scalar(
                select(FinNumberSequence.last_number).where(
                    FinNumberSequence.tenant_id == org_a
                )
            )
            after_inv = await db.scalar(
                select(InvNumberSequence.last_number).where(
                    InvNumberSequence.tenant_id == org_a
                )
            )
            assert after_fin == before_fin
            assert after_inv == before_inv

        # 5. Two-pass backfill idempotency (5600 promoted, 1310/5150 present)
        async with factory.begin() as db:
            await set_tenant_context(db, org_b)
            adj = await db.scalar(
                select(FinAccount).where(
                    FinAccount.tenant_id == org_b,
                    FinAccount.account_subtype == "inventory_adjustment",
                )
            )
            assert adj is not None
            adj.is_system = False
            await db.flush()
            a1, p1, c1 = await backfill_inventory_gl_coa_accounts(db, tenant_id=org_b)
            assert p1 == 1 and len(c1) == 0
            a2, p2, c2 = await backfill_inventory_gl_coa_accounts(db, tenant_id=org_b)
            assert a2 == 0 and p2 == 0 and len(c2) == 0
            accts = (await list_accounts(db, principal=pb, limit=100)).items
            by_code = {a.code: a for a in accts}
            assert "1310" in by_code and "5150" in by_code
            assert by_code["5600"].is_system is True
    finally:
        await engine.dispose()
