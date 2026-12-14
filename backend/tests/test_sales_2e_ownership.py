"""Tests for Sub-Phase 2E Sales ownership deactivation hooks and bulk reassignment."""

from uuid import UUID, uuid4

import pytest
from app.modules.audit.models import AuditLog
from app.modules.authentication.rate_limit import reset_local_rate_limits
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from test_crm_2a import _csrf, _register_and_login
from test_crm_2a import crm_client as crm_client
from test_sales_2e_catalog import _invite_and_join_role


@pytest.mark.asyncio
async def test_member_deactivation_unassigns_mutable_sales_docs_and_bulk_reassign_rules(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Verify suspension unassigns mutable quotes/orders and reassign checks parent visibility."""
    admin_client, factory = crm_client
    await _register_and_login(admin_client, email="own-admin@example.com", full_name="Owner Admin")
    org = await admin_client.post(
        "/api/v1/organizations",
        json={"name": "Ownership Org", "slug": "ownership-org"},
        headers=_csrf(admin_client),
    )
    org_id = org.json()["id"]

    async with (
        AsyncClient(transport=admin_client._transport, base_url="http://testserver") as rep_a,
        AsyncClient(transport=admin_client._transport, base_url="http://testserver") as rep_b,
        AsyncClient(transport=admin_client._transport, base_url="http://testserver") as ro_client,
    ):
        reset_local_rate_limits()
        mem_a = await _invite_and_join_role(
            admin_client,
            rep_a,
            factory,
            org_id=org_id,
            email="own-repa@example.com",
            full_name="Rep A",
            role_slug="sales_rep",
        )
        mem_b = await _invite_and_join_role(
            admin_client,
            rep_b,
            factory,
            org_id=org_id,
            email="own-repb@example.com",
            full_name="Rep B",
            role_slug="sales_rep",
        )
        await _invite_and_join_role(
            admin_client,
            ro_client,
            factory,
            org_id=org_id,
            email="own-ro@example.com",
            full_name="Read Only",
            role_slug="read_only",
        )
        mem_a_id = mem_a["membership_id"]
        mem_b_id = mem_b["membership_id"]

        prod = await admin_client.post(
            "/api/v1/sales/products",
            json={
                "sku": "OWN-1",
                "name": "License",
                "default_unit_price": "100.0000",
                "currency": "USD",
            },
            headers=_csrf(admin_client),
        )
        prod_id = prod.json()["id"]

        acc_a = await rep_a.post(
            "/api/v1/crm/accounts", json={"name": "Rep A Account"}, headers=_csrf(rep_a)
        )
        acc_a_id = acc_a.json()["id"]

        acc_b = await rep_b.post(
            "/api/v1/crm/accounts", json={"name": "Rep B Account"}, headers=_csrf(rep_b)
        )
        acc_b_id = acc_b.json()["id"]

        # Rep A creates 3 quotes (draft, sent, accepted) + 2 orders (draft, confirmed)
        q_draft = await rep_a.post(
            "/api/v1/sales/quotations",
            json={"account_id": acc_a_id, "lines": [{"product_id": prod_id, "quantity": "1"}]},
            headers={**_csrf(rep_a), "Idempotency-Key": str(uuid4())},
        )
        q_sent = await rep_a.post(
            "/api/v1/sales/quotations",
            json={"account_id": acc_a_id, "lines": [{"product_id": prod_id, "quantity": "1"}]},
            headers={**_csrf(rep_a), "Idempotency-Key": str(uuid4())},
        )
        q_sent_res = await rep_a.post(
            f"/api/v1/sales/quotations/{q_sent.json()['id']}/send",
            json={"expected_version": q_sent.json()["version"]},
            headers=_csrf(rep_a),
        )
        assert q_sent_res.status_code == 200

        q_acc = await rep_a.post(
            "/api/v1/sales/quotations",
            json={"account_id": acc_a_id, "lines": [{"product_id": prod_id, "quantity": "1"}]},
            headers={**_csrf(rep_a), "Idempotency-Key": str(uuid4())},
        )
        q_acc_sent = await rep_a.post(
            f"/api/v1/sales/quotations/{q_acc.json()['id']}/send",
            json={"expected_version": q_acc.json()["version"]},
            headers=_csrf(rep_a),
        )
        q_acc_done = await admin_client.post(
            f"/api/v1/sales/quotations/{q_acc.json()['id']}/accept",
            json={"expected_version": q_acc_sent.json()["version"]},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert q_acc_done.status_code == 200

        # Also create an Admin-owned draft quote on Rep B's account for positive reassign test
        q_for_repb = await admin_client.post(
            "/api/v1/sales/quotations",
            json={"account_id": acc_b_id, "lines": [{"product_id": prod_id, "quantity": "1"}]},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert q_for_repb.status_code == 201
        q_for_repb_id = q_for_repb.json()["id"]

        ord_draft = await rep_a.post(
            "/api/v1/sales/orders",
            json={"account_id": acc_a_id, "lines": [{"product_id": prod_id, "quantity": "1"}]},
            headers={**_csrf(rep_a), "Idempotency-Key": str(uuid4())},
        )
        ord_conf_init = await rep_a.post(
            "/api/v1/sales/orders",
            json={"account_id": acc_a_id, "lines": [{"product_id": prod_id, "quantity": "1"}]},
            headers={**_csrf(rep_a), "Idempotency-Key": str(uuid4())},
        )
        assert (
            await admin_client.patch(
                "/api/v1/organizations/current/settings",
                json={"allow_negative_stock": True},
                headers=_csrf(admin_client),
            )
        ).status_code == 200

        ord_conf = await admin_client.post(
            f"/api/v1/sales/orders/{ord_conf_init.json()['id']}/confirm",
            json={"expected_version": ord_conf_init.json()["version"]},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert ord_conf.status_code == 200

        # Rep B is denied bulk reassign (403)
        assert (
            await rep_b.post(
                "/api/v1/sales/ownership/reassign",
                json={
                    "entity_type": "quotation",
                    "entity_ids": [q_draft.json()["id"]],
                    "target_owner_membership_id": mem_b_id,
                },
                headers=_csrf(rep_b),
            )
        ).status_code == 403

        # Suspend Rep A -> unassigns draft+sent quotes and draft order, preserves accepted+confirmed
        sus = await admin_client.patch(
            f"/api/v1/memberships/{mem_a_id}",
            json={"status": "suspended"},
            headers=_csrf(admin_client),
        )
        assert sus.status_code == 200, sus.text

        assert (
            await admin_client.get(f"/api/v1/sales/quotations/{q_draft.json()['id']}")
        ).json()["owner_membership_id"] is None
        assert (
            await admin_client.get(f"/api/v1/sales/quotations/{q_sent.json()['id']}")
        ).json()["owner_membership_id"] is None
        assert (
            await admin_client.get(f"/api/v1/sales/quotations/{q_acc.json()['id']}")
        ).json()["owner_membership_id"] == mem_a_id

        assert (
            await admin_client.get(f"/api/v1/sales/orders/{ord_draft.json()['id']}")
        ).json()["owner_membership_id"] is None
        assert (
            await admin_client.get(f"/api/v1/sales/orders/{ord_conf_init.json()['id']}")
        ).json()["owner_membership_id"] == mem_a_id

        # Unassigned quotes & orders are invisible to Rep B (lacking read_all), visible to Read-Only
        assert (
            await rep_b.get(f"/api/v1/sales/quotations/{q_draft.json()['id']}")
        ).status_code == 404
        assert (await rep_b.get("/api/v1/sales/quotations", params={"unassigned": True})).json()[
            "meta"
        ]["total"] == 0
        ro_quotes = await ro_client.get("/api/v1/sales/quotations", params={"unassigned": True})
        assert ro_quotes.json()["meta"]["total"] == 2
        assert (
            await rep_b.get(f"/api/v1/sales/orders/{ord_draft.json()['id']}")
        ).status_code == 404
        assert (await ro_client.get("/api/v1/sales/orders", params={"unassigned": True})).json()[
            "meta"
        ]["total"] == 1

        # Reassigning Rep A's quotes to Rep B fails 400 because acc_a is invisible to Rep B
        blocked_reassign = await admin_client.post(
            "/api/v1/sales/ownership/reassign",
            json={
                "entity_type": "quotation",
                "entity_ids": [q_draft.json()["id"], q_sent.json()["id"]],
                "target_owner_membership_id": mem_b_id,
            },
            headers=_csrf(admin_client),
        )
        assert blocked_reassign.status_code == 400
        assert (
            "cannot access one or more linked CRM records"
            in blocked_reassign.json()["error"]["message"]
        )

        # Positive reassign: reassign Admin's quote on acc_b_id to Rep B -> Rep B can now read it!
        ok_reassign_repb = await admin_client.post(
            "/api/v1/sales/ownership/reassign",
            json={
                "entity_type": "quotation",
                "entity_ids": [q_for_repb_id],
                "target_owner_membership_id": mem_b_id,
            },
            headers=_csrf(admin_client),
        )
        assert ok_reassign_repb.status_code == 200
        assert ok_reassign_repb.json()["updated_count"] == 1
        assert (await rep_b.get(f"/api/v1/sales/quotations/{q_for_repb_id}")).status_code == 200

        # Reassign mix of mutable (draft/sent) + terminal (accepted) quotations to Admin:
        # terminal accepted quote is cleanly skipped so updated_count == 2
        admin_mid = (
            await admin_client.post(
                "/api/v1/crm/accounts", json={"name": "Probe"}, headers=_csrf(admin_client)
            )
        ).json()["owner_membership_id"]
        mix_reassign = await admin_client.post(
            "/api/v1/sales/ownership/reassign",
            json={
                "entity_type": "quotation",
                "entity_ids": [
                    q_draft.json()["id"],
                    q_sent.json()["id"],
                    q_acc.json()["id"],
                ],
                "target_owner_membership_id": admin_mid,
            },
            headers=_csrf(admin_client),
        )
        assert mix_reassign.status_code == 200
        assert mix_reassign.json()["updated_count"] == 2

        ord_reassign = await admin_client.post(
            "/api/v1/sales/ownership/reassign",
            json={
                "entity_type": "order",
                "entity_ids": [ord_draft.json()["id"], ord_conf_init.json()["id"]],
                "target_owner_membership_id": admin_mid,
            },
            headers=_csrf(admin_client),
        )
        assert ord_reassign.status_code == 200
        assert ord_reassign.json()["updated_count"] == 1

        # Verify audit events recorded
        async with factory() as db:
            deact_log = (
                await db.execute(
                    select(AuditLog).where(
                        AuditLog.tenant_id == UUID(org_id),
                        AuditLog.action == "sales.ownership.unassigned_on_member_deactivation",
                    )
                )
            ).scalar_one()
            assert deact_log.metadata_json["counts"] == {"quotations": 2, "orders": 1}
