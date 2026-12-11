"""Comprehensive Sub-Phase 2A unit and API tests (SQLite in-memory)."""

from collections.abc import AsyncIterator
from uuid import UUID

import pytest
import pytest_asyncio
from app.common.models import Base
from app.core.config import get_settings
from app.core.database import get_db_session
from app.main import create_app
from app.modules.audit.models import AuditLog
from app.modules.authentication.rate_limit import reset_local_rate_limits
from app.modules.crm import service as crm_service
from app.modules.crm.service import escape_csv_cell
from app.modules.rbac.models import Role
from app.modules.users.models import OrganizationInvitation
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

STRONG_PASSWORD = "Enterprise#Pass2026!"


@pytest_asyncio.fixture
async def crm_client(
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


@pytest.mark.asyncio
async def test_crm_2a_lead_sources_duplicates_conversion_and_account_delete_guard(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    client, _ = crm_client
    await _register_and_login(client, email="crm-owner@example.com", full_name="CRM Owner")

    org = await client.post(
        "/api/v1/organizations",
        json={"name": "CRM Org", "slug": "crm-org"},
        headers=_csrf(client),
    )
    assert org.status_code == 201

    # Default lead sources seeded automatically on org creation
    sources = await client.get("/api/v1/crm/lead-sources")
    assert sources.status_code == 200
    codes = {s["code"] for s in sources.json()}
    assert codes == {"website", "referral", "outbound", "event"}
    website_id = next(s["id"] for s in sources.json() if s["code"] == "website")

    # Seeded lead sources remain editable and soft-deletable
    patch_src = await client.patch(
        f"/api/v1/crm/lead-sources/{website_id}",
        json={"name": "Company Website"},
        headers=_csrf(client),
    )
    assert patch_src.status_code == 200
    assert patch_src.json()["name"] == "Company Website"

    # Create lead
    lead1 = await client.post(
        "/api/v1/crm/leads",
        json={
            "first_name": "Alice",
            "last_name": "Prospect",
            "email": "alice@prospect.com",
            "phone": "+1-555-0100",
            "company_name": "Prospect Corp",
            "source_id": website_id,
            "estimated_value": "12500.00",
        },
        headers=_csrf(client),
    )
    assert lead1.status_code == 201, lead1.text
    lead1_id = lead1.json()["id"]
    assert lead1.json()["currency"] == "USD"

    # Exact email duplicate -> 409 unless allow_duplicate=true
    dup_blocked = await client.post(
        "/api/v1/crm/leads",
        json={"first_name": "Alice2", "last_name": "Dup", "email": "ALICE@prospect.com"},
        headers=_csrf(client),
    )
    assert dup_blocked.status_code == 409

    dup_allowed = await client.post(
        "/api/v1/crm/leads",
        json={
            "first_name": "Alice2",
            "last_name": "Dup",
            "email": "ALICE@prospect.com",
            "allow_duplicate": True,
        },
        headers=_csrf(client),
    )
    assert dup_allowed.status_code == 201
    assert dup_allowed.json()["email"] == "alice@prospect.com"

    # Phone/company match creates record with non-blocking duplicate_warnings
    phone_dup = await client.post(
        "/api/v1/crm/leads",
        json={
            "first_name": "Bob",
            "last_name": "Colleague",
            "email": "bob@prospect.com",
            "phone": "15550100",
            "company_name": "Prospect Corp",
        },
        headers=_csrf(client),
    )
    assert phone_dup.status_code == 201
    assert len(phone_dup.json()["duplicate_warnings"]) >= 1

    # Convert requires Idempotency-Key (400 if omitted)
    missing_idem = await client.post(
        f"/api/v1/crm/leads/{lead1_id}/convert",
        json={},
        headers=_csrf(client),
    )
    assert missing_idem.status_code == 400

    # Convert with Idempotency-Key succeeds and creates account + contact
    conv = await client.post(
        f"/api/v1/crm/leads/{lead1_id}/convert",
        json={"account_name": "Prospect Corp"},
        headers={**_csrf(client), "Idempotency-Key": "conv-key-1"},
    )
    assert conv.status_code == 200, conv.text
    account_id = conv.json()["account"]["id"]
    contact_id = conv.json()["contact"]["id"]
    assert conv.json()["lead"]["status"] == "converted"
    assert conv.json()["created_account"] is True
    assert conv.json()["created_contact"] is True

    # Replay with same Idempotency-Key + same payload returns 200 stored response
    replay = await client.post(
        f"/api/v1/crm/leads/{lead1_id}/convert",
        json={"account_name": "Prospect Corp"},
        headers={**_csrf(client), "Idempotency-Key": "conv-key-1"},
    )
    assert replay.status_code == 200
    assert replay.json()["account"]["id"] == account_id

    # Replay with different payload -> 422
    mismatch = await client.post(
        f"/api/v1/crm/leads/{lead1_id}/convert",
        json={"account_name": "Other Corp"},
        headers={**_csrf(client), "Idempotency-Key": "conv-key-1"},
    )
    assert mismatch.status_code == 422

    # Different Idempotency-Key on already-converted lead -> 409
    double_conv = await client.post(
        f"/api/v1/crm/leads/{lead1_id}/convert",
        json={"account_name": "Prospect Corp"},
        headers={**_csrf(client), "Idempotency-Key": "conv-key-2"},
    )
    assert double_conv.status_code == 409

    # Converted lead is immutable (409 on PATCH and DELETE)
    assert (
        await client.patch(
            f"/api/v1/crm/leads/{lead1_id}",
            json={"first_name": "Edited"},
            headers=_csrf(client),
        )
    ).status_code == 409
    assert (
        await client.delete(f"/api/v1/crm/leads/{lead1_id}", headers=_csrf(client))
    ).status_code == 409

    # Account soft-delete blocked while active contact exists
    del_acct = await client.delete(
        f"/api/v1/crm/accounts/{account_id}",
        headers=_csrf(client),
    )
    assert del_acct.status_code == 409
    assert "active contact" in del_acct.json()["error"]["message"]

    # Soft-delete contact -> now account soft-delete succeeds
    assert (
        await client.delete(f"/api/v1/crm/contacts/{contact_id}", headers=_csrf(client))
    ).status_code == 204
    assert (
        await client.delete(f"/api/v1/crm/accounts/{account_id}", headers=_csrf(client))
    ).status_code == 204


@pytest.mark.asyncio
async def test_sales_rep_visibility_matrix_claim_export_and_deactivation(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.email import clear_sent_invitation_emails, get_sent_invitation_emails

    client, factory = crm_client
    await _register_and_login(client, email="mgr@example.com", full_name="Sales Manager")
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Visibility Org", "slug": "visibility-org"},
        headers=_csrf(client),
    )
    assert org.status_code == 201
    org_id = UUID(org.json()["id"])

    roles = (await client.get("/api/v1/roles")).json()["items"]
    rep_role_id = next(r["id"] for r in roles if r["slug"] == "sales_rep")

    # Invite Rep A and Rep B
    clear_sent_invitation_emails()
    for rep_email in ("repa@example.com", "repb@example.com"):
        inv = await client.post(
            "/api/v1/invitations",
            json={"email": rep_email, "role_id": rep_role_id},
            headers=_csrf(client),
        )
        assert inv.status_code == 201
    rep_a_token, rep_b_token = [e.invite_token for e in get_sent_invitation_emails()]

    # Create tag and unassigned lead as Manager
    tag = await client.post(
        "/api/v1/crm/tags",
        json={"name": "VIP", "color": "amber"},
        headers=_csrf(client),
    )
    assert tag.status_code == 201
    tag_id = tag.json()["id"]

    unassigned = await client.post(
        "/api/v1/crm/leads",
        json={"first_name": "Open", "last_name": "Inbound", "email": "open@inbound.com"},
        headers=_csrf(client),
    )
    assert unassigned.status_code == 201
    unassigned_id = unassigned.json()["id"]

    # Register & accept Rep A
    client.cookies.clear()
    await _register_and_login(client, email="repa@example.com", full_name="Rep A")
    acc_a = await client.post(
        "/api/v1/invitations/accept", json={"token": rep_a_token}, headers=_csrf(client)
    )
    assert acc_a.status_code == 200
    rep_a_mid = acc_a.json()["membership_id"]

    # Register & accept Rep B
    client.cookies.clear()
    await _register_and_login(client, email="repb@example.com", full_name="Rep B")
    acc_b = await client.post(
        "/api/v1/invitations/accept", json={"token": rep_b_token}, headers=_csrf(client)
    )
    assert acc_b.status_code == 200
    rep_b_mid = acc_b.json()["membership_id"]

    # Rep A creates own lead + formula-prefixed lead for CSV escaping test later
    client.cookies.clear()
    await client.post(
        "/api/v1/auth/login",
        json={"email": "repa@example.com", "password": STRONG_PASSWORD},
    )
    rep_a_lead = await client.post(
        "/api/v1/crm/leads",
        json={
            "first_name": "=SUM(1,1)",
            "last_name": "RepALead",
            "email": "repa-secret@target.com",
            "phone": "+1-999-888-7777",
            "company_name": "Secret RepA Co",
        },
        headers=_csrf(client),
    )
    assert rep_a_lead.status_code == 201
    rep_a_lead_id = rep_a_lead.json()["id"]
    assert rep_a_lead.json()["owner_membership_id"] == rep_a_mid

    # Rep A cannot create a lead assigned to another member without crm:leads:assign (403)
    rep_assign_other = await client.post(
        "/api/v1/crm/leads",
        json={
            "first_name": "Forbidden",
            "last_name": "Assign",
            "owner_membership_id": rep_b_mid,
        },
        headers=_csrf(client),
    )
    assert rep_assign_other.status_code == 403

    # Rep A claims unassigned lead; Rep B cannot claim it afterward (409)
    claim_a = await client.post(f"/api/v1/crm/leads/{unassigned_id}/claim", headers=_csrf(client))
    assert claim_a.status_code == 200
    assert claim_a.json()["owner_membership_id"] == rep_a_mid

    # Manager tags Rep A's lead so we can test tag-path visibility
    client.cookies.clear()
    await client.post(
        "/api/v1/auth/login",
        json={"email": "mgr@example.com", "password": STRONG_PASSWORD},
    )
    assert (
        await client.post(
            "/api/v1/crm/tags/attach",
            json={"entity_type": "lead", "entity_id": rep_a_lead_id, "tag_id": tag_id},
            headers=_csrf(client),
        )
    ).status_code == 204

    # Rep B visibility matrix: cannot reach Rep A's lead on ANY path
    client.cookies.clear()
    await client.post(
        "/api/v1/auth/login",
        json={"email": "repb@example.com", "password": STRONG_PASSWORD},
    )
    assert (
        await client.post(f"/api/v1/crm/leads/{unassigned_id}/claim", headers=_csrf(client))
    ).status_code == 409
    assert (await client.get(f"/api/v1/crm/leads/{rep_a_lead_id}")).status_code == 404
    assert (await client.get("/api/v1/crm/leads")).json()["meta"]["total"] == 0
    assert (await client.get("/api/v1/crm/leads?q=repa-secret@target.com")).json()["meta"][
        "total"
    ] == 0
    assert (
        await client.get(f"/api/v1/crm/tags/entity?entity_type=lead&entity_id={rep_a_lead_id}")
    ).status_code == 404
    assert (
        await client.get(
            "/api/v1/crm/leads/duplicates?email=repa-secret@target.com&phone=19998887777&company_name=Secret%20RepA%20Co"
        )
    ).json() == []
    # Rep B creating a lead with Rep A's email/phone/company gets NO 409 and NO duplicate_warnings
    rep_b_own = await client.post(
        "/api/v1/crm/leads",
        json={
            "first_name": "RepB",
            "last_name": "Own",
            "email": "repa-secret@target.com",
            "phone": "19998887777",
            "company_name": "Secret RepA Co",
        },
        headers=_csrf(client),
    )
    assert rep_b_own.status_code == 201
    assert rep_b_own.json()["duplicate_warnings"] == []
    # Rep B cannot export CSV (403) or bulk reassign ownership (403)
    assert (await client.get("/api/v1/crm/leads/export")).status_code == 403
    assert (
        await client.post(
            "/api/v1/crm/ownership/reassign",
            json={
                "entity_type": "lead",
                "entity_ids": [rep_a_lead_id],
                "target_owner_membership_id": rep_b_mid,
            },
            headers=_csrf(client),
        )
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/crm/ownership/reassign",
            json={
                "entity_type": "account",
                "entity_ids": [rep_a_lead_id],
                "target_owner_membership_id": rep_b_mid,
            },
            headers=_csrf(client),
        )
    ).status_code == 403

    # Manager CSV export escapes formula prefixes and respects row cap
    client.cookies.clear()
    await client.post(
        "/api/v1/auth/login",
        json={"email": "mgr@example.com", "password": STRONG_PASSWORD},
    )
    csv_resp = await client.get("/api/v1/crm/leads/export")
    assert csv_resp.status_code == 200
    assert "'=SUM(1,1)" in csv_resp.text
    assert escape_csv_cell("\tcmd") == "'\tcmd"
    assert escape_csv_cell("\rcmd") == "'\rcmd"

    monkeypatch.setattr(crm_service, "_EXPORT_MAX_ROWS", 1)
    cap_resp = await client.get("/api/v1/crm/leads/export")
    assert cap_resp.status_code == 400

    # Deactivating Rep A unassigns Rep A's open CRM leads and emits audit event
    sus = await client.patch(
        f"/api/v1/memberships/{rep_a_mid}",
        json={"status": "suspended"},
        headers=_csrf(client),
    )
    assert sus.status_code == 200

    unassigned_check = await client.get(f"/api/v1/crm/leads/{rep_a_lead_id}")
    assert unassigned_check.status_code == 200
    assert unassigned_check.json()["owner_membership_id"] is None

    # Bulk reassign Rep A's former leads to Rep B
    reassign = await client.post(
        "/api/v1/crm/ownership/reassign",
        json={
            "entity_type": "lead",
            "entity_ids": [rep_a_lead_id, unassigned_id],
            "target_owner_membership_id": rep_b_mid,
        },
        headers=_csrf(client),
    )
    assert reassign.status_code == 200
    assert reassign.json()["updated_count"] == 2

    async with factory() as db:
        actions = set(
            (await db.execute(select(AuditLog.action).where(AuditLog.tenant_id == org_id)))
            .scalars()
            .all()
        )
        assert "crm.ownership.unassigned_on_member_deactivation" in actions
        assert "crm.ownership.bulk_reassigned" in actions
        assert "crm.lead.exported" in actions
        assert "crm.lead.claimed" in actions

    # Ensure Role and OrganizationInvitation imports are exercised without lint issues
    assert Role is not None and OrganizationInvitation is not None


@pytest.mark.asyncio
async def test_export_leads_csv_rate_limit_returns_429(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GET /api/v1/crm/leads/export returns HTTP 429 after exceeding max attempts."""
    from app.modules.authentication import rate_limit

    def _offline_redis() -> object:
        raise RuntimeError("Redis bypassed for deterministic rate-limit unit test")

    monkeypatch.setattr(rate_limit, "get_redis_client", _offline_redis)
    reset_local_rate_limits()

    client, _ = crm_client
    await _register_and_login(
        client, email="export-rl@example.com", full_name="Export Rate Limit"
    )
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Export RL Org", "slug": "export-rl-org"},
        headers=_csrf(client),
    )
    assert org.status_code == 201

    for _ in range(10):
        ok_resp = await client.get("/api/v1/crm/leads/export")
        assert ok_resp.status_code == 200

    throttled = await client.get("/api/v1/crm/leads/export")
    assert throttled.status_code == 429
    assert throttled.json()["error"]["code"] == "rate_limit_exceeded"


@pytest.mark.asyncio
async def test_export_leads_csv_escapes_all_formula_prefixes(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Real GET /crm/leads/export escapes =, +, -, @, tab, and CR prefixes."""
    import csv
    import io

    from app.modules.crm.models import CrmLead

    client, factory = crm_client
    await _register_and_login(
        client, email="csv-prefixes@example.com", full_name="CSV Escaper"
    )
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "CSV Org", "slug": "csv-prefix-org"},
        headers=_csrf(client),
    )
    assert org.status_code == 201
    org_id = UUID(org.json()["id"])

    # API-created formula payloads (=, +, -, @)
    for first, company in (
        ("=SUM(1,1)", "+44123456"),
        ("-2+3", "@IMPORTXML"),
    ):
        resp = await client.post(
            "/api/v1/crm/leads",
            json={"first_name": first, "last_name": "Prefix", "company_name": company},
            headers=_csrf(client),
        )
        assert resp.status_code == 201

    # Persisted tab and CR-prefixed values (e.g. imported directly into DB)
    async with factory() as db:
        db.add_all(
            [
                CrmLead(
                    tenant_id=org_id,
                    first_name="\tTabInject",
                    last_name="Row",
                    company_name="\rCrInject",
                )
            ]
        )
        await db.commit()

    export_resp = await client.get("/api/v1/crm/leads/export")
    assert export_resp.status_code == 200
    rows = list(csv.reader(io.StringIO(export_resp.text, newline="")))
    cells = {cell for row in rows[1:] for cell in row}

    for expected in (
        "'=SUM(1,1)",
        "'+44123456",
        "'-2+3",
        "'@IMPORTXML",
        "'\tTabInject",
        "'\rCrInject",
    ):
        assert expected in cells


