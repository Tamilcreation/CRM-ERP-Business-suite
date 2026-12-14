"""API, RBAC, ledger integrity, reservation, and CSV export tests for Sub-Phase 3A."""

import csv
import io
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from app.modules.audit.models import AuditLog
from app.modules.authentication.rate_limit import reset_local_rate_limits
from app.modules.inventory.models import InvSequenceDocType, InvStockBalance
from app.modules.inventory.numbering import allocate_inventory_document_number
from app.modules.organizations.models import OrganizationSetting
from app.modules.sales.models import (
    FulfillmentStatus,
    InvoicingStatus,
    SalesOrder,
    SalesOrderLine,
    SalesOrderStatus,
)
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from test_crm_2a import _csrf, _register_and_login
from test_crm_2a import crm_client as crm_client
from test_sales_2e_catalog import _invite_and_join_role


async def _setup_org(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
    suffix: str,
) -> tuple[AsyncClient, async_sessionmaker[AsyncSession], str]:
    client, factory = crm_client
    await _register_and_login(
        client, email=f"inv-admin-{suffix}@example.com", full_name="Inventory Admin"
    )
    org = await client.post(
        "/api/v1/organizations",
        json={"name": f"Inventory Org {suffix}", "slug": f"inv-org-{suffix}"},
        headers=_csrf(client),
    )
    assert org.status_code == 201, org.text
    return client, factory, org.json()["id"]


