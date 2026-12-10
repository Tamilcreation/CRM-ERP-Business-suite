"""Live PostgreSQL RLS, immutability, RBAC, and multi-tenancy tests for Phase 1.

Executed when RUN_LIVE_INFRA_TESTS=1 against PostgreSQL 16 + Redis 7 after running
all Alembic migrations up to Phase 1 head (`20261210_0007`).
All runtime assertions execute strictly under the least-privileged `app_runtime` role.
"""

import asyncio
import os
import uuid
from contextlib import suppress

import pytest
from app.core.config import get_settings
from app.core.database import (
    dispose_database_engine,
    get_session_factory,
    set_tenant_context,
)
from app.core.email import clear_sent_invitation_emails, get_sent_invitation_emails
from app.core.redis import close_redis_client, get_redis_client
from app.core.security import decode_jwt_token
from app.main import create_app
from app.modules.rbac.catalog import PHASE1_PERMISSIONS
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_LIVE_INFRA_TESTS") != "1",
        reason="RUN_LIVE_INFRA_TESTS != 1; skipping live Phase 1 PostgreSQL/RLS tests.",
    ),
]

STRONG_PASSWORD = "Enterprise#Pass2026!"

EXPECTED_PHASE1_TABLES = {
    "organizations",
    "organization_settings",
    "branches",
    "users",
    "user_profiles",
    "organization_memberships",
    "organization_invitations",
    "auth_sessions",
    "permissions",
    "roles",
    "role_permissions",
    "membership_role_assignments",
    "audit_logs",
}

FORCE_RLS_TABLES = {
    "organizations",
    "organization_settings",
    "branches",
    "organization_memberships",
    "organization_invitations",
    "roles",
    "role_permissions",
    "membership_role_assignments",
    "audit_logs",
}


def _csrf_headers(client: AsyncClient) -> dict[str, str]:
    token = client.cookies.get("bs_csrf_token", "")
    return {"X-CSRF-Token": token}


async def test_phase1_schema_ownership_rls_and_immutability_as_app_runtime() -> None:
    """Verify table ownership, FORCE RLS flags, permissions lock, and audit immutability."""
    from psycopg.errors import InsufficientPrivilege

    get_settings.cache_clear()
    await dispose_database_engine()
    try:
        session_factory = get_session_factory()
        async with session_factory() as session:
            async with session.begin():
                role_name = (await session.execute(text("SELECT current_user"))).scalar_one()
                assert role_name == "app_runtime"

                table_rows = (
                    await session.execute(
                        text(
                            """
                            SELECT c.relname, pg_get_userbyid(c.relowner) AS owner,
                                   c.relrowsecurity, c.relforcerowsecurity
                            FROM pg_class c
                            JOIN pg_namespace n ON n.oid = c.relnamespace
                            WHERE n.nspname = 'public' AND c.relkind = 'r'
                            """
                        )
                    )
                ).all()
                by_name = {row[0]: (row[1], row[2], row[3]) for row in table_rows}

                for table in EXPECTED_PHASE1_TABLES:
                    assert table in by_name, f"Missing Phase 1 table: {table}"
                    owner, _, _ = by_name[table]
                    assert owner == "db_migrator", (
                        f"{table} owned by {owner}, expected db_migrator"
                    )

                for rls_table in FORCE_RLS_TABLES:
                    _, rls_enabled, force_rls = by_name[rls_table]
                    assert rls_enabled is True, f"RLS disabled on {rls_table}"
                    assert force_rls is True, f"FORCE RLS missing on {rls_table}"

                perm_count = (
                    await session.execute(text("SELECT count(*) FROM permissions"))
                ).scalar_one()
                assert int(perm_count) >= len(PHASE1_PERMISSIONS)

                # app_runtime must NOT be able to insert into global permissions catalog
                with pytest.raises(ProgrammingError) as perm_exc:
                    async with session.begin_nested():
                        await session.execute(
                            text(
                                "INSERT INTO permissions (id, code, module, resource, action, "
                                "description) VALUES (:id, 'x:y:z', 'x', 'y', 'z', 'tamper')"
                            ),
                            {"id": uuid.uuid4()},
                        )
                assert isinstance(perm_exc.value.orig, InsufficientPrivilege)

                # Fail-closed check: no tenant context returns zero rows across RLS tables
                for empty_check_table in ("organizations", "branches", "roles", "audit_logs"):
                    count = (
                        await session.execute(
                            text(f"SELECT count(*) FROM {empty_check_table}")  # noqa: S608
                        )
                    ).scalar_one()
                    assert int(count) == 0
    finally:
        await dispose_database_engine()


