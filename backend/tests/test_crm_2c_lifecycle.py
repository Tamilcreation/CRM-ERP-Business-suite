"""Sub-Phase 2C CRM tests for lifecycle hooks, bulk task reassignment, and owners gating."""

from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from app.common.models import Base
from app.core.config import get_settings
from app.core.database import get_db_session
from app.main import create_app
from app.modules.audit.models import AuditLog
from app.modules.authentication.rate_limit import reset_local_rate_limits
from app.modules.crm.models import CrmTask
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

STRONG_PASSWORD = "Enterprise#Pass2026!"


@pytest_asyncio.fixture
async def crm2c_lc_client(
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
async def test_parent_delete_auto_cancels_open_tasks_and_hides_children(
    crm2c_lc_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    admin, factory = crm2c_lc_client
    await _register_and_login(
        admin, email=f"lcadmin-{uuid4().hex[:6]}@acme.example.com", full_name="LC Admin"
    )
    org = await admin.post(
        "/api/v1/organizations",
        json={"name": "Lifecycle Corp", "slug": f"lccorp-{uuid4().hex[:6]}"},
        headers=_csrf(admin),
    )
    assert org.status_code == 201
    tenant_id = UUID(org.json()["id"])

    # Create lead, account, contact, deal and attach open + completed tasks to each
    lead = (
        await admin.post(
            "/api/v1/crm/leads",
            json={"first_name": "Del", "last_name": "Lead", "email": "del@acme.example.com"},
            headers=_csrf(admin),
        )
    ).json()
    acc = (
        await admin.post(
            "/api/v1/crm/accounts", json={"name": "Del Account"}, headers=_csrf(admin)
        )
    ).json()
    contact = (
        await admin.post(
            "/api/v1/crm/contacts",
            json={"first_name": "Del", "last_name": "Contact", "email": "delc@acme.example.com"},
            headers=_csrf(admin),
        )
    ).json()
    deal = (
        await admin.post(
            "/api/v1/crm/deals",
            json={"title": "Del Deal", "amount": "200.00"},
            headers=_csrf(admin),
        )
    ).json()

    open_task_ids: list[str] = []
    done_task_ids: list[str] = []
    for etype, eid in (
        ("lead", lead["id"]),
        ("account", acc["id"]),
        ("contact", contact["id"]),
        ("deal", deal["id"]),
    ):
        t_open = (
            await admin.post(
                "/api/v1/crm/tasks",
                json={"entity_type": etype, "entity_id": eid, "title": f"Open on {etype}"},
                headers=_csrf(admin),
            )
        ).json()
        t_done = (
            await admin.post(
                "/api/v1/crm/tasks",
                json={"entity_type": etype, "entity_id": eid, "title": f"Done on {etype}"},
                headers=_csrf(admin),
            )
        ).json()
        assert (
            await admin.post(
                f"/api/v1/crm/tasks/{t_done['id']}/complete",
                json={"expected_version": 1},
                headers=_csrf(admin),
            )
        ).status_code == 200
        open_task_ids.append(t_open["id"])
        done_task_ids.append(t_done["id"])

    lead_note = (
        await admin.post(
            "/api/v1/crm/notes",
            json={"entity_type": "lead", "entity_id": lead["id"], "body": "Will hide on delete"},
            headers=_csrf(admin),
        )
    ).json()

    # Soft-delete each parent
    for path in (
        f"/api/v1/crm/leads/{lead['id']}",
        f"/api/v1/crm/accounts/{acc['id']}",
        f"/api/v1/crm/contacts/{contact['id']}",
        f"/api/v1/crm/deals/{deal['id']}",
    ):
        assert (await admin.delete(path, headers=_csrf(admin))).status_code == 204

    # Deleted parent hides child notes & tasks via API (404)
    assert (await admin.get(f"/api/v1/crm/notes/{lead_note['id']}")).status_code == 404
    assert (await admin.get(f"/api/v1/crm/tasks/{open_task_ids[0]}")).status_code == 404

    # Verify DB state: open tasks cancelled with bumped version; done tasks unchanged
    async with factory() as session:
        rows = (
            await session.execute(
                select(CrmTask).where(CrmTask.tenant_id == tenant_id)
            )
        ).scalars().all()
        by_id = {str(r.id): r for r in rows}
        for tid in open_task_ids:
            assert by_id[tid].status == "cancelled"
            assert by_id[tid].version == 2
            assert by_id[tid].completed_at is None
        for tid in done_task_ids:
            assert by_id[tid].status == "completed"
            assert by_id[tid].version == 2

        auto_cancel_logs = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.tenant_id == tenant_id,
                    AuditLog.action == "crm.task.auto_cancelled",
                )
            )
        ).scalars().all()
    assert len(auto_cancel_logs) == 4


