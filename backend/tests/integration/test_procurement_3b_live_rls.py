"""Live PostgreSQL 16 concurrency, lock-order, non-disclosure, SoD, and backfill tests for 3B."""

import asyncio
import os
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from app.core.database import get_session_factory, set_tenant_context
from app.modules.inventory.models import (
    InvStockBalance,
    InvStockLedger,
    StockMovementType,
    StockReferenceType,
    WacStatus,
)
from app.modules.inventory.stock_service import ensure_and_lock_stock_balances
from app.modules.organizations.models import OrganizationSetting
from app.modules.procurement.models import ProcPurchaseOrder, ProcSupplier
from app.modules.rbac.models import Role
from app.modules.sales.models import SalesProduct
from app.scripts.backfill_procurement_3b import run_backfill
from httpx import AsyncClient
from sqlalchemy import select

from integration.test_crm_2c_live_rls import crm_2c_live_admin as crm_2c_live_admin
from integration.test_crm_2c_live_rls import crm_2c_live_client as crm_2c_live_client
from integration.test_crm_2c_live_rls import csrf

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LIVE_INFRA_TESTS") != "1",
    reason="RUN_LIVE_INFRA_TESTS != 1; skipping live 3B concurrency/RLS tests.",
)


async def _invite_member(
    admin_client: AsyncClient,
    org_id: UUID,
    *,
    email: str,
    full_name: str,
    role_id: UUID,
) -> tuple[AsyncClient, str]:
    from app.core.email import clear_sent_invitation_emails, get_sent_invitation_emails

    clear_sent_invitation_emails()
    inv = await admin_client.post(
        "/api/v1/invitations",
        json={"email": email, "role_id": str(role_id)},
        headers=csrf(admin_client),
    )
    assert inv.status_code == 201, inv.text
    token = get_sent_invitation_emails()[0].invite_token

    async with AsyncClient(
        transport=admin_client._transport,
        base_url="http://testserver",
    ) as setup_client:
        reg = await setup_client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": "Enterprise#Pass2026!", "full_name": full_name},
        )
        assert reg.status_code == 201, reg.text
        login = await setup_client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "Enterprise#Pass2026!"},
        )
        assert login.status_code == 200, login.text
        acc = await setup_client.post(
            "/api/v1/invitations/accept",
            json={"token": token},
            headers=csrf(setup_client),
        )
        assert acc.status_code == 200, acc.text
        sw = await setup_client.post(
            "/api/v1/auth/switch-organization",
            json={"organization_id": str(org_id)},
            headers=csrf(setup_client),
        )
        assert sw.status_code == 200, sw.text
        member_client = AsyncClient(
            transport=admin_client._transport,
            base_url="http://testserver",
        )
        member_client.cookies.update(setup_client.cookies)
        return member_client, str(acc.json()["membership_id"])