async def test_phase1_end_to_end_api_rls_isolation_and_audit_immutability() -> None:
    """Run full Phase 1 API workflows against live PostgreSQL RLS (`app_runtime`) and Redis."""
    from psycopg.errors import InsufficientPrivilege

    get_settings.cache_clear()
    await dispose_database_engine()
    suffix = uuid.uuid4().hex[:8]
    owner_email = f"owner-{suffix}@acme.example.com"
    member_email = f"member-{suffix}@beta.example.com"

    app = create_app()
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            reg_a = await client.post(
                "/api/v1/auth/register",
                json={"email": owner_email, "password": STRONG_PASSWORD, "full_name": "Live Owner"},
            )
            assert reg_a.status_code == 201, reg_a.text

            login_a = await client.post(
                "/api/v1/auth/login",
                json={"email": owner_email, "password": STRONG_PASSWORD},
            )
            assert login_a.status_code == 200, login_a.text

            # CSRF required on writes
            no_csrf = await client.post(
                "/api/v1/organizations",
                json={"name": f"Live Alpha {suffix}", "slug": f"live-alpha-{suffix}"},
            )
            assert no_csrf.status_code == 403

            org_a = await client.post(
                "/api/v1/organizations",
                json={"name": f"Live Alpha {suffix}", "slug": f"live-alpha-{suffix}"},
                headers=_csrf_headers(client),
            )
            assert org_a.status_code == 201, org_a.text
            org_a_id = uuid.UUID(org_a.json()["id"])

            branch_a = await client.post(
                "/api/v1/organizations/current/branches",
                json={"code": f"A-{suffix[:4]}", "name": "Live Alpha HQ"},
                headers=_csrf_headers(client),
            )
            assert branch_a.status_code == 201, branch_a.text

            org_b = await client.post(
                "/api/v1/organizations",
                json={"name": f"Live Beta {suffix}", "slug": f"live-beta-{suffix}"},
                headers=_csrf_headers(client),
            )
            assert org_b.status_code == 201, org_b.text
            org_b_id = uuid.UUID(org_b.json()["id"])

            # Direct PostgreSQL RLS verification: under Org Beta context, Org Alpha branch invisible
            session_factory = get_session_factory()
            async with session_factory() as db:
                async with db.begin():
                    await set_tenant_context(db, org_b_id)
                    visible_branches = (
                        await db.execute(text("SELECT name FROM branches"))
                    ).scalars().all()
                    assert "Live Alpha HQ" not in visible_branches

                    # Audit log must be immutable (REVOKE + trigger) even with valid tenant context
                    audit_id = (
                        await db.execute(text("SELECT id FROM audit_logs LIMIT 1"))
                    ).scalar_one()

                    with pytest.raises(ProgrammingError) as update_exc:
                        async with db.begin_nested():
                            await db.execute(
                                text("UPDATE audit_logs SET action = 'tampered' WHERE id = :id"),
                                {"id": audit_id},
                            )
                    assert isinstance(update_exc.value.orig, InsufficientPrivilege)

                    with pytest.raises(ProgrammingError) as delete_exc:
                        async with db.begin_nested():
                            await db.execute(
                                text("DELETE FROM audit_logs WHERE id = :id"),
                                {"id": audit_id},
                            )
                    assert isinstance(delete_exc.value.orig, InsufficientPrivilege)

            # Invite User B into Org Beta
            clear_sent_invitation_emails()
            invite = await client.post(
                "/api/v1/invitations",
                json={"email": member_email},
                headers=_csrf_headers(client),
            )
            assert invite.status_code == 201, invite.text
            assert "invite_token" not in invite.json()
            assert invite.json()["delivery_status"] == "sent"
            invite_token = get_sent_invitation_emails()[-1].invite_token

            # User B session cannot access Org Alpha via X-Tenant-ID or organization switching
            client.cookies.clear()
            reg_b = await client.post(
                "/api/v1/auth/register",
                json={
                    "email": member_email,
                    "password": STRONG_PASSWORD,
                    "full_name": "Live Member",
                },
            )
            assert reg_b.status_code == 201, reg_b.text
            login_b = await client.post(
                "/api/v1/auth/login",
                json={"email": member_email, "password": STRONG_PASSWORD},
            )
            assert login_b.status_code == 200, login_b.text

            spoof = await client.get(
                "/api/v1/organizations/current",
                headers={"X-Tenant-ID": str(org_a_id)},
            )
            assert spoof.status_code == 403

            bad_switch = await client.post(
                "/api/v1/auth/switch-organization",
                json={"organization_id": str(org_a_id)},
                headers=_csrf_headers(client),
            )
            assert bad_switch.status_code == 403

            accept = await client.post(
                "/api/v1/invitations/accept",
                json={"token": invite_token},
                headers=_csrf_headers(client),
            )
            assert accept.status_code == 200, accept.text

            good_switch = await client.post(
                "/api/v1/auth/switch-organization",
                json={"organization_id": str(org_b_id)},
                headers=_csrf_headers(client),
            )
            assert good_switch.status_code == 200, good_switch.text

            # Member role cannot read audit logs
            denied_audit = await client.get("/api/v1/audit-logs")
            assert denied_audit.status_code == 403

            # Refresh token rotation + reuse family revocation
            old_refresh = client.cookies.get("bs_refresh_token")
            assert old_refresh
            rotated = await client.post("/api/v1/auth/refresh", headers=_csrf_headers(client))
            assert rotated.status_code == 200
            client.cookies.set("bs_refresh_token", old_refresh)
            reused = await client.post("/api/v1/auth/refresh", headers=_csrf_headers(client))
            assert reused.status_code == 401
    finally:
        await close_redis_client()
        await dispose_database_engine()


