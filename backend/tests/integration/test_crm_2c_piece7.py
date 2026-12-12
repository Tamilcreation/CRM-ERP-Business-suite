"""Sub-Phase 2C acceptance checks against PostgreSQL with enforced tenant isolation."""

import ast
import asyncio
import os
import subprocess
import sys
from contextlib import aclosing
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from app.core.database import get_session_factory, set_tenant_context
from app.modules.audit.models import AuditLog
from app.modules.crm.models import CrmActivity, CrmNote, CrmTask
from app.modules.rbac.catalog import CRM_2C_PERMISSIONS, SALES_REP_PERMISSION_CODES
from app.modules.rbac.models import Permission, Role, RolePermission
from httpx import AsyncClient, Response
from psycopg.errors import CheckViolation, ForeignKeyViolation, InsufficientPrivilege
from sqlalchemy import delete, func, insert, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from integration.test_crm_2c_live_rls import (
    crm_2c_live_admin as crm_2c_live_admin,
)
from integration.test_crm_2c_live_rls import (
    crm_2c_live_client as crm_2c_live_client,
)
from integration.test_crm_2c_live_rls import csrf

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LIVE_INFRA_TESTS") != "1",
    reason="RUN_LIVE_INFRA_TESTS != 1; skipping live 2C PostgreSQL/RLS tests.",
)
BASE = "/api/v1/crm"
PARENTS = {
    "lead": ("leads", {"first_name": "Tenant", "last_name": "Lead"}),
    "account": ("accounts", {"name": "Tenant company"}),
    "contact": ("contacts", {"first_name": "Tenant", "last_name": "Contact"}),
    "deal": ("deals", {"title": "Tenant deal"}),
}
CHILDREN = {
    "activities": {"activity_type": "call", "subject": "Tenant call"},
    "notes": {"body": "Tenant note"},
    "tasks": {"title": "Tenant task"},
}


async def post(client, path, data, *, status=201, key=None):
    headers = csrf(client)
    if key is not None:
        headers["Idempotency-Key"] = key
    response = await client.post(path, json=data, headers=headers)
    assert response.status_code == status, response.text
    return response.json()


async def seed_tenant(client: AsyncClient, tenant_id: UUID):
    owners = await client.get(f"{BASE}/owners")
    assert owners.status_code == 200, owners.text
    member = UUID(owners.json()[0]["id"])
    parent_ids = {}
    for kind, (route, fields) in PARENTS.items():
        parent = await post(client, f"{BASE}/{route}", fields)
        parent_ids[f"{kind}_id"] = UUID(parent["id"])
    records = {}
    for route, fields in CHILDREN.items():
        child = await post(
            client,
            f"{BASE}/{route}",
            {"entity_type": "deal", "entity_id": str(parent_ids["deal_id"]), **fields},
        )
        records[f"crm_{route}"] = UUID(child["id"])
    return tenant_id, member, parent_ids, records


