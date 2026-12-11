"""Live PostgreSQL RLS tests for the backfill_crm_2b script (app_runtime)."""

import os
import uuid

import pytest
from app.core.config import get_settings
from app.core.database import dispose_database_engine, get_session_factory, set_tenant_context
from app.core.redis import close_redis_client
from app.main import create_app
from app.modules.crm.models import CrmPipeline, CrmPipelineStage
from app.scripts.backfill_crm_2b import run_backfill
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_LIVE_INFRA_TESTS") != "1",
        reason="RUN_LIVE_INFRA_TESTS != 1; skipping live 2B backfill tests.",
    ),
]

STRONG_PASSWORD = "Enterprise#Pass2026!"


def _csrf_headers(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies.get("bs_csrf_token", "")}


async def test_backfill_crm_2b_pipelines_and_permissions_live() -> None:
    """Verify backfill seeds 1 pipeline + 6 stages per org idempotently under FORCE RLS."""
    await dispose_database_engine()
    await close_redis_client()
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    suffix = uuid.uuid4().hex[:8]
    email = f"backfill2b-{suffix}@example.com"

    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            await client.post(
                "/api/v1/auth/register",
                json={"email": email, "password": STRONG_PASSWORD, "full_name": "Backfill 2B"},
            )
            assert (
                await client.post(
                    "/api/v1/auth/login",
                    json={"email": email, "password": STRONG_PASSWORD},
                )
            ).status_code == 200

            org_ids: list[uuid.UUID] = []
            for label in ("alpha", "beta"):
                resp = await client.post(
                    "/api/v1/organizations",
                    json={"name": f"BF2B {label} {suffix}", "slug": f"bf2b-{label}-{suffix}"},
                    headers=_csrf_headers(client),
                )
                assert resp.status_code == 201
                org_ids.append(uuid.UUID(resp.json()["id"]))

        session_factory = get_session_factory()
        for oid in org_ids:
            async with session_factory() as session:
                async with session.begin():
                    await set_tenant_context(session, oid)
                    await session.execute(
                        text(
                            "UPDATE crm_pipeline_stages SET deleted_at = now() "
                            "WHERE tenant_id = :tid AND deleted_at IS NULL"
                        ),
                        {"tid": str(oid)},
                    )
                    await session.execute(
                        text(
                            "UPDATE crm_pipelines SET deleted_at = now() "
                            "WHERE tenant_id = :tid AND deleted_at IS NULL"
                        ),
                        {"tid": str(oid)},
                    )

        first = await run_backfill(tenant_ids=org_ids)
        assert first["pipelines_seeded"] == 2

        for oid in org_ids:
            async with session_factory() as session:
                async with session.begin():
                    await set_tenant_context(session, oid)
                    p_cnt = int(
                        (
                            await session.execute(
                                select(func.count())
                                .select_from(CrmPipeline)
                                .where(
                                    CrmPipeline.tenant_id == oid,
                                    CrmPipeline.deleted_at.is_(None),
                                )
                            )
                        ).scalar_one()
                    )
                    s_cnt = int(
                        (
                            await session.execute(
                                select(func.count())
                                .select_from(CrmPipelineStage)
                                .where(
                                    CrmPipelineStage.tenant_id == oid,
                                    CrmPipelineStage.deleted_at.is_(None),
                                )
                            )
                        ).scalar_one()
                    )
                    assert p_cnt == 1
                    assert s_cnt == 6

        second = await run_backfill(tenant_ids=org_ids)
        assert second["pipelines_seeded"] == 0
        assert second["roles_created"] == 0
        assert second["grants_added"] == 0
    finally:
        await close_redis_client()
        await dispose_database_engine()
