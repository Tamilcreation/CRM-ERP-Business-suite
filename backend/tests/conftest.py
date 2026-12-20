"""Shared pytest fixtures for Business Suite backend tests."""

import asyncio
import os
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text, update

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("LOG_FORMAT", "console")

from app.core.config import get_settings  # noqa: E402
from app.core.database import set_tenant_context  # noqa: E402
from app.main import create_app  # noqa: E402
from app.modules.ar import models as _ar_models  # noqa: E402, F401
from app.modules.audit.models import AuditLog  # noqa: E402
from app.modules.crm.models import CrmPipelineStage  # noqa: E402
from app.modules.finance import models as _finance_models  # noqa: E402, F401
from app.modules.inventory import models as _inventory_models  # noqa: E402, F401
from app.modules.procurement import models as _procurement_models  # noqa: E402, F401
from app.modules.sales import models as _sales_models  # noqa: E402, F401


@pytest.fixture
def crm_offline_redis(monkeypatch):
    """Keep SQLite CRM fixtures from opening Redis pools on pytest's per-test loops."""
    from app.modules.authentication import rate_limit, service

    def unavailable():
        raise RuntimeError("SQLite CRM tests use in-process authentication fallbacks")

    monkeypatch.setattr(rate_limit, "get_redis_client", unavailable)
    monkeypatch.setattr(service, "get_redis_client", unavailable)


@pytest_asyncio.fixture
async def async_client() -> AsyncIterator[AsyncClient]:
    """Yield an AsyncClient bound to a fresh FastAPI application instance."""
    get_settings.cache_clear()
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


@pytest.fixture
def check_stage_reorder():
    """Exercise the same persisted layouts with SQLite and tenant-scoped PostgreSQL."""

    async def check(client, factory, tenant_id, *, live):
        headers = {"X-CSRF-Token": client.cookies.get("bs_csrf_token", "")}
        for highest in (1, 1000, 10001, 2**31 - 1):
            legacy = highest > 1000
            pipeline = await client.post(
                "/api/v1/crm/pipelines",
                json={
                    "name": f"Positions {highest}",
                    "stages": [
                        {"name": "Open", "slug": "open", "position": 0 if legacy else highest - 1},
                        {
                            "name": "Won",
                            "slug": "won",
                            "position": 1 if legacy else highest,
                            "is_closed": True,
                            "is_won": True,
                            "probability_pct": 100,
                        },
                    ],
                },
                headers=headers,
            )
            assert pipeline.status_code == 201, pipeline.text
            data = pipeline.json()
            stages_url = f"/api/v1/crm/pipelines/{data['id']}/stages"
            open_id, won_id = [stage["id"] for stage in data["stages"]]
            if legacy:
                async with factory.begin() as session:
                    if live:
                        await set_tenant_context(session, tenant_id)
                        assert await session.scalar(text("SELECT current_user")) == "app_runtime"
                    # Reverse PK order so the old 10000+idx implementation always collides.
                    for idx, sid in enumerate(sorted((open_id, won_id))):
                        await session.execute(
                            update(CrmPipelineStage)
                            .where(CrmPipelineStage.id == UUID(sid))
                            .values(position=highest - idx)
                        )
            invalid = await client.patch(
                f"{stages_url}/{open_id}", json={"position": 1001}, headers=headers
            )
            assert invalid.status_code == 422
            invalid = await client.post(
                stages_url, json={"name": "Late", "slug": "late", "position": 1001}, headers=headers
            )
            assert invalid.status_code == 422

            order = {"stage_ids": [won_id, open_id]}
            moved = await client.post(f"{stages_url}/reorder", json=order, headers=headers)
            assert moved.status_code == 200, moved.text
            persisted = (await client.get(f"/api/v1/crm/pipelines/{data['id']}")).json()["stages"]
            assert moved.json() == persisted
            assert [(s["id"], s["position"], s["is_closed"], s["is_won"]) for s in persisted] == [
                (won_id, 0, True, True),
                (open_id, 1, False, False),
            ]

        # Make position zero available. Whichever operation wins consumes it.
        freed = await client.patch(f"{stages_url}/{won_id}", json={"position": 2}, headers=headers)
        assert freed.status_code == 200
        new_stage = {"name": "Next", "slug": "next", "position": 0}
        create = client.post(stages_url, json=new_stage, headers=headers)
        reorder = client.post(f"{stages_url}/reorder", json=order, headers=headers)
        if live:
            created, moved = await asyncio.gather(create, reorder)
        else:
            created, moved = await create, await reorder
        assert (created.status_code, moved.status_code) in {(201, 409), (409, 200)}
        final = (await client.get(f"/api/v1/crm/pipelines/{data['id']}")).json()["stages"]
        positions = [s["position"] for s in final]
        assert positions == ([0, 1, 2] if created.status_code == 201 else [0, 1])

    return check