@pytest.mark.asyncio
async def test_patch_clears_optional_fields_preserves_omitted_and_rejects_required_null(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """PATCH on leads, accounts, and contacts uses model_fields_set semantics."""
    client, _ = crm_client
    await _register_and_login(
        client, email="patch-null@example.com", full_name="Patch Null User"
    )
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Patch Org", "slug": "patch-null-org"},
        headers=_csrf(client),
    )
    assert org.status_code == 201
    source_id = (await client.get("/api/v1/crm/lead-sources")).json()[0]["id"]

    # 1. Lead PATCH
    lead = await client.post(
        "/api/v1/crm/leads",
        json={
            "first_name": "Pat",
            "last_name": "Nullable",
            "email": "pat@null.example.com",
            "phone": "+1-555-1111",
            "company_name": "Old Co",
            "job_title": "Director",
            "source_id": source_id,
            "estimated_value": "500.00",
        },
        headers=_csrf(client),
    )
    assert lead.status_code == 201
    lead_id = lead.json()["id"]

    lead_patch = await client.patch(
        f"/api/v1/crm/leads/{lead_id}",
        json={"phone": None, "company_name": None, "email": None, "source_id": None},
        headers=_csrf(client),
    )
    assert lead_patch.status_code == 200
    body = lead_patch.json()
    assert body["phone"] is None
    assert body["company_name"] is None
    assert body["email"] is None
    assert body["source_id"] is None
    # Omitted fields stay unchanged
    assert body["first_name"] == "Pat"
    assert body["job_title"] == "Director"
    assert body["estimated_value"] == "500.00"
    # Required fields reject explicit null
    for bad_field in ("first_name", "last_name", "status", "currency"):
        bad = await client.patch(
            f"/api/v1/crm/leads/{lead_id}",
            json={bad_field: None},
            headers=_csrf(client),
        )
        assert bad.status_code == 422

    # 2. Account PATCH
    acct = await client.post(
        "/api/v1/crm/accounts",
        json={
            "name": "Acme Clear",
            "industry": "Software",
            "website": "https://acme.example.com",
            "phone": "+1-555-2222",
            "annual_revenue": "10000.00",
        },
        headers=_csrf(client),
    )
    assert acct.status_code == 201
    acct_id = acct.json()["id"]

    acct_patch = await client.patch(
        f"/api/v1/crm/accounts/{acct_id}",
        json={"industry": None, "website": None, "annual_revenue": None},
        headers=_csrf(client),
    )
    assert acct_patch.status_code == 200
    acct_body = acct_patch.json()
    assert acct_body["industry"] is None
    assert acct_body["website"] is None
    assert acct_body["annual_revenue"] is None
    assert acct_body["name"] == "Acme Clear"
    assert acct_body["phone"] == "+1-555-2222"
    for bad_field in ("name", "billing_address", "currency", "status"):
        bad = await client.patch(
            f"/api/v1/crm/accounts/{acct_id}",
            json={bad_field: None},
            headers=_csrf(client),
        )
        assert bad.status_code == 422

    # 3. Contact PATCH
    contact = await client.post(
        "/api/v1/crm/contacts",
        json={
            "first_name": "Con",
            "last_name": "Tact",
            "email": "con@tact.example.com",
            "phone": "+1-555-3333",
            "job_title": "VP",
            "account_id": acct_id,
        },
        headers=_csrf(client),
    )
    assert contact.status_code == 201
    contact_id = contact.json()["id"]

    contact_patch = await client.patch(
        f"/api/v1/crm/contacts/{contact_id}",
        json={"email": None, "phone": None, "account_id": None},
        headers=_csrf(client),
    )
    assert contact_patch.status_code == 200
    c_body = contact_patch.json()
    assert c_body["email"] is None
    assert c_body["phone"] is None
    assert c_body["account_id"] is None
    assert c_body["first_name"] == "Con"
    assert c_body["job_title"] == "VP"
    for bad_field in ("first_name", "last_name", "is_primary"):
        bad = await client.patch(
            f"/api/v1/crm/contacts/{contact_id}",
            json={bad_field: None},
            headers=_csrf(client),
        )
        assert bad.status_code == 422


