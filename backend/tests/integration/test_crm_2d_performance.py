"""Measure the real report requests and save their PostgreSQL execution plans."""

import math
import os
from contextlib import aclosing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import perf_counter
from uuid import UUID

import pytest
from app.core.config import get_settings
from app.core.database import get_async_engine, get_session_factory, set_tenant_context
from app.core.redis import get_redis_client
from app.modules.rbac.catalog import CRM_2D_PERMISSION_CODES, SALES_REP_PERMISSION_CODES
from app.modules.users.models import OrganizationMembership
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import create_async_engine

from integration.test_crm_2c_live_rls import crm_2c_live_client as crm_2c_live_client
from integration.test_crm_2d_reports import BASE, REPORTS

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_CRM_REPORT_PERFORMANCE") != "1",
    reason="Runs in the separate CRM report performance workflow.",
)

FIXTURE_ROWS = 100_000
SAMPLES = 20
FACT_KEYS = ("visible_leads", "visible_deals", "visible_tasks", "visible_activities")

FIXTURE_SQL = (
    """
    INSERT INTO crm_leads (
        id, tenant_id, source_id, owner_membership_id, first_name, last_name,
        status, created_at, converted_at
    )
    SELECT md5(CAST(:tenant AS text) || 'lead-' || i)::uuid, :tenant,
           CASE WHEN i % 5 <> 0 THEN (:sources)[1 + i % cardinality(:sources)] END,
           CASE WHEN i % 4 = 0 THEN :rep WHEN i % 4 = 1 THEN NULL ELSE :admin END,
           'Performance', 'Lead ' || i,
           CASE WHEN i % 3 = 0 THEN 'converted' ELSE 'new' END,
           now() - (i % 400) * interval '1 day' - interval '2 hours',
           CASE WHEN i % 3 = 0 THEN now() - (i % 400) * interval '1 day' END
    FROM generate_series(1, :rows) AS i
    """,
    """
    INSERT INTO crm_deals (
        id, tenant_id, pipeline_id, stage_id, owner_membership_id, title,
        currency, amount, created_at, closed_at, kanban_rank
    )
    SELECT md5(CAST(:tenant AS text) || 'deal-' || i)::uuid, :tenant,
           :pipeline, (:stages)[1 + i % 6],
           CASE WHEN i % 5 = 0 THEN :rep WHEN i % 5 = 1 THEN NULL ELSE :admin END,
           'Performance deal ' || i, (ARRAY['USD', 'EUR', 'GBP'])[1 + i % 3],
           i / 100.0, now() - (i % 400) * interval '1 day' - interval '2 hours',
           CASE WHEN i % 6 >= 4 THEN now() - (i % 400) * interval '1 day' END, i
    FROM generate_series(1, :rows) AS i
    """,
    """
    INSERT INTO crm_tasks (
        id, tenant_id, deal_id, assigned_to_membership_id, created_by_membership_id,
        title, status, due_at, completed_at
    )
    SELECT gen_random_uuid(), :tenant,
           CASE WHEN i % 3 <> 0 THEN md5(CAST(:tenant AS text) || 'deal-' || i)::uuid END,
           CASE WHEN i % 4 = 0 THEN :rep ELSE :admin END,
           CASE WHEN i % 7 = 0 THEN :rep ELSE :admin END, 'Performance task ' || i,
           (ARRAY['open', 'in_progress', 'completed', 'cancelled'])[1 + i % 4],
           now() - ((i % 80) - 40) * interval '1 day',
           CASE WHEN i % 4 = 2 THEN now() - (i % 400) * interval '1 day' END
    FROM generate_series(1, :rows) AS i
    """,
    """
    INSERT INTO crm_activities (
        id, tenant_id, deal_id, lead_id, actor_membership_id,
        activity_type, subject, occurred_at
    )
    SELECT gen_random_uuid(), :tenant,
           CASE WHEN i % 2 = 0 THEN md5(CAST(:tenant AS text) || 'deal-' || i)::uuid END,
           CASE WHEN i % 2 = 1 THEN md5(CAST(:tenant AS text) || 'lead-' || i)::uuid END,
           :admin, (ARRAY['call', 'email', 'meeting', 'demo', 'log'])[1 + i % 5],
           'Performance activity ' || i, now() - (i % 400) * interval '1 day'
    FROM generate_series(1, :rows) AS i
    """,
)


async def seed_performance_data(tenant, pipeline, sources, admin, rep):
    params = {
        "tenant": tenant,
        "pipeline": UUID(pipeline["id"]),
        "stages": [UUID(stage["id"]) for stage in pipeline["stages"]],
        "sources": [UUID(source["id"]) for source in sources],
        "admin": admin,
        "rep": rep,
        "rows": FIXTURE_ROWS,
    }
    async with get_session_factory().begin() as db:
        await set_tenant_context(db, tenant)
        assert await db.scalar(text("SELECT current_user")) == "app_runtime"
        for sql in FIXTURE_SQL:
            result = await db.execute(text(sql), params)
            assert result.rowcount == FIXTURE_ROWS
        users = (
            await db.execute(
                select(OrganizationMembership.id, OrganizationMembership.user_id).where(
                    OrganizationMembership.id.in_((admin, rep))
                )
            )
        ).all()

    engine = create_async_engine(get_settings().migration_database_url)
    try:
        async with engine.begin() as connection:
            await connection.exec_driver_sql(
                "ANALYZE crm_leads, crm_deals, crm_tasks, crm_activities, "
                "crm_lead_sources, crm_pipelines, crm_pipeline_stages"
            )
    finally:
        await engine.dispose()
    return dict(users)


