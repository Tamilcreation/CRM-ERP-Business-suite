"""Live PostgreSQL 16 concurrency, sequence, RLS, and non-disclosure tests for Sales 2E."""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from app.core.database import get_session_factory, set_tenant_context
from app.modules.audit.models import AuditLog
from app.modules.rbac.models import Role
from app.modules.sales.quotations_service import expire_overdue_quotations_for_tenant
from httpx import AsyncClient
from sqlalchemy import select, text

from integration.test_crm_2c_live_rls import crm_2c_live_admin as crm_2c_live_admin
from integration.test_crm_2c_live_rls import crm_2c_live_client as crm_2c_live_client
from integration.test_crm_2c_live_rls import csrf

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LIVE_INFRA_TESTS") != "1",
    reason="RUN_LIVE_INFRA_TESTS != 1; skipping live 2E concurrency/RLS tests.",
)


async def _setup_live_rep(
    admin_client: AsyncClient,
    org_id: UUID,
    *,
    email: str,
    full_name: str,
) -> tuple[AsyncClient, str]:
    from app.core.email import clear_sent_invitation_emails, get_sent_invitation_emails

    factory = get_session_factory()
    async with factory() as db:
        await set_tenant_context(db, org_id)
        rep_role_id = (
            await db.execute(
                select(Role.id).where(Role.tenant_id == org_id, Role.slug == "sales_rep")
            )
        ).scalar_one()

    clear_sent_invitation_emails()
    inv = await admin_client.post(
        "/api/v1/invitations",
        json={"email": email, "role_id": str(rep_role_id)},
        headers=csrf(admin_client),
    )
    assert inv.status_code == 201, inv.text
    token = get_sent_invitation_emails()[0].invite_token

    rep_client = AsyncClient(
        transport=admin_client._transport,
        base_url="http://testserver",
    )
    reg = await rep_client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "Enterprise#Pass2026!", "full_name": full_name},
    )
    assert reg.status_code == 201, reg.text
    login = await rep_client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "Enterprise#Pass2026!"},
    )
    assert login.status_code == 200, login.text
    acc = await rep_client.post(
        "/api/v1/invitations/accept",
        json={"token": token},
        headers=csrf(rep_client),
    )
    assert acc.status_code == 200, acc.text
    sw = await rep_client.post(
        "/api/v1/auth/switch-organization",
        json={"organization_id": str(org_id)},
        headers=csrf(rep_client),
    )
    assert sw.status_code == 200, sw.text
    return rep_client, str(acc.json()["membership_id"])