async def test_phase1_live_concurrency_refresh_invitation_and_last_admin_locks() -> None:
    """Verify PostgreSQL row locks prevent concurrent refresh, invite, and lockout races."""
    get_settings.cache_clear()
    await dispose_database_engine()
    suffix = uuid.uuid4().hex[:8]
    owner_email = f"conc-owner-{suffix}@acme.example.com"
    second_admin_email = f"conc-admin2-{suffix}@acme.example.com"
    invitee_email = f"conc-invitee-{suffix}@acme.example.com"

    app = create_app()
    transport = ASGITransport(app=app)
    try:
        async with (
            AsyncClient(transport=transport, base_url="http://testserver") as c1,
            AsyncClient(transport=transport, base_url="http://testserver") as c2,
        ):
            # Register & login owner
            await c1.post(
                "/api/v1/auth/register",
                json={"email": owner_email, "password": STRONG_PASSWORD, "full_name": "Conc Owner"},
            )
            login1 = await c1.post(
                "/api/v1/auth/login",
                json={"email": owner_email, "password": STRONG_PASSWORD},
            )
            assert login1.status_code == 200

            # SESS-01 / Task 1: Fire two concurrent refresh calls with the exact same cookies
            session_id = uuid.UUID(str(login1.json()["session_id"]))
            initial_refresh = c1.cookies.get("bs_refresh_token")
            assert initial_refresh
            initial_jti = str(decode_jwt_token(initial_refresh, expected_type="refresh")["jti"])

            c2.cookies.update(c1.cookies)
            r1, r2 = await asyncio.gather(
                c1.post("/api/v1/auth/refresh", headers=_csrf_headers(c1)),
                c2.post("/api/v1/auth/refresh", headers=_csrf_headers(c2)),
            )
            statuses = sorted([r1.status_code, r2.status_code])
            assert statuses in ([200, 401], [401, 401]), (
                f"Unexpected concurrent refresh: {statuses}"
            )

            # Inspect final auth_sessions state directly in PostgreSQL:
            # 1) Never minted two distinct live replacement tokens
            # 2) Zero-tolerance family revocation invalidated session on concurrent stale reuse
            session_factory = get_session_factory()
            async with session_factory() as db:
                db_row = (
                    await db.execute(
                        text(
                            "SELECT previous_refresh_jti, current_refresh_jti, revoked_at, "
                            "revoke_reason FROM auth_sessions WHERE id = :sid"
                        ),
                        {"sid": session_id},
                    )
                ).one()
                assert db_row[0] == initial_jti
                assert db_row[1] != initial_jti
                assert db_row[2] is not None
                assert db_row[3] == "refresh_token_reuse_detected"

            winner_client = c1 if r1.status_code == 200 else (c2 if r2.status_code == 200 else None)
            if winner_client is not None:
                winner_check = await winner_client.get("/api/v1/auth/me")
                assert winner_check.status_code == 401

            # Also verify completed sequential rotation remains valid until old token is replayed
            c1.cookies.clear()
            seq_login = await c1.post(
                "/api/v1/auth/login",
                json={"email": owner_email, "password": STRONG_PASSWORD},
            )
            assert seq_login.status_code == 200
            seq_old_refresh = c1.cookies.get("bs_refresh_token")
            assert seq_old_refresh
            seq_rot = await c1.post("/api/v1/auth/refresh", headers=_csrf_headers(c1))
            assert seq_rot.status_code == 200
            assert (await c1.get("/api/v1/auth/me")).status_code == 200

            c1.cookies.set("bs_refresh_token", seq_old_refresh)
            seq_replay = await c1.post("/api/v1/auth/refresh", headers=_csrf_headers(c1))
            assert seq_replay.status_code == 401

            # Fresh login for invitation & admin concurrency checks
            c1.cookies.clear()
            c2.cookies.clear()
            login_fresh = await c1.post(
                "/api/v1/auth/login",
                json={"email": owner_email, "password": STRONG_PASSWORD},
            )
            assert login_fresh.status_code == 200
            org = await c1.post(
                "/api/v1/organizations",
                json={"name": f"Conc Org {suffix}", "slug": f"conc-org-{suffix}"},
                headers=_csrf_headers(c1),
            )
            assert org.status_code == 201
            org_id = org.json()["id"]

            roles_resp = await c1.get("/api/v1/roles")
            admin_role_id = next(
                r["id"] for r in roles_resp.json()["items"] if r["slug"] == "organization_admin"
            )

            # INV-01: Duplicate pending invite rejected (409) by partial unique index
            clear_sent_invitation_emails()
            inv_ok = await c1.post(
                "/api/v1/invitations",
                json={"email": invitee_email},
                headers=_csrf_headers(c1),
            )
            assert inv_ok.status_code == 201
            assert "invite_token" not in inv_ok.json()
            invite_token = get_sent_invitation_emails()[-1].invite_token
            inv_dup = await c1.post(
                "/api/v1/invitations",
                json={"email": invitee_email},
                headers=_csrf_headers(c1),
            )
            assert inv_dup.status_code == 409

            # Concurrent accept_invitation by two sessions for invitee: at most one succeeds
            await c2.post(
                "/api/v1/auth/register",
                json={
                    "email": invitee_email,
                    "password": STRONG_PASSWORD,
                    "full_name": "Conc Invitee",
                },
            )
            await c2.post(
                "/api/v1/auth/login",
                json={"email": invitee_email, "password": STRONG_PASSWORD},
            )
            async with AsyncClient(transport=transport, base_url="http://testserver") as c2_dup:
                c2_dup.cookies.update(c2.cookies)
                acc1, acc2 = await asyncio.gather(
                    c2.post(
                        "/api/v1/invitations/accept",
                        json={"token": invite_token},
                        headers=_csrf_headers(c2),
                    ),
                    c2_dup.post(
                        "/api/v1/invitations/accept",
                        json={"token": invite_token},
                        headers=_csrf_headers(c2_dup),
                    ),
                )
            acc_statuses = sorted([acc1.status_code, acc2.status_code])
            assert acc_statuses[0] == 200 and acc_statuses[1] in (404, 409)

            # RBAC-02: Add second Organization Admin and test concurrent mutual suspension
            clear_sent_invitation_emails()
            inv_a2 = await c1.post(
                "/api/v1/invitations",
                json={"email": second_admin_email, "role_id": admin_role_id},
                headers=_csrf_headers(c1),
            )
            assert inv_a2.status_code == 201
            assert "invite_token" not in inv_a2.json()
            inv_a2_token = get_sent_invitation_emails()[-1].invite_token

            c2.cookies.clear()
            await c2.post(
                "/api/v1/auth/register",
                json={
                    "email": second_admin_email,
                    "password": STRONG_PASSWORD,
                    "full_name": "Admin Two",
                },
            )
            await c2.post(
                "/api/v1/auth/login",
                json={"email": second_admin_email, "password": STRONG_PASSWORD},
            )
            acc_a2 = await c2.post(
                "/api/v1/invitations/accept",
                json={"token": inv_a2_token},
                headers=_csrf_headers(c2),
            )
            assert acc_a2.status_code == 200
            admin2_membership_id = acc_a2.json()["membership_id"]
            await c2.post(
                "/api/v1/auth/switch-organization",
                json={"organization_id": org_id},
                headers=_csrf_headers(c2),
            )

            members_list = await c1.get("/api/v1/memberships")
            admin1_membership_id = next(
                m["id"] for m in members_list.json()["items"] if m["email"] == owner_email
            )

            # Two admins try to suspend each other at the exact same instant -> at least 1 remains!
            sus1, sus2 = await asyncio.gather(
                c1.patch(
                    f"/api/v1/memberships/{admin2_membership_id}",
                    json={"status": "suspended"},
                    headers=_csrf_headers(c1),
                ),
                c2.patch(
                    f"/api/v1/memberships/{admin1_membership_id}",
                    json={"status": "suspended"},
                    headers=_csrf_headers(c2),
                ),
            )
            sus_statuses = sorted([sus1.status_code, sus2.status_code])
            assert sus_statuses == [200, 400] or sus_statuses == [200, 403], (
                f"Concurrent admin suspension violated last-admin lock: {sus_statuses}"
            )
    finally:
        await close_redis_client()
        await dispose_database_engine()