@pytest.mark.asyncio
async def test_leads_unassigned_filter_and_export_conflict_guard(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """unassigned=true filters owner_membership_id IS NULL and rejects owner_membership_id."""
    client, _ = crm_client
    await _register_and_login(
        client, email="unassigned-mgr@example.com", full_name="Unassigned Mgr"
    )
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Unassigned Org", "slug": "unassigned-org"},
        headers=_csrf(client),
    )
    assert org.status_code == 201
    me = await client.get("/api/v1/auth/me")
    mgr_mid = me.json()["active_organization"]["membership_id"]

    lead_open = await client.post(
        "/api/v1/crm/leads",
        json={"first_name": "Open", "last_name": "Pool", "email": "pool@example.com"},
        headers=_csrf(client),
    )
    assert lead_open.status_code == 201
    lead_owned = await client.post(
        "/api/v1/crm/leads",
        json={
            "first_name": "Owned",
            "last_name": "Mgr",
            "email": "owned@example.com",
            "owner_membership_id": mgr_mid,
        },
        headers=_csrf(client),
    )
    assert lead_owned.status_code == 201

    only_unassigned = await client.get("/api/v1/crm/leads?unassigned=true")
    assert only_unassigned.status_code == 200
    assert only_unassigned.json()["meta"]["total"] == 1
    assert only_unassigned.json()["items"][0]["id"] == lead_open.json()["id"]

    export_unassigned = await client.get("/api/v1/crm/leads/export?unassigned=true")
    assert export_unassigned.status_code == 200
    assert "pool@example.com" in export_unassigned.text
    assert "owned@example.com" not in export_unassigned.text

    conflict_list = await client.get(
        f"/api/v1/crm/leads?unassigned=true&owner_membership_id={mgr_mid}"
    )
    assert conflict_list.status_code == 400

    conflict_export = await client.get(
        f"/api/v1/crm/leads/export?unassigned=true&owner_membership_id={mgr_mid}"
    )
    assert conflict_export.status_code == 400