async def test_2c_constraints_and_populated_rls(crm_2c_live_admin) -> None:
    client, tenant_id = crm_2c_live_admin
    local = await seed_tenant(client, tenant_id)
    other = await post(
        client,
        "/api/v1/organizations",
        {"name": "Other 2C tenant", "slug": f"other-2c-{uuid4().hex[:12]}"},
    )
    foreign = await seed_tenant(client, UUID(other["id"]))
    models = (
        (CrmActivity, CHILDREN["activities"], ("actor_membership_id",), "summary"),
        (
            CrmTask,
            CHILDREN["tasks"],
            (
                "assigned_to_membership_id",
                "created_by_membership_id",
                "completed_by_membership_id",
            ),
            "description",
        ),
        (CrmNote, CHILDREN["notes"], ("author_membership_id",), "body"),
    )

    async with get_session_factory()() as session:
        async with session.begin():
            assert await session.scalar(text("SELECT current_user")) == "app_runtime"
            for model, _, _, _ in models:
                assert await session.scalar(select(func.count()).select_from(model)) == 0
                with pytest.raises(DBAPIError) as error:
                    async with session.begin_nested():
                        await session.execute(text("SET LOCAL row_security = off"))
                        await session.scalar(select(func.count()).select_from(model))
                assert isinstance(error.value.orig, InsufficientPrivilege)

        for current, hidden in ((local, foreign), (foreign, local)):
            async with session.begin():
                await set_tenant_context(session, current[0])
                for model, _, _, _ in models:
                    visible_ids = await session.scalars(select(model.id))
                    assert visible_ids.all() == [current[3][model.__tablename__]]
                    assert (
                        await session.scalar(
                            select(model.id).where(model.id == hidden[3][model.__tablename__])
                        )
                        is None
                    )

        async with session.begin():
            await set_tenant_context(session, tenant_id)
            for model, fields, membership_columns, text_field in models:
                base = {"tenant_id": tenant_id, **fields}
                home_parent = {"deal_id": local[2]["deal_id"]}
                for column, foreign_id in foreign[2].items():
                    with pytest.raises(IntegrityError) as error:
                        async with session.begin_nested():
                            await session.execute(
                                insert(model).values({**base, column: foreign_id})
                            )
                    assert isinstance(error.value.orig, ForeignKeyViolation)
                for column in membership_columns:
                    data = {**base, **home_parent, column: foreign[1]}
                    if column == "completed_by_membership_id":
                        data.update(status="completed", completed_at=datetime.now(UTC))
                    with pytest.raises(IntegrityError) as error:
                        async with session.begin_nested():
                            await session.execute(insert(model).values(data))
                    assert isinstance(error.value.orig, ForeignKeyViolation)
                invalid = [
                    {**home_parent, "lead_id": local[2]["lead_id"]},
                    {**home_parent, text_field: "α" * 10001},
                ]
                if model is CrmTask:
                    invalid.extend(
                        [
                            {"status": "completed", "completed_at": None},
                            {"status": "open", "completed_at": datetime.now(UTC)},
                        ]
                    )
                else:
                    invalid.append({})
                for data in invalid:
                    with pytest.raises(IntegrityError) as error:
                        async with session.begin_nested():
                            await session.execute(insert(model).values({**base, **data}))
                    assert isinstance(error.value.orig, CheckViolation)


@pytest.mark.parametrize("action", ["complete", "patch"])
async def test_same_version_task_race(crm_2c_live_admin, action: str) -> None:
    client, _ = crm_2c_live_admin
    deal = await post(client, f"{BASE}/deals", {"title": f"Race parent {action}"})
    task = await post(
        client,
        f"{BASE}/tasks",
        {"title": "Version race", "entity_type": "deal", "entity_id": deal["id"]},
    )
    path = f"{BASE}/tasks/{task['id']}"
    if action == "complete":
        requests = [
            client.post(f"{path}/complete", headers=csrf(client), json={"expected_version": 1})
            for _ in range(2)
        ]
    else:
        requests = [
            client.patch(path, headers=csrf(client), json={"title": title, "expected_version": 1})
            for title in ("Candidate one", "Candidate two")
        ]
    responses = await asyncio.wait_for(asyncio.gather(*requests), timeout=20)
    assert sorted(response.status_code for response in responses) == [200, 409]
    winner = next(response.json() for response in responses if response.status_code == 200)
    persisted = await client.get(path)
    assert persisted.status_code == 200, persisted.text
    assert persisted.json() == winner
    assert winner["version"] == 2


def assert_same_404(hidden: Response, unknown: Response) -> None:
    assert hidden.status_code == unknown.status_code == 404, (hidden.text, unknown.text)
    for response in (hidden, unknown):
        error = response.json()["error"]
        assert error["code"] == "not_found"
        assert error["details"] is None
    assert hidden.json()["error"]["message"] == unknown.json()["error"]["message"]


