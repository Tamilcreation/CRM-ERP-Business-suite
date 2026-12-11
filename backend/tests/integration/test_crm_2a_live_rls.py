"""Live PostgreSQL RLS, composite FK, concurrency, and backfill tests for Sub-Phase 2A."""

import asyncio
import os
import uuid
from contextlib import suppress

import pytest
from app.core.config import get_settings
from app.core.database import dispose_database_engine, get_session_factory, set_tenant_context
from app.core.email import clear_sent_invitation_emails, get_sent_invitation_emails
from app.core.redis import close_redis_client, get_redis_client
from app.main import create_app
from app.modules.crm.models import (
    CrmAccount,
    CrmAccountTag,
    CrmContact,
    CrmContactTag,
    CrmLead,
    CrmLeadSource,
    CrmLeadTag,
    CrmTag,
)
from app.modules.rbac.service import backfill_organization_rbac_2a
from httpx import ASGITransport, AsyncClient
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

STRONG_PASSWORD = "Enterprise#Pass2026!"

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_LIVE_INFRA_TESTS") != "1",
        reason="RUN_LIVE_INFRA_TESTS != 1; skipping live 2A PostgreSQL/RLS tests.",
    ),
]


def _csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies.get("bs_csrf_token", "")}


async def test_crm_2a_live_rls_composite_fks_soft_delete_and_backfill() -> None:
    """Verify FORCE RLS, composite FKs on all 2A tables, soft-delete reuse, and backfill."""
    await dispose_database_engine()
    await close_redis_client()
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    suffix = uuid.uuid4().hex[:8]
    email = f"crm2a-rls-{suffix}@example.com"

    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            await client.post(
                "/api/v1/auth/register",
                json={"email": email, "password": STRONG_PASSWORD, "full_name": "CRM2A Owner"},
            )
            await client.post(
                "/api/v1/auth/login", json={"email": email, "password": STRONG_PASSWORD}
            )

            org_a = await client.post(
                "/api/v1/organizations",
                json={"name": "CRM2A Org A", "slug": f"crm2a-a-{suffix}"},
                headers=_csrf(client),
            )
            assert org_a.status_code == 201
            org_a_id = uuid.UUID(org_a.json()["id"])
            src_a_id = uuid.UUID((await client.get("/api/v1/crm/lead-sources")).json()[0]["id"])
            lead_a = await client.post(
                "/api/v1/crm/leads",
                json={"first_name": "A", "last_name": "Lead", "email": f"a-{suffix}@ex.com"},
                headers=_csrf(client),
            )
            assert lead_a.status_code == 201
            lead_a_id = uuid.UUID(lead_a.json()["id"])

            acct_a = await client.post(
                "/api/v1/crm/accounts",
                json={"name": f"Acct A {suffix}"},
                headers=_csrf(client),
            )
            assert acct_a.status_code == 201
            acct_a_id = uuid.UUID(acct_a.json()["id"])

            tag_a = await client.post(
                "/api/v1/crm/tags",
                json={"name": f"TagA-{suffix}"},
                headers=_csrf(client),
            )
            assert tag_a.status_code == 201
            tag_a_id = uuid.UUID(tag_a.json()["id"])

            org_b = await client.post(
                "/api/v1/organizations",
                json={"name": "CRM2A Org B", "slug": f"crm2a-b-{suffix}"},
                headers=_csrf(client),
            )
            assert org_b.status_code == 201
            org_b_id = uuid.UUID(org_b.json()["id"])

            # Fail-closed & cross-tenant isolation via API
            assert (await client.get("/api/v1/crm/leads")).json()["meta"]["total"] == 0
            assert (await client.get(f"/api/v1/crm/leads/{lead_a_id}")).status_code == 404

            # Soft-delete partial uniqueness on accounts.name and lead_sources.code in Org B
            src_b = await client.post(
                "/api/v1/crm/lead-sources",
                json={"name": "CustomSrc", "code": f"custom-{suffix}"},
                headers=_csrf(client),
            )
            assert src_b.status_code == 201
            src_b_id = src_b.json()["id"]
            assert (
                await client.delete(f"/api/v1/crm/lead-sources/{src_b_id}", headers=_csrf(client))
            ).status_code == 204
            src_b_reused = await client.post(
                "/api/v1/crm/lead-sources",
                json={"name": "CustomSrc Reused", "code": f"custom-{suffix}"},
                headers=_csrf(client),
            )
            assert src_b_reused.status_code == 201

            # Create account + contact + tag in Org B for composite FK & soft-delete tests
            acct_b = await client.post(
                "/api/v1/crm/accounts",
                json={"name": f"Acct B {suffix}"},
                headers=_csrf(client),
            )
            acct_b_id = uuid.UUID(acct_b.json()["id"])
            lead_b = await client.post(
                "/api/v1/crm/leads",
                json={"first_name": "B", "last_name": "Lead"},
                headers=_csrf(client),
            )
            lead_b_id = uuid.UUID(lead_b.json()["id"])
            contact_b = await client.post(
                "/api/v1/crm/contacts",
                json={
                    "first_name": "B",
                    "last_name": "Contact",
                    "email": f"cb-{suffix}@ex.com",
                    "account_id": str(acct_b_id),
                },
                headers=_csrf(client),
            )
            assert contact_b.status_code == 201
            contact_b_id = uuid.UUID(contact_b.json()["id"])

        session_factory = get_session_factory()
        async with session_factory() as db:
            async with db.begin():
                # 1. Fail closed without tenant context
                for model_cls in (
                    CrmLeadSource,
                    CrmAccount,
                    CrmContact,
                    CrmLead,
                    CrmTag,
                    CrmLeadTag,
                    CrmAccountTag,
                    CrmContactTag,
                ):
                    cnt = (
                        await db.execute(select(func.count()).select_from(model_cls))
                    ).scalar_one()
                    assert cnt == 0

                # 2. Composite FK violations in Org B referencing Org A entities
                await set_tenant_context(db, org_b_id)
                membership_a_id = None
                # Grab membership in Org A via Org A context first
                await set_tenant_context(db, org_a_id)
                membership_a_id = (
                    await db.execute(
                        text("SELECT id FROM organization_memberships WHERE tenant_id = :tid"),
                        {"tid": str(org_a_id)},
                    )
                ).scalar_one()

                await set_tenant_context(db, org_b_id)
                fk_cases = [
                    (
                        "INSERT INTO crm_leads (id, tenant_id, source_id, first_name, last_name) "
                        "VALUES (:id, :tid, :bad_id, 'X', 'Y')",
                        str(src_a_id),
                    ),
                    (
                        "INSERT INTO crm_leads "
                        "(id, tenant_id, owner_membership_id, first_name, last_name) "
                        "VALUES (:id, :tid, :bad_id, 'X', 'Y')",
                        str(membership_a_id),
                    ),
                    (
                        "INSERT INTO crm_accounts (id, tenant_id, owner_membership_id, name) "
                        "VALUES (:id, :tid, :bad_id, 'Bad Acct')",
                        str(membership_a_id),
                    ),
                    (
                        "INSERT INTO crm_contacts "
                        "(id, tenant_id, account_id, first_name, last_name) "
                        "VALUES (:id, :tid, :bad_id, 'X', 'Y')",
                        str(acct_a_id),
                    ),
                    (
                        "INSERT INTO crm_lead_tags (id, tenant_id, lead_id, tag_id) "
                        "VALUES (:id, :tid, :good_id, :bad_id)",
                        str(tag_a_id),
                    ),
                    (
                        "INSERT INTO crm_account_tags (id, tenant_id, account_id, tag_id) "
                        "VALUES (:id, :tid, :good_acct, :bad_id)",
                        str(tag_a_id),
                    ),
                    (
                        "INSERT INTO crm_contact_tags (id, tenant_id, contact_id, tag_id) "
                        "VALUES (:id, :tid, :good_contact, :bad_id)",
                        str(tag_a_id),
                    ),
                ]
                for sql, bad_id in fk_cases:
                    with pytest.raises(IntegrityError) as fk_exc:
                        async with db.begin_nested():
                            await db.execute(
                                text(sql),
                                {
                                    "id": str(uuid.uuid4()),
                                    "tid": str(org_b_id),
                                    "bad_id": bad_id,
                                    "good_id": str(lead_b_id),
                                    "good_acct": str(acct_b_id),
                                    "good_contact": str(contact_b_id),
                                },
                            )
                    assert isinstance(fk_exc.value.orig, ForeignKeyViolation)

                # Active duplicate contact email fails with UniqueViolation
                with pytest.raises(IntegrityError) as dup_contact:
                    async with db.begin_nested():
                        await db.execute(
                            text(
                                "INSERT INTO crm_contacts "
                                "(id, tenant_id, first_name, last_name, email) "
                                "VALUES (:id, :tid, 'Dup', 'C', :em)"
                            ),
                            {
                                "id": str(uuid.uuid4()),
                                "tid": str(org_b_id),
                                "em": f"cb-{suffix}@ex.com",
                            },
                        )
                assert isinstance(dup_contact.value.orig, UniqueViolation)

                # Idempotent backfill runs cleanly on live PostgreSQL as app_runtime
                bf = await backfill_organization_rbac_2a(db, tenant_id=org_b_id)
                assert bf == {"roles_created": 0, "grants_added": 0}
    finally:
        await close_redis_client()
        await dispose_database_engine()


