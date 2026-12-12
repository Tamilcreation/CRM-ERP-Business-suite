"""Sub-Phase 2C CRM tests for Notes and Activities."""

import hashlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from app.common.models import Base
from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.idempotency import IdempotencyKey
from app.main import create_app
from app.modules.audit.models import AuditLog
from app.modules.authentication.rate_limit import reset_local_rate_limits
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

STRONG_PASSWORD = "Enterprise#Pass2026!"


@pytest_asyncio.fixture
async def crm2c_client(
    crm_offline_redis: None,
) -> AsyncIterator[tuple[AsyncClient, async_sessionmaker[AsyncSession]]]:
    get_settings.cache_clear()
    reset_local_rate_limits()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_db_session] = _override_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            yield client, factory
    finally:
        await engine.dispose()


def _csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies.get("bs_csrf_token", "")}


async def _register_and_login(
    client: AsyncClient, *, email: str, full_name: str
) -> dict[str, object]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": STRONG_PASSWORD, "full_name": full_name},
    )
    assert reg.status_code == 201, reg.text
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": STRONG_PASSWORD},
    )
    assert login.status_code == 200, login.text
    return dict(login.json())


async def _invite_and_accept_role(
    admin_client: AsyncClient,
    *,
    email: str,
    full_name: str,
    role_id: str,
) -> AsyncClient:
    inv = await admin_client.post(
        "/api/v1/invitations",
        json={"email": email, "role_id": role_id},
        headers=_csrf(admin_client),
    )
    assert inv.status_code == 201, inv.text

    from app.core.email import get_sent_invitation_emails

    raw_token = get_sent_invitation_emails()[-1].invite_token

    member_client = AsyncClient(transport=admin_client._transport, base_url="http://testserver")
    await _register_and_login(member_client, email=email, full_name=full_name)
    acc = await member_client.post(
        "/api/v1/invitations/accept",
        json={"token": raw_token},
        headers=_csrf(member_client),
    )
    assert acc.status_code == 200, acc.text
    relogin = await member_client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": STRONG_PASSWORD},
    )
    assert relogin.status_code == 200, relogin.text
    return member_client


async def _setup_org_and_users(
    client: AsyncClient, factory: async_sessionmaker[AsyncSession]
) -> dict[str, object]:
    await _register_and_login(
        client, email=f"admin-{uuid4().hex[:6]}@acme.example.com", full_name="Admin User"
    )
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Acme Corp", "slug": f"acme-{uuid4().hex[:6]}"},
        headers=_csrf(client),
    )
    assert org.status_code == 201, org.text
    tenant_id = UUID(org.json()["id"])

    roles = (await client.get("/api/v1/roles")).json()["items"]
    rep_role_id = next(r["id"] for r in roles if r["slug"] == "sales_rep")
    mgr_role_id = next(r["id"] for r in roles if r["slug"] == "sales_manager")
    ro_role_id = next(r["id"] for r in roles if r["slug"] == "read_only")

    rep_a = await _invite_and_accept_role(
        client,
        email=f"repa-{uuid4().hex[:6]}@acme.example.com",
        full_name="Rep Alpha",
        role_id=rep_role_id,
    )
    rep_b = await _invite_and_accept_role(
        client,
        email=f"repb-{uuid4().hex[:6]}@acme.example.com",
        full_name="Rep Beta",
        role_id=rep_role_id,
    )
    manager = await _invite_and_accept_role(
        client,
        email=f"mgr-{uuid4().hex[:6]}@acme.example.com",
        full_name="Manager One",
        role_id=mgr_role_id,
    )
    read_only = await _invite_and_accept_role(
        client,
        email=f"ro-{uuid4().hex[:6]}@acme.example.com",
        full_name="Read Only",
        role_id=ro_role_id,
    )
    return {
        "tenant_id": tenant_id,
        "admin": client,
        "rep_a": rep_a,
        "rep_b": rep_b,
        "manager": manager,
        "read_only": read_only,
    }