async def test_live_2e_concurrent_sequences_deal_lines_and_lifecycle_transitions(
    crm_2c_live_admin: tuple[AsyncClient, UUID],
) -> None:
    """Verify real Postgres row locks across sequences, deal lines, and lifecycle transitions."""
    c1, tenant_id = crm_2c_live_admin
    c2 = AsyncClient(transport=c1._transport, base_url="http://testserver")
    c2.cookies.update(c1.cookies)

    try:
        async with c2:
            acc = await c1.post(
                "/api/v1/crm/accounts", json={"name": "Live Acct"}, headers=csrf(c1)
            )
            assert acc.status_code == 201
            acc_id = acc.json()["id"]

            prod = await c1.post(
                "/api/v1/sales/products",
                json={
                    "sku": f"LIVE-{uuid4().hex[:6]}",
                    "name": "Live Product",
                    "default_unit_price": "75.0000",
                    "currency": "USD",
                },
                headers=csrf(c1),
            )
            assert prod.status_code == 201
            prod_id = prod.json()["id"]

            # 1. Concurrent deal line add vs Kanban move-stage -> [201/200, 409], 0 deadlocks
            pipelines = (await c1.get("/api/v1/crm/pipelines")).json()
            qual_stage_id = next(
                s["id"] for s in pipelines[0]["stages"] if s["slug"] == "qualified"
            )
            deal = await c1.post(
                "/api/v1/crm/deals",
                json={"title": "Concurrent Deal", "account_id": acc_id, "currency": "USD"},
                headers=csrf(c1),
            )
            assert deal.status_code == 201
            deal_id = deal.json()["id"]
            deal_ver = deal.json()["version"]

            r_line, r_move = await asyncio.gather(
                c1.post(
                    f"/api/v1/crm/deals/{deal_id}/lines",
                    json={
                        "deal_expected_version": deal_ver,
                        "product_id": prod_id,
                        "quantity": "2",
                    },
                    headers=csrf(c1),
                ),
                c2.post(
                    f"/api/v1/crm/deals/{deal_id}/move-stage",
                    json={"target_stage_id": qual_stage_id, "expected_version": deal_ver},
                    headers=csrf(c2),
                ),
            )
            assert sorted([r_line.status_code, r_move.status_code]) in ([201, 409], [200, 409])

            # 2. Concurrent quotation creations allocate unique contiguous QT numbers without gaps
            created_quotes = await asyncio.gather(
                *[
                    c1.post(
                        "/api/v1/sales/quotations",
                        json={
                            "account_id": acc_id,
                            "lines": [{"product_id": prod_id, "quantity": "1"}],
                        },
                        headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
                    )
                    for _ in range(4)
                ]
            )
            assert all(resp.status_code == 201 for resp in created_quotes)
            nums = sorted(resp.json()["quote_number"] for resp in created_quotes)
            year = datetime.now(UTC).year
            assert nums == [f"QT-{year}-{i:06d}" for i in range(1, 5)]

            q0 = created_quotes[0].json()
            q0_id = q0["id"]
            q0_sent = await c1.post(
                f"/api/v1/sales/quotations/{q0_id}/send",
                json={"expected_version": q0["version"]},
                headers=csrf(c1),
            )
            assert q0_sent.status_code == 200
            sent_ver = q0_sent.json()["version"]

            # 3. Concurrent /accept -> [200, 409]
            acc1, acc2 = await asyncio.gather(
                c1.post(
                    f"/api/v1/sales/quotations/{q0_id}/accept",
                    json={"expected_version": sent_ver},
                    headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
                ),
                c2.post(
                    f"/api/v1/sales/quotations/{q0_id}/accept",
                    json={"expected_version": sent_ver},
                    headers={**csrf(c2), "Idempotency-Key": str(uuid4())},
                ),
            )
            assert sorted([acc1.status_code, acc2.status_code]) == [200, 409]
            accepted_body = acc1.json() if acc1.status_code == 200 else acc2.json()

            # 4. Concurrent /convert-to-order -> [201, 409]
            conv1, conv2 = await asyncio.gather(
                c1.post(
                    f"/api/v1/sales/quotations/{q0_id}/convert-to-order",
                    json={"expected_version": accepted_body["version"]},
                    headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
                ),
                c2.post(
                    f"/api/v1/sales/quotations/{q0_id}/convert-to-order",
                    json={"expected_version": accepted_body["version"]},
                    headers={**csrf(c2), "Idempotency-Key": str(uuid4())},
                ),
            )
            assert sorted([conv1.status_code, conv2.status_code]) == [201, 409]
            order_body = conv1.json() if conv1.status_code == 201 else conv2.json()
            order_id = order_body["id"]

            # Allow negative stock for 2E order confirm concurrency test without opening balance
            assert (
                await c1.patch(
                    "/api/v1/organizations/current/settings",
                    json={"allow_negative_stock": True},
                    headers=csrf(c1),
                )
            ).status_code == 200

            # 5. Concurrent /confirm -> [200, 409]
            cf1, cf2 = await asyncio.gather(
                c1.post(
                    f"/api/v1/sales/orders/{order_id}/confirm",
                    json={"expected_version": order_body["version"]},
                    headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
                ),
                c2.post(
                    f"/api/v1/sales/orders/{order_id}/confirm",
                    json={"expected_version": order_body["version"]},
                    headers={**csrf(c2), "Idempotency-Key": str(uuid4())},
                ),
            )
            assert sorted([cf1.status_code, cf2.status_code]) == [200, 409]
            confirmed_body = cf1.json() if cf1.status_code == 200 else cf2.json()

            # 6. Concurrent /handoff-invoice -> [200, 409]
            hf1, hf2 = await asyncio.gather(
                c1.post(
                    f"/api/v1/sales/orders/{order_id}/handoff-invoice",
                    json={"expected_version": confirmed_body["version"]},
                    headers={**csrf(c1), "Idempotency-Key": str(uuid4())},
                ),
                c2.post(
                    f"/api/v1/sales/orders/{order_id}/handoff-invoice",
                    json={"expected_version": confirmed_body["version"]},
                    headers={**csrf(c2), "Idempotency-Key": str(uuid4())},
                ),
            )
            assert sorted([hf1.status_code, hf2.status_code]) == [200, 409]

            # 7. Idempotency mismatch returns 422 on live Postgres
            mismatch_key = str(uuid4())
            first_idem = await c1.post(
                "/api/v1/sales/orders",
                json={"account_id": acc_id, "lines": [{"product_id": prod_id, "quantity": "1"}]},
                headers={**csrf(c1), "Idempotency-Key": mismatch_key},
            )
            assert first_idem.status_code == 201
            mismatch_resp = await c1.post(
                "/api/v1/sales/orders",
                json={"account_id": acc_id, "lines": [{"product_id": prod_id, "quantity": "2"}]},
                headers={**csrf(c1), "Idempotency-Key": mismatch_key},
            )
            assert mismatch_resp.status_code == 422
    finally:
        pass


