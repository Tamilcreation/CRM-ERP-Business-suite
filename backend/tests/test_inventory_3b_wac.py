"""Tests for Inventory WAC computation, historical initialization, and transfer cost snapshots."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from app.common.models import Base
from app.core.exceptions import ConflictError
from app.modules.inventory.models import (
    InvStockBalance,
    InvStockLedger,
    InvWarehouse,
    StockMovementType,
    StockReferenceType,
    WacStatus,
)
from app.modules.inventory.stock_service import apply_stock_movement
from app.modules.organizations.models import Organization
from app.modules.sales.models import SalesProduct
from app.scripts.backfill_procurement_3b import initialize_existing_wac_for_tenant
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from test_crm_2a import _csrf, _register_and_login
from test_crm_2a import crm_client as crm_client


@pytest.mark.asyncio
async def test_wac_historical_initialization_handles_valid_incomplete_and_preserves_newer() -> None:
    """Replay ordered ledger safely, mark incomplete without zeroing, and preserve newer WAC."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            org = Organization(name="WAC Init Org", slug="wac-init-org")
            db.add(org)
            await db.flush()
            wh = InvWarehouse(tenant_id=org.id, code="MAIN", name="Main", is_default=True)
            p_valid = SalesProduct(tenant_id=org.id, sku="WAC-OK", name="Valid SKU", currency="USD")
            p_inc = SalesProduct(
                tenant_id=org.id, sku="WAC-INC", name="Incomplete SKU", currency="USD"
            )
            p_mix = SalesProduct(
                tenant_id=org.id, sku="WAC-MIX", name="Mixed Curr SKU", currency="USD"
            )
            p_newer = SalesProduct(
                tenant_id=org.id, sku="WAC-NEW", name="Already Valid SKU", currency="USD"
            )
            db.add_all([wh, p_valid, p_inc, p_mix, p_newer])
            await db.flush()

            t0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
            # 1. Valid history: +10 @ 20, -4 (out), +4 @ 30 -> (6*20 + 4*30)/10 = 24.0000 USD
            db.add(
                InvStockBalance(
                    tenant_id=org.id,
                    warehouse_id=wh.id,
                    product_id=p_valid.id,
                    on_hand_qty=Decimal("10.0000"),
                    wac_status=WacStatus.UNINITIALIZED.value,
                )
            )
            db.add_all(
                [
                    InvStockLedger(
                        tenant_id=org.id,
                        warehouse_id=wh.id,
                        product_id=p_valid.id,
                        movement_type=StockMovementType.OPENING_BALANCE.value,
                        quantity_delta=Decimal("10.0000"),
                        balance_after=Decimal("10.0000"),
                        unit_cost=Decimal("20.0000"),
                        currency="USD",
                        reference_type=StockReferenceType.OPENING.value,
                        occurred_at=t0,
                        created_at=t0,
                    ),
                    InvStockLedger(
                        tenant_id=org.id,
                        warehouse_id=wh.id,
                        product_id=p_valid.id,
                        movement_type=StockMovementType.ADJUSTMENT_OUT.value,
                        quantity_delta=Decimal("-4.0000"),
                        balance_after=Decimal("6.0000"),
                        reference_type=StockReferenceType.ADJUSTMENT.value,
                        occurred_at=t0 + timedelta(hours=1),
                        created_at=t0 + timedelta(hours=1),
                    ),
                    InvStockLedger(
                        tenant_id=org.id,
                        warehouse_id=wh.id,
                        product_id=p_valid.id,
                        movement_type=StockMovementType.ADJUSTMENT_IN.value,
                        quantity_delta=Decimal("4.0000"),
                        balance_after=Decimal("10.0000"),
                        unit_cost=Decimal("30.0000"),
                        currency="USD",
                        reference_type=StockReferenceType.ADJUSTMENT.value,
                        occurred_at=t0 + timedelta(hours=2),
                        created_at=t0 + timedelta(hours=2),
                    ),
                ]
            )

            # 2. Incomplete history: uncosted opening 5 + costed 5 @ 40 -> stays incomplete (NULL)
            db.add(
                InvStockBalance(
                    tenant_id=org.id,
                    warehouse_id=wh.id,
                    product_id=p_inc.id,
                    on_hand_qty=Decimal("10.0000"),
                    wac_status=WacStatus.UNINITIALIZED.value,
                )
            )
            db.add_all(
                [
                    InvStockLedger(
                        tenant_id=org.id,
                        warehouse_id=wh.id,
                        product_id=p_inc.id,
                        movement_type=StockMovementType.OPENING_BALANCE.value,
                        quantity_delta=Decimal("5.0000"),
                        balance_after=Decimal("5.0000"),
                        unit_cost=None,
                        currency=None,
                        reference_type=StockReferenceType.OPENING.value,
                        occurred_at=t0,
                        created_at=t0,
                    ),
                    InvStockLedger(
                        tenant_id=org.id,
                        warehouse_id=wh.id,
                        product_id=p_inc.id,
                        movement_type=StockMovementType.ADJUSTMENT_IN.value,
                        quantity_delta=Decimal("5.0000"),
                        balance_after=Decimal("10.0000"),
                        unit_cost=Decimal("40.0000"),
                        currency="USD",
                        reference_type=StockReferenceType.ADJUSTMENT.value,
                        occurred_at=t0 + timedelta(hours=1),
                        created_at=t0 + timedelta(hours=1),
                    ),
                ]
            )

            # 3. Mixed currency pre-3B history: +5 USD + 5 EUR -> incomplete
            db.add(
                InvStockBalance(
                    tenant_id=org.id,
                    warehouse_id=wh.id,
                    product_id=p_mix.id,
                    on_hand_qty=Decimal("10.0000"),
                    wac_status=WacStatus.UNINITIALIZED.value,
                )
            )
            db.add_all(
                [
                    InvStockLedger(
                        tenant_id=org.id,
                        warehouse_id=wh.id,
                        product_id=p_mix.id,
                        movement_type=StockMovementType.OPENING_BALANCE.value,
                        quantity_delta=Decimal("5.0000"),
                        balance_after=Decimal("5.0000"),
                        unit_cost=Decimal("10.0000"),
                        currency="USD",
                        reference_type=StockReferenceType.OPENING.value,
                        occurred_at=t0,
                        created_at=t0,
                    ),
                    InvStockLedger(
                        tenant_id=org.id,
                        warehouse_id=wh.id,
                        product_id=p_mix.id,
                        movement_type=StockMovementType.ADJUSTMENT_IN.value,
                        quantity_delta=Decimal("5.0000"),
                        balance_after=Decimal("10.0000"),
                        unit_cost=Decimal("12.0000"),
                        currency="EUR",
                        reference_type=StockReferenceType.ADJUSTMENT.value,
                        occurred_at=t0 + timedelta(hours=1),
                        created_at=t0 + timedelta(hours=1),
                    ),
                ]
            )

            # 4. Already valid newer WAC row must NEVER be overwritten by backfill
            db.add(
                InvStockBalance(
                    tenant_id=org.id,
                    warehouse_id=wh.id,
                    product_id=p_newer.id,
                    on_hand_qty=Decimal("8.0000"),
                    wac_unit_cost=Decimal("99.5000"),
                    cost_currency="USD",
                    wac_status=WacStatus.VALID.value,
                )
            )
            await db.commit()

        async with factory() as db:
            first = await initialize_existing_wac_for_tenant(db, tenant_id=org.id)
            assert first == {"wac_valid_initialized": 1, "wac_incomplete_marked": 2}
            await db.commit()

            # Second run is 100% idempotent
            second = await initialize_existing_wac_for_tenant(db, tenant_id=org.id)
            assert second == {"wac_valid_initialized": 0, "wac_incomplete_marked": 0}

            b_valid = await db.scalar(
                select(InvStockBalance).where(InvStockBalance.product_id == p_valid.id)
            )
            b_inc = await db.scalar(
                select(InvStockBalance).where(InvStockBalance.product_id == p_inc.id)
            )
            b_mix = await db.scalar(
                select(InvStockBalance).where(InvStockBalance.product_id == p_mix.id)
            )
            b_newer = await db.scalar(
                select(InvStockBalance).where(InvStockBalance.product_id == p_newer.id)
            )
            assert b_valid is not None
            assert b_valid.wac_status == WacStatus.VALID.value
            assert b_valid.wac_unit_cost == Decimal("24.0000")
            assert b_valid.cost_currency == "USD"

            assert b_inc is not None
            assert b_inc.wac_status == WacStatus.INCOMPLETE.value
            assert b_inc.wac_unit_cost is None

            assert b_mix is not None
            assert b_mix.wac_status == WacStatus.INCOMPLETE.value
            assert b_mix.wac_unit_cost is None

            assert b_newer is not None
            assert b_newer.wac_status == WacStatus.VALID.value
            assert b_newer.wac_unit_cost == Decimal("99.5000")
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_wac_runtime_guard_negative_stock_and_currency_mismatch() -> None:
    """Verify unbackfilled guard, negative recovery, RTS valuation, and currency mismatch 409."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            org = Organization(name="WAC Runtime Org", slug="wac-runtime-org")
            db.add(org)
            await db.flush()
            wh = InvWarehouse(tenant_id=org.id, code="MAIN", name="Main", is_default=True)
            prod = SalesProduct(tenant_id=org.id, sku="SKU-1", name="Item 1", currency="USD")
            prod_unbf = SalesProduct(
                tenant_id=org.id, sku="SKU-UNBF", name="Unbackfilled", currency="USD"
            )
            db.add_all([wh, prod, prod_unbf])
            await db.flush()

            # Unbackfilled positive balance stays incomplete when new costed receipt arrives
            bal_unbf = InvStockBalance(
                tenant_id=org.id,
                warehouse_id=wh.id,
                product_id=prod_unbf.id,
                on_hand_qty=Decimal("5.0000"),
                wac_status=WacStatus.UNINITIALIZED.value,
            )
            # Negative balance recovers cleanly on receipt
            bal = InvStockBalance(
                tenant_id=org.id,
                warehouse_id=wh.id,
                product_id=prod.id,
                on_hand_qty=Decimal("-2.0000"),
                wac_status=WacStatus.UNINITIALIZED.value,
            )
            db.add_all([bal_unbf, bal])
            await db.flush()

            await apply_stock_movement(
                db,
                tenant_id=org.id,
                balance=bal_unbf,
                warehouse=wh,
                product=prod_unbf,
                movement_type=StockMovementType.RECEIPT,
                quantity_delta=Decimal("5.0000"),
                allow_negative_stock=False,
                unit_cost=Decimal("50.0000"),
                currency="USD",
                reference_type=StockReferenceType.GOODS_RECEIPT,
                reference_id=uuid4(),
                reference_number="GRN-2026-000001",
            )
            assert bal_unbf.wac_status == WacStatus.INCOMPLETE.value
            assert bal_unbf.wac_unit_cost is None

            # Partial cover (-2 + 1 = -1 <= 0) stays uninitialized
            await apply_stock_movement(
                db,
                tenant_id=org.id,
                balance=bal,
                warehouse=wh,
                product=prod,
                movement_type=StockMovementType.RECEIPT,
                quantity_delta=Decimal("1.0000"),
                allow_negative_stock=True,
                unit_cost=Decimal("12.0000"),
                currency="USD",
                reference_type=StockReferenceType.GOODS_RECEIPT,
                reference_id=uuid4(),
                reference_number="GRN-2026-000002",
            )
            assert bal.on_hand_qty == Decimal("-1.0000")
            assert bal.wac_status == WacStatus.UNINITIALIZED.value

            # Recovery (-1 + 5 = +4 > 0) sets WAC to incoming receipt cost 15.0000 USD
            await apply_stock_movement(
                db,
                tenant_id=org.id,
                balance=bal,
                warehouse=wh,
                product=prod,
                movement_type=StockMovementType.RECEIPT,
                quantity_delta=Decimal("5.0000"),
                allow_negative_stock=False,
                unit_cost=Decimal("15.0000"),
                currency="USD",
                reference_type=StockReferenceType.GOODS_RECEIPT,
                reference_id=uuid4(),
                reference_number="GRN-2026-000003",
            )
            assert bal.on_hand_qty == Decimal("4.0000")
            assert bal.wac_status == WacStatus.VALID.value
            assert bal.wac_unit_cost == Decimal("15.0000")

            # Currency mismatch raises 409 Conflict with exact actionable message
            with pytest.raises(
                ConflictError,
                match=(
                    r"Cannot blend EUR stock cost into existing USD valuation for SKU 'SKU-1' "
                    r"in warehouse 'MAIN' without FX conversion\."
                ),
            ):
                await apply_stock_movement(
                    db,
                    tenant_id=org.id,
                    balance=bal,
                    warehouse=wh,
                    product=prod,
                    movement_type=StockMovementType.RECEIPT,
                    quantity_delta=Decimal("2.0000"),
                    allow_negative_stock=False,
                    unit_cost=Decimal("10.0000"),
                    currency="EUR",
                    reference_type=StockReferenceType.GOODS_RECEIPT,
                    reference_id=uuid4(),
                    reference_number="GRN-2026-000004",
                )

            # Admin way out: drain stock down to zero -> resets wac_status to 'uninitialized'
            await apply_stock_movement(
                db,
                tenant_id=org.id,
                balance=bal,
                warehouse=wh,
                product=prod,
                movement_type=StockMovementType.ADJUSTMENT_OUT,
                quantity_delta=Decimal("-4.0000"),
                allow_negative_stock=False,
                reference_type=StockReferenceType.ADJUSTMENT,
                reference_id=uuid4(),
                reference_number="ADJ-2026-000001",
            )
            assert bal.on_hand_qty == Decimal("0.0000")
            assert bal.wac_status == WacStatus.UNINITIALIZED.value
            assert bal.wac_unit_cost is None
            assert bal.cost_currency is None

            # Fresh receipt into uninitialized empty balance initializes EUR WAC cleanly
            await apply_stock_movement(
                db,
                tenant_id=org.id,
                balance=bal,
                warehouse=wh,
                product=prod,
                movement_type=StockMovementType.RECEIPT,
                quantity_delta=Decimal("3.0000"),
                allow_negative_stock=False,
                unit_cost=Decimal("18.5000"),
                currency="EUR",
                reference_type=StockReferenceType.GOODS_RECEIPT,
                reference_id=uuid4(),
                reference_number="GRN-2026-000005",
            )
            assert bal.on_hand_qty == Decimal("3.0000")
            assert bal.wac_status == WacStatus.VALID.value
            assert bal.wac_unit_cost == Decimal("18.5000")
            assert bal.cost_currency == "EUR"

            # Receipt into incomplete balance logs unit cost & keeps incomplete status
            await apply_stock_movement(
                db,
                tenant_id=org.id,
                balance=bal_unbf,
                warehouse=wh,
                product=prod_unbf,
                movement_type=StockMovementType.RECEIPT,
                quantity_delta=Decimal("2.0000"),
                allow_negative_stock=False,
                unit_cost=Decimal("60.0000"),
                currency="EUR",
                reference_type=StockReferenceType.GOODS_RECEIPT,
                reference_id=uuid4(),
                reference_number="GRN-2026-000006",
            )
            assert bal_unbf.on_hand_qty == Decimal("12.0000")
            assert bal_unbf.wac_status == WacStatus.INCOMPLETE.value
            assert bal_unbf.wac_unit_cost is None
            assert bal_unbf.cost_currency is None
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_transfer_preserves_dispatch_time_cost_through_receive_and_cancel(
    crm_client, crm_offline_redis
) -> None:
    """Transfer snapshots source WAC at dispatch and preserves it across receive and cancel."""
    admin, _factory = crm_client
    await _register_and_login(
        admin, email="wac-trf-admin@example.com", full_name="WAC Transfer Admin"
    )
    org = await admin.post(
        "/api/v1/organizations",
        json={"name": "WAC Transfer Org", "slug": "wac-transfer-org"},
        headers=_csrf(admin),
    )
    assert org.status_code == 201, org.text

    main_wh = (await admin.get("/api/v1/inventory/warehouses")).json()["items"][0]
    main_id = main_wh["id"]
    east_resp = await admin.post(
        "/api/v1/inventory/warehouses",
        json={"code": "EAST", "name": "East Hub"},
        headers=_csrf(admin),
    )
    assert east_resp.status_code == 201, east_resp.text
    east_id = east_resp.json()["id"]

    prod_resp = await admin.post(
        "/api/v1/sales/products",
        json={
            "sku": "TRF-WAC-1",
            "name": "Transfer WAC Item",
            "product_type": "good",
            "unit_of_measure": "unit",
            "default_unit_price": "20.0000",
            "currency": "USD",
        },
        headers=_csrf(admin),
    )
    assert prod_resp.status_code == 201, prod_resp.text
    good_id = prod_resp.json()["id"]

    def _headers(idem_key: str | None = None) -> dict[str, str]:
        hdrs = _csrf(admin)
        if idem_key is not None:
            hdrs["Idempotency-Key"] = idem_key
        return hdrs

    # 1. Seed MAIN with 10 @ 20.0000 USD
    adj1 = await admin.post(
        "/api/v1/inventory/adjustments",
        json={
            "warehouse_id": main_id,
            "product_id": good_id,
            "movement_type": "opening_balance",
            "quantity": "10.0000",
            "unit_cost": "20.0000",
            "currency": "USD",
            "reason": "Seed",
        },
        headers=_headers(str(uuid4())),
    )
    assert adj1.status_code == 201, adj1.text
    assert adj1.json()["balance"]["wac_unit_cost"] == "20.0000"

    # 2. Create & dispatch Transfer 1 (qty 4 MAIN -> EAST) at WAC 20.0000 USD
    t1 = await admin.post(
        "/api/v1/inventory/transfers",
        json={
            "source_warehouse_id": main_id,
            "destination_warehouse_id": east_id,
            "lines": [{"product_id": good_id, "quantity": "4.0000"}],
        },
        headers=_headers(str(uuid4())),
    )
    assert t1.status_code == 201
    t1_id = t1.json()["id"]
    d1 = await admin.post(
        f"/api/v1/inventory/transfers/{t1_id}/dispatch",
        json={"expected_version": 1},
        headers=_headers(str(uuid4())),
    )
    assert d1.status_code == 200
    assert d1.json()["lines"][0]["unit_cost"] == "20.0000"
    assert d1.json()["lines"][0]["currency"] == "USD"

    # 3. Change MAIN WAC by adding 6 @ 40.0000 USD -> (6*20 + 6*40)/12 = 30.0000 USD
    adj2 = await admin.post(
        "/api/v1/inventory/adjustments",
        json={
            "warehouse_id": main_id,
            "product_id": good_id,
            "movement_type": "adjustment_in",
            "quantity": "6.0000",
            "unit_cost": "40.0000",
            "currency": "USD",
            "reason": "Price hike",
        },
        headers=_headers(str(uuid4())),
    )
    assert adj2.status_code == 201
    assert adj2.json()["balance"]["wac_unit_cost"] == "30.0000"

    # 4. Receive Transfer 1 at EAST -> EAST gets dispatch-time 20.0000 USD (NOT 30.0000!)
    r1 = await admin.post(
        f"/api/v1/inventory/transfers/{t1_id}/receive",
        json={"expected_version": 2},
        headers=_headers(str(uuid4())),
    )
    assert r1.status_code == 200
    balances = (await admin.get("/api/v1/inventory/stock")).json()["items"]
    east_bal = next(b for b in balances if b["warehouse_id"] == east_id)
    assert east_bal["wac_unit_cost"] == "20.0000"
    assert east_bal["cost_currency"] == "USD"

    # 5. Dispatch Transfer 2 (qty 4 MAIN -> EAST at WAC 30.0000 USD), then adjust MAIN +8 @ 15
    #    (MAIN = 8*30 + 8*15 = 360 / 16 = 22.5000), then cancel Transfer 2 -> restores 4 @ 30.0000
    #    => (16*22.50 + 4*30)/20 = 480/20 = 24.0000 USD
    t2 = await admin.post(
        "/api/v1/inventory/transfers",
        json={
            "source_warehouse_id": main_id,
            "destination_warehouse_id": east_id,
            "lines": [{"product_id": good_id, "quantity": "4.0000"}],
        },
        headers=_headers(str(uuid4())),
    )
    t2_id = t2.json()["id"]
    d2 = await admin.post(
        f"/api/v1/inventory/transfers/{t2_id}/dispatch",
        json={"expected_version": 1},
        headers=_headers(str(uuid4())),
    )
    assert d2.status_code == 200
    assert d2.json()["lines"][0]["unit_cost"] == "30.0000"

    adj3 = await admin.post(
        "/api/v1/inventory/adjustments",
        json={
            "warehouse_id": main_id,
            "product_id": good_id,
            "movement_type": "adjustment_in",
            "quantity": "8.0000",
            "unit_cost": "15.0000",
            "currency": "USD",
            "reason": "Discount lot",
        },
        headers=_headers(str(uuid4())),
    )
    assert adj3.json()["balance"]["wac_unit_cost"] == "22.5000"

    c2 = await admin.post(
        f"/api/v1/inventory/transfers/{t2_id}/cancel",
        json={"expected_version": 2},
        headers=_headers(),
    )
    assert c2.status_code == 200
    balances_after = (await admin.get("/api/v1/inventory/stock")).json()["items"]
    main_bal = next(b for b in balances_after if b["warehouse_id"] == main_id)
    assert main_bal["on_hand_qty"] == "20.0000"
    assert main_bal["wac_unit_cost"] == "24.0000"


@pytest.mark.asyncio
async def test_post_adjustment_same_timestamp_does_not_expire_updated_at(
    crm_client, crm_offline_redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Same-microsecond balance creation and movement flush must not expire updated_at."""
    admin, _factory = crm_client
    await _register_and_login(
        admin, email="adj-same-ts@inv.example.com", full_name="Same Ts Admin"
    )
    org = await admin.post(
        "/api/v1/organizations",
        json={"name": "Same Ts Org", "slug": "same-ts-org"},
        headers=_csrf(admin),
    )
    assert org.status_code == 201, org.text
    whs = (await admin.get("/api/v1/inventory/warehouses")).json()["items"]
    main_id = whs[0]["id"]
    prod = (
        await admin.post(
            "/api/v1/sales/products",
            json={
                "sku": "TS-LOCK-1",
                "name": "Same Timestamp Item",
                "product_type": "good",
                "unit_of_measure": "EA",
                "currency": "USD",
                "default_unit_price": "10.00",
                "is_active": True,
            },
            headers=_csrf(admin),
        )
    ).json()

    fixed_now = datetime(2026, 12, 17, 16, 37, 10, 702930, tzinfo=UTC)

    class _FrozenDateTime:
        @classmethod
        def now(cls, tz=None):  # type: ignore[no-untyped-def]
            return fixed_now if tz is not None else fixed_now.replace(tzinfo=None)

    monkeypatch.setattr("app.modules.inventory.stock_service.datetime", _FrozenDateTime)

    hdrs = _csrf(admin)
    hdrs["Idempotency-Key"] = str(uuid4())
    resp = await admin.post(
        "/api/v1/inventory/adjustments",
        json={
            "warehouse_id": main_id,
            "product_id": prod["id"],
            "movement_type": "opening_balance",
            "quantity": "4.0000",
            "unit_cost": "10.0000",
            "currency": "USD",
            "reason": "Same microsecond opening",
        },
        headers=hdrs,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["balance"]["wac_unit_cost"] == "10.0000"

    # Test same-session repeated movement at identical UTC timestamp
    from uuid import UUID

    from app.modules.inventory.stock_service import _to_balance_read
    from sqlalchemy import inspect as sa_inspect

    wh_uuid = UUID(main_id)
    prod_uuid = UUID(prod["id"])
    async with _factory() as db:
        bal = (
            await db.execute(
                select(InvStockBalance).where(
                    InvStockBalance.warehouse_id == wh_uuid,
                    InvStockBalance.product_id == prod_uuid,
                )
            )
        ).scalar_one()
        wh = (await db.execute(select(InvWarehouse).where(InvWarehouse.id == wh_uuid))).scalar_one()
        pr = (
            await db.execute(select(SalesProduct).where(SalesProduct.id == prod_uuid))
        ).scalar_one()
        bal.updated_at = fixed_now
        await apply_stock_movement(
            db,
            tenant_id=bal.tenant_id,
            balance=bal,
            warehouse=wh,
            product=pr,
            movement_type=StockMovementType.ADJUSTMENT_IN,
            quantity_delta=Decimal("1.0000"),
            allow_negative_stock=False,
            unit_cost=Decimal("10.0000"),
            currency="USD",
            reference_type=StockReferenceType.ADJUSTMENT,
            reference_number="ADJ-TS-1",
            occurred_at=fixed_now,
        )
        # Second movement in the same microsecond (bal.updated_at is clean == fixed_now)
        await apply_stock_movement(
            db,
            tenant_id=bal.tenant_id,
            balance=bal,
            warehouse=wh,
            product=pr,
            movement_type=StockMovementType.ADJUSTMENT_IN,
            quantity_delta=Decimal("1.0000"),
            allow_negative_stock=False,
            unit_cost=Decimal("10.0000"),
            currency="USD",
            reference_type=StockReferenceType.ADJUSTMENT,
            reference_number="ADJ-TS-2",
            occurred_at=fixed_now,
        )
        assert "updated_at" not in sa_inspect(bal).expired_attributes
        read_dto = _to_balance_read(bal, wh, pr)
        assert read_dto.updated_at is not None
