"""Sub-Phase 2C CRM tests for the combined chronological Timeline endpoint."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from app.common.models import Base
from app.core.config import get_settings
from app.core.database import get_db_session
from app.main import create_app
from app.modules.authentication.rate_limit import reset_local_rate_limits
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

STRONG_PASSWORD = "Enterprise#Pass2026!"


@pytest_asyncio.fixture
async def crm2c_tl_client(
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
) -> tuple[AsyncClient, str]:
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
    membership_id = str(acc.json()["membership_id"])
    relogin = await member_client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": STRONG_PASSWORD},
    )
    assert relogin.status_code == 200, relogin.text
    return member_client, membership_id


@pytest.mark.asyncio
async def test_timeline_ordering_filtering_permissions_and_non_disclosure(
    crm2c_tl_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    admin, _ = crm2c_tl_client
    await _register_and_login(
        admin, email=f"tladmin-{uuid4().hex[:6]}@acme.example.com", full_name="TL Admin"
    )
    org = await admin.post(
        "/api/v1/organizations",
        json={"name": "Timeline Corp", "slug": f"tlcorp-{uuid4().hex[:6]}"},
        headers=_csrf(admin),
    )
    assert org.status_code == 201
    roles = (await admin.get("/api/v1/roles")).json()["items"]
    rep_role_id = next(r["id"] for r in roles if r["slug"] == "sales_rep")

    # Custom notes-only reader for the account to verify permission-filtered kind merging
    notes_only_role = await admin.post(
        "/api/v1/roles",
        json={
            "name": "Notes Only",
            "slug": f"notes-only-{uuid4().hex[:6]}",
            "permission_codes": ["crm:accounts:read_all", "crm:notes:read"],
        },
        headers=_csrf(admin),
    )
    assert notes_only_role.status_code == 201
    no_2c_role = await admin.post(
        "/api/v1/roles",
        json={
            "name": "Accounts No 2C",
            "slug": f"no-2c-{uuid4().hex[:6]}",
            "permission_codes": ["crm:accounts:read_all"],
        },
        headers=_csrf(admin),
    )
    assert no_2c_role.status_code == 201

    rep_a, rep_a_mid = await _invite_and_accept_role(
        admin,
        email=f"tlrepa-{uuid4().hex[:6]}@acme.example.com",
        full_name="Rep A",
        role_id=rep_role_id,
    )
    rep_b, _ = await _invite_and_accept_role(
        admin,
        email=f"tlrepb-{uuid4().hex[:6]}@acme.example.com",
        full_name="Rep B",
        role_id=rep_role_id,
    )
    notes_viewer, _ = await _invite_and_accept_role(
        admin,
        email=f"tlnote-{uuid4().hex[:6]}@acme.example.com",
        full_name="Notes Viewer",
        role_id=notes_only_role.json()["id"],
    )
    no_2c_user, _ = await _invite_and_accept_role(
        admin,
        email=f"tlno2c-{uuid4().hex[:6]}@acme.example.com",
        full_name="No 2C",
        role_id=no_2c_role.json()["id"],
    )

    try:
        acc = await rep_a.post(
            "/api/v1/crm/accounts",
            json={"name": "Timeline Target Co"},
            headers=_csrf(rep_a),
        )
        assert acc.status_code == 201
        acc_id = acc.json()["id"]

        now = datetime.now(UTC)
        # Activity with occurred_at 2 days ago (oldest event_at)
        act = await rep_a.post(
            "/api/v1/crm/activities",
            json={
                "entity_type": "account",
                "entity_id": acc_id,
                "activity_type": "call",
                "subject": "Initial discovery call",
                "occurred_at": (now - timedelta(days=2)).isoformat(),
            },
            headers=_csrf(rep_a),
        )
        assert act.status_code == 201

        # Task completed -> event_at becomes completed_at (>= note/activity created earlier)
        task_done = await rep_a.post(
            "/api/v1/crm/tasks",
            json={"entity_type": "account", "entity_id": acc_id, "title": "Draft deck"},
            headers=_csrf(rep_a),
        )
        assert task_done.status_code == 201

        # Manager-created private task assigned to Admin on rep_a's account:
        # Rep A (no crm:tasks:read_all) MUST NOT see this task in timeline, while Admin DOES!
        mgr_task = await admin.post(
            "/api/v1/crm/tasks",
            json={"entity_type": "account", "entity_id": acc_id, "title": "Exec sponsor review"},
            headers=_csrf(admin),
        )
        assert mgr_task.status_code == 201

        note = await rep_a.post(
            "/api/v1/crm/notes",
            json={"entity_type": "account", "entity_id": acc_id, "body": "Stakeholder aligned"},
            headers=_csrf(rep_a),
        )
        assert note.status_code == 201

        # Complete rep_a's task AFTER note creation so COALESCE(completed_at, created_at) puts it
        # first (newest) in timeline!
        done_res = await rep_a.post(
            f"/api/v1/crm/tasks/{task_done.json()['id']}/complete",
            json={"expected_version": 1},
            headers=_csrf(rep_a),
        )
        assert done_res.status_code == 200

        # Invalid kinds / entity_type return 422
        assert (
            await rep_a.get(
                "/api/v1/crm/timeline",
                params={"entity_type": "account", "entity_id": acc_id, "kinds": "unknown"},
            )
        ).status_code == 422
        assert (
            await rep_a.get(
                "/api/v1/crm/timeline",
                params={"entity_type": "invalid", "entity_id": acc_id},
            )
        ).status_code == 422
        assert (
            await rep_a.get(
                "/api/v1/crm/timeline",
                params={"entity_type": "account", "entity_id": acc_id, "kinds": ","},
            )
        ).status_code == 422

        # Rep A timeline: 3 items (task_done newest due to completed_at, note, activity),
        # excludes admin-only mgr_task!
        rep_a_tl = await rep_a.get(
            "/api/v1/crm/timeline",
            params={"entity_type": "account", "entity_id": acc_id},
        )
        assert rep_a_tl.status_code == 200, rep_a_tl.text
        tl_json = rep_a_tl.json()
        assert tl_json["meta"]["total"] == 3
        assert [item["kind"] for item in tl_json["items"]] == ["task", "note", "activity"]
        assert tl_json["items"][0]["task"]["id"] == task_done.json()["id"]
        assert tl_json["items"][0]["event_at"] == done_res.json()["completed_at"]
        assert tl_json["items"][1]["note"]["parent"] == {
            "type": "account",
            "id": acc_id,
            "label": "Timeline Target Co",
        }

        # Pagination: limit=1, offset=1 returns the note
        page_two = await rep_a.get(
            "/api/v1/crm/timeline",
            params={"entity_type": "account", "entity_id": acc_id, "limit": 1, "offset": 1},
        )
        assert page_two.status_code == 200
        assert page_two.json()["meta"]["total"] == 3
        assert len(page_two.json()["items"]) == 1
        assert page_two.json()["items"][0]["kind"] == "note"

        # kinds=note,activity excludes tasks
        filtered = await rep_a.get(
            "/api/v1/crm/timeline",
            params={"entity_type": "account", "entity_id": acc_id, "kinds": "note,activity"},
        )
        assert filtered.status_code == 200
        assert [i["kind"] for i in filtered.json()["items"]] == ["note", "activity"]

        # Admin (has tasks:read_all) sees all 4 items including mgr_task
        admin_tl = await admin.get(
            "/api/v1/crm/timeline",
            params={"entity_type": "account", "entity_id": acc_id},
        )
        assert admin_tl.status_code == 200
        assert admin_tl.json()["meta"]["total"] == 4

        # Notes-only user gets only notes even without specifying kinds;
        # requesting kinds=activity yields empty list cleanly (200)
        nv_all = await notes_viewer.get(
            "/api/v1/crm/timeline",
            params={"entity_type": "account", "entity_id": acc_id},
        )
        assert nv_all.status_code == 200
        assert nv_all.json()["meta"]["total"] == 1
        assert [i["kind"] for i in nv_all.json()["items"]] == ["note"]
        nv_acts = await notes_viewer.get(
            "/api/v1/crm/timeline",
            params={"entity_type": "account", "entity_id": acc_id, "kinds": "activity"},
        )
        assert nv_acts.status_code == 200
        assert nv_acts.json()["meta"]["total"] == 0

        # User with zero 2C read perms gets 403
        assert (
            await no_2c_user.get(
                "/api/v1/crm/timeline",
                params={"entity_type": "account", "entity_id": acc_id},
            )
        ).status_code == 403

        # Rep B (cannot see rep_a's account) gets 404 non-disclosure
        assert (
            await rep_b.get(
                "/api/v1/crm/timeline",
                params={"entity_type": "account", "entity_id": acc_id},
            )
        ).status_code == 404
        assert rep_a_mid  # ensure helper usage clear
    finally:
        await rep_a.aclose()
        await rep_b.aclose()
        await notes_viewer.aclose()
        await no_2c_user.aclose()