async def test_rep_hidden_parent_matrix(crm_2c_live_client, crm_permission_scenario) -> None:
    admin = crm_2c_live_client
    permissions = [
        *SALES_REP_PERMISSION_CODES,
        "crm:tasks:assign",
        "crm:tasks:delete",
        "crm:notes:delete",
        "crm:activities:delete",
    ]
    async with aclosing(crm_permission_scenario(admin, permissions=permissions)) as scenario:
        _, clients, members, _, _, _, _ = await anext(scenario)
        names = ("sales_rep", "single")
        roles = await admin.get("/api/v1/roles")
        custom = next(role["id"] for role in roles.json()["items"] if role["slug"] == "single")
        assigned = await admin.put(
            f"/api/v1/memberships/{members['sales_rep']}/roles",
            json={"role_ids": [custom]},
            headers=csrf(admin),
        )
        assert assigned.status_code == 200, assigned.text
        owners = await admin.get(f"{BASE}/owners")
        admin_id = next(row["id"] for row in owners.json() if row["id"] not in members.values())
        missing = str(uuid4())

        for kind, (parent_route, parent_fields) in PARENTS.items():
            parents = {}
            children = {}
            keys = {}
            for name in names:
                fields = {**parent_fields, "owner_membership_id": members[name]}
                if kind == "account":
                    fields["name"] = f"Company for {name}"
                parent = await post(admin, f"{BASE}/{parent_route}", fields)
                parents[name] = parent["id"]
                for route, body in CHILDREN.items():
                    key = str(uuid4())
                    payload = {"entity_type": kind, "entity_id": parent["id"], **body}
                    child = await post(clients[name], f"{BASE}/{route}", payload, key=key)
                    children[name, route] = child["id"]
                    keys[name, route] = key

            for name, other in (names, names[::-1]):
                rep = clients[name]
                own_parent = {"entity_type": kind, "entity_id": parents[name]}
                hidden_parent = {"entity_type": kind, "entity_id": parents[other]}
                missing_parent = {"entity_type": kind, "entity_id": missing}
                own_timeline = await rep.get(f"{BASE}/timeline", params=own_parent)
                assert own_timeline.status_code == 200, own_timeline.text
                assert own_timeline.json()["meta"]["total"] == len(CHILDREN)
                assert_same_404(
                    await rep.get(f"{BASE}/timeline", params=hidden_parent),
                    await rep.get(f"{BASE}/timeline", params=missing_parent),
                )
                for route, body in CHILDREN.items():
                    url = f"{BASE}/{route}"
                    hidden_id = children[other, route]
                    listed = await rep.get(url, params={"entity_type": kind})
                    assert listed.status_code == 200, listed.text
                    assert listed.json()["meta"]["total"] == 1
                    assert [row["id"] for row in listed.json()["items"]] == [children[name, route]]
                    assert_same_404(
                        await rep.get(url, params=hidden_parent),
                        await rep.get(url, params=missing_parent),
                    )
                    assert_same_404(
                        await rep.post(url, json={**body, **hidden_parent}, headers=csrf(rep)),
                        await rep.post(url, json={**body, **missing_parent}, headers=csrf(rep)),
                    )
                    for method, suffix, payload in (
                        ("GET", "", None),
                        ("PATCH", "", {**body, "expected_version": 1}),
                        ("DELETE", "", None),
                        *(
                            (
                                ("POST", "/complete", {"expected_version": 1}),
                                ("POST", "/reopen", {"expected_version": 1}),
                            )
                            if route == "tasks"
                            else ()
                        ),
                    ):
                        kwargs = {"headers": csrf(rep)}
                        if payload is not None:
                            kwargs["json"] = payload
                        assert_same_404(
                            await rep.request(method, f"{url}/{hidden_id}{suffix}", **kwargs),
                            await rep.request(method, f"{url}/{missing}{suffix}", **kwargs),
                        )

                bulk_hidden, bulk_missing = [
                    await rep.post(
                        f"{BASE}/ownership/reassign",
                        json={
                            "entity_type": "task",
                            "entity_ids": [children[name, "tasks"], task_id],
                            "target_owner_membership_id": admin_id,
                        },
                        headers=csrf(rep),
                    )
                    for task_id in (children[other, "tasks"], missing)
                ]
                assert_same_404(bulk_hidden, bulk_missing)
                intact = await rep.get(f"{BASE}/tasks/{children[name, 'tasks']}")
                assert intact.json()["version"] == 1

            for name in names:
                removed = await admin.delete(
                    f"{BASE}/{parent_route}/{parents[name]}", headers=csrf(admin)
                )
                assert removed.status_code == 204, removed.text
                rep = clients[name]
                for route, body in CHILDREN.items():
                    url = f"{BASE}/{route}"
                    replay = await rep.post(
                        url,
                        json={"entity_type": kind, "entity_id": parents[name], **body},
                        headers={**csrf(rep), "Idempotency-Key": keys[name, route]},
                    )
                    unknown = await rep.post(
                        url,
                        json={"entity_type": kind, "entity_id": missing, **body},
                        headers=csrf(rep),
                    )
                    assert_same_404(replay, unknown)
                empty = await clients[name].get(f"{BASE}/tasks")
                assert empty.status_code == 200, empty.text
                assert empty.json()["meta"]["total"] == 0


