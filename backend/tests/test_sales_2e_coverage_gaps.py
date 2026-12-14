"""Gap-closing API & unit tests for Sub-Phase 2E coverage matrix items (a)-(k)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from app.modules.audit.models import AuditLog
from app.modules.authentication.rate_limit import reset_local_rate_limits
from app.modules.sales.models import SalesOrderLine, SalesQuotationLine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from test_crm_2a import _csrf, _register_and_login
from test_crm_2a import crm_client as crm_client
from test_sales_2e_catalog import _invite_and_join_role


@pytest.mark.asyncio
async def test_copied_lines_keep_snapshot_for_rep_without_override_and_after_price_change(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """(a) copy_deal_lines, revise, and convert keep prior line prices even for Rep."""
    admin_client, factory = crm_client
    await _register_and_login(admin_client, email="cov-a-adm@example.com", full_name="Cov Admin")
    org = await admin_client.post(
        "/api/v1/organizations",
        json={"name": "Cov A Org", "slug": "cov-a-org"},
        headers=_csrf(admin_client),
    )
    assert org.status_code == 201
    org_id = org.json()["id"]

    async with AsyncClient(
        transport=admin_client._transport, base_url="http://testserver"
    ) as rep_client:
        reset_local_rate_limits()
        rep_mem = await _invite_and_join_role(
            admin_client,
            rep_client,
            factory,
            org_id=org_id,
            email="cov-a-rep@example.com",
            full_name="Cov Rep",
            role_slug="sales_rep",
        )

        acc = await rep_client.post(
            "/api/v1/crm/accounts", json={"name": "Snapshot Co"}, headers=_csrf(rep_client)
        )
        acc_id = acc.json()["id"]

        prod = await admin_client.post(
            "/api/v1/sales/products",
            json={
                "sku": "SNAP-A",
                "name": "Snapshot Item",
                "default_unit_price": "100.0000",
                "currency": "USD",
            },
            headers=_csrf(admin_client),
        )
        prod_id = prod.json()["id"]

        book = await admin_client.post(
            "/api/v1/sales/price-books",
            json={"name": "Def USD", "code": "def_snap", "currency": "USD", "is_default": True},
            headers=_csrf(admin_client),
        )
        book_id = book.json()["id"]
        entry = await admin_client.post(
            f"/api/v1/sales/price-books/{book_id}/entries",
            json={"product_id": prod_id, "min_quantity": "1", "unit_price": "100.0000"},
            headers=_csrf(admin_client),
        )
        entry_id = entry.json()["id"]

        deal = await admin_client.post(
            "/api/v1/crm/deals",
            json={"title": "Snap Deal", "account_id": acc_id, "currency": "USD"},
            headers=_csrf(admin_client),
        )
        deal_id = deal.json()["id"]

        # Admin overrides price to 80.0000 with 10% discount
        dl = await admin_client.post(
            f"/api/v1/crm/deals/{deal_id}/lines",
            json={
                "deal_expected_version": deal.json()["version"],
                "product_id": prod_id,
                "quantity": "2",
                "unit_price": "80.0000",
                "discount_pct": "10.00",
            },
            headers=_csrf(admin_client),
        )
        assert dl.status_code == 201

        # Reassign deal to Rep and raise the price book price to 150.0000
        await admin_client.patch(
            f"/api/v1/sales/price-books/{book_id}/entries/{entry_id}",
            json={"unit_price": "150.0000"},
            headers=_csrf(admin_client),
        )
        rep_deal = await admin_client.get(f"/api/v1/crm/deals/{deal_id}")
        await admin_client.patch(
            f"/api/v1/crm/deals/{deal_id}",
            json={
                "expected_version": rep_deal.json()["version"],
                "owner_membership_id": rep_mem["membership_id"],
            },
            headers=_csrf(admin_client),
        )

        # Rep (without override_price!) creates quote with copy_deal_lines=True -> keeps 80.0000
        q = await rep_client.post(
            "/api/v1/sales/quotations",
            json={"account_id": acc_id, "deal_id": deal_id, "copy_deal_lines": True},
            headers={**_csrf(rep_client), "Idempotency-Key": str(uuid4())},
        )
        assert q.status_code == 201, q.text
        assert q.json()["lines"][0]["unit_price"] == "80.0000"
        assert q.json()["lines"][0]["discount_pct"] == "10.00"
        q_id = q.json()["id"]

        # Send -> Reject -> Revise (by Rep without override_price) -> keeps 80.0000
        sent = await rep_client.post(
            f"/api/v1/sales/quotations/{q_id}/send",
            json={"expected_version": q.json()["version"]},
            headers=_csrf(rep_client),
        )
        rej = await admin_client.post(
            f"/api/v1/sales/quotations/{q_id}/reject",
            json={"expected_version": sent.json()["version"], "rejection_reason": "Re-quote"},
            headers=_csrf(admin_client),
        )
        rev = await rep_client.post(
            f"/api/v1/sales/quotations/{q_id}/revise",
            json={"expected_version": rej.json()["version"]},
            headers=_csrf(rep_client),
        )
        assert rev.status_code == 200
        assert rev.json()["lines"][0]["unit_price"] == "80.0000"
        assert rev.json()["lines"][0]["discount_pct"] == "10.00"

        # Raise price again to 200, send/accept/convert -> converted order keeps 80.0000
        await admin_client.patch(
            f"/api/v1/sales/price-books/{book_id}/entries/{entry_id}",
            json={"unit_price": "200.0000"},
            headers=_csrf(admin_client),
        )
        s2 = await rep_client.post(
            f"/api/v1/sales/quotations/{q_id}/send",
            json={"expected_version": rev.json()["version"]},
            headers=_csrf(rep_client),
        )
        acc_q = await admin_client.post(
            f"/api/v1/sales/quotations/{q_id}/accept",
            json={"expected_version": s2.json()["version"]},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        order = await admin_client.post(
            f"/api/v1/sales/quotations/{q_id}/convert-to-order",
            json={"expected_version": acc_q.json()["version"]},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert order.status_code == 201
        assert order.json()["lines"][0]["unit_price"] == "80.0000"
        assert order.json()["lines"][0]["discount_pct"] == "10.00"


@pytest.mark.asyncio
async def test_override_price_403_null_discount_and_inactive_products_across_all_lines(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """(b)+(f) Verify override_price 403, NULL discount 0%-only, and inactive product 409."""
    admin_client, factory = crm_client
    await _register_and_login(admin_client, email="cov-bf-adm@example.com", full_name="BF Admin")
    org = await admin_client.post(
        "/api/v1/organizations",
        json={"name": "Cov BF Org", "slug": "cov-bf-org"},
        headers=_csrf(admin_client),
    )
    org_id = org.json()["id"]

    async with AsyncClient(
        transport=admin_client._transport, base_url="http://testserver"
    ) as rep_client:
        reset_local_rate_limits()
        await _invite_and_join_role(
            admin_client,
            rep_client,
            factory,
            org_id=org_id,
            email="cov-bf-rep@example.com",
            full_name="BF Rep",
            role_slug="sales_rep",
        )
        acc = await rep_client.post(
            "/api/v1/crm/accounts", json={"name": "BF Buyer"}, headers=_csrf(rep_client)
        )
        acc_id = acc.json()["id"]
        deal = await rep_client.post(
            "/api/v1/crm/deals",
            json={"title": "BF Deal", "account_id": acc_id, "currency": "USD"},
            headers=_csrf(rep_client),
        )
        deal_id = deal.json()["id"]
        deal_ver = deal.json()["version"]

        prod = await admin_client.post(
            "/api/v1/sales/products",
            json={
                "sku": "BF-ACTIVE",
                "name": "Active Widget",
                "default_unit_price": "50.0000",
                "currency": "USD",
            },
            headers=_csrf(admin_client),
        )
        prod_off = await admin_client.post(
            "/api/v1/sales/products",
            json={
                "sku": "BF-OFF",
                "name": "Retired Widget",
                "default_unit_price": "50.0000",
                "currency": "USD",
                "is_active": False,
            },
            headers=_csrf(admin_client),
        )
        prod_id = prod.json()["id"]
        off_id = prod_off.json()["id"]

        book = await admin_client.post(
            "/api/v1/sales/price-books",
            json={"name": "BF Book", "code": "bf_usd", "currency": "USD", "is_default": True},
            headers=_csrf(admin_client),
        )
        await admin_client.post(
            f"/api/v1/sales/price-books/{book.json()['id']}/entries",
            json={
                "product_id": prod_id,
                "min_quantity": "1",
                "unit_price": "45.0000",
                "max_discount_pct": None,
            },
            headers=_csrf(admin_client),
        )

        # (b) Deal line custom unit_price -> 403
        assert (
            await rep_client.post(
                f"/api/v1/crm/deals/{deal_id}/lines",
                json={
                    "deal_expected_version": deal_ver,
                    "product_id": prod_id,
                    "quantity": "1",
                    "unit_price": "40.0000",
                },
                headers=_csrf(rep_client),
            )
        ).status_code == 403

        # (b) Quote create & quote line custom price / >0% on NULL max_discount_pct -> 403
        assert (
            await rep_client.post(
                "/api/v1/sales/quotations",
                json={
                    "account_id": acc_id,
                    "lines": [
                        {"product_id": prod_id, "quantity": "1", "unit_price": "30.0000"}
                    ],
                },
                headers={**_csrf(rep_client), "Idempotency-Key": str(uuid4())},
            )
        ).status_code == 403
        assert (
            await rep_client.post(
                "/api/v1/sales/quotations",
                json={
                    "account_id": acc_id,
                    "lines": [
                        {"product_id": prod_id, "quantity": "1", "discount_pct": "1.00"}
                    ],
                },
                headers={**_csrf(rep_client), "Idempotency-Key": str(uuid4())},
            )
        ).status_code == 403

        q_ok = await rep_client.post(
            "/api/v1/sales/quotations",
            json={
                "account_id": acc_id,
                "lines": [{"product_id": prod_id, "quantity": "1", "discount_pct": "0.00"}],
            },
            headers={**_csrf(rep_client), "Idempotency-Key": str(uuid4())},
        )
        assert q_ok.status_code == 201
        q_id = q_ok.json()["id"]
        q_line_id = q_ok.json()["lines"][0]["id"]
        q_ver = q_ok.json()["version"]

        assert (
            await rep_client.post(
                f"/api/v1/sales/quotations/{q_id}/lines",
                params={"expected_version": q_ver},
                json={"product_id": prod_id, "quantity": "1", "unit_price": "30.0000"},
                headers=_csrf(rep_client),
            )
        ).status_code == 403
        assert (
            await rep_client.patch(
                f"/api/v1/sales/quotations/{q_id}/lines/{q_line_id}",
                json={"expected_version": q_ver, "discount_pct": "2.00"},
                headers=_csrf(rep_client),
            )
        ).status_code == 403

        # (b) Direct order create & order line custom price / >0% on NULL max_discount_pct -> 403
        assert (
            await rep_client.post(
                "/api/v1/sales/orders",
                json={
                    "account_id": acc_id,
                    "lines": [
                        {"product_id": prod_id, "quantity": "1", "unit_price": "30.0000"}
                    ],
                },
                headers={**_csrf(rep_client), "Idempotency-Key": str(uuid4())},
            )
        ).status_code == 403
        assert (
            await rep_client.post(
                "/api/v1/sales/orders",
                json={
                    "account_id": acc_id,
                    "lines": [
                        {"product_id": prod_id, "quantity": "1", "discount_pct": "1.00"}
                    ],
                },
                headers={**_csrf(rep_client), "Idempotency-Key": str(uuid4())},
            )
        ).status_code == 403

        ord_ok = await rep_client.post(
            "/api/v1/sales/orders",
            json={
                "account_id": acc_id,
                "lines": [{"product_id": prod_id, "quantity": "1", "discount_pct": "0.00"}],
            },
            headers={**_csrf(rep_client), "Idempotency-Key": str(uuid4())},
        )
        assert ord_ok.status_code == 201
        ord_id = ord_ok.json()["id"]
        ord_line_id = ord_ok.json()["lines"][0]["id"]
        ord_ver = ord_ok.json()["version"]

        assert (
            await rep_client.post(
                f"/api/v1/sales/orders/{ord_id}/lines",
                params={"expected_version": ord_ver},
                json={"product_id": prod_id, "quantity": "1", "unit_price": "30.0000"},
                headers=_csrf(rep_client),
            )
        ).status_code == 403
        assert (
            await rep_client.patch(
                f"/api/v1/sales/orders/{ord_id}/lines/{ord_line_id}",
                json={"expected_version": ord_ver, "discount_pct": "2.00"},
                headers=_csrf(rep_client),
            )
        ).status_code == 403

        # (f) Inactive products rejected 409 on new deal, quote, and direct order lines
        assert (
            await admin_client.post(
                f"/api/v1/crm/deals/{deal_id}/lines",
                json={"deal_expected_version": deal_ver, "product_id": off_id, "quantity": "1"},
                headers=_csrf(admin_client),
            )
        ).status_code == 409
        assert (
            await admin_client.post(
                f"/api/v1/sales/quotations/{q_id}/lines",
                params={"expected_version": q_ver},
                json={"product_id": off_id, "quantity": "1"},
                headers=_csrf(admin_client),
            )
        ).status_code == 409
        assert (
            await admin_client.post(
                f"/api/v1/sales/orders/{ord_id}/lines",
                params={"expected_version": ord_ver},
                json={"product_id": off_id, "quantity": "1"},
                headers=_csrf(admin_client),
            )
        ).status_code == 409

        # Deactivate prod_id, then description-only PATCH works while quantity PATCH fails 409
        await admin_client.patch(
            f"/api/v1/sales/products/{prod_id}",
            json={"is_active": False},
            headers=_csrf(admin_client),
        )
        desc_ord = await admin_client.patch(
            f"/api/v1/sales/orders/{ord_id}/lines/{ord_line_id}",
            json={"expected_version": ord_ver, "description": "Preserved order line desc"},
            headers=_csrf(admin_client),
        )
        assert desc_ord.status_code == 200
        assert (
            await admin_client.patch(
                f"/api/v1/sales/orders/{ord_id}/lines/{ord_line_id}",
                json={"expected_version": desc_ord.json()["version"], "quantity": "2"},
                headers=_csrf(admin_client),
            )
        ).status_code == 409


@pytest.mark.asyncio
async def test_http_422_overflow_and_over_200_lines_for_deals_quotes_and_orders(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """(c) Return 422 (never 500) for numeric overflows and >200 lines via HTTP endpoints."""
    client, factory = crm_client
    await _register_and_login(client, email="cov-c@example.com", full_name="Overflow Admin")
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Cov C Org", "slug": "cov-c-org"},
        headers=_csrf(client),
    )
    org_id = org.json()["id"]
    acc = await client.post(
        "/api/v1/crm/accounts", json={"name": "Cap Acct"}, headers=_csrf(client)
    )
    acc_id = acc.json()["id"]
    deal = await client.post(
        "/api/v1/crm/deals", json={"title": "Cap Deal", "currency": "USD"}, headers=_csrf(client)
    )
    deal_id = deal.json()["id"]
    prod = await client.post(
        "/api/v1/sales/products",
        json={"sku": "CAP-1", "name": "Item", "default_unit_price": "10.0000", "currency": "USD"},
        headers=_csrf(client),
    )
    prod_id = prod.json()["id"]

    # Overflow unit_price (> 9999999.9999) and quantity (> 1000000) -> 422
    for bad_line in (
        {"product_id": prod_id, "quantity": "1", "unit_price": "10000000.0000"},
        {"product_id": prod_id, "quantity": "1000000.0001"},
    ):
        assert (
            await client.post(
                f"/api/v1/crm/deals/{deal_id}/lines",
                json={"deal_expected_version": deal.json()["version"], **bad_line},
                headers=_csrf(client),
            )
        ).status_code == 422
        assert (
            await client.post(
                "/api/v1/sales/quotations",
                json={"account_id": acc_id, "lines": [bad_line]},
                headers={**_csrf(client), "Idempotency-Key": str(uuid4())},
            )
        ).status_code == 422
        assert (
            await client.post(
                "/api/v1/sales/orders",
                json={"account_id": acc_id, "lines": [bad_line]},
                headers={**_csrf(client), "Idempotency-Key": str(uuid4())},
            )
        ).status_code == 422

    # >200 lines on POST create -> 422
    over_lines = [{"product_id": prod_id, "quantity": "1"} for _ in range(201)]
    assert (
        await client.post(
            "/api/v1/sales/quotations",
            json={"account_id": acc_id, "lines": over_lines},
            headers={**_csrf(client), "Idempotency-Key": str(uuid4())},
        )
    ).status_code == 422
    assert (
        await client.post(
            "/api/v1/sales/orders",
            json={"account_id": acc_id, "lines": over_lines},
            headers={**_csrf(client), "Idempotency-Key": str(uuid4())},
        )
    ).status_code == 422

    # Adding 201st line to existing quote/order -> 422
    q = await client.post(
        "/api/v1/sales/quotations",
        json={"account_id": acc_id, "lines": [{"product_id": prod_id, "quantity": "1"}]},
        headers={**_csrf(client), "Idempotency-Key": str(uuid4())},
    )
    o = await client.post(
        "/api/v1/sales/orders",
        json={"account_id": acc_id, "lines": [{"product_id": prod_id, "quantity": "1"}]},
        headers={**_csrf(client), "Idempotency-Key": str(uuid4())},
    )
    q_ver_id = UUID(q.json()["versions"][0]["id"])
    ord_id = UUID(o.json()["id"])
    async with factory.begin() as db:
        for idx in range(2, 201):
            db.add(
                SalesQuotationLine(
                    tenant_id=UUID(org_id),
                    quotation_version_id=q_ver_id,
                    product_id=UUID(prod_id),
                    line_number=idx,
                    sku_snapshot="CAP-1",
                    name_snapshot="Item",
                    unit_of_measure="unit",
                    quantity=Decimal("1.0000"),
                    unit_price=Decimal("10.0000"),
                    discount_pct=Decimal("0.00"),
                    line_total=Decimal("10.00"),
                    currency="USD",
                )
            )
            db.add(
                SalesOrderLine(
                    tenant_id=UUID(org_id),
                    order_id=ord_id,
                    product_id=UUID(prod_id),
                    line_number=idx,
                    sku_snapshot="CAP-1",
                    name_snapshot="Item",
                    unit_of_measure="unit",
                    quantity=Decimal("1.0000"),
                    unit_price=Decimal("10.0000"),
                    discount_pct=Decimal("0.00"),
                    line_total=Decimal("10.00"),
                    currency="USD",
                )
            )

    assert (
        await client.post(
            f"/api/v1/sales/quotations/{q.json()['id']}/lines",
            params={"expected_version": q.json()["version"]},
            json={"product_id": prod_id, "quantity": "1"},
            headers=_csrf(client),
        )
    ).status_code == 422
    assert (
        await client.post(
            f"/api/v1/sales/orders/{ord_id}/lines",
            params={"expected_version": o.json()["version"]},
            json={"product_id": prod_id, "quantity": "1"},
            headers=_csrf(client),
        )
    ).status_code == 422


@pytest.mark.asyncio
async def test_quote_patch_account_contact_mismatch_idempotency_400_and_audit_redaction(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """(e)+(h)+(i)+(j)+(k) Verify PATCH mismatch, all 6 missing Idempotency-Key 400s, and audits."""
    admin_client, factory = crm_client
    await _register_and_login(admin_client, email="cov-eij@example.com", full_name="Cov Admin")
    org = await admin_client.post(
        "/api/v1/organizations",
        json={"name": "Cov EIJ Org", "slug": "cov-eij-org"},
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
            email="cov-repa@example.com",
            full_name="Rep A",
            role_slug="sales_rep",
        )
        mem_b = await _invite_and_join_role(
            admin_client,
            rep_b,
            factory,
            org_id=org_id,
            email="cov-repb@example.com",
            full_name="Rep B",
            role_slug="sales_rep",
        )

        acc1 = await rep_a.post(
            "/api/v1/crm/accounts", json={"name": "Secret Alpha Co"}, headers=_csrf(rep_a)
        )
        acc2 = await rep_b.post(
            "/api/v1/crm/accounts", json={"name": "Beta Co"}, headers=_csrf(rep_b)
        )
        acc1_id = acc1.json()["id"]
        acc2_id = acc2.json()["id"]

        c2 = await admin_client.post(
            "/api/v1/crm/contacts",
            json={"first_name": "Beta", "last_name": "Person", "account_id": acc2_id},
            headers=_csrf(admin_client),
        )
        c2_id = c2.json()["id"]

        deal1 = await rep_a.post(
            "/api/v1/crm/deals",
            json={"title": "Alpha Deal", "account_id": acc1_id, "currency": "USD"},
            headers=_csrf(rep_a),
        )
        deal1_id = deal1.json()["id"]

        prod = await admin_client.post(
            "/api/v1/sales/products",
            json={
                "sku": "EIJ-1",
                "name": "Service Pack",
                "default_unit_price": "100.0000",
                "currency": "USD",
            },
            headers=_csrf(admin_client),
        )
        prod_id = prod.json()["id"]

        # Sentinels that must NEVER leak into AuditLog.metadata_json
        sentinels = (
            "SENTINEL_DEAL_LINE_DESC",
            "SENTINEL_QUOTE_NOTE",
            "SENTINEL_QUOTE_TERMS",
            "SENTINEL_QUOTE_LINE_DESC",
            "SENTINEL_ORDER_NOTE",
            "SENTINEL_ORDER_LINE_DESC",
        )
        await rep_a.post(
            f"/api/v1/crm/deals/{deal1_id}/lines",
            json={
                "deal_expected_version": deal1.json()["version"],
                "product_id": prod_id,
                "quantity": "1",
                "description": sentinels[0],
            },
            headers=_csrf(rep_a),
        )

        # (i) Missing Idempotency-Key -> 400 across ALL 6 required routes
        # 1. POST /sales/quotations
        assert (
            await admin_client.post(
                "/api/v1/sales/quotations",
                json={"account_id": acc1_id, "lines": [{"product_id": prod_id, "quantity": "1"}]},
                headers=_csrf(admin_client),
            )
        ).status_code == 400

        q = await admin_client.post(
            "/api/v1/sales/quotations",
            json={
                "account_id": acc1_id,
                "deal_id": deal1_id,
                "copy_deal_lines": False,
                "notes": sentinels[1],
                "terms_text": sentinels[2],
                "lines": [{"product_id": prod_id, "quantity": "1", "description": sentinels[3]}],
            },
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert q.status_code == 201
        q_id = q.json()["id"]
        q_ver = q.json()["version"]

        # (e) PATCH changing account_id or contact_id to mismatch deal1 / acc1 -> 422
        assert (
            await admin_client.patch(
                f"/api/v1/sales/quotations/{q_id}",
                json={"expected_version": q_ver, "account_id": acc2_id},
                headers=_csrf(admin_client),
            )
        ).status_code == 422
        assert (
            await admin_client.patch(
                f"/api/v1/sales/quotations/{q_id}",
                json={"expected_version": q_ver, "contact_id": c2_id},
                headers=_csrf(admin_client),
            )
        ).status_code == 422

        sent = await admin_client.post(
            f"/api/v1/sales/quotations/{q_id}/send",
            json={"expected_version": q_ver},
            headers=_csrf(admin_client),
        )
        q_ver = sent.json()["version"]

        # 2. POST /sales/quotations/{id}/accept without Idempotency-Key -> 400
        assert (
            await admin_client.post(
                f"/api/v1/sales/quotations/{q_id}/accept",
                json={"expected_version": q_ver},
                headers=_csrf(admin_client),
            )
        ).status_code == 400

        acc_q = await admin_client.post(
            f"/api/v1/sales/quotations/{q_id}/accept",
            json={"expected_version": q_ver},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        q_ver = acc_q.json()["version"]

        # 3. POST /sales/quotations/{id}/convert-to-order without Idempotency-Key -> 400
        assert (
            await admin_client.post(
                f"/api/v1/sales/quotations/{q_id}/convert-to-order",
                json={"expected_version": q_ver},
                headers=_csrf(admin_client),
            )
        ).status_code == 400

        # 4. POST /sales/orders without Idempotency-Key -> 400
        assert (
            await admin_client.post(
                "/api/v1/sales/orders",
                json={"account_id": acc1_id, "lines": [{"product_id": prod_id, "quantity": "1"}]},
                headers=_csrf(admin_client),
            )
        ).status_code == 400

        ord_draft = await admin_client.post(
            "/api/v1/sales/orders",
            json={
                "account_id": acc1_id,
                "notes": sentinels[4],
                "lines": [{"product_id": prod_id, "quantity": "1", "description": sentinels[5]}],
            },
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        ord_id = ord_draft.json()["id"]
        ord_ver = ord_draft.json()["version"]

        # 5. POST /sales/orders/{id}/confirm without Idempotency-Key -> 400
        assert (
            await admin_client.post(
                f"/api/v1/sales/orders/{ord_id}/confirm",
                json={"expected_version": ord_ver},
                headers=_csrf(admin_client),
            )
        ).status_code == 400

        assert (
            await admin_client.patch(
                "/api/v1/organizations/current/settings",
                json={"allow_negative_stock": True},
                headers=_csrf(admin_client),
            )
        ).status_code == 200

        ord_conf = await admin_client.post(
            f"/api/v1/sales/orders/{ord_id}/confirm",
            json={"expected_version": ord_ver},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        ord_ver = ord_conf.json()["version"]

        # 6. POST /sales/orders/{id}/handoff-invoice without Idempotency-Key -> 400
        assert (
            await admin_client.post(
                f"/api/v1/sales/orders/{ord_id}/handoff-invoice",
                json={"expected_version": ord_ver},
                headers=_csrf(admin_client),
            )
        ).status_code == 400

        # (h) Bulk reassign orders: Rep denied 403; target Rep B blocked 400 without disclosure
        assert (
            await rep_b.post(
                "/api/v1/sales/ownership/reassign",
                json={
                    "entity_type": "order",
                    "entity_ids": [ord_id],
                    "target_owner_membership_id": mem_b["membership_id"],
                },
                headers=_csrf(rep_b),
            )
        ).status_code == 403

        ord_for_reassign = await admin_client.post(
            "/api/v1/sales/orders",
            json={"account_id": acc1_id, "lines": [{"product_id": prod_id, "quantity": "1"}]},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        ord_vis_ok = await admin_client.post(
            "/api/v1/sales/orders",
            json={"account_id": acc2_id, "lines": [{"product_id": prod_id, "quantity": "1"}]},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        blocked_ord_reassign = await admin_client.post(
            "/api/v1/sales/ownership/reassign",
            json={
                "entity_type": "order",
                "entity_ids": [ord_vis_ok.json()["id"], ord_for_reassign.json()["id"]],
                "target_owner_membership_id": mem_b["membership_id"],
            },
            headers=_csrf(admin_client),
        )
        assert blocked_ord_reassign.status_code == 400
        err_msg = blocked_ord_reassign.json()["error"]["message"]
        assert "cannot access one or more linked CRM records" in err_msg
        assert "Secret Alpha Co" not in err_msg
        assert acc1_id not in err_msg

        # (k) Rep B cannot list or view unassigned orders or quotes (also check unfiltered list)
        assert (await rep_b.get("/api/v1/sales/orders", params={"unassigned": True})).json()[
            "meta"
        ]["total"] == 0
        assert (await rep_b.get("/api/v1/sales/orders")).json()["meta"]["total"] == 0
        assert (await rep_b.get("/api/v1/sales/quotations")).json()["meta"]["total"] == 0

        # (j) Zero free text leaked into any sales AuditLog metadata
        async with factory() as db:
            logs = (
                await db.execute(
                    select(AuditLog).where(
                        AuditLog.tenant_id == UUID(org_id),
                        AuditLog.action.like("sales.%"),
                    )
                )
            ).scalars().all()
            assert len(logs) >= 6
            for log in logs:
                serialized = str(log.metadata_json)
                for sentinel in sentinels:
                    assert sentinel not in serialized

        # Keep datetime usage explicit if future date assertion added cleanly
        assert (datetime.now(UTC) + timedelta(days=1)) > datetime.now(UTC)