@pytest.mark.asyncio
async def test_notes_and_activities_crud_nulls_validation_and_audit(
    crm2c_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    admin, factory = crm2c_client
    ctx = await _setup_org_and_users(admin, factory)
    tenant_id = ctx["tenant_id"]
    rep_a = ctx["rep_a"]
    manager = ctx["manager"]
    read_only = ctx["read_only"]
    assert isinstance(rep_a, AsyncClient)
    assert isinstance(manager, AsyncClient)
    assert isinstance(read_only, AsyncClient)

    try:
        # Create parent account, contact, lead
        acc = await rep_a.post(
            "/api/v1/crm/accounts",
            json={"name": "Globex Industries"},
            headers=_csrf(rep_a),
        )
        assert acc.status_code == 201, acc.text
        account_id = acc.json()["id"]

        contact = await rep_a.post(
            "/api/v1/crm/contacts",
            json={
                "account_id": account_id,
                "first_name": "Jane",
                "last_name": "Doe",
                "email": "jane@globex.example.com",
            },
            headers=_csrf(rep_a),
        )
        assert contact.status_code == 201, contact.text

        lead = await rep_a.post(
            "/api/v1/crm/leads",
            json={"first_name": "Bob", "last_name": "Buyer", "email": "bob@buyer.example.com"},
            headers=_csrf(rep_a),
        )
        assert lead.status_code == 201, lead.text
        lead_id = lead.json()["id"]

        # Read-only denied create
        ro_note = await read_only.post(
            "/api/v1/crm/notes",
            json={"entity_type": "lead", "entity_id": lead_id, "body": "Blocked"},
            headers=_csrf(read_only),
        )
        assert ro_note.status_code == 403

        # Create Note with embedded parent summary and verify AUDIT-01 omits body
        secret_note_body = "CONFIDENTIAL_NOTE_BODY_9911"
        note_res = await rep_a.post(
            "/api/v1/crm/notes",
            json={"entity_type": "lead", "entity_id": lead_id, "body": secret_note_body},
            headers=_csrf(rep_a),
        )
        assert note_res.status_code == 201, note_res.text
        note_data = note_res.json()
        assert note_data["parent"] == {
            "type": "lead",
            "id": lead_id,
            "label": "Bob Buyer",
        }
        assert note_data["version"] == 1

        # Immutable parent field rejected on PATCH (422 extra="forbid")
        bad_patch = await rep_a.patch(
            f"/api/v1/crm/notes/{note_data['id']}",
            json={"body": "Updated", "expected_version": 1, "entity_id": account_id},
            headers=_csrf(rep_a),
        )
        assert bad_patch.status_code == 422

        # Explicit null on required body rejected (422)
        null_body = await rep_a.patch(
            f"/api/v1/crm/notes/{note_data['id']}",
            json={"body": None, "expected_version": 1},
            headers=_csrf(rep_a),
        )
        assert null_body.status_code == 422

        # Stale expected_version returns 409; valid update bumps version
        upd_note = await rep_a.patch(
            f"/api/v1/crm/notes/{note_data['id']}",
            json={"body": "Refined 100% scope_item", "expected_version": 1},
            headers=_csrf(rep_a),
        )
        assert upd_note.status_code == 200, upd_note.text
        assert upd_note.json()["version"] == 2

        stale_note = await rep_a.patch(
            f"/api/v1/crm/notes/{note_data['id']}",
            json={"body": "Stale", "expected_version": 1},
            headers=_csrf(rep_a),
        )
        assert stale_note.status_code == 409

        # Naive and >5m future occurred_at rejected with 422
        naive_act = await rep_a.post(
            "/api/v1/crm/activities",
            json={
                "entity_type": "lead",
                "entity_id": lead_id,
                "activity_type": "call",
                "subject": "Intro call",
                "occurred_at": "2026-12-01T10:00:00",
            },
            headers=_csrf(rep_a),
        )
        assert naive_act.status_code == 422

        future_act = await rep_a.post(
            "/api/v1/crm/activities",
            json={
                "entity_type": "lead",
                "entity_id": lead_id,
                "activity_type": "call",
                "subject": "Future call",
                "occurred_at": (datetime.now(UTC) + timedelta(minutes=10)).isoformat(),
            },
            headers=_csrf(rep_a),
        )
        assert future_act.status_code == 422

        # Create Activity with optional fields
        secret_act_summary = "SECRET_ACTIVITY_SUMMARY_7722"
        act_res = await rep_a.post(
            "/api/v1/crm/activities",
            json={
                "entity_type": "contact",
                "entity_id": contact.json()["id"],
                "activity_type": "meeting",
                "subject": "Discovery 100% session_a",
                "summary": secret_act_summary,
                "outcome": "Scheduled demo",
                "duration_minutes": 45,
            },
            headers=_csrf(rep_a),
        )
        assert act_res.status_code == 201, act_res.text
        act_data = act_res.json()
        assert act_data["parent"] == {
            "type": "contact",
            "id": contact.json()["id"],
            "label": "Jane Doe",
        }

        # Clear optional activity fields explicitly via null; reject null on subject
        bad_act_null = await rep_a.patch(
            f"/api/v1/crm/activities/{act_data['id']}",
            json={"subject": None, "expected_version": 1},
            headers=_csrf(rep_a),
        )
        assert bad_act_null.status_code == 422

        clr_act = await rep_a.patch(
            f"/api/v1/crm/activities/{act_data['id']}",
            json={
                "summary": None,
                "outcome": None,
                "duration_minutes": None,
                "expected_version": 1,
            },
            headers=_csrf(rep_a),
        )
        assert clr_act.status_code == 200, clr_act.text
        assert clr_act.json()["summary"] is None
        assert clr_act.json()["outcome"] is None
        assert clr_act.json()["duration_minutes"] is None
        assert clr_act.json()["subject"] == "Discovery 100% session_a"

        # LIKE wildcard escaping and query validation
        note_other = await rep_a.post(
            "/api/v1/crm/notes",
            json={"entity_type": "lead", "entity_id": lead_id, "body": "1000 scopeXitem"},
            headers=_csrf(rep_a),
        )
        assert note_other.status_code == 201

        search_pct = await rep_a.get("/api/v1/crm/notes", params={"q": "100%"})
        assert search_pct.status_code == 200
        assert [i["id"] for i in search_pct.json()["items"]] == [upd_note.json()["id"]]

        search_us = await rep_a.get("/api/v1/crm/notes", params={"q": "scope_item"})
        assert search_us.status_code == 200
        assert [i["id"] for i in search_us.json()["items"]] == [upd_note.json()["id"]]

        too_long_q = await rep_a.get("/api/v1/crm/notes", params={"q": "x" * 201})
        assert too_long_q.status_code == 422

        missing_type = await rep_a.get("/api/v1/crm/notes", params={"entity_id": lead_id})
        assert missing_type.status_code == 422

        naive_date_filter = await rep_a.get(
            "/api/v1/crm/activities", params={"date_from": "2026-12-01T10:00:00"}
        )
        assert naive_date_filter.status_code == 422

        # Author-only vs Manager moderation on shared account note
        mgr_note = await manager.post(
            "/api/v1/crm/notes",
            json={"entity_type": "account", "entity_id": account_id, "body": "Manager note"},
            headers=_csrf(manager),
        )
        assert mgr_note.status_code == 201

        rep_edit_mgr = await rep_a.patch(
            f"/api/v1/crm/notes/{mgr_note.json()['id']}",
            json={"body": "Hijack", "expected_version": 1},
            headers=_csrf(rep_a),
        )
        assert rep_edit_mgr.status_code == 403

        mgr_edit_rep = await manager.patch(
            f"/api/v1/crm/notes/{upd_note.json()['id']}",
            json={"body": "Manager edited", "expected_version": 2},
            headers=_csrf(manager),
        )
        assert mgr_edit_rep.status_code == 200

        del_note = await manager.delete(
            f"/api/v1/crm/notes/{mgr_note.json()['id']}", headers=_csrf(manager)
        )
        assert del_note.status_code == 204
        assert (await manager.get(f"/api/v1/crm/notes/{mgr_note.json()['id']}")).status_code == 404

        # Verify AUDIT-01: never log sensitive note body or activity summary in audit metadata
        async with factory() as session:
            logs = (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.tenant_id == tenant_id,
                        AuditLog.action.like("crm.%"),
                    )
                )
            ).scalars().all()
        actions = {log.action for log in logs}
        assert {"crm.note.created", "crm.note.updated", "crm.note.deleted"}.issubset(actions)
        assert {"crm.activity.created", "crm.activity.updated"}.issubset(actions)
        serialized_meta = str([log.metadata_json for log in logs])
        assert secret_note_body not in serialized_meta
        assert secret_act_summary not in serialized_meta
    finally:
        await rep_a.aclose()
        await ctx["rep_b"].aclose()  # type: ignore[union-attr]
        await manager.aclose()
        await read_only.aclose()