@pytest.fixture
def check_stage_capacity():
    async def check(client, factory, tenant_id, *, live):
        headers = {"X-CSRF-Token": client.cookies.get("bs_csrf_token", "")}
        url = "/api/v1/crm/pipelines"
        stages = [
            {
                "name": f"Stage {i}",
                "slug": f"stage_{i}",
                "position": i,
                "is_closed": i in (1, 2),
                "is_won": i == 1,
            }
            for i in range(51)
        ]
        bad = await client.post(url, json={"name": "Over cap", "stages": stages}, headers=headers)
        assert bad.status_code == 422, bad.text
        pipe = await client.post(
            url, json={"name": "Capacity", "stages": stages[:49]}, headers=headers
        )
        assert pipe.status_code == 201, pipe.text
        pid = pipe.json()["id"]
        path = f"{url}/{pid}/stages"
        first = client.post(path, json=stages[49], headers=headers)
        second = client.post(path, json=stages[50], headers=headers)
        if live:
            responses = await asyncio.gather(first, second)
        else:
            responses = [await first, await second]
        assert sorted(r.status_code for r in responses) == [201, 409]
        assert "50" in next(r.text for r in responses if r.status_code == 409)
        current = (await client.get(f"{url}/{pid}")).json()["stages"]
        assert len(current) == 50
        closed = {s["id"]: s["is_won"] for s in current if s["is_closed"]}
        assert set(closed.values()) == {True, False}
        ids = [s["id"] for s in reversed(current)]
        too_many = await client.post(
            f"{path}/reorder", json={"stage_ids": [ids[0]] * 501}, headers=headers
        )
        assert too_many.status_code == 422
        for invalid in (ids[:-1], ids[:-1] + [ids[0]], ids + [str(uuid4())], []):
            failure = await client.post(
                f"{path}/reorder", json={"stage_ids": invalid}, headers=headers
            )
            assert failure.status_code == 409, failure.text
        reordered = await client.post(f"{path}/reorder", json={"stage_ids": ids}, headers=headers)
        assert reordered.status_code == 200
        assert [s["id"] for s in reordered.json()] == ids

        async with factory.begin() as session:
            if live:
                await set_tenant_context(session, tenant_id)
                assert await session.scalar(text("SELECT current_user")) == "app_runtime"
            legacy_id = uuid4()
            session.add(
                CrmPipelineStage(
                    id=legacy_id,
                    tenant_id=tenant_id,
                    pipeline_id=UUID(pid),
                    name="Legacy",
                    slug="legacy",
                    position=60,
                )
            )
        ids.insert(0, str(legacy_id))
        reordered = await client.post(f"{path}/reorder", json={"stage_ids": ids}, headers=headers)
        assert reordered.status_code == 200, reordered.text
        assert [s["id"] for s in reordered.json()] == ids
        assert [s["position"] for s in reordered.json()] == list(range(51))
        assert {s["id"]: s["is_won"] for s in reordered.json() if s["is_closed"]} == closed
        for stage_id in closed:
            invalid = await client.post(
                "/api/v1/crm/deals",
                headers=headers,
                json={"title": "Closed at creation", "pipeline_id": pid, "stage_id": stage_id},
            )
            assert invalid.status_code == 400, invalid.text

        archived = await client.patch(f"{url}/{pid}", json={"is_active": False}, headers=headers)
        assert archived.status_code == 200
        restored = await client.patch(f"{url}/{pid}", json={"is_active": True}, headers=headers)
        assert restored.status_code == 409
        removed = await client.delete(f"{path}/{legacy_id}", headers=headers)
        assert removed.status_code == 204
        restored = await client.patch(f"{url}/{pid}", json={"is_active": True}, headers=headers)
        assert restored.status_code == 200
        assert len(restored.json()["stages"]) == 50

    return check


