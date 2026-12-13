"""Exercise CRM reports against migrated PostgreSQL using app_runtime."""

import csv
import os
from contextlib import aclosing
from datetime import UTC, datetime, timedelta
from io import StringIO
from uuid import UUID, uuid4

import pytest
from app.core.database import get_session_factory, set_tenant_context
from app.core.redis import get_redis_client
from app.modules.audit.models import AuditLog
from app.modules.crm.models import CrmActivity, CrmDeal, CrmLead, CrmLeadSource, CrmTask
from app.modules.crm.reports import router as reports_router
from app.modules.rbac.catalog import CRM_2D_PERMISSION_CODES, SALES_REP_PERMISSION_CODES
from app.modules.rbac.models import Permission, Role, RolePermission
from app.scripts.backfill_crm_2d import run_backfill
from psycopg.errors import InsufficientPrivilege
from sqlalchemy import delete, func, insert, select, text, update
from sqlalchemy.exc import DBAPIError

from integration.test_crm_2c_live_rls import crm_2c_live_admin as crm_2c_live_admin
from integration.test_crm_2c_live_rls import crm_2c_live_client as crm_2c_live_client
from integration.test_crm_2c_piece7 import assert_same_404, post

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LIVE_INFRA_TESTS") != "1", reason="Requires live PostgreSQL and Redis."
)
BASE = "/api/v1/crm"
REPORTS = f"{BASE}/reports"


@pytest.fixture
def dates():
    today = datetime.now(UTC).date()
    return {
        "start_date": str(today - timedelta(days=2)),
        "end_date_exclusive": str(today + timedelta(days=1)),
    }


async def report_snapshot(client, dates, pipeline_id):
    snapshot = {}
    for name in ("overview", "lead-sources", "pipeline-funnel", "engagement"):
        params = {**dates, "pipeline_id": pipeline_id} if name == "pipeline-funnel" else dates
        result = await client.get(f"{REPORTS}/{name}", params=params)
        assert result.status_code == 200, result.text
        body = result.json()
        body.pop("as_of")
        snapshot[name] = body
        exported = await client.get(f"{REPORTS}/{name}/export", params=params)
        assert exported.status_code == 200, exported.text
        rows = list(csv.DictReader(StringIO(exported.text)))
        for row in rows:
            row.pop("as_of")
        snapshot[f"{name}/export"] = rows
    return snapshot


async def seed_facts(tenant, pipeline, stage, owner, other, label, currency):
    when = datetime.now(UTC) - timedelta(hours=12)
    async with get_session_factory().begin() as db:
        await set_tenant_context(db, tenant)
        assert await db.scalar(text("SELECT current_user")) == "app_runtime"
        source = CrmLeadSource(tenant_id=tenant, name=label, code=uuid4().hex, is_active=False)
        deal = CrmDeal(
            tenant_id=tenant,
            title=label,
            owner_membership_id=owner,
            currency=currency,
            amount="19.18",
            pipeline_id=pipeline,
            stage_id=stage,
            created_at=when,
        )
        db.add_all((source, deal))
        await db.flush()
        db.add_all(
            (
                CrmLead(
                    tenant_id=tenant,
                    first_name=label,
                    last_name="Lead",
                    source_id=source.id,
                    owner_membership_id=owner,
                    created_at=when,
                    status="converted",
                    converted_at=when,
                ),
                CrmTask(
                    tenant_id=tenant,
                    title=label,
                    deal_id=deal.id,
                    due_at=when,
                    assigned_to_membership_id=other,
                    created_by_membership_id=owner,
                ),
                CrmActivity(
                    tenant_id=tenant,
                    deal_id=deal.id,
                    actor_membership_id=other,
                    activity_type="demo",
                    subject=label,
                    occurred_at=when,
                ),
            )
        )
        return source.id, deal.id