async def test_live_2e_rep_nondisclosure_matrix_and_celery_expiry_as_app_runtime(
    crm_2c_live_admin: tuple[AsyncClient, UUID],
) -> None:
    """Verify full Rep A vs Rep B 404 matrix and live PostgreSQL Celery expiry as app_runtime."""
    admin_client, tenant_id = crm_2c_live_admin
    rep_a, _ = await _setup_live_rep(
        admin_client, tenant_id, email=f"live-repa-{uuid4().hex[:6]}@example.com", full_name="Rep A"
    )
    rep_b, _ = await _setup_live_rep(
        admin_client, tenant_id, email=f"live-repb-{uuid4().hex[:6]}@example.com", full_name="Rep B"
    )
    try:
        prod = await admin_client.post(
            "/api/v1/sales/products",
            json={
                "sku": f"MAT-{uuid4().hex[:6]}",
                "name": "Matrix Item",
                "default_unit_price": "60.0000",
                "currency": "USD",
            },
            headers=csrf(admin_client),
        )
        assert prod.status_code == 201
        prod_id = prod.json()["id"]

        acc_a = await rep_a.post(
            "/api/v1/crm/accounts", json={"name": "Rep A Private Co"}, headers=csrf(rep_a)
        )
        acc_a_id = acc_a.json()["id"]

        cust_book = await admin_client.post(
            "/api/v1/sales/price-books",
            json={
                "name": "Rep A Secret Book",
                "code": f"sec_{uuid4().hex[:6]}",
                "account_id": acc_a_id,
                "currency": "USD",
            },
            headers=csrf(admin_client),
        )
        assert cust_book.status_code == 201
        book_id = cust_book.json()["id"]

        deal_a = await rep_a.post(
            "/api/v1/crm/deals",
            json={"title": "Secret Deal", "account_id": acc_a_id, "currency": "USD"},
            headers=csrf(rep_a),
        )
        deal_a_id = deal_a.json()["id"]

        yesterday = str(datetime.now(UTC).date() - timedelta(days=1))
        quote_a = await rep_a.post(
            "/api/v1/sales/quotations",
            json={
                "account_id": acc_a_id,
                "deal_id": deal_a_id,
                "valid_until": yesterday,
                "lines": [{"product_id": prod_id, "quantity": "1"}],
            },
            headers={**csrf(rep_a), "Idempotency-Key": str(uuid4())},
        )
        assert quote_a.status_code == 201
        quote_a_id = quote_a.json()["id"]
        sent_a = await rep_a.post(
            f"/api/v1/sales/quotations/{quote_a_id}/send",
            json={"expected_version": quote_a.json()["version"]},
            headers=csrf(rep_a),
        )
        assert sent_a.status_code == 200

        order_a = await rep_a.post(
            "/api/v1/sales/orders",
            json={"account_id": acc_a_id, "lines": [{"product_id": prod_id, "quantity": "1"}]},
            headers={**csrf(rep_a), "Idempotency-Key": str(uuid4())},
        )
        assert order_a.status_code == 201
        order_a_id = order_a.json()["id"]

        # Full non-disclosure matrix for Rep B across every endpoint
        assert (await rep_b.get(f"/api/v1/sales/price-books/{book_id}")).status_code == 404
        assert (await rep_b.get("/api/v1/sales/price-books")).json()["meta"]["total"] == 0
        assert (
            await rep_b.get(
                "/api/v1/sales/pricing/resolve",
                params={"product_id": prod_id, "currency": "USD", "account_id": acc_a_id},
            )
        ).status_code == 404
        assert (await rep_b.get(f"/api/v1/crm/deals/{deal_a_id}/lines")).status_code == 404
        assert (await rep_b.get(f"/api/v1/sales/quotations/{quote_a_id}")).status_code == 404
        assert (await rep_b.get("/api/v1/sales/quotations")).json()["meta"]["total"] == 0
        assert (await rep_b.get(f"/api/v1/sales/orders/{order_a_id}")).status_code == 404
        assert (await rep_b.get("/api/v1/sales/orders")).json()["meta"]["total"] == 0

        # Run expire_overdue_quotations_for_tenant under app_runtime with FORCE RLS
        factory = get_session_factory()
        async with factory.begin() as db:
            assert await db.scalar(text("SELECT current_user")) == "app_runtime"
            first_exp = await expire_overdue_quotations_for_tenant(db, tenant_id=tenant_id)
            assert first_exp == 1
        async with factory.begin() as db:
            second_exp = await expire_overdue_quotations_for_tenant(db, tenant_id=tenant_id)
            assert second_exp == 0

        async with factory() as db:
            await set_tenant_context(db, tenant_id)
            exp_log = (
                await db.execute(
                    select(AuditLog).where(
                        AuditLog.tenant_id == tenant_id,
                        AuditLog.action == "sales.quotation.expired",
                        AuditLog.resource_id == quote_a_id,
                    )
                )
            ).scalar_one()
            assert exp_log.actor_user_id is None
            assert exp_log.actor_membership_id is None
    finally:
        await rep_a.aclose()
        await rep_b.aclose()