async def test_live_3b_concurrent_grn_double_post_over_receipt_reversal_and_pr_convert(
    crm_2c_live_admin: tuple[AsyncClient, UUID],
) -> None:
    """Verify real Postgres row locks serialize PR convert, GRN post, tolerance, and RTS."""
    c1, tenant_id = crm_2c_live_admin

    factory = get_session_factory()
    async with factory() as db:
        await set_tenant_context(db, tenant_id)
        mgr_role_id = (
            await db.execute(
                select(Role.id).where(Role.tenant_id == tenant_id, Role.slug == "sales_manager")
            )
        ).scalar_one()

    c2, _mgr_mid = await _invite_member(
        c1,
        tenant_id,
        email=f"mgr-race-{uuid4().hex[:6]}@example.com",
        full_name="Race Manager",
        role_id=mgr_role_id,
    )
    c1_dup = AsyncClient(transport=c1._transport, base_url="http://testserver")
    c1_dup.cookies.update(c1.cookies)

    try:
        async with c2, c1_dup:
            wh_list = await c1.get("/api/v1/inventory/warehouses")
            assert wh_list.status_code == 200
            wh_id = wh_list.json()["items"][0]["id"]

            prod_resp = await c1.post(
                "/api/v1/sales/products",
                json={
                    "sku": f"PROC-RACE-{uuid4().hex[:6]}",
                    "name": "Race Widget",
                    "product_type": "good",
                    "default_unit_price": "25.00",
                    "currency": "USD",
                },
                headers=csrf(c1),
            )
            assert prod_resp.status_code == 201
            prod_id = prod_resp.json()["id"]

            sup_resp = await c1.post(
                "/api/v1/procurement/suppliers",
                json={"code": f"SUP-{uuid4().hex[:6]}", "name": "Race Supplier"},
                headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
            )
            assert sup_resp.status_code == 201
            sup_id = sup_resp.json()["id"]

            # 1. Concurrent PR convert-to-po -> [201, 409]
            pr = await c2.post(
                "/api/v1/procurement/requisitions",
                json={
                    "warehouse_id": wh_id,
                    "lines": [
                        {
                            "product_id": prod_id,
                            "quantity": "10.0000",
                            "estimated_unit_cost": "10.0000",
                        }
                    ],
                },
                headers={**csrf(c2), "Idempotency-Key": str(uuid4())},
            )
            assert pr.status_code == 201
            pr_id = pr.json()["id"]
            sub = await c2.post(
                f"/api/v1/procurement/requisitions/{pr_id}/submit",
                json={"expected_version": 1},
                headers={**csrf(c2), "Idempotency-Key": str(uuid4())},
            )
            assert sub.status_code == 200
            appr = await c1.post(
                f"/api/v1/procurement/requisitions/{pr_id}/approve",
                json={"expected_version": 2},
                headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
            )
            assert appr.status_code == 200

            conv1, conv2 = await asyncio.gather(
                c1.post(
                    f"/api/v1/procurement/requisitions/{pr_id}/convert-to-po",
                    json={"expected_version": 3, "supplier_id": sup_id, "warehouse_id": wh_id},
                    headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
                ),
                c1_dup.post(
                    f"/api/v1/procurement/requisitions/{pr_id}/convert-to-po",
                    json={"expected_version": 3, "supplier_id": sup_id, "warehouse_id": wh_id},
                    headers={**csrf(c1_dup), "Idempotency-Key": str(uuid4())},
                ),
            )
            assert sorted([conv1.status_code, conv2.status_code]) == [201, 409]

            # 2. Direct PO (qty 10, 0% tolerance), approved by mgr -> test GRN races
            po_resp = await c1.post(
                "/api/v1/procurement/orders",
                json={
                    "supplier_id": sup_id,
                    "warehouse_id": wh_id,
                    "lines": [
                        {
                            "product_id": prod_id,
                            "quantity": "10.0000",
                            "unit_cost": "12.0000",
                            "over_receipt_tolerance_pct": "0.00",
                        }
                    ],
                },
                headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
            )
            assert po_resp.status_code == 201
            po_id = po_resp.json()["id"]
            po_line_id = po_resp.json()["lines"][0]["id"]
            assert (
                await c2.post(
                    f"/api/v1/procurement/orders/{po_id}/approve",
                    json={"expected_version": 1},
                    headers={**csrf(c2), "Idempotency-Key": str(uuid4())},
                )
            ).status_code == 200

            # 2a. Concurrent double-post on the SAME draft GRN (qty 4) -> [200, 409]
            grn_same = await c1.post(
                "/api/v1/procurement/receipts",
                json={
                    "purchase_order_id": po_id,
                    "received_date": "2026-12-15",
                    "lines": [{"po_line_id": po_line_id, "quantity_received": "4.0000"}],
                },
                headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
            )
            assert grn_same.status_code == 201
            grn_same_id = grn_same.json()["id"]

            p1, p2 = await asyncio.gather(
                c1.post(
                    f"/api/v1/procurement/receipts/{grn_same_id}/post",
                    json={"expected_version": 1},
                    headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
                ),
                c2.post(
                    f"/api/v1/procurement/receipts/{grn_same_id}/post",
                    json={"expected_version": 1},
                    headers={**csrf(c2), "Idempotency-Key": str(uuid4())},
                ),
            )
            assert sorted([p1.status_code, p2.status_code]) == [200, 409]
            posted_same = p1.json() if p1.status_code == 200 else p2.json()
            grn_same_line_id = posted_same["lines"][0]["id"]

            # 2b. Multi-GRN over-receipt race (2 drafts of qty 5 each, 6 left) -> [200, 409]
            grn_a = await c1.post(
                "/api/v1/procurement/receipts",
                json={
                    "purchase_order_id": po_id,
                    "received_date": "2026-12-15",
                    "lines": [{"po_line_id": po_line_id, "quantity_received": "5.0000"}],
                },
                headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
            )
            grn_b = await c2.post(
                "/api/v1/procurement/receipts",
                json={
                    "purchase_order_id": po_id,
                    "received_date": "2026-12-15",
                    "lines": [{"po_line_id": po_line_id, "quantity_received": "5.0000"}],
                },
                headers={**csrf(c2), "Idempotency-Key": str(uuid4())},
            )
            assert grn_a.status_code == 201 and grn_b.status_code == 201

            r_a, r_b = await asyncio.gather(
                c1.post(
                    f"/api/v1/procurement/receipts/{grn_a.json()['id']}/post",
                    json={"expected_version": 1},
                    headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
                ),
                c2.post(
                    f"/api/v1/procurement/receipts/{grn_b.json()['id']}/post",
                    json={"expected_version": 1},
                    headers={**csrf(c2), "Idempotency-Key": str(uuid4())},
                ),
            )
            assert sorted([r_a.status_code, r_b.status_code]) == [200, 409]

            # 2c. Concurrent GRN reversal on grn_same -> [200, 409]
            rev_a, rev_b = await asyncio.gather(
                c1.post(
                    f"/api/v1/procurement/receipts/{grn_same_id}/reverse",
                    json={
                        "expected_version": 2,
                        "reason": "Concurrent return A",
                        "lines": [{"grn_line_id": grn_same_line_id, "quantity_returned": "3.0000"}],
                    },
                    headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
                ),
                c2.post(
                    f"/api/v1/procurement/receipts/{grn_same_id}/reverse",
                    json={
                        "expected_version": 2,
                        "reason": "Concurrent return B",
                        "lines": [{"grn_line_id": grn_same_line_id, "quantity_returned": "3.0000"}],
                    },
                    headers={**csrf(c2), "Idempotency-Key": str(uuid4())},
                ),
            )
            assert sorted([rev_a.status_code, rev_b.status_code]) == [200, 409]

            # Verify net physical balance: +4 +5 -3 = 6.0000 @ 12.0000 WAC
            async with factory() as db:
                await set_tenant_context(db, tenant_id)
                bal = (
                    await db.execute(
                        select(InvStockBalance).where(
                            InvStockBalance.tenant_id == tenant_id,
                            InvStockBalance.warehouse_id == UUID(wh_id),
                            InvStockBalance.product_id == UUID(prod_id),
                        )
                    )
                ).scalar_one()
                assert bal.on_hand_qty == Decimal("6.0000")
                assert bal.wac_status == WacStatus.VALID.value
                assert bal.wac_unit_cost == Decimal("12.0000")
    finally:
        await c2.aclose()