@pytest.mark.asyncio
async def test_detach_tag_checks_visibility_update_permission_and_audits(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """DELETE /crm/tags/attach checks update permission, entity visibility, and writes audit."""
    from app.core.email import clear_sent_invitation_emails, get_sent_invitation_emails

    client, factory = crm_client
    await _register_and_login(
        client, email="tag-admin@example.com", full_name="Tag Admin"
    )
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Tag Detach Org", "slug": "tag-detach-org"},
        headers=_csrf(client),
    )
    assert org.status_code == 201
    org_id = UUID(org.json()["id"])

    roles = (await client.get("/api/v1/roles")).json()["items"]
    rep_role_id = next(r["id"] for r in roles if r["slug"] == "sales_rep")
    ro_role_id = next(r["id"] for r in roles if r["slug"] == "read_only")

    clear_sent_invitation_emails()
    await client.post(
        "/api/v1/invitations",
        json={"email": "rep-detach@example.com", "role_id": rep_role_id},
        headers=_csrf(client),
    )
    await client.post(
        "/api/v1/invitations",
        json={"email": "ro-detach@example.com", "role_id": ro_role_id},
        headers=_csrf(client),
    )
    rep_tok, ro_tok = [e.invite_token for e in get_sent_invitation_emails()]

    tag_id = (
        await client.post(
            "/api/v1/crm/tags",
            json={"name": "Hot", "color": "rose"},
            headers=_csrf(client),
        )
    ).json()["id"]
    admin_lead_id = (
        await client.post(
            "/api/v1/crm/leads",
            json={"first_name": "Admin", "last_name": "Lead"},
            headers=_csrf(client),
        )
    ).json()["id"]
    # Need manager's membership id to attach tag on an owned lead invisible to rep
    admin_mid = (await client.get("/api/v1/auth/me")).json()["active_organization"][
        "membership_id"
    ]
    owned_lead_id = (
        await client.post(
            "/api/v1/crm/leads",
            json={
                "first_name": "Secret",
                "last_name": "Lead",
                "owner_membership_id": admin_mid,
            },
            headers=_csrf(client),
        )
    ).json()["id"]

    assert (
        await client.post(
            "/api/v1/crm/tags/attach",
            json={"entity_type": "lead", "entity_id": owned_lead_id, "tag_id": tag_id},
            headers=_csrf(client),
        )
    ).status_code == 204
    assert (
        await client.post(
            "/api/v1/crm/tags/attach",
            json={"entity_type": "lead", "entity_id": admin_lead_id, "tag_id": tag_id},
            headers=_csrf(client),
        )
    ).status_code == 204

    # Read-Only user lacks crm:leads:update -> 403 Forbidden
    client.cookies.clear()
    await _register_and_login(client, email="ro-detach@example.com", full_name="Read Only")
    assert (
        await client.post(
            "/api/v1/invitations/accept", json={"token": ro_tok}, headers=_csrf(client)
        )
    ).status_code == 200
    assert (
        await client.post(
            "/api/v1/auth/switch-organization",
            json={"organization_id": str(org_id)},
            headers=_csrf(client),
        )
    ).status_code == 200
    ro_del = await client.delete(
        f"/api/v1/crm/tags/attach?entity_type=lead&entity_id={owned_lead_id}&tag_id={tag_id}",
        headers=_csrf(client),
    )
    assert ro_del.status_code == 403
    assert "crm:leads:update" in ro_del.json()["error"]["message"]

    # Sales Rep has crm:leads:update, cannot see Admin's owned lead -> 404
    client.cookies.clear()
    await _register_and_login(client, email="rep-detach@example.com", full_name="Sales Rep")
    assert (
        await client.post(
            "/api/v1/invitations/accept", json={"token": rep_tok}, headers=_csrf(client)
        )
    ).status_code == 200
    assert (
        await client.post(
            "/api/v1/auth/switch-organization",
            json={"organization_id": str(org_id)},
            headers=_csrf(client),
        )
    ).status_code == 200
    assert (
        await client.delete(
            f"/api/v1/crm/tags/attach?entity_type=lead&entity_id={owned_lead_id}&tag_id={tag_id}",
            headers=_csrf(client),
        )
    ).status_code == 404

    # Sales Rep CAN detach from visible unassigned lead -> 204 + audit event
    assert (
        await client.delete(
            f"/api/v1/crm/tags/attach?entity_type=lead&entity_id={admin_lead_id}&tag_id={tag_id}",
            headers=_csrf(client),
        )
    ).status_code == 204

    # Second detach returns 404
    assert (
        await client.delete(
            f"/api/v1/crm/tags/attach?entity_type=lead&entity_id={admin_lead_id}&tag_id={tag_id}",
            headers=_csrf(client),
        )
    ).status_code == 404

    tags_left = await client.get(
        f"/api/v1/crm/tags/entity?entity_type=lead&entity_id={admin_lead_id}"
    )
    assert tags_left.status_code == 200
    assert tags_left.json() == []

    async with factory() as db:
        actions = set(
            (await db.execute(select(AuditLog.action).where(AuditLog.tenant_id == org_id)))
            .scalars()
            .all()
        )
        assert "crm.tag.detached" in actions