async def test_crm_2a_live_concurrency_double_convert_and_claim() -> None:
    """Verify concurrent double conversion and concurrent lead claim under PostgreSQL 16."""
    await dispose_database_engine()
    await close_redis_client()
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    suffix = uuid.uuid4().hex[:8]
    mgr_email = f"conc-mgr-{suffix}@example.com"
    rep1_email = f"conc-rep1-{suffix}@example.com"
    rep2_email = f"conc-rep2-{suffix}@example.com"

    try:
        async with (
            AsyncClient(transport=transport, base_url="http://testserver") as c_mgr,
            AsyncClient(transport=transport, base_url="http://testserver") as c_r1,
            AsyncClient(transport=transport, base_url="http://testserver") as c_r2,
        ):
            await c_mgr.post(
                "/api/v1/auth/register",
                json={"email": mgr_email, "password": STRONG_PASSWORD, "full_name": "Conc Mgr"},
            )
            await c_mgr.post(
                "/api/v1/auth/login",
                json={"email": mgr_email, "password": STRONG_PASSWORD},
            )
            org = await c_mgr.post(
                "/api/v1/organizations",
                json={"name": "Conc CRM", "slug": f"conc-crm-{suffix}"},
                headers=_csrf(c_mgr),
            )
            assert org.status_code == 201
            roles = (await c_mgr.get("/api/v1/roles")).json()["items"]
            rep_role_id = next(r["id"] for r in roles if r["slug"] == "sales_rep")

            clear_sent_invitation_emails()
            for r_email in (rep1_email, rep2_email):
                await c_mgr.post(
                    "/api/v1/invitations",
                    json={"email": r_email, "role_id": rep_role_id},
                    headers=_csrf(c_mgr),
                )
            tok1, tok2 = [e.invite_token for e in get_sent_invitation_emails()]

            for cl, r_email, tok in ((c_r1, rep1_email, tok1), (c_r2, rep2_email, tok2)):
                await cl.post(
                    "/api/v1/auth/register",
                    json={"email": r_email, "password": STRONG_PASSWORD, "full_name": "Rep"},
                )
                await cl.post(
                    "/api/v1/auth/login",
                    json={"email": r_email, "password": STRONG_PASSWORD},
                )
                acc = await cl.post(
                    "/api/v1/invitations/accept", json={"token": tok}, headers=_csrf(cl)
                )
                assert acc.status_code == 200
                sw = await cl.post(
                    "/api/v1/auth/switch-organization",
                    json={"organization_id": org.json()["id"]},
                    headers=_csrf(cl),
                )
                assert sw.status_code == 200

            # Two reps concurrently claim the same unassigned lead -> exactly [200, 409]
            claim_lead_resp = await c_mgr.post(
                "/api/v1/crm/leads",
                json={"first_name": "Race", "last_name": "Claim"},
                headers=_csrf(c_mgr),
            )
            claim_lead_id = claim_lead_resp.json()["id"]
            cl1, cl2 = await asyncio.gather(
                c_r1.post(f"/api/v1/crm/leads/{claim_lead_id}/claim", headers=_csrf(c_r1)),
                c_r2.post(f"/api/v1/crm/leads/{claim_lead_id}/claim", headers=_csrf(c_r2)),
            )
            assert sorted([cl1.status_code, cl2.status_code]) == [200, 409]

            # Concurrent double conversion with DIFFERENT Idempotency-Keys -> [200, 409]
            conv_lead1 = await c_mgr.post(
                "/api/v1/crm/leads",
                json={
                    "first_name": "Conv",
                    "last_name": "One",
                    "email": f"conv1-{suffix}@ex.com",
                    "company_name": f"ConvOne Co {suffix}",
                },
                headers=_csrf(c_mgr),
            )
            conv_lead1_id = conv_lead1.json()["id"]
            async with AsyncClient(transport=transport, base_url="http://testserver") as c_mgr_2:
                c_mgr_2.cookies.update(c_mgr.cookies)
                r_diff_1, r_diff_2 = await asyncio.gather(
                    c_mgr.post(
                        f"/api/v1/crm/leads/{conv_lead1_id}/convert",
                        json={},
                        headers={**_csrf(c_mgr), "Idempotency-Key": f"diff-1-{suffix}"},
                    ),
                    c_mgr_2.post(
                        f"/api/v1/crm/leads/{conv_lead1_id}/convert",
                        json={},
                        headers={**_csrf(c_mgr_2), "Idempotency-Key": f"diff-2-{suffix}"},
                    ),
                )
            assert sorted([r_diff_1.status_code, r_diff_2.status_code]) == [200, 409]

            # Concurrent double conversion with SAME Idempotency-Key -> one 200, replay returns 200
            conv_lead2 = await c_mgr.post(
                "/api/v1/crm/leads",
                json={
                    "first_name": "Conv",
                    "last_name": "Two",
                    "email": f"conv2-{suffix}@ex.com",
                    "company_name": f"ConvTwo Co {suffix}",
                },
                headers=_csrf(c_mgr),
            )
            conv_lead2_id = conv_lead2.json()["id"]
            same_key = f"same-{suffix}"
            async with AsyncClient(transport=transport, base_url="http://testserver") as c_mgr_3:
                c_mgr_3.cookies.update(c_mgr.cookies)
                r_same_1, r_same_2 = await asyncio.gather(
                    c_mgr.post(
                        f"/api/v1/crm/leads/{conv_lead2_id}/convert",
                        json={},
                        headers={**_csrf(c_mgr), "Idempotency-Key": same_key},
                    ),
                    c_mgr_3.post(
                        f"/api/v1/crm/leads/{conv_lead2_id}/convert",
                        json={},
                        headers={**_csrf(c_mgr_3), "Idempotency-Key": same_key},
                    ),
                )
            assert 200 in (r_same_1.status_code, r_same_2.status_code)
            assert all(code in (200, 409) for code in (r_same_1.status_code, r_same_2.status_code))
            replay_after = await c_mgr.post(
                f"/api/v1/crm/leads/{conv_lead2_id}/convert",
                json={},
                headers={**_csrf(c_mgr), "Idempotency-Key": same_key},
            )
            assert replay_after.status_code == 200
    finally:
        with suppress(Exception):
            redis_client = get_redis_client()
            keys = await redis_client.keys("ratelimit:*")
            if keys:
                await redis_client.delete(*keys)
        await close_redis_client()
        await dispose_database_engine()