async def test_live_3b_hidden_record_404_matrix_sod_and_delete_lock_safety(
    crm_2c_live_admin: tuple[AsyncClient, UUID],
) -> None:
    """Verify hidden-record 404 non-disclosure matrix, SoD, and concurrent delete lock safety."""
    c1, tenant_id = crm_2c_live_admin
    factory = get_session_factory()
    async with factory() as db:
        await set_tenant_context(db, tenant_id)
        rep_role_id = (
            await db.execute(
                select(Role.id).where(Role.tenant_id == tenant_id, Role.slug == "sales_rep")
            )
        ).scalar_one()

    # Create a custom role with orders:read + receipts:read (no read_all) via /api/v1/roles
    custom_role = await c1.post(
        "/api/v1/roles",
        json={
            "name": "Limited Buyer",
            "slug": f"lim_buyer_{uuid4().hex[:5]}",
            "permission_codes": [
                "procurement:suppliers:read",
                "procurement:requisitions:read",
                "procurement:orders:read",
                "procurement:orders:create",
                "procurement:orders:update",
                "procurement:receipts:read",
            ],
        },
        headers=csrf(c1),
    )
    assert custom_role.status_code == 201, custom_role.text
    custom_role_id = UUID(custom_role.json()["id"])

    rep_client, _ = await _invite_member(
        c1,
        tenant_id,
        email=f"rep-hid-{uuid4().hex[:6]}@example.com",
        full_name="Hidden Rep",
        role_id=rep_role_id,
    )
    lim_client, _ = await _invite_member(
        c1,
        tenant_id,
        email=f"lim-hid-{uuid4().hex[:6]}@example.com",
        full_name="Hidden Limited",
        role_id=custom_role_id,
    )

    try:
        async with rep_client, lim_client:
            wh_id = (await c1.get("/api/v1/inventory/warehouses")).json()["items"][0]["id"]
            prod = await c1.post(
                "/api/v1/sales/products",
                json={
                    "sku": f"HID-{uuid4().hex[:5]}",
                    "name": "Hidden Widget",
                    "product_type": "good",
                    "default_unit_price": "10.00",
                    "currency": "USD",
                },
                headers=csrf(c1),
            )
            prod_id = prod.json()["id"]
            sup = await c1.post(
                "/api/v1/procurement/suppliers",
                json={"code": f"SUPH-{uuid4().hex[:5]}", "name": "Hidden Supplier"},
                headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
            )
            sup_id = sup.json()["id"]

            # Admin creates PR, PO, and posted GRN owned by admin
            pr_adm = await c1.post(
                "/api/v1/procurement/requisitions",
                json={
                    "warehouse_id": wh_id,
                    "lines": [
                        {
                            "product_id": prod_id,
                            "quantity": "2.0000",
                            "estimated_unit_cost": "10.0000",
                        }
                    ],
                },
                headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
            )
            pr_adm_id = pr_adm.json()["id"]

            # SoD: admin cannot self-approve own submitted PR when setting is False (default)
            assert (
                await c1.post(
                    f"/api/v1/procurement/requisitions/{pr_adm_id}/submit",
                    json={"expected_version": 1},
                    headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
                )
            ).status_code == 200
            sod_pr = await c1.post(
                f"/api/v1/procurement/requisitions/{pr_adm_id}/approve",
                json={"expected_version": 2},
                headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
            )
            assert sod_pr.status_code == 403
            assert sod_pr.json()["error"]["code"] == "segregation_of_duties_violation"

            po_adm = await c1.post(
                "/api/v1/procurement/orders",
                json={
                    "supplier_id": sup_id,
                    "warehouse_id": wh_id,
                    "lines": [
                        {"product_id": prod_id, "quantity": "2.0000", "unit_cost": "10.0000"}
                    ],
                },
                headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
            )
            po_adm_id = po_adm.json()["id"]
            # Approve using allow_self_approval toggle for test convenience, then disable again
            await c1.patch(
                "/api/v1/organizations/current/settings",
                json={"allow_self_approval_procurement": True},
                headers=csrf(c1),
            )
            assert (
                await c1.post(
                    f"/api/v1/procurement/orders/{po_adm_id}/approve",
                    json={"expected_version": 1},
                    headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
                )
            ).status_code == 200
            await c1.patch(
                "/api/v1/organizations/current/settings",
                json={"allow_self_approval_procurement": False},
                headers=csrf(c1),
            )
            grn_adm = await c1.post(
                "/api/v1/procurement/receipts",
                json={
                    "purchase_order_id": po_adm_id,
                    "received_date": "2026-12-15",
                    "lines": [
                        {
                            "po_line_id": po_adm.json()["lines"][0]["id"],
                            "quantity_received": "2.0000",
                        }
                    ],
                },
                headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
            )
            grn_adm_id = grn_adm.json()["id"]

            # Non-disclosure matrix: lim_client & rep_client receive identical 404 (not 403)
            missing_id = uuid4()
            for client_under_test, endpoint_pairs in (
                (
                    rep_client,
                    [
                        (
                            f"/api/v1/procurement/requisitions/{pr_adm_id}",
                            f"/api/v1/procurement/requisitions/{missing_id}",
                        ),
                    ],
                ),
                (
                    lim_client,
                    [
                        (
                            f"/api/v1/procurement/requisitions/{pr_adm_id}",
                            f"/api/v1/procurement/requisitions/{missing_id}",
                        ),
                        (
                            f"/api/v1/procurement/orders/{po_adm_id}",
                            f"/api/v1/procurement/orders/{missing_id}",
                        ),
                        (
                            f"/api/v1/procurement/receipts/{grn_adm_id}",
                            f"/api/v1/procurement/receipts/{missing_id}",
                        ),
                    ],
                ),
            ):
                for real_url, fake_url in endpoint_pairs:
                    r_real = await client_under_test.get(real_url)
                    r_fake = await client_under_test.get(fake_url)
                    assert r_real.status_code == 404
                    assert r_fake.status_code == 404

            # Concurrent delete_product & delete_warehouse vs PO & PR create
            p_del_po = (
                await c1.post(
                    "/api/v1/sales/products",
                    json={
                        "sku": f"DELPO-{uuid4().hex[:5]}",
                        "name": "Race Delete Product PO",
                        "product_type": "good",
                        "default_unit_price": "5.00",
                        "currency": "USD",
                    },
                    headers=csrf(c1),
                )
            ).json()["id"]
            wh_del_po = (
                await c1.post(
                    "/api/v1/inventory/warehouses",
                    json={"code": f"WPO{uuid4().hex[:4]}", "name": "Race Delete WH PO"},
                    headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
                )
            ).json()["id"]
            p_del_pr = (
                await c1.post(
                    "/api/v1/sales/products",
                    json={
                        "sku": f"DELPR-{uuid4().hex[:5]}",
                        "name": "Race Delete Product PR",
                        "product_type": "good",
                        "default_unit_price": "5.00",
                        "currency": "USD",
                    },
                    headers=csrf(c1),
                )
            ).json()["id"]
            wh_del_pr = (
                await c1.post(
                    "/api/v1/inventory/warehouses",
                    json={"code": f"WPR{uuid4().hex[:4]}", "name": "Race Delete WH PR"},
                    headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
                )
            ).json()["id"]

            del_prod_po, po_race_prod = await asyncio.gather(
                c1.delete(f"/api/v1/sales/products/{p_del_po}", headers=csrf(c1)),
                lim_client.post(
                    "/api/v1/procurement/orders",
                    json={
                        "supplier_id": sup_id,
                        "warehouse_id": wh_id,
                        "lines": [
                            {"product_id": p_del_po, "quantity": "1.0000", "unit_cost": "5.0000"}
                        ],
                    },
                    headers={**csrf(lim_client), "Idempotency-Key": str(uuid4())},
                ),
            )
            assert del_prod_po.status_code in (204, 409)
            assert po_race_prod.status_code in (201, 404, 409)
            assert not (del_prod_po.status_code == 204 and po_race_prod.status_code == 201)

            del_wh_po, po_race_wh = await asyncio.gather(
                c1.delete(f"/api/v1/inventory/warehouses/{wh_del_po}", headers=csrf(c1)),
                lim_client.post(
                    "/api/v1/procurement/orders",
                    json={
                        "supplier_id": sup_id,
                        "warehouse_id": wh_del_po,
                        "lines": [
                            {"product_id": prod_id, "quantity": "1.0000", "unit_cost": "5.0000"}
                        ],
                    },
                    headers={**csrf(lim_client), "Idempotency-Key": str(uuid4())},
                ),
            )
            assert del_wh_po.status_code in (204, 409)
            assert po_race_wh.status_code in (201, 404, 409)
            assert not (del_wh_po.status_code == 204 and po_race_wh.status_code == 201)

            del_prod_pr, pr_race_prod = await asyncio.gather(
                c1.delete(f"/api/v1/sales/products/{p_del_pr}", headers=csrf(c1)),
                c1.post(
                    "/api/v1/procurement/requisitions",
                    json={
                        "warehouse_id": wh_id,
                        "lines": [
                            {
                                "product_id": p_del_pr,
                                "quantity": "1.0000",
                                "estimated_unit_cost": "5.0000",
                            }
                        ],
                    },
                    headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
                ),
            )
            assert del_prod_pr.status_code in (204, 409)
            assert pr_race_prod.status_code in (201, 404, 409)
            assert not (del_prod_pr.status_code == 204 and pr_race_prod.status_code == 201)

            del_wh_pr, pr_race_wh = await asyncio.gather(
                c1.delete(f"/api/v1/inventory/warehouses/{wh_del_pr}", headers=csrf(c1)),
                c1.post(
                    "/api/v1/procurement/requisitions",
                    json={
                        "warehouse_id": wh_del_pr,
                        "lines": [
                            {
                                "product_id": prod_id,
                                "quantity": "1.0000",
                                "estimated_unit_cost": "5.0000",
                            }
                        ],
                    },
                    headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
                ),
            )
            assert del_wh_pr.status_code in (204, 409)
            assert pr_race_wh.status_code in (201, 404, 409)
            assert not (del_wh_pr.status_code == 204 and pr_race_wh.status_code == 201)
    finally:
        await rep_client.aclose()
        await lim_client.aclose()


