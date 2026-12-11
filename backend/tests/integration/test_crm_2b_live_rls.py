"""Live PostgreSQL RLS, composite FK, concurrency, and non-disclosure tests for Sub-Phase 2B."""

import asyncio
import os
import uuid

import pytest
from app.core.config import get_settings
from app.core.database import dispose_database_engine, get_session_factory, set_tenant_context
from app.core.email import clear_sent_invitation_emails, get_sent_invitation_emails
from app.core.redis import close_redis_client
from app.main import create_app
from app.modules.crm.models import CrmDeal, CrmDealTag, CrmPipeline, CrmPipelineStage
from app.modules.rbac.service import backfill_organization_rbac_2b
from httpx import ASGITransport, AsyncClient
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

STRONG_PASSWORD = "Enterprise#Pass2026!"

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_LIVE_INFRA_TESTS") != "1",
        reason="RUN_LIVE_INFRA_TESTS != 1; skipping live 2B PostgreSQL/RLS tests.",
    ),
]


def _csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies.get("bs_csrf_token", "")}


async def test_crm_2b_live_rls_composite_fks_and_soft_delete() -> None:
    """Verify FORCE RLS, composite FKs on all 2B tables, and partial soft-delete uniqueness."""
    await dispose_database_engine()
    await close_redis_client()
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    suffix = uuid.uuid4().hex[:8]
    email = f"crm2b-rls-{suffix}@example.com"

    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            await client.post(
                "/api/v1/auth/register",
                json={"email": email, "password": STRONG_PASSWORD, "full_name": "CRM2B Owner"},
            )
            await client.post(
                "/api/v1/auth/login", json={"email": email, "password": STRONG_PASSWORD}
            )

            org_a = await client.post(
                "/api/v1/organizations",
                json={"name": "CRM2B Org A", "slug": f"crm2b-a-{suffix}"},
                headers=_csrf(client),
            )
            assert org_a.status_code == 201
            org_a_id = uuid.UUID(org_a.json()["id"])

            pipes_a = (await client.get("/api/v1/crm/pipelines")).json()
            pipe_a_id = uuid.UUID(pipes_a[0]["id"])
            stage_a_id = uuid.UUID(pipes_a[0]["stages"][0]["id"])
            acct_a = (
                await client.post(
                    "/api/v1/crm/accounts",
                    json={"name": f"2B Acct A {suffix}"},
                    headers=_csrf(client),
                )
            ).json()
            con_a = (
                await client.post(
                    "/api/v1/crm/contacts",
                    json={
                        "first_name": "A",
                        "last_name": "Contact",
                        "email": f"con-a-{suffix}@example.com",
                        "account_id": acct_a["id"],
                    },
                    headers=_csrf(client),
                )
            ).json()
            deal_a = (
                await client.post(
                    "/api/v1/crm/deals",
                    json={
                        "title": f"Deal A {suffix}",
                        "account_id": acct_a["id"],
                        "primary_contact_id": con_a["id"],
                    },
                    headers=_csrf(client),
                )
            ).json()
            tag_a = (
                await client.post(
                    "/api/v1/crm/tags",
                    json={"name": f"Tag2BA-{suffix}"},
                    headers=_csrf(client),
                )
            ).json()

            # Create Org B cleanly
            org_b = await client.post(
                "/api/v1/organizations",
                json={"name": "CRM2B Org B", "slug": f"crm2b-b-{suffix}"},
                headers=_csrf(client),
            )
            assert org_b.status_code == 201
            org_b_id = uuid.UUID(org_b.json()["id"])

            # Fail closed / cross-tenant isolation via API
            assert (await client.get(f"/api/v1/crm/deals/{deal_a['id']}")).status_code == 404
            assert (await client.get(f"/api/v1/crm/pipelines/{pipe_a_id}")).status_code == 404

            pipes_b = (await client.get("/api/v1/crm/pipelines")).json()
            pipe_b_id = uuid.UUID(pipes_b[0]["id"])
            stage_b_id = uuid.UUID(pipes_b[0]["stages"][0]["id"])

            # Secondary pipeline in Org B to test wrong-pipeline stage FK on crm_deals
            sec_b = (
                await client.post(
                    "/api/v1/crm/pipelines",
                    json={
                        "name": f"Sec Pipe {suffix}",
                        "stages": [
                            {
                                "name": "Sec Open",
                                "slug": "sec_open",
                                "position": 0,
                                "probability_pct": 10,
                            }
                        ],
                    },
                    headers=_csrf(client),
                )
            ).json()
            sec_b_stage_id = uuid.UUID(sec_b["stages"][0]["id"])

            # Soft-delete reuse on pipeline name
            assert (
                await client.delete(f"/api/v1/crm/pipelines/{sec_b['id']}", headers=_csrf(client))
            ).status_code == 204
            reused = await client.post(
                "/api/v1/crm/pipelines",
                json={"name": f"Sec Pipe {suffix}"},
                headers=_csrf(client),
            )
            assert reused.status_code == 201

            lead_b = (
                await client.post(
                    "/api/v1/crm/leads",
                    json={"first_name": "B", "last_name": "Lead"},
                    headers=_csrf(client),
                )
            ).json()
            deal_b = (
                await client.post(
                    "/api/v1/crm/deals",
                    json={"title": f"Deal B {suffix}"},
                    headers=_csrf(client),
                )
            ).json()

        session_factory = get_session_factory()
        async with session_factory() as db:
            async with db.begin():
                # 1. Fail closed without tenant context under FORCE RLS as app_runtime
                for model_cls in (CrmPipeline, CrmPipelineStage, CrmDeal, CrmDealTag):
                    cnt = (
                        await db.execute(select(func.count()).select_from(model_cls))
                    ).scalar_one()
                    assert cnt == 0

                await set_tenant_context(db, org_a_id)
                membership_a_id = (
                    await db.execute(
                        text("SELECT id FROM organization_memberships WHERE tenant_id = :tid"),
                        {"tid": str(org_a_id)},
                    )
                ).scalar_one()

                # 2. Cross-tenant composite FK checks inside Org B
                await set_tenant_context(db, org_b_id)
                fk_sqls = [
                    (
                        "INSERT INTO crm_pipeline_stages "
                        "(id, tenant_id, pipeline_id, name, slug, position) "
                        "VALUES (:id, :tid, :pipe_a, 'Bad', 'bad', 99)",
                    ),
                    (
                        "INSERT INTO crm_deals "
                        "(id, tenant_id, pipeline_id, stage_id, title) "
                        "VALUES (:id, :tid, :pipe_a, :stage_a, 'Cross Pipe Deal')",
                    ),
                    (
                        # Wrong-pipeline stage rejected by composite (tenant, pipe, stage) FK
                        "INSERT INTO crm_deals "
                        "(id, tenant_id, pipeline_id, stage_id, title) "
                        "VALUES (:id, :tid, :pipe_b, :sec_b_stage, 'Wrong Stage Pipe')",
                    ),
                    (
                        "INSERT INTO crm_deals "
                        "(id, tenant_id, pipeline_id, stage_id, account_id, title) "
                        "VALUES (:id, :tid, :pipe_b, :stage_b, :acct_a, 'Cross Acct')",
                    ),
                    (
                        "INSERT INTO crm_deals "
                        "(id, tenant_id, pipeline_id, stage_id, primary_contact_id, title) "
                        "VALUES (:id, :tid, :pipe_b, :stage_b, :con_a, 'Cross Contact')",
                    ),
                    (
                        "INSERT INTO crm_deals "
                        "(id, tenant_id, pipeline_id, stage_id, owner_membership_id, title) "
                        "VALUES (:id, :tid, :pipe_b, :stage_b, :mem_a, 'Cross Owner')",
                    ),
                    (
                        "INSERT INTO crm_deal_tags (id, tenant_id, deal_id, tag_id) "
                        "VALUES (:id, :tid, :deal_b, :tag_a)",
                    ),
                    (
                        "INSERT INTO crm_deal_tags (id, tenant_id, deal_id, tag_id) "
                        "VALUES (:id, :tid, :deal_a, :tag_a)",
                    ),
                    (
                        "UPDATE crm_leads SET converted_deal_id = :deal_a "
                        "WHERE tenant_id = :tid AND id = :lead_b",
                    ),
                ]
                params = {
                    "tid": str(org_b_id),
                    "pipe_a": str(pipe_a_id),
                    "stage_a": str(stage_a_id),
                    "pipe_b": str(pipe_b_id),
                    "stage_b": str(stage_b_id),
                    "sec_b_stage": str(sec_b_stage_id),
                    "acct_a": acct_a["id"],
                    "con_a": con_a["id"],
                    "mem_a": str(membership_a_id),
                    "deal_a": deal_a["id"],
                    "deal_b": deal_b["id"],
                    "tag_a": tag_a["id"],
                    "lead_b": lead_b["id"],
                }
                for (sql,) in fk_sqls:
                    with pytest.raises(IntegrityError) as fk_exc:
                        async with db.begin_nested():
                            await db.execute(text(sql), {"id": str(uuid.uuid4()), **params})
                    assert isinstance(fk_exc.value.orig, ForeignKeyViolation)

                # Partial unique index prevents duplicate default pipeline in Org B
                with pytest.raises(IntegrityError) as dup_default:
                    async with db.begin_nested():
                        await db.execute(
                            text(
                                "INSERT INTO crm_pipelines (id, tenant_id, name, is_default) "
                                "VALUES (:id, :tid, 'Second Default', true)"
                            ),
                            {"id": str(uuid.uuid4()), "tid": str(org_b_id)},
                        )
                assert isinstance(dup_default.value.orig, UniqueViolation)

                bf = await backfill_organization_rbac_2b(db, tenant_id=org_b_id)
                assert bf == {"roles_created": 0, "grants_added": 0}
    finally:
        await close_redis_client()
        await dispose_database_engine()