async def test_rep_matrix_and_two_tenant_invariance(
    crm_2c_live_client, crm_permission_scenario, dates
) -> None:
    admin = crm_2c_live_client
    permissions = [*SALES_REP_PERMISSION_CODES, *sorted(CRM_2D_PERMISSION_CODES)]
    async with aclosing(crm_permission_scenario(admin, permissions=permissions)) as scenario:
        csrf, clients, members, tenant_id, foreign_pipeline, _, _ = await anext(scenario)
        rep_a, rep_b = clients["single"], clients["sales_rep"]
        a, b, tenant = UUID(members["single"]), UUID(members["sales_rep"]), UUID(tenant_id)
        assert (await rep_b.get(f"{REPORTS}/overview", params=dates)).status_code == 403
        assert (
            await clients["read_only"].get(f"{REPORTS}/overview/export", params=dates)
        ).status_code == 403
        roles = (await admin.get("/api/v1/roles")).json()["items"]
        custom = next(role["id"] for role in roles if role["slug"] == "single")
        granted = await admin.put(
            f"/api/v1/memberships/{b}/roles", json={"role_ids": [custom]}, headers=csrf(admin)
        )
        assert granted.status_code == 200, granted.text
        pipeline = (await admin.get(f"{BASE}/pipelines")).json()[0]
        pid, stage = UUID(pipeline["id"]), UUID(pipeline["stages"][0]["id"])
        src_a, deal_a = await seed_facts(tenant, pid, stage, a, b, "=Visible A", "USD")
        before_a = await report_snapshot(rep_a, dates, pid)
        src_b, _ = await seed_facts(tenant, pid, stage, b, a, "+Visible B", "EUR")
        other = await post(
            admin,
            "/api/v1/organizations",
            {"name": "Foreign reports", "slug": f"foreign-reports-{uuid4().hex[:12]}"},
        )
        other_pipeline = (await admin.get(f"{BASE}/pipelines")).json()[0]
        other_owner = UUID((await admin.get(f"{BASE}/owners")).json()[0]["id"])
        foreign_source, _ = await seed_facts(
            UUID(other["id"]),
            UUID(other_pipeline["id"]),
            UUID(other_pipeline["stages"][0]["id"]),
            other_owner,
            other_owner,
            "Foreign facts",
            "JPY",
        )
        assert await report_snapshot(rep_a, dates, pid) == before_a
        before_b = await report_snapshot(rep_b, dates, pid)
        await seed_facts(tenant, pid, stage, a, b, "Additional A", "GBP")
        assert await report_snapshot(rep_b, dates, pid) == before_b
        assert before_a["overview"]["leads"]["converted_count"] == 1
        assert before_a["overview"]["deals"]["amounts"][0]["amount"] == "19.18"
        assert before_a["engagement"]["tasks"]["open_now_count"] == 1
        assert before_a["engagement"]["activities"]["activity_count"] == 1
        assert before_b["overview"]["deals"]["amounts"][0]["currency"] == "EUR"
        assert before_b["lead-sources/export"][0]["source_label"] == "'+Visible B"
        assert before_a["lead-sources/export"][0]["source_label"] == "'=Visible A"
        # Changing the owner immediately changes inherited parent visibility.
        async with get_session_factory().begin() as db:
            await set_tenant_context(db, tenant)
            await db.execute(
                update(CrmDeal).where(CrmDeal.id == deal_a).values(owner_membership_id=b)
            )
        current_a = await rep_a.get(f"{REPORTS}/engagement", params=dates)
        assert current_a.json()["activities"]["activity_count"] == 1

        async with get_session_factory().begin() as db:
            await set_tenant_context(db, tenant)
            await db.execute(
                update(CrmLeadSource)
                .where(CrmLeadSource.id == src_b)
                .values(deleted_at=datetime.now(UTC))
            )
        for endpoint, field, unavailable in (
            ("pipeline-funnel", "pipeline_id", [foreign_pipeline, other_pipeline["id"]]),
            ("lead-sources", "source_id", [foreign_source, src_b]),
        ):
            missing = await rep_a.get(f"{REPORTS}/{endpoint}", params={**dates, field: uuid4()})
            for definition_id in unavailable:
                assert_same_404(
                    await rep_a.get(
                        f"{REPORTS}/{endpoint}", params={**dates, field: definition_id}
                    ),
                    missing,
                )
        valid = await rep_a.get(f"{REPORTS}/lead-sources", params={**dates, "source_id": src_a})
        assert valid.json()["items"][0]["lead_count"] == 1

        async with get_session_factory().begin() as db:
            assert await db.scalar(text("SELECT current_user")) == "app_runtime"
            assert await db.scalar(select(func.count()).select_from(CrmDeal)) == 0
            with pytest.raises(DBAPIError) as error:
                async with db.begin_nested():
                    await db.execute(text("SET LOCAL row_security = off"))
                    await db.scalar(select(func.count()).select_from(CrmDeal))
            assert isinstance(error.value.orig, InsufficientPrivilege)


async def test_custom_deal_only_role_has_definitions_and_null_sections(
    crm_2c_live_client, crm_permission_scenario, dates
) -> None:
    async with aclosing(
        crm_permission_scenario(
            crm_2c_live_client, permissions=["crm:reports:read", "crm:deals:read"]
        )
    ) as scenario:
        _, clients, _, _, _, _, _ = await anext(scenario)
        client = clients["single"]
        definitions = await client.get(f"{BASE}/pipelines")
        assert definitions.status_code == 200, definitions.text
        pip = definitions.json()[0]
        overview = await client.get(f"{REPORTS}/overview", params=dates)
        assert overview.json()["leads"] is None
        assert overview.json()["deals"]["deal_count"] == 0
        funnel = await client.get(
            f"{REPORTS}/pipeline-funnel", params={**dates, "pipeline_id": pip["id"]}
        )
        assert funnel.status_code == 200, funnel.text
        assert len(funnel.json()["stages"]) == len(pip["stages"])
        for endpoint in ("lead-sources", "engagement", "overview/export"):
            assert (await client.get(f"{REPORTS}/{endpoint}", params=dates)).status_code == 403