@pytest.fixture
def check_deal_owner_patch():
    async def check(admin, rep, factory, tenant_id, *, live):
        admin_headers = {"X-CSRF-Token": admin.cookies.get("bs_csrf_token", "")}
        rep_headers = {"X-CSRF-Token": rep.cookies.get("bs_csrf_token", "")}
        created = await rep.post(
            "/api/v1/crm/deals", json={"title": "Ownership test"}, headers=rep_headers
        )
        assert created.status_code == 201, created.text
        deal = created.json()
        path = f"/api/v1/crm/deals/{deal['id']}"
        owner = deal["owner_membership_id"]
        admin_id = next(
            x["id"] for x in (await admin.get("/api/v1/crm/owners")).json() if x["id"] != owner
        )

        async def patch(client, headers, body, version, status=200):
            response = await client.patch(
                path, headers=headers, json={**body, "expected_version": version}
            )
            assert response.status_code == status, response.text
            return response.json()

        for new_owner in (admin_id, None):
            await patch(rep, rep_headers, {"owner_membership_id": new_owner}, 1, 403)
        assert (await admin.get(path)).json() == deal
        await patch(admin, admin_headers, {"unexpected": True}, 1, 422)
        same = await patch(rep, rep_headers, {"owner_membership_id": owner, "title": "Renamed"}, 1)
        assert (same["owner_membership_id"], same["version"]) == (owner, 2)
        omitted = await patch(rep, rep_headers, {"title": "Renamed again"}, 2)
        assert (omitted["owner_membership_id"], omitted["version"]) == (owner, 3)
        for body in ({}, {"owner_membership_id": owner}, {"title": " Renamed again "}):
            assert await patch(rep, rep_headers, body, 3) == omitted

        foreign = await admin.post(
            "/api/v1/organizations",
            json={"name": "Foreign Owner", "slug": f"owner-{uuid4().hex[:10]}"},
            headers=admin_headers,
        )
        assert foreign.status_code == 201, foreign.text
        foreign_owner = (await admin.get("/api/v1/crm/owners")).json()[0]["id"]
        switched = await admin.post(
            "/api/v1/auth/switch-organization",
            json={"organization_id": str(tenant_id)},
            headers={"X-CSRF-Token": admin.cookies.get("bs_csrf_token", "")},
        )
        assert switched.status_code == 200, switched.text
        admin_headers = {"X-CSRF-Token": admin.cookies.get("bs_csrf_token", "")}
        errors = [
            await patch(admin, admin_headers, {"owner_membership_id": mid}, 3, 404)
            for mid in (foreign_owner, str(uuid4()))
        ]
        assert [e["error"]["message"] for e in errors] == ["Deal owner not found."] * 2
        assert (await admin.get(path)).json() == omitted

        cleared = await patch(admin, admin_headers, {"owner_membership_id": None}, 3)
        assert (cleared["owner_membership_id"], cleared["version"]) == (None, 4)
        assert (await admin.get(path)).json() == cleared
        assigned = await patch(admin, admin_headers, {"owner_membership_id": admin_id}, 4)
        assert (assigned["owner_membership_id"], assigned["version"]) == (admin_id, 5)
        assert (await admin.get(path)).json() == assigned

        async with factory.begin() as session:
            if live:
                await set_tenant_context(session, tenant_id)
                assert await session.scalar(text("SELECT current_user")) == "app_runtime"
            events = (
                await session.scalars(
                    select(AuditLog.metadata_json).where(
                        AuditLog.resource_id == deal["id"],
                        AuditLog.action == "crm.deal.updated",
                    )
                )
            ).all()
        assert len(events) == 4
        assert {
            (event["old_owner_membership_id"], event["new_owner_membership_id"])
            for event in events
            if "old_owner_membership_id" in event
        } == {
            (owner, None),
            (None, admin_id),
        }
        assert (await admin.delete(path, headers=admin_headers)).status_code == 204

    return check