@pytest.mark.asyncio
async def test_lead_sources_and_tags_permissions_and_entity_visibility(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """GET /lead-sources, /tags, /tags/entity accept matching CRM permissions & keep visibility."""
    from app.core.email import clear_sent_invitation_emails, get_sent_invitation_emails

    client, _ = crm_client
    await _register_and_login(
        client, email="perm-admin@example.com", full_name="Perm Admin"
    )
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Perm Matrix Org", "slug": "perm-matrix-org"},
        headers=_csrf(client),
    )
    assert org.status_code == 201
    org_id = org.json()["id"]

    # Admin creates baseline tag, invisible lead, account, and contact
    tag_id = (
        await client.post(
            "/api/v1/crm/tags",
            json={"name": "SharedTag", "color": "blue"},
            headers=_csrf(client),
        )
    ).json()["id"]
    admin_acct_id = (
        await client.post(
            "/api/v1/crm/accounts",
            json={"name": "Admin Acct"},
            headers=_csrf(client),
        )
    ).json()["id"]
    admin_con_id = (
        await client.post(
            "/api/v1/crm/contacts",
            json={"first_name": "Admin", "last_name": "Contact", "account_id": admin_acct_id},
            headers=_csrf(client),
        )
    ).json()["id"]
    admin_lead_id = (
        await client.post(
            "/api/v1/crm/leads",
            json={"first_name": "Admin", "last_name": "Lead"},
            headers=_csrf(client),
        )
    ).json()["id"]

    role_specs = [
        ("src-only@example.com", "src_mgr", ["crm:lead_sources:manage"]),
        ("acct-only@example.com", "acct_reader", ["crm:accounts:read", "crm:accounts:create"]),
        ("con-only@example.com", "con_reader", ["crm:contacts:read", "crm:contacts:create"]),
        ("tag-only@example.com", "tag_mgr", ["crm:tags:manage"]),
        ("none-crm@example.com", "no_crm", ["rbac:role:read"]),
    ]

    role_ids: dict[str, str] = {}
    clear_sent_invitation_emails()
    for user_email, slug, perms in role_specs:
        r = await client.post(
            "/api/v1/roles",
            json={"name": slug, "slug": slug, "permission_codes": perms},
            headers=_csrf(client),
        )
        assert r.status_code == 201, r.text
        role_ids[slug] = r.json()["id"]
        inv = await client.post(
            "/api/v1/invitations",
            json={"email": user_email, "role_id": role_ids[slug]},
            headers=_csrf(client),
        )
        assert inv.status_code == 201

    tokens = [e.invite_token for e in get_sent_invitation_emails()]

    async def _login_as(idx: int) -> str:
        user_email = role_specs[idx][0]
        client.cookies.clear()
        await _register_and_login(client, email=user_email, full_name=user_email)
        acc = await client.post(
            "/api/v1/invitations/accept", json={"token": tokens[idx]}, headers=_csrf(client)
        )
        assert acc.status_code == 200
        assert (
            await client.post(
                "/api/v1/auth/switch-organization",
                json={"organization_id": org_id},
                headers=_csrf(client),
            )
        ).status_code == 200
        return str(acc.json()["membership_id"])

    # 1. crm:lead_sources:manage only -> 200 on lead-sources, 403 on tags
    await _login_as(0)
    assert (await client.get("/api/v1/crm/lead-sources")).status_code == 200
    assert (await client.get("/api/v1/crm/tags")).status_code == 403

    # 2. crm:accounts:read only -> 200 on tags + own account tags, 404 invisible acct, 403 lead tags
    await _login_as(1)
    assert (await client.get("/api/v1/crm/lead-sources")).status_code == 403
    assert (await client.get("/api/v1/crm/tags")).status_code == 200
    own_acct = await client.post(
        "/api/v1/crm/accounts", json={"name": "Own Acct"}, headers=_csrf(client)
    )
    assert own_acct.status_code == 201
    own_acct_id = own_acct.json()["id"]
    assert (
        await client.get(
            f"/api/v1/crm/tags/entity?entity_type=account&entity_id={own_acct_id}"
        )
    ).status_code == 200
    assert (
        await client.get(
            f"/api/v1/crm/tags/entity?entity_type=account&entity_id={admin_acct_id}"
        )
    ).status_code == 404
    assert (
        await client.get(
            f"/api/v1/crm/tags/entity?entity_type=lead&entity_id={admin_lead_id}"
        )
    ).status_code == 403

    # 3. crm:contacts:read only -> 200 on tags + own contact tags, 404 invisible contact
    await _login_as(2)
    assert (await client.get("/api/v1/crm/lead-sources")).status_code == 403
    assert (await client.get("/api/v1/crm/tags")).status_code == 200
    own_con = await client.post(
        "/api/v1/crm/contacts",
        json={"first_name": "Own", "last_name": "Con"},
        headers=_csrf(client),
    )
    assert own_con.status_code == 201
    own_con_id = own_con.json()["id"]
    assert (
        await client.get(
            f"/api/v1/crm/tags/entity?entity_type=contact&entity_id={own_con_id}"
        )
    ).status_code == 200
    assert (
        await client.get(
            f"/api/v1/crm/tags/entity?entity_type=contact&entity_id={admin_con_id}"
        )
    ).status_code == 404

    # 4. crm:tags:manage only -> 200 on tags and can inspect lead/account/contact tags
    await _login_as(3)
    assert (await client.get("/api/v1/crm/tags")).status_code == 200
    assert (await client.get("/api/v1/crm/lead-sources")).status_code == 403
    assert (
        await client.get(
            f"/api/v1/crm/tags/entity?entity_type=lead&entity_id={admin_lead_id}"
        )
    ).status_code == 404  # No read_all and admin_lead is owned by admin -> visibility enforced!

    # 5. No CRM permissions -> 403 on all three
    await _login_as(4)
    assert (await client.get("/api/v1/crm/lead-sources")).status_code == 403
    assert (await client.get("/api/v1/crm/tags")).status_code == 403
    assert (
        await client.get(
            f"/api/v1/crm/tags/entity?entity_type=account&entity_id={admin_acct_id}"
        )
    ).status_code == 403
    assert tag_id is not None