async def test_phase1_live_inv02_rate_limit_role_preservation_suspended_org_and_replay() -> None:
    """INV-02 live test: Redis 429 rate limit, role merge, suspended org, and replay checks."""
    get_settings.cache_clear()
    await dispose_database_engine()
    suffix = uuid.uuid4().hex[:8]
    owner_email = f"inv02-live-owner-{suffix}@acme.example.com"
    member_email = f"inv02-live-member-{suffix}@acme.example.com"

    app = create_app()
    transport = ASGITransport(app=app)
    try:
        # Reset live Redis invitation rate-limit keys before testing threshold deterministically
        redis_client = get_redis_client()
        existing_keys = await redis_client.keys("ratelimit:invite_accept:*")
        if existing_keys:
            await redis_client.delete(*existing_keys)

        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            await client.post(
                "/api/v1/auth/register",
                json={"email": owner_email, "password": STRONG_PASSWORD, "full_name": "INV2 Owner"},
            )
            await client.post(
                "/api/v1/auth/login",
                json={"email": owner_email, "password": STRONG_PASSWORD},
            )
            org = await client.post(
                "/api/v1/organizations",
                json={"name": f"INV2 Live {suffix}", "slug": f"inv2-live-{suffix}"},
                headers=_csrf_headers(client),
            )
            assert org.status_code == 201
            org_id = uuid.UUID(org.json()["id"])

            role_a = await client.post(
                "/api/v1/roles",
                json={
                    "name": "Live Role A",
                    "slug": f"live-a-{suffix}",
                    "permission_codes": ["organizations:branches:read"],
                },
                headers=_csrf_headers(client),
            )
            assert role_a.status_code == 201
            role_a_id = role_a.json()["id"]

            clear_sent_invitation_emails()
            inv_a = await client.post(
                "/api/v1/invitations",
                json={"email": member_email, "role_id": role_a_id},
                headers=_csrf_headers(client),
            )
            assert inv_a.status_code == 201
            assert "invite_token" not in inv_a.json()
            token_a = get_sent_invitation_emails()[-1].invite_token

            client.cookies.clear()
            await client.post(
                "/api/v1/auth/register",
                json={
                    "email": member_email,
                    "password": STRONG_PASSWORD,
                    "full_name": "INV2 Member",
                },
            )
            await client.post(
                "/api/v1/auth/login",
                json={"email": member_email, "password": STRONG_PASSWORD},
            )
            acc_a = await client.post(
                "/api/v1/invitations/accept",
                json={"token": token_a},
                headers=_csrf_headers(client),
            )
            assert acc_a.status_code == 200
            member_membership_id = acc_a.json()["membership_id"]

            # Accepted token replay must fail
            replay_a = await client.post(
                "/api/v1/invitations/accept",
                json={"token": token_a},
                headers=_csrf_headers(client),
            )
            assert replay_a.status_code == 404

            # Suspend member and organization, re-invite -> suspended org rejects (403)
            client.cookies.clear()
            await client.post(
                "/api/v1/auth/login",
                json={"email": owner_email, "password": STRONG_PASSWORD},
            )
            await client.patch(
                f"/api/v1/memberships/{member_membership_id}",
                json={"status": "suspended"},
                headers=_csrf_headers(client),
            )
            clear_sent_invitation_emails()
            inv_default = await client.post(
                "/api/v1/invitations",
                json={"email": member_email},
                headers=_csrf_headers(client),
            )
            assert inv_default.status_code == 201
            assert "invite_token" not in inv_default.json()
            token_default = get_sent_invitation_emails()[-1].invite_token

            session_factory = get_session_factory()
            async with session_factory() as db:
                async with db.begin():
                    await set_tenant_context(db, org_id)
                    suspended_row = await db.execute(
                        text("UPDATE organizations SET status = 'suspended' WHERE id = :oid"),
                        {"oid": org_id},
                    )
                    assert suspended_row.rowcount == 1

            client.cookies.clear()
            await client.post(
                "/api/v1/auth/login",
                json={"email": member_email, "password": STRONG_PASSWORD},
            )
            blocked = await client.post(
                "/api/v1/invitations/accept",
                json={"token": token_default},
                headers=_csrf_headers(client),
            )
            assert blocked.status_code == 403

            # Reactivate the organization under a derived tenant context. FORCE RLS also
            # applies to the table owner, so an unscoped UPDATE (even as db_migrator) would
            # silently match zero rows and leave the organization suspended.
            settings = get_settings()
            session_factory = get_session_factory()
            async with session_factory() as db:
                async with db.begin():
                    await set_tenant_context(db, org_id)
                    restored = await db.execute(
                        text("UPDATE organizations SET status = 'active' WHERE id = :oid"),
                        {"oid": org_id},
                    )
                    assert restored.rowcount == 1

            acc_default = await client.post(
                "/api/v1/invitations/accept",
                json={"token": token_default},
                headers=_csrf_headers(client),
            )
            assert acc_default.status_code == 200
            sw = await client.post(
                "/api/v1/auth/switch-organization",
                json={"organization_id": str(org_id)},
                headers=_csrf_headers(client),
            )
            assert sw.status_code == 200
            assert "organizations:branches:read" in sw.json()["permissions"]

            # Live Redis rate-limit enforcement on POST /api/v1/invitations/accept -> HTTP 429
            existing_keys = await redis_client.keys("ratelimit:invite_accept:*")
            if existing_keys:
                await redis_client.delete(*existing_keys)

            for i in range(settings.INVITATION_ACCEPT_RATE_LIMIT_ATTEMPTS):
                miss = await client.post(
                    "/api/v1/invitations/accept",
                    json={"token": f"live-miss-token-{i:04d}-abcdef"},
                    headers=_csrf_headers(client),
                )
                assert miss.status_code == 404

            limited = await client.post(
                "/api/v1/invitations/accept",
                json={"token": "live-miss-token-overflow-abcdef"},
                headers=_csrf_headers(client),
            )
            assert limited.status_code == 429
    finally:
        with suppress(Exception):
            keys_after = await get_redis_client().keys("ratelimit:invite_accept:*")
            if keys_after:
                await get_redis_client().delete(*keys_after)
        await close_redis_client()
        await dispose_database_engine()


