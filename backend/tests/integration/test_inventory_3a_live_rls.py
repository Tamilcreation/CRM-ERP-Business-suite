"""Live PostgreSQL 16 concurrency, lock-order, and backfilled zero-stock tests for 3A."""

import asyncio
import os
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from app.core.database import get_session_factory, set_tenant_context
from app.modules.inventory.models import InvStockBalance, InvWarehouse
from app.scripts.backfill_inventory_3a import run_backfill
from httpx import AsyncClient
from sqlalchemy import delete, select

from integration.test_crm_2c_live_rls import crm_2c_live_admin as crm_2c_live_admin
from integration.test_crm_2c_live_rls import crm_2c_live_client as crm_2c_live_client
from integration.test_crm_2c_live_rls import csrf

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LIVE_INFRA_TESTS") != "1",
    reason="RUN_LIVE_INFRA_TESTS != 1; skipping live 3A concurrency/RLS tests.",
)


async def test_live_3a_concurrent_order_confirm_stock_race_and_nondisclosure(
    crm_2c_live_admin: tuple[AsyncClient, UUID],
) -> None:
    """Two orders racing for limited stock: 1 succeeds, 1 gets 409, zero oversell/disclosure."""
    c1, tenant_id = crm_2c_live_admin
    c2 = AsyncClient(transport=c1._transport, base_url="http://testserver")
    c2.cookies.update(c1.cookies)

    try:
        async with c2:
            wh_list = await c1.get("/api/v1/inventory/warehouses")
            assert wh_list.status_code == 200
            main_wh_id = wh_list.json()["items"][0]["id"]

            prod = await c1.post(
                "/api/v1/sales/products",
                json={
                    "sku": f"RACE-{uuid4().hex[:6]}",
                    "name": "Race Widget",
                    "product_type": "good",
                    "default_unit_price": "20.0000",
                    "currency": "USD",
                },
                headers=csrf(c1),
            )
            assert prod.status_code == 201
            prod_id = prod.json()["id"]
            sku = prod.json()["sku"]

            adj = await c1.post(
                "/api/v1/inventory/adjustments",
                json={
                    "warehouse_id": main_wh_id,
                    "product_id": prod_id,
                    "movement_type": "opening_balance",
                    "quantity": "5.0000",
                    "reason": "Race seed",
                },
                headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
            )
            assert adj.status_code == 201

            acc = await c1.post(
                "/api/v1/crm/accounts", json={"name": "Race Buyer"}, headers=csrf(c1)
            )
            acc_id = acc.json()["id"]

            o1 = await c1.post(
                "/api/v1/sales/orders",
                json={
                    "account_id": acc_id,
                    "lines": [{"product_id": prod_id, "quantity": "4.0000"}],
                },
                headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
            )
            o2 = await c1.post(
                "/api/v1/sales/orders",
                json={
                    "account_id": acc_id,
                    "lines": [{"product_id": prod_id, "quantity": "4.0000"}],
                },
                headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
            )
            assert o1.status_code == 201 and o2.status_code == 201

            r1, r2 = await asyncio.gather(
                c1.post(
                    f"/api/v1/sales/orders/{o1.json()['id']}/confirm",
                    json={"expected_version": o1.json()["version"]},
                    headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
                ),
                c2.post(
                    f"/api/v1/sales/orders/{o2.json()['id']}/confirm",
                    json={"expected_version": o2.json()["version"]},
                    headers={**csrf(c2), "Idempotency-Key": str(uuid4())},
                ),
            )
            assert sorted([r1.status_code, r2.status_code]) == [200, 409]
            winner = r1 if r1.status_code == 200 else r2
            loser = r2 if r1.status_code == 200 else r1
            assert sku in loser.text
            assert winner.json()["order_number"] not in loser.text
            assert str(winner.json()["id"]) not in loser.text

            factory = get_session_factory()
            async with factory() as db:
                await set_tenant_context(db, tenant_id)
                bal = (
                    await db.execute(
                        select(InvStockBalance).where(
                            InvStockBalance.tenant_id == tenant_id,
                            InvStockBalance.warehouse_id == UUID(main_wh_id),
                            InvStockBalance.product_id == UUID(prod_id),
                        )
                    )
                ).scalar_one()
                assert bal.on_hand_qty == Decimal("5.0000")
                assert bal.reserved_qty == Decimal("4.0000")
                assert bal.on_hand_qty - bal.reserved_qty == Decimal("1.0000")
    finally:
        await c2.aclose()