async def test_crm_2b_live_concurrency_double_move_and_convert_with_deal() -> None:
    """Verify live concurrent double move-stage (expected_version) and conversion-with-deal."""
    await dispose_database_engine()
    await close_redis_client()
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    suffix = uuid.uuid4().hex[:8]
    mgr_email = f"conc2b-mgr-{suffix}@example.com"

    try:
        async with (
            AsyncClient(transport=transport, base_url="http://testserver") as c1,
            AsyncClient(transport=transport, base_url="http://testserver") as c2,
        ):
            await c1.post(
                "/api/v1/auth/register",
                json={"email": mgr_email, "password": STRONG_PASSWORD, "full_name": "Conc2B"},
            )
            await c1.post(
                "/api/v1/auth/login", json={"email": mgr_email, "password": STRONG_PASSWORD}
            )
            org = await c1.post(
                "/api/v1/organizations",
                json={"name": "Conc2B Org", "slug": f"conc2b-{suffix}"},
                headers=_csrf(c1),
            )
            assert org.status_code == 201
            c2.cookies.update(c1.cookies)

            pipes = (await c1.get("/api/v1/crm/pipelines")).json()
            qual_id = next(s["id"] for s in pipes[0]["stages"] if s["slug"] == "qualified")
            prop_id = next(s["id"] for s in pipes[0]["stages"] if s["slug"] == "proposal")

            # 1. Concurrent move-stage with same expected_version -> [200, 409]
            deal = (
                await c1.post(
                    "/api/v1/crm/deals",
                    json={"title": f"Race Deal {suffix}", "amount": "5000.00"},
                    headers=_csrf(c1),
                )
            ).json()
            m1, m2 = await asyncio.gather(
                c1.post(
                    f"/api/v1/crm/deals/{deal['id']}/move-stage",
                    json={"target_stage_id": qual_id, "expected_version": 1},
                    headers=_csrf(c1),
                ),
                c2.post(
                    f"/api/v1/crm/deals/{deal['id']}/move-stage",
                    json={"target_stage_id": prop_id, "expected_version": 1},
                    headers=_csrf(c2),
                ),
            )
            assert sorted([m1.status_code, m2.status_code]) == [200, 409]
            latest = (await c1.get(f"/api/v1/crm/deals/{deal['id']}")).json()
            assert latest["version"] == 2

            # 2. Concurrent double convert (create_deal=true) with DIFFERENT keys -> [200, 409]
            lead1 = (
                await c1.post(
                    "/api/v1/crm/leads",
                    json={
                        "first_name": "Race",
                        "last_name": "ConvDeal",
                        "email": f"rcd-{suffix}@example.com",
                        "company_name": f"RaceConv Co {suffix}",
                    },
                    headers=_csrf(c1),
                )
            ).json()
            r1, r2 = await asyncio.gather(
                c1.post(
                    f"/api/v1/crm/leads/{lead1['id']}/convert",
                    json={"create_deal": True},
                    headers={**_csrf(c1), "Idempotency-Key": f"2b-diff-1-{suffix}"},
                ),
                c2.post(
                    f"/api/v1/crm/leads/{lead1['id']}/convert",
                    json={"create_deal": True},
                    headers={**_csrf(c2), "Idempotency-Key": f"2b-diff-2-{suffix}"},
                ),
            )
            assert sorted([r1.status_code, r2.status_code]) == [200, 409]
            lead_after = (await c1.get(f"/api/v1/crm/leads/{lead1['id']}")).json()
            assert lead_after["converted_deal_id"] is not None

            # 3. Concurrent double convert (create_deal=true) with SAME Idempotency-Key -> same deal
            lead2 = (
                await c1.post(
                    "/api/v1/crm/leads",
                    json={
                        "first_name": "Same",
                        "last_name": "ConvDeal",
                        "email": f"scd-{suffix}@example.com",
                        "company_name": f"SameConv Co {suffix}",
                    },
                    headers=_csrf(c1),
                )
            ).json()
            same_key = f"2b-same-{suffix}"
            s1, s2 = await asyncio.gather(
                c1.post(
                    f"/api/v1/crm/leads/{lead2['id']}/convert",
                    json={"create_deal": True},
                    headers={**_csrf(c1), "Idempotency-Key": same_key},
                ),
                c2.post(
                    f"/api/v1/crm/leads/{lead2['id']}/convert",
                    json={"create_deal": True},
                    headers={**_csrf(c2), "Idempotency-Key": same_key},
                ),
            )
            assert 200 in (s1.status_code, s2.status_code)
            assert all(code in (200, 409) for code in (s1.status_code, s2.status_code))
    finally:
        await close_redis_client()
        await dispose_database_engine()