async def write_plans(tenant, captured, output):
    async with get_session_factory().begin() as db:
        await set_tenant_context(db, tenant)
        assert await db.scalar(text("SELECT current_user")) == "app_runtime"
        conn = await db.connection()
        indexes = await conn.exec_driver_sql(
            "SELECT indexdef FROM pg_indexes WHERE schemaname = 'public' "
            "AND tablename IN ('crm_leads','crm_deals','crm_tasks','crm_activities') "
            "ORDER BY tablename, indexname"
        )
        output.write("## Deployed indexes\n" + "\n".join(indexes.scalars()) + "\n")
    for label, statements in captured.items():
        output.write(f"\n## {label}\n")
        async with get_session_factory().begin() as db:
            await set_tenant_context(db, tenant)
            conn = await db.connection()
            for statement, params in statements:
                if statement.startswith("SET LOCAL"):
                    await conn.exec_driver_sql(statement, params)
                    output.write(statement + "\n")
                    continue
                plan = await conn.exec_driver_sql("EXPLAIN (ANALYZE, BUFFERS) " + statement, params)
                output.write("\n".join(plan.scalars()) + "\n")
        output.flush()


async def measure_reports(admin, rep, tenant, pipeline, user_ids, output):
    current_sql = []
    captured = {}
    misses = []

    def capture(_conn, _cursor, statement, params, _context, _many):
        is_report = statement.startswith(("SELECT", "WITH")) and any(
            key in statement for key in FACT_KEYS
        )
        if is_report or statement.startswith("SET LOCAL"):
            current_sql.append((statement, params))

    engine = get_async_engine().sync_engine
    event.listen(engine, "before_cursor_execute", capture)
    try:
        today = datetime.now(UTC).date()
        for scope, client in (("broad", admin), ("narrow", rep)):
            export_key = f"ratelimit:crm_report_export:{tenant}:{user_ids[scope]}"
            for days in (30, 366):
                params = {
                    "start_date": str(today - timedelta(days=days - 1)),
                    "end_date_exclusive": str(today + timedelta(days=1)),
                }
                for route in ("overview", "lead-sources", "pipeline-funnel", "engagement"):
                    filters = (
                        {**params, "pipeline_id": pipeline}
                        if route == "pipeline-funnel"
                        else params
                    )
                    for suffix, budget in (("", 500), ("/export", 3000)):
                        dur_ms = []
                        label = f"{scope} {days} days {route}{suffix}"
                        for i in range(SAMPLES):
                            current_sql.clear()
                            if suffix:
                                await get_redis_client().delete(export_key)
                            started = perf_counter()
                            result = await client.get(f"{REPORTS}/{route}{suffix}", params=filters)
                            dur_ms.append((perf_counter() - started) * 1000)
                            assert result.status_code == 200, f"{label}: {result.text[:500]}"
                            if i == 0:
                                assert current_sql, label
                                captured[label] = current_sql.copy()
                        p95 = sorted(dur_ms)[math.ceil(0.95 * len(dur_ms)) - 1]
                        summary = f"{label}: {p95:.1f} ms p95, budget {budget} ms"
                        output.write(summary + "\n")
                        print(summary)
                        output.flush()
                        if p95 >= budget:
                            misses.append(summary)
    finally:
        event.remove(engine, "before_cursor_execute", capture)
        if captured:
            await write_plans(tenant, captured, output)
    assert not misses, "\n".join(misses)


@pytest.fixture
def performance_output():
    path = Path(os.environ.get("CRM_REPORT_PERFORMANCE_OUTPUT", "crm-report-performance.txt"))
    with path.open("w", encoding="utf-8") as output:
        yield output


async def test_large_report_requests(
    crm_2c_live_client, crm_permission_scenario, performance_output
) -> None:
    permissions = [*SALES_REP_PERMISSION_CODES, *sorted(CRM_2D_PERMISSION_CODES)]
    admin = crm_2c_live_client
    async with aclosing(crm_permission_scenario(admin, permissions=permissions)) as scenario:
        _, clients, members, tenant_id, _, _, _ = await anext(scenario)
        pipeline = (await admin.get(f"{BASE}/pipelines")).json()[0]
        sources = (await admin.get(f"{BASE}/lead-sources")).json()
        owners = (await admin.get(f"{BASE}/owners")).json()
        admin_id = UUID(
            next(owner["id"] for owner in owners if owner["id"] not in members.values())
        )
        rep_id, tenant = UUID(members["single"]), UUID(tenant_id)
        performance_output.write(
            f"Rows per fact table: {FIXTURE_ROWS}. Samples per scenario: {SAMPLES}.\n"
        )
        users = await seed_performance_data(tenant, pipeline, sources, admin_id, rep_id)
        await measure_reports(
            admin,
            clients["single"],
            tenant,
            pipeline["id"],
            {"broad": users[admin_id], "narrow": users[rep_id]},
            performance_output,
        )