@pytest.mark.asyncio
async def test_notes_and_activities_idempotency_and_lead_rules(
    crm2c_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    admin, factory = crm2c_client
    ctx = await _setup_org_and_users(admin, factory)
    tenant_id = ctx["tenant_id"]
    rep_a = ctx["rep_a"]
    manager = ctx["manager"]
    assert isinstance(rep_a, AsyncClient)
    assert isinstance(manager, AsyncClient)

    try:
        # Unassigned lead: Rep A cannot attach note/activity until claiming (409),
        # while Manager with crm:leads:read_all CAN write.
        unassigned_lead = await admin.post(
            "/api/v1/crm/leads",
            json={
                "first_name": "Un",
                "last_name": "Assigned",
                "email": "unassigned@acme.example.com",
            },
            headers=_csrf(admin),
        )
        assert unassigned_lead.status_code == 201
        ulead_id = unassigned_lead.json()["id"]

        rep_blocked_note = await rep_a.post(
            "/api/v1/crm/notes",
            json={"entity_type": "lead", "entity_id": ulead_id, "body": "Try before claim"},
            headers=_csrf(rep_a),
        )
        assert rep_blocked_note.status_code == 409

        mgr_ok_act = await manager.post(
            "/api/v1/crm/activities",
            json={
                "entity_type": "lead",
                "entity_id": ulead_id,
                "activity_type": "email",
                "subject": "Manager outreach",
            },
            headers=_csrf(manager),
        )
        assert mgr_ok_act.status_code == 201

        # Rep claims lead -> can now add note & activity; idempotency replay/mismatch/in-flight
        claim = await rep_a.post(f"/api/v1/crm/leads/{ulead_id}/claim", headers=_csrf(rep_a))
        assert claim.status_code == 200

        idem_headers = {**_csrf(rep_a), "Idempotency-Key": "note-key-1"}
        n1 = await rep_a.post(
            "/api/v1/crm/notes",
            json={"entity_type": "lead", "entity_id": ulead_id, "body": "First call note"},
            headers=idem_headers,
        )
        assert n1.status_code == 201
        n1_replay = await rep_a.post(
            "/api/v1/crm/notes",
            json={"entity_type": "lead", "entity_id": ulead_id, "body": "First call note"},
            headers=idem_headers,
        )
        assert n1_replay.status_code == 201
        assert n1_replay.json()["id"] == n1.json()["id"]

        n1_mismatch = await rep_a.post(
            "/api/v1/crm/notes",
            json={"entity_type": "lead", "entity_id": ulead_id, "body": "Different body"},
            headers=idem_headers,
        )
        assert n1_mismatch.status_code == 422

        # In-progress idempotency conflict (409) for activities
        async with factory.begin() as session:
            session.add(
                IdempotencyKey(
                    tenant_id=tenant_id,
                    actor_user_id=uuid4(),
                    scope="crm.activity.create",
                    key_hash=hashlib.sha256(b"act-in-flight").hexdigest(),
                    request_hash="pending",
                    status="in_progress",
                    expires_at=datetime.now(UTC) + timedelta(hours=1),
                )
            )
        in_flight = await rep_a.post(
            "/api/v1/crm/activities",
            json={
                "entity_type": "lead",
                "entity_id": ulead_id,
                "activity_type": "call",
                "subject": "Any",
            },
            headers={**_csrf(rep_a), "Idempotency-Key": "act-in-flight"},
        )
        assert in_flight.status_code == 409

        # Convert lead -> notes still accepted (201), activities rejected (409)
        conv = await rep_a.post(
            f"/api/v1/crm/leads/{ulead_id}/convert",
            json={"account_name": "Converted Co", "create_deal": False},
            headers={**_csrf(rep_a), "Idempotency-Key": "conv-key-1"},
        )
        assert conv.status_code == 200, conv.text

        note_after_conv = await rep_a.post(
            "/api/v1/crm/notes",
            json={"entity_type": "lead", "entity_id": ulead_id, "body": "Post conversion note"},
            headers=_csrf(rep_a),
        )
        assert note_after_conv.status_code == 201

        act_after_conv = await rep_a.post(
            "/api/v1/crm/activities",
            json={
                "entity_type": "lead",
                "entity_id": ulead_id,
                "activity_type": "call",
                "subject": "Late activity",
            },
            headers=_csrf(rep_a),
        )
        assert act_after_conv.status_code == 409
    finally:
        await rep_a.aclose()
        await ctx["rep_b"].aclose()  # type: ignore[union-attr]
        await manager.aclose()
        await ctx["read_only"].aclose()  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_notes_and_activities_hidden_parent_non_disclosure(
    crm2c_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    admin, factory = crm2c_client
    ctx = await _setup_org_and_users(admin, factory)
    rep_a = ctx["rep_a"]
    rep_b = ctx["rep_b"]
    assert isinstance(rep_a, AsyncClient)
    assert isinstance(rep_b, AsyncClient)

    try:
        # Rep A creates an owned lead + deal; Rep B creates an owned lead
        lead_a = await rep_a.post(
            "/api/v1/crm/leads",
            json={
                "first_name": "Secret",
                "last_name": "Alpha",
                "email": "secret-a@acme.example.com",
            },
            headers=_csrf(rep_a),
        )
        assert lead_a.status_code == 201
        lead_a_id = lead_a.json()["id"]

        lead_b = await rep_b.post(
            "/api/v1/crm/leads",
            json={
                "first_name": "Public",
                "last_name": "Beta",
                "email": "public-b@acme.example.com",
            },
            headers=_csrf(rep_b),
        )
        assert lead_b.status_code == 201
        lead_b_id = lead_b.json()["id"]

        note_a = await rep_a.post(
            "/api/v1/crm/notes",
            json={"entity_type": "lead", "entity_id": lead_a_id, "body": "Alpha confidential"},
            headers=_csrf(rep_a),
        )
        assert note_a.status_code == 201
        note_a_id = note_a.json()["id"]

        act_a = await rep_a.post(
            "/api/v1/crm/activities",
            json={
                "entity_type": "lead",
                "entity_id": lead_a_id,
                "activity_type": "call",
                "subject": "Alpha private call",
            },
            headers=_csrf(rep_a),
        )
        assert act_a.status_code == 201
        act_a_id = act_a.json()["id"]

        note_b = await rep_b.post(
            "/api/v1/crm/notes",
            json={"entity_type": "lead", "entity_id": lead_b_id, "body": "Beta own note"},
            headers=_csrf(rep_b),
        )
        assert note_b.status_code == 201

        # Rep B cannot reach Rep A's note/activity directly or via parent filter (404)
        for method, url, kwargs in (
            ("GET", f"/api/v1/crm/notes/{note_a_id}", {}),
            (
                "PATCH",
                f"/api/v1/crm/notes/{note_a_id}",
                {"json": {"body": "x", "expected_version": 1}, "headers": _csrf(rep_b)},
            ),
            ("GET", f"/api/v1/crm/activities/{act_a_id}", {}),
            (
                "PATCH",
                f"/api/v1/crm/activities/{act_a_id}",
                {"json": {"subject": "x", "expected_version": 1}, "headers": _csrf(rep_b)},
            ),
            ("GET", f"/api/v1/crm/notes?entity_type=lead&entity_id={lead_a_id}", {}),
            ("GET", f"/api/v1/crm/activities?entity_type=lead&entity_id={lead_a_id}", {}),
            (
                "POST",
                "/api/v1/crm/notes",
                {
                    "json": {"entity_type": "lead", "entity_id": lead_a_id, "body": "x"},
                    "headers": _csrf(rep_b),
                },
            ),
            (
                "POST",
                "/api/v1/crm/activities",
                {
                    "json": {
                        "entity_type": "lead",
                        "entity_id": lead_a_id,
                        "activity_type": "call",
                        "subject": "x",
                    },
                    "headers": _csrf(rep_b),
                },
            ),
        ):
            res = await getattr(rep_b, method.lower())(url, **kwargs)
            assert res.status_code == 404, f"{method} {url} -> {res.status_code}: {res.text}"

        # Unfiltered lists for Rep B omit Rep A's children in both items and meta.total
        notes_list = await rep_b.get("/api/v1/crm/notes")
        assert notes_list.status_code == 200
        assert notes_list.json()["meta"]["total"] == 1
        assert [i["id"] for i in notes_list.json()["items"]] == [note_b.json()["id"]]

        acts_list = await rep_b.get("/api/v1/crm/activities")
        assert acts_list.status_code == 200
        assert acts_list.json()["meta"]["total"] == 0
        assert acts_list.json()["items"] == []
    finally:
        await rep_a.aclose()
        await rep_b.aclose()
        await ctx["manager"].aclose()  # type: ignore[union-attr]
        await ctx["read_only"].aclose()  # type: ignore[union-attr]
