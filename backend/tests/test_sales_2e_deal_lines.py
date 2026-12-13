"""Tests for Sub-Phase 2E deal line items, crm_deals.amount sync, and 2B guards."""

from decimal import Decimal

import pytest
from app.modules.authentication.rate_limit import reset_local_rate_limits
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from test_crm_2a import _csrf, _register_and_login
from test_crm_2a import crm_client as crm_client
from test_sales_2e_catalog import _invite_and_join_role


@pytest.mark.asyncio
async def test_deal_lines_sync_amount_and_lock_manual_edits_until_last_line_deleted(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Verify deal amount/currency lock while lines exist and unlock when last line deleted."""
    client, _ = crm_client
    await _register_and_login(client, email="dl-admin@example.com", full_name="Deal Line Admin")
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Deal Sync Org", "slug": "deal-sync-org"},
        headers=_csrf(client),
    )
    assert org.status_code == 201

    p1 = await client.post(
        "/api/v1/sales/products",
        json={
            "sku": "DL-1",
            "name": "Support Pack",
            "default_unit_price": "100.0000",
            "currency": "USD",
        },
        headers=_csrf(client),
    )
    assert p1.status_code == 201
    p1_id = p1.json()["id"]

    p2 = await client.post(
        "/api/v1/sales/products",
        json={
            "sku": "DL-2",
            "name": "Training",
            "default_unit_price": "50.0000",
            "currency": "USD",
        },
        headers=_csrf(client),
    )
    assert p2.status_code == 201
    p2_id = p2.json()["id"]

    deal = await client.post(
        "/api/v1/crm/deals",
        json={"title": "Line Item Sync Deal", "amount": "999.00", "currency": "USD"},
        headers=_csrf(client),
    )
    assert deal.status_code == 201
    deal_id = deal.json()["id"]
    deal_ver = deal.json()["version"]

    # Add line 1 (qty 2 * 100 = 200.00) -> overwrites deal amount 999.00 -> 200.00
    line1 = await client.post(
        f"/api/v1/crm/deals/{deal_id}/lines",
        json={"deal_expected_version": deal_ver, "product_id": p1_id, "quantity": "2.0000"},
        headers=_csrf(client),
    )
    assert line1.status_code == 201, line1.text
    assert line1.json()["deal_amount"] == "200.00"
    deal_ver = line1.json()["deal_version"]
    line1_id = line1.json()["line"]["id"]

    # Manual amount or currency PATCH while active lines exist -> 409 Conflict
    blocked_amt = await client.patch(
        f"/api/v1/crm/deals/{deal_id}",
        json={"expected_version": deal_ver, "amount": "500.00"},
        headers=_csrf(client),
    )
    assert blocked_amt.status_code == 409
    assert "active deal line items" in blocked_amt.json()["error"]["message"]

    blocked_ccy = await client.patch(
        f"/api/v1/crm/deals/{deal_id}",
        json={"expected_version": deal_ver, "currency": "EUR"},
        headers=_csrf(client),
    )
    assert blocked_ccy.status_code == 409

    # Title-only PATCH while active lines exist still succeeds
    ok_title = await client.patch(
        f"/api/v1/crm/deals/{deal_id}",
        json={"expected_version": deal_ver, "title": "Line Item Sync Deal Renamed"},
        headers=_csrf(client),
    )
    assert ok_title.status_code == 200
    deal_ver = ok_title.json()["version"]
    assert ok_title.json()["amount"] == "200.00"

    # Stale deal_expected_version on add line -> 409 Conflict
    stale_add = await client.post(
        f"/api/v1/crm/deals/{deal_id}/lines",
        json={"deal_expected_version": deal_ver - 1, "product_id": p2_id, "quantity": "1"},
        headers=_csrf(client),
    )
    assert stale_add.status_code == 409

    # Add line 2 (qty 3 * 50 with 10% discount = 135.00 -> deal_amount 335.00)
    line2 = await client.post(
        f"/api/v1/crm/deals/{deal_id}/lines",
        json={
            "deal_expected_version": deal_ver,
            "product_id": p2_id,
            "quantity": "3.0000",
            "discount_pct": "10.00",
        },
        headers=_csrf(client),
    )
    assert line2.status_code == 201
    assert line2.json()["deal_amount"] == "335.00"
    deal_ver = line2.json()["deal_version"]
    line2_id = line2.json()["line"]["id"]

    # Deactivate p1 AFTER adding line1;
    # description-only PATCH preserves line1 without 409 (Amendment A)
    deact = await client.patch(
        f"/api/v1/sales/products/{p1_id}",
        json={"is_active": False},
        headers=_csrf(client),
    )
    assert deact.status_code == 200

    desc_only = await client.patch(
        f"/api/v1/crm/deals/{deal_id}/lines/{line1_id}",
        json={"deal_expected_version": deal_ver, "description": "Grandfathered snapshot note"},
        headers=_csrf(client),
    )
    assert desc_only.status_code == 200, desc_only.text
    deal_ver = desc_only.json()["deal_version"]

    # Changing quantity on inactive p1 fails with 409 Conflict (Amendment H)
    reprice_inactive = await client.patch(
        f"/api/v1/crm/deals/{deal_id}/lines/{line1_id}",
        json={"deal_expected_version": deal_ver, "quantity": "4.0000"},
        headers=_csrf(client),
    )
    assert reprice_inactive.status_code == 409

    # Delete line1 -> deal_amount 135.00, line2 compacted to line_number=1
    del1 = await client.delete(
        f"/api/v1/crm/deals/{deal_id}/lines/{line1_id}",
        params={"deal_expected_version": deal_ver},
        headers=_csrf(client),
    )
    assert del1.status_code == 200
    assert del1.json()["deal_amount"] == "135.00"
    assert [item["line_number"] for item in del1.json()["items"]] == [1]
    deal_ver = del1.json()["deal_version"]

    # Delete last line (line2) -> amount becomes 0.00 and manual edits unlock cleanly
    del2 = await client.delete(
        f"/api/v1/crm/deals/{deal_id}/lines/{line2_id}",
        params={"deal_expected_version": deal_ver},
        headers=_csrf(client),
    )
    assert del2.status_code == 200
    assert del2.json()["deal_amount"] == "0.00"
    deal_ver = del2.json()["deal_version"]

    unlocked = await client.patch(
        f"/api/v1/crm/deals/{deal_id}",
        json={"expected_version": deal_ver, "amount": "750.00", "currency": "EUR"},
        headers=_csrf(client),
    )
    assert unlocked.status_code == 200
    assert unlocked.json()["amount"] == "750.00"
    assert unlocked.json()["currency"] == "EUR"


@pytest.mark.asyncio
async def test_deal_lines_override_closed_deal_200_cap_and_visibility(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Enforce override_price, closed-deal 409, 200-line cap 422, and Rep B 404 isolation."""
    admin_client, factory = crm_client
    await _register_and_login(
        admin_client, email="dl-mgr@example.com", full_name="Deal Line Mgr"
    )
    org = await admin_client.post(
        "/api/v1/organizations",
        json={"name": "Deal Guard Org", "slug": "deal-guard-org"},
        headers=_csrf(admin_client),
    )
    org_id = org.json()["id"]

    async with (
        AsyncClient(transport=admin_client._transport, base_url="http://testserver") as rep_a,
        AsyncClient(transport=admin_client._transport, base_url="http://testserver") as rep_b,
    ):
        reset_local_rate_limits()
        await _invite_and_join_role(
            admin_client,
            rep_a,
            factory,
            org_id=org_id,
            email="dl-repa@example.com",
            full_name="Rep A",
            role_slug="sales_rep",
        )
        await _invite_and_join_role(
            admin_client,
            rep_b,
            factory,
            org_id=org_id,
            email="dl-repb@example.com",
            full_name="Rep B",
            role_slug="sales_rep",
        )

        prod = await admin_client.post(
            "/api/v1/sales/products",
            json={
                "sku": "GUARD-1",
                "name": "Widget",
                "default_unit_price": "50.0000",
                "currency": "USD",
            },
            headers=_csrf(admin_client),
        )
        assert prod.status_code == 201
        prod_id = prod.json()["id"]

        book = await admin_client.post(
            "/api/v1/sales/price-books",
            json={"name": "Def USD", "code": "def_usd", "currency": "USD", "is_default": True},
            headers=_csrf(admin_client),
        )
        assert book.status_code == 201
        entry = await admin_client.post(
            f"/api/v1/sales/price-books/{book.json()['id']}/entries",
            json={
                "product_id": prod_id,
                "min_quantity": "1",
                "unit_price": "40.0000",
                "max_discount_pct": None,
            },
            headers=_csrf(admin_client),
        )
        assert entry.status_code == 201

        deal_a = await rep_a.post(
            "/api/v1/crm/deals",
            json={"title": "Rep A Deal", "currency": "USD"},
            headers=_csrf(rep_a),
        )
        assert deal_a.status_code == 201
        deal_a_id = deal_a.json()["id"]
        ver = deal_a.json()["version"]

        # Rep B cannot read or modify Rep A's deal lines (404 zero disclosure)
        assert (await rep_b.get(f"/api/v1/crm/deals/{deal_a_id}/lines")).status_code == 404
        assert (
            await rep_b.post(
                f"/api/v1/crm/deals/{deal_a_id}/lines",
                json={"deal_expected_version": ver, "product_id": prod_id, "quantity": "1"},
                headers=_csrf(rep_b),
            )
        ).status_code == 404

        # Rep A cannot set discount > 0% on NULL max_discount_pct without override_price (403)
        forb_disc = await rep_a.post(
            f"/api/v1/crm/deals/{deal_a_id}/lines",
            json={
                "deal_expected_version": ver,
                "product_id": prod_id,
                "quantity": "1",
                "discount_pct": "5.00",
            },
            headers=_csrf(rep_a),
        )
        assert forb_disc.status_code == 403

        # Rep A succeeds with resolved price and 0% discount
        ok_rep = await rep_a.post(
            f"/api/v1/crm/deals/{deal_a_id}/lines",
            json={"deal_expected_version": ver, "product_id": prod_id, "quantity": "2"},
            headers=_csrf(rep_a),
        )
        assert ok_rep.status_code == 201
        assert Decimal(ok_rep.json()["deal_amount"]) == Decimal("80.00")
        ver = ok_rep.json()["deal_version"]

        # Close deal -> adding line fails 409
        pipelines = (await rep_a.get("/api/v1/crm/pipelines")).json()
        won_stage_id = next(
            s["id"] for s in pipelines[0]["stages"] if s["is_closed"] and s["is_won"]
        )
        closed = await rep_a.post(
            f"/api/v1/crm/deals/{deal_a_id}/close",
            json={
                "target_stage_id": won_stage_id,
                "win_loss_reason": "Signed contract",
                "expected_version": ver,
            },
            headers=_csrf(rep_a),
        )
        assert closed.status_code == 200, closed.text
        ver = closed.json()["version"]

        closed_add = await rep_a.post(
            f"/api/v1/crm/deals/{deal_a_id}/lines",
            json={"deal_expected_version": ver, "product_id": prod_id, "quantity": "1"},
            headers=_csrf(rep_a),
        )
        assert closed_add.status_code == 409

        # 200-line cap on an open deal returns 422
        open_deal = await admin_client.post(
            "/api/v1/crm/deals",
            json={"title": "Max Lines Deal", "currency": "USD"},
            headers=_csrf(admin_client),
        )
        assert open_deal.status_code == 201
        cap_id = open_deal.json()["id"]
        cap_ver = open_deal.json()["version"]

        # Seed 200 active deal lines directly so we don't make 200 HTTP roundtrips in unit test
        from uuid import UUID

        from app.modules.sales.models import SalesDealLine

        async with factory.begin() as db:
            for idx in range(1, 201):
                db.add(
                    SalesDealLine(
                        tenant_id=UUID(org_id),
                        deal_id=UUID(cap_id),
                        product_id=UUID(prod_id),
                        line_number=idx,
                        quantity=Decimal("1.0000"),
                        unit_price=Decimal("10.0000"),
                        discount_pct=Decimal("0.00"),
                        line_total=Decimal("10.00"),
                        currency="USD",
                    )
                )

        over_cap = await admin_client.post(
            f"/api/v1/crm/deals/{cap_id}/lines",
            json={"deal_expected_version": cap_ver, "product_id": prod_id, "quantity": "1"},
            headers=_csrf(admin_client),
        )
        assert over_cap.status_code == 422