@pytest.fixture
def crm_permission_scenario():
    """Build tenant members with built-in and single-permission roles through the API."""

    async def setup(admin, *, permission=None, permissions=None):
        from contextlib import AsyncExitStack

        from app.core.email import clear_sent_invitation_emails, get_sent_invitation_emails

        async def authenticate(client, email):
            credentials = {"email": email, "password": "Enterprise#Pass2026!"}
            registered = await client.post(
                "/api/v1/auth/register", json={**credentials, "full_name": email.split("@")[0]}
            )
            assert registered.status_code == 201, registered.text
            logged_in = await client.post("/api/v1/auth/login", json=credentials)
            assert logged_in.status_code == 200, logged_in.text

        def csrf(client):
            return {"X-CSRF-Token": client.cookies.get("bs_csrf_token", "")}

        base = "/api/v1"
        suffix = uuid4().hex[:10]
        await authenticate(admin, f"admin-{suffix}@example.com")
        foreign = await admin.post(
            f"{base}/organizations",
            json={"name": "Foreign CRM", "slug": f"foreign-{suffix}"},
            headers=csrf(admin),
        )
        assert foreign.status_code == 201, foreign.text
        foreign_pipeline = (await admin.get(f"{base}/crm/pipelines")).json()[0]["id"]
        foreign_owners = (await admin.get(f"{base}/crm/owners")).json()
        foreign_tag = await admin.post(
            f"{base}/crm/tags", json={"name": "Foreign tag"}, headers=csrf(admin)
        )
        assert foreign_tag.status_code == 201, foreign_tag.text
        org = await admin.post(
            f"{base}/organizations",
            json={"name": "CRM Permissions", "slug": f"local-{suffix}"},
            headers=csrf(admin),
        )
        assert org.status_code == 201, org.text
        custom = await admin.post(
            f"{base}/roles",
            json={
                "name": "Custom permissions",
                "slug": "single",
                "permission_codes": permissions if permissions is not None else [permission],
            },
            headers=csrf(admin),
        )
        assert custom.status_code == 201, custom.text
        roles = {r["slug"]: r["id"] for r in (await admin.get(f"{base}/roles")).json()["items"]}

        async with AsyncExitStack() as stack:
            clients = {}
            members = {}
            for role in ("single", "sales_rep", "read_only"):
                address = f"2001:db8:{suffix[:4]}:{suffix[4:8]}::{len(clients) + 1}"
                member = await stack.enter_async_context(
                    AsyncClient(
                        transport=ASGITransport(
                            app=admin._transport.app,
                            client=(address, 12345),
                        ),
                        base_url="http://testserver",
                    )
                )
                email = f"{role.replace('_', '-')}-{suffix}@example.com"
                await authenticate(member, email)
                clear_sent_invitation_emails()
                invite = await admin.post(
                    f"{base}/invitations",
                    json={"email": email, "role_id": roles[role]},
                    headers=csrf(admin),
                )
                assert invite.status_code == 201, invite.text
                accepted = await member.post(
                    f"{base}/invitations/accept",
                    json={"token": get_sent_invitation_emails()[-1].invite_token},
                    headers=csrf(member),
                )
                assert accepted.status_code == 200, accepted.text
                switched = await member.post(
                    f"{base}/auth/switch-organization",
                    json={"organization_id": org.json()["id"]},
                    headers=csrf(member),
                )
                assert switched.status_code == 200, switched.text
                clients[role] = member
                members[role] = accepted.json()["membership_id"]

            yield (
                csrf,
                clients,
                members,
                org.json()["id"],
                foreign_pipeline,
                foreign_tag.json()["id"],
                foreign_owners[0]["id"],
            )

    return setup