async def test_rls01_composite_tenant_foreign_keys_block_cross_tenant_refs() -> None:
    """RLS-01: Composite (tenant_id, role_id/membership_id) FKs block cross-tenant inserts."""
    from psycopg.errors import ForeignKeyViolation
    from sqlalchemy.exc import IntegrityError

    await dispose_database_engine()
    await close_redis_client()
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    suffix = uuid.uuid4().hex[:8]
    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            await client.post(
                "/api/v1/auth/register",
                json={
                    "email": f"rls01-{suffix}@example.com",
                    "password": STRONG_PASSWORD,
                    "full_name": "RLS01 Owner",
                },
            )
            await client.post(
                "/api/v1/auth/login",
                json={"email": f"rls01-{suffix}@example.com", "password": STRONG_PASSWORD},
            )
            org_a = await client.post(
                "/api/v1/organizations",
                json={"name": "RLS01 A", "slug": f"rls01-a-{suffix}"},
                headers=_csrf_headers(client),
            )
            assert org_a.status_code == 201
            org_a_id = uuid.UUID(org_a.json()["id"])
            roles_a = (await client.get("/api/v1/roles")).json()["items"]
            role_a_id = uuid.UUID(roles_a[0]["id"])

            org_b = await client.post(
                "/api/v1/organizations",
                json={"name": "RLS01 B", "slug": f"rls01-b-{suffix}"},
                headers=_csrf_headers(client),
            )
            assert org_b.status_code == 201
            org_b_id = uuid.UUID(org_b.json()["id"])

        session_factory = get_session_factory()
        async with session_factory() as db:
            async with db.begin():
                await set_tenant_context(db, org_b_id)
                membership_b_id = (
                    await db.execute(
                        text("SELECT id FROM organization_memberships WHERE tenant_id = :tid"),
                        {"tid": str(org_b_id)},
                    )
                ).scalar_one()

                # Cross-tenant role_id in organization_invitations must fail FK check
                with pytest.raises(IntegrityError) as inv_fk_exc:
                    async with db.begin_nested():
                        await db.execute(
                            text(
                                """
                                INSERT INTO organization_invitations
                                    (id, tenant_id, email, role_id, token_hash, status, expires_at)
                                VALUES (
                                    :id, :tid, :email, :role_id, :th,
                                    'pending', now() + interval '1 day'
                                )
                                """
                            ),
                            {
                                "id": str(uuid.uuid4()),
                                "tid": str(org_b_id),
                                "email": f"cross-{suffix}@example.com",
                                "role_id": str(role_a_id),
                                "th": uuid.uuid4().hex + uuid.uuid4().hex,
                            },
                        )
                assert isinstance(inv_fk_exc.value.orig, ForeignKeyViolation)

                # Cross-tenant role_id in membership_role_assignments must fail FK check
                with pytest.raises(IntegrityError) as mra_fk_exc:
                    async with db.begin_nested():
                        await db.execute(
                            text(
                                """
                                INSERT INTO membership_role_assignments
                                    (id, tenant_id, membership_id, role_id)
                                VALUES (:id, :tid, :mid, :rid)
                                """
                            ),
                            {
                                "id": str(uuid.uuid4()),
                                "tid": str(org_b_id),
                                "mid": str(membership_b_id),
                                "rid": str(role_a_id),
                            },
                        )
                assert isinstance(mra_fk_exc.value.orig, ForeignKeyViolation)

                # Confirm org_a_id != org_b_id
                assert org_a_id != org_b_id
    finally:
        await close_redis_client()
        await dispose_database_engine()