async def test_csv_exact_cap_shared_limiter_and_audit(crm_2c_live_admin, dates) -> None:
    client, tenant = crm_2c_live_admin
    when = datetime.now(UTC) - timedelta(hours=12)
    source_ids = [uuid4() for _ in range(5001)]
    async with get_session_factory().begin() as db:
        await set_tenant_context(db, tenant)
        await db.execute(
            insert(CrmLeadSource),
            [
                dict(id=source, tenant_id=tenant, name=f"=Source {i}", code=f"cap_{i}")
                for i, source in enumerate(source_ids)
            ],
        )
        await db.execute(
            insert(CrmLead),
            [
                dict(
                    tenant_id=tenant,
                    source_id=source,
                    first_name="Cap",
                    last_name="Lead",
                    created_at=when,
                )
                for source in source_ids[:-1]
            ],
        )
    url = f"{REPORTS}/lead-sources/export"
    result = await client.get(url, params=dates)
    assert result.status_code == 200, result.text[:500]
    rows = list(csv.DictReader(StringIO(result.text)))
    assert len(rows) == 5000
    assert all(row["source_label"].startswith("'=Source ") for row in rows)
    async with get_session_factory().begin() as db:
        await set_tenant_context(db, tenant)
        db.add(
            CrmLead(
                tenant_id=tenant,
                source_id=source_ids[-1],
                first_name="Cap",
                last_name="Lead",
                created_at=when,
            )
        )
    too_many = await client.get(url, params=dates)
    assert too_many.status_code == 400, too_many.text[:500]
    assert "5000-row limit" in too_many.json()["error"]["message"]
    for _ in range(8):
        result = await client.get(f"{REPORTS}/engagement/export", params=dates)
        assert result.status_code == 200, result.text
    limited = await client.get(f"{REPORTS}/overview/export", params=dates)
    assert limited.status_code == 429, limited.text
    async with get_session_factory().begin() as db:
        await set_tenant_context(db, tenant)
        logs = (
            await db.scalars(select(AuditLog).where(AuditLog.action == "crm.report.exported"))
        ).all()
    assert len(logs) == 9
    assert all(log.resource_type == "crm_report" and log.resource_id is None for log in logs)
    source_log = next(log for log in logs if log.metadata_json["report_kind"] == "lead-sources")
    assert source_log.metadata_json == {**dates, "report_kind": "lead-sources", "row_count": 5000}
    assert (
        int(
            await get_redis_client().get(
                f"ratelimit:crm_report_export:{tenant}:{source_log.actor_user_id}"
            )
        )
        == 11
    )


async def test_timeout_rolls_back_and_creates_no_success_audit(
    crm_2c_live_admin, dates, monkeypatch
):
    client, tenant = crm_2c_live_admin
    marker = uuid4()

    async def slow_report(db, principal, *args, **kwargs):
        await db.execute(
            insert(CrmLeadSource).values(
                id=marker, tenant_id=tenant, name="Rollback marker", code="rollback_marker"
            )
        )
        await db.execute(text("SET LOCAL statement_timeout = '20ms'"))
        await db.execute(text("SELECT pg_sleep(0.2)"))

    with monkeypatch.context() as patch:
        patch.setattr(reports_router, "read_overview", slow_report)
        result = await client.get(f"{REPORTS}/overview/export", params=dates)
    assert result.status_code == 503, result.text
    assert result.json()["error"]["details"] is None
    healthy = await client.get(f"{REPORTS}/overview", params=dates)
    assert healthy.status_code == 200, healthy.text
    async with get_session_factory().begin() as db:
        await set_tenant_context(db, tenant)
        assert await db.get(CrmLeadSource, marker) is None
        assert (
            await db.scalar(select(func.count()).where(AuditLog.action == "crm.report.exported"))
            == 0
        )