@pytest.mark.asyncio
async def test_member_deactivation_bulk_reassign_and_owners_permissions(
    crm2c_lc_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    admin, factory = crm2c_lc_client
    await _register_and_login(
        admin, email=f"bulkadmin-{uuid4().hex[:6]}@acme.example.com", full_name="Bulk Admin"
    )
    org = await admin.post(
        "/api/v1/organizations",
        json={"name": "Bulk Corp", "slug": f"bulkcorp-{uuid4().hex[:6]}"},
        headers=_csrf(admin),
    )
    assert org.status_code == 201
    tenant_id = UUID(org.json()["id"])

    roles = (await admin.get("/api/v1/roles")).json()["items"]
    rep_role_id = next(r["id"] for r in roles if r["slug"] == "sales_rep")
    mgr_role_id = next(r["id"] for r in roles if r["slug"] == "sales_manager")

    # Custom roles to verify GET /crm/owners permission gating
    r_task_ra = (
        await admin.post(
            "/api/v1/roles",
            json={
                "name": "Tasks Read All",
                "slug": f"tasks-ra-{uuid4().hex[:6]}",
                "permission_codes": ["crm:tasks:read_all"],
            },
            headers=_csrf(admin),
        )
    ).json()
    r_task_assign = (
        await admin.post(
            "/api/v1/roles",
            json={
                "name": "Tasks Assign",
                "slug": f"tasks-assign-{uuid4().hex[:6]}",
                "permission_codes": ["crm:tasks:assign"],
            },
            headers=_csrf(admin),
        )
    ).json()
    r_task_read_only = (
        await admin.post(
            "/api/v1/roles",
            json={
                "name": "Tasks Read Own Only",
                "slug": f"tasks-read-own-{uuid4().hex[:6]}",
                "permission_codes": ["crm:tasks:read"],
            },
            headers=_csrf(admin),
        )
    ).json()

    rep_a, rep_a_mid = await _invite_and_accept_role(
        admin,
        email=f"repa-{uuid4().hex[:6]}@acme.example.com",
        full_name="Rep A",
        role_id=rep_role_id,
    )
    rep_b, rep_b_mid = await _invite_and_accept_role(
        admin,
        email=f"repb-{uuid4().hex[:6]}@acme.example.com",
        full_name="Rep B",
        role_id=rep_role_id,
    )
    manager, mgr_mid = await _invite_and_accept_role(
        admin,
        email=f"mgr-{uuid4().hex[:6]}@acme.example.com",
        full_name="Mgr",
        role_id=mgr_role_id,
    )
    u_ra, _ = await _invite_and_accept_role(
        admin,
        email=f"tra-{uuid4().hex[:6]}@acme.example.com",
        full_name="Task RA",
        role_id=r_task_ra["id"],
    )
    u_assign, _ = await _invite_and_accept_role(
        admin,
        email=f"tass-{uuid4().hex[:6]}@acme.example.com",
        full_name="Task Assign",
        role_id=r_task_assign["id"],
    )
    u_read_own, _ = await _invite_and_accept_role(
        admin,
        email=f"trow-{uuid4().hex[:6]}@acme.example.com",
        full_name="Task Read Own",
        role_id=r_task_read_only["id"],
    )

    try:
        # GET /crm/owners checks
        assert (await u_ra.get("/api/v1/crm/owners")).status_code == 200
        assert (await u_assign.get("/api/v1/crm/owners")).status_code == 200
        assert (await u_read_own.get("/api/v1/crm/owners")).status_code == 403

        # Rep A owns a deal with a task; Admin creates a standalone task & completed task for Rep A
        deal_a = (
            await rep_a.post(
                "/api/v1/crm/deals",
                json={"title": "Owned Deal", "amount": "1000.00"},
                headers=_csrf(rep_a),
            )
        ).json()
        t_deal = (
            await rep_a.post(
                "/api/v1/crm/tasks",
                json={"entity_type": "deal", "entity_id": deal_a["id"], "title": "Deal task"},
                headers=_csrf(rep_a),
            )
        ).json()
        t_standalone = (
            await admin.post(
                "/api/v1/crm/tasks",
                json={"title": "Standalone for A", "assigned_to_membership_id": rep_a_mid},
                headers=_csrf(admin),
            )
        ).json()
        t_done = (
            await rep_a.post(
                "/api/v1/crm/tasks",
                json={"title": "Already completed"},
                headers=_csrf(rep_a),
            )
        ).json()
        assert (
            await rep_a.post(
                f"/api/v1/crm/tasks/{t_done['id']}/complete",
                json={"expected_version": 1},
                headers=_csrf(rep_a),
            )
        ).status_code == 200

        # Rep cannot bulk-reassign tasks (403)
        assert (
            await rep_a.post(
                "/api/v1/crm/ownership/reassign",
                json={
                    "entity_type": "task",
                    "entity_ids": [t_standalone["id"]],
                    "target_owner_membership_id": rep_b_mid,
                },
                headers=_csrf(rep_a),
            )
        ).status_code == 403

        # Bulk-reassigning deal_a's task to Rep B (who cannot read deal_a) fails with generic 400
        bad_bulk = await manager.post(
            "/api/v1/crm/ownership/reassign",
            json={
                "entity_type": "task",
                "entity_ids": [t_deal["id"]],
                "target_owner_membership_id": rep_b_mid,
            },
            headers=_csrf(manager),
        )
        assert bad_bulk.status_code == 400
        assert "Owned Deal" not in bad_bulk.text

        # Bulk-reassigning standalone + completed task to Rep B updates only standalone (open) task
        ok_bulk = await manager.post(
            "/api/v1/crm/ownership/reassign",
            json={
                "entity_type": "task",
                "entity_ids": [t_standalone["id"], t_done["id"]],
                "target_owner_membership_id": rep_b_mid,
            },
            headers=_csrf(manager),
        )
        assert ok_bulk.status_code == 200, ok_bulk.text
        assert ok_bulk.json()["updated_count"] == 1
        fetched_b = await rep_b.get(f"/api/v1/crm/tasks/{t_standalone['id']}")
        assert fetched_b.json()["version"] == 2

        # Deactivate Rep B -> unassigns Rep B's open tasks (completed task untouched)
        deact = await admin.patch(
            f"/api/v1/memberships/{rep_b_mid}",
            json={"status": "suspended"},
            headers=_csrf(admin),
        )
        assert deact.status_code == 200, deact.text

        fetched_sa = await manager.get(f"/api/v1/crm/tasks/{t_standalone['id']}")
        assert fetched_sa.status_code == 200
        assert fetched_sa.json()["assigned_to_membership_id"] is None
        assert fetched_sa.json()["version"] == 3

        async with factory() as session:
            unassign_logs = (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.tenant_id == tenant_id,
                        AuditLog.action == "crm.ownership.unassigned_on_member_deactivation",
                    )
                )
            ).scalars().all()
        assert len(unassign_logs) == 1
        assert unassign_logs[0].metadata_json["counts"]["tasks"] == 1
        assert mgr_mid  # ensure variable used
    finally:
        await rep_a.aclose()
        await rep_b.aclose()
        await manager.aclose()
        await u_ra.aclose()
        await u_assign.aclose()
        await u_read_own.aclose()


async def test_bulk_reassignment_checks_each_requested_record(
    crm2c_lc_client, check_bulk_crm_visibility
) -> None:
    client, factory = crm2c_lc_client
    await check_bulk_crm_visibility(client, factory, live=False)


async def test_crm_create_rechecks_parent_visibility_on_replay(
    crm2c_lc_client, check_crm_2c_replay_visibility
) -> None:
    client, _ = crm2c_lc_client
    await check_crm_2c_replay_visibility(client)


async def test_task_create_distinguishes_omitted_and_null_assignee(
    crm2c_lc_client, check_crm_2c_task_fingerprint
) -> None:
    client, factory = crm2c_lc_client
    suffix = uuid4().hex[:10]
    await _register_and_login(client, email=f"fingerprint-{suffix}@example.com", full_name="Admin")
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Fingerprint test", "slug": f"fingerprint-{suffix}"},
        headers=_csrf(client),
    )
    assert org.status_code == 201, org.text
    await check_crm_2c_task_fingerprint(client, factory, UUID(org.json()["id"]))
