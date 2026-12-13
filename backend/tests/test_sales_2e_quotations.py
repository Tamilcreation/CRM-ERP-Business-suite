"""API, permission, immutability, and Celery expiry tests for Sub-Phase 2E Quotations."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from app.core.celery_app import celery_app
from app.modules.audit.models import AuditLog
from app.modules.authentication.rate_limit import reset_local_rate_limits
from app.modules.sales.quotations_service import expire_all_overdue_quotations
from app.workers import tasks as _worker_tasks  # noqa: F401
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from test_crm_2a import _csrf, _register_and_login
from test_crm_2a import crm_client as crm_client
from test_sales_2e_catalog import _invite_and_join_role


@pytest.mark.asyncio
async def test_quotation_copy_deal_lines_revisions_immutability_and_accept_expiry(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Test create/copy-deal-lines, Amendments A/F/H/I, send/reject/revise/accept, and locks."""
    client, factory = crm_client
    await _register_and_login(client, email="qt-admin@example.com", full_name="Quote Admin")
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Quotes Co", "slug": "quotes-co"},
        headers=_csrf(client),
    )
    assert org.status_code == 201

    acc = await client.post(
        "/api/v1/crm/accounts",
        json={"name": "Acme Industries"},
        headers=_csrf(client),
    )
    acc_other = await client.post(
        "/api/v1/crm/accounts",
        json={"name": "Beta LLC"},
        headers=_csrf(client),
    )
    acc_id = acc.json()["id"]
    acc_other_id = acc_other.json()["id"]

    contact_other = await client.post(
        "/api/v1/crm/contacts",
        json={"first_name": "Wrong", "last_name": "Contact", "account_id": acc_other_id},
        headers=_csrf(client),
    )
    contact_other_id = contact_other.json()["id"]

    prod = await client.post(
        "/api/v1/sales/products",
        json={
            "sku": "QT-ITEM",
            "name": "Annual Subscription",
            "default_unit_price": "120.0000",
            "currency": "USD",
        },
        headers=_csrf(client),
    )
    prod_id = prod.json()["id"]

    deal = await client.post(
        "/api/v1/crm/deals",
        json={"title": "Acme Deal", "account_id": acc_id, "currency": "USD"},
        headers=_csrf(client),
    )
    deal_id = deal.json()["id"]
    deal_ver = deal.json()["version"]

    # Add overridden line to deal (custom unit_price 95.0000, discount 10%)
    dl = await client.post(
        f"/api/v1/crm/deals/{deal_id}/lines",
        json={
            "deal_expected_version": deal_ver,
            "product_id": prod_id,
            "quantity": "2",
            "unit_price": "95.0000",
            "discount_pct": "10.00",
        },
        headers=_csrf(client),
    )
    assert dl.status_code == 201
    assert dl.json()["deal_amount"] == "171.00"
    deal_ver = dl.json()["deal_version"]

    # Missing Idempotency-Key -> 400
    no_idem = await client.post(
        "/api/v1/sales/quotations",
        json={"account_id": acc_id, "deal_id": deal_id},
        headers=_csrf(client),
    )
    assert no_idem.status_code == 400

    # Amendment F: deal.account_id != quotation.account_id -> 422
    mismatch_acc = await client.post(
        "/api/v1/sales/quotations",
        json={"account_id": acc_other_id, "deal_id": deal_id},
        headers={**_csrf(client), "Idempotency-Key": str(uuid4())},
    )
    assert mismatch_acc.status_code == 422

    # Amendment F: contact.account_id != quotation.account_id -> 422
    mismatch_contact = await client.post(
        "/api/v1/sales/quotations",
        json={"account_id": acc_id, "contact_id": contact_other_id},
        headers={**_csrf(client), "Idempotency-Key": str(uuid4())},
    )
    assert mismatch_contact.status_code == 422

    # Create quotation copying deal lines without re-pricing & nullable valid_until
    # (Amendments A & I)
    idem_create = str(uuid4())
    created = await client.post(
        "/api/v1/sales/quotations",
        json={
            "account_id": acc_id,
            "deal_id": deal_id,
            "copy_deal_lines": True,
            "notes": "SECRET_QUOTE_NOTE_MUST_NOT_AUDIT",
            "terms_text": "SECRET_TERMS_MUST_NOT_AUDIT",
        },
        headers={**_csrf(client), "Idempotency-Key": idem_create},
    )
    assert created.status_code == 201, created.text
    q_id = created.json()["id"]
    assert created.json()["quote_number"].endswith("-000001")
    assert created.json()["valid_until"] is None
    assert created.json()["grand_total"] == "171.00"
    assert created.json()["lines"][0]["unit_price"] == "95.0000"
    q_line_id = created.json()["lines"][0]["id"]
    q_ver = created.json()["version"]

    # Replay returns exact quotation without consuming another sequence number
    replay = await client.post(
        "/api/v1/sales/quotations",
        json={
            "account_id": acc_id,
            "deal_id": deal_id,
            "copy_deal_lines": True,
            "notes": "SECRET_QUOTE_NOTE_MUST_NOT_AUDIT",
            "terms_text": "SECRET_TERMS_MUST_NOT_AUDIT",
        },
        headers={**_csrf(client), "Idempotency-Key": idem_create},
    )
    assert replay.status_code == 201
    assert replay.json()["id"] == q_id
    assert replay.json()["quote_number"] == created.json()["quote_number"]

    # Deactivate product AFTER quote created & mutate deal separately -> quote stays independent!
    await client.patch(
        f"/api/v1/sales/products/{prod_id}", json={"is_active": False}, headers=_csrf(client)
    )
    # Deleting deal's line does NOT alter quotation lines
    await client.delete(
        f"/api/v1/crm/deals/{deal_id}/lines/{dl.json()['line']['id']}",
        params={"deal_expected_version": deal_ver},
        headers=_csrf(client),
    )
    still_there = await client.get(f"/api/v1/sales/quotations/{q_id}")
    assert still_there.json()["grand_total"] == "171.00"

    # Description-only line edit works even while product is inactive (Amendment A)
    desc_edit = await client.patch(
        f"/api/v1/sales/quotations/{q_id}/lines/{q_line_id}",
        json={"expected_version": q_ver, "description": "Preserved line description"},
        headers=_csrf(client),
    )
    assert desc_edit.status_code == 200
    q_ver = desc_edit.json()["version"]

    # Price/quantity edit on inactive product fails 409 (Amendment H)
    reprice_fail = await client.patch(
        f"/api/v1/sales/quotations/{q_id}/lines/{q_line_id}",
        json={"expected_version": q_ver, "quantity": "3"},
        headers=_csrf(client),
    )
    assert reprice_fail.status_code == 409

    # Set valid_until to yesterday to test expired-accept guard, then send -> accept 409 -> revise
    yesterday = str(datetime.now(UTC).date() - timedelta(days=1))
    patched_date = await client.patch(
        f"/api/v1/sales/quotations/{q_id}",
        json={"expected_version": q_ver, "valid_until": yesterday},
        headers=_csrf(client),
    )
    assert patched_date.status_code == 200
    q_ver = patched_date.json()["version"]

    sent = await client.post(
        f"/api/v1/sales/quotations/{q_id}/send",
        json={"expected_version": q_ver},
        headers=_csrf(client),
    )
    assert sent.status_code == 200
    assert sent.json()["status"] == "sent"
    assert sent.json()["versions"][0]["status"] == "issued"
    q_ver = sent.json()["version"]

    # Accepting past valid_until fails 409 even before Celery beat runs
    expired_accept = await client.post(
        f"/api/v1/sales/quotations/{q_id}/accept",
        json={"expected_version": q_ver},
        headers={**_csrf(client), "Idempotency-Key": str(uuid4())},
    )
    assert expired_accept.status_code == 409

    # Reject with secret reason -> ensure audit log never leaks rejection_reason / notes / terms
    secret_reason = "SECRET_REJECTION_REASON_DO_NOT_AUDIT"
    rejected = await client.post(
        f"/api/v1/sales/quotations/{q_id}/reject",
        json={"expected_version": q_ver, "rejection_reason": secret_reason},
        headers=_csrf(client),
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    q_ver = rejected.json()["version"]

    # Revise creates v2 in draft, preserves grand_total 171.00 without re-pricing inactive product!
    next_month = str(datetime.now(UTC).date() + timedelta(days=30))
    revised = await client.post(
        f"/api/v1/sales/quotations/{q_id}/revise",
        json={"expected_version": q_ver, "valid_until": next_month},
        headers=_csrf(client),
    )
    assert revised.status_code == 200, revised.text
    assert revised.json()["status"] == "draft"
    assert revised.json()["current_version_number"] == 2
    assert [v["status"] for v in revised.json()["versions"]] == ["superseded", "draft"]
    assert revised.json()["grand_total"] == "171.00"
    q_ver = revised.json()["version"]

    # Send v2 and Accept (mandatory Idempotency-Key + replay check)
    sent_v2 = await client.post(
        f"/api/v1/sales/quotations/{q_id}/send",
        json={"expected_version": q_ver},
        headers=_csrf(client),
    )
    assert sent_v2.status_code == 200
    q_ver = sent_v2.json()["version"]

    accept_key = str(uuid4())
    accepted = await client.post(
        f"/api/v1/sales/quotations/{q_id}/accept",
        json={"expected_version": q_ver},
        headers={**_csrf(client), "Idempotency-Key": accept_key},
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "accepted"
    assert [v["status"] for v in accepted.json()["versions"]] == ["superseded", "accepted"]
    q_ver = accepted.json()["version"]

    # Accepted replay returns identical snapshot
    accept_replay = await client.post(
        f"/api/v1/sales/quotations/{q_id}/accept",
        json={"expected_version": q_ver - 1},
        headers={**_csrf(client), "Idempotency-Key": accept_key},
    )
    assert accept_replay.status_code == 200
    assert accept_replay.json()["status"] == "accepted"

    # Strictly immutable once accepted
    assert (
        await client.patch(
            f"/api/v1/sales/quotations/{q_id}",
            json={"expected_version": q_ver, "notes": "Blocked"},
            headers=_csrf(client),
        )
    ).status_code == 409
    assert (
        await client.post(
            f"/api/v1/sales/quotations/{q_id}/revise",
            json={"expected_version": q_ver},
            headers=_csrf(client),
        )
    ).status_code == 409
    assert (
        await client.post(
            f"/api/v1/sales/quotations/{q_id}/cancel",
            json={"expected_version": q_ver},
            headers=_csrf(client),
        )
    ).status_code == 409
    assert (
        await client.delete(f"/api/v1/sales/quotations/{q_id}", headers=_csrf(client))
    ).status_code == 409

    # Audit redaction check
    async with factory() as db:
        logs = (
            await db.execute(select(AuditLog).where(AuditLog.resource_type == "sales_quotation"))
        ).scalars().all()
        assert len(logs) >= 5
        for log in logs:
            raw = str(log.metadata_json)
            assert "SECRET_QUOTE_NOTE_MUST_NOT_AUDIT" not in raw
            assert "SECRET_TERMS_MUST_NOT_AUDIT" not in raw
            assert secret_reason not in raw


@pytest.mark.asyncio
async def test_quotation_ownership_visibility_permissions_and_celery_expiry(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Verify Amendment C ownership rules, Rep vs Read-Only gating, and daily Celery UTC expiry."""
    admin_client, factory = crm_client
    await _register_and_login(admin_client, email="qt-mgr@example.com", full_name="Quote Manager")
    org = await admin_client.post(
        "/api/v1/organizations",
        json={"name": "Quote Visibility Org", "slug": "quote-vis-org"},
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
            email="qt-repa@example.com",
            full_name="Rep A",
            role_slug="sales_rep",
        )
        mem_b = await _invite_and_join_role(
            admin_client,
            rep_b,
            factory,
            org_id=org_id,
            email="qt-repb@example.com",
            full_name="Rep B",
            role_slug="sales_rep",
        )
        await _invite_and_join_role(
            admin_client,
            ro_client,
            factory,
            org_id=org_id,
            email="qt-ro@example.com",
            full_name="Read Only",
            role_slug="read_only",
        )

        acc_a = await rep_a.post(
            "/api/v1/crm/accounts", json={"name": "Rep A Co"}, headers=_csrf(rep_a)
        )
        acc_a_id = acc_a.json()["id"]

        prod = await admin_client.post(
            "/api/v1/sales/products",
            json={
                "sku": "CEL-1",
                "name": "Service",
                "default_unit_price": "50.0000",
                "currency": "USD",
            },
            headers=_csrf(admin_client),
        )
        prod_id = prod.json()["id"]

        # Rep A cannot set owner_membership_id to Rep B without sales:quotations:assign (403)
        forb_assign = await rep_a.post(
            "/api/v1/sales/quotations",
            json={
                "account_id": acc_a_id,
                "owner_membership_id": mem_b["membership_id"],
                "lines": [{"product_id": prod_id, "quantity": "1"}],
            },
            headers={**_csrf(rep_a), "Idempotency-Key": str(uuid4())},
        )
        assert forb_assign.status_code == 403

        # Rep A creates quote -> owner defaults to Rep A (Amendment C)
        yesterday = str(datetime.now(UTC).date() - timedelta(days=1))
        rep_quote = await rep_a.post(
            "/api/v1/sales/quotations",
            json={
                "account_id": acc_a_id,
                "valid_until": yesterday,
                "lines": [{"product_id": prod_id, "quantity": "2"}],
            },
            headers={**_csrf(rep_a), "Idempotency-Key": str(uuid4())},
        )
        assert rep_quote.status_code == 201
        assert rep_quote.json()["owner_membership_id"] == mem_a["membership_id"]
        rep_q_id = rep_quote.json()["id"]
        rep_q_ver = rep_quote.json()["version"]

        # Rep A can send, CANNOT accept/reject/delete (403)
        sent = await rep_a.post(
            f"/api/v1/sales/quotations/{rep_q_id}/send",
            json={"expected_version": rep_q_ver},
            headers=_csrf(rep_a),
        )
        assert sent.status_code == 200
        assert (
            await rep_a.post(
                f"/api/v1/sales/quotations/{rep_q_id}/accept",
                json={"expected_version": sent.json()["version"]},
                headers={**_csrf(rep_a), "Idempotency-Key": str(uuid4())},
            )
        ).status_code == 403
        assert (
            await rep_a.post(
                f"/api/v1/sales/quotations/{rep_q_id}/reject",
                json={"expected_version": sent.json()["version"], "rejection_reason": "Lost"},
                headers=_csrf(rep_a),
            )
        ).status_code == 403

        # Rep B cannot view Rep A's quote (404), Read-Only CAN view it (200)
        assert (await rep_b.get(f"/api/v1/sales/quotations/{rep_q_id}")).status_code == 404
        assert (await ro_client.get(f"/api/v1/sales/quotations/{rep_q_id}")).status_code == 200
        assert (await rep_b.get("/api/v1/sales/quotations")).json()["meta"]["total"] == 0

        # Deal reassignment does NOT move existing quote owner (Amendment C)
        deal_rep = await rep_a.post(
            "/api/v1/crm/deals",
            json={"title": "Moveable Deal", "account_id": acc_a_id},
            headers=_csrf(rep_a),
        )
        deal_id = deal_rep.json()["id"]
        linked_q = await rep_a.post(
            "/api/v1/sales/quotations",
            json={
                "account_id": acc_a_id,
                "deal_id": deal_id,
                "lines": [{"product_id": prod_id, "quantity": "1"}],
            },
            headers={**_csrf(rep_a), "Idempotency-Key": str(uuid4())},
        )
        assert linked_q.status_code == 201
        linked_q_id = linked_q.json()["id"]
        assert linked_q.json()["owner_membership_id"] == mem_a["membership_id"]

        await admin_client.patch(
            f"/api/v1/crm/deals/{deal_id}",
            json={
                "expected_version": deal_rep.json()["version"],
                "owner_membership_id": mem_b["membership_id"],
            },
            headers=_csrf(admin_client),
        )
        still_owned_by_a = await admin_client.get(f"/api/v1/sales/quotations/{linked_q_id}")
        assert still_owned_by_a.json()["owner_membership_id"] == mem_a["membership_id"]
        # Rep A loses CRM visibility on deal -> parent gate hides linked_q cleanly (404)
        assert (await rep_a.get(f"/api/v1/sales/quotations/{linked_q_id}")).status_code == 404

        # Verify Celery Beat schedule & idempotent expiration with system actor (actor_user_id=None)
        assert "sales.expire_overdue_quotations_for_tenant" in celery_app.tasks
        assert "sales.dispatch_expire_overdue_quotations" in celery_app.tasks
        assert (
            celery_app.conf.beat_schedule["expire-overdue-sales-quotations-daily-utc"]["task"]
            == "sales.dispatch_expire_overdue_quotations"
        )

        first_run = await expire_all_overdue_quotations(factory)
        assert first_run == {
            "organizations_processed": 1,
            "organizations_failed": 0,
            "expired": 1,
        }
        second_run = await expire_all_overdue_quotations(factory)
        assert second_run == {
            "organizations_processed": 1,
            "organizations_failed": 0,
            "expired": 0,
        }

        expired_row = await admin_client.get(f"/api/v1/sales/quotations/{rep_q_id}")
        assert expired_row.json()["status"] == "expired"
        # Draft quote with null valid_until stays draft
        draft_row = await admin_client.get(f"/api/v1/sales/quotations/{linked_q_id}")
        assert draft_row.json()["status"] == "draft"

        async with factory() as db:
            exp_logs = (
                await db.execute(
                    select(AuditLog).where(
                        AuditLog.tenant_id == UUID(org_id),
                        AuditLog.action == "sales.quotation.expired",
                    )
                )
            ).scalars().all()
            assert len(exp_logs) == 1
            assert exp_logs[0].actor_user_id is None
            assert exp_logs[0].actor_membership_id is None