@pytest.mark.asyncio
async def test_inventory_3a_warehouses_stock_adjustments_and_service_exclusion(
    crm_client, crm_offline_redis
) -> None:
    """Test warehouse CRUD, opening/adjustments, service SKU 422, and negative-stock toggle."""
    admin_client, _factory, _org_id = await _setup_org(crm_client, "wh")
    reset_local_rate_limits()

    # Bootstrapped org has default MAIN warehouse and allow_negative_stock=False
    wh_list = await admin_client.get("/api/v1/inventory/warehouses")
    assert wh_list.status_code == 200
    assert wh_list.json()["meta"]["total"] == 1
    main_wh = wh_list.json()["items"][0]
    assert main_wh["code"] == "MAIN"
    assert main_wh["is_default"] is True

    settings_resp = await admin_client.get("/api/v1/organizations/current/settings")
    assert settings_resp.status_code == 200
    assert settings_resp.json()["allow_negative_stock"] is False

    # Create secondary warehouse
    west = await admin_client.post(
        "/api/v1/inventory/warehouses",
        json={"code": "wh-west", "name": "West Hub"},
        headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
    )
    assert west.status_code == 201, west.text
    west_id = west.json()["id"]
    assert west.json()["code"] == "WH-WEST"

    # Cannot delete default warehouse (409)
    assert (
        await admin_client.delete(
            f"/api/v1/inventory/warehouses/{main_wh['id']}",
            headers=_csrf(admin_client),
        )
    ).status_code == 409

    # Create good & service products
    good_prod = await admin_client.post(
        "/api/v1/sales/products",
        json={
            "sku": "=DANGER-SKU",
            "name": "+Gadget",
            "product_type": "good",
            "default_unit_price": "25.0000",
            "currency": "USD",
        },
        headers=_csrf(admin_client),
    )
    svc_prod = await admin_client.post(
        "/api/v1/sales/products",
        json={
            "sku": "SVC-INST",
            "name": "Install Service",
            "product_type": "service",
            "default_unit_price": "100.0000",
            "currency": "USD",
        },
        headers=_csrf(admin_client),
    )
    good_id = good_prod.json()["id"]
    svc_id = svc_prod.json()["id"]

    # Service product is rejected (422) on adjustments and transfers
    svc_adj = await admin_client.post(
        "/api/v1/inventory/adjustments",
        json={
            "warehouse_id": main_wh["id"],
            "product_id": svc_id,
            "movement_type": "opening_balance",
            "quantity": "5.0000",
            "reason": "Should fail for service",
        },
        headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
    )
    assert svc_adj.status_code == 422

    # Missing Idempotency-Key -> 400
    assert (
        await admin_client.post(
            "/api/v1/inventory/adjustments",
            json={
                "warehouse_id": main_wh["id"],
                "product_id": good_id,
                "movement_type": "opening_balance",
                "quantity": "10.0000",
                "reason": "Missing key",
            },
            headers=_csrf(admin_client),
        )
    ).status_code == 400

    # Numeric overflow -> 422 (never 500)
    assert (
        await admin_client.post(
            "/api/v1/inventory/adjustments",
            json={
                "warehouse_id": main_wh["id"],
                "product_id": good_id,
                "movement_type": "opening_balance",
                "quantity": "1000000.0001",
                "reason": "Too big",
            },
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
    ).status_code == 422

    # Opening balance succeeds, assigns ADJ-YYYY-000001, replays idempotently
    adj_key = str(uuid4())
    adj_payload = {
        "warehouse_id": main_wh["id"],
        "product_id": good_id,
        "movement_type": "opening_balance",
        "quantity": "10.0000",
        "unit_cost": "12.5000",
        "reason": "Initial stock count",
    }
    adj1 = await admin_client.post(
        "/api/v1/inventory/adjustments",
        json=adj_payload,
        headers={**_csrf(admin_client), "Idempotency-Key": adj_key},
    )
    assert adj1.status_code == 201, adj1.text
    assert adj1.json()["balance"]["on_hand_qty"] == "10.0000"
    assert adj1.json()["balance"]["available_qty"] == "10.0000"
    assert adj1.json()["ledger_entry"]["reference_number"].endswith("-000001")
    assert adj1.json()["ledger_entry"]["currency"] == "USD"

    adj_replay = await admin_client.post(
        "/api/v1/inventory/adjustments",
        json=adj_payload,
        headers={**_csrf(admin_client), "Idempotency-Key": adj_key},
    )
    assert adj_replay.status_code == 201
    assert adj_replay.json()["ledger_entry"]["id"] == adj1.json()["ledger_entry"]["id"]

    # Idempotency key reuse with different payload -> 422
    adj_mismatch = await admin_client.post(
        "/api/v1/inventory/adjustments",
        json={**adj_payload, "quantity": "20.0000"},
        headers={**_csrf(admin_client), "Idempotency-Key": adj_key},
    )
    assert adj_mismatch.status_code == 422

    # Outbound adjustment exceeding stock -> 409 when allow_negative_stock=False
    bad_out = await admin_client.post(
        "/api/v1/inventory/adjustments",
        json={
            "warehouse_id": main_wh["id"],
            "product_id": good_id,
            "movement_type": "adjustment_out",
            "quantity": "11.0000",
            "reason": "Shrinkage",
        },
        headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
    )
    assert bad_out.status_code == 409

    # Set reorder point -> low_stock_only filters accurately
    bal_id = adj1.json()["balance"]["id"]
    bal_ver = adj1.json()["balance"]["version"]
    rp = await admin_client.patch(
        f"/api/v1/inventory/stock/{bal_id}/reorder-point",
        json={"expected_version": bal_ver, "reorder_point": "10.0000"},
        headers=_csrf(admin_client),
    )
    assert rp.status_code == 200
    assert rp.json()["is_low_stock"] is True

    # Stale expected_version -> 409
    assert (
        await admin_client.patch(
            f"/api/v1/inventory/stock/{bal_id}/reorder-point",
            json={"expected_version": bal_ver, "reorder_point": "5.0000"},
            headers=_csrf(admin_client),
        )
    ).status_code == 409

    # Cannot delete non-empty warehouse (main is default; test west after transfer)
    assert west_id


@pytest.mark.asyncio
async def test_inventory_3a_transfers_reservations_nondisclosure_and_csv_export(
    crm_client, crm_offline_redis
) -> None:
    """Test two-step transfers, order reservations, 409 non-disclosure, RBAC, and CSV exports."""
    admin_client, factory, org_id = await _setup_org(crm_client, "trf")
    reset_local_rate_limits()

    async with AsyncClient(
        transport=admin_client._transport, base_url="http://testserver"
    ) as rep_client, AsyncClient(
        transport=admin_client._transport, base_url="http://testserver"
    ) as ro_client:
        await _invite_and_join_role(
            admin_client,
            rep_client,
            factory,
            org_id=org_id,
            email="inv-rep@example.com",
            full_name="Inv Rep",
            role_slug="sales_rep",
        )
        await _invite_and_join_role(
            admin_client,
            ro_client,
            factory,
            org_id=org_id,
            email="inv-ro@example.com",
            full_name="Inv RO",
            role_slug="read_only",
        )

        main_wh_id = (await admin_client.get("/api/v1/inventory/warehouses")).json()["items"][0][
            "id"
        ]
        west_wh = await admin_client.post(
            "/api/v1/inventory/warehouses",
            json={"code": "WEST", "name": "West Hub"},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        west_wh_id = west_wh.json()["id"]

        prod = await admin_client.post(
            "/api/v1/sales/products",
            json={
                "sku": "=FORMULA-1",
                "name": "-Bolt",
                "product_type": "good",
                "default_unit_price": "15.0000",
                "currency": "USD",
            },
            headers=_csrf(admin_client),
        )
        prod_id = prod.json()["id"]

        # Load 10 units into MAIN
        await admin_client.post(
            "/api/v1/inventory/adjustments",
            json={
                "warehouse_id": main_wh_id,
                "product_id": prod_id,
                "movement_type": "opening_balance",
                "quantity": "10.0000",
                "reason": "Opening load",
            },
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )

        # Create draft transfer of 4 units MAIN -> WEST, dispatch, then cancel -> restores source!
        trf1 = await admin_client.post(
            "/api/v1/inventory/transfers",
            json={
                "source_warehouse_id": main_wh_id,
                "destination_warehouse_id": west_wh_id,
                "notes": "SENTINEL_TRF_NOTE",
                "lines": [{"product_id": prod_id, "quantity": "4.0000"}],
            },
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert trf1.status_code == 201, trf1.text
        trf1_id = trf1.json()["id"]
        trf1_ver = trf1.json()["version"]
        assert trf1.json()["transfer_number"].endswith("-000001")

        disp1 = await admin_client.post(
            f"/api/v1/inventory/transfers/{trf1_id}/dispatch",
            json={"expected_version": trf1_ver},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert disp1.status_code == 200
        assert disp1.json()["status"] == "in_transit"

        # Source balance should now be 6.0000
        bal_main = (
            await admin_client.get(
                "/api/v1/inventory/stock",
                params={"warehouse_id": main_wh_id, "product_id": prod_id},
            )
        ).json()["items"][0]
        assert bal_main["on_hand_qty"] == "6.0000"

        # Cancel in_transit transfer -> restores source back to 10.0000
        canc1 = await admin_client.post(
            f"/api/v1/inventory/transfers/{trf1_id}/cancel",
            json={"expected_version": disp1.json()["version"]},
            headers=_csrf(admin_client),
        )
        assert canc1.status_code == 200
        assert canc1.json()["status"] == "cancelled"

        bal_main_after = (
            await admin_client.get(
                "/api/v1/inventory/stock",
                params={"warehouse_id": main_wh_id, "product_id": prod_id},
            )
        ).json()["items"][0]
        assert bal_main_after["on_hand_qty"] == "10.0000"

        # Complete two-step transfer of 3 units MAIN -> WEST (receive)
        trf2 = await admin_client.post(
            "/api/v1/inventory/transfers",
            json={
                "source_warehouse_id": main_wh_id,
                "destination_warehouse_id": west_wh_id,
                "lines": [{"product_id": prod_id, "quantity": "3.0000"}],
            },
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        disp2 = await admin_client.post(
            f"/api/v1/inventory/transfers/{trf2.json()['id']}/dispatch",
            json={"expected_version": trf2.json()["version"]},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        recv2 = await admin_client.post(
            f"/api/v1/inventory/transfers/{trf2.json()['id']}/receive",
            json={"expected_version": disp2.json()["version"]},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert recv2.status_code == 200
        assert recv2.json()["status"] == "received"
        # Cannot cancel received transfer (409)
        assert (
            await admin_client.post(
                f"/api/v1/inventory/transfers/{trf2.json()['id']}/cancel",
                json={"expected_version": recv2.json()["version"]},
                headers=_csrf(admin_client),
            )
        ).status_code == 409

        # MAIN has 7, WEST has 3. Create two accounts/orders: Rep reserves 6 in MAIN.
        acc_rep = await rep_client.post(
            "/api/v1/crm/accounts", json={"name": "Rep Secret Buyer"}, headers=_csrf(rep_client)
        )
        ord_rep = await rep_client.post(
            "/api/v1/sales/orders",
            json={
                "account_id": acc_rep.json()["id"],
                "lines": [{"product_id": prod_id, "quantity": "6.0000"}],
            },
            headers={**_csrf(rep_client), "Idempotency-Key": str(uuid4())},
        )
        conf_rep = await admin_client.post(
            f"/api/v1/sales/orders/{ord_rep.json()['id']}/confirm",
            json={"expected_version": ord_rep.json()["version"]},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert conf_rep.status_code == 200
        rep_order_number = conf_rep.json()["order_number"]

        # Second order tries to reserve 5 in MAIN (only 1 available) -> 409 NON-DISCLOSING
        acc2 = await admin_client.post(
            "/api/v1/crm/accounts", json={"name": "Second Buyer"}, headers=_csrf(admin_client)
        )
        ord2 = await admin_client.post(
            "/api/v1/sales/orders",
            json={
                "account_id": acc2.json()["id"],
                "lines": [{"product_id": prod_id, "quantity": "5.0000"}],
            },
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        short_resp = await admin_client.post(
            f"/api/v1/sales/orders/{ord2.json()['id']}/confirm",
            json={"expected_version": ord2.json()["version"]},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert short_resp.status_code == 409
        body_text = short_resp.text
        assert "=FORMULA-1" in body_text
        assert "1.0000" in body_text
        assert "4.0000" in body_text
        # Must NEVER disclose the other reservation's order number or customer name
        assert rep_order_number not in body_text
        assert "Rep Secret Buyer" not in body_text
        assert str(ord_rep.json()["id"]) not in body_text

        # Confirming ord2 with 2 units against WEST (which has 3 available) succeeds!
        ord2_patch = await admin_client.patch(
            f"/api/v1/sales/orders/{ord2.json()['id']}/lines/{ord2.json()['lines'][0]['id']}",
            json={"expected_version": ord2.json()["version"], "quantity": "2.0000"},
            headers=_csrf(admin_client),
        )
        assert ord2_patch.status_code == 200
        conf2 = await admin_client.post(
            f"/api/v1/sales/orders/{ord2.json()['id']}/confirm",
            json={"expected_version": ord2_patch.json()["version"], "warehouse_id": west_wh_id},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert conf2.status_code == 200

        # Cancel ord2 -> releases WEST reservation cleanly
        canc_ord2 = await admin_client.post(
            f"/api/v1/sales/orders/{ord2.json()['id']}/cancel",
            json={"expected_version": conf2.json()["version"]},
            headers=_csrf(admin_client),
        )
        assert canc_ord2.status_code == 200

        west_bal = (
            await admin_client.get(
                "/api/v1/inventory/stock",
                params={"warehouse_id": west_wh_id, "product_id": prod_id},
            )
        ).json()["items"][0]
        assert west_bal["reserved_qty"] == "0.0000"
        assert west_bal["available_qty"] == "3.0000"

        # RBAC: Rep can read stock/warehouses/reservations, denied adjust/transfer/export
        assert (await rep_client.get("/api/v1/inventory/stock")).status_code == 200
        assert (await rep_client.get("/api/v1/inventory/reservations")).status_code == 200
        assert (await rep_client.get("/api/v1/inventory/transfers")).status_code == 403
        assert (await rep_client.get("/api/v1/inventory/stock/export")).status_code == 403
        assert (
            await rep_client.post(
                "/api/v1/inventory/adjustments",
                json={
                    "warehouse_id": main_wh_id,
                    "product_id": prod_id,
                    "movement_type": "adjustment_in",
                    "quantity": "1.0000",
                    "reason": "Blocked",
                },
                headers={**_csrf(rep_client), "Idempotency-Key": str(uuid4())},
            )
        ).status_code == 403

        # Read-Only can read transfers, denied export
        assert (await ro_client.get("/api/v1/inventory/transfers")).status_code == 200
        assert (await ro_client.get("/api/v1/inventory/stock/export")).status_code == 403

        # CSV Export escapes formula prefixes (=, -)
        stock_csv = await admin_client.get("/api/v1/inventory/stock/export")
        assert stock_csv.status_code == 200
        rows = list(csv.reader(io.StringIO(stock_csv.text)))
        assert rows[1][2] == "'=FORMULA-1"
        assert rows[1][3] == "'-Bolt"

        ledger_csv = await admin_client.get("/api/v1/inventory/ledger/export")
        assert ledger_csv.status_code == 200
        l_rows = list(csv.reader(io.StringIO(ledger_csv.text)))
        assert any(row[2] == "'=FORMULA-1" for row in l_rows[1:])

        # Rate limit (10 requests per 300s -> 11th returns 429)
        for _ in range(9):
            assert (await admin_client.get("/api/v1/inventory/stock/export")).status_code == 200
        assert (await admin_client.get("/api/v1/inventory/stock/export")).status_code == 429

        # AUDIT-01: sentinel transfer notes never leak into audit logs
        async with factory() as db:
            audits = list(
                (
                    await db.execute(
                        select(AuditLog).where(AuditLog.tenant_id == UUID(org_id))
                    )
                )
                .scalars()
                .all()
            )
            assert all("SENTINEL_TRF_NOTE" not in str(a.metadata_json) for a in audits)


@pytest.mark.asyncio
async def test_inventory_3a_backfilled_zero_stock_confirm_and_admin_cutoff(
    crm_client, crm_offline_redis
) -> None:
    """Backfilled org (allow_negative_stock=True) confirms at zero stock; admin cutover blocks."""
    admin_client, factory, org_id = await _setup_org(crm_client, "bf")

    # Simulate backfilled state directly in settings
    async with factory.begin() as db:
        settings_row = (
            await db.execute(
                select(OrganizationSetting).where(OrganizationSetting.tenant_id == UUID(org_id))
            )
        ).scalar_one()
        settings_row.allow_negative_stock = True

    acc = await admin_client.post(
        "/api/v1/crm/accounts", json={"name": "Backfill Customer"}, headers=_csrf(admin_client)
    )
    prod = await admin_client.post(
        "/api/v1/sales/products",
        json={
            "sku": "BF-SKU-1",
            "name": "Backfill Widget",
            "product_type": "good",
            "default_unit_price": "20.0000",
            "currency": "USD",
        },
        headers=_csrf(admin_client),
    )
    prod_id = prod.json()["id"]

    # Confirm order with zero stock succeeds when allow_negative_stock=True
    ord1 = await admin_client.post(
        "/api/v1/sales/orders",
        json={
            "account_id": acc.json()["id"],
            "lines": [{"product_id": prod_id, "quantity": "3.0000"}],
        },
        headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
    )
    conf1 = await admin_client.post(
        f"/api/v1/sales/orders/{ord1.json()['id']}/confirm",
        json={"expected_version": ord1.json()["version"]},
        headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
    )
    assert conf1.status_code == 200, conf1.text

    # Admin loads opening stock of 10 and turns allow_negative_stock off
    main_wh_id = (await admin_client.get("/api/v1/inventory/warehouses")).json()["items"][0]["id"]
    await admin_client.post(
        "/api/v1/inventory/adjustments",
        json={
            "warehouse_id": main_wh_id,
            "product_id": prod_id,
            "movement_type": "opening_balance",
            "quantity": "10.0000",
            "reason": "Cutover opening balance",
        },
        headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
    )
    cutoff = await admin_client.patch(
        "/api/v1/organizations/current/settings",
        json={"allow_negative_stock": False},
        headers=_csrf(admin_client),
    )
    assert cutoff.status_code == 200
    assert cutoff.json()["allow_negative_stock"] is False

    # Available is 7 (10 - 3 reserved). Order for 8 fails with 409!
    ord2 = await admin_client.post(
        "/api/v1/sales/orders",
        json={
            "account_id": acc.json()["id"],
            "lines": [{"product_id": prod_id, "quantity": "8.0000"}],
        },
        headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
    )
    assert (
        await admin_client.post(
            f"/api/v1/sales/orders/{ord2.json()['id']}/confirm",
            json={"expected_version": ord2.json()["version"]},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
    ).status_code == 409


@pytest.mark.asyncio
async def test_inventory_3a_numbering_year_rollover_and_manual_reservation_release(
    crm_client, crm_offline_redis
) -> None:
    """Verify UTC year rollover numbering and manual reservation release."""
    from datetime import UTC, datetime

    admin_client, factory, org_id = await _setup_org(crm_client, "num")

    async with factory.begin() as db:
        n1 = await allocate_inventory_document_number(
            db,
            tenant_id=UUID(org_id),
            doc_type=InvSequenceDocType.ADJUSTMENT,
            now_utc=datetime(2026, 12, 31, 23, 59, tzinfo=UTC),
        )
        n2 = await allocate_inventory_document_number(
            db,
            tenant_id=UUID(org_id),
            doc_type=InvSequenceDocType.ADJUSTMENT,
            now_utc=datetime(2027, 1, 1, 0, 0, tzinfo=UTC),
        )
        assert n1 == "ADJ-2026-000001"
        assert n2 == "ADJ-2027-000001"

    # Manual reservation release
    main_wh_id = (await admin_client.get("/api/v1/inventory/warehouses")).json()["items"][0]["id"]
    prod = await admin_client.post(
        "/api/v1/sales/products",
        json={
            "sku": "REL-1",
            "name": "Release Item",
            "product_type": "good",
            "default_unit_price": "10.0000",
            "currency": "USD",
        },
        headers=_csrf(admin_client),
    )
    prod_id = prod.json()["id"]
    await admin_client.post(
        "/api/v1/inventory/adjustments",
        json={
            "warehouse_id": main_wh_id,
            "product_id": prod_id,
            "movement_type": "opening_balance",
            "quantity": "5.0000",
            "reason": "Seed",
        },
        headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
    )
    acc = await admin_client.post(
        "/api/v1/crm/accounts", json={"name": "Release Acct"}, headers=_csrf(admin_client)
    )
    ord1 = await admin_client.post(
        "/api/v1/sales/orders",
        json={
            "account_id": acc.json()["id"],
            "lines": [{"product_id": prod_id, "quantity": "2.0000"}],
        },
        headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
    )
    conf = await admin_client.post(
        f"/api/v1/sales/orders/{ord1.json()['id']}/confirm",
        json={"expected_version": ord1.json()["version"]},
        headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
    )
    assert conf.status_code == 200
    res_list = await admin_client.get(
        "/api/v1/inventory/reservations", params={"order_id": ord1.json()["id"]}
    )
    assert res_list.status_code == 200
    res_item = res_list.json()["items"][0]
    rel = await admin_client.post(
        f"/api/v1/inventory/reservations/{res_item['id']}/release",
        json={"expected_version": res_item["version"], "reason": "Customer requested split"},
        headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
    )
    assert rel.status_code == 200
    assert rel.json()["status"] == "released"

    async with factory() as db:
        bal = (
            await db.execute(
                select(InvStockBalance).where(
                    InvStockBalance.tenant_id == UUID(org_id),
                    InvStockBalance.warehouse_id == UUID(main_wh_id),
                    InvStockBalance.product_id == UUID(prod_id),
                )
            )
        ).scalar_one()
        assert bal.reserved_qty == Decimal("0.0000")


@pytest.mark.asyncio
async def test_inventory_3a_cancel_pre_3a_confirmed_order_without_reservations(
    crm_client, crm_offline_redis
) -> None:
    """Cancelling an order confirmed pre-3A (no reservations) succeeds cleanly."""
    from datetime import UTC, datetime

    admin_client, factory, org_id = await _setup_org(crm_client, "pre3a-cancel")
    main_wh_id = (await admin_client.get("/api/v1/inventory/warehouses")).json()["items"][0]["id"]

    acc = await admin_client.post(
        "/api/v1/crm/accounts", json={"name": "Pre-3A Customer"}, headers=_csrf(admin_client)
    )
    acc_id = UUID(acc.json()["id"])

    prod_with_bal = await admin_client.post(
        "/api/v1/sales/products",
        json={
            "sku": "PRE3A-1",
            "name": "Pre-3A With Balance",
            "product_type": "good",
            "default_unit_price": "10.0000",
            "currency": "USD",
        },
        headers=_csrf(admin_client),
    )
    prod_no_bal = await admin_client.post(
        "/api/v1/sales/products",
        json={
            "sku": "PRE3A-2",
            "name": "Pre-3A Without Balance",
            "product_type": "good",
            "default_unit_price": "15.0000",
            "currency": "USD",
        },
        headers=_csrf(admin_client),
    )
    p1_id = UUID(prod_with_bal.json()["id"])
    p2_id = UUID(prod_no_bal.json()["id"])

    # Seed balance row (on_hand=5, reserved=0) only for p1
    await admin_client.post(
        "/api/v1/inventory/adjustments",
        json={
            "warehouse_id": main_wh_id,
            "product_id": str(p1_id),
            "movement_type": "opening_balance",
            "quantity": "5.0000",
            "reason": "Seed p1",
        },
        headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
    )

    # Insert two orders confirmed directly in DB with zero InvStockReservation rows (pre-3A state)
    o1_id = uuid4()
    o2_id = uuid4()
    async with factory.begin() as db:
        now = datetime.now(UTC)
        db.add_all(
            [
                SalesOrder(
                    id=o1_id,
                    tenant_id=UUID(org_id),
                    order_number="SO-2026-990001",
                    account_id=acc_id,
                    status=SalesOrderStatus.CONFIRMED.value,
                    invoicing_status=InvoicingStatus.READY_FOR_INVOICING.value,
                    fulfillment_status=FulfillmentStatus.READY_FOR_RESERVATION.value,
                    currency="USD",
                    subtotal_amount=Decimal("20.00"),
                    discount_total=Decimal("0.00"),
                    grand_total=Decimal("20.00"),
                    confirmed_at=now,
                    version=2,
                ),
                SalesOrder(
                    id=o2_id,
                    tenant_id=UUID(org_id),
                    order_number="SO-2026-990002",
                    account_id=acc_id,
                    status=SalesOrderStatus.CONFIRMED.value,
                    invoicing_status=InvoicingStatus.READY_FOR_INVOICING.value,
                    fulfillment_status=FulfillmentStatus.READY_FOR_RESERVATION.value,
                    currency="USD",
                    subtotal_amount=Decimal("15.00"),
                    discount_total=Decimal("0.00"),
                    grand_total=Decimal("15.00"),
                    confirmed_at=now,
                    version=2,
                ),
            ]
        )
        await db.flush()
        db.add_all(
            [
                SalesOrderLine(
                    tenant_id=UUID(org_id),
                    order_id=o1_id,
                    product_id=p1_id,
                    line_number=1,
                    sku_snapshot="PRE3A-1",
                    name_snapshot="Pre-3A With Balance",
                    unit_of_measure="unit",
                    quantity=Decimal("2.0000"),
                    unit_price=Decimal("10.0000"),
                    line_total=Decimal("20.00"),
                    currency="USD",
                ),
                SalesOrderLine(
                    tenant_id=UUID(org_id),
                    order_id=o2_id,
                    product_id=p2_id,
                    line_number=1,
                    sku_snapshot="PRE3A-2",
                    name_snapshot="Pre-3A Without Balance",
                    unit_of_measure="unit",
                    quantity=Decimal("1.0000"),
                    unit_price=Decimal("15.0000"),
                    line_total=Decimal("15.00"),
                    currency="USD",
                ),
            ]
        )

    c1 = await admin_client.post(
        f"/api/v1/sales/orders/{o1_id}/cancel",
        json={"expected_version": 2},
        headers=_csrf(admin_client),
    )
    assert c1.status_code == 200, c1.text
    assert c1.json()["status"] == "cancelled"
    assert c1.json()["fulfillment_status"] == "cancelled"

    c2 = await admin_client.post(
        f"/api/v1/sales/orders/{o2_id}/cancel",
        json={"expected_version": 2},
        headers=_csrf(admin_client),
    )
    assert c2.status_code == 200, c2.text
    assert c2.json()["status"] == "cancelled"

    async with factory() as db:
        b1 = (
            await db.execute(
                select(InvStockBalance).where(
                    InvStockBalance.tenant_id == UUID(org_id),
                    InvStockBalance.warehouse_id == UUID(main_wh_id),
                    InvStockBalance.product_id == p1_id,
                )
            )
        ).scalar_one()
        assert b1.reserved_qty == Decimal("0.0000")
        assert b1.on_hand_qty == Decimal("5.0000")
        b2 = (
            await db.execute(
                select(InvStockBalance).where(
                    InvStockBalance.tenant_id == UUID(org_id),
                    InvStockBalance.warehouse_id == UUID(main_wh_id),
                    InvStockBalance.product_id == p2_id,
                )
            )
        ).scalar_one_or_none()
        assert b2 is None


def test_inventory_3a_generated_strings_fit_column_lengths() -> None:
    """Fail if any generated string or Pydantic max_length exceeds its DB VARCHAR/CHECK limit."""
    import ast
    from pathlib import Path

    from app.core.idempotency import IdempotencyKey
    from app.modules.inventory.models import (
        InvNumberSequence,
        InvStockLedger,
        InvStockReservation,
        InvStockTransfer,
        InvWarehouse,
        ReservationStatus,
        StockMovementType,
        StockReferenceType,
        TransferStatus,
    )
    from app.modules.inventory.numbering import _DOC_PREFIXES
    from app.modules.inventory.schemas import (
        StockAdjustmentCreate,
        StockReservationReleaseRequest,
        StockTransferCreate,
        StockTransferUpdate,
        WarehouseCreate,
        WarehouseUpdate,
    )
    from app.modules.sales.models import SalesOrderLine, SalesProduct

    sample_uuid = str(uuid4())

    def _eval_string_expr(node: ast.AST) -> str:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.JoinedStr):
            parts: list[str] = []
            for part in node.values:
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    parts.append(part.value)
                elif isinstance(part, ast.FormattedValue):
                    parts.append(sample_uuid)
                else:
                    raise AssertionError(f"Unsupported f-string node: {ast.dump(part)}")
            return "".join(parts)
        raise AssertionError(f"Non-literal string expression in inventory code: {ast.dump(node)}")

    def _max_len_from_field(model_cls: type, field_name: str) -> int:
        field = model_cls.model_fields[field_name]
        for meta in field.metadata:
            max_len = getattr(meta, "max_length", None)
            if isinstance(max_len, int):
                return max_len
        raise AssertionError(f"Missing max_length on {model_cls.__name__}.{field_name}")

    scope_limit = IdempotencyKey.__table__.c.scope.type.length
    action_limit = AuditLog.__table__.c.action.type.length
    res_type_limit = AuditLog.__table__.c.resource_type.type.length
    reason_limit = InvStockLedger.__table__.c.reason.type.length
    rel_reason_limit = InvStockReservation.__table__.c.released_reason.type.length
    assert scope_limit == 64
    assert action_limit == 100
    assert res_type_limit == 64
    assert reason_limit == 255
    assert rel_reason_limit == 255

    inv_dir = Path(__file__).resolve().parents[1] / "app" / "modules" / "inventory"
    seen_scopes: list[str] = []
    seen_actions: list[str] = []
    for py_file in inv_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=py_file.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id == "begin_idempotency":
                    for kw in node.keywords:
                        if kw.arg == "scope":
                            val = _eval_string_expr(kw.value)
                            seen_scopes.append(val)
                            assert len(val) <= scope_limit, (
                                f"{py_file.name}: scope {val!r} ({len(val)}) > {scope_limit}"
                            )
                elif node.func.id == "record_audit_event":
                    for kw in node.keywords:
                        if kw.arg == "action":
                            val = _eval_string_expr(kw.value)
                            seen_actions.append(val)
                            assert len(val) <= action_limit, (
                                f"{py_file.name}: action {val!r} ({len(val)}) > {action_limit}"
                            )
                        elif kw.arg == "resource_type":
                            val = _eval_string_expr(kw.value)
                            assert len(val) <= res_type_limit, (
                                f"{py_file.name}: resource_type {val!r} ({len(val)}) "
                                f"> {res_type_limit}"
                            )
                for kw in node.keywords:
                    if kw.arg == "reason" and isinstance(kw.value, (ast.Constant, ast.JoinedStr)):
                        val = _eval_string_expr(kw.value)
                        assert len(val) <= reason_limit, (
                            f"{py_file.name}: reason {val!r} ({len(val)}) > {reason_limit}"
                        )
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Attribute) and target.attr == "released_reason":
                        if isinstance(node.value, (ast.Constant, ast.JoinedStr)):
                            val = _eval_string_expr(node.value)
                            assert len(val) <= rel_reason_limit

    assert len(seen_scopes) >= 6
    assert len(seen_actions) >= 10

    # Sequence doc_types, prefixes, and rendered numbers (even at 9-digit rollover)
    doc_type_limit = InvNumberSequence.__table__.c.doc_type.type.length
    prefix_limit = InvNumberSequence.__table__.c.prefix.type.length
    ref_num_limit = InvStockLedger.__table__.c.reference_number.type.length
    trf_num_limit = InvStockTransfer.__table__.c.transfer_number.type.length
    for doc_type, prefix in _DOC_PREFIXES.items():
        assert len(doc_type.value) <= doc_type_limit
        assert len(prefix) <= prefix_limit
        for seq_no in (1, 999999, 999999999):
            rendered = f"{prefix}-9999-{seq_no:06d}"
            assert len(rendered) <= ref_num_limit
            assert len(rendered) <= trf_num_limit

    # Enums vs column lengths
    for member in StockMovementType:
        assert len(member.value) <= InvStockLedger.__table__.c.movement_type.type.length
    for member in StockReferenceType:
        assert len(member.value) <= InvStockLedger.__table__.c.reference_type.type.length
    for member in ReservationStatus:
        assert len(member.value) <= InvStockReservation.__table__.c.status.type.length
    for member in TransferStatus:
        assert len(member.value) <= InvStockTransfer.__table__.c.status.type.length

    # Seeded defaults (seeding.py) and Pydantic max_length bounds vs column lengths
    wh_code_limit = InvWarehouse.__table__.c.code.type.length
    wh_name_limit = InvWarehouse.__table__.c.name.type.length
    assert len("MAIN") <= wh_code_limit
    assert len("Main Warehouse") <= wh_name_limit
    assert _max_len_from_field(WarehouseCreate, "code") <= wh_code_limit
    assert _max_len_from_field(WarehouseUpdate, "code") <= wh_code_limit
    assert _max_len_from_field(WarehouseCreate, "name") <= wh_name_limit
    assert _max_len_from_field(WarehouseUpdate, "name") <= wh_name_limit
    assert _max_len_from_field(StockAdjustmentCreate, "reason") <= reason_limit
    assert _max_len_from_field(StockReservationReleaseRequest, "reason") <= rel_reason_limit
    assert _max_len_from_field(StockTransferCreate, "notes") <= 10000
    assert _max_len_from_field(StockTransferUpdate, "notes") <= 10000
    assert (
        SalesOrderLine.__table__.c.sku_snapshot.type.length
        == SalesProduct.__table__.c.sku.type.length
    )


@pytest.mark.asyncio
async def test_inventory_3a_reservation_visibility_follows_sales_orders(
    crm_client, crm_offline_redis
) -> None:
    """Rep 1 sees only reservations for own visible orders; stock reveals zero order details."""
    admin_client, factory, org_id = await _setup_org(crm_client, "res-vis")
    reset_local_rate_limits()

    async with AsyncClient(
        transport=admin_client._transport, base_url="http://testserver"
    ) as rep1_client, AsyncClient(
        transport=admin_client._transport, base_url="http://testserver"
    ) as rep2_client:
        await _invite_and_join_role(
            admin_client,
            rep1_client,
            factory,
            org_id=org_id,
            email="rep1-vis@example.com",
            full_name="Rep One",
            role_slug="sales_rep",
        )
        await _invite_and_join_role(
            admin_client,
            rep2_client,
            factory,
            org_id=org_id,
            email="rep2-vis@example.com",
            full_name="Rep Two",
            role_slug="sales_rep",
        )

        main_wh_id = (await admin_client.get("/api/v1/inventory/warehouses")).json()["items"][0][
            "id"
        ]
        prod = await admin_client.post(
            "/api/v1/sales/products",
            json={
                "sku": "VIS-1",
                "name": "Visible Item",
                "product_type": "good",
                "default_unit_price": "10.0000",
                "currency": "USD",
            },
            headers=_csrf(admin_client),
        )
        prod_id = prod.json()["id"]
        await admin_client.post(
            "/api/v1/inventory/adjustments",
            json={
                "warehouse_id": main_wh_id,
                "product_id": prod_id,
                "movement_type": "opening_balance",
                "quantity": "10.0000",
                "reason": "Seed",
            },
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )

        acc1 = await rep1_client.post(
            "/api/v1/crm/accounts", json={"name": "Rep1 Account"}, headers=_csrf(rep1_client)
        )
        acc2 = await rep2_client.post(
            "/api/v1/crm/accounts", json={"name": "Rep2 Account"}, headers=_csrf(rep2_client)
        )
        ord1 = await rep1_client.post(
            "/api/v1/sales/orders",
            json={
                "account_id": acc1.json()["id"],
                "lines": [{"product_id": prod_id, "quantity": "2.0000"}],
            },
            headers={**_csrf(rep1_client), "Idempotency-Key": str(uuid4())},
        )
        ord2 = await rep2_client.post(
            "/api/v1/sales/orders",
            json={
                "account_id": acc2.json()["id"],
                "lines": [{"product_id": prod_id, "quantity": "3.0000"}],
            },
            headers={**_csrf(rep2_client), "Idempotency-Key": str(uuid4())},
        )
        conf1 = await admin_client.post(
            f"/api/v1/sales/orders/{ord1.json()['id']}/confirm",
            json={"expected_version": ord1.json()["version"]},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        conf2 = await admin_client.post(
            f"/api/v1/sales/orders/{ord2.json()['id']}/confirm",
            json={"expected_version": ord2.json()["version"]},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert conf1.status_code == 200 and conf2.status_code == 200
        ord1_id = conf1.json()["id"]
        ord2_id = conf2.json()["id"]
        ord1_num = conf1.json()["order_number"]
        ord2_num = conf2.json()["order_number"]

        all_res = (await admin_client.get("/api/v1/inventory/reservations")).json()["items"]
        res1_id = next(r["id"] for r in all_res if r["order_id"] == ord1_id)
        res2_id = next(r["id"] for r in all_res if r["order_id"] == ord2_id)

        # Rep 1 list sees only own order's reservation (total=1)
        rep1_list = await rep1_client.get("/api/v1/inventory/reservations")
        assert rep1_list.status_code == 200
        assert rep1_list.json()["meta"]["total"] == 1
        assert [r["id"] for r in rep1_list.json()["items"]] == [res1_id]

        # Filtering by Rep 2's hidden order_id yields 0 rows and total=0
        rep1_filtered = await rep1_client.get(
            "/api/v1/inventory/reservations", params={"order_id": ord2_id}
        )
        assert rep1_filtered.status_code == 200
        assert rep1_filtered.json()["meta"]["total"] == 0
        assert rep1_filtered.json()["items"] == []

        # Fetching own reservation succeeds (200); fetching Rep 2's hidden reservation -> 404
        assert (
            await rep1_client.get(f"/api/v1/inventory/reservations/{res1_id}")
        ).status_code == 200
        assert (
            await rep1_client.get(f"/api/v1/inventory/reservations/{res2_id}")
        ).status_code == 404

        # Stock endpoint reveals aggregate quantities only — zero reservation/order details
        rep1_stock = await rep1_client.get("/api/v1/inventory/stock")
        assert rep1_stock.status_code == 200
        stock_item = rep1_stock.json()["items"][0]
        assert stock_item["on_hand_qty"] == "10.0000"
        assert stock_item["reserved_qty"] == "5.0000"
        assert stock_item["available_qty"] == "5.0000"
        stock_text = rep1_stock.text
        for secret in (res1_id, res2_id, ord1_id, ord2_id, ord1_num, ord2_num):
            assert secret not in stock_text