async def test_live_3a_concurrent_lock_order_transfer_adjustment_and_confirm(
    crm_2c_live_admin: tuple[AsyncClient, UUID],
) -> None:
    """Verify deadlock-free lock ordering across transfer dispatch, adjustment, and confirm."""
    c1, tenant_id = crm_2c_live_admin
    c2 = AsyncClient(transport=c1._transport, base_url="http://testserver")
    c2.cookies.update(c1.cookies)
    c3 = AsyncClient(transport=c1._transport, base_url="http://testserver")
    c3.cookies.update(c1.cookies)

    try:
        async with c2, c3:
            main_wh_id = (await c1.get("/api/v1/inventory/warehouses")).json()["items"][0]["id"]
            west_wh = await c1.post(
                "/api/v1/inventory/warehouses",
                json={"code": f"W-{uuid4().hex[:5]}", "name": "West"},
                headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
            )
            assert west_wh.status_code == 201
            west_wh_id = west_wh.json()["id"]

            p1 = (
                await c1.post(
                    "/api/v1/sales/products",
                    json={
                        "sku": f"LKA-{uuid4().hex[:6]}",
                        "name": "Lock A",
                        "product_type": "good",
                        "default_unit_price": "10.0000",
                        "currency": "USD",
                    },
                    headers=csrf(c1),
                )
            ).json()["id"]
            p2 = (
                await c1.post(
                    "/api/v1/sales/products",
                    json={
                        "sku": f"LKB-{uuid4().hex[:6]}",
                        "name": "Lock B",
                        "product_type": "good",
                        "default_unit_price": "10.0000",
                        "currency": "USD",
                    },
                    headers=csrf(c1),
                )
            ).json()["id"]

            # Concurrent adjustments for p1 and p2 -> unique ADJ numbers, zero contention failure
            a1, a2 = await asyncio.gather(
                c1.post(
                    "/api/v1/inventory/adjustments",
                    json={
                        "warehouse_id": main_wh_id,
                        "product_id": p1,
                        "movement_type": "opening_balance",
                        "quantity": "10.0000",
                        "reason": "Seed A",
                    },
                    headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
                ),
                c2.post(
                    "/api/v1/inventory/adjustments",
                    json={
                        "warehouse_id": main_wh_id,
                        "product_id": p2,
                        "movement_type": "opening_balance",
                        "quantity": "10.0000",
                        "reason": "Seed B",
                    },
                    headers={**csrf(c2), "Idempotency-Key": str(uuid4())},
                ),
            )
            assert a1.status_code == 201 and a2.status_code == 201
            ref1 = a1.json()["ledger_entry"]["reference_number"]
            ref2 = a2.json()["ledger_entry"]["reference_number"]
            assert ref1 != ref2
            assert {ref1[-6:], ref2[-6:]} == {"000001", "000002"}

            # Create transfer (p2, p1) and order (p1, p2) in opposite line orders -> 0 deadlocks
            trf = await c1.post(
                "/api/v1/inventory/transfers",
                json={
                    "source_warehouse_id": main_wh_id,
                    "destination_warehouse_id": west_wh_id,
                    "lines": [
                        {"product_id": p2, "quantity": "3.0000"},
                        {"product_id": p1, "quantity": "3.0000"},
                    ],
                },
                headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
            )
            assert trf.status_code == 201
            acc = await c1.post(
                "/api/v1/crm/accounts", json={"name": "Lock Acct"}, headers=csrf(c1)
            )
            order = await c1.post(
                "/api/v1/sales/orders",
                json={
                    "account_id": acc.json()["id"],
                    "lines": [
                        {"product_id": p1, "quantity": "2.0000"},
                        {"product_id": p2, "quantity": "2.0000"},
                    ],
                },
                headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
            )
            assert order.status_code == 201

            disp_res, conf_res, adj_res = await asyncio.gather(
                c1.post(
                    f"/api/v1/inventory/transfers/{trf.json()['id']}/dispatch",
                    json={"expected_version": trf.json()["version"]},
                    headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
                ),
                c2.post(
                    f"/api/v1/sales/orders/{order.json()['id']}/confirm",
                    json={"expected_version": order.json()["version"]},
                    headers={**csrf(c2), "Idempotency-Key": str(uuid4())},
                ),
                c3.post(
                    "/api/v1/inventory/adjustments",
                    json={
                        "warehouse_id": main_wh_id,
                        "product_id": p1,
                        "movement_type": "adjustment_out",
                        "quantity": "1.0000",
                        "reason": "Concurrent adjust",
                    },
                    headers={**csrf(c3), "Idempotency-Key": str(uuid4())},
                ),
            )
            assert disp_res.status_code == 200
            assert conf_res.status_code == 200
            assert adj_res.status_code == 200 or adj_res.status_code == 201

            factory = get_session_factory()
            async with factory() as db:
                await set_tenant_context(db, tenant_id)
                bal_p1 = (
                    await db.execute(
                        select(InvStockBalance).where(
                            InvStockBalance.tenant_id == tenant_id,
                            InvStockBalance.warehouse_id == UUID(main_wh_id),
                            InvStockBalance.product_id == UUID(p1),
                        )
                    )
                ).scalar_one()
                bal_p2 = (
                    await db.execute(
                        select(InvStockBalance).where(
                            InvStockBalance.tenant_id == tenant_id,
                            InvStockBalance.warehouse_id == UUID(main_wh_id),
                            InvStockBalance.product_id == UUID(p2),
                        )
                    )
                ).scalar_one()
                assert bal_p1.on_hand_qty == Decimal("6.0000")
                assert bal_p1.reserved_qty == Decimal("2.0000")
                assert bal_p2.on_hand_qty == Decimal("7.0000")
                assert bal_p2.reserved_qty == Decimal("2.0000")
    finally:
        await c2.aclose()
        await c3.aclose()