async def test_parent_deletion_cancels_only_active_tasks(crm_2c_live_admin) -> None:
    client, tenant_id = crm_2c_live_admin
    expected = {}
    cancelled = set()
    for kind, (route, fields) in PARENTS.items():
        parent = await post(client, f"{BASE}/{route}", fields)
        for status in ("open", "in_progress", "completed"):
            task = await post(
                client,
                f"{BASE}/tasks",
                {
                    "title": f"{kind} {status}",
                    "status": status if status != "completed" else "open",
                    "entity_type": kind,
                    "entity_id": parent["id"],
                },
            )
            task_id = UUID(task["id"])
            if status == "completed":
                await post(
                    client,
                    f"{BASE}/tasks/{task_id}/complete",
                    {"expected_version": 1},
                    status=200,
                )
                expected[task_id] = ("completed", 2)
            else:
                cancelled.add(task_id)
                expected[task_id] = ("cancelled", 2)
        deleted = await client.delete(f"{BASE}/{route}/{parent['id']}", headers=csrf(client))
        assert deleted.status_code == 204, deleted.text

    async with get_session_factory()() as session:
        await set_tenant_context(session, tenant_id)
        actual = await session.execute(select(CrmTask.id, CrmTask.status, CrmTask.version))
        assert {row.id: (row.status, row.version) for row in actual} == expected
        audited = await session.scalars(
            select(AuditLog.resource_id).where(AuditLog.action == "crm.task.auto_cancelled")
        )
        assert {UUID(str(resource_id)) for resource_id in audited} == cancelled


