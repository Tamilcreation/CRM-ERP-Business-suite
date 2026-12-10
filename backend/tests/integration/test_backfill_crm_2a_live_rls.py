"""Live PostgreSQL RLS tests for the backfill_crm_2a script (app_runtime).

Verifies that run_backfill establishes a transaction-local tenant context per
organization before tenant-scoped writes (lead sources), commits per organization,
and is idempotent across repeated runs. Runs strictly as app_runtime.
"""

import os
import uuid

import pytest
from app.core.config import get_settings
from app.core.database import dispose_database_engine, get_session_factory, set_tenant_context
from app.core.redis import close_redis_client
from app.main import create_app
from app.modules.crm.models import CrmLeadSource
from app.scripts.backfill_crm_2a import run_backfill
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_LIVE_INFRA_TESTS") != "1",
        reason="RUN_LIVE_INFRA_TESTS != 1; skipping live backfill tests.",
    ),
]

STRONG_PASSWORD = "Enterprise#Pass2026!"
EXPECTED_LEAD_SOURCE_CODES = {"website", "referral", "outbound", "event"}


def _csrf_headers(client: AsyncClient) -> dict[str, str]:
    token = client.cookies.get("bs_csrf_token", "")
    return {"X-CSRF-Token": token}


async def _create_org(client: AsyncClient, *, suffix: str, label: str) -> uuid.UUID:
    slug_label = "-".join(label.strip().lower().split())
    resp = await client.post(
        "/api/v1/organizations",
        json={"name": f"{label} {suffix}", "slug": f"{slug_label}-{suffix}"},
        headers=_csrf_headers(client),
    )
    assert resp.status_code == 201, resp.text
    return uuid.UUID(resp.json()["id"])


async def _active_lead_source_codes(
    session_factory, tenant_id: uuid.UUID
) -> set[str]:
    async with session_factory() as session:
        async with session.begin():
            await set_tenant_context(session, tenant_id)
            rows = (
                await session.execute(
                    select(CrmLeadSource.code).where(
                        CrmLeadSource.tenant_id == tenant_id,
                        CrmLeadSource.deleted_at.is_(None),
                    )
                )
            ).scalars().all()
            return set(rows)


async def _count_lead_source_code(
    session_factory, tenant_id: uuid.UUID, code: str
) -> int:
    async with session_factory() as session:
        async with session.begin():
            await set_tenant_context(session, tenant_id)
            return int(
                (
                    await session.execute(
                        select(func.count()).select_from(CrmLeadSource).where(
                            CrmLeadSource.tenant_id == tenant_id,
                            CrmLeadSource.code == code,
                            CrmLeadSource.deleted_at.is_(None),
                        )
                    )
                ).scalar_one()
            )


async def _soft_delete_lead_sources(session_factory, tenant_id: uuid.UUID) -> None:
    async with session_factory() as session:
        async with session.begin():
            await set_tenant_context(session, tenant_id)
            await session.execute(
                text(
                    "UPDATE crm_lead_sources SET deleted_at = now() "
                    "WHERE tenant_id = :tid AND deleted_at IS NULL"
                ),
                {"tid": str(tenant_id)},
            )


async def test_backfill_crm_2a_lead_sources_per_org_live() -> None:
    """Two existing orgs without lead sources: backfill yields 4 each,
    idempotent, no cross-tenant writes."""
    await dispose_database_engine()
    await close_redis_client()
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    suffix = uuid.uuid4().hex[:8]
    email = f"backfill-{suffix}@example.com"

    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            await client.post(
                "/api/v1/auth/register",
                json={"email": email, "password": STRONG_PASSWORD, "full_name": "Backfill Owner"},
            )
            assert (
                await client.post(
                    "/api/v1/auth/login",
                    json={"email": email, "password": STRONG_PASSWORD},
                )
            ).status_code == 200

            org_a_id = await _create_org(client, suffix=suffix, label="Backfill Org A")
            org_b_id = await _create_org(client, suffix=suffix, label="Backfill Org B")
            assert org_a_id != org_b_id

        session_factory = get_session_factory()

        # Both orgs start without active lead sources (soft-delete the org-creation seeds).
        await _soft_delete_lead_sources(session_factory, org_a_id)
        await _soft_delete_lead_sources(session_factory, org_b_id)
        assert await _active_lead_source_codes(session_factory, org_a_id) == set()
        assert await _active_lead_source_codes(session_factory, org_b_id) == set()

        # First backfill: 4 sources per org.
        totals = await run_backfill(tenant_ids=[org_a_id, org_b_id])
        assert totals["lead_sources_seeded"] == 8
        codes_a = await _active_lead_source_codes(session_factory, org_a_id)
        codes_b = await _active_lead_source_codes(session_factory, org_b_id)
        assert codes_a == EXPECTED_LEAD_SOURCE_CODES
        assert codes_b == EXPECTED_LEAD_SOURCE_CODES

        # Second backfill: idempotent, still 4 each, no duplicates added.
        totals_again = await run_backfill(tenant_ids=[org_a_id, org_b_id])
        assert totals_again["lead_sources_seeded"] == 0
        codes_a = await _active_lead_source_codes(session_factory, org_a_id)
        codes_b = await _active_lead_source_codes(session_factory, org_b_id)
        assert codes_a == EXPECTED_LEAD_SOURCE_CODES
        assert codes_b == EXPECTED_LEAD_SOURCE_CODES

        # No duplicates: each expected code exactly once per org.
        for code in EXPECTED_LEAD_SOURCE_CODES:
            assert await _count_lead_source_code(session_factory, org_a_id, code) == 1
            assert await _count_lead_source_code(session_factory, org_b_id, code) == 1
    finally:
        await close_redis_client()
        await dispose_database_engine()
