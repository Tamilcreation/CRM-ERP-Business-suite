"""Sub-Phase 2C CRM tests for Tasks, overdue filters, assignee visibility, and audit events."""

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
async def crm2c_tasks_client(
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


async def _setup_org_and_users(client: AsyncClient) -> dict[str, object]:
    admin_login = await _register_and_login(
        client, email=f"tadmin-{uuid4().hex[:6]}@acme.example.com", full_name="Task Admin"
    )
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Task Corp", "slug": f"tcorp-{uuid4().hex[:6]}"},
        headers=_csrf(client),
    )
    assert org.status_code == 201, org.text
    tenant_id = UUID(org.json()["id"])

    roles = (await client.get("/api/v1/roles")).json()["items"]
    rep_role_id = next(r["id"] for r in roles if r["slug"] == "sales_rep")
    mgr_role_id = next(r["id"] for r in roles if r["slug"] == "sales_manager")
    ro_role_id = next(r["id"] for r in roles if r["slug"] == "read_only")

    rep_a, rep_a_mid = await _invite_and_accept_role(
        client,
        email=f"trepa-{uuid4().hex[:6]}@acme.example.com",
        full_name="Rep Alpha",
        role_id=rep_role_id,
    )
    rep_b, rep_b_mid = await _invite_and_accept_role(
        client,
        email=f"trepb-{uuid4().hex[:6]}@acme.example.com",
        full_name="Rep Beta",
        role_id=rep_role_id,
    )
    manager, mgr_mid = await _invite_and_accept_role(
        client,
        email=f"tmgr-{uuid4().hex[:6]}@acme.example.com",
        full_name="Manager One",
        role_id=mgr_role_id,
    )
    read_only, ro_mid = await _invite_and_accept_role(
        client,
        email=f"tro-{uuid4().hex[:6]}@acme.example.com",
        full_name="Read Only",
        role_id=ro_role_id,
    )
    return {
        "tenant_id": tenant_id,
        "admin": client,
        "admin_user": admin_login,
        "rep_a": rep_a,
        "rep_a_mid": rep_a_mid,
        "rep_b": rep_b,
        "rep_b_mid": rep_b_mid,
        "manager": manager,
        "mgr_mid": mgr_mid,
        "read_only": read_only,
        "ro_mid": ro_mid,
    }