@pytest.fixture
def check_crm_tag_permission(crm_permission_scenario):
    async def check(admin):
        from contextlib import aclosing

        async with aclosing(crm_permission_scenario(admin, permission="crm:deals:update")) as setup:
            csrf, clients, members, _, _, foreign_tag, _ = await anext(setup)
            base = "/api/v1/crm"
            tag = await admin.post(f"{base}/tags", json={"name": "Local tag"}, headers=csrf(admin))
            assert tag.status_code == 201, tag.text
            tag_id = tag.json()["id"]
            rep = clients["sales_rep"]
            records = {
                "deal": {"title": "Rep deal"},
                "lead": {"first_name": "Rep", "last_name": "Lead"},
                "account": {"name": "Rep Company"},
                "contact": {"first_name": "Rep", "last_name": "Contact"},
            }
            for kind, body in records.items():
                created = await rep.post(f"{base}/{kind}s", json=body, headers=csrf(rep))
                assert created.status_code == 201, created.text
                payload = {"entity_type": kind, "entity_id": created.json()["id"], "tag_id": tag_id}
                attached = await rep.post(f"{base}/tags/attach", json=payload, headers=csrf(rep))
                assert attached.status_code == 204, attached.text
                ro = clients["read_only"]
                denied = await ro.post(f"{base}/tags/attach", json=payload, headers=csrf(ro))
                assert denied.status_code == 403, denied.text

            custom = clients["single"]
            owned = await admin.post(
                f"{base}/deals",
                json={"title": "Custom deal", "owner_membership_id": members["single"]},
                headers=csrf(admin),
            )
            assert owned.status_code == 201, owned.text
            payload = {"entity_type": "deal", "entity_id": owned.json()["id"], "tag_id": tag_id}
            assert (
                await custom.post(f"{base}/tags/attach", json=payload, headers=csrf(custom))
            ).status_code == 204
            assert (
                await rep.post(f"{base}/tags/attach", json=payload, headers=csrf(rep))
            ).status_code == 404
            assert (
                await custom.delete(f"{base}/tags/attach", params=payload, headers=csrf(custom))
            ).status_code == 204
            messages = []
            for invalid_id in (foreign_tag, str(uuid4())):
                invalid = await custom.post(
                    f"{base}/tags/attach",
                    json={**payload, "tag_id": invalid_id},
                    headers=csrf(custom),
                )
                assert invalid.status_code == 404, invalid.text
                messages.append(invalid.json()["error"]["message"])
            assert messages == ["Tag not found.", "Tag not found."]
            denied = await custom.post(
                f"{base}/tags", json={"name": "Denied"}, headers=csrf(custom)
            )
            assert denied.status_code == 403

    return check


