"""Live PostgreSQL test confirming all 3 CRM export routes persist audit rows across sessions.

Executed only when RUN_LIVE_INFRA_TESTS=1 against an isolated PostgreSQL instance.
Connects strictly as `app_runtime` (NOBYPASSRLS).
"""

from __future__ import annotations

import os
import uuid
from datetime import date, timedelta

import pytest
from app.core.config import get_settings
from app.core.database import get_db_session, set_tenant_context
from app.core.db_target_guard import is_target_guard_required, verify_async_connection_target
from app.core.redis import close_redis_client
from app.main import create_app
from app.modules.audit.models import AuditLog
from app.modules.authentication.dependencies import (
    TenantPrincipalContext,
    require_active_organization,
)
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.rbac.catalog import ALL_PERMISSIONS
from app.modules.users.models import OrganizationMembership, User
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_INFRA_TESTS") != "1",
    reason="Set RUN_LIVE_INFRA_TESTS=1 to run live CRM export audit tests.",
)


@pytest.mark.asyncio
async def test_crm_exports_commit_audit_rows_visible_in_new_session() -> None:
    url = get_settings().sqlalchemy_database_url
    engine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        await close_redis_client()
        org_id = uuid.uuid4()
        async with factory.begin() as db:
            if is_target_guard_required():
                await verify_async_connection_target(await db.connection(), role_kind="runtime")
            await set_tenant_context(db, org_id)
            u = User(
                id=uuid.uuid4(),
                email=f"crm-exp-{uuid.uuid4().hex[:6]}@live.local",
                password_hash="$x",
                status="active",
                is_email_verified=True,
            )
            org = Organization(
                id=org_id,
                name="CRM Export Audit Org",
                slug=f"crm-exp-{uuid.uuid4().hex[:8]}",
                status="active",
            )
            db.add_all([u, org])
            await db.flush()
            db.add(OrganizationSetting(tenant_id=org.id, default_currency="USD"))
            m = OrganizationMembership(tenant_id=org.id, user_id=u.id, status="active")
            db.add(m)
            await db.flush()
            principal = TenantPrincipalContext(
                user_id=u.id,
                email=u.email,
                session_id=uuid.uuid4(),
                active_organization_id=org.id,
                membership_id=m.id,
                permissions=frozenset(spec.code for spec in ALL_PERMISSIONS),
            )

        app = create_app()

        async def _override_session():  # type: ignore[no-untyped-def]
            async with factory() as s:
                await set_tenant_context(s, org_id)
                try:
                    yield s
                except Exception:
                    await s.rollback()
                    raise

        async def _override_org() -> TenantPrincipalContext:
            return principal

        app.dependency_overrides[get_db_session] = _override_session
        app.dependency_overrides[require_active_organization] = _override_org

        today = date.today()
        start_s = (today - timedelta(days=7)).isoformat()
        end_s = today.isoformat()
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                r1 = await client.get("/api/v1/crm/leads/export")
                assert r1.status_code == 200, r1.text

                r2 = await client.get("/api/v1/crm/deals/export")
                assert r2.status_code == 200, r2.text

                r3 = await client.get(
                    "/api/v1/crm/reports/overview/export",
                    params={"start_date": start_s, "end_date_exclusive": end_s},
                )
                assert r3.status_code == 200, r3.text
        finally:
            app.dependency_overrides.clear()

        # Verify all 3 audit rows persisted from a BRAND-NEW session!
        async with factory() as verify_db:
            await set_tenant_context(verify_db, org_id)
            actions = set(
                (
                    await verify_db.execute(
                        select(AuditLog.action).where(AuditLog.tenant_id == org_id)
                    )
                )
                .scalars()
                .all()
            )
            assert "crm.lead.exported" in actions
            assert "crm.deal.exported" in actions
            assert "crm.report.exported" in actions
    finally:
        await close_redis_client()
        await engine.dispose()