@pytest.mark.asyncio
async def test_tasks_lifecycle_validation_overdue_and_audit(
    crm2c_tasks_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    admin, factory = crm2c_tasks_client
    ctx = await _setup_org_and_users(admin)
    tenant_id = ctx["tenant_id"]
    rep_a = ctx["rep_a"]
    manager = ctx["manager"]
    read_only = ctx["read_only"]
    assert isinstance(rep_a, AsyncClient)
    assert isinstance(manager, AsyncClient)
    assert isinstance(read_only, AsyncClient)

    try:
        # Standalone task allowed; Read-Only cannot create
        assert (
            await read_only.post(
                "/api/v1/crm/tasks",
                json={"title": "RO blocked"},
                headers=_csrf(read_only),
            )
        ).status_code == 403

        # Half parent pair, naive due_at, and initial completed status rejected (422)
        assert (
            await rep_a.post(
                "/api/v1/crm/tasks",
                json={"entity_type": "lead", "title": "Half parent"},
                headers=_csrf(rep_a),
            )
        ).status_code == 422
        assert (
            await rep_a.post(
                "/api/v1/crm/tasks",
                json={"title": "Naive due", "due_at": "2026-12-01T10:00:00"},
                headers=_csrf(rep_a),
            )
        ).status_code == 422
        assert (
            await rep_a.post(
                "/api/v1/crm/tasks",
                json={"title": "Already done", "status": "completed"},
                headers=_csrf(rep_a),
            )
        ).status_code == 422

        secret_desc = "CONFIDENTIAL_TASK_DESCRIPTION_4488"
        past_due = (datetime.now(UTC) - timedelta(days=2)).isoformat()
        standalone = await rep_a.post(
            "/api/v1/crm/tasks",
            json={
                "title": "Follow up 100% urgent_case",
                "description": secret_desc,
                "priority": "urgent",
                "due_at": past_due,
            },
            headers=_csrf(rep_a),
        )
        assert standalone.status_code == 201, standalone.text
        t_data = standalone.json()
        assert t_data["parent"] is None
        assert t_data["assigned_to_membership_id"] == ctx["rep_a_mid"]
        assert t_data["is_overdue"] is True
        assert t_data["version"] == 1

        # Create non-overdue medium task with no due_at for sort & escape checks
        no_due = await rep_a.post(
            "/api/v1/crm/tasks",
            json={"title": "1000 scopeXitem", "priority": "low"},
            headers=_csrf(rep_a),
        )
        assert no_due.status_code == 201
        assert no_due.json()["is_overdue"] is False

        # Filter overdue=true / false, LIKE escaping, sort_by=priority, invalid sort_by=422
        overdue_items = (
            await rep_a.get("/api/v1/crm/tasks", params={"overdue": True})
        ).json()["items"]
        assert [i["id"] for i in overdue_items] == [t_data["id"]]
        escaped_items = (
            await rep_a.get("/api/v1/crm/tasks", params={"q": "100%"})
        ).json()["items"]
        assert [i["id"] for i in escaped_items] == [t_data["id"]]
        prio_desc = await rep_a.get(
            "/api/v1/crm/tasks", params={"sort_by": "priority", "sort_dir": "desc"}
        )
        assert [i["id"] for i in prio_desc.json()["items"]] == [t_data["id"], no_due.json()["id"]]
        due_asc = await rep_a.get(
            "/api/v1/crm/tasks", params={"sort_by": "due_at", "sort_dir": "asc"}
        )
        assert [i["id"] for i in due_asc.json()["items"]] == [t_data["id"], no_due.json()["id"]]
        assert (
            await rep_a.get("/api/v1/crm/tasks", params={"sort_by": "bogus"})
        ).status_code == 422
        assert (
            await rep_a.get("/api/v1/crm/tasks", params={"due_before": "2026-12-01T00:00:00"})
        ).status_code == 422
        assert (
            await rep_a.get(
                "/api/v1/crm/tasks",
                params={"unassigned": True, "assigned_to_membership_id": ctx["rep_a_mid"]},
            )
        ).status_code == 400

        # PATCH guards: extra="forbid" on parent, cannot set status=completed, null clearing
        assert (
            await rep_a.patch(
                f"/api/v1/crm/tasks/{t_data['id']}",
                json={"expected_version": 1, "lead_id": str(uuid4())},
                headers=_csrf(rep_a),
            )
        ).status_code == 422
        assert (
            await rep_a.patch(
                f"/api/v1/crm/tasks/{t_data['id']}",
                json={"expected_version": 1, "status": "completed"},
                headers=_csrf(rep_a),
            )
        ).status_code == 422
        assert (
            await rep_a.patch(
                f"/api/v1/crm/tasks/{t_data['id']}",
                json={"expected_version": 1, "title": None},
                headers=_csrf(rep_a),
            )
        ).status_code == 422

        patched = await rep_a.patch(
            f"/api/v1/crm/tasks/{t_data['id']}",
            json={
                "status": "in_progress",
                "description": None,
                "expected_version": 1,
            },
            headers=_csrf(rep_a),
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["description"] is None
        assert patched.json()["status"] == "in_progress"
        assert patched.json()["version"] == 2
        assert patched.json()["is_overdue"] is True

        # Stale version rejected with 409
        assert (
            await rep_a.post(
                f"/api/v1/crm/tasks/{t_data['id']}/complete",
                json={"expected_version": 1},
                headers=_csrf(rep_a),
            )
        ).status_code == 409

        # Complete -> completed_at populated, is_overdue becomes False, PATCH blocked (409)
        done = await rep_a.post(
            f"/api/v1/crm/tasks/{t_data['id']}/complete",
            json={"expected_version": 2},
            headers=_csrf(rep_a),
        )
        assert done.status_code == 200, done.text
        assert done.json()["status"] == "completed"
        assert done.json()["completed_at"] is not None
        assert done.json()["completed_by_membership_id"] == ctx["rep_a_mid"]
        assert done.json()["is_overdue"] is False
        assert done.json()["version"] == 3

        assert (
            await rep_a.post(
                f"/api/v1/crm/tasks/{t_data['id']}/complete",
                json={"expected_version": 3},
                headers=_csrf(rep_a),
            )
        ).status_code == 409
        assert (
            await rep_a.patch(
                f"/api/v1/crm/tasks/{t_data['id']}",
                json={"title": "Cannot edit completed", "expected_version": 3},
                headers=_csrf(rep_a),
            )
        ).status_code == 409

        # Reopen -> clears completed_at & completed_by_membership_id; reopen again -> 409
        reopened = await rep_a.post(
            f"/api/v1/crm/tasks/{t_data['id']}/reopen",
            json={"expected_version": 3},
            headers=_csrf(rep_a),
        )
        assert reopened.status_code == 200, reopened.text
        assert reopened.json()["status"] == "open"
        assert reopened.json()["completed_at"] is None
        assert reopened.json()["completed_by_membership_id"] is None
        assert reopened.json()["is_overdue"] is True
        assert reopened.json()["version"] == 4

        assert (
            await rep_a.post(
                f"/api/v1/crm/tasks/{t_data['id']}/reopen",
                json={"expected_version": 4},
                headers=_csrf(rep_a),
            )
        ).status_code == 409

        # Cancel via PATCH -> cannot edit while cancelled -> Reopen from cancelled works
        cancelled = await rep_a.patch(
            f"/api/v1/crm/tasks/{t_data['id']}",
            json={"status": "cancelled", "expected_version": 4},
            headers=_csrf(rep_a),
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"
        assert cancelled.json()["is_overdue"] is False
        assert (
            await rep_a.patch(
                f"/api/v1/crm/tasks/{t_data['id']}",
                json={"title": "Edit cancelled", "expected_version": 5},
                headers=_csrf(rep_a),
            )
        ).status_code == 409
        reopen_cancelled = await rep_a.post(
            f"/api/v1/crm/tasks/{t_data['id']}/reopen",
            json={"expected_version": 5},
            headers=_csrf(rep_a),
        )
        assert reopen_cancelled.status_code == 200
        assert reopen_cancelled.json()["version"] == 6

        # Delete: Rep denied (403), Manager deletes (204) -> 404 on fetch
        assert (
            await rep_a.delete(f"/api/v1/crm/tasks/{t_data['id']}", headers=_csrf(rep_a))
        ).status_code == 403
        assert (
            await manager.delete(f"/api/v1/crm/tasks/{t_data['id']}", headers=_csrf(manager))
        ).status_code == 204
        assert (await manager.get(f"/api/v1/crm/tasks/{t_data['id']}")).status_code == 404

        # Verify AUDIT-01 events & zero raw description leakage
        async with factory() as session:
            logs = (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.tenant_id == tenant_id,
                        AuditLog.action.like("crm.task.%"),
                    )
                )
            ).scalars().all()
        actions = {log.action for log in logs}
        assert {
            "crm.task.created",
            "crm.task.updated",
            "crm.task.completed",
            "crm.task.reopened",
            "crm.task.deleted",
        }.issubset(actions)
        assert secret_desc not in str([log.metadata_json for log in logs])
    finally:
        await rep_a.aclose()
        await ctx["rep_b"].aclose()  # type: ignore[union-attr]
        await manager.aclose()
        await read_only.aclose()


@pytest.mark.asyncio
async def test_tasks_assignee_rules_lead_rules_idempotency_and_hidden_parents(
    crm2c_tasks_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    admin, factory = crm2c_tasks_client
    ctx = await _setup_org_and_users(admin)
    tenant_id = ctx["tenant_id"]
    rep_a = ctx["rep_a"]
    rep_b = ctx["rep_b"]
    manager = ctx["manager"]
    read_only = ctx["read_only"]
    assert isinstance(rep_a, AsyncClient)
    assert isinstance(rep_b, AsyncClient)
    assert isinstance(manager, AsyncClient)
    assert isinstance(read_only, AsyncClient)

    try:
        # Rep A creates an owned deal; Admin creates a standalone task
        deal_a = await rep_a.post(
            "/api/v1/crm/deals",
            json={"title": "Alpha Secret Deal", "amount": "5000.00"},
            headers=_csrf(rep_a),
        )
        assert deal_a.status_code == 201, deal_a.text
        deal_a_id = deal_a.json()["id"]

        # Rep A cannot assign task to another member without crm:tasks:assign (403)
        assert (
            await rep_a.post(
                "/api/v1/crm/tasks",
                json={
                    "entity_type": "deal",
                    "entity_id": deal_a_id,
                    "title": "Delegate",
                    "assigned_to_membership_id": ctx["mgr_mid"],
                },
                headers=_csrf(rep_a),
            )
        ).status_code == 403

        # Manager (has crm:tasks:assign + deals:read_all) CANNOT assign Rep A's deal task to Rep B
        # because Rep B neither owns deal_a nor holds crm:deals:read_all -> generic 400
        bad_assign = await manager.post(
            "/api/v1/crm/tasks",
            json={
                "entity_type": "deal",
                "entity_id": deal_a_id,
                "title": "Send contract",
                "assigned_to_membership_id": ctx["rep_b_mid"],
            },
            headers=_csrf(manager),
        )
        assert bad_assign.status_code == 400
        assert "Alpha Secret Deal" not in bad_assign.text
        assert "Target assignee cannot access" in bad_assign.text

        # Manager CAN assign deal_a's task to Rep A (owns deal) or self (holds read_all)
        ok_assign = await manager.post(
            "/api/v1/crm/tasks",
            json={
                "entity_type": "deal",
                "entity_id": deal_a_id,
                "title": "Prepare proposal",
                "assigned_to_membership_id": ctx["rep_a_mid"],
            },
            headers={**_csrf(manager), "Idempotency-Key": "task-key-1"},
        )
        assert ok_assign.status_code == 201, ok_assign.text
        t_deal = ok_assign.json()
        assert t_deal["parent"] == {"type": "deal", "id": deal_a_id, "label": "Alpha Secret Deal"}

        # Idempotency replay & mismatch & in-progress 409
        replay = await manager.post(
            "/api/v1/crm/tasks",
            json={
                "entity_type": "deal",
                "entity_id": deal_a_id,
                "title": "Prepare proposal",
                "assigned_to_membership_id": ctx["rep_a_mid"],
            },
            headers={**_csrf(manager), "Idempotency-Key": "task-key-1"},
        )
        assert replay.status_code == 201
        assert replay.json()["id"] == t_deal["id"]
        assert (
            await manager.post(
                "/api/v1/crm/tasks",
                json={
                    "entity_type": "deal",
                    "entity_id": deal_a_id,
                    "title": "Changed title",
                    "assigned_to_membership_id": ctx["rep_a_mid"],
                },
                headers={**_csrf(manager), "Idempotency-Key": "task-key-1"},
            )
        ).status_code == 422

        async with factory.begin() as session:
            session.add(
                IdempotencyKey(
                    tenant_id=tenant_id,
                    actor_user_id=UUID(str(ctx["admin_user"]["user"]["id"])),  # type: ignore[index]
                    scope="crm.task.create",
                    key_hash=hashlib.sha256(b"task-in-flight").hexdigest(),
                    request_hash="pending",
                    status="in_progress",
                    expires_at=datetime.now(UTC) + timedelta(hours=1),
                )
            )
        assert (
            await manager.post(
                "/api/v1/crm/tasks",
                json={"title": "In flight"},
                headers={**_csrf(manager), "Idempotency-Key": "task-in-flight"},
            )
        ).status_code == 409

        # Admin creates a standalone task -> Read-Only (has crm:tasks:read_all + deals:read_all)
        # sees both standalone + deal task; a custom role with tasks:read_all + deals:read ONLY
        # (no deals:read_all) sees ONLY standalone (parent visibility gate applies!).
        standalone_admin = await admin.post(
            "/api/v1/crm/tasks",
            json={"title": "Org review", "assigned_to_membership_id": None},
            headers=_csrf(admin),
        )
        assert standalone_admin.status_code == 201
        ro_tasks = await read_only.get("/api/v1/crm/tasks")
        assert ro_tasks.status_code == 200
        assert ro_tasks.json()["meta"]["total"] == 2

        custom_role = await admin.post(
            "/api/v1/roles",
            json={
                "name": "Scoped Task Auditor",
                "slug": f"scoped-auditor-{uuid4().hex[:6]}",
                "permission_codes": ["crm:tasks:read", "crm:tasks:read_all", "crm:deals:read"],
            },
            headers=_csrf(admin),
        )
        assert custom_role.status_code == 201, custom_role.text
        scoped_auditor, _ = await _invite_and_accept_role(
            admin,
            email=f"auditor-{uuid4().hex[:6]}@acme.example.com",
            full_name="Scoped Auditor",
            role_id=custom_role.json()["id"],
        )
        try:
            auditor_tasks = await scoped_auditor.get("/api/v1/crm/tasks")
            assert auditor_tasks.status_code == 200
            assert auditor_tasks.json()["meta"]["total"] == 1
            assert [i["id"] for i in auditor_tasks.json()["items"]] == [
                standalone_admin.json()["id"]
            ]
            hidden_check = await scoped_auditor.get(f"/api/v1/crm/tasks/{t_deal['id']}")
            assert hidden_check.status_code == 404
        finally:
            await scoped_auditor.aclose()

        # Rep B cannot see either task (not assigned/created standalone, and deal_a hidden) -> 404
        for method, url, kwargs in (
            ("GET", f"/api/v1/crm/tasks/{t_deal['id']}", {}),
            (
                "PATCH",
                f"/api/v1/crm/tasks/{t_deal['id']}",
                {"json": {"title": "x", "expected_version": 1}, "headers": _csrf(rep_b)},
            ),
            (
                "POST",
                f"/api/v1/crm/tasks/{t_deal['id']}/complete",
                {"json": {"expected_version": 1}, "headers": _csrf(rep_b)},
            ),
            (
                "POST",
                f"/api/v1/crm/tasks/{t_deal['id']}/reopen",
                {"json": {"expected_version": 1}, "headers": _csrf(rep_b)},
            ),
            ("GET", f"/api/v1/crm/tasks?entity_type=deal&entity_id={deal_a_id}", {}),
            (
                "POST",
                "/api/v1/crm/tasks",
                {
                    "json": {"entity_type": "deal", "entity_id": deal_a_id, "title": "x"},
                    "headers": _csrf(rep_b),
                },
            ),
        ):
            res = await getattr(rep_b, method.lower())(url, **kwargs)
            assert res.status_code == 404, f"{method} {url} -> {res.status_code}: {res.text}"

        rep_b_list = await rep_b.get("/api/v1/crm/tasks")
        assert rep_b_list.status_code == 200
        assert rep_b_list.json()["meta"]["total"] == 0

        # Reassigning deal_a from Rep A to Rep B hides t_deal from Rep A (ghost-task policy)
        reassigned_deal = await manager.patch(
            f"/api/v1/crm/deals/{deal_a_id}",
            json={"owner_membership_id": ctx["rep_b_mid"], "expected_version": 1},
            headers=_csrf(manager),
        )
        assert reassigned_deal.status_code == 200
        assert (await rep_a.get(f"/api/v1/crm/tasks/{t_deal['id']}")).status_code == 404

        # Unassigned lead claim-before-write & converted lead blocks task creation (409)
        ulead = await admin.post(
            "/api/v1/crm/leads",
            json={"first_name": "Un", "last_name": "Lead", "email": "ulead@acme.example.com"},
            headers=_csrf(admin),
        )
        assert ulead.status_code == 201
        ulead_id = ulead.json()["id"]
        assert (
            await rep_a.post(
                "/api/v1/crm/tasks",
                json={"entity_type": "lead", "entity_id": ulead_id, "title": "Before claim"},
                headers=_csrf(rep_a),
            )
        ).status_code == 409
        assert (
            await rep_a.post(f"/api/v1/crm/leads/{ulead_id}/claim", headers=_csrf(rep_a))
        ).status_code == 200
        assert (
            await rep_a.post(
                f"/api/v1/crm/leads/{ulead_id}/convert",
                json={"account_name": "Converted Co", "create_deal": False},
                headers={**_csrf(rep_a), "Idempotency-Key": "conv-task-1"},
            )
        ).status_code == 200
        assert (
            await rep_a.post(
                "/api/v1/crm/tasks",
                json={"entity_type": "lead", "entity_id": ulead_id, "title": "After convert"},
                headers=_csrf(rep_a),
            )
        ).status_code == 409

        # Manager clears assignee on standalone task & reassigns to Rep B -> emits crm.task.assigned
        reassigned_task = await manager.patch(
            f"/api/v1/crm/tasks/{standalone_admin.json()['id']}",
            json={"assigned_to_membership_id": ctx["rep_b_mid"], "expected_version": 1},
            headers=_csrf(manager),
        )
        assert reassigned_task.status_code == 200
        async with factory() as session:
            assigned_logs = (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.tenant_id == tenant_id,
                        AuditLog.action == "crm.task.assigned",
                    )
                )
            ).scalars().all()
        assert len(assigned_logs) == 1
    finally:
        await rep_a.aclose()
        await rep_b.aclose()
        await manager.aclose()
        await read_only.aclose()