@pytest.fixture
def check_crm_pipeline_permission(crm_permission_scenario):
    async def check(admin, permission="crm:deals:create"):
        from contextlib import aclosing

        async with aclosing(crm_permission_scenario(admin, permission=permission)) as setup:
            csrf, clients, _, _, foreign_pipeline, _, _ = await anext(setup)
            base = "/api/v1/crm"
            hidden = await admin.post(
                f"{base}/deals", json={"title": "Admin-only deal"}, headers=csrf(admin)
            )
            assert hidden.status_code == 201, hidden.text
            pipeline_id = hidden.json()["pipeline_id"]
            for member in clients.values():
                listing = await member.get(f"{base}/pipelines", params={"active_only": True})
                detail = await member.get(f"{base}/pipelines/{pipeline_id}")
                assert listing.status_code == detail.status_code == 200
                assert listing.json() == [detail.json()]
                assert set(detail.json()) == {
                    "id",
                    "tenant_id",
                    "name",
                    "description",
                    "is_default",
                    "is_active",
                    "stages",
                    "created_at",
                    "updated_at",
                }
                for stage in detail.json()["stages"]:
                    assert set(stage) == {
                        "id",
                        "tenant_id",
                        "pipeline_id",
                        "name",
                        "slug",
                        "position",
                        "probability_pct",
                        "is_closed",
                        "is_won",
                        "color",
                        "created_at",
                        "updated_at",
                    }
                foreign = await member.get(f"{base}/pipelines/{foreign_pipeline}")
                assert foreign.status_code == 404
                denied = await member.patch(
                    f"{base}/pipelines/{pipeline_id}", json={"name": "Denied"}, headers=csrf(member)
                )
                assert denied.status_code == 403
            kanban = f"{base}/pipelines/{pipeline_id}/kanban"
            assert (await clients["single"].get(kanban)).status_code == 403
            rep_board = await clients["sales_rep"].get(kanban)
            assert rep_board.status_code == 200
            assert all(
                col["total_count"] == 0 and not col["deals"] and not col["totals_by_currency"]
                for col in rep_board.json()["columns"]
            )
            assert (await clients["read_only"].get(kanban)).status_code == 200

    return check


@pytest.fixture
def check_crm_owner_permission(crm_permission_scenario):
    async def check(admin):
        from contextlib import aclosing

        async with aclosing(
            crm_permission_scenario(admin, permission="crm:deals:read_all")
        ) as setup:
            csrf, clients, members, _, _, _, foreign_owner = await anext(setup)
            base = "/api/v1/crm"
            hidden = await admin.post(
                f"{base}/deals", json={"title": "Admin-only deal"}, headers=csrf(admin)
            )
            assert hidden.status_code == 201, hidden.text
            deal = hidden.json()
            assert (await clients["sales_rep"].get(f"{base}/deals/{deal['id']}")).status_code == 404
            for member in clients.values():
                owners = await member.get(f"{base}/owners")
                assert owners.status_code == 200, owners.text
                data = owners.json()
                assert all(set(row) == {"id", "display_name"} for row in data)
                assert {row["id"] for row in data} == {
                    *members.values(),
                    deal["owner_membership_id"],
                }
                assert foreign_owner not in {row["id"] for row in data}

            rep_id = members["sales_rep"]
            suspended = await admin.patch(
                f"/api/v1/memberships/{rep_id}", json={"status": "suspended"}, headers=csrf(admin)
            )
            assert suspended.status_code == 200, suspended.text
            owners = await clients["single"].get(f"{base}/owners")
            assert owners.status_code == 200
            assert rep_id not in {row["id"] for row in owners.json()}

    return check


