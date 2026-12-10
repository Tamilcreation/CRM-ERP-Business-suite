"""Unit tests for transactional idempotency_keys service and Celery cleanup."""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from app.common.models import Base
from app.core.exceptions import AppError, ConflictError
from app.core.idempotency import (
    IdempotencyKey,
    begin_idempotency,
    cleanup_expired_idempotency_keys_for_tenant,
    complete_idempotency,
    compute_idempotency_key_hash,
    compute_request_hash,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


@pytest_asyncio.fixture
async def idem_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_idempotency_replay_mismatch_and_in_progress(
    idem_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant_id = uuid.uuid4()
    actor_id = uuid.uuid4()
    scope = "crm.lead.convert"
    raw_key = "idem-key-123"
    payload = {"create_account": True, "account_name": "Acme"}

    async with idem_session_factory() as db:
        idem_id, replay = await begin_idempotency(
            db,
            tenant_id=tenant_id,
            actor_user_id=actor_id,
            scope=scope,
            raw_key=raw_key,
            payload=payload,
        )
        assert replay is None
        await db.commit()

    # While status == 'in_progress', another request gets 409 Conflict
    async with idem_session_factory() as db:
        with pytest.raises(ConflictError, match="currently in progress"):
            await begin_idempotency(
                db,
                tenant_id=tenant_id,
                actor_user_id=actor_id,
                scope=scope,
                raw_key=raw_key,
                payload=payload,
            )

    # Complete the idempotency record
    async with idem_session_factory() as db:
        await complete_idempotency(
            db,
            idempotency_id=idem_id,
            response_status=200,
            response_body={"lead_id": "abc", "status": "converted"},
        )
        await db.commit()

    # Replay with same payload returns stored response (200)
    async with idem_session_factory() as db:
        replay_id, replay_res = await begin_idempotency(
            db,
            tenant_id=tenant_id,
            actor_user_id=actor_id,
            scope=scope,
            raw_key=raw_key,
            payload=payload,
        )
        assert replay_id == idem_id
        assert replay_res is not None
        assert replay_res.status_code == 200
        assert replay_res.body == {"lead_id": "abc", "status": "converted"}

    # Replay with different payload raises 422
    async with idem_session_factory() as db:
        with pytest.raises(AppError) as exc_info:
            await begin_idempotency(
                db,
                tenant_id=tenant_id,
                actor_user_id=actor_id,
                scope=scope,
                raw_key=raw_key,
                payload={"create_account": True, "account_name": "Different Corp"},
            )
        assert exc_info.value.status_code == 422


@pytest.mark.asyncio
async def test_idempotency_cleanup_deletes_only_expired(
    idem_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant_id = uuid.uuid4()
    actor_id = uuid.uuid4()
    now = datetime.now(UTC)

    async with idem_session_factory() as db:
        db.add_all(
            [
                IdempotencyKey(
                    tenant_id=tenant_id,
                    actor_user_id=actor_id,
                    scope="crm.lead.convert",
                    key_hash=compute_idempotency_key_hash("expired-1"),
                    request_hash=compute_request_hash({"a": 1}),
                    status="completed",
                    response_status=200,
                    response_body={"ok": True},
                    expires_at=now - timedelta(minutes=5),
                ),
                IdempotencyKey(
                    tenant_id=tenant_id,
                    actor_user_id=actor_id,
                    scope="crm.lead.convert",
                    key_hash=compute_idempotency_key_hash("fresh-1"),
                    request_hash=compute_request_hash({"a": 2}),
                    status="completed",
                    response_status=200,
                    response_body={"ok": True},
                    expires_at=now + timedelta(hours=12),
                ),
            ]
        )
        await db.commit()

    async with idem_session_factory() as db:
        deleted = await cleanup_expired_idempotency_keys_for_tenant(
            db,
            tenant_id=tenant_id,
            now=now,
        )
        await db.commit()
        assert deleted == 1

        remaining = list((await db.execute(select(IdempotencyKey))).scalars().all())
        assert len(remaining) == 1
        assert remaining[0].key_hash == compute_idempotency_key_hash("fresh-1")
