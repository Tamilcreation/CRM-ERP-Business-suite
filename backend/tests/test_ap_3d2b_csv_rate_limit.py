"""Regression tests for Redis rate limiting on AP bills and AP notes CSV exports."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from app.common.models import Base
from app.core.database import get_db_session
from app.main import create_app
from app.modules.audit.models import AuditLog
from app.modules.authentication import rate_limit
from app.modules.authentication.dependencies import (
    TenantPrincipalContext,
    require_active_organization,
)
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.rbac.catalog import ALL_PERMISSIONS
from app.modules.users.models import OrganizationMembership, User
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


class _FakeRedis:
    """Minimal async Redis fake supporting incr/ttl/expire for window rate limits."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.ttls: dict[str, int] = {}

    async def incr(self, key: str) -> int:
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]

    async def ttl(self, key: str) -> int:
        return self.ttls.get(key, -1)

    async def expire(self, key: str, seconds: int) -> bool:
        self.ttls[key] = seconds
        return True


async def _make_env() -> dict[str, Any]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    all_perms = frozenset(p.code for p in ALL_PERMISSIONS)

    async with factory.begin() as db:
        u1 = User(id=uuid.uuid4(), email="u1@ap-rl.example.com", password_hash="$x")
        u2 = User(id=uuid.uuid4(), email="u2@ap-rl.example.com", password_hash="$x")
        org1 = Organization(id=uuid.uuid4(), name="Org 1", slug=f"o1-{uuid.uuid4().hex[:6]}")
        org2 = Organization(id=uuid.uuid4(), name="Org 2", slug=f"o2-{uuid.uuid4().hex[:6]}")
        db.add_all([u1, u2, org1, org2])
        await db.flush()
        db.add_all(
            [
                OrganizationSetting(tenant_id=org1.id, default_currency="INR", timezone="UTC"),
                OrganizationSetting(tenant_id=org2.id, default_currency="INR", timezone="UTC"),
            ]
        )
        m1_o1 = OrganizationMembership(tenant_id=org1.id, user_id=u1.id, status="active")
        m2_o1 = OrganizationMembership(tenant_id=org1.id, user_id=u2.id, status="active")
        m1_o2 = OrganizationMembership(tenant_id=org2.id, user_id=u1.id, status="active")
        db.add_all([m1_o1, m2_o1, m1_o2])
        await db.flush()

    def _principal(
        u: User, org_id: uuid.UUID, m_id: uuid.UUID, perms: frozenset[str]
    ) -> TenantPrincipalContext:
        return TenantPrincipalContext(
            user_id=u.id,
            email=u.email,
            session_id=uuid.uuid4(),
            active_organization_id=org_id,
            membership_id=m_id,
            permissions=perms,
        )

    return {
        "engine": engine,
        "factory": factory,
        "u1_org1": _principal(u1, org1.id, m1_o1.id, all_perms),
        "u2_org1": _principal(u2, org1.id, m2_o1.id, all_perms),
        "u1_org2": _principal(u1, org2.id, m1_o2.id, all_perms),
        "u1_org1_no_export": _principal(
            u1,
            org1.id,
            m1_o1.id,
            frozenset({"finance:ap_bills:read", "finance:ap_notes:read"}),
        ),
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("path", "audit_action", "key_prefix"),
    [
        ("/api/v1/finance/bills/export", "finance.ap_bills.exported", "ratelimit:ap_bills_export"),
        (
            "/api/v1/finance/ap-notes/export",
            "finance.ap_notes.exported",
            "ratelimit:ap_notes_export",
        ),
    ],
)
async def test_ap_csv_export_redis_rate_limit_isolation_and_audit(
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    audit_action: str,
    key_prefix: str,
) -> None:
    fake_redis = _FakeRedis()
    monkeypatch.setattr(rate_limit, "get_redis_client", lambda: fake_redis)
    rate_limit.reset_local_rate_limits()

    env = await _make_env()
    factory: async_sessionmaker[AsyncSession] = env["factory"]
    current_principal: dict[str, TenantPrincipalContext] = {"value": env["u1_org1"]}

    app = create_app()

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session
            await session.commit()

    async def _override_principal() -> TenantPrincipalContext:
        return current_principal["value"]

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[require_active_organization] = _override_principal

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Unauthorized caller gets 403 and does NOT consume the Redis bucket or write audit.
            current_principal["value"] = env["u1_org1_no_export"]
            r403 = await client.get(path)
            assert r403.status_code == 403
            assert fake_redis.counts == {}

            # 2. First 10 exports succeed for u1 in org1.
            current_principal["value"] = env["u1_org1"]
            for _ in range(10):
                ok = await client.get(path)
                assert ok.status_code == 200, ok.text

            u1_o1_key = (
                f"{key_prefix}:{env['u1_org1'].active_organization_id}:{env['u1_org1'].user_id}"
            )
            assert fake_redis.counts.get(u1_o1_key) == 10
            assert fake_redis.ttls.get(u1_o1_key) == 300

            # 3. 11th request returns 429 with rate_limit_exceeded & retry_after_seconds.
            r429 = await client.get(path)
            assert r429.status_code == 429, r429.text
            body = r429.json()
            assert body["error"]["code"] == "rate_limit_exceeded"
            assert body["error"]["details"]["retry_after_seconds"] >= 1

            # 4. Different user in SAME org is NOT blocked.
            current_principal["value"] = env["u2_org1"]
            ok_u2 = await client.get(path)
            assert ok_u2.status_code == 200, ok_u2.text

            # 5. SAME user in DIFFERENT org is NOT blocked.
            current_principal["value"] = env["u1_org2"]
            ok_o2 = await client.get(path)
            assert ok_o2.status_code == 200, ok_o2.text

        # 6. Only successful exports wrote audit rows (10 u1/org1, 1 u2/org1, 0 for 403/429).
        async with factory() as db:
            org1_audit_count = await db.scalar(
                select(func.count(AuditLog.id)).where(
                    AuditLog.tenant_id == env["u1_org1"].active_organization_id,
                    AuditLog.action == audit_action,
                )
            )
            org2_audit_count = await db.scalar(
                select(func.count(AuditLog.id)).where(
                    AuditLog.tenant_id == env["u1_org2"].active_organization_id,
                    AuditLog.action == audit_action,
                )
            )
        assert org1_audit_count == 11
        assert org2_audit_count == 1
    finally:
        await env["engine"].dispose()