async def test_live_3b_backfill_idempotency_wac_initialization_and_existing_org_safety(
    crm_2c_live_admin: tuple[AsyncClient, UUID],
) -> None:
    """Verify --catalog-only, --all-orgs idempotency, safe WAC init, and non-interference."""
    c1, tenant_id = crm_2c_live_admin
    wh_id = UUID((await c1.get("/api/v1/inventory/warehouses")).json()["items"][0]["id"])

    p_costed = UUID(
        (
            await c1.post(
                "/api/v1/sales/products",
                json={
                    "sku": f"WBF-C-{uuid4().hex[:5]}",
                    "name": "Costed Historical SKU",
                    "product_type": "good",
                    "default_unit_price": "15.00",
                    "currency": "USD",
                },
                headers=csrf(c1),
            )
        ).json()["id"]
    )
    p_uncosted = UUID(
        (
            await c1.post(
                "/api/v1/sales/products",
                json={
                    "sku": f"WBF-U-{uuid4().hex[:5]}",
                    "name": "Uncosted Historical SKU",
                    "product_type": "good",
                    "default_unit_price": "15.00",
                    "currency": "USD",
                },
                headers=csrf(c1),
            )
        ).json()["id"]
    )

    # Seed raw uninitialized historical stock balances & ledger rows (simulating pre-3B 3A data)
    factory = get_session_factory()
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_id)
        bals = await ensure_and_lock_stock_balances(
            db, tenant_id=tenant_id, pairs=[(wh_id, p_costed), (wh_id, p_uncosted)]
        )
        now = datetime.now(UTC)
        bal_c = bals[(wh_id, p_costed)]
        bal_c.on_hand_qty = Decimal("5.0000")
        bal_c.wac_status = WacStatus.UNINITIALIZED.value
        bal_c.wac_unit_cost = None
        bal_c.cost_currency = None

        bal_u = bals[(wh_id, p_uncosted)]
        bal_u.on_hand_qty = Decimal("5.0000")
        bal_u.wac_status = WacStatus.UNINITIALIZED.value
        bal_u.wac_unit_cost = None
        bal_u.cost_currency = None

        db.add_all(
            [
                InvStockLedger(
                    tenant_id=tenant_id,
                    warehouse_id=wh_id,
                    product_id=p_costed,
                    movement_type=StockMovementType.OPENING_BALANCE.value,
                    quantity_delta=Decimal("5.0000"),
                    balance_after=Decimal("5.0000"),
                    unit_cost=Decimal("14.0000"),
                    currency="USD",
                    reference_type=StockReferenceType.OPENING.value,
                    occurred_at=now,
                ),
                InvStockLedger(
                    tenant_id=tenant_id,
                    warehouse_id=wh_id,
                    product_id=p_uncosted,
                    movement_type=StockMovementType.OPENING_BALANCE.value,
                    quantity_delta=Decimal("5.0000"),
                    balance_after=Decimal("5.0000"),
                    unit_cost=None,
                    currency=None,
                    reference_type=StockReferenceType.OPENING.value,
                    occurred_at=now,
                ),
            ]
        )

    cat_res = await run_backfill(catalog_only=True)
    assert cat_res["permissions_added"] == 0

    bf1 = await run_backfill(tenant_ids=(tenant_id,))
    assert bf1["organizations_processed"] == 1
    assert bf1["wac_valid_initialized"] == 1
    assert bf1["wac_incomplete_marked"] == 1

    # Running backfill again is 100% idempotent & never overwrites existing state
    bf2 = await run_backfill(all_orgs=True)
    assert bf2["organizations_processed"] >= 1
    assert bf2["wac_valid_initialized"] == 0
    assert bf2["wac_incomplete_marked"] == 0

    async with factory() as db:
        await set_tenant_context(db, tenant_id)
        bal_c_after = (
            await db.execute(
                select(InvStockBalance).where(
                    InvStockBalance.tenant_id == tenant_id,
                    InvStockBalance.warehouse_id == wh_id,
                    InvStockBalance.product_id == p_costed,
                )
            )
        ).scalar_one()
        bal_u_after = (
            await db.execute(
                select(InvStockBalance).where(
                    InvStockBalance.tenant_id == tenant_id,
                    InvStockBalance.warehouse_id == wh_id,
                    InvStockBalance.product_id == p_uncosted,
                )
            )
        ).scalar_one()
        assert bal_c_after.wac_status == WacStatus.VALID.value
        assert bal_c_after.wac_unit_cost == Decimal("14.0000")
        assert bal_c_after.cost_currency == "USD"
        assert bal_u_after.wac_status == WacStatus.INCOMPLETE.value
        assert bal_u_after.wac_unit_cost is None

        setting = (
            await db.execute(
                select(OrganizationSetting).where(OrganizationSetting.tenant_id == tenant_id)
            )
        ).scalar_one()
        assert setting.allow_self_approval_procurement is False
        assert (
            await db.execute(select(ProcSupplier).where(ProcSupplier.tenant_id == tenant_id))
        ).scalars().all() == []
        assert (
            await db.execute(
                select(SalesProduct).where(
                    SalesProduct.tenant_id == tenant_id, SalesProduct.id == p_costed
                )
            )
        ).scalar_one_or_none() is not None
        assert ProcPurchaseOrder is not None