async def test_live_3a_backfilled_org_zero_stock_confirm_and_admin_cutoff(
    crm_2c_live_admin: tuple[AsyncClient, UUID],
) -> None:
    """Live PG: backfilled pre-3A org confirms at zero stock; admin cutover enforces stock."""
    client, tenant_id = crm_2c_live_admin
    factory = get_session_factory()

    # Simulate pre-3A org (no warehouses) and run backfill
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_id)
        await db.execute(delete(InvWarehouse).where(InvWarehouse.tenant_id == tenant_id))

    bf = await run_backfill(tenant_ids=(tenant_id,))
    assert bf["warehouses_seeded"] == 1
    assert bf["negative_stock_enabled"] == 1

    prod = await client.post(
        "/api/v1/sales/products",
        json={
            "sku": f"BF-LIVE-{uuid4().hex[:5]}",
            "name": "Backfilled Live SKU",
            "product_type": "good",
            "default_unit_price": "15.0000",
            "currency": "USD",
        },
        headers=csrf(client),
    )
    assert prod.status_code == 201
    prod_id = prod.json()["id"]

    acc = await client.post(
        "/api/v1/crm/accounts", json={"name": "Backfill Live Acct"}, headers=csrf(client)
    )
    ord1 = await client.post(
        "/api/v1/sales/orders",
        json={
            "account_id": acc.json()["id"],
            "lines": [{"product_id": prod_id, "quantity": "2.0000"}],
        },
        headers={**csrf(client), "Idempotency-Key": str(uuid4())},
    )
    assert ord1.status_code == 201
    conf1 = await client.post(
        f"/api/v1/sales/orders/{ord1.json()['id']}/confirm",
        json={"expected_version": ord1.json()["version"]},
        headers={**csrf(client), "Idempotency-Key": str(uuid4())},
    )
    assert conf1.status_code == 200, conf1.text

    # Admin turns allow_negative_stock off via settings -> next zero-stock confirm returns 409
    off = await client.patch(
        "/api/v1/organizations/current/settings",
        json={"allow_negative_stock": False},
        headers=csrf(client),
    )
    assert off.status_code == 200
    assert off.json()["allow_negative_stock"] is False

    ord2 = await client.post(
        "/api/v1/sales/orders",
        json={
            "account_id": acc.json()["id"],
            "lines": [{"product_id": prod_id, "quantity": "1.0000"}],
        },
        headers={**csrf(client), "Idempotency-Key": str(uuid4())},
    )
    conf2 = await client.post(
        f"/api/v1/sales/orders/{ord2.json()['id']}/confirm",
        json={"expected_version": ord2.json()["version"]},
        headers={**csrf(client), "Idempotency-Key": str(uuid4())},
    )
    assert conf2.status_code == 409