async def test_crm_2b_live_sales_rep_kanban_interleaved_and_contact_nondisclosure(
    check_deal_owner_patch,
) -> None:
    """Verify live PostgreSQL Sales Rep Kanban ordering across hidden deals and contact 409."""
    await dispose_database_engine()
    await close_redis_client()
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    suffix = uuid.uuid4().hex[:8]
    mgr_email = f"vis2b-mgr-{suffix}@example.com"
    rep_a_email = f"vis2b-repa-{suffix}@example.com"
    rep_b_email = f"vis2b-repb-{suffix}@example.com"

    try:
        async with (
            AsyncClient(transport=transport, base_url="http://testserver") as c_mgr,
            AsyncClient(transport=transport, base_url="http://testserver") as c_ra,
            AsyncClient(transport=transport, base_url="http://testserver") as c_rb,
        ):
            await c_mgr.post(
                "/api/v1/auth/register",
                json={"email": mgr_email, "password": STRONG_PASSWORD, "full_name": "Vis2B Mgr"},
            )
            await c_mgr.post(
                "/api/v1/auth/login", json={"email": mgr_email, "password": STRONG_PASSWORD}
            )
            org = await c_mgr.post(
                "/api/v1/organizations",
                json={"name": "Vis2B Org", "slug": f"vis2b-{suffix}"},
                headers=_csrf(c_mgr),
            )
            assert org.status_code == 201
            org_id = org.json()["id"]
            roles = (await c_mgr.get("/api/v1/roles")).json()["items"]
            rep_role_id = next(r["id"] for r in roles if r["slug"] == "sales_rep")

            clear_sent_invitation_emails()
            for rem in (rep_a_email, rep_b_email):
                inv = await c_mgr.post(
                    "/api/v1/invitations",
                    json={"email": rem, "role_id": rep_role_id},
                    headers=_csrf(c_mgr),
                )
                assert inv.status_code == 201
            tok_a, tok_b = [e.invite_token for e in get_sent_invitation_emails()]

            mids: dict[str, str] = {}
            for cl, rem, tok in ((c_ra, rep_a_email, tok_a), (c_rb, rep_b_email, tok_b)):
                await cl.post(
                    "/api/v1/auth/register",
                    json={"email": rem, "password": STRONG_PASSWORD, "full_name": "Rep"},
                )
                await cl.post(
                    "/api/v1/auth/login", json={"email": rem, "password": STRONG_PASSWORD}
                )
                acc = await cl.post(
                    "/api/v1/invitations/accept", json={"token": tok}, headers=_csrf(cl)
                )
                assert acc.status_code == 200, acc.text
                mids[rem] = acc.json()["membership_id"]
                assert (
                    await cl.post(
                        "/api/v1/auth/switch-organization",
                        json={"organization_id": org_id},
                        headers=_csrf(cl),
                    )
                ).status_code == 200

            await check_deal_owner_patch(
                c_mgr, c_ra, get_session_factory(), uuid.UUID(org_id), live=True
            )

            pipes = (await c_mgr.get("/api/v1/crm/pipelines")).json()
            pid = pipes[0]["id"]
            stage_new = next(s["id"] for s in pipes[0]["stages"] if s["slug"] == "new")
            stage_qual = next(s["id"] for s in pipes[0]["stages"] if s["slug"] == "qualified")
            stage_won = next(s["id"] for s in pipes[0]["stages"] if s["slug"] == "won")

            # Seed [RepA_1(1000), RepB_Hidden(2000), RepA_2(3000)] + RepA_Move in Qualified
            a1 = (
                await c_ra.post(
                    "/api/v1/crm/deals",
                    json={"title": "Live A1", "amount": "150.00"},
                    headers=_csrf(c_ra),
                )
            ).json()
            b_hidden = (
                await c_rb.post(
                    "/api/v1/crm/deals",
                    json={"title": f"HiddenLiveB-{suffix}", "amount": "55555.00"},
                    headers=_csrf(c_rb),
                )
            ).json()
            a2 = (
                await c_ra.post(
                    "/api/v1/crm/deals",
                    json={"title": "Live A2", "amount": "250.00"},
                    headers=_csrf(c_ra),
                )
            ).json()
            a_mv = (
                await c_ra.post(
                    "/api/v1/crm/deals",
                    json={"title": "Live AMove", "stage_id": stage_qual, "amount": "100.00"},
                    headers=_csrf(c_ra),
                )
            ).json()

            # Rep A Kanban shows strictly own totals ($400) and moves between A1 and A2 cleanly
            board_a = (await c_ra.get(f"/api/v1/crm/pipelines/{pid}/kanban")).json()
            new_col = next(c for c in board_a["columns"] if c["stage"]["id"] == stage_new)
            assert new_col["total_count"] == 2
            assert new_col["totals_by_currency"] == [
                {"currency": "USD", "total_amount": "400.00", "deal_count": 2}
            ]
            assert b_hidden["id"] not in str(board_a)

            mv_resp = await c_ra.post(
                f"/api/v1/crm/deals/{a_mv['id']}/move-stage",
                json={
                    "target_stage_id": stage_new,
                    "expected_version": a_mv["version"],
                    "after_deal_id": a1["id"],
                    "before_deal_id": a2["id"],
                },
                headers=_csrf(c_ra),
            )
            assert mv_resp.status_code == 200
            assert b_hidden["id"] not in mv_resp.text
            assert f"HiddenLiveB-{suffix}" not in mv_resp.text

            mgr_board = (await c_mgr.get(f"/api/v1/crm/pipelines/{pid}/kanban")).json()
            mgr_col = next(c for c in mgr_board["columns"] if c["stage"]["id"] == stage_new)
            assert [d["id"] for d in mgr_col["deals"]] == [
                a1["id"],
                a_mv["id"],
                b_hidden["id"],
                a2["id"],
            ]

            # Rep A can close own deal, cannot reopen (403); Manager reopens cleanly (200)
            cl_resp = await c_ra.post(
                f"/api/v1/crm/deals/{a1['id']}/close",
                json={
                    "target_stage_id": stage_won,
                    "expected_version": a1["version"],
                    "win_loss_reason": "Won under live RLS",
                },
                headers=_csrf(c_ra),
            )
            assert cl_resp.status_code == 200
            assert (
                await c_ra.post(
                    f"/api/v1/crm/deals/{a1['id']}/reopen",
                    json={
                        "target_stage_id": stage_new,
                        "expected_version": cl_resp.json()["version"],
                    },
                    headers=_csrf(c_ra),
                )
            ).status_code == 403
            assert (
                await c_mgr.post(
                    f"/api/v1/crm/deals/{a1['id']}/reopen",
                    json={
                        "target_stage_id": stage_new,
                        "expected_version": cl_resp.json()["version"],
                    },
                    headers=_csrf(c_mgr),
                )
            ).status_code == 200

            # Contact company change blocked by Rep B's hidden deal -> zero disclosure
            acct_a = (
                await c_mgr.post(
                    "/api/v1/crm/accounts",
                    json={"name": f"Co1-{suffix}", "owner_membership_id": mids[rep_a_email]},
                    headers=_csrf(c_mgr),
                )
            ).json()
            acct_b = (
                await c_mgr.post(
                    "/api/v1/crm/accounts",
                    json={"name": f"Co2-{suffix}", "owner_membership_id": mids[rep_a_email]},
                    headers=_csrf(c_mgr),
                )
            ).json()
            con_shared = (
                await c_mgr.post(
                    "/api/v1/crm/contacts",
                    json={
                        "first_name": "Shared",
                        "last_name": "Buyer",
                        "email": f"shared-{suffix}@example.com",
                        "account_id": acct_a["id"],
                        "owner_membership_id": mids[rep_a_email],
                    },
                    headers=_csrf(c_mgr),
                )
            ).json()
            secret_deal = (
                await c_mgr.post(
                    "/api/v1/crm/deals",
                    json={
                        "title": f"TopSecretMgrDeal-{suffix}",
                        "account_id": acct_a["id"],
                        "primary_contact_id": con_shared["id"],
                        "owner_membership_id": mids[rep_b_email],
                        "amount": "91234.00",
                    },
                    headers=_csrf(c_mgr),
                )
            ).json()
            ch_resp = await c_ra.patch(
                f"/api/v1/crm/contacts/{con_shared['id']}",
                json={"account_id": acct_b["id"]},
                headers=_csrf(c_ra),
            )
            assert ch_resp.status_code == 409
            assert secret_deal["id"] not in ch_resp.text
            assert f"TopSecretMgrDeal-{suffix}" not in ch_resp.text
            assert "91234" not in ch_resp.text
    finally:
        await close_redis_client()
        await dispose_database_engine()


