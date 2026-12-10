"""Live PostgreSQL regression tests for RLS-safe invitation acceptance.

Executed when RUN_LIVE_INFRA_TESTS=1 against PostgreSQL 16 after applying every Alembic
migration up to Phase 1 head (`20261210_0007`). Every runtime assertion executes strictly
as the least-privileged `app_runtime` role (NOBYPASSRLS) with FORCE ROW LEVEL SECURITY.

Regression focus: POST /api/v1/invitations/accept previously performed
`SELECT ... FOR UPDATE` while `current_app_tenant_id()` was NULL. PostgreSQL evaluates row
locking against both the SELECT and UPDATE policies, so the UPDATE policy
(`tenant_id = current_app_tenant_id()`) failed closed and the endpoint returned 404.
The corrected flow resolves the invitation by token hash WITHOUT `FOR UPDATE`, derives the
tenant from that record, and only then locks and revalidates with `FOR UPDATE`.
"""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from contextlib import suppress

import pytest
import pytest_asyncio
from app.core.config import get_settings
from app.core.database import (
    clear_tenant_context,
    dispose_database_engine,
    get_session_factory,
    set_invitation_token_context,
    set_tenant_context,
)
from app.core.email import clear_sent_invitation_emails, get_sent_invitation_emails
from app.core.redis import close_redis_client, get_redis_client
from app.core.security import hash_token_sha256
from app.main import create_app
from app.modules.authentication.rate_limit import reset_local_rate_limits
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_LIVE_INFRA_TESTS") != "1",
        reason="RUN_LIVE_INFRA_TESTS != 1; skipping live invitation acceptance RLS tests.",
    ),
]

STRONG_PASSWORD = "Enterprise#Pass2026!"


def _csrf_headers(client: AsyncClient) -> dict[str, str]:
    token = client.cookies.get("bs_csrf_token", "")
    return {"X-CSRF-Token": token}


async def _reset_invite_rate_limits() -> None:
    """Reset per-IP invitation rate-limit windows so live tests stay deterministic."""
    reset_local_rate_limits()
    with suppress(Exception):
        redis_client = get_redis_client()
        keys = await redis_client.keys("ratelimit:invite_accept:*")
        if keys:
            await redis_client.delete(*keys)


async def _login(client: AsyncClient, *, email: str) -> None:
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": STRONG_PASSWORD},
    )
    assert login.status_code == 200, login.text


async def _register_and_login(
    client: AsyncClient,
    *,
    email: str,
    full_name: str = "Live User",
) -> None:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": STRONG_PASSWORD, "full_name": full_name},
    )
    assert reg.status_code == 201, reg.text
    await _login(client, email=email)


async def _create_org(client: AsyncClient, *, suffix: str, label: str) -> uuid.UUID:
    slug_label = "-".join(label.strip().lower().split())
    resp = await client.post(
        "/api/v1/organizations",
        json={"name": f"{label} {suffix}", "slug": f"{slug_label}-{suffix}"},
        headers=_csrf_headers(client),
    )
    assert resp.status_code == 201, resp.text
    return uuid.UUID(resp.json()["id"])