async def test_db01_soft_delete_partial_uniqueness_allows_reuse() -> None:
    """DB-01: Soft-deleted org slugs and branch codes can be reused; active duplicates fail."""
    from psycopg.errors import UniqueViolation
    from sqlalchemy.exc import IntegrityError

    await dispose_database_engine()
    await close_redis_client()
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    suffix = uuid.uuid4().hex[:8]
    reusable_slug = f"db01-reusable-{suffix}"
    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            await client.post(
                "/api/v1/auth/register",
                json={
                    "email": f"db01-{suffix}@example.com",
                    "password": STRONG_PASSWORD,
                    "full_name": "DB01 Owner",
                },
            )
            await client.post(
                "/api/v1/auth/login",
                json={"email": f"db01-{suffix}@example.com", "password": STRONG_PASSWORD},
            )
            org_resp = await client.post(
                "/api/v1/organizations",
                json={"name": "DB01 Org", "slug": reusable_slug},
                headers=_csrf_headers(client),
            )
            assert org_resp.status_code == 201
            org_id = uuid.UUID(org_resp.json()["id"])

            # Active duplicate slug must still return 409
            dup_org = await client.post(
                "/api/v1/organizations",
                json={"name": "DB01 Org Dup", "slug": reusable_slug},
                headers=_csrf_headers(client),
            )
            assert dup_org.status_code == 409

            # Active duplicate branch code must fail with UniqueViolation
            b1 = await client.post(
                "/api/v1/organizations/current/branches",
                json={"code": "WH1", "name": "Warehouse 1"},
                headers=_csrf_headers(client),
            )
            assert b1.status_code == 201
            branch_id = b1.json()["id"]

            session_factory = get_session_factory()
            async with session_factory() as db:
                async with db.begin():
                    await set_tenant_context(db, org_id)
                    with pytest.raises(IntegrityError) as dup_branch_exc:
                        async with db.begin_nested():
                            await db.execute(
                                text(
                                    """
                                    INSERT INTO branches (id, tenant_id, code, name)
                                    VALUES (:id, :tid, 'WH1', 'Warehouse 1 Dup')
                                    """
                                ),
                                {"id": str(uuid.uuid4()), "tid": str(org_id)},
                            )
                    assert isinstance(dup_branch_exc.value.orig, UniqueViolation)

                    # Soft-delete WH1 branch -> code 'WH1' can now be reused cleanly
                    await db.execute(
                        text("UPDATE branches SET deleted_at = now() WHERE id = :bid"),
                        {"bid": branch_id},
                    )

            b2 = await client.post(
                "/api/v1/organizations/current/branches",
                json={"code": "WH1", "name": "Warehouse 1 Reopened"},
                headers=_csrf_headers(client),
            )
            assert b2.status_code == 201

            # Soft-delete org -> slug can now be reused cleanly
            async with session_factory() as db:
                async with db.begin():
                    await set_tenant_context(db, org_id)
                    await db.execute(
                        text("UPDATE organizations SET deleted_at = now() WHERE id = :oid"),
                        {"oid": str(org_id)},
                    )

            org_reused = await client.post(
                "/api/v1/organizations",
                json={"name": "DB01 Org Reused", "slug": reusable_slug},
                headers=_csrf_headers(client),
            )
            assert org_reused.status_code == 201
    finally:
        await close_redis_client()
        await dispose_database_engine()
