"""Comprehensive Phase 1 security, multi-tenancy, RBAC, and audit test suite."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
import pytest
import pytest_asyncio
from app.common.models import Base
from app.core.config import Settings, get_settings
from app.core.database import get_db_session
from app.core.email import clear_sent_invitation_emails, get_sent_invitation_emails
from app.core.exceptions import UnauthorizedError
from app.core.security import create_access_token, decode_jwt_token
from app.main import create_app
from app.modules.audit.models import AuditLog
from app.modules.audit.service import sanitize_metadata
from app.modules.authentication.models import AuthSession
from app.modules.authentication.rate_limit import reset_local_rate_limits
from app.modules.rbac.models import Role
from app.modules.users.models import OrganizationInvitation
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

STRONG_PASSWORD = "Enterprise#Pass2026!"


@pytest_asyncio.fixture
async def phase1_client() -> AsyncIterator[tuple[AsyncClient, async_sessionmaker[AsyncSession]]]:
    """Provide an AsyncClient backed by an isolated in-memory SQLite database."""
    get_settings.cache_clear()
    reset_local_rate_limits()
    clear_sent_invitation_emails()

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    app = create_app()

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db_session] = _override_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client, session_factory

    app.dependency_overrides.clear()
    await engine.dispose()


def _csrf_headers(client: AsyncClient) -> dict[str, str]:
    token = client.cookies.get("bs_csrf_token", "")
    return {"X-CSRF-Token": token}


async def _register_and_login(
    client: AsyncClient,
    *,
    email: str,
    full_name: str,
    password: str = STRONG_PASSWORD,
) -> dict[str, object]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "full_name": full_name},
    )
    assert reg.status_code == 201, reg.text

    login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200, login.text
    return dict(login.json())


@pytest.mark.asyncio
async def test_user_registration_login_refresh_rotation_and_logout(
    phase1_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Cover user creation, invalid login, valid login, refresh rotation, reuse, and logout."""
    client, _ = phase1_client

    # Unauthorized API access rejected
    unauth = await client.get("/api/v1/auth/me")
    assert unauth.status_code == 401

    # Weak password rejected
    weak = await client.post(
        "/api/v1/auth/register",
        json={"email": "alice@acme.example.com", "password": "weak", "full_name": "Alice"},
    )
    assert weak.status_code in (400, 422)

    # Register & invalid login returns generic error
    await _register_and_login(client, email="alice@acme.example.com", full_name="Alice Admin")
    client.cookies.clear()

    bad_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "alice@acme.example.com", "password": "WrongPassword!99"},
    )
    assert bad_login.status_code == 401
    assert bad_login.json()["error"]["message"] == "Invalid email or password."

    unknown_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@acme.example.com", "password": "WrongPassword!99"},
    )
    assert unknown_login.status_code == 401
    assert unknown_login.json()["error"]["message"] == "Invalid email or password."

    # Valid login sets HttpOnly cookies and CSRF cookie
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "alice@acme.example.com", "password": STRONG_PASSWORD},
    )
    assert login.status_code == 200
    assert "bs_access_token" in client.cookies
    assert "bs_refresh_token" in client.cookies
    assert "bs_csrf_token" in client.cookies

    old_refresh = client.cookies.get("bs_refresh_token")
    old_csrf = client.cookies.get("bs_csrf_token")
    assert old_refresh and old_csrf

    # Refresh without CSRF rejected
    no_csrf_refresh = await client.post("/api/v1/auth/refresh")
    assert no_csrf_refresh.status_code == 403

    # Valid refresh rotates token
    rotated = await client.post("/api/v1/auth/refresh", headers=_csrf_headers(client))
    assert rotated.status_code == 200
    new_refresh = client.cookies.get("bs_refresh_token")
    assert new_refresh and new_refresh != old_refresh

    # Reusing the old refresh token revokes the entire session family
    client.cookies.set("bs_refresh_token", old_refresh)
    reused = await client.post("/api/v1/auth/refresh", headers=_csrf_headers(client))
    assert reused.status_code == 401

    # Re-login and test logout revocation
    relogin = await client.post(
        "/api/v1/auth/login",
        json={"email": "alice@acme.example.com", "password": STRONG_PASSWORD},
    )
    assert relogin.status_code == 200
    logout = await client.post("/api/v1/auth/logout", headers=_csrf_headers(client))
    assert logout.status_code == 204
    after_logout = await client.get("/api/v1/auth/me")
    assert after_logout.status_code == 401