@pytest.mark.parametrize("stage_check", ["check_stage_reorder", "check_stage_capacity"])
async def test_stage_reorder_positions_and_concurrent_create(request, stage_check):
    await dispose_database_engine()
    await close_redis_client()
    get_settings.cache_clear()
    suffix = uuid.uuid4().hex[:8]
    email = f"reorder-{suffix}@example.com"
    try:
        async with AsyncClient(
            transport=ASGITransport(app=create_app()), base_url="http://testserver"
        ) as client:
            registered = await client.post(
                "/api/v1/auth/register",
                json={"email": email, "password": STRONG_PASSWORD, "full_name": "Stage Admin"},
            )
            assert registered.status_code == 201, registered.text
            login = await client.post(
                "/api/v1/auth/login", json={"email": email, "password": STRONG_PASSWORD}
            )
            assert login.status_code == 200, login.text
            org = await client.post(
                "/api/v1/organizations",
                json={"name": "Reorder Org", "slug": f"reorder-{suffix}"},
                headers=_csrf(client),
            )
            assert org.status_code == 201, org.text
            await request.getfixturevalue(stage_check)(
                client, get_session_factory(), uuid.UUID(org.json()["id"]), live=True
            )
    finally:
        await close_redis_client()
        await dispose_database_engine()


@pytest.fixture
def run_live_crm_permission_check():
    async def run(check):
        await close_redis_client()
        await dispose_database_engine()
        get_settings.cache_clear()
        try:
            async with get_session_factory()() as db:
                assert await db.scalar(text("SELECT current_user")) == "app_runtime"
            async with AsyncClient(
                transport=ASGITransport(app=create_app()), base_url="http://testserver"
            ) as admin:
                await check(admin)
        finally:
            await close_redis_client()
            await dispose_database_engine()

    return run


async def test_live_record_update_permission_controls_tag_attachment(
    run_live_crm_permission_check, check_crm_tag_permission
):
    await run_live_crm_permission_check(check_crm_tag_permission)


async def test_live_pipeline_definitions_permission(
    run_live_crm_permission_check, check_crm_pipeline_permission
):
    await run_live_crm_permission_check(check_crm_pipeline_permission)


async def test_live_owners_read_all_permission(
    run_live_crm_permission_check, check_crm_owner_permission
):
    await run_live_crm_permission_check(check_crm_owner_permission)
