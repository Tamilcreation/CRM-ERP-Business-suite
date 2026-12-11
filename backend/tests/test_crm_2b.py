"""Sub-Phase 2B CRM unit & API tests: pipelines, stages, deals, Kanban, close/reopen, export."""

from collections.abc import AsyncIterator
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from app.common.models import Base
from app.core.config import get_settings
from app.core.database import get_db_session
from app.main import create_app
from app.modules.audit.models import AuditLog
from app.modules.authentication.rate_limit import reset_local_rate_limits
from app.modules.crm.deals_service import seed_default_pipeline
from app.modules.crm.models import CrmDeal
from app.modules.crm.schemas import (
    DealCreate,
    DealUpdate,
    LeadConvertDealInput,
    PipelineCreate,
    TagCreate,
)
from app.modules.rbac.models import Role
from app.modules.users.models import OrganizationInvitation
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

STRONG_PASSWORD = "Enterprise#Pass2026!"


@pytest_asyncio.fixture
async def crm2b_client(
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[tuple[AsyncClient, async_sessionmaker[AsyncSession]]]:
    from app.modules.authentication import rate_limit

    def _offline_redis() -> object:
        raise RuntimeError("SQLite unit tests use in-process rate-limit windows")

    monkeypatch.setattr(rate_limit, "get_redis_client", _offline_redis)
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
    session_factory: async_sessionmaker[AsyncSession],
    *,
    email: str,
    full_name: str,
    role_id: str,
) -> str:
    inv = await admin_client.post(
        "/api/v1/invitations",
        json={"email": email, "role_id": role_id},
        headers=_csrf(admin_client),
    )
    assert inv.status_code == 201, inv.text

    from app.core.email import get_sent_invitation_emails

    raw_token = get_sent_invitation_emails()[-1].invite_token

    async with AsyncClient(
        transport=admin_client._transport, base_url="http://testserver"
    ) as member_client:
        await _register_and_login(member_client, email=email, full_name=full_name)
        acc = await member_client.post(
            "/api/v1/invitations/accept",
            json={"token": raw_token},
            headers=_csrf(member_client),
        )
        assert acc.status_code == 200, acc.text
        return str(acc.json()["membership_id"])