async def test_live_3b_realistic_pre3b_wac_backfill_matches_manual_and_is_idempotent(
    crm_2c_live_admin: tuple[AsyncClient, UUID],
) -> None:
    """Replay realistic pre-3B history on live PG and verify manual math + second-run noop."""
    c1, tenant_id = crm_2c_live_admin
    main_id = (await c1.get("/api/v1/inventory/warehouses")).json()["items"][0]["id"]
    east_id = (
        await c1.post(
            "/api/v1/inventory/warehouses",
            json={"code": f"E{uuid4().hex[:5]}", "name": "East History WH"},
            headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
        )
    ).json()["id"]
    prod_id = (
        await c1.post(
            "/api/v1/sales/products",
            json={
                "sku": f"HIST-{uuid4().hex[:6]}",
                "name": "Pre-3B History Widget",
                "product_type": "good",
                "default_unit_price": "20.00",
                "currency": "USD",
            },
            headers=csrf(c1),
        )
    ).json()["id"]

    # 1. Opening +10 @ 20.0000 -> ADJ_OUT -3 -> ADJ_IN +5 @ 28.0000
    #    MAIN = (7*20 + 5*28) / 12 = 280 / 12 = 23.3333 USD (on_hand 12)
    assert (
        await c1.post(
            "/api/v1/inventory/adjustments",
            json={
                "warehouse_id": main_id,
                "product_id": prod_id,
                "movement_type": "opening_balance",
                "quantity": "10.0000",
                "unit_cost": "20.0000",
                "currency": "USD",
                "reason": "Opening pre-3B",
            },
            headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
        )
    ).status_code == 201
    assert (
        await c1.post(
            "/api/v1/inventory/adjustments",
            json={
                "warehouse_id": main_id,
                "product_id": prod_id,
                "movement_type": "adjustment_out",
                "quantity": "3.0000",
                "reason": "Cycle count out",
            },
            headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
        )
    ).status_code == 201
    assert (
        await c1.post(
            "/api/v1/inventory/adjustments",
            json={
                "warehouse_id": main_id,
                "product_id": prod_id,
                "movement_type": "adjustment_in",
                "quantity": "5.0000",
                "unit_cost": "28.0000",
                "currency": "USD",
                "reason": "Restock in",
            },
            headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
        )
    ).status_code == 201

    # 2. Transfer T1 MAIN->EAST qty 4 dispatched & received @ 23.3333; then EAST +2 @ 29.0000
    #    EAST = (4*23.3333 + 2*29.0000) / 6 = 151.3332 / 6 = 25.2222 USD (on_hand 6)
    t1 = (
        await c1.post(
            "/api/v1/inventory/transfers",
            json={
                "source_warehouse_id": main_id,
                "destination_warehouse_id": east_id,
                "lines": [{"product_id": prod_id, "quantity": "4.0000"}],
            },
            headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
        )
    ).json()
    assert (
        await c1.post(
            f"/api/v1/inventory/transfers/{t1['id']}/dispatch",
            json={"expected_version": 1},
            headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
        )
    ).status_code == 200
    assert (
        await c1.post(
            f"/api/v1/inventory/transfers/{t1['id']}/receive",
            json={"expected_version": 2},
            headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
        )
    ).status_code == 200
    assert (
        await c1.post(
            "/api/v1/inventory/adjustments",
            json={
                "warehouse_id": east_id,
                "product_id": prod_id,
                "movement_type": "adjustment_in",
                "quantity": "2.0000",
                "unit_cost": "29.0000",
                "currency": "USD",
                "reason": "East top-up",
            },
            headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
        )
    ).status_code == 201

    # 3. Transfer T2 MAIN->EAST qty 2 dispatched & cancelled -> MAIN stays 8 @ 23.3333 USD
    t2 = (
        await c1.post(
            "/api/v1/inventory/transfers",
            json={
                "source_warehouse_id": main_id,
                "destination_warehouse_id": east_id,
                "lines": [{"product_id": prod_id, "quantity": "2.0000"}],
            },
            headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
        )
    ).json()
    assert (
        await c1.post(
            f"/api/v1/inventory/transfers/{t2['id']}/dispatch",
            json={"expected_version": 1},
            headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
        )
    ).status_code == 200
    assert (
        await c1.post(
            f"/api/v1/inventory/transfers/{t2['id']}/cancel",
            json={"expected_version": 2},
            headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
        )
    ).status_code == 200

    # Reset target balance rows to pre-3B 'uninitialized' state to verify full ledger replay
    factory = get_session_factory()
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_id)
        rows = list(
            (
                await db.execute(
                    select(InvStockBalance).where(
                        InvStockBalance.tenant_id == tenant_id,
                        InvStockBalance.product_id == UUID(prod_id),
                    )
                )
            )
            .scalars()
            .all()
        )
        for row in rows:
            row.wac_status = WacStatus.UNINITIALIZED.value
            row.wac_unit_cost = None
            row.cost_currency = None

    first = await run_backfill(tenant_ids=(tenant_id,))
    assert first["wac_valid_initialized"] == 2
    assert first["wac_incomplete_marked"] == 0

    second = await run_backfill(all_orgs=True)
    assert second["wac_valid_initialized"] == 0
    assert second["wac_incomplete_marked"] == 0

    async with factory() as db:
        await set_tenant_context(db, tenant_id)
        bal_main = (
            await db.execute(
                select(InvStockBalance).where(
                    InvStockBalance.tenant_id == tenant_id,
                    InvStockBalance.warehouse_id == UUID(main_id),
                    InvStockBalance.product_id == UUID(prod_id),
                )
            )
        ).scalar_one()
        bal_east = (
            await db.execute(
                select(InvStockBalance).where(
                    InvStockBalance.tenant_id == tenant_id,
                    InvStockBalance.warehouse_id == UUID(east_id),
                    InvStockBalance.product_id == UUID(prod_id),
                )
            )
        ).scalar_one()

        assert bal_main.on_hand_qty == Decimal("8.0000")
        assert bal_main.wac_status == WacStatus.VALID.value
        assert bal_main.wac_unit_cost == Decimal("23.3333")
        assert bal_main.cost_currency == "USD"

        assert bal_east.on_hand_qty == Decimal("6.0000")
        assert bal_east.wac_status == WacStatus.VALID.value
        assert bal_east.wac_unit_cost == Decimal("25.2222")
        assert bal_east.cost_currency == "USD"