@pytest.mark.asyncio
async def test_get_crm_owners_returns_only_active_id_and_display_name(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """GET /crm/owners exposes only {id, display_name} of active tenant members without PII."""
    from app.core.email import clear_sent_invitation_emails, get_sent_invitation_emails

    client, _ = crm_client
    await _register_and_login(
        client, email="owner-adm@example.com", full_name="Owner Admin"
    )
    org_a = await client.post(
        "/api/v1/organizations",
        json={"name": "Owners Org A", "slug": "owners-org-a"},
        headers=_csrf(client),
    )
    assert org_a.status_code == 201
    org_a_id = org_a.json()["id"]

    # Custom roles: crm:leads:read only, crm:leads:assign only, and unrelated crm:contacts:read only
    role_read = (
        await client.post(
            "/api/v1/roles",
            json={
                "name": "LeadReader",
                "slug": "lead_reader",
                "permission_codes": ["crm:leads:read"],
            },
            headers=_csrf(client),
        )
    ).json()["id"]
    role_assign = (
        await client.post(
            "/api/v1/roles",
            json={
                "name": "LeadAssigner",
                "slug": "lead_assigner",
                "permission_codes": ["crm:leads:assign"],
            },
            headers=_csrf(client),
        )
    ).json()["id"]
    role_contacts = (
        await client.post(
            "/api/v1/roles",
            json={
                "name": "ContactsOnly",
                "slug": "contacts_only",
                "permission_codes": ["crm:contacts:read"],
            },
            headers=_csrf(client),
        )
    ).json()["id"]

    clear_sent_invitation_emails()
    for inv_email, rid in (
        ("read-user@example.com", role_read),
        ("assign-user@example.com", role_assign),
        ("suspended-user@example.com", role_contacts),
    ):
        assert (
            await client.post(
                "/api/v1/invitations",
                json={"email": inv_email, "role_id": rid},
                headers=_csrf(client),
            )
        ).status_code == 201
    tok_read, tok_assign, tok_susp = [
        e.invite_token for e in get_sent_invitation_emails()
    ]

    # Separate org with an outside member that must never leak into Org A
    await client.post(
        "/api/v1/organizations",
        json={"name": "Owners Org B", "slug": "owners-org-b"},
        headers=_csrf(client),
    )

    mids: dict[str, str] = {}
    for email, name, tok in (
        ("read-user@example.com", "Reader Member", tok_read),
        ("assign-user@example.com", "Assigner Member", tok_assign),
        ("suspended-user@example.com", "Suspended Member", tok_susp),
    ):
        client.cookies.clear()
        await _register_and_login(client, email=email, full_name=name)
        acc = await client.post(
            "/api/v1/invitations/accept", json={"token": tok}, headers=_csrf(client)
        )
        assert acc.status_code == 200
        mids[email] = acc.json()["membership_id"]

    # Admin suspends suspended-user in Org A
    client.cookies.clear()
    await client.post(
        "/api/v1/auth/login",
        json={"email": "owner-adm@example.com", "password": STRONG_PASSWORD},
    )
    assert (
        await client.post(
            "/api/v1/auth/switch-organization",
            json={"organization_id": org_a_id},
            headers=_csrf(client),
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/memberships/{mids['suspended-user@example.com']}",
            json={"status": "suspended"},
            headers=_csrf(client),
        )
    ).status_code == 200

    # Unrelated permission (crm:contacts:read) -> 403
    client.cookies.clear()
    await _register_and_login(
        client, email="outsider@example.com", full_name="Outsider"
    )
    # Use crm_client org? Wait: admin invites outsider with role_contacts for clean 403 test
    client.cookies.clear()
    await client.post(
        "/api/v1/auth/login",
        json={"email": "owner-adm@example.com", "password": STRONG_PASSWORD},
    )
    clear_sent_invitation_emails()
    assert (
        await client.post(
            "/api/v1/invitations",
            json={"email": "outsider@example.com", "role_id": role_contacts},
            headers=_csrf(client),
        )
    ).status_code == 201
    tok_out = get_sent_invitation_emails()[0].invite_token
    client.cookies.clear()
    await client.post(
        "/api/v1/auth/login",
        json={"email": "outsider@example.com", "password": STRONG_PASSWORD},
    )
    assert (
        await client.post(
            "/api/v1/invitations/accept", json={"token": tok_out}, headers=_csrf(client)
        )
    ).status_code == 200
    assert (
        await client.post(
            "/api/v1/auth/switch-organization",
            json={"organization_id": org_a_id},
            headers=_csrf(client),
        )
    ).status_code == 200
    assert (await client.get("/api/v1/crm/owners")).status_code == 403

    # crm:leads:read only -> 200 with strict {id, display_name} and no emails/PII/suspended members
    for login_email in ("read-user@example.com", "assign-user@example.com"):
        client.cookies.clear()
        await client.post(
            "/api/v1/auth/login",
            json={"email": login_email, "password": STRONG_PASSWORD},
        )
        assert (
            await client.post(
                "/api/v1/auth/switch-organization",
                json={"organization_id": org_a_id},
                headers=_csrf(client),
            )
        ).status_code == 200
        resp = await client.get("/api/v1/crm/owners")
        assert resp.status_code == 200
        items = resp.json()
        assert len(items) == 4  # Owner Admin + Reader + Assigner + Outsider (suspended excluded)
        for item in items:
            assert set(item.keys()) == {"id", "display_name"}
        names = {item["display_name"] for item in items}
        assert "Suspended Member" not in names
        assert "Reader Member" in names
        assert "Assigner Member" in names
        assert "@" not in resp.text
        assert "owner-adm@example.com" not in resp.text