@pytest.mark.asyncio
async def test_pipeline_stage_crud_reorder_and_delete_guards(
    crm2b_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Verify default pipeline seeding, stage reorder, and 409 stage/pipeline guards."""
    client, factory = crm2b_client
    await _register_and_login(client, email="pipe-admin@example.com", full_name="Pipeline Admin")
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Pipe Org", "slug": "pipe-org", "default_currency": "EUR"},
        headers=_csrf(client),
    )
    assert org.status_code == 201
    org_id = UUID(org.json()["id"])

    # Default pipeline was seeded during org creation and re-seeding is idempotent
    pipelines = await client.get("/api/v1/crm/pipelines")
    assert pipelines.status_code == 200
    items = pipelines.json()
    assert len(items) == 1
    assert items[0]["name"] == "Standard Sales Pipeline"
    assert items[0]["is_default"] is True
    assert [s["slug"] for s in items[0]["stages"]] == [
        "new",
        "qualified",
        "proposal",
        "negotiation",
        "won",
        "lost",
    ]
    async with factory() as db:
        assert await seed_default_pipeline(db, tenant_id=org_id) == 0

    default_pid = items[0]["id"]
    # Archiving or deleting default pipeline is blocked with 409
    assert (
        await client.patch(
            f"/api/v1/crm/pipelines/{default_pid}",
            json={"is_active": False},
            headers=_csrf(client),
        )
    ).status_code == 409
    assert (
        await client.delete(f"/api/v1/crm/pipelines/{default_pid}", headers=_csrf(client))
    ).status_code == 409

    # Create secondary pipeline + stages, reorder, then create deal blocking stage/pipeline delete
    sec = await client.post(
        "/api/v1/crm/pipelines",
        json={
            "name": "Enterprise Deals",
            "stages": [
                {"name": "Discovery", "slug": "discovery", "position": 0, "probability_pct": 15},
                {"name": "Review", "slug": "review", "position": 1, "probability_pct": 60},
                {
                    "name": "Won",
                    "slug": "won",
                    "position": 2,
                    "probability_pct": 100,
                    "is_closed": True,
                    "is_won": True,
                },
            ],
        },
        headers=_csrf(client),
    )
    assert sec.status_code == 201, sec.text
    sec_pid = sec.json()["id"]
    sec_stages = sec.json()["stages"]
    assert len(sec_stages) == 3

    reordered = await client.post(
        f"/api/v1/crm/pipelines/{sec_pid}/stages/reorder",
        json={"stage_ids": [sec_stages[1]["id"], sec_stages[0]["id"], sec_stages[2]["id"]]},
        headers=_csrf(client),
    )
    assert reordered.status_code == 200, reordered.text
    assert [s["slug"] for s in reordered.json()] == ["review", "discovery", "won"]

    # Place a deal in Discovery -> blocks stage delete, closed flag toggle, and pipeline delete
    deal = await client.post(
        "/api/v1/crm/deals",
        json={"title": "Big Ent Deal", "pipeline_id": sec_pid, "stage_id": sec_stages[0]["id"]},
        headers=_csrf(client),
    )
    assert deal.status_code == 201
    assert deal.json()["currency"] == "EUR"

    assert (
        await client.delete(
            f"/api/v1/crm/pipelines/{sec_pid}/stages/{sec_stages[0]['id']}",
            headers=_csrf(client),
        )
    ).status_code == 409
    assert (
        await client.patch(
            f"/api/v1/crm/pipelines/{sec_pid}/stages/{sec_stages[0]['id']}",
            json={"is_closed": True},
            headers=_csrf(client),
        )
    ).status_code == 409
    assert (
        await client.delete(f"/api/v1/crm/pipelines/{sec_pid}", headers=_csrf(client))
    ).status_code == 409

    # Deleting Review (empty open stage) succeeds, while deleting last open stage (Discovery) fails
    assert (
        await client.delete(
            f"/api/v1/crm/pipelines/{sec_pid}/stages/{sec_stages[1]['id']}",
            headers=_csrf(client),
        )
    ).status_code == 204
    assert (
        await client.delete(f"/api/v1/crm/deals/{deal.json()['id']}", headers=_csrf(client))
    ).status_code == 204
    # Cannot delete the last open stage even after deal deleted
    assert (
        await client.delete(
            f"/api/v1/crm/pipelines/{sec_pid}/stages/{sec_stages[0]['id']}",
            headers=_csrf(client),
        )
    ).status_code == 409
    # Now non-default empty pipeline deletes cleanly
    assert (
        await client.delete(f"/api/v1/crm/pipelines/{sec_pid}", headers=_csrf(client))
    ).status_code == 204


@pytest.mark.asyncio
async def test_deal_idempotency_patch_transfer_and_close_reopen_permissions(
    check_deal_owner_patch,
    crm2b_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Verify optional deal idempotency, PATCH null/transfer rules, and close/reopen separation."""
    client, factory = crm2b_client
    await _register_and_login(client, email="deal-mgr@example.com", full_name="Deal Manager")
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Deal Org", "slug": "deal-org"},
        headers=_csrf(client),
    )
    assert org.status_code == 201
    roles = (await client.get("/api/v1/roles")).json()["items"]
    rep_role_id = next(r["id"] for r in roles if r["slug"] == "sales_rep")

    await _invite_and_accept_role(
        client, factory, email="deal-rep@example.com", full_name="Deal Rep", role_id=rep_role_id
    )

    pipes = (await client.get("/api/v1/crm/pipelines")).json()
    default_pipe = pipes[0]
    stage_new = next(s for s in default_pipe["stages"] if s["slug"] == "new")
    stage_prop = next(s for s in default_pipe["stages"] if s["slug"] == "proposal")
    stage_won = next(s for s in default_pipe["stages"] if s["slug"] == "won")
    stage_lost = next(s for s in default_pipe["stages"] if s["slug"] == "lost")

    # Manager creates secondary pipeline for cross-pipeline transfer test
    pipe2 = (
        await client.post(
            "/api/v1/crm/pipelines",
            json={
                "name": "Channel Pipeline",
                "stages": [
                    {"name": "Partner", "slug": "partner", "position": 0, "probability_pct": 20},
                    {
                        "name": "Closed Won",
                        "slug": "won",
                        "position": 1,
                        "probability_pct": 100,
                        "is_closed": True,
                        "is_won": True,
                    },
                ],
            },
            headers=_csrf(client),
        )
    ).json()
    pipe2_open = pipe2["stages"][0]
    pipe2_closed = pipe2["stages"][1]

    # Log in as Sales Rep
    async with AsyncClient(
        transport=client._transport, base_url="http://testserver"
    ) as rep_client:
        login = await rep_client.post(
            "/api/v1/auth/login",
            json={"email": "deal-rep@example.com", "password": STRONG_PASSWORD},
        )
        assert login.status_code == 200

        await check_deal_owner_patch(
            client, rep_client, factory, UUID(org.json()["id"]), live=False
        )

        # 1. Optional Idempotency-Key on POST /crm/deals
        d1 = await rep_client.post(
            "/api/v1/crm/deals",
            json={"title": "Direct API Deal", "amount": "1500.00"},
            headers=_csrf(rep_client),
        )
        assert d1.status_code == 201

        idem_hdrs = {**_csrf(rep_client), "Idempotency-Key": "deal-key-1"}
        d2 = await rep_client.post(
            "/api/v1/crm/deals",
            json={
                "title": "Idem Deal",
                "amount": "5000.00",
                "expected_close_date": "2027-03-15",
            },
            headers=idem_hdrs,
        )
        assert d2.status_code == 201
        d2_replay = await rep_client.post(
            "/api/v1/crm/deals",
            json={
                "title": "Idem Deal",
                "amount": "5000.00",
                "expected_close_date": "2027-03-15",
            },
            headers=idem_hdrs,
        )
        assert d2_replay.status_code == 201
        assert d2_replay.json()["id"] == d2.json()["id"]
        d2_mismatch = await rep_client.post(
            "/api/v1/crm/deals",
            json={"title": "Different Deal", "amount": "5000.00"},
            headers=idem_hdrs,
        )
        assert d2_mismatch.status_code == 422

        deal_id = d2.json()["id"]
        ver = d2.json()["version"]

        # 2. PATCH null clearing & required null rejection
        bad_null = await rep_client.patch(
            f"/api/v1/crm/deals/{deal_id}",
            json={"title": None},
            headers=_csrf(rep_client),
        )
        assert bad_null.status_code == 422

        cleared = await rep_client.patch(
            f"/api/v1/crm/deals/{deal_id}",
            json={"expected_close_date": None},
            headers=_csrf(rep_client),
        )
        assert cleared.status_code == 200
        assert cleared.json()["expected_close_date"] is None
        assert cleared.json()["title"] == "Idem Deal"
        ver = cleared.json()["version"]

        # 3. Cross-pipeline transfer requires pipeline_id + open stage_id + expected_version
        assert (
            await rep_client.patch(
                f"/api/v1/crm/deals/{deal_id}",
                json={"pipeline_id": pipe2["id"], "stage_id": pipe2_open["id"]},
                headers=_csrf(rep_client),
            )
        ).status_code == 400
        assert (
            await rep_client.patch(
                f"/api/v1/crm/deals/{deal_id}",
                json={
                    "pipeline_id": pipe2["id"],
                    "stage_id": pipe2_closed["id"],
                    "expected_version": ver,
                },
                headers=_csrf(rep_client),
            )
        ).status_code == 400
        transferred = await rep_client.patch(
            f"/api/v1/crm/deals/{deal_id}",
            json={
                "pipeline_id": pipe2["id"],
                "stage_id": pipe2_open["id"],
                "expected_version": ver,
            },
            headers=_csrf(rep_client),
        )
        assert transferred.status_code == 200
        assert transferred.json()["pipeline_id"] == pipe2["id"]
        ver = transferred.json()["version"]

        # Transfer back to default pipeline
        back = await rep_client.patch(
            f"/api/v1/crm/deals/{deal_id}",
            json={
                "pipeline_id": default_pipe["id"],
                "stage_id": stage_new["id"],
                "expected_version": ver,
            },
            headers=_csrf(rep_client),
        )
        assert back.status_code == 200
        ver = back.json()["version"]

        # 4. No PATCH or move-stage may enter a closed stage; move-stage is open -> open only
        assert (
            await rep_client.post(
                f"/api/v1/crm/deals/{deal_id}/move-stage",
                json={"target_stage_id": stage_won["id"], "expected_version": ver},
                headers=_csrf(rep_client),
            )
        ).status_code == 400

        moved = await rep_client.post(
            f"/api/v1/crm/deals/{deal_id}/move-stage",
            json={"target_stage_id": stage_prop["id"], "expected_version": ver},
            headers=_csrf(rep_client),
        )
        assert moved.status_code == 200
        ver = moved.json()["version"]

        # 5. Sales Rep closes own deal via /close (reason required); CANNOT reopen (403)
        assert (
            await rep_client.post(
                f"/api/v1/crm/deals/{deal_id}/close",
                json={
                    "target_stage_id": stage_lost["id"],
                    "expected_version": ver,
                    "win_loss_reason": "  ",
                },
                headers=_csrf(rep_client),
            )
        ).status_code == 422

        closed = await rep_client.post(
            f"/api/v1/crm/deals/{deal_id}/close",
            json={
                "target_stage_id": stage_lost["id"],
                "expected_version": ver,
                "win_loss_reason": "Budget frozen until Q3",
            },
            headers=_csrf(rep_client),
        )
        assert closed.status_code == 200
        assert closed.json()["closed_at"] is not None
        assert closed.json()["win_loss_reason"] == "Budget frozen until Q3"
        ver = closed.json()["version"]

        # Closed deal blocks PATCH and move-stage
        assert (
            await rep_client.patch(
                f"/api/v1/crm/deals/{deal_id}",
                json={"title": "Edited While Closed"},
                headers=_csrf(rep_client),
            )
        ).status_code == 409
        assert (
            await rep_client.post(
                f"/api/v1/crm/deals/{deal_id}/move-stage",
                json={"target_stage_id": stage_new["id"], "expected_version": ver},
                headers=_csrf(rep_client),
            )
        ).status_code == 409

        # Rep is forbidden from reopening (needs crm:deals:reopen)
        assert (
            await rep_client.post(
                f"/api/v1/crm/deals/{deal_id}/reopen",
                json={"target_stage_id": stage_prop["id"], "expected_version": ver},
                headers=_csrf(rep_client),
            )
        ).status_code == 403

    # Manager reopens the deal cleanly
    reopened = await client.post(
        f"/api/v1/crm/deals/{deal_id}/reopen",
        json={
            "target_stage_id": stage_prop["id"],
            "expected_version": ver,
            "reason": "Champion secured new budget",
        },
        headers=_csrf(client),
    )
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["closed_at"] is None
    assert reopened.json()["win_loss_reason"] is None
    assert reopened.json()["stage_id"] == stage_prop["id"]

    async with factory() as db:
        reopen_logs = list(
            (
                await db.execute(
                    select(AuditLog).where(
                        AuditLog.resource_id == deal_id,
                        AuditLog.action == "crm.deal.reopened",
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(reopen_logs) == 1


@pytest.mark.asyncio
async def test_kanban_hidden_deals_interleaved_ranking_totals_and_rebalancing(
    crm2b_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Verify Rep Kanban move across hidden deals, visible-only totals, and rebalancing."""
    client, factory = crm2b_client
    await _register_and_login(client, email="kb-mgr@example.com", full_name="Kanban Manager")
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Kanban Org", "slug": "kanban-org"},
        headers=_csrf(client),
    )
    assert org.status_code == 201
    roles = (await client.get("/api/v1/roles")).json()["items"]
    rep_role_id = next(r["id"] for r in roles if r["slug"] == "sales_rep")

    rep_a_mid = await _invite_and_accept_role(
        client, factory, email="kb-repa@example.com", full_name="Rep A", role_id=rep_role_id
    )
    rep_b_mid = await _invite_and_accept_role(
        client, factory, email="kb-repb@example.com", full_name="Rep B", role_id=rep_role_id
    )

    pipes = (await client.get("/api/v1/crm/pipelines")).json()
    pid = pipes[0]["id"]
    stage_new = next(s for s in pipes[0]["stages"] if s["slug"] == "new")["id"]
    stage_qual = next(s for s in pipes[0]["stages"] if s["slug"] == "qualified")["id"]

    # Manager creates ordered stage: RepA_1 (1000), RepB_Hidden (2000), RepA_2 (3000)
    a1 = (
        await client.post(
            "/api/v1/crm/deals",
            json={
                "title": "RepA First",
                "pipeline_id": pid,
                "stage_id": stage_new,
                "owner_membership_id": rep_a_mid,
                "amount": "100.00",
            },
            headers=_csrf(client),
        )
    ).json()
    b_hidden = (
        await client.post(
            "/api/v1/crm/deals",
            json={
                "title": "Top Secret RepB Deal",
                "pipeline_id": pid,
                "stage_id": stage_new,
                "owner_membership_id": rep_b_mid,
                "amount": "999999.00",
            },
            headers=_csrf(client),
        )
    ).json()
    a2 = (
        await client.post(
            "/api/v1/crm/deals",
            json={
                "title": "RepA Second",
                "pipeline_id": pid,
                "stage_id": stage_new,
                "owner_membership_id": rep_a_mid,
                "amount": "200.00",
            },
            headers=_csrf(client),
        )
    ).json()
    # Rep A also has a card in Qualified to move into New between RepA_1 and RepA_2
    a_move = (
        await client.post(
            "/api/v1/crm/deals",
            json={
                "title": "RepA Moving",
                "pipeline_id": pid,
                "stage_id": stage_qual,
                "owner_membership_id": rep_a_mid,
                "amount": "50.00",
            },
            headers=_csrf(client),
        )
    ).json()

    async with AsyncClient(
        transport=client._transport, base_url="http://testserver"
    ) as rep_a_client:
        login = await rep_a_client.post(
            "/api/v1/auth/login",
            json={"email": "kb-repa@example.com", "password": STRONG_PASSWORD},
        )
        assert login.status_code == 200

        # 1. Kanban counts and totals reflect ONLY Rep A's visible deals
        board = (await rep_a_client.get(f"/api/v1/crm/pipelines/{pid}/kanban")).json()
        new_col = next(c for c in board["columns"] if c["stage"]["id"] == stage_new)
        assert new_col["total_count"] == 2
        assert [d["id"] for d in new_col["deals"]] == [a1["id"], a2["id"]]
        assert new_col["totals_by_currency"] == [
            {"currency": "USD", "total_amount": "300.00", "deal_count": 2}
        ]
        assert "Top Secret" not in str(board)
        assert b_hidden["id"] not in str(board)

        # 2. Passing hidden deal ID as after_deal_id returns 404 (never reveals existence)
        probe = await rep_a_client.post(
            f"/api/v1/crm/deals/{a_move['id']}/move-stage",
            json={
                "target_stage_id": stage_new,
                "expected_version": a_move["version"],
                "after_deal_id": b_hidden["id"],
            },
            headers=_csrf(rep_a_client),
        )
        assert probe.status_code == 404

        # 3. Rep A moves card between visible RepA_1 and RepA_2 where RepB_Hidden sits in DB
        moved = await rep_a_client.post(
            f"/api/v1/crm/deals/{a_move['id']}/move-stage",
            json={
                "target_stage_id": stage_new,
                "expected_version": a_move["version"],
                "after_deal_id": a1["id"],
                "before_deal_id": a2["id"],
            },
            headers=_csrf(rep_a_client),
        )
        assert moved.status_code == 200, moved.text
        moved_body = moved.json()
        assert set(moved_body.keys()) >= {"id", "stage_id", "kanban_rank", "version"}
        assert b_hidden["id"] not in moved.text
        assert "Top Secret" not in moved.text
        assert Decimal(moved_body["kanban_rank"]) == Decimal("1500.0000000000")

        # Stale expected_version returns 409
        stale = await rep_a_client.post(
            f"/api/v1/crm/deals/{a_move['id']}/move-stage",
            json={"target_stage_id": stage_qual, "expected_version": a_move["version"]},
            headers=_csrf(rep_a_client),
        )
        assert stale.status_code == 409

        # 4. Force rank gap exhaustion (< 0.0001) between RepA_1 & RepB_Hidden -> rebalances ALL
        async with factory() as db:
            d_row = (
                await db.execute(select(CrmDeal).where(CrmDeal.id == UUID(a_move["id"])))
            ).scalar_one()
            # Move RepB_Hidden artificially very close to RepA_1 to trigger stage rebalance cleanly
            h_row = (
                await db.execute(select(CrmDeal).where(CrmDeal.id == UUID(b_hidden["id"])))
            ).scalar_one()
            h_row.kanban_rank = Decimal("1000.0000500000")
            d_row.kanban_rank = Decimal("2500.0000000000")
            await db.commit()

        rebal_move = await rep_a_client.post(
            f"/api/v1/crm/deals/{a_move['id']}/move-stage",
            json={
                "target_stage_id": stage_new,
                "expected_version": moved_body["version"],
                "after_deal_id": a1["id"],
                "before_deal_id": a2["id"],
            },
            headers=_csrf(rep_a_client),
        )
        assert rebal_move.status_code == 200, rebal_move.text
        # RepA_1 rebalanced to 1000, RepB_Hidden to 2000, midpoint between them is 1500
        assert Decimal(rebal_move.json()["kanban_rank"]) == Decimal("1500.0000000000")

        # 5. Bounded per_stage_limit + Load more via /crm/deals
        bounded = (
            await rep_a_client.get(f"/api/v1/crm/pipelines/{pid}/kanban?per_stage_limit=2")
        ).json()
        b_col = next(c for c in bounded["columns"] if c["stage"]["id"] == stage_new)
        assert len(b_col["deals"]) == 2
        assert b_col["total_count"] == 3
        assert b_col["has_more"] is True
        more = (
            await rep_a_client.get(
                f"/api/v1/crm/deals?pipeline_id={pid}&stage_id={stage_new}"
                "&sort_by=kanban_rank&sort_dir=asc&offset=2&limit=2"
            )
        ).json()
        assert len(more["items"]) == 1
        assert more["items"][0]["id"] == a2["id"]

    # Manager board verifies global rank integrity across both visible & hidden cards
    mgr_board = (await client.get(f"/api/v1/crm/pipelines/{pid}/kanban")).json()
    mgr_col = next(c for c in mgr_board["columns"] if c["stage"]["id"] == stage_new)
    assert mgr_col["total_count"] == 4
    assert [d["id"] for d in mgr_col["deals"]] == [
        a1["id"],
        a_move["id"],
        b_hidden["id"],
        a2["id"],
    ]


@pytest.mark.asyncio
async def test_deal_contact_account_matching_visibility_export_tags_and_owners(
    crm2b_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Enforce contact/account match, record visibility, formula-safe deal export, and deal tags."""
    client, factory = crm2b_client
    await _register_and_login(client, email="exp-mgr@example.com", full_name="Export Manager")
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Export Deal Org", "slug": "export-deal-org"},
        headers=_csrf(client),
    )
    assert org.status_code == 201
    roles = (await client.get("/api/v1/roles")).json()["items"]
    rep_role_id = next(r["id"] for r in roles if r["slug"] == "sales_rep")

    await _invite_and_accept_role(
        client, factory, email="exp-rep@example.com", full_name="Export Rep", role_id=rep_role_id
    )

    # Manager creates hidden account + hidden contact owned by Manager
    mgr_acct_resp = await client.post(
        "/api/v1/crm/accounts",
        json={"name": "Manager Hidden Co"},
        headers=_csrf(client),
    )
    assert mgr_acct_resp.status_code == 201, mgr_acct_resp.text
    mgr_acct = mgr_acct_resp.json()
    mgr_contact_resp = await client.post(
        "/api/v1/crm/contacts",
        json={
            "first_name": "Hidden",
            "last_name": "Exec",
            "email": "hidden-mgr@example.com",
            "account_id": mgr_acct["id"],
        },
        headers=_csrf(client),
    )
    assert mgr_contact_resp.status_code == 201, mgr_contact_resp.text
    mgr_contact = mgr_contact_resp.json()

    async with AsyncClient(
        transport=client._transport, base_url="http://testserver"
    ) as rep_client:
        login = await rep_client.post(
            "/api/v1/auth/login",
            json={"email": "exp-rep@example.com", "password": STRONG_PASSWORD},
        )
        assert login.status_code == 200

        # Rep with crm:deals:read (and crm:leads:read) can query GET /crm/owners
        assert (await rep_client.get("/api/v1/crm/owners")).status_code == 200

        # Rep cannot link hidden account or hidden contact (404)
        assert (
            await rep_client.post(
                "/api/v1/crm/deals",
                json={"title": "Sneaky", "account_id": mgr_acct["id"]},
                headers=_csrf(rep_client),
            )
        ).status_code == 404
        assert (
            await rep_client.post(
                "/api/v1/crm/deals",
                json={"title": "Sneaky 2", "primary_contact_id": mgr_contact["id"]},
                headers=_csrf(rep_client),
            )
        ).status_code == 404

        # Rep creates own two accounts and a contact linked to acct1
        acct1 = (
            await rep_client.post(
                "/api/v1/crm/accounts", json={"name": "Rep Acct One"}, headers=_csrf(rep_client)
            )
        ).json()
        acct2 = (
            await rep_client.post(
                "/api/v1/crm/accounts", json={"name": "Rep Acct Two"}, headers=_csrf(rep_client)
            )
        ).json()
        con1 = (
            await rep_client.post(
                "/api/v1/crm/contacts",
                json={
                    "first_name": "Alice",
                    "last_name": "Buyer",
                    "email": "alice-one@example.com",
                    "account_id": acct1["id"],
                },
                headers=_csrf(rep_client),
            )
        ).json()

        # Linking con1 (linked to acct1) with account_id=None or acct2 fails with 400
        assert (
            await rep_client.post(
                "/api/v1/crm/deals",
                json={"title": "Mismatch None", "primary_contact_id": con1["id"]},
                headers=_csrf(rep_client),
            )
        ).status_code == 400
        assert (
            await rep_client.post(
                "/api/v1/crm/deals",
                json={
                    "title": "Mismatch Wrong Co",
                    "account_id": acct2["id"],
                    "primary_contact_id": con1["id"],
                },
                headers=_csrf(rep_client),
            )
        ).status_code == 400

        # Matching acct1 + con1 succeeds
        good_deal = (
            await rep_client.post(
                "/api/v1/crm/deals",
                json={
                    "title": "=SUM(1,1) Formula Deal",
                    "account_id": acct1["id"],
                    "primary_contact_id": con1["id"],
                    "amount": "2500.00",
                },
                headers=_csrf(rep_client),
            )
        ).json()

        # Rep cannot export deals CSV (403)
        assert (await rep_client.get("/api/v1/crm/deals/export")).status_code == 403

    # Manager creates formula-prefixed deals for remaining prefixes & tags a deal
    tag = (
        await client.post(
            "/api/v1/crm/tags",
            json={"name": "Strategic", "color": "amber"},
            headers=_csrf(client),
        )
    ).json()
    assert (
        await client.post(
            "/api/v1/crm/tags/attach",
            json={"entity_type": "deal", "entity_id": good_deal["id"], "tag_id": tag["id"]},
            headers=_csrf(client),
        )
    ).status_code == 204
    tags = (
        await client.get(f"/api/v1/crm/tags/entity?entity_type=deal&entity_id={good_deal['id']}")
    ).json()
    assert [t["id"] for t in tags] == [tag["id"]]
    assert (
        await client.delete(
            f"/api/v1/crm/tags/attach?entity_type=deal&entity_id={good_deal['id']}&tag_id={tag['id']}",
            headers=_csrf(client),
        )
    ).status_code == 204

    for prefix in ("+cmd", "-sub", "@at"):
        d = await client.post(
            "/api/v1/crm/deals",
            json={"title": f"{prefix} Deal", "amount": "100.00"},
            headers=_csrf(client),
        )
        assert d.status_code == 201

    # Seed leading tab and CR directly on DB rows (since JSON .strip() removes leading whitespace)
    for raw_title in ("\ttab Deal", "\rcr Deal"):
        d = await client.post(
            "/api/v1/crm/deals",
            json={"title": "placeholder", "amount": "100.00"},
            headers=_csrf(client),
        )
        assert d.status_code == 201
        async with factory() as db:
            deal_obj = (
                await db.execute(select(CrmDeal).where(CrmDeal.id == UUID(d.json()["id"])))
            ).scalar_one()
            deal_obj.title = raw_title
            await db.commit()

    exp = await client.get("/api/v1/crm/deals/export")
    assert exp.status_code == 200
    assert "'=SUM(1,1) Formula Deal" in exp.text
    for prefix in ("+cmd", "-sub", "@at", "\ttab", "\rcr"):
        assert f"'{prefix} Deal" in exp.text

    # Rate limit returns 429 on 11th export within window
    for _ in range(9):
        ok = await client.get("/api/v1/crm/deals/export")
        assert ok.status_code == 200
    limited = await client.get("/api/v1/crm/deals/export")
    assert limited.status_code == 429
    assert str(uuid4()) != good_deal["id"]
    _ = OrganizationInvitation, Role


@pytest.mark.asyncio
async def test_lead_conversion_with_optional_deal_and_rollback(
    crm2b_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Verify Section D 2A backward-compat, conversion-with-deal, replay, and RBAC/rollback."""
    client, _ = crm2b_client
    await _register_and_login(client, email="conv-mgr@example.com", full_name="Conv Manager")
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Conv Org", "slug": "conv-org"},
        headers=_csrf(client),
    )
    assert org.status_code == 201

    pipes = (await client.get("/api/v1/crm/pipelines")).json()
    default_pid = pipes[0]["id"]
    won_stage_id = next(s for s in pipes[0]["stages"] if s["slug"] == "won")["id"]

    # 1. Lead A converted WITHOUT create_deal -> preserves 2A shape cleanly
    lead_a = (
        await client.post(
            "/api/v1/crm/leads",
            json={
                "first_name": "Alex",
                "last_name": "Legacy",
                "email": "alex-legacy@example.com",
                "company_name": "Legacy Co",
            },
            headers=_csrf(client),
        )
    ).json()
    conv_a = await client.post(
        f"/api/v1/crm/leads/{lead_a['id']}/convert",
        json={},
        headers={**_csrf(client), "Idempotency-Key": "conv-2a-only"},
    )
    assert conv_a.status_code == 200, conv_a.text
    assert conv_a.json()["created_deal"] is False
    assert conv_a.json()["deal"] is None
    assert conv_a.json()["lead"]["converted_deal_id"] is None

    # 2. Lead B: failed convert with closed stage rolls back lead/account/contact completely
    lead_b = (
        await client.post(
            "/api/v1/crm/leads",
            json={
                "first_name": "Blair",
                "last_name": "Opportunity",
                "email": "blair-opp@example.com",
                "company_name": "Opportunity Labs",
                "estimated_value": "12500.00",
            },
            headers=_csrf(client),
        )
    ).json()
    bad_conv = await client.post(
        f"/api/v1/crm/leads/{lead_b['id']}/convert",
        json={
            "create_deal": True,
            "deal": {"pipeline_id": default_pid, "stage_id": won_stage_id},
        },
        headers={**_csrf(client), "Idempotency-Key": "conv-bad-stage"},
    )
    assert bad_conv.status_code == 400
    # Lead B remains unconverted and Opportunity Labs was rolled back
    assert (await client.get(f"/api/v1/crm/leads/{lead_b['id']}")).json()["status"] == "new"

    # 3. Valid convert with create_deal=True creates deal + sets converted_deal_id + replays cleanly
    idem = {**_csrf(client), "Idempotency-Key": "conv-with-deal-1"}
    good_conv = await client.post(
        f"/api/v1/crm/leads/{lead_b['id']}/convert",
        json={"create_deal": True, "deal": {"title": "Opp Labs Annual Plan"}},
        headers=idem,
    )
    assert good_conv.status_code == 200, good_conv.text
    body = good_conv.json()
    assert body["created_deal"] is True
    assert body["deal"] is not None
    assert body["deal"]["title"] == "Opp Labs Annual Plan"
    assert Decimal(body["deal"]["amount"]) == Decimal("12500.00")
    assert body["lead"]["converted_deal_id"] == body["deal"]["id"]

    replay = await client.post(
        f"/api/v1/crm/leads/{lead_b['id']}/convert",
        json={"create_deal": True, "deal": {"title": "Opp Labs Annual Plan"}},
        headers=idem,
    )
    assert replay.status_code == 200
    assert replay.json()["deal"]["id"] == body["deal"]["id"]


@pytest.mark.asyncio
async def test_account_delete_open_deals_and_contact_company_nondisclosure(
    crm2b_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Verify open deals block account delete and hidden deals block contact move without leaks."""
    client, factory = crm2b_client
    await _register_and_login(client, email="guard-mgr@example.com", full_name="Guard Manager")
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Guard Org", "slug": "guard-org"},
        headers=_csrf(client),
    )
    assert org.status_code == 201
    roles = (await client.get("/api/v1/roles")).json()["items"]
    rep_role_id = next(r["id"] for r in roles if r["slug"] == "sales_rep")
    rep_mid = await _invite_and_accept_role(
        client, factory, email="guard-rep@example.com", full_name="Guard Rep", role_id=rep_role_id
    )

    pipes = (await client.get("/api/v1/crm/pipelines")).json()
    won_stage_id = next(s for s in pipes[0]["stages"] if s["slug"] == "won")["id"]

    # Create accounts owned by Rep while Manager adds a hidden deal linking acct_a & con
    acct_a = (
        await client.post(
            "/api/v1/crm/accounts",
            json={"name": "Shared Acct A", "owner_membership_id": rep_mid},
            headers=_csrf(client),
        )
    ).json()
    acct_b = (
        await client.post(
            "/api/v1/crm/accounts",
            json={"name": "Shared Acct B", "owner_membership_id": rep_mid},
            headers=_csrf(client),
        )
    ).json()
    con = (
        await client.post(
            "/api/v1/crm/contacts",
            json={
                "first_name": "Morgan",
                "last_name": "Contact",
                "email": "morgan-con@example.com",
                "account_id": acct_a["id"],
                "owner_membership_id": rep_mid,
            },
            headers=_csrf(client),
        )
    ).json()
    # Manager (NOT Rep) owns this hidden deal referencing acct_a & con
    hidden_deal = (
        await client.post(
            "/api/v1/crm/deals",
            json={
                "title": "SecretExecutiveBuyout999",
                "account_id": acct_a["id"],
                "primary_contact_id": con["id"],
                "amount": "88888.00",
            },
            headers=_csrf(client),
        )
    ).json()

    # Account delete guard: blocks with both contact + open deal count
    del_both = await client.delete(
        f"/api/v1/crm/accounts/{acct_a['id']}", headers=_csrf(client)
    )
    assert del_both.status_code == 409
    assert "1 active contact(s)" in del_both.json()["error"]["message"]
    assert "1 open deal(s)" in del_both.json()["error"]["message"]

    # Delete contact works? Wait ??? first test Rep trying to change contact's company!
    async with AsyncClient(
        transport=client._transport, base_url="http://testserver"
    ) as rep_client:
        login = await rep_client.post(
            "/api/v1/auth/login",
            json={"email": "guard-rep@example.com", "password": STRONG_PASSWORD},
        )
        assert login.status_code == 200

        blocked_move = await rep_client.patch(
            f"/api/v1/crm/contacts/{con['id']}",
            json={"account_id": acct_b["id"]},
            headers=_csrf(rep_client),
        )
        assert blocked_move.status_code == 409
        err_text = blocked_move.text
        assert "SecretExecutiveBuyout999" not in err_text
        assert hidden_deal["id"] not in err_text
        assert "88888" not in err_text
        assert "1 deal" not in err_text

        blocked_clear = await rep_client.patch(
            f"/api/v1/crm/contacts/{con['id']}",
            json={"account_id": None},
            headers=_csrf(rep_client),
        )
        assert blocked_clear.status_code == 409
        assert hidden_deal["id"] not in blocked_clear.text

    # Remove contact first -> account delete is still blocked by 1 open deal alone
    assert (
        await client.delete(f"/api/v1/crm/contacts/{con['id']}", headers=_csrf(client))
    ).status_code == 204
    del_deal_only = await client.delete(
        f"/api/v1/crm/accounts/{acct_a['id']}", headers=_csrf(client)
    )
    assert del_deal_only.status_code == 409
    assert "1 open deal(s)" in del_deal_only.json()["error"]["message"]
    assert "contact" not in del_deal_only.json()["error"]["message"]

    # Closing the deal allows soft-deleting acct_a
    closed = await client.post(
        f"/api/v1/crm/deals/{hidden_deal['id']}/close",
        json={
            "target_stage_id": won_stage_id,
            "expected_version": hidden_deal["version"],
            "win_loss_reason": "Signed MSA",
        },
        headers=_csrf(client),
    )
    assert closed.status_code == 200
    assert (
        await client.delete(f"/api/v1/crm/accounts/{acct_a['id']}", headers=_csrf(client))
    ).status_code == 204


@pytest.mark.asyncio
async def test_member_deactivation_unassigns_open_deals_and_bulk_reassign(
    crm2b_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Verify suspending a member unassigns open deals only and bulk reassign handles deals."""
    client, factory = crm2b_client
    await _register_and_login(client, email="deact-mgr@example.com", full_name="Deact Manager")
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Deact Org", "slug": "deact-org"},
        headers=_csrf(client),
    )
    assert org.status_code == 201
    roles = (await client.get("/api/v1/roles")).json()["items"]
    rep_role_id = next(r["id"] for r in roles if r["slug"] == "sales_rep")
    rep_mid = await _invite_and_accept_role(
        client, factory, email="deact-rep@example.com", full_name="Deact Rep", role_id=rep_role_id
    )
    mgr_owners = (await client.get("/api/v1/crm/owners")).json()
    mgr_mid = next(o["id"] for o in mgr_owners if o["id"] != rep_mid)

    pipes = (await client.get("/api/v1/crm/pipelines")).json()
    won_stage_id = next(s for s in pipes[0]["stages"] if s["slug"] == "won")["id"]

    open_deal = (
        await client.post(
            "/api/v1/crm/deals",
            json={"title": "Open Rep Deal", "owner_membership_id": rep_mid},
            headers=_csrf(client),
        )
    ).json()
    closed_deal = (
        await client.post(
            "/api/v1/crm/deals",
            json={"title": "Won Rep Deal", "owner_membership_id": rep_mid},
            headers=_csrf(client),
        )
    ).json()
    assert (
        await client.post(
            f"/api/v1/crm/deals/{closed_deal['id']}/close",
            json={
                "target_stage_id": won_stage_id,
                "expected_version": closed_deal["version"],
                "win_loss_reason": "Closed before departure",
            },
            headers=_csrf(client),
        )
    ).status_code == 200

    # Rep is denied bulk reassign on deals
    async with AsyncClient(
        transport=client._transport, base_url="http://testserver"
    ) as rep_client:
        login = await rep_client.post(
            "/api/v1/auth/login",
            json={"email": "deact-rep@example.com", "password": STRONG_PASSWORD},
        )
        assert login.status_code == 200
        assert (
            await rep_client.post(
                "/api/v1/crm/ownership/reassign",
                json={
                    "entity_type": "deal",
                    "entity_ids": [open_deal["id"]],
                    "target_owner_membership_id": mgr_mid,
                },
                headers=_csrf(rep_client),
            )
        ).status_code == 403

    # Suspending Rep unassigns ONLY open_deal; closed_deal stays attributed to rep_mid
    sus = await client.patch(
        f"/api/v1/memberships/{rep_mid}",
        json={"status": "suspended"},
        headers=_csrf(client),
    )
    assert sus.status_code == 200
    assert (
        await client.get(f"/api/v1/crm/deals/{open_deal['id']}")
    ).json()["owner_membership_id"] is None
    assert (
        await client.get(f"/api/v1/crm/deals/{closed_deal['id']}")
    ).json()["owner_membership_id"] == rep_mid

    # Manager bulk reassigns the unassigned deal to self
    reassign = await client.post(
        "/api/v1/crm/ownership/reassign",
        json={
            "entity_type": "deal",
            "entity_ids": [open_deal["id"]],
            "target_owner_membership_id": mgr_mid,
        },
        headers=_csrf(client),
    )
    assert reassign.status_code == 200
    assert reassign.json()["updated_count"] == 1
    assert (
        await client.get(f"/api/v1/crm/deals/{open_deal['id']}")
    ).json()["owner_membership_id"] == mgr_mid


@pytest.mark.asyncio
@pytest.mark.parametrize("stage_check", ["check_stage_reorder", "check_stage_capacity"])
async def test_stage_reorder_positions(crm2b_client, request, stage_check):
    client, factory = crm2b_client
    await _register_and_login(client, email="reorder@example.com", full_name="Stage Admin")
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Reorder Org", "slug": "reorder-org"},
        headers=_csrf(client),
    )
    assert org.status_code == 201, org.text
    await request.getfixturevalue(stage_check)(client, factory, UUID(org.json()["id"]), live=False)


@pytest.mark.parametrize("schema", [DealCreate, DealUpdate, LeadConvertDealInput])
def test_deal_amount_and_title_limits(schema):
    assert schema(title=" Deal ", amount="9999999999999999.99").title == "Deal"
    for amount in ("10000000000000000", "0.001"):
        with pytest.raises(ValidationError):
            schema(title="Deal", amount=amount)
    with pytest.raises(ValidationError):
        schema(title=" ")


def test_pipeline_and_tag_normalized_limits():
    with pytest.raises(ValidationError):
        PipelineCreate(name=" A ")
    with pytest.raises(ValidationError):
        TagCreate(name=" ")
    with pytest.raises(ValidationError):
        TagCreate(name="Tag", color=" a ")


@pytest.mark.asyncio
async def test_record_update_permission_controls_tag_attachment(
    crm2b_client, check_crm_tag_permission
):
    admin, _ = crm2b_client
    await check_crm_tag_permission(admin)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "permission", ["crm:deals:create", "crm:deals:update", "crm:deals:move_stage"]
)
async def test_pipeline_definitions_permission(
    crm2b_client, check_crm_pipeline_permission, permission
):
    admin, _ = crm2b_client
    await check_crm_pipeline_permission(admin, permission)


@pytest.mark.asyncio
async def test_owners_read_all_permission(crm2b_client, check_crm_owner_permission):
    admin, _ = crm2b_client
    await check_crm_owner_permission(admin)