async def test_member_deactivation_and_lead_write_rules(
    crm_2c_live_client, crm_permission_scenario
) -> None:
    admin = crm_2c_live_client
    async with aclosing(crm_permission_scenario(admin, permission="crm:tasks:read")) as scenario:
        _, clients, members, tenant_id, _, _, _ = await anext(scenario)
        rep = clients["sales_rep"]
        rep_id = members["sales_rep"]
        lead = await post(
            admin,
            f"{BASE}/leads",
            {"first_name": "Claim", "last_name": "First", "email": "crm-2c-claim@example.com"},
        )
        parent = {"entity_type": "lead", "entity_id": lead["id"]}
        timeline = await rep.get(f"{BASE}/timeline", params=parent)
        assert timeline.status_code == 200, timeline.text
        for route, body in CHILDREN.items():
            failure = await rep.post(f"{BASE}/{route}", json={**body, **parent}, headers=csrf(rep))
            assert failure.status_code == 409, failure.text
            assert "claim" in failure.json()["error"]["message"].lower()

        await post(rep, f"{BASE}/leads/{lead['id']}/claim", None, status=200)
        for route, body in CHILDREN.items():
            await post(rep, f"{BASE}/{route}", {**body, **parent})
        await post(
            rep,
            f"{BASE}/leads/{lead['id']}/convert",
            {"account_name": "Converted in live 2C test", "create_deal": False},
            status=200,
            key=str(uuid4()),
        )
        await post(rep, f"{BASE}/notes", {**CHILDREN["notes"], **parent})
        for route in ("activities", "tasks"):
            failure = await rep.post(
                f"{BASE}/{route}", json={**CHILDREN[route], **parent}, headers=csrf(rep)
            )
            assert failure.status_code == 409, failure.text
            assert "converted" in failure.json()["error"]["message"].lower()
        timeline = await rep.get(f"{BASE}/timeline", params=parent)
        assert timeline.status_code == 200, timeline.text
        assert timeline.json()["meta"]["total"] == 4

        standalone = {}
        for status in ("open", "in_progress", "completed", "cancelled"):
            task = await post(
                rep,
                f"{BASE}/tasks",
                {"title": status, "status": "in_progress" if status == "in_progress" else "open"},
            )
            task_id = task["id"]
            standalone[UUID(task_id)] = status
            if status == "completed":
                await post(
                    rep, f"{BASE}/tasks/{task_id}/complete", {"expected_version": 1}, status=200
                )
            if status == "cancelled":
                updated = await rep.patch(
                    f"{BASE}/tasks/{task_id}",
                    json={"expected_version": 1, "status": "cancelled"},
                    headers=csrf(rep),
                )
                assert updated.status_code == 200, updated.text

        deactivated = await admin.patch(
            f"/api/v1/memberships/{rep_id}", json={"status": "suspended"}, headers=csrf(admin)
        )
        assert deactivated.status_code == 200, deactivated.text
        async with get_session_factory()() as session:
            await set_tenant_context(session, UUID(tenant_id))
            rows = await session.scalars(select(CrmTask).where(CrmTask.id.in_(standalone)))
            for row in rows:
                status = standalone[row.id]
                assert row.status == status
                assert row.version == 2
                expected_assignee = None if status in ("open", "in_progress") else UUID(rep_id)
                assert row.assigned_to_membership_id == expected_assignee
            audit = await session.scalar(
                select(AuditLog).where(
                    AuditLog.action == "crm.ownership.unassigned_on_member_deactivation"
                )
            )
            assert audit is not None
            assert audit.metadata_json["counts"]["tasks"] == 3


async def test_backfill_2c_all_orgs_is_idempotent(crm_2c_live_admin) -> None:
    _, tenant_id = crm_2c_live_admin
    codes = {permission.code for permission in CRM_2C_PERMISSIONS}
    factory = get_session_factory()

    async def run_cli():
        result = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "-m", "app.scripts.backfill_crm_2c", "--all-orgs"],
            capture_output=True,
            text=True,
            timeout=90,
        )
        assert result.returncode == 0, result.stderr
        prefix = "Backfill 2C complete: "
        assert result.stdout.startswith(prefix), result.stdout
        totals = ast.literal_eval(result.stdout.removeprefix(prefix))
        assert all(isinstance(value, int) and value >= 0 for value in totals.values())
        return totals

    async with factory.begin() as session:
        await set_tenant_context(session, tenant_id)
        assert await session.scalar(text("SELECT current_user")) == "app_runtime"
        grants = (
            await session.execute(
                select(RolePermission.role_id, RolePermission.permission_id).where(
                    RolePermission.permission_id.in_(
                        select(Permission.id).where(Permission.code.in_(codes))
                    )
                )
            )
        ).all()
        assert len(grants) > len(codes)
        await session.execute(
            delete(RolePermission).where(
                RolePermission.permission_id.in_(
                    select(Permission.id).where(Permission.code.in_(codes))
                )
            )
        )

    first = await run_cli()
    assert first["organizations_processed"] >= 1
    assert first["grants_added"] >= len(grants)
    async with factory.begin() as session:
        await set_tenant_context(session, tenant_id)
        restored = (
            await session.execute(
                select(RolePermission.role_id, RolePermission.permission_id)
                .join(Permission, RolePermission.permission_id == Permission.id)
                .where(Permission.code.in_(codes))
            )
        ).all()
        assert set(restored) == set(grants)
        admin_codes = await session.scalars(
            select(Permission.code)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .join(Role, Role.id == RolePermission.role_id)
            .where(Role.slug == "organization_admin", Permission.code.in_(codes))
        )
        assert set(admin_codes) == codes

    second = await run_cli()
    assert second == {
        "organizations_processed": first["organizations_processed"],
        "permissions_added": 0,
        "roles_created": 0,
        "grants_added": 0,
    }
