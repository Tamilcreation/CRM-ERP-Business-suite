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


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "op_name,ordering",
    [
        ("grn_post", "activate_first"),
        ("grn_post", "op_first"),
        ("rts", "activate_first"),
        ("rts", "op_first"),
        ("transfer_dispatch", "activate_first"),
        ("transfer_dispatch", "op_first"),
        ("transfer_receive", "activate_first"),
        ("transfer_receive", "op_first"),
        ("transfer_cancel", "activate_first"),
        ("transfer_cancel", "op_first"),
    ],
)
async def test_live_a2_activation_races_both_orderings(op_name: str, ordering: str) -> None:
    """Deterministic A2 live races: FOR UPDATE (activate) vs FOR SHARE (each stock path)."""
    from app.modules.inventory.models import InvWarehouse
    from app.modules.inventory.schemas import StockTransferCreate, StockTransferLineInput
    from app.modules.inventory.transfers_service import (
        cancel_transfer,
        create_transfer,
        dispatch_transfer,
        receive_transfer,
    )
    from app.modules.procurement.models import ProcSupplier
    from app.modules.procurement.orders_service import (
        approve_purchase_order,
        create_purchase_order,
    )
    from app.modules.procurement.receipts_service import (
        create_goods_receipt,
        post_goods_receipt,
        reverse_goods_receipt,
    )
    from app.modules.procurement.schemas import (
        GoodsReceiptCreate,
        GoodsReceiptLineInput,
        GoodsReceiptReversalLineInput,
        GoodsReceiptReverseRequest,
        ProcurementVersionActionRequest,
        PurchaseOrderCreate,
        PurchaseOrderLineInput,
    )

    url = get_settings().sqlalchemy_database_url
    engine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        org_id, p, settings, wh1, prod = await _bootstrap_org(
            factory, slug_prefix=f"race-{op_name[:3]}"
        )
        today_org = org_today(settings)

        async with factory.begin() as db:
            await set_tenant_context(db, org_id)
            s_row = await db.scalar(
                select(OrganizationSetting).where(OrganizationSetting.tenant_id == org_id)
            )
            assert s_row is not None
            s_row.allow_self_approval_procurement = True
            wh2 = InvWarehouse(tenant_id=org_id, code="DST", name="Dest", is_default=False)
            sup = ProcSupplier(
                tenant_id=org_id, code="SUPR", name="Race Sup", currency="INR", is_active=True
            )
            db.add_all([wh2, sup])
            await db.flush()

            # Pre-seed stock & docs needed for each operation
            po = await create_purchase_order(
                db,
                principal=p,
                payload=PurchaseOrderCreate(
                    supplier_id=sup.id,
                    warehouse_id=wh1.id,
                    currency="INR",
                    lines=[
                        PurchaseOrderLineInput(
                            product_id=prod.id,
                            quantity=Decimal("10.0000"),
                            unit_cost=Decimal("20.0000"),
                            discount_pct=Decimal("0"),
                        )
                    ],
                ),
                idempotency_key=str(uuid.uuid4()),
            )
            po = await approve_purchase_order(
                db,
                principal=p,
                po_id=po.id,
                payload=ProcurementVersionActionRequest(expected_version=po.version),
                idempotency_key=str(uuid.uuid4()),
            )
            grn_draft = await create_goods_receipt(
                db,
                principal=p,
                payload=GoodsReceiptCreate(
                    purchase_order_id=po.id,
                    received_date=today_org,
                    lines=[
                        GoodsReceiptLineInput(
                            po_line_id=po.lines[0].id, quantity_received=Decimal("5.0000")
                        )
                    ],
                ),
                idempotency_key=str(uuid.uuid4()),
            )

            posted_grn_id = None
            posted_grn_ver = 0
            posted_grn_line_id = None
            if op_name in ("rts", "transfer_dispatch", "transfer_receive", "transfer_cancel"):
                posted_grn = await post_goods_receipt(
                    db,
                    principal=p,
                    grn_id=grn_draft.id,
                    payload=ProcurementVersionActionRequest(expected_version=grn_draft.version),
                    idempotency_key=str(uuid.uuid4()),
                )
                posted_grn_id = posted_grn.id
                posted_grn_ver = posted_grn.version
                posted_grn_line_id = posted_grn.lines[0].id

            trf_id = None
            trf_ver = 0
            if op_name in ("transfer_dispatch", "transfer_receive", "transfer_cancel"):
                trf = await create_transfer(
                    db,
                    principal=p,
                    payload=StockTransferCreate(
                        source_warehouse_id=wh1.id,
                        destination_warehouse_id=wh2.id,
                        lines=[StockTransferLineInput(product_id=prod.id, quantity=Decimal("2"))],
                    ),
                    idempotency_key=str(uuid.uuid4()),
                )
                if op_name in ("transfer_receive", "transfer_cancel"):
                    trf = await dispatch_transfer(
                        db,
                        principal=p,
                        transfer_id=trf.id,
                        expected_version=trf.version,
                        idempotency_key=str(uuid.uuid4()),
                    )
                trf_id = trf.id
                trf_ver = trf.version

        first_locked = asyncio.Event()
        waiter_pid_ready = asyncio.Event()
        waiter_pid: int | None = None

        async def _wait_until_blocked_on_org_settings(pid: int) -> None:
            """Poll pg_locks until `pid` genuinely waits on a row/relation lock (no sleep)."""
            async with factory() as obs_db:
                for _ in range(1000):
                    waiting = await obs_db.scalar(
                        text(
                            "SELECT 1 FROM pg_locks "
                            "WHERE pid = :pid AND granted = false LIMIT 1"
                        ),
                        {"pid": pid},
                    )
                    if waiting is not None:
                        return
                    await asyncio.sleep(0)
                raise TimeoutError(f"Backend pid {pid} never waited on organization_settings lock.")

        async def _run_activate() -> None:
            nonlocal waiter_pid
            if ordering == "op_first":
                await first_locked.wait()
            async with factory.begin() as db:
                await set_tenant_context(db, org_id)
                if ordering == "op_first":
                    waiter_pid = int(
                        (await db.execute(text("SELECT pg_backend_pid()"))).scalar_one()
                    )
                    waiter_pid_ready.set()
                else:
                    await db.execute(
                        select(OrganizationSetting.id)
                        .where(OrganizationSetting.tenant_id == org_id)
                        .with_for_update()
                    )
                    first_locked.set()
                    await waiter_pid_ready.wait()
                    assert waiter_pid is not None
                    await _wait_until_blocked_on_org_settings(waiter_pid)
                await activate_inventory_gl(
                    db,
                    principal=p,
                    payload=InventoryGlActivateRequest(cutover_date=today_org),
                    idempotency_key=str(uuid.uuid4()),
                )

        async def _run_op() -> None:
            nonlocal waiter_pid
            if ordering == "activate_first":
                await first_locked.wait()
            async with factory.begin() as db:
                await set_tenant_context(db, org_id)
                if ordering == "activate_first":
                    waiter_pid = int(
                        (await db.execute(text("SELECT pg_backend_pid()"))).scalar_one()
                    )
                    waiter_pid_ready.set()
                else:
                    await db.execute(
                        select(OrganizationSetting.id)
                        .where(OrganizationSetting.tenant_id == org_id)
                        .with_for_update(read=True)
                    )
                    first_locked.set()
                    await waiter_pid_ready.wait()
                    assert waiter_pid is not None
                    await _wait_until_blocked_on_org_settings(waiter_pid)
                if op_name == "grn_post":
                    await post_goods_receipt(
                        db,
                        principal=p,
                        grn_id=grn_draft.id,
                        payload=ProcurementVersionActionRequest(expected_version=grn_draft.version),
                        idempotency_key=str(uuid.uuid4()),
                    )
                elif op_name == "rts":
                    assert posted_grn_id is not None and posted_grn_line_id is not None
                    await reverse_goods_receipt(
                        db,
                        principal=p,
                        grn_id=posted_grn_id,
                        payload=GoodsReceiptReverseRequest(
                            expected_version=posted_grn_ver,
                            reason="race rts",
                            lines=[
                                GoodsReceiptReversalLineInput(
                                    grn_line_id=posted_grn_line_id,
                                    quantity_returned=Decimal("1.0000"),
                                )
                            ],
                        ),
                        idempotency_key=str(uuid.uuid4()),
                    )
                elif op_name == "transfer_dispatch":
                    assert trf_id is not None
                    await dispatch_transfer(
                        db,
                        principal=p,
                        transfer_id=trf_id,
                        expected_version=trf_ver,
                        idempotency_key=str(uuid.uuid4()),
                    )
                elif op_name == "transfer_receive":
                    assert trf_id is not None
                    await receive_transfer(
                        db,
                        principal=p,
                        transfer_id=trf_id,
                        expected_version=trf_ver,
                        idempotency_key=str(uuid.uuid4()),
                    )
                elif op_name == "transfer_cancel":
                    assert trf_id is not None
                    await cancel_transfer(
                        db, principal=p, transfer_id=trf_id, expected_version=trf_ver
                    )

        await asyncio.gather(_run_activate(), _run_op())

        async with factory.begin() as db:
            await set_tenant_context(db, org_id)
            recon = await get_inventory_control_reconciliation(
                db, principal=p, as_of_date=today_org
            )
            assert recon.variance_on_hand == Decimal("0.00")
            assert recon.variance_in_transit == Decimal("0.00")
            assert recon.is_reconciled is True
    finally:
        await engine.dispose()