async def test_crm_2a_live_sales_rep_visibility_matrix() -> None:
    """Verify full Sales Rep visibility matrix across all CRM read paths on live PostgreSQL."""
    await dispose_database_engine()
    await close_redis_client()
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    suffix = uuid.uuid4().hex[:8]
    mgr_email = f"vis-mgr-{suffix}@example.com"
    rep_a_email = f"vis-repa-{suffix}@example.com"
    rep_b_email = f"vis-repb-{suffix}@example.com"

    try:
        async with (
            AsyncClient(transport=transport, base_url="http://testserver") as c_mgr,
            AsyncClient(transport=transport, base_url="http://testserver") as c_a,
            AsyncClient(transport=transport, base_url="http://testserver") as c_b,
        ):
            await c_mgr.post(
                "/api/v1/auth/register",
                json={"email": mgr_email, "password": STRONG_PASSWORD, "full_name": "Vis Mgr"},
            )
            await c_mgr.post(
                "/api/v1/auth/login",
                json={"email": mgr_email, "password": STRONG_PASSWORD},
            )
            org = await c_mgr.post(
                "/api/v1/organizations",
                json={"name": "Vis Live Org", "slug": f"vis-live-{suffix}"},
                headers=_csrf(c_mgr),
            )
            assert org.status_code == 201
            org_id = org.json()["id"]

            roles = (await c_mgr.get("/api/v1/roles")).json()["items"]
            rep_role_id = next(r["id"] for r in roles if r["slug"] == "sales_rep")

            clear_sent_invitation_emails()
            for r_email in (rep_a_email, rep_b_email):
                inv = await c_mgr.post(
                    "/api/v1/invitations",
                    json={"email": r_email, "role_id": rep_role_id},
                    headers=_csrf(c_mgr),
                )
                assert inv.status_code == 201
            tok_a, tok_b = [e.invite_token for e in get_sent_invitation_emails()]

            for cl, r_email, tok in ((c_a, rep_a_email, tok_a), (c_b, rep_b_email, tok_b)):
                await cl.post(
                    "/api/v1/auth/register",
                    json={"email": r_email, "password": STRONG_PASSWORD, "full_name": "Rep"},
                )
                await cl.post(
                    "/api/v1/auth/login",
                    json={"email": r_email, "password": STRONG_PASSWORD},
                )
                acc = await cl.post(
                    "/api/v1/invitations/accept", json={"token": tok}, headers=_csrf(cl)
                )
                assert acc.status_code == 200
                sw = await cl.post(
                    "/api/v1/auth/switch-organization",
                    json={"organization_id": org_id},
                    headers=_csrf(cl),
                )
                assert sw.status_code == 200

            tag_resp = await c_mgr.post(
                "/api/v1/crm/tags",
                json={"name": f"LiveVis-{suffix}", "color": "blue"},
                headers=_csrf(c_mgr),
            )
            assert tag_resp.status_code == 201
            tag_id = tag_resp.json()["id"]

            # Rep A creates own lead, account, and contact
            lead_a_email = f"repa-lead-{suffix}@example.com"
            lead_a_company = f"RepA Co {suffix}"
            lead_a = await c_a.post(
                "/api/v1/crm/leads",
                json={
                    "first_name": "RepA",
                    "last_name": "Lead",
                    "email": lead_a_email,
                    "phone": "+1-555-777-8888",
                    "company_name": lead_a_company,
                },
                headers=_csrf(c_a),
            )
            assert lead_a.status_code == 201
            lead_a_id = lead_a.json()["id"]

            acct_a = await c_a.post(
                "/api/v1/crm/accounts",
                json={"name": lead_a_company},
                headers=_csrf(c_a),
            )
            assert acct_a.status_code == 201
            acct_a_id = acct_a.json()["id"]

            contact_a = await c_a.post(
                "/api/v1/crm/contacts",
                json={
                    "first_name": "RepA",
                    "last_name": "Contact",
                    "email": f"repa-con-{suffix}@example.com",
                    "account_id": acct_a_id,
                },
                headers=_csrf(c_a),
            )
            assert contact_a.status_code == 201
            contact_a_id = contact_a.json()["id"]

            # Manager attaches tag to Rep A's lead
            assert (
                await c_mgr.post(
                    "/api/v1/crm/tags/attach",
                    json={"entity_type": "lead", "entity_id": lead_a_id, "tag_id": tag_id},
                    headers=_csrf(c_mgr),
                )
            ).status_code == 204

            # Rep B cannot reach Rep A's records on ANY read path under live PostgreSQL
            assert (await c_b.get(f"/api/v1/crm/leads/{lead_a_id}")).status_code == 404
            assert (await c_b.get("/api/v1/crm/leads")).json()["meta"]["total"] == 0
            assert (await c_b.get(f"/api/v1/crm/leads?q={lead_a_email}")).json()["meta"][
                "total"
            ] == 0
            assert (await c_b.get(f"/api/v1/crm/leads?tag_id={tag_id}")).json()["meta"][
                "total"
            ] == 0
            assert (
                await c_b.get(f"/api/v1/crm/tags/entity?entity_type=lead&entity_id={lead_a_id}")
            ).status_code == 404
            assert (
                await c_b.get(
                    f"/api/v1/crm/leads/duplicates?email={lead_a_email}&phone=15557778888&company_name={lead_a_company}"
                )
            ).json() == []
            assert (await c_b.get(f"/api/v1/crm/accounts/{acct_a_id}")).status_code == 404
            assert (await c_b.get("/api/v1/crm/accounts")).json()["meta"]["total"] == 0
            assert (await c_b.get(f"/api/v1/crm/contacts/{contact_a_id}")).status_code == 404
            assert (await c_b.get("/api/v1/crm/contacts")).json()["meta"]["total"] == 0
            assert (await c_b.get("/api/v1/crm/leads/export")).status_code == 403

            # Manager creates one unassigned lead; Rep B creates an owned lead
            unassigned_live = await c_mgr.post(
                "/api/v1/crm/leads",
                json={
                    "first_name": "LiveOpen",
                    "last_name": "Pool",
                    "email": f"live-open-{suffix}@example.com",
                },
                headers=_csrf(c_mgr),
            )
            assert unassigned_live.status_code == 201
            unassigned_live_id = unassigned_live.json()["id"]

            rep_b_lead = await c_b.post(
                "/api/v1/crm/leads",
                json={"first_name": "RepB", "last_name": "Owned"},
                headers=_csrf(c_b),
            )
            assert rep_b_lead.status_code == 201
            rep_b_mid = rep_b_lead.json()["owner_membership_id"]

            # Rep B querying unassigned=true sees only the unassigned lead
            rep_b_unassigned = await c_b.get("/api/v1/crm/leads?unassigned=true")
            assert rep_b_unassigned.status_code == 200
            assert rep_b_unassigned.json()["meta"]["total"] == 1
            assert rep_b_unassigned.json()["items"][0]["id"] == unassigned_live_id

            # Rep B cannot combine unassigned=true with owner_membership_id
            rep_b_conflict = await c_b.get(
                f"/api/v1/crm/leads?unassigned=true&owner_membership_id={rep_b_mid}"
            )
            assert rep_b_conflict.status_code == 400

            # Rep A still reaches their own lead/account/contact across all paths
            assert (await c_a.get(f"/api/v1/crm/leads/{lead_a_id}")).status_code == 200
            assert (await c_a.get(f"/api/v1/crm/leads?tag_id={tag_id}")).json()["meta"][
                "total"
            ] == 1
            assert len(
                (
                    await c_a.get(
                        f"/api/v1/crm/tags/entity?entity_type=lead&entity_id={lead_a_id}"
                    )
                ).json()
            ) == 1
            assert (await c_a.get(f"/api/v1/crm/accounts/{acct_a_id}")).status_code == 200
            assert (await c_a.get(f"/api/v1/crm/contacts/{contact_a_id}")).status_code == 200
    finally:
        with suppress(Exception):
            redis_client = get_redis_client()
            keys = await redis_client.keys("ratelimit:*")
            if keys:
                await redis_client.delete(*keys)
        await close_redis_client()
        await dispose_database_engine()