@pytest.fixture
def check_bulk_crm_visibility(crm_permission_scenario):
    """Apply the same atomicity and visibility assertions to SQLite and PostgreSQL."""
    from contextlib import aclosing

    async def check(admin, factory, *, live):
        permissions = [
            "crm:tasks:assign",
            "crm:tasks:read",
            "crm:deals:assign",
            "crm:deals:read",
            "crm:leads:assign",
            "crm:leads:read",
            "crm:accounts:assign",
            "crm:accounts:read",
            "crm:contacts:read",
        ]
        async with aclosing(crm_permission_scenario(admin, permissions=permissions)) as setup:
            csrf, clients, members, tenant_id, _, _, _ = await anext(setup)
            caller = clients["single"]
            rep = clients["sales_rep"]
            base = "/api/v1/crm"
            target = next(
                item["id"]
                for item in (await admin.get(f"{base}/owners")).json()
                if item["id"] not in members.values()
            )

            async def create(path, fields):
                response = await admin.post(f"{base}/{path}", json=fields, headers=csrf(admin))
                assert response.status_code == 201, response.text
                return response.json()["id"]

            async def bulk(kind, *ids):
                return await caller.post(
                    f"{base}/ownership/reassign",
                    json={
                        "entity_type": kind,
                        "entity_ids": ids,
                        "target_owner_membership_id": target,
                    },
                    headers=csrf(caller),
                )

            def error_details(response):
                error = response.json()["error"]
                return error["code"], error["message"], error["details"]

            orgs = await admin.get("/api/v1/organizations")
            assert orgs.status_code == 200, orgs.text
            foreign_id = next(org["id"] for org in orgs.json()["items"] if org["id"] != tenant_id)
            for org_id in (foreign_id, tenant_id):
                switched = await admin.post(
                    "/api/v1/auth/switch-organization",
                    json={"organization_id": org_id},
                    headers=csrf(admin),
                )
                assert switched.status_code == 200, switched.text
                if org_id == foreign_id:
                    foreign_task = await create("tasks", {"title": "Other tenant task"})

            missing_id = str(uuid4())
            for kind, path, fields in (
                ("lead", "leads", {"first_name": "Bulk", "last_name": "Lead"}),
                ("account", "accounts", {"name": "Bulk Account"}),
                ("contact", "contacts", {"first_name": "Bulk", "last_name": "Contact"}),
                ("deal", "deals", {"title": "Bulk Deal"}),
            ):
                own = await create(path, {**fields, "owner_membership_id": members["single"]})
                hidden = await create(
                    path,
                    {
                        **fields,
                        "owner_membership_id": members["sales_rep"],
                        **({"name": "Hidden Account"} if kind == "account" else {}),
                    },
                )
                first = await bulk(kind, own, missing_id)
                second = await bulk(kind, own, hidden)
                assert first.status_code == second.status_code == 404
                assert error_details(first) == error_details(second)
                unchanged = await admin.get(f"{base}/{path}/{own}")
                assert unchanged.json()["owner_membership_id"] == members["single"]
                visible = await bulk(kind, own)
                assert visible.status_code == 200, visible.text

            visible_task = await create(
                "tasks", {"title": "Visible task", "assigned_to_membership_id": members["single"]}
            )
            deleted_task = await create(
                "tasks", {"title": "Deleted task", "assigned_to_membership_id": members["single"]}
            )
            removed = await admin.delete(f"{base}/tasks/{deleted_task}", headers=csrf(admin))
            assert removed.status_code == 204, removed.text
            hidden_deal = await create(
                "deals", {"title": "Hidden deal", "owner_membership_id": members["sales_rep"]}
            )
            rep_task = await rep.post(
                f"{base}/tasks",
                json={"title": "Hidden parent", "entity_type": "deal", "entity_id": hidden_deal},
                headers=csrf(rep),
            )
            assert rep_task.status_code == 201, rep_task.text
            hidden_parent_task = rep_task.json()["id"]
            async with factory.begin() as session:
                await set_tenant_context(session, UUID(tenant_id))
                if live:
                    assert await session.scalar(text("SELECT current_user")) == "app_runtime"
                from app.modules.crm.models import CrmTask

                await session.execute(
                    update(CrmTask)
                    .where(CrmTask.id == UUID(hidden_parent_task))
                    .values(assigned_to_membership_id=UUID(members["single"]))
                )

            hidden_scope = await create("tasks", {"title": "Outside the caller task scope"})
            expected = await bulk("task", visible_task, missing_id)
            assert expected.status_code == 404, expected.text
            for inaccessible in (deleted_task, hidden_parent_task, hidden_scope, foreign_task):
                result = await bulk("task", visible_task, inaccessible)
                assert result.status_code == 404, result.text
                assert error_details(result) == error_details(expected)
            unchanged_task = (await admin.get(f"{base}/tasks/{visible_task}")).json()
            assert unchanged_task["version"] == 1
            assert unchanged_task["assigned_to_membership_id"] == members["single"]
            success = await bulk("task", visible_task)
            assert success.status_code == 200, success.text
            assert success.json()["updated_count"] == 1

    return check