@pytest.mark.asyncio
async def test_multi_org_isolation_csrf_rbac_switching_and_audit_logs(
    phase1_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Cover org creation, CSRF, tenant isolation, membership, RBAC, switching, and audit."""
    client, session_factory = phase1_client

    # User A registers and creates Org A and Org B
    await _register_and_login(client, email="owner@acme.example.com", full_name="Owner User")

    # CSRF rejection on org creation
    csrf_fail = await client.post(
        "/api/v1/organizations",
        json={"name": "Org Alpha", "slug": "org-alpha"},
    )
    assert csrf_fail.status_code == 403

    # Valid CSRF request creates Org Alpha
    org_a_resp = await client.post(
        "/api/v1/organizations",
        json={"name": "Org Alpha", "slug": "org-alpha"},
        headers=_csrf_headers(client),
    )
    assert org_a_resp.status_code == 201, org_a_resp.text
    org_a_id = org_a_resp.json()["id"]

    # Create branch in Org Alpha
    branch_a = await client.post(
        "/api/v1/organizations/current/branches",
        json={"code": "ALP-1", "name": "Alpha Plant"},
        headers=_csrf_headers(client),
    )
    assert branch_a.status_code == 201

    # Create Org Beta (same user belongs to multiple organizations)
    org_b_resp = await client.post(
        "/api/v1/organizations",
        json={"name": "Org Beta", "slug": "org-beta"},
        headers=_csrf_headers(client),
    )
    assert org_b_resp.status_code == 201
    org_b_id = org_b_resp.json()["id"]
    assert org_b_id != org_a_id

    # Verify Org Beta cannot see Org Alpha's branch
    beta_branches = await client.get("/api/v1/organizations/current/branches")
    assert beta_branches.status_code == 200
    beta_codes = [b["code"] for b in beta_branches.json()["items"]]
    assert "ALP-1" not in beta_codes

    # Raw X-Tenant-ID header spoofing must be rejected
    spoof = await client.get(
        "/api/v1/organizations/current",
        headers={"X-Tenant-ID": org_a_id},
    )
    assert spoof.status_code == 403

    # Invite User B into Org Beta as Member (read-only) and test invitation acceptance
    clear_sent_invitation_emails()
    invite_resp = await client.post(
        "/api/v1/invitations",
        json={"email": "bob@beta.example.com"},
        headers=_csrf_headers(client),
    )
    assert invite_resp.status_code == 201, invite_resp.text
    assert "invite_token" not in invite_resp.json()
    assert invite_resp.json()["delivery_status"] == "sent"
    invite_token = get_sent_invitation_emails()[-1].invite_token

    # Switch back to Org Alpha cleanly
    switch_a = await client.post(
        "/api/v1/auth/switch-organization",
        json={"organization_id": org_a_id},
        headers=_csrf_headers(client),
    )
    assert switch_a.status_code == 200
    assert switch_a.json()["active_organization"]["id"] == org_a_id

    # Now register & login User B (Bob)
    client.cookies.clear()
    await _register_and_login(client, email="bob@beta.example.com", full_name="Bob Member")

    # Bob cannot switch to Org Alpha (no membership)
    unauth_switch = await client.post(
        "/api/v1/auth/switch-organization",
        json={"organization_id": org_a_id},
        headers=_csrf_headers(client),
    )
    assert unauth_switch.status_code == 403

    # Bob accepts invitation to Org Beta
    accept = await client.post(
        "/api/v1/invitations/accept",
        json={"token": invite_token},
        headers=_csrf_headers(client),
    )
    assert accept.status_code == 200, accept.text
    assert accept.json()["tenant_id"] == org_b_id

    # Bob switches to Org Beta
    switch_b = await client.post(
        "/api/v1/auth/switch-organization",
        json={"organization_id": org_b_id},
        headers=_csrf_headers(client),
    )
    assert switch_b.status_code == 200

    # Bob has Member role: can read branches, CANNOT create branches, CANNOT read audit logs
    can_read = await client.get("/api/v1/organizations/current/branches")
    assert can_read.status_code == 200

    denied_branch = await client.post(
        "/api/v1/organizations/current/branches",
        json={"code": "BOB-1", "name": "Unauthorized Branch"},
        headers=_csrf_headers(client),
    )
    assert denied_branch.status_code == 403

    denied_audit = await client.get("/api/v1/audit-logs")
    assert denied_audit.status_code == 403

    # Bob still cannot access Org Alpha even if spoofing X-Tenant-ID
    bob_spoof = await client.get(
        "/api/v1/organizations/current",
        headers={"X-Tenant-ID": org_a_id},
    )
    assert bob_spoof.status_code == 403

    # Audit logs cannot be modified or deleted via API
    assert (await client.delete("/api/v1/audit-logs")).status_code == 405
    assert (await client.patch("/api/v1/audit-logs")).status_code == 405

    # Verify audit records exist for Org Beta and never store raw tokens/passwords
    async with session_factory() as db:
        logs = list(
            (
                await db.execute(
                    select(AuditLog).where(AuditLog.tenant_id == UUID(org_b_id))
                )
            )
            .scalars()
            .all()
        )
        actions = {row.action for row in logs}
        assert "organization.created" in actions
        assert "invitation.created" in actions
        assert "invitation.accepted" in actions
        for row in logs:
            assert invite_token not in str(row.metadata_json)
            assert STRONG_PASSWORD not in str(row.metadata_json)


def test_audit_metadata_redaction() -> None:
    """Ensure sensitive keys are recursively redacted in audit metadata."""
    cleaned = sanitize_metadata(
        {
            "email": "user@example.com",
            "password": "secret",
            "nested": {"refresh_token": "tok123", "ok": "value"},
        }
    )
    assert cleaned["email"] == "user@example.com"
    assert cleaned["password"] == "[REDACTED]"
    assert cleaned["nested"]["refresh_token"] == "[REDACTED]"
    assert cleaned["nested"]["ok"] == "value"


@pytest.mark.asyncio
async def test_auth02_validation_error_strips_raw_inputs(
    phase1_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """AUTH-02: validation errors must never reflect submitted password/input values."""
    client, _ = phase1_client
    short_secret = "Short1!"
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": "sec@example.com", "password": short_secret, "full_name": "Sec User"},
    )
    assert resp.status_code == 422
    assert short_secret not in resp.text
    for err in resp.json()["error"]["details"]:
        assert "input" not in err


def test_jwt01_strict_algorithm_audience_and_nbf_validation() -> None:
    """JWT-01: enforce strict algorithm allow-list, audience, and nbf checks."""
    get_settings.cache_clear()
    settings = get_settings()

    with pytest.raises(ValidationError):
        Settings(JWT_ALGORITHM="none")  # type: ignore[arg-type]

    user_id = UUID("11111111-1111-1111-1111-111111111111")
    session_id = UUID("22222222-2222-2222-2222-222222222222")
    token, _ = create_access_token(user_id=user_id, session_id=session_id, organization_id=None)
    decoded = decode_jwt_token(token, expected_type="access")
    assert decoded["aud"] == settings.JWT_AUDIENCE
    assert "nbf" in decoded

    now = datetime.now(UTC)
    wrong_aud = jwt.encode(
        {
            "iss": "business-suite",
            "aud": "wrong-service",
            "sub": str(user_id),
            "sid": str(session_id),
            "jti": "j1",
            "type": "access",
            "iat": int(now.timestamp()),
            "nbf": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        settings.effective_jwt_secret,
        algorithm="HS256",
    )
    with pytest.raises(UnauthorizedError):
        decode_jwt_token(wrong_aud, expected_type="access")

    future_nbf = jwt.encode(
        {
            "iss": "business-suite",
            "aud": settings.JWT_AUDIENCE,
            "sub": str(user_id),
            "sid": str(session_id),
            "jti": "j2",
            "type": "access",
            "iat": int(now.timestamp()),
            "nbf": int((now + timedelta(minutes=10)).timestamp()),
            "exp": int((now + timedelta(minutes=20)).timestamp()),
        },
        settings.effective_jwt_secret,
        algorithm="HS256",
    )
    with pytest.raises(UnauthorizedError):
        decode_jwt_token(future_nbf, expected_type="access")

    missing_nbf = jwt.encode(
        {
            "iss": "business-suite",
            "aud": settings.JWT_AUDIENCE,
            "sub": str(user_id),
            "sid": str(session_id),
            "jti": "j3",
            "type": "access",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        settings.effective_jwt_secret,
        algorithm="HS256",
    )
    with pytest.raises(UnauthorizedError):
        decode_jwt_token(missing_nbf, expected_type="access")


@pytest.mark.asyncio
async def test_rbac01_rbac02_and_inv01_p0_security_controls(
    phase1_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Verify RBAC-01 escalation blocks, RBAC-02 system/last-admin guards, and INV-01 rules."""
    client, _ = phase1_client

    # Owner registers, logs in, and creates an organization
    await _register_and_login(client, email="p0-owner@example.com", full_name="P0 Owner")
    org_resp = await client.post(
        "/api/v1/organizations",
        json={"name": "Sec Org", "slug": "sec-org"},
        headers=_csrf_headers(client),
    )
    assert org_resp.status_code == 201

    roles_resp = await client.get("/api/v1/roles")
    assert roles_resp.status_code == 200
    roles = {r["slug"]: r for r in roles_resp.json()["items"]}
    admin_role = roles["organization_admin"]
    member_role = roles["member"]

    # RBAC-02: System roles cannot be modified even by Organization Admin
    tamper_admin = await client.patch(
        f"/api/v1/roles/{admin_role['id']}",
        json={"name": "Hacked Admin", "permission_codes": ["rbac:role:read"]},
        headers=_csrf_headers(client),
    )
    assert tamper_admin.status_code == 403

    tamper_member = await client.patch(
        f"/api/v1/roles/{member_role['id']}",
        json={"permission_codes": ["audit:log:read"]},
        headers=_csrf_headers(client),
    )
    assert tamper_member.status_code == 403

    # RBAC-02: Sole active admin cannot strip or downgrade their own admin role
    members_resp = await client.get("/api/v1/memberships")
    assert members_resp.status_code == 200
    owner_membership_id = members_resp.json()["items"][0]["id"]

    strip_sole_admin = await client.put(
        f"/api/v1/memberships/{owner_membership_id}/roles",
        json={"role_ids": [member_role["id"]]},
        headers=_csrf_headers(client),
    )
    assert strip_sole_admin.status_code == 400

    # Create a custom delegated role WITHOUT audit:log:read or organizations:branches:manage
    delegator_role_resp = await client.post(
        "/api/v1/roles",
        json={
            "name": "Delegator",
            "slug": "delegator",
            "permission_codes": [
                "rbac:role:read",
                "rbac:role:manage",
                "rbac:assignment:manage",
                "users:membership:read",
                "users:invitation:create",
            ],
        },
        headers=_csrf_headers(client),
    )
    assert delegator_role_resp.status_code == 201, delegator_role_resp.text
    delegator_role_id = delegator_role_resp.json()["id"]

    # Also create an inviter-only role WITHOUT rbac:assignment:manage
    inviter_role_resp = await client.post(
        "/api/v1/roles",
        json={
            "name": "Inviter Only",
            "slug": "inviter-only",
            "permission_codes": ["users:invitation:create"],
        },
        headers=_csrf_headers(client),
    )
    assert inviter_role_resp.status_code == 201
    inviter_role_id = inviter_role_resp.json()["id"]

    # Invite User B as Delegator, and verify INV-01 duplicate pending invite is rejected
    clear_sent_invitation_emails()
    inv_b = await client.post(
        "/api/v1/invitations",
        json={"email": "delegator@example.com", "role_id": delegator_role_id},
        headers=_csrf_headers(client),
    )
    assert inv_b.status_code == 201
    assert "invite_token" not in inv_b.json()
    inv_b_token = get_sent_invitation_emails()[-1].invite_token

    dup_inv_b = await client.post(
        "/api/v1/invitations",
        json={"email": "delegator@example.com", "role_id": delegator_role_id},
        headers=_csrf_headers(client),
    )
    assert dup_inv_b.status_code == 409

    # Invite User C as Inviter Only
    clear_sent_invitation_emails()
    inv_c = await client.post(
        "/api/v1/invitations",
        json={"email": "inviter@example.com", "role_id": inviter_role_id},
        headers=_csrf_headers(client),
    )
    assert inv_c.status_code == 201
    assert "invite_token" not in inv_c.json()
    inv_c_token = get_sent_invitation_emails()[-1].invite_token

    # Switch session to Delegator
    client.cookies.clear()
    await _register_and_login(client, email="delegator@example.com", full_name="Delegator User")
    acc_b = await client.post(
        "/api/v1/invitations/accept",
        json={"token": inv_b_token},
        headers=_csrf_headers(client),
    )
    assert acc_b.status_code == 200
    delegator_membership_id = acc_b.json()["membership_id"]
    org_id = acc_b.json()["tenant_id"]

    # INV-01: Re-accepting the same token is rejected
    reaccept_b = await client.post(
        "/api/v1/invitations/accept",
        json={"token": inv_b_token},
        headers=_csrf_headers(client),
    )
    assert reaccept_b.status_code in (404, 409)

    sw = await client.post(
        "/api/v1/auth/switch-organization",
        json={"organization_id": org_id},
        headers=_csrf_headers(client),
    )
    assert sw.status_code == 200

    # RBAC-01: Delegator CANNOT create a role with audit:log:read (not held)
    escalate_create = await client.post(
        "/api/v1/roles",
        json={
            "name": "Auditor Escalation",
            "slug": "auditor-esc",
            "permission_codes": ["rbac:role:read", "audit:log:read"],
        },
        headers=_csrf_headers(client),
    )
    assert escalate_create.status_code == 403

    # Delegator CAN create a subset role, but CANNOT patch it with unheld permissions
    subset_role = await client.post(
        "/api/v1/roles",
        json={
            "name": "Viewer Subset",
            "slug": "viewer-subset",
            "permission_codes": ["rbac:role:read"],
        },
        headers=_csrf_headers(client),
    )
    assert subset_role.status_code == 201
    escalate_patch = await client.patch(
        f"/api/v1/roles/{subset_role.json()['id']}",
        json={"permission_codes": ["rbac:role:read", "audit:log:read"]},
        headers=_csrf_headers(client),
    )
    assert escalate_patch.status_code == 403

    # RBAC-01: Delegator CANNOT assign Organization Admin role to self or modify owner's roles
    self_esc = await client.put(
        f"/api/v1/memberships/{delegator_membership_id}/roles",
        json={"role_ids": [admin_role["id"]]},
        headers=_csrf_headers(client),
    )
    assert self_esc.status_code == 403

    alter_owner = await client.put(
        f"/api/v1/memberships/{owner_membership_id}/roles",
        json={"role_ids": [delegator_role_id]},
        headers=_csrf_headers(client),
    )
    assert alter_owner.status_code == 403

    # RBAC-01: Delegator CANNOT invite external email with Organization Admin role
    invite_esc = await client.post(
        "/api/v1/invitations",
        json={"email": "accomplice@example.com", "role_id": admin_role["id"]},
        headers=_csrf_headers(client),
    )
    assert invite_esc.status_code == 403

    # Switch session to Inviter Only (lacks rbac:assignment:manage)
    client.cookies.clear()
    await _register_and_login(client, email="inviter@example.com", full_name="Inviter User")
    acc_c = await client.post(
        "/api/v1/invitations/accept",
        json={"token": inv_c_token},
        headers=_csrf_headers(client),
    )
    assert acc_c.status_code == 200
    await client.post(
        "/api/v1/auth/switch-organization",
        json={"organization_id": org_id},
        headers=_csrf_headers(client),
    )
    # Assigning an explicit role_id without rbac:assignment:manage is forbidden
    inv_role_denied = await client.post(
        "/api/v1/invitations",
        json={"email": "someone@example.com", "role_id": member_role["id"]},
        headers=_csrf_headers(client),
    )
    assert inv_role_denied.status_code == 403


@pytest.mark.asyncio
async def test_task1_refresh_concurrency_and_replay_db_state(
    phase1_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Task 1: Verify sequential validity, replay revocation, and final DB auth_sessions state."""
    client, session_factory = phase1_client

    login = await _register_and_login(
        client,
        email="sess-audit@example.com",
        full_name="Session Auditor",
    )
    session_id = UUID(str(login["session_id"]))
    initial_refresh = client.cookies.get("bs_refresh_token")
    assert initial_refresh
    initial_jti = str(decode_jwt_token(initial_refresh, expected_type="refresh")["jti"])

    # 1. Completed rotation keeps replacement token valid
    rotated = await client.post("/api/v1/auth/refresh", headers=_csrf_headers(client))
    assert rotated.status_code == 200
    second_refresh = client.cookies.get("bs_refresh_token")
    assert second_refresh and second_refresh != initial_refresh
    second_jti = str(decode_jwt_token(second_refresh, expected_type="refresh")["jti"])

    me_ok = await client.get("/api/v1/auth/me")
    assert me_ok.status_code == 200

    async with session_factory() as db:
        row = (
            await db.execute(select(AuthSession).where(AuthSession.id == session_id))
        ).scalar_one()
        assert row.revoked_at is None
        assert row.previous_refresh_jti == initial_jti
        assert row.current_refresh_jti == second_jti

    # 2. Replay of initial token after completed rotation revokes entire session family
    client.cookies.set("bs_refresh_token", initial_refresh)
    replay = await client.post("/api/v1/auth/refresh", headers=_csrf_headers(client))
    assert replay.status_code == 401

    async with session_factory() as db:
        revoked_row = (
            await db.execute(select(AuthSession).where(AuthSession.id == session_id))
        ).scalar_one()
        assert revoked_row.revoked_at is not None
        assert revoked_row.revoke_reason == "refresh_token_reuse_detected"

    # Second (previously valid) token is now also invalidated due to family revocation
    client.cookies.set("bs_refresh_token", second_refresh)
    after_family_revoke = await client.post("/api/v1/auth/refresh", headers=_csrf_headers(client))
    assert after_family_revoke.status_code == 401


@pytest.mark.asyncio
async def test_inv02_rate_limit_role_preservation_org_state_and_replay(
    phase1_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """INV-02: Verify invite accept 429 limit, role merge/preservation, org state, and replay."""
    client, session_factory = phase1_client

    await _register_and_login(client, email="inv02-owner@example.com", full_name="Org Owner")
    org_resp = await client.post(
        "/api/v1/organizations",
        json={"name": "INV02 Org", "slug": "inv02-org"},
        headers=_csrf_headers(client),
    )
    assert org_resp.status_code == 201
    org_id = org_resp.json()["id"]

    # Create two custom roles A and B
    role_a_resp = await client.post(
        "/api/v1/roles",
        json={
            "name": "Role A",
            "slug": "role-a",
            "permission_codes": ["organizations:branches:read"],
        },
        headers=_csrf_headers(client),
    )
    role_b_resp = await client.post(
        "/api/v1/roles",
        json={
            "name": "Role B",
            "slug": "role-b",
            "permission_codes": ["users:membership:read"],
        },
        headers=_csrf_headers(client),
    )
    role_del_resp = await client.post(
        "/api/v1/roles",
        json={
            "name": "Role Temp",
            "slug": "role-temp",
            "permission_codes": ["organizations:branches:read"],
        },
        headers=_csrf_headers(client),
    )
    assert role_a_resp.status_code == 201
    assert role_b_resp.status_code == 201
    assert role_del_resp.status_code == 201
    role_a_id = role_a_resp.json()["id"]
    role_b_id = role_b_resp.json()["id"]
    role_del_id = role_del_resp.json()["id"]

    # Invite user with Role A
    clear_sent_invitation_emails()
    inv_a = await client.post(
        "/api/v1/invitations",
        json={"email": "inv02-member@example.com", "role_id": role_a_id},
        headers=_csrf_headers(client),
    )
    assert inv_a.status_code == 201
    assert "invite_token" not in inv_a.json()
    token_a = get_sent_invitation_emails()[-1].invite_token

    # Invite another user for deleted-role check, expired check, and revoked check
    clear_sent_invitation_emails()
    inv_deleted_role = await client.post(
        "/api/v1/invitations",
        json={"email": "inv02-other@example.com", "role_id": role_del_id},
        headers=_csrf_headers(client),
    )
    assert inv_deleted_role.status_code == 201
    assert "invite_token" not in inv_deleted_role.json()
    token_deleted_role = get_sent_invitation_emails()[-1].invite_token

    clear_sent_invitation_emails()
    inv_revoked = await client.post(
        "/api/v1/invitations",
        json={"email": "inv02-revoked@example.com"},
        headers=_csrf_headers(client),
    )
    assert inv_revoked.status_code == 201
    assert "invite_token" not in inv_revoked.json()
    rev_id = inv_revoked.json()["id"]
    token_revoked = get_sent_invitation_emails()[-1].invite_token
    revoke_res = await client.post(
        f"/api/v1/invitations/{rev_id}/revoke",
        headers=_csrf_headers(client),
    )
    assert revoke_res.status_code == 200

    # Delete role_del in DB to simulate role removal prior to acceptance
    async with session_factory() as db:
        await db.execute(delete(Role).where(Role.id == UUID(role_del_id)))
        await db.commit()

    # Check inv02-other cannot accept deleted role AND token stays pending
    client.cookies.clear()
    await _register_and_login(client, email="inv02-other@example.com", full_name="Other User")
    bad_role_accept = await client.post(
        "/api/v1/invitations/accept",
        json={"token": token_deleted_role},
        headers=_csrf_headers(client),
    )
    assert bad_role_accept.status_code == 400

    # Check inv02-revoked cannot accept revoked invitation
    client.cookies.clear()
    await _register_and_login(client, email="inv02-revoked@example.com", full_name="Revoked User")
    rev_accept = await client.post(
        "/api/v1/invitations/accept",
        json={"token": token_revoked},
        headers=_csrf_headers(client),
    )
    assert rev_accept.status_code == 404

    # Register & accept Role A for inv02-member
    client.cookies.clear()
    await _register_and_login(client, email="inv02-member@example.com", full_name="Member User")
    acc_a = await client.post(
        "/api/v1/invitations/accept",
        json={"token": token_a},
        headers=_csrf_headers(client),
    )
    assert acc_a.status_code == 200
    member_membership_id = acc_a.json()["membership_id"]

    # Suspend member as owner, re-invite with role_id=None -> Role A must be preserved!
    client.cookies.clear()
    await client.post(
        "/api/v1/auth/login",
        json={"email": "inv02-owner@example.com", "password": STRONG_PASSWORD},
    )
    sus = await client.patch(
        f"/api/v1/memberships/{member_membership_id}",
        json={"status": "suspended"},
        headers=_csrf_headers(client),
    )
    assert sus.status_code == 200

    clear_sent_invitation_emails()
    inv_default = await client.post(
        "/api/v1/invitations",
        json={"email": "inv02-member@example.com"},
        headers=_csrf_headers(client),
    )
    assert inv_default.status_code == 201
    assert "invite_token" not in inv_default.json()
    token_default = get_sent_invitation_emails()[-1].invite_token

    client.cookies.clear()
    await client.post(
        "/api/v1/auth/login",
        json={"email": "inv02-member@example.com", "password": STRONG_PASSWORD},
    )
    reacc_default = await client.post(
        "/api/v1/invitations/accept",
        json={"token": token_default},
        headers=_csrf_headers(client),
    )
    assert reacc_default.status_code == 200

    # Verify Role A was NOT deleted and member did NOT lose Role A
    sw = await client.post(
        "/api/v1/auth/switch-organization",
        json={"organization_id": org_id},
        headers=_csrf_headers(client),
    )
    assert sw.status_code == 200
    assert "organizations:branches:read" in sw.json()["permissions"]

    # Suspend member again, re-invite with Role B -> BOTH Role A and Role B merged!
    client.cookies.clear()
    await client.post(
        "/api/v1/auth/login",
        json={"email": "inv02-owner@example.com", "password": STRONG_PASSWORD},
    )
    await client.patch(
        f"/api/v1/memberships/{member_membership_id}",
        json={"status": "suspended"},
        headers=_csrf_headers(client),
    )
    clear_sent_invitation_emails()
    inv_b = await client.post(
        "/api/v1/invitations",
        json={"email": "inv02-member@example.com", "role_id": role_b_id},
        headers=_csrf_headers(client),
    )
    assert inv_b.status_code == 201
    assert "invite_token" not in inv_b.json()
    token_b = get_sent_invitation_emails()[-1].invite_token

    # Suspended organization rejects invitation acceptance cleanly (403) and keeps token pending
    from app.modules.organizations.models import Organization, OrganizationStatus

    async with session_factory() as db:
        await db.execute(
            update(Organization)
            .where(Organization.id == UUID(org_id))
            .values(status=OrganizationStatus.SUSPENDED.value)
        )
        await db.commit()

    client.cookies.clear()
    await client.post(
        "/api/v1/auth/login",
        json={"email": "inv02-member@example.com", "password": STRONG_PASSWORD},
    )
    suspended_accept = await client.post(
        "/api/v1/invitations/accept",
        json={"token": token_b},
        headers=_csrf_headers(client),
    )
    assert suspended_accept.status_code == 403

    # Reactivate org directly in DB and verify token_b works and merges Role A + Role B
    async with session_factory() as db:
        from app.modules.organizations.models import Organization

        await db.execute(
            update(Organization).where(Organization.id == UUID(org_id)).values(status="active")
        )
        await db.commit()

    merged_accept = await client.post(
        "/api/v1/invitations/accept",
        json={"token": token_b},
        headers=_csrf_headers(client),
    )
    assert merged_accept.status_code == 200
    sw_merged = await client.post(
        "/api/v1/auth/switch-organization",
        json={"organization_id": org_id},
        headers=_csrf_headers(client),
    )
    assert sw_merged.status_code == 200
    assert "organizations:branches:read" in sw_merged.json()["permissions"]
    assert "users:membership:read" in sw_merged.json()["permissions"]

    # Expired token test (repeated calls fail with 400)
    async with session_factory() as db:
        await db.execute(
            update(OrganizationInvitation)
            .where(OrganizationInvitation.email == "inv02-other@example.com")
            .values(expires_at=datetime.now(UTC) - timedelta(hours=1))
        )
        await db.commit()

    client.cookies.clear()
    await client.post(
        "/api/v1/auth/login",
        json={"email": "inv02-other@example.com", "password": STRONG_PASSWORD},
    )
    exp1 = await client.post(
        "/api/v1/invitations/accept",
        json={"token": token_deleted_role},
        headers=_csrf_headers(client),
    )
    exp2 = await client.post(
        "/api/v1/invitations/accept",
        json={"token": token_deleted_role},
        headers=_csrf_headers(client),
    )
    assert exp1.status_code == 400
    assert exp2.status_code == 400

    # Rate limiting: repeated calls exceed configured threshold -> HTTP 429
    reset_local_rate_limits()
    settings = get_settings()
    for idx in range(settings.INVITATION_ACCEPT_RATE_LIMIT_ATTEMPTS):
        attempt = await client.post(
            "/api/v1/invitations/accept",
            json={"token": f"invalid-token-probe-{idx:04d}-123456"},
            headers=_csrf_headers(client),
        )
        assert attempt.status_code == 404

    throttled = await client.post(
        "/api/v1/invitations/accept",
        json={"token": "invalid-token-probe-overflow-123456"},
        headers=_csrf_headers(client),
    )
    assert throttled.status_code == 429
    assert throttled.json()["error"]["code"] == "rate_limit_exceeded"


def test_org_slug_unique_violation_helper_does_not_mask_other_integrity_errors() -> None:
    """Task 3: Only uq_organizations_slug 23505 maps to duplicate slug ConflictError."""
    from types import SimpleNamespace

    from app.modules.organizations.service import _is_org_slug_unique_violation
    from sqlalchemy.exc import IntegrityError

    slug_pg = IntegrityError(
        "INSERT",
        {},
        SimpleNamespace(
            sqlstate="23505",
            diag=SimpleNamespace(constraint_name="uq_organizations_slug"),
        ),  # type: ignore[arg-type]
    )
    assert _is_org_slug_unique_violation(slug_pg) is True

    other_pg = IntegrityError(
        "INSERT",
        {},
        SimpleNamespace(
            sqlstate="23503",
            diag=SimpleNamespace(constraint_name="fk_branches_tenant_id_organizations"),
        ),  # type: ignore[arg-type]
    )
    assert _is_org_slug_unique_violation(other_pg) is False

    other_sqlite = IntegrityError(
        "INSERT",
        {},
        Exception("UNIQUE constraint failed: branches.code"),
    )
    assert _is_org_slug_unique_violation(other_sqlite) is False


@pytest.mark.asyncio
async def test_inv03_invitation_email_dispatched_and_token_never_logged(
    phase1_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """INV-03: Token is delivered via email backend, omitted from HTTP JSON, and never logged."""
    import logging

    client, _ = phase1_client
    await _register_and_login(client, email="inv03-owner@example.com", full_name="INV03 Owner")
    org_resp = await client.post(
        "/api/v1/organizations",
        json={"name": "INV03 Org", "slug": "inv03-org"},
        headers=_csrf_headers(client),
    )
    assert org_resp.status_code == 201

    clear_sent_invitation_emails()
    with caplog.at_level(logging.INFO):
        inv_resp = await client.post(
            "/api/v1/invitations",
            json={"email": "inv03-target@example.com"},
            headers=_csrf_headers(client),
        )
    assert inv_resp.status_code == 201
    payload = inv_resp.json()
    assert "invite_token" not in payload
    assert payload["delivery_status"] == "sent"

    sent = get_sent_invitation_emails()
    assert len(sent) == 1
    assert sent[0].to_email == "inv03-target@example.com"
    assert sent[0].organization_name == "INV03 Org"
    assert "/settings/users?invite_token=" in sent[0].accept_url
    assert sent[0].invite_token in sent[0].accept_url
    assert sent[0].invite_token not in caplog.text


def test_inv03_smtp_backend_requires_host_in_production_and_sends(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """INV-03: Staging/production rejects SMTP without SMTP_HOST, and SMTP backend dispatches."""
    import asyncio
    import smtplib

    from app.core import email as email_module
    from app.core.email import send_invitation_email

    with pytest.raises(ValidationError, match="SMTP_HOST must be configured"):
        Settings(
            _env_file=None,
            APP_ENV="production",
            DATABASE_URL="postgresql+asyncpg://user:pass@postgres:5432/business_suite",
            JWT_SECRET_KEY="a" * 64,
            ALLOWED_ORIGINS=["https://app.example.com"],
            COOKIE_SECURE=True,
            EMAIL_BACKEND="smtp",
            SMTP_HOST="",
        )

    sent_messages: list[str] = []

    class FakeSMTP:
        def __init__(self, host: str, port: int, timeout: int = 10) -> None:
            self.host = host
            self.port = port

        def __enter__(self) -> "FakeSMTP":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def starttls(self) -> None:
            return None

        def login(self, user: str, password: str) -> None:
            return None

        def send_message(self, msg: object) -> None:
            sent_messages.append(str(msg))

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    settings = Settings(
        _env_file=None,
        APP_ENV="development",
        EMAIL_BACKEND="smtp",
        SMTP_HOST="smtp.example.com",
        SMTP_PORT=587,
        SMTP_USERNAME="mailer",
        SMTP_PASSWORD="secret-password",
        SMTP_FROM_EMAIL="noreply@example.com",
    )
    monkeypatch.setattr(email_module, "get_settings", lambda: settings)
    asyncio.run(
        send_invitation_email(
            to_email="user@example.com",
            organization_id=UUID("00000000-0000-0000-0000-000000000001"),
            organization_name="SMTP Org",
            invitation_id=UUID("00000000-0000-0000-0000-000000000002"),
            invite_token="raw-smtp-token-xyz",
        )
    )
    assert len(sent_messages) == 1
    assert "raw-smtp-token-xyz" in sent_messages[0]
    assert "user@example.com" in sent_messages[0]


@pytest.mark.asyncio
async def test_sess02_logout_clears_cookies_even_with_expired_access_token(
    phase1_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """SESS-02: Logout revokes session via refresh token & clears cookies when access is expired."""
    client, session_factory = phase1_client
    reg = await _register_and_login(
        client, email="sess02@example.com", full_name="SESS02 User"
    )
    user_id = UUID(reg["user"]["id"])

    settings = get_settings()
    async with session_factory() as db:
        session_row = (
            await db.execute(select(AuthSession).where(AuthSession.user_id == user_id))
        ).scalar_one()
        session_id = session_row.id

    expired_access = jwt.encode(
        {
            "sub": str(user_id),
            "sid": str(session_id),
            "type": "access",
            "iss": "business-suite",
            "aud": settings.JWT_AUDIENCE,
            "iat": datetime.now(UTC) - timedelta(hours=2),
            "nbf": datetime.now(UTC) - timedelta(hours=2),
            "exp": datetime.now(UTC) - timedelta(minutes=5),
            "jti": "expired-jti",
        },
        settings.effective_jwt_secret,
        algorithm=settings.JWT_ALGORITHM,
    )
    client.cookies.set(settings.ACCESS_COOKIE_NAME, expired_access)

    logout_resp = await client.post(
        "/api/v1/auth/logout",
        json={"all_sessions": False},
        headers=_csrf_headers(client),
    )
    assert logout_resp.status_code == 204
    set_cookie_headers = logout_resp.headers.get_list("set-cookie")
    assert any(settings.ACCESS_COOKIE_NAME in h and "Max-Age=0" in h for h in set_cookie_headers)
    assert any(settings.REFRESH_COOKIE_NAME in h and "Max-Age=0" in h for h in set_cookie_headers)
    assert any(settings.CSRF_COOKIE_NAME in h and "Max-Age=0" in h for h in set_cookie_headers)

    async with session_factory() as db:
        refreshed_row = (
            await db.execute(select(AuthSession).where(AuthSession.id == session_id))
        ).scalar_one()
        assert refreshed_row.revoked_at is not None
        assert refreshed_row.revoke_reason == "logout"


@pytest.mark.asyncio
async def test_auth01_missing_email_login_equalizes_argon2_timing(
    phase1_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AUTH-01: Unknown email login still executes Argon2id verification against dummy hash."""
    from app.modules.authentication import service as auth_service

    client, _ = phase1_client
    verify_calls: list[str] = []
    original_verify = auth_service.verify_password

    def tracked_verify(plain_password: str, password_hash: str) -> bool:
        verify_calls.append(password_hash)
        return original_verify(plain_password, password_hash)

    monkeypatch.setattr(auth_service, "verify_password", tracked_verify)

    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": "nonexistent@example.com", "password": STRONG_PASSWORD},
    )
    assert resp.status_code == 401
    assert len(verify_calls) == 1
    assert verify_calls[0].startswith("$argon2id$")


def test_auth03_trusted_proxy_ip_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    """AUTH-03: Proxy headers are trusted only from configured TRUSTED_PROXY_CIDRS."""
    from app.core import security as security_module
    from app.core.security import resolve_client_ip
    from starlette.requests import Request

    def make_req(peer_ip: str, xff: str | None = None, x_real_ip: str | None = None) -> Request:
        headers: list[tuple[bytes, bytes]] = []
        if xff is not None:
            headers.append((b"x-forwarded-for", xff.encode("latin-1")))
        if x_real_ip is not None:
            headers.append((b"x-real-ip", x_real_ip.encode("latin-1")))
        return Request(
            {
                "type": "http",
                "method": "POST",
                "path": "/api/v1/auth/login",
                "headers": headers,
                "client": (peer_ip, 12345),
            }
        )

    # Untrusted peer cannot spoof X-Forwarded-For or X-Real-IP
    assert (
        resolve_client_ip(make_req("198.51.100.25", xff="203.0.113.9", x_real_ip="203.0.113.9"))
        == "198.51.100.25"
    )
    # Trusted proxy (127.0.0.1 default) resolves rightmost untrusted XFF hop
    assert (
        resolve_client_ip(make_req("127.0.0.1", xff="10.0.0.1, 203.0.113.42, 127.0.0.1"))
        == "203.0.113.42"
    )
    # Trusted proxy falls back to X-Real-IP when XFF is absent
    assert resolve_client_ip(make_req("127.0.0.1", x_real_ip="203.0.113.77")) == "203.0.113.77"

    # Pinned Compose subnet (172.28.0.0/24): client-spoofed XFF prefix is ignored in favor of
    # the rightmost untrusted hop appended by Nginx; adjacent subnets (172.29.0.10) are rejected.
    pinned_settings = Settings(TRUSTED_PROXY_CIDRS=["127.0.0.1/32", "::1/128", "172.28.0.0/24"])
    monkeypatch.setattr(security_module, "get_settings", lambda: pinned_settings)
    assert (
        resolve_client_ip(
            make_req("172.28.0.10", xff="1.2.3.4, 203.0.113.55", x_real_ip="203.0.113.55")
        )
        == "203.0.113.55"
    )
    assert (
        resolve_client_ip(
            make_req("172.29.0.10", xff="1.2.3.4, 203.0.113.55", x_real_ip="203.0.113.55")
        )
        == "172.29.0.10"
    )


@pytest.mark.asyncio
async def test_csrf01_origin_and_referer_validation(
    phase1_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """CSRF-01: State-changing requests with disallowed Origin or Referer are rejected (403)."""
    client, _ = phase1_client
    await _register_and_login(client, email="csrf01@example.com", full_name="CSRF01 User")

    evil_origin = await client.post(
        "/api/v1/organizations",
        json={"name": "Evil Origin Org", "slug": "evil-origin-org"},
        headers={**_csrf_headers(client), "Origin": "https://evil.example.com"},
    )
    assert evil_origin.status_code == 403

    evil_referer = await client.post(
        "/api/v1/organizations",
        json={"name": "Evil Referer Org", "slug": "evil-referer-org"},
        headers={**_csrf_headers(client), "Referer": "https://evil.example.com/attack"},
    )
    assert evil_referer.status_code == 403

    allowed_origin = await client.post(
        "/api/v1/organizations",
        json={"name": "Allowed Origin Org", "slug": "allowed-origin-org"},
        headers={**_csrf_headers(client), "Origin": "http://localhost:3000"},
    )
    assert allowed_origin.status_code == 201


@pytest.mark.asyncio
async def test_sess04_suspended_org_degrades_gracefully_and_blocks_tenant_routes(
    phase1_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """SESS-04: Suspended active org clears principal org context while blocking tenant routes."""
    from app.modules.organizations.models import Organization, OrganizationStatus

    client, session_factory = phase1_client
    await _register_and_login(client, email="sess04@example.com", full_name="SESS04 User")

    org1 = await client.post(
        "/api/v1/organizations",
        json={"name": "SESS04 Org One", "slug": "sess04-org-one"},
        headers=_csrf_headers(client),
    )
    assert org1.status_code == 201
    org1_id = org1.json()["id"]

    org2 = await client.post(
        "/api/v1/organizations",
        json={"name": "SESS04 Org Two", "slug": "sess04-org-two"},
        headers=_csrf_headers(client),
    )
    assert org2.status_code == 201
    org2_id = org2.json()["id"]

    # Suspend org2 directly in DB (simulating admin/platform suspension while session active)
    async with session_factory() as db:
        await db.execute(
            update(Organization)
            .where(Organization.id == UUID(org2_id))
            .values(status=OrganizationStatus.SUSPENDED.value)
        )
        await db.commit()

    # Tenant-scoped route (require_permission / require_active_organization) returns 403
    tenant_resp = await client.get("/api/v1/organizations/current")
    assert tenant_resp.status_code == 403

    # Principal-only routes degrade gracefully: active_organization cleared, user can switch
    me_resp = await client.get("/api/v1/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.json()["active_organization"] is None
    assert me_resp.json()["permissions"] == []

    orgs_resp = await client.get("/api/v1/organizations")
    assert orgs_resp.status_code == 200
    assert any(o["id"] == org1_id for o in orgs_resp.json()["items"])

    switch_resp = await client.post(
        "/api/v1/auth/switch-organization",
        json={"organization_id": org1_id},
        headers=_csrf_headers(client),
    )
    assert switch_resp.status_code == 200
    assert switch_resp.json()["active_organization"]["id"] == org1_id

    # Tenant route now succeeds under org1
    ok_tenant = await client.get("/api/v1/organizations/current")
    assert ok_tenant.status_code == 200
    assert ok_tenant.json()["id"] == org1_id


@pytest.mark.asyncio
async def test_sess03_token_and_cookie_expiry_clamped_to_session_expires_at(
    phase1_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """SESS-03: Refresh/access exp and cookie Max-Age clamp to auth_session.expires_at."""
    import re

    from app.modules.authentication.service import switch_session_organization
    from starlette.requests import Request

    client, session_factory = phase1_client
    reg = await _register_and_login(client, email="sess03@example.com", full_name="SESS03 User")
    user_id = UUID(reg["user"]["id"])

    org_resp = await client.post(
        "/api/v1/organizations",
        json={"name": "SESS03 Org", "slug": "sess03-org"},
        headers=_csrf_headers(client),
    )
    assert org_resp.status_code == 201
    org_id = UUID(org_resp.json()["id"])

    settings = get_settings()
    short_ceiling = datetime.now(UTC) + timedelta(seconds=120)
    async with session_factory() as db:
        await db.execute(
            update(AuthSession)
            .where(AuthSession.user_id == user_id)
            .values(expires_at=short_ceiling)
        )
        await db.commit()
        session_row = (
            await db.execute(select(AuthSession).where(AuthSession.user_id == user_id))
        ).scalar_one()
        session_id = session_row.id

    ref_resp = await client.post("/api/v1/auth/refresh", headers=_csrf_headers(client))
    assert ref_resp.status_code == 200

    access_cookie = client.cookies.get(settings.ACCESS_COOKIE_NAME)
    refresh_cookie = client.cookies.get(settings.REFRESH_COOKIE_NAME)
    assert access_cookie and refresh_cookie
    access_claims = decode_jwt_token(access_cookie, expected_type="access")
    refresh_claims = decode_jwt_token(refresh_cookie, expected_type="refresh")
    assert access_claims["exp"] <= int(short_ceiling.timestamp()) + 1
    assert refresh_claims["exp"] <= int(short_ceiling.timestamp()) + 1

    for header_val in ref_resp.headers.get_list("set-cookie"):
        match = re.search(r"Max-Age=(\d+)", header_val)
        assert match is not None
        assert int(match.group(1)) <= 120

    sw_resp = await client.post(
        "/api/v1/auth/switch-organization",
        json={"organization_id": str(org_id)},
        headers=_csrf_headers(client),
    )
    assert sw_resp.status_code == 200
    for header_val in sw_resp.headers.get_list("set-cookie"):
        match = re.search(r"Max-Age=(\d+)", header_val)
        assert match is not None
        assert int(match.group(1)) <= 120

    # Expired session is rejected in switch_session_organization even before access exp
    async with session_factory() as db:
        await db.execute(
            update(AuthSession)
            .where(AuthSession.id == session_id)
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=5))
        )
        await db.commit()
        dummy_req = Request({"type": "http", "method": "POST", "path": "/", "headers": []})
        with pytest.raises(UnauthorizedError, match="expired"):
            await switch_session_organization(
                db,
                user_id=user_id,
                session_id=session_id,
                target_organization_id=org_id,
                request=dummy_req,
            )


@pytest.mark.asyncio
async def test_csrf01_session_binding_rejects_foreign_or_unbound_csrf_tokens(
    phase1_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """CSRF-01: Double-submit CSRF tokens are HMAC-bound to the active session ID."""
    client, _ = phase1_client
    settings = get_settings()

    await _register_and_login(client, email="csrf-b@example.com", full_name="CSRF User B")
    foreign_csrf = client.cookies.get(settings.CSRF_COOKIE_NAME)
    assert foreign_csrf and "." in foreign_csrf

    client.cookies.clear()
    await _register_and_login(client, email="csrf-a@example.com", full_name="CSRF User A")
    own_csrf = client.cookies.get(settings.CSRF_COOKIE_NAME)
    assert own_csrf and "." in own_csrf and own_csrf != foreign_csrf

    # Unbound arbitrary matching cookie+header is rejected
    client.cookies.delete(settings.CSRF_COOKIE_NAME)
    client.cookies.set(settings.CSRF_COOKIE_NAME, "unbound-csrf-value")
    unbound = await client.post(
        "/api/v1/organizations",
        json={"name": "Unbound Org", "slug": "unbound-org"},
        headers={settings.CSRF_HEADER_NAME: "unbound-csrf-value"},
    )
    assert unbound.status_code == 403

    # Session B's valid CSRF token cannot be used on Session A (cookie-tossing defense)
    client.cookies.delete(settings.CSRF_COOKIE_NAME)
    client.cookies.set(settings.CSRF_COOKIE_NAME, foreign_csrf)
    cross_session = await client.post(
        "/api/v1/organizations",
        json={"name": "Foreign Org", "slug": "foreign-org"},
        headers={settings.CSRF_HEADER_NAME: foreign_csrf},
    )
    assert cross_session.status_code == 403

    # Session A's own bound CSRF token works for refresh and write endpoints
    client.cookies.delete(settings.CSRF_COOKIE_NAME)
    client.cookies.set(settings.CSRF_COOKIE_NAME, own_csrf)
    ref_resp = await client.post(
        "/api/v1/auth/refresh",
        headers={settings.CSRF_HEADER_NAME: own_csrf},
    )
    assert ref_resp.status_code == 200
    refreshed_csrf = ref_resp.cookies.get(settings.CSRF_COOKIE_NAME)
    assert refreshed_csrf and "." in refreshed_csrf
    client.cookies.delete(settings.CSRF_COOKIE_NAME)
    client.cookies.set(settings.CSRF_COOKIE_NAME, refreshed_csrf)
    org_resp = await client.post(
        "/api/v1/organizations",
        json={"name": "Bound Org", "slug": "bound-org"},
        headers=_csrf_headers(client),
    )
    assert org_resp.status_code == 201


def test_audit01_metadata_sanitization_substring_depth_and_size_caps() -> None:
    """AUDIT-01: Substring redaction and depth/item/string/total-byte caps are enforced."""
    from app.modules.audit.service import _bounded_metadata_dict, sanitize_metadata

    nested: dict[str, object] = {"leaf": "ok"}
    for _ in range(10):
        nested = {"child": nested}

    result = sanitize_metadata(
        {
            "smtp_password": "secret-value",
            "x_api_key_header": "key-123",
            "long_text": "a" * 1000,
            "many_items": list(range(80)),
            "deep": nested,
        }
    )
    assert result["smtp_password"] == "[REDACTED]"
    assert result["x_api_key_header"] == "[REDACTED]"
    assert result["long_text"].endswith("...[TRUNCATED]")
    assert len(result["long_text"]) < 550
    assert len(result["many_items"]) == 51
    assert result["many_items"][-1] == "[+30 more]"

    # Deep nesting is capped at _MAX_METADATA_DEPTH
    cursor: object = result["deep"]
    depth = 0
    while isinstance(cursor, dict) and "child" in cursor:
        cursor = cursor["child"]
        depth += 1
    assert cursor == "[TRUNCATED_DEPTH]"
    assert depth <= 6

    # Total serialized byte budget cap
    huge = {f"k{i}": "x" * 450 for i in range(45)}
    bounded = _bounded_metadata_dict(huge)
    assert bounded["_truncated"] is True
    assert bounded["original_bytes"] > 16_384


@pytest.mark.asyncio
async def test_org01_blocks_self_suspend_and_self_archive(
    phase1_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """ORG-01: PATCH /organizations/current rejects self-suspension and self-archiving (403)."""
    client, _ = phase1_client
    await _register_and_login(client, email="org01@example.com", full_name="ORG01 Owner")
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "ORG01 Corp", "slug": "org01-corp"},
        headers=_csrf_headers(client),
    )
    assert org.status_code == 201

    for blocked_status in ("suspended", "archived"):
        resp = await client.patch(
            "/api/v1/organizations/current",
            json={"status": blocked_status},
            headers=_csrf_headers(client),
        )
        assert resp.status_code == 403

    rename_resp = await client.patch(
        "/api/v1/organizations/current",
        json={"name": "ORG01 Renamed"},
        headers=_csrf_headers(client),
    )
    assert rename_resp.status_code == 200
    assert rename_resp.json()["name"] == "ORG01 Renamed"
    assert rename_resp.json()["status"] == "active"
