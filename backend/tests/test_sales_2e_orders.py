"""API, permission, handoff, domain event, and conversion tests for Sub-Phase 2E Sales Orders."""

from uuid import UUID, uuid4

import pytest
from app.modules.audit.models import AuditLog
from app.modules.authentication.rate_limit import reset_local_rate_limits
from app.modules.sales.events import (
    SalesOrderCancelledEvent,
    SalesOrderConfirmedEvent,
    subscribe_sales_domain_event,
    unsubscribe_sales_domain_event,
)
from app.modules.sales.orders_service import (
    get_confirmed_order_fulfillment_lines,
    record_order_invoiced,
)
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from test_crm_2a import _csrf, _register_and_login
from test_crm_2a import crm_client as crm_client
from test_sales_2e_catalog import _invite_and_join_role


@pytest.mark.asyncio
async def test_quote_convert_to_order_cancel_reconvert_and_account_divergence_guard(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Verify quote->order conversion, cancel->re-convert, snapshot preservation, and Amend F."""
    client, _ = crm_client
    await _register_and_login(client, email="ord-admin@example.com", full_name="Order Admin")
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Orders Corp", "slug": "orders-corp"},
        headers=_csrf(client),
    )
    assert org.status_code == 201

    acc1 = await client.post(
        "/api/v1/crm/accounts", json={"name": "Account One"}, headers=_csrf(client)
    )
    acc2 = await client.post(
        "/api/v1/crm/accounts", json={"name": "Account Two"}, headers=_csrf(client)
    )
    acc1_id = acc1.json()["id"]
    acc2_id = acc2.json()["id"]

    prod = await client.post(
        "/api/v1/sales/products",
        json={
            "sku": "HW-100",
            "name": "Server Appliance",
            "default_unit_price": "500.0000",
            "currency": "USD",
        },
        headers=_csrf(client),
    )
    prod_id = prod.json()["id"]

    deal = await client.post(
        "/api/v1/crm/deals",
        json={"title": "Order Deal", "account_id": acc1_id, "currency": "USD"},
        headers=_csrf(client),
    )
    deal_id = deal.json()["id"]
    deal_ver = deal.json()["version"]

    # Create & accept quotation with custom overridden price (420.00)
    quote = await client.post(
        "/api/v1/sales/quotations",
        json={
            "account_id": acc1_id,
            "deal_id": deal_id,
            "lines": [
                {
                    "product_id": prod_id,
                    "quantity": "2",
                    "unit_price": "420.0000",
                    "discount_pct": "10.00",
                }
            ],
        },
        headers={**_csrf(client), "Idempotency-Key": str(uuid4())},
    )
    assert quote.status_code == 201
    q_id = quote.json()["id"]
    q_ver = quote.json()["version"]

    # Converting non-accepted quote fails 409
    not_accepted = await client.post(
        f"/api/v1/sales/quotations/{q_id}/convert-to-order",
        json={"expected_version": q_ver},
        headers={**_csrf(client), "Idempotency-Key": str(uuid4())},
    )
    assert not_accepted.status_code == 409

    sent = await client.post(
        f"/api/v1/sales/quotations/{q_id}/send",
        json={"expected_version": q_ver},
        headers=_csrf(client),
    )
    accepted = await client.post(
        f"/api/v1/sales/quotations/{q_id}/accept",
        json={"expected_version": sent.json()["version"]},
        headers={**_csrf(client), "Idempotency-Key": str(uuid4())},
    )
    assert accepted.status_code == 200
    q_ver = accepted.json()["version"]

    # Deactivate product after quote acceptance -> conversion still succeeds keeping snapshot!
    await client.patch(
        f"/api/v1/sales/products/{prod_id}", json={"is_active": False}, headers=_csrf(client)
    )

    # Missing Idempotency-Key on convert -> 400
    assert (
        await client.post(
            f"/api/v1/sales/quotations/{q_id}/convert-to-order",
            json={"expected_version": q_ver},
            headers=_csrf(client),
        )
    ).status_code == 400

    convert_key = str(uuid4())
    order1 = await client.post(
        f"/api/v1/sales/quotations/{q_id}/convert-to-order",
        json={"expected_version": q_ver},
        headers={**_csrf(client), "Idempotency-Key": convert_key},
    )
    assert order1.status_code == 201, order1.text
    assert order1.json()["order_number"].endswith("-000001")
    assert order1.json()["grand_total"] == "756.00"
    assert order1.json()["lines"][0]["unit_price"] == "420.0000"
    ord1_id = order1.json()["id"]

    # Replay returns identical SO
    order1_replay = await client.post(
        f"/api/v1/sales/quotations/{q_id}/convert-to-order",
        json={"expected_version": q_ver},
        headers={**_csrf(client), "Idempotency-Key": convert_key},
    )
    assert order1_replay.status_code == 201
    assert order1_replay.json()["id"] == ord1_id

    # Second active conversion fails 409 while order1 is active
    dup_convert = await client.post(
        f"/api/v1/sales/quotations/{q_id}/convert-to-order",
        json={"expected_version": q_ver},
        headers={**_csrf(client), "Idempotency-Key": str(uuid4())},
    )
    assert dup_convert.status_code == 409

    # Cancel order1 -> re-convert accepted quote cleanly!
    cancelled = await client.post(
        f"/api/v1/sales/orders/{ord1_id}/cancel",
        json={"expected_version": order1.json()["version"]},
        headers=_csrf(client),
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["invoicing_status"] == "not_ready"
    assert cancelled.json()["fulfillment_status"] == "cancelled"

    order2 = await client.post(
        f"/api/v1/sales/quotations/{q_id}/convert-to-order",
        json={"expected_version": q_ver},
        headers={**_csrf(client), "Idempotency-Key": str(uuid4())},
    )
    assert order2.status_code == 201
    assert order2.json()["order_number"].endswith("-000002")

    # Cancel order2, then diverge deal.account_id in CRM -> next convert returns 409 (Amendment F)
    await client.post(
        f"/api/v1/sales/orders/{order2.json()['id']}/cancel",
        json={"expected_version": order2.json()["version"]},
        headers=_csrf(client),
    )
    await client.patch(
        f"/api/v1/crm/deals/{deal_id}",
        json={"expected_version": deal_ver, "account_id": acc2_id},
        headers=_csrf(client),
    )
    diverged = await client.post(
        f"/api/v1/sales/quotations/{q_id}/convert-to-order",
        json={"expected_version": q_ver},
        headers={**_csrf(client), "Idempotency-Key": str(uuid4())},
    )
    assert diverged.status_code == 409


@pytest.mark.asyncio
async def test_orders_confirm_cancel_handoff_domain_events_and_phase3_hooks(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Exercise confirm, immutability, domain events, AR handoff, cancel lock, and Rep RBAC."""
    admin_client, factory = crm_client
    await _register_and_login(admin_client, email="ord-mgr@example.com", full_name="Order Manager")
    org = await admin_client.post(
        "/api/v1/organizations",
        json={"name": "Fulfillment Org", "slug": "fulfillment-org"},
        headers=_csrf(admin_client),
    )
    org_id = org.json()["id"]

    confirmed_events: list[SalesOrderConfirmedEvent] = []
    cancelled_events: list[SalesOrderCancelledEvent] = []

    async def _on_confirm(evt: SalesOrderConfirmedEvent) -> None:
        confirmed_events.append(evt)

    async def _on_cancel(evt: SalesOrderCancelledEvent) -> None:
        cancelled_events.append(evt)

    subscribe_sales_domain_event("sales.order.confirmed", _on_confirm)
    subscribe_sales_domain_event("sales.order.cancelled", _on_cancel)

    try:
        async with AsyncClient(
            transport=admin_client._transport, base_url="http://testserver"
        ) as rep_client:
            reset_local_rate_limits()
            await _invite_and_join_role(
                admin_client,
                rep_client,
                factory,
                org_id=org_id,
                email="ord-rep@example.com",
                full_name="Order Rep",
                role_slug="sales_rep",
            )

            acc = await rep_client.post(
                "/api/v1/crm/accounts", json={"name": "Rep Buyer"}, headers=_csrf(rep_client)
            )
            acc_id = acc.json()["id"]

            good_prod = await admin_client.post(
                "/api/v1/sales/products",
                json={
                    "sku": "BOX-1",
                    "name": "Physical Box",
                    "product_type": "good",
                    "default_unit_price": "100.0000",
                    "currency": "USD",
                },
                headers=_csrf(admin_client),
            )
            svc_prod = await admin_client.post(
                "/api/v1/sales/products",
                json={
                    "sku": "SVC-1",
                    "name": "Install Service",
                    "product_type": "service",
                    "default_unit_price": "50.0000",
                    "currency": "USD",
                },
                headers=_csrf(admin_client),
            )
            good_id = good_prod.json()["id"]
            svc_id = svc_prod.json()["id"]

            # Sales Rep creates direct draft order
            rep_order = await rep_client.post(
                "/api/v1/sales/orders",
                json={
                    "account_id": acc_id,
                    "lines": [{"product_id": good_id, "quantity": "3"}],
                },
                headers={**_csrf(rep_client), "Idempotency-Key": str(uuid4())},
            )
            assert rep_order.status_code == 201
            ord_id = rep_order.json()["id"]
            ord_ver = rep_order.json()["version"]

            # Add second line (service) & confirm permission boundary for Rep (403)
            with_svc = await rep_client.post(
                f"/api/v1/sales/orders/{ord_id}/lines",
                params={"expected_version": ord_ver},
                json={"product_id": svc_id, "quantity": "1"},
                headers=_csrf(rep_client),
            )
            assert with_svc.status_code == 201
            ord_ver = with_svc.json()["version"]
            assert with_svc.json()["grand_total"] == "350.00"

            assert (
                await rep_client.post(
                    f"/api/v1/sales/orders/{ord_id}/confirm",
                    json={"expected_version": ord_ver},
                    headers={**_csrf(rep_client), "Idempotency-Key": str(uuid4())},
                )
            ).status_code == 403

            # With default allow_negative_stock=False, confirming zero-stock good line returns 409
            short_confirm = await admin_client.post(
                f"/api/v1/sales/orders/{ord_id}/confirm",
                json={"expected_version": ord_ver},
                headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
            )
            assert short_confirm.status_code == 409
            assert "BOX-1" in short_confirm.text

            # Service-only order confirms cleanly even at zero stock
            svc_only = await admin_client.post(
                "/api/v1/sales/orders",
                json={"account_id": acc_id, "lines": [{"product_id": svc_id, "quantity": "2"}]},
                headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
            )
            assert svc_only.status_code == 201
            svc_conf = await admin_client.post(
                f"/api/v1/sales/orders/{svc_only.json()['id']}/confirm",
                json={"expected_version": svc_only.json()["version"]},
                headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
            )
            assert svc_conf.status_code == 200
            confirmed_events.clear()

            # Enable allow_negative_stock for remaining zero-stock Sales 2E order checks
            assert (
                await admin_client.patch(
                    "/api/v1/organizations/current/settings",
                    json={"allow_negative_stock": True},
                    headers=_csrf(admin_client),
                )
            ).status_code == 200

            # Admin confirms order -> ready_for_reservation & ready_for_invoicing + domain event
            confirm_key = str(uuid4())
            confirmed = await admin_client.post(
                f"/api/v1/sales/orders/{ord_id}/confirm",
                json={"expected_version": ord_ver},
                headers={**_csrf(admin_client), "Idempotency-Key": confirm_key},
            )
            assert confirm_key
            assert confirmed.status_code == 200
            assert confirmed.json()["status"] == "confirmed"
            assert confirmed.json()["invoicing_status"] == "ready_for_invoicing"
            assert confirmed.json()["fulfillment_status"] == "ready_for_reservation"
            ord_ver = confirmed.json()["version"]
            assert len(confirmed_events) == 1
            assert confirmed_events[0].order_id == UUID(ord_id)

            # Confirmed order is strictly immutable (409)
            assert (
                await admin_client.patch(
                    f"/api/v1/sales/orders/{ord_id}",
                    json={"expected_version": ord_ver, "notes": "Blocked"},
                    headers=_csrf(admin_client),
                )
            ).status_code == 409
            assert (
                await admin_client.post(
                    f"/api/v1/sales/orders/{ord_id}/lines",
                    params={"expected_version": ord_ver},
                    json={"product_id": good_id, "quantity": "1"},
                    headers=_csrf(admin_client),
                )
            ).status_code == 409
            assert (
                await admin_client.delete(
                    f"/api/v1/sales/orders/{ord_id}", headers=_csrf(admin_client)
                )
            ).status_code == 409

            # Phase 3 Inventory contract returns only `good` fulfillment lines
            async with factory() as db:
                fulfill_lines = await get_confirmed_order_fulfillment_lines(
                    db, tenant_id=UUID(org_id), order_id=UUID(ord_id)
                )
                assert len(fulfill_lines) == 1
                assert fulfill_lines[0].sku_snapshot == "BOX-1"

            # Cancel confirmed un-handed-off order -> emits cancelled(was_confirmed=True)
            ord2 = await admin_client.post(
                "/api/v1/sales/orders",
                json={"account_id": acc_id, "lines": [{"product_id": good_id, "quantity": "1"}]},
                headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
            )
            ord2_id = ord2.json()["id"]
            ord2_conf = await admin_client.post(
                f"/api/v1/sales/orders/{ord2_id}/confirm",
                json={"expected_version": ord2.json()["version"]},
                headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
            )
            ord2_cancel = await admin_client.post(
                f"/api/v1/sales/orders/{ord2_id}/cancel",
                json={"expected_version": ord2_conf.json()["version"]},
                headers=_csrf(admin_client),
            )
            assert ord2_cancel.status_code == 200
            assert ord2_cancel.json()["fulfillment_status"] == "cancelled"
            assert ord2_cancel.json()["invoicing_status"] == "not_ready"
            assert len(cancelled_events) == 1
            assert cancelled_events[0].was_confirmed is True

            # Hand off order1 -> blocks subsequent /cancel (409),
            # and allows Finance record_order_invoiced
            handoff_key = str(uuid4())
            handoff = await admin_client.post(
                f"/api/v1/sales/orders/{ord_id}/handoff-invoice",
                json={"expected_version": ord_ver},
                headers={**_csrf(admin_client), "Idempotency-Key": handoff_key},
            )
            assert handoff.status_code == 200, handoff.text
            assert handoff.json()["invoicing_status"] == "handed_off"
            assert len(handoff.json()["lines"]) == 2
            ord_ver = handoff.json()["version"]

            # Replay returns identical handoff
            handoff_replay = await admin_client.post(
                f"/api/v1/sales/orders/{ord_id}/handoff-invoice",
                json={"expected_version": ord_ver - 1},
                headers={**_csrf(admin_client), "Idempotency-Key": handoff_key},
            )
            assert handoff_replay.status_code == 200

            # Cancel blocked 409 after handoff
            cancel_after_handoff = await admin_client.post(
                f"/api/v1/sales/orders/{ord_id}/cancel",
                json={"expected_version": ord_ver},
                headers=_csrf(admin_client),
            )
            assert cancel_after_handoff.status_code == 409

            # Phase 3 Finance contract marks order invoiced
            async with factory.begin() as db:
                invoiced = await record_order_invoiced(
                    db,
                    tenant_id=UUID(org_id),
                    order_id=UUID(ord_id),
                    external_invoice_ref="INV-2026-0042",
                )
                assert invoiced.invoicing_status == "invoiced"
                assert invoiced.external_invoice_ref == "INV-2026-0042"

            async with factory() as db:
                inv_logs = (
                    await db.execute(
                        select(AuditLog).where(
                            AuditLog.tenant_id == UUID(org_id),
                            AuditLog.action == "sales.order.invoiced",
                        )
                    )
                ).scalars().all()
                assert len(inv_logs) == 1
                assert inv_logs[0].metadata_json["external_invoice_ref"] == "INV-2026-0042"
    finally:
        unsubscribe_sales_domain_event("sales.order.confirmed", _on_confirm)
        unsubscribe_sales_domain_event("sales.order.cancelled", _on_cancel)