async def _invite(
    client: AsyncClient,
    *,
    email: str,
    role_id: str | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {"email": email}
    if role_id is not None:
        payload["role_id"] = role_id
    clear_sent_invitation_emails()
    resp = await client.post(
        "/api/v1/invitations",
        json=payload,
        headers=_csrf_headers(client),
    )
    assert resp.status_code == 201, resp.text
    body = dict(resp.json())
    assert "invite_token" not in body
    assert body.get("delivery_status") == "sent"
    sent = get_sent_invitation_emails()
    assert len(sent) == 1
    body["invite_token"] = sent[0].invite_token
    return body


async def _user_id_by_email(email: str) -> uuid.UUID:
    async with get_session_factory()() as session:
        value = (
            await session.execute(
                text("SELECT id FROM users WHERE email = :email"),
                {"email": email},
            )
        ).scalar_one()
        return uuid.UUID(str(value))


async def _membership_rows(tenant_id: uuid.UUID, user_id: uuid.UUID) -> list[tuple[object, ...]]:
    async with get_session_factory()() as session:
        async with session.begin():
            await set_tenant_context(session, tenant_id)
            rows = (
                await session.execute(
                    text(
                        "SELECT id, status FROM organization_memberships "
                        "WHERE tenant_id = :tid AND user_id = :uid"
                    ),
                    {"tid": tenant_id, "uid": user_id},
                )
            ).all()
            return [tuple(row) for row in rows]


async def _invitation_state(invitation_id: uuid.UUID, tenant_id: uuid.UUID) -> tuple[object, ...]:
    async with get_session_factory()() as session:
        async with session.begin():
            await set_tenant_context(session, tenant_id)
            row = (
                await session.execute(
                    text(
                        "SELECT status, accepted_at, revoked_at FROM organization_invitations "
                        "WHERE id = :iid AND tenant_id = :tid"
                    ),
                    {"iid": invitation_id, "tid": tenant_id},
                )
            ).one()
            return tuple(row)


async def _set_invitation_expired(invitation_id: uuid.UUID, tenant_id: uuid.UUID) -> None:
    async with get_session_factory()() as session:
        async with session.begin():
            await set_tenant_context(session, tenant_id)
            await session.execute(
                text(
                    "UPDATE organization_invitations SET expires_at = now() - interval '1 hour' "
                    "WHERE id = :iid AND tenant_id = :tid"
                ),
                {"iid": invitation_id, "tid": tenant_id},
            )


@pytest_asyncio.fixture
async def live_app() -> AsyncIterator[None]:
    """Prepare settings and reset rate-limit state for each live invitation test."""
    get_settings.cache_clear()
    await dispose_database_engine()
    await _reset_invite_rate_limits()
    try:
        yield
    finally:
        await _reset_invite_rate_limits()
        await close_redis_client()
        await dispose_database_engine()


async def test_invitation_token_lookup_succeeds_with_null_tenant_and_lock_after_context(
    live_app: None,
) -> None:
    """Regression: token lookup must work with NULL tenant; FOR UPDATE works after context."""
    suffix = uuid.uuid4().hex[:8]
    owner_email = f"inv-rls-owner-{suffix}@acme.example.com"
    invitee_email = f"inv-rls-invitee-{suffix}@acme.example.com"

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        await _register_and_login(client, email=owner_email, full_name="RLS Owner")
        org_id = await _create_org(client, suffix=suffix, label="Inv RLS")
        invitation = await _invite(client, email=invitee_email)

    invitation_id = uuid.UUID(str(invitation["id"]))
    invite_tenant_id = uuid.UUID(str(invitation["tenant_id"]))
    token_hash = hash_token_sha256(str(invitation["invite_token"]))
    assert invite_tenant_id == org_id

    session_factory = get_session_factory()

    # STEP A: no tenant context at all -> token-scoped SELECT must still find the row.
    async with session_factory() as session:
        async with session.begin():
            await clear_tenant_context(session)
            await set_invitation_token_context(session, token_hash)
            tenant_ctx = (
                await session.execute(text("SELECT current_app_tenant_id()"))
            ).scalar_one()
            assert tenant_ctx is None, "Initial invitation lookup must run with NULL tenant context"
            hashed_ctx = (
                await session.execute(text("SELECT current_app_invitation_token_hash()"))
            ).scalar_one()
            assert hashed_ctx == token_hash

            token_row = (
                await session.execute(
                    text(
                        "SELECT id, tenant_id FROM organization_invitations "
                        "WHERE token_hash = :hash"
                    ),
                    {"hash": token_hash},
                )
            ).one()
            assert uuid.UUID(str(token_row[0])) == invitation_id
            assert uuid.UUID(str(token_row[1])) == org_id

            # Root cause: FOR UPDATE without tenant context is evaluated against the UPDATE
            # policy and fails closed (0 rows), which produced the 404.
            locked_without_tenant = (
                await session.execute(
                    text(
                        "SELECT id FROM organization_invitations "
                        "WHERE token_hash = :hash FOR UPDATE"
                    ),
                    {"hash": token_hash},
                )
            ).all()
            assert locked_without_tenant == []

    # STEP B/C: tenant context derived from the record unlocks FOR UPDATE.
    async with session_factory() as session:
        await session.begin()
        await clear_tenant_context(session)
        await set_invitation_token_context(session, token_hash)
        await set_tenant_context(session, org_id)
        locked_row = (
            await session.execute(
                text(
                    "SELECT id, tenant_id, token_hash FROM organization_invitations "
                    "WHERE id = :iid AND tenant_id = :tid AND token_hash = :hash FOR UPDATE"
                ),
                {"iid": invitation_id, "tid": org_id, "hash": token_hash},
            )
        ).one()
        assert uuid.UUID(str(locked_row[0])) == invitation_id
        assert uuid.UUID(str(locked_row[1])) == org_id
        assert locked_row[2] == token_hash
        await session.rollback()

    # Still exactly one runtime role and it cannot bypass RLS.
    async with session_factory() as session:
        role_row = (
            await session.execute(
                text(
                    "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles "
                    "WHERE rolname = current_user"
                )
            )
        ).one()
        assert role_row[0] == "app_runtime"
        assert role_row[1] is False
        assert role_row[2] is False


async def test_invitation_acceptance_derives_tenant_from_record_and_rejects_bad_tokens(
    live_app: None,
) -> None:
    """Acceptance derives tenant from the invitation and rejects modified tokens."""
    suffix = uuid.uuid4().hex[:8]
    owner_email = f"inv-derive-owner-{suffix}@acme.example.com"
    invitee_email = f"inv-derive-invitee-{suffix}@acme.example.com"

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        await _register_and_login(client, email=owner_email, full_name="Derive Owner")
        org_id = await _create_org(client, suffix=suffix, label="Inv Derive")
        invitation = await _invite(client, email=invitee_email)
        invite_token = str(invitation["invite_token"])

        client.cookies.clear()
        await _register_and_login(client, email=invitee_email, full_name="Derive Invitee")

        # Modified token is rejected and leaves the invitation untouched.
        modified = await client.post(
            "/api/v1/invitations/accept",
            json={"token": f"{invite_token}tampered"},
            headers=_csrf_headers(client),
        )
        assert modified.status_code == 404, modified.text

        accepted = await client.post(
            "/api/v1/invitations/accept",
            json={"token": invite_token},
            headers=_csrf_headers(client),
        )
        assert accepted.status_code == 200, accepted.text
        assert uuid.UUID(accepted.json()["tenant_id"]) == org_id

        # Single-use semantics: replay after acceptance is rejected.
        replay = await client.post(
            "/api/v1/invitations/accept",
            json={"token": invite_token},
            headers=_csrf_headers(client),
        )
        assert replay.status_code in (404, 409), replay.text

    invitee_id = await _user_id_by_email(invitee_email)
    assert len(await _membership_rows(org_id, invitee_id)) == 1


async def test_invitation_cross_tenant_access_is_rejected(live_app: None) -> None:
    """Never trust X-Tenant-ID: tenant comes from the invitation; foreign users are rejected."""
    suffix = uuid.uuid4().hex[:8]
    owner_email = f"inv-cross-owner-{suffix}@acme.example.com"
    invitee_email = f"inv-cross-invitee-{suffix}@acme.example.com"
    outsider_email = f"inv-cross-outsider-{suffix}@acme.example.com"

    app = create_app()
    transport = ASGITransport(app=app)
    async with (
        AsyncClient(transport=transport, base_url="http://testserver") as owner_client,
        AsyncClient(transport=transport, base_url="http://testserver") as invitee_client,
    ):
        await _register_and_login(owner_client, email=owner_email, full_name="Cross Owner")
        org_a_id = await _create_org(owner_client, suffix=suffix, label="Inv Cross A")
        invitation = await _invite(owner_client, email=invitee_email)
        invite_token = str(invitation["invite_token"])

        # Invitee owns a different tenant (Org B) and has that active organization context.
        await _register_and_login(invitee_client, email=invitee_email, full_name="Cross Invitee")
        org_b_id = await _create_org(invitee_client, suffix=suffix, label="Inv Cross B")
        assert org_b_id != org_a_id

        # Spoofed X-Tenant-ID matching the caller's own tenant must not redirect acceptance.
        accepted = await invitee_client.post(
            "/api/v1/invitations/accept",
            json={"token": invite_token},
            headers={**_csrf_headers(invitee_client), "X-Tenant-ID": str(org_b_id)},
        )
        assert accepted.status_code == 200, accepted.text
        assert uuid.UUID(accepted.json()["tenant_id"]) == org_a_id

        # Cross-tenant outsider (active in Org B) cannot consume an invitation for another email.
        invitation_two = await _invite(
            owner_client,
            email=f"someone-else-{suffix}@acme.example.com",
        )

        invitee_client.cookies.clear()
        await _register_and_login(invitee_client, email=outsider_email, full_name="Cross Outsider")
        await _create_org(invitee_client, suffix=f"{suffix}o", label="Inv Cross O")
        rejected = await invitee_client.post(
            "/api/v1/invitations/accept",
            json={"token": str(invitation_two["invite_token"])},
            headers=_csrf_headers(invitee_client),
        )
        assert rejected.status_code == 403, rejected.text

    invitee_id = await _user_id_by_email(invitee_email)
    outsider_id = await _user_id_by_email(outsider_email)
    assert len(await _membership_rows(org_a_id, invitee_id)) == 1
    assert await _membership_rows(org_a_id, outsider_id) == []


async def test_revoked_expired_and_suspended_org_reject_and_roll_back(live_app: None) -> None:
    """Revoked/expired/suspended cases fail cleanly with no partial membership state."""
    suffix = uuid.uuid4().hex[:8]
    owner_email = f"inv-state-owner-{suffix}@acme.example.com"
    revoked_email = f"inv-state-revoked-{suffix}@acme.example.com"
    expired_email = f"inv-state-expired-{suffix}@acme.example.com"
    suspended_email = f"inv-state-suspended-{suffix}@acme.example.com"

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        await _register_and_login(client, email=owner_email, full_name="State Owner")
        org_id = await _create_org(client, suffix=suffix, label="Inv State")

        revoked_inv = await _invite(client, email=revoked_email)
        revoke_resp = await client.post(
            f"/api/v1/invitations/{revoked_inv['id']}/revoke",
            headers=_csrf_headers(client),
        )
        assert revoke_resp.status_code == 200, revoke_resp.text

        expired_inv = await _invite(client, email=expired_email)
        suspended_inv = await _invite(client, email=suspended_email)

        client.cookies.clear()
        await _register_and_login(client, email=revoked_email, full_name="Revoked User")
        revoked_accept = await client.post(
            "/api/v1/invitations/accept",
            json={"token": str(revoked_inv["invite_token"])},
            headers=_csrf_headers(client),
        )
        assert revoked_accept.status_code == 404, revoked_accept.text

        await _set_invitation_expired(uuid.UUID(str(expired_inv["id"])), org_id)
        client.cookies.clear()
        await _register_and_login(client, email=expired_email, full_name="Expired User")
        expired_accept = await client.post(
            "/api/v1/invitations/accept",
            json={"token": str(expired_inv["invite_token"])},
            headers=_csrf_headers(client),
        )
        assert expired_accept.status_code == 400, expired_accept.text

        # Suspend organization directly (ORG-01 blocks self-suspend on PATCH /current),
        # then attempt acceptance as the invited user.
        async with get_session_factory()() as db:
            async with db.begin():
                await set_tenant_context(db, org_id)
                suspended_row = await db.execute(
                    text("UPDATE organizations SET status = 'suspended' WHERE id = :oid"),
                    {"oid": str(org_id)},
                )
                assert suspended_row.rowcount == 1

        client.cookies.clear()
        await _register_and_login(client, email=suspended_email, full_name="Suspended User")
        blocked = await client.post(
            "/api/v1/invitations/accept",
            json={"token": str(suspended_inv["invite_token"])},
            headers=_csrf_headers(client),
        )
        assert blocked.status_code == 403, blocked.text

    # Rollback guarantees: invitation stays pending and no membership was created.
    suspended_state = await _invitation_state(uuid.UUID(str(suspended_inv["id"])), org_id)
    assert suspended_state[0] == "pending"
    assert suspended_state[1] is None
    assert suspended_state[2] is None

    # Failed acceptance must not leak transaction-local tenant context to the pool.
    async with get_session_factory()() as pooled_session:
        leaked_tenant = (
            await pooled_session.execute(text("SELECT current_app_tenant_id()"))
        ).scalar_one()
        assert leaked_tenant is None

    expired_state = await _invitation_state(uuid.UUID(str(expired_inv["id"])), org_id)
    assert expired_state[0] == "pending"
    assert expired_state[1] is None

    suspended_user_id = await _user_id_by_email(suspended_email)
    expired_user_id = await _user_id_by_email(expired_email)
    assert await _membership_rows(org_id, suspended_user_id) == []
    assert await _membership_rows(org_id, expired_user_id) == []


async def test_concurrent_invitation_acceptance_yields_exactly_one_membership(
    live_app: None,
) -> None:
    """Two simultaneous accepts: one success, one rejection, one membership row."""
    suffix = uuid.uuid4().hex[:8]
    owner_email = f"inv-conc-owner-{suffix}@acme.example.com"
    invitee_email = f"inv-conc-invitee-{suffix}@acme.example.com"

    app = create_app()
    transport = ASGITransport(app=app)
    async with (
        AsyncClient(transport=transport, base_url="http://testserver") as owner_client,
        AsyncClient(transport=transport, base_url="http://testserver") as invitee_client,
        AsyncClient(transport=transport, base_url="http://testserver") as invitee_client_two,
    ):
        await _register_and_login(owner_client, email=owner_email, full_name="Conc Owner")
        org_id = await _create_org(owner_client, suffix=suffix, label="Inv Conc")
        invitation = await _invite(owner_client, email=invitee_email)

        await _register_and_login(invitee_client, email=invitee_email, full_name="Conc Invitee")
        invitee_client_two.cookies.update(invitee_client.cookies)

        first, second = await asyncio.gather(
            invitee_client.post(
                "/api/v1/invitations/accept",
                json={"token": str(invitation["invite_token"])},
                headers=_csrf_headers(invitee_client),
            ),
            invitee_client_two.post(
                "/api/v1/invitations/accept",
                json={"token": str(invitation["invite_token"])},
                headers=_csrf_headers(invitee_client_two),
            ),
        )
        statuses = sorted([first.status_code, second.status_code])
        assert statuses[0] == 200, f"Exactly one acceptance must succeed: {statuses}"
        assert statuses[1] in (404, 409), f"Duplicate acceptance must fail: {statuses}"

        invitation_id = uuid.UUID(str(invitation["id"]))
        accepted = next(r for r in (first, second) if r.status_code == 200)
        assert uuid.UUID(accepted.json()["tenant_id"]) == org_id

        replay = await invitee_client.post(
            "/api/v1/invitations/accept",
            json={"token": str(invitation["invite_token"])},
            headers=_csrf_headers(invitee_client),
        )
        assert replay.status_code in (404, 409), replay.text

    invitee_id = await _user_id_by_email(invitee_email)
    memberships = await _membership_rows(org_id, invitee_id)
    assert len(memberships) == 1
    assert memberships[0][1] == "active"

    state = await _invitation_state(invitation_id, org_id)
    assert state[0] == "accepted"
    assert state[1] is not None

    async with get_session_factory()() as session:
        async with session.begin():
            await set_tenant_context(session, org_id)
            assignment_count = (
                await session.execute(
                    text(
                        "SELECT count(*) FROM membership_role_assignments "
                        "WHERE tenant_id = :tid AND membership_id = :mid"
                    ),
                    {"tid": org_id, "mid": memberships[0][0]},
                )
            ).scalar_one()
    assert int(assignment_count) == 1


async def test_invitation_rls_force_enabled_and_policies_unchanged(live_app: None) -> None:
    """RLS must remain FORCE ENABLED with unchanged invitation policy semantics."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        flags = (
            await session.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                    "WHERE relname = 'organization_invitations'"
                )
            )
        ).one()
        assert flags[0] is True
        assert flags[1] is True

        policies = {
            row[0]: (row[1], row[2], row[3])
            for row in (
                await session.execute(
                    text(
                        "SELECT policyname, cmd, qual, with_check FROM pg_policies "
                        "WHERE schemaname = 'public' AND tablename = 'organization_invitations'"
                    )
                )
            ).all()
        }

        assert set(policies) == {
            "org_invitations_select_policy",
            "org_invitations_insert_policy",
            "org_invitations_update_policy",
            "org_invitations_delete_policy",
        }

        select_cmd, select_qual, _ = policies["org_invitations_select_policy"]
        assert select_cmd == "SELECT"
        assert "current_app_tenant_id" in select_qual
        assert "current_app_invitation_token_hash" in select_qual
        assert "accepted_at IS NULL" in select_qual
        assert "revoked_at IS NULL" in select_qual

        update_cmd, update_qual, update_check = policies["org_invitations_update_policy"]
        assert update_cmd == "UPDATE"
        assert "current_app_tenant_id" in update_qual
        assert "current_app_tenant_id" in update_check

        insert_cmd, _, insert_check = policies["org_invitations_insert_policy"]
        assert insert_cmd == "INSERT"
        assert "current_app_tenant_id" in insert_check

        delete_cmd, delete_qual, _ = policies["org_invitations_delete_policy"]
        assert delete_cmd == "DELETE"
        assert "current_app_tenant_id" in delete_qual