@pytest.fixture
def check_crm_2c_replay_visibility(crm_permission_scenario):
    from contextlib import aclosing

    async def check(admin):
        async with aclosing(crm_permission_scenario(admin, permission="crm:tasks:assign")) as setup:
            csrf, clients, _, _, _, _, _ = await anext(setup)
            rep = clients["sales_rep"]
            base = "/api/v1/crm"
            deal = await rep.post(f"{base}/deals", json={"title": "Replay deal"}, headers=csrf(rep))
            assert deal.status_code == 201, deal.text
            deal_id = deal.json()["id"]
            creates = {
                "notes": {"body": "Previously visible note"},
                "activities": {"activity_type": "call", "subject": "Previously visible call"},
                "tasks": {"title": "Previously visible task"},
            }
            for path, data in creates.items():
                data.update(entity_type="deal", entity_id=deal_id)
                headers = {**csrf(rep), "Idempotency-Key": f"{path}-{uuid4()}"}
                original = await rep.post(f"{base}/{path}", json=data, headers=headers)
                assert original.status_code == 201, original.text
                replay = await rep.post(f"{base}/{path}", json=data, headers=headers)
                assert replay.status_code == 201, replay.text
                assert replay.json() == original.json()
                data["key"] = headers["Idempotency-Key"]

            moved = await admin.patch(
                f"{base}/deals/{deal_id}",
                json={"expected_version": 1, "owner_membership_id": None},
                headers=csrf(admin),
            )
            assert moved.status_code == 200, moved.text
            for path, data in creates.items():
                key = data.pop("key")
                replay = await rep.post(
                    f"{base}/{path}", json=data, headers={**csrf(rep), "Idempotency-Key": key}
                )
                fresh = await rep.post(f"{base}/{path}", json=data, headers=csrf(rep))
                assert replay.status_code == fresh.status_code == 404
                for field in ("code", "message", "details"):
                    assert replay.json()["error"][field] == fresh.json()["error"][field]

    return check


@pytest.fixture
def check_crm_2c_task_fingerprint():
    from app.core.idempotency import (
        IdempotencyKey,
        compute_idempotency_key_hash,
        compute_request_hash,
    )
    from app.modules.crm.schemas import TaskCreate

    async def check(client, factory, tenant_id):
        path = "/api/v1/crm/tasks"
        title = f"Assignee fingerprint {uuid4()}"
        omitted = {"title": title}
        unassigned = {"title": title, "assigned_to_membership_id": None}
        for legacy in (False, True):
            for original, changed in ((omitted, unassigned), (unassigned, omitted)):
                key = str(uuid4())
                headers = {"X-CSRF-Token": client.cookies["bs_csrf_token"], "Idempotency-Key": key}
                first = await client.post(path, json=original, headers=headers)
                assert first.status_code == 201, first.text

                if legacy:
                    old_payload = TaskCreate.model_validate(original).model_dump(mode="json")
                    async with factory.begin() as session:
                        await set_tenant_context(session, tenant_id)
                        await session.execute(
                            update(IdempotencyKey)
                            .where(
                                IdempotencyKey.tenant_id == tenant_id,
                                IdempotencyKey.scope == "crm.task.create",
                                IdempotencyKey.key_hash == compute_idempotency_key_hash(key),
                            )
                            .values(request_hash=compute_request_hash(old_payload))
                        )

                replay = await client.post(path, json=original, headers=headers)
                assert replay.status_code == 201, replay.text
                assert replay.json() == first.json()
                is_unassigned = first.json()["assigned_to_membership_id"] is None
                assert is_unassigned == (original == unassigned)
                mismatch = await client.post(path, json=changed, headers=headers)
                assert mismatch.status_code == 422, mismatch.text

        listed = await client.get(path, params={"q": title})
        assert listed.status_code == 200, listed.text
        assert listed.json()["meta"]["total"] == 4

    return check
