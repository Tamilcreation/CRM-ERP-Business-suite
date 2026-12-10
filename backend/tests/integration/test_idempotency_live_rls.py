"""Live PostgreSQL RLS tests for idempotency_keys executed as app_runtime."""

import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from app.core.config import get_settings
from app.core.database import dispose_database_engine, get_session_factory, set_tenant_context
from app.core.exceptions import AppError, ConflictError
from app.core.idempotency import (
    IdempotencyKey,
    begin_idempotency,
    cleanup_expired_idempotency_keys_for_tenant,
    complete_idempotency,
)
from app.core.redis import close_redis_client
from app.main import create_app
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_LIVE_INFRA_TESTS") != "1",
        reason="RUN_LIVE_INFRA_TESTS != 1; skipping live idempotency RLS tests.",
    ),
]


async def test_idempotency_live_rls_replay_mismatch_in_progress_and_cleanup() -> None:
    """Verify idempotency_keys FORCE RLS, replay (200), 422, 409, and cleanup as app_runtime."""
    await dispose_database_engine()
    await close_redis_client()
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    suffix = uuid.uuid4().hex[:8]
    email = f"idem-live-{suffix}@example.com"
    pw = "Enterprise#Pass2026!"

    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            reg = await client.post(
                "/api/v1/auth/register",
                json={"email": email, "password": pw, "full_name": "Idem Live"},
            )
            assert reg.status_code == 201
            actor_id = uuid.UUID(reg.json()["id"])

            await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
            csrf = {"X-CSRF-Token": client.cookies.get("bs_csrf_token", "")}

            org_a = await client.post(
                "/api/v1/organizations",
                json={"name": "Idem A", "slug": f"idem-a-{suffix}"},
                headers=csrf,
            )
            org_b = await client.post(
                "/api/v1/organizations",
                json={"name": "Idem B", "slug": f"idem-b-{suffix}"},
                headers=csrf,
            )
            org_a_id = uuid.UUID(org_a.json()["id"])
            org_b_id = uuid.UUID(org_b.json()["id"])

        session_factory = get_session_factory()

        # Without tenant context, RLS fails closed (0 rows)
        async with session_factory() as db:
            rows = list((await db.execute(select(IdempotencyKey))).scalars().all())
            assert rows == []

        # Create in_progress row in Org A
        async with session_factory() as db:
            async with db.begin():
                await set_tenant_context(db, org_a_id)
                idem_id, replay = await begin_idempotency(
                    db,
                    tenant_id=org_a_id,
                    actor_user_id=actor_id,
                    scope="crm.lead.convert",
                    raw_key="live-key-1",
                    payload={"account": "Acme"},
                )
                assert replay is None

        # Concurrent/in-progress call in Org A raises 409
        async with session_factory() as db:
            async with db.begin():
                await set_tenant_context(db, org_a_id)
                with pytest.raises(ConflictError):
                    await begin_idempotency(
                        db,
                        tenant_id=org_a_id,
                        actor_user_id=actor_id,
                        scope="crm.lead.convert",
                        raw_key="live-key-1",
                        payload={"account": "Acme"},
                    )

        # Same key in Org B is completely isolated and succeeds independently
        async with session_factory() as db:
            async with db.begin():
                await set_tenant_context(db, org_b_id)
                assert (await db.execute(select(IdempotencyKey))).scalars().all() == []
                idem_b_id, replay_b = await begin_idempotency(
                    db,
                    tenant_id=org_b_id,
                    actor_user_id=actor_id,
                    scope="crm.lead.convert",
                    raw_key="live-key-1",
                    payload={"account": "Beta"},
                )
                assert replay_b is None
                assert idem_b_id != idem_id

        # Complete Org A record, then test replay (200) and mismatch (422)
        async with session_factory() as db:
            async with db.begin():
                await set_tenant_context(db, org_a_id)
                await complete_idempotency(
                    db,
                    idempotency_id=idem_id,
                    response_status=200,
                    response_body={"converted": True},
                )

        async with session_factory() as db:
            async with db.begin():
                await set_tenant_context(db, org_a_id)
                _, replay_hit = await begin_idempotency(
                    db,
                    tenant_id=org_a_id,
                    actor_user_id=actor_id,
                    scope="crm.lead.convert",
                    raw_key="live-key-1",
                    payload={"account": "Acme"},
                )
                assert replay_hit is not None
                assert replay_hit.status_code == 200
                assert replay_hit.body == {"converted": True}

                with pytest.raises(AppError) as mismatch_exc:
                    await begin_idempotency(
                        db,
                        tenant_id=org_a_id,
                        actor_user_id=actor_id,
                        scope="crm.lead.convert",
                        raw_key="live-key-1",
                        payload={"account": "Evil"},
                    )
                assert mismatch_exc.value.status_code == 422

                # Force expiry and verify cleanup deletes Org A expired row without affecting Org B
                await db.execute(
                    text("UPDATE idempotency_keys SET expires_at = :exp WHERE id = :id"),
                    {"exp": datetime.now(UTC) - timedelta(minutes=1), "id": str(idem_id)},
                )
                deleted = await cleanup_expired_idempotency_keys_for_tenant(
                    db,
                    tenant_id=org_a_id,
                )
                assert deleted == 1
    finally:
        await close_redis_client()
        await dispose_database_engine()