async def test_report_backfill_idempotency(crm_2c_live_admin) -> None:
    _, tenant = crm_2c_live_admin
    async with get_session_factory().begin() as db:
        await set_tenant_context(db, tenant)
        await db.execute(
            delete(RolePermission).where(
                RolePermission.permission_id.in_(
                    select(Permission.id).where(Permission.code.in_(CRM_2D_PERMISSION_CODES))
                )
            )
        )
    assert (await run_backfill(catalog_only=True))["permissions_added"] == 0
    assert await run_backfill(tenant_ids=(tenant,)) == {
        "organizations_processed": 1,
        "permissions_added": 0,
        "roles_created": 0,
        "grants_added": 5,
    }
    assert await run_backfill(tenant_ids=(tenant,)) == {
        "organizations_processed": 1,
        "permissions_added": 0,
        "roles_created": 0,
        "grants_added": 0,
    }
    async with get_session_factory().begin() as db:
        await set_tenant_context(db, tenant)
        grants = (
            await db.execute(
                select(Role.slug, Permission.code)
                .join(RolePermission, RolePermission.role_id == Role.id)
                .join(Permission, Permission.id == RolePermission.permission_id)
                .where(Permission.code.in_(CRM_2D_PERMISSION_CODES))
            )
        ).all()
    assert set(grants) == {
        ("organization_admin", "crm:reports:read"),
        ("organization_admin", "crm:reports:export"),
        ("sales_manager", "crm:reports:read"),
        ("sales_manager", "crm:reports:export"),
        ("read_only", "crm:reports:read"),
    }


async def test_conversion_and_current_outcomes_use_distinct_cutoffs(crm_2c_live_admin) -> None:
    client, tenant = crm_2c_live_admin
    end = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    start = end - timedelta(days=1)
    in_window = start + timedelta(hours=1)
    params = {"start_date": str(start.date()), "end_date_exclusive": str(end.date())}
    pipeline = (await client.get(f"{BASE}/pipelines")).json()[0]
    won, lost = (
        UUID(next(stage["id"] for stage in pipeline["stages"] if stage["slug"] == slug))
        for slug in ("won", "lost")
    )
    async with get_session_factory().begin() as db:
        await set_tenant_context(db, tenant)
        source = CrmLeadSource(
            tenant_id=tenant, name="Removed", code="removed", deleted_at=in_window
        )
        db.add(source)
        await db.flush()
        db.add_all(
            [
                CrmLead(
                    tenant_id=tenant,
                    first_name="Before",
                    last_name="Cutoff",
                    created_at=start,
                    status="converted",
                    converted_at=in_window,
                    source_id=source.id,
                ),
                CrmLead(
                    tenant_id=tenant,
                    first_name="At",
                    last_name="Cutoff",
                    created_at=start,
                    status="converted",
                    converted_at=end,
                ),
                CrmLead(
                    tenant_id=tenant,
                    first_name="Outside",
                    last_name="Cohort",
                    created_at=end,
                ),
                CrmDeal(
                    tenant_id=tenant,
                    title="Older deal won",
                    pipeline_id=UUID(pipeline["id"]),
                    stage_id=won,
                    created_at=start - timedelta(days=3),
                    closed_at=in_window,
                    currency="USD",
                    amount="21.15",
                ),
                CrmDeal(
                    tenant_id=tenant,
                    title="Cohort deal lost",
                    pipeline_id=UUID(pipeline["id"]),
                    stage_id=lost,
                    created_at=start,
                    closed_at=in_window,
                    currency="EUR",
                    amount="0.29",
                ),
            ]
        )
        task = CrmTask(
            tenant_id=tenant, title="Current completed", status="completed", completed_at=in_window
        )
        db.add(task)
        await db.flush()
        task_id = task.id
    overview = await client.get(f"{REPORTS}/overview", params=params)
    assert overview.status_code == 200, overview.text
    assert overview.json()["leads"] == {
        "lead_count": 2,
        "converted_count": 1,
        "conversion_rate_pct": "50.00",
    }
    deals = overview.json()["deals"]
    assert deals["deal_count"] == 1
    assert deals["won_count"] == deals["lost_count"] == 1
    assert deals["win_rate_pct"] == "50.00"
    assert [(row["currency"], row["amount"]) for row in deals["amounts"]] == [
        ("EUR", "0.29"),
        ("USD", "21.15"),
    ]
    sources = await client.get(f"{REPORTS}/lead-sources", params=params)
    assert [(row["bucket"], row["source_id"]) for row in sources.json()["items"]] == [
        ("no_source", None),
        ("unavailable_source", None),
    ]
    funnel = await client.get(
        f"{REPORTS}/pipeline-funnel", params={**params, "pipeline_id": pipeline["id"]}
    )
    by_stage = {row["stage_id"]: row["deal_count"] for row in funnel.json()["stages"]}
    assert (by_stage[str(won)], by_stage[str(lost)]) == (0, 1)
    engagement = await client.get(f"{REPORTS}/engagement", params=params)
    assert engagement.json()["tasks"]["completed_count"] == 1
    async with get_session_factory().begin() as db:
        await set_tenant_context(db, tenant)
        await db.execute(
            update(CrmTask).where(CrmTask.id == task_id).values(status="open", completed_at=None)
        )
    reopened = await client.get(f"{REPORTS}/engagement", params=params)
    assert reopened.json()["tasks"] == {
        "completed_count": 0,
        "open_now_count": 1,
        "overdue_now_count": 0,
    }
