"""API and RBAC tests for Sub-Phase 2E Sales catalog, price books, entries, and pricing resolve."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from app.modules.audit.models import AuditLog
from app.modules.authentication.rate_limit import reset_local_rate_limits
from app.modules.rbac.models import Role
from app.modules.users.models import OrganizationInvitation
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from test_crm_2a import _csrf, _register_and_login
from test_crm_2a import crm_client as crm_client


async def _invite_and_join_role(
    admin_client: AsyncClient,
    member_client: AsyncClient,
    factory: async_sessionmaker[AsyncSession],
    *,
    org_id: str,
    email: str,
    full_name: str,
    role_slug: str,
) -> dict[str, str]:
    from app.core.email import clear_sent_invitation_emails, get_sent_invitation_emails

    async with factory() as db:
        role_id = (
            await db.execute(
                select(Role.id).where(Role.tenant_id == UUID(org_id), Role.slug == role_slug)
            )
        ).scalar_one()

    clear_sent_invitation_emails()
    invite = await admin_client.post(
        "/api/v1/invitations",
        json={"email": email, "role_id": str(role_id)},
        headers=_csrf(admin_client),
    )
    assert invite.status_code == 201, invite.text
    token = get_sent_invitation_emails()[0].invite_token

    await _register_and_login(member_client, email=email, full_name=full_name)
    accepted = await member_client.post(
        "/api/v1/invitations/accept",
        json={"token": token},
        headers=_csrf(member_client),
    )
    assert accepted.status_code == 200, accepted.text
    switched = await member_client.post(
        "/api/v1/auth/switch-organization",
        json={"organization_id": org_id},
        headers=_csrf(member_client),
    )
    assert switched.status_code == 200, switched.text

    async with factory() as db:
        inv_row = (
            await db.execute(
                select(OrganizationInvitation).where(OrganizationInvitation.email == email)
            )
        ).scalar_one()
        assert inv_row.accepted_at is not None

    return {"membership_id": str(accepted.json()["membership_id"])}


@pytest.mark.asyncio
async def test_products_crud_search_idempotency_patch_delete_and_audit(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Exercise full product lifecycle, ESCAPE search, model_fields_set PATCH, and audit hygiene."""
    client, factory = crm_client
    await _register_and_login(client, email="cat-admin@example.com", full_name="Catalog Admin")
    org = await client.post(
        "/api/v1/organizations",
        json={"name": "Catalog Org", "slug": "catalog-org"},
        headers=_csrf(client),
    )
    assert org.status_code == 201

    idem_key = str(uuid4())
    secret_desc = "INTERNAL_PROPRIETARY_COST_NOTE_DO_NOT_AUDIT"
    created = await client.post(
        "/api/v1/sales/products",
        json={
            "sku": "100%_PRO_SKU",
            "name": "Enterprise License",
            "description": secret_desc,
            "product_type": "service",
            "unit_of_measure": "seat",
            "default_unit_price": "199.9500",
            "currency": "usd",
        },
        headers={**_csrf(client), "Idempotency-Key": idem_key},
    )
    assert created.status_code == 201, created.text
    prod_id = created.json()["id"]
    assert created.json()["currency"] == "USD"

    # Idempotency replay returns identical product payload
    replay = await client.post(
        "/api/v1/sales/products",
        json={
            "sku": "100%_PRO_SKU",
            "name": "Enterprise License",
            "description": secret_desc,
            "product_type": "service",
            "unit_of_measure": "seat",
            "default_unit_price": "199.9500",
            "currency": "usd",
        },
        headers={**_csrf(client), "Idempotency-Key": idem_key},
    )
    assert replay.status_code == 201
    assert replay.json()["id"] == prod_id

    # Duplicate SKU (case-insensitive) -> 409
    dup = await client.post(
        "/api/v1/sales/products",
        json={"sku": "100%_pro_sku", "name": "Dup", "currency": "USD"},
        headers=_csrf(client),
    )
    assert dup.status_code == 409

    # LIKE wildcard escaping: querying `%_` matches literal `%_` in SKU
    other = await client.post(
        "/api/v1/sales/products",
        json={"sku": "PLAIN-SKU", "name": "Plain", "currency": "USD"},
        headers=_csrf(client),
    )
    assert other.status_code == 201

    filtered = await client.get("/api/v1/sales/products", params={"q": "100%_"})
    assert filtered.status_code == 200
    assert [row["id"] for row in filtered.json()["items"]] == [prod_id]
    assert filtered.json()["meta"]["total"] == 1

    # PATCH: clear nullable description, reject null on required name
    bad_null = await client.patch(
        f"/api/v1/sales/products/{prod_id}",
        json={"name": None},
        headers=_csrf(client),
    )
    assert bad_null.status_code == 422

    patched = await client.patch(
        f"/api/v1/sales/products/{prod_id}",
        json={"description": None, "default_unit_price": "225.0000"},
        headers=_csrf(client),
    )
    assert patched.status_code == 200
    assert patched.json()["description"] is None
    assert patched.json()["name"] == "Enterprise License"
    assert patched.json()["default_unit_price"] == "225.0000"

    # Link in a price book entry -> DELETE product blocked with 409 until entry removed
    book = await client.post(
        "/api/v1/sales/price-books",
        json={"name": "USD Standard", "code": "usd_std", "currency": "USD", "is_default": True},
        headers=_csrf(client),
    )
    assert book.status_code == 201
    book_id = book.json()["id"]
    entry = await client.post(
        f"/api/v1/sales/price-books/{book_id}/entries",
        json={"product_id": prod_id, "min_quantity": "1", "unit_price": "180.0000"},
        headers=_csrf(client),
    )
    assert entry.status_code == 201
    entry_id = entry.json()["id"]

    blocked_delete = await client.delete(
        f"/api/v1/sales/products/{prod_id}",
        headers=_csrf(client),
    )
    assert blocked_delete.status_code == 409

    removed_entry = await client.delete(
        f"/api/v1/sales/price-books/{book_id}/entries/{entry_id}",
        headers=_csrf(client),
    )
    assert removed_entry.status_code == 204

    deleted_prod = await client.delete(
        f"/api/v1/sales/products/{prod_id}",
        headers=_csrf(client),
    )
    assert deleted_prod.status_code == 204
    assert (await client.get(f"/api/v1/sales/products/{prod_id}")).status_code == 404

    # Audit log redaction: raw description must never appear in metadata
    async with factory() as db:
        logs = (
            await db.execute(select(AuditLog).where(AuditLog.resource_type == "sales_product"))
        ).scalars().all()
        assert len(logs) == 4
        for log in logs:
            assert secret_desc not in str(log.metadata_json)


@pytest.mark.asyncio
async def test_price_books_customer_visibility_multi_currency_and_version_locks(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Verify price book invariants, customer account visibility 404, and Rep/Admin RBAC."""
    admin_client, factory = crm_client
    await _register_and_login(
        admin_client, email="pb-admin@example.com", full_name="PB Admin"
    )
    org = await admin_client.post(
        "/api/v1/organizations",
        json={"name": "Pricing Suite", "slug": "pricing-suite"},
        headers=_csrf(admin_client),
    )
    assert org.status_code == 201
    org_id = org.json()["id"]

    async with AsyncClient(
        transport=admin_client._transport, base_url="http://testserver"
    ) as rep_client:
        reset_local_rate_limits()
        await _invite_and_join_role(
            admin_client,
            rep_client,
            factory,
            org_id=org_id,
            email="pb-rep@example.com",
            full_name="PB Rep",
            role_slug="sales_rep",
        )

        # Admin account (invisible to Sales Rep) & Rep account (visible to Sales Rep)
        admin_acc = await admin_client.post(
            "/api/v1/crm/accounts",
            json={"name": "VIP Admin Account"},
            headers=_csrf(admin_client),
        )
        assert admin_acc.status_code == 201
        admin_acc_id = admin_acc.json()["id"]

        rep_acc = await rep_client.post(
            "/api/v1/crm/accounts",
            json={"name": "Rep Account"},
            headers=_csrf(rep_client),
        )
        assert rep_acc.status_code == 201
        rep_acc_id = rep_acc.json()["id"]

        # Create USD product
        prod = await admin_client.post(
            "/api/v1/sales/products",
            json={"sku": "CLOUD-10", "name": "Cloud Pack", "currency": "USD"},
            headers=_csrf(admin_client),
        )
        assert prod.status_code == 201
        prod_id = prod.json()["id"]

        today = datetime.now(UTC).date()
        # Default book with validity dates -> 422
        bad_default = await admin_client.post(
            "/api/v1/sales/price-books",
            json={
                "name": "Bad Default",
                "code": "bad_def",
                "currency": "USD",
                "is_default": True,
                "valid_from": str(today),
            },
            headers=_csrf(admin_client),
        )
        assert bad_default.status_code == 422

        # EUR book pricing a USD catalog product (Amendment G)
        eur_book = await admin_client.post(
            "/api/v1/sales/price-books",
            json={
                "name": "Default EUR",
                "code": "def_eur",
                "currency": "EUR",
                "is_default": True,
            },
            headers=_csrf(admin_client),
        )
        assert eur_book.status_code == 201
        eur_book_id = eur_book.json()["id"]

        # Deleting default book blocked with 409
        del_default = await admin_client.delete(
            f"/api/v1/sales/price-books/{eur_book_id}",
            headers=_csrf(admin_client),
        )
        assert del_default.status_code == 409

        eur_entry = await admin_client.post(
            f"/api/v1/sales/price-books/{eur_book_id}/entries",
            json={
                "product_id": prod_id,
                "min_quantity": "1",
                "unit_price": "92.5000",
                "max_discount_pct": "10.00",
            },
            headers=_csrf(admin_client),
        )
        assert eur_entry.status_code == 201

        # Customer books: one for admin_acc, one for rep_acc
        admin_cust_book = await admin_client.post(
            "/api/v1/sales/price-books",
            json={
                "name": "VIP Account USD",
                "code": "vip_usd",
                "account_id": admin_acc_id,
                "currency": "USD",
                "valid_from": str(today - timedelta(days=1)),
                "valid_to": str(today + timedelta(days=30)),
            },
            headers=_csrf(admin_client),
        )
        assert admin_cust_book.status_code == 201
        admin_book_id = admin_cust_book.json()["id"]

        # Second active book for same account+currency -> 409
        dup_cust_book = await admin_client.post(
            "/api/v1/sales/price-books",
            json={
                "name": "VIP Account USD 2",
                "code": "vip_usd_2",
                "account_id": admin_acc_id,
                "currency": "USD",
            },
            headers=_csrf(admin_client),
        )
        assert dup_cust_book.status_code == 409

        rep_cust_book = await admin_client.post(
            "/api/v1/sales/price-books",
            json={
                "name": "Rep Account USD",
                "code": "rep_usd",
                "account_id": rep_acc_id,
                "currency": "USD",
            },
            headers=_csrf(admin_client),
        )
        assert rep_cust_book.status_code == 201
        rep_book_id = rep_cust_book.json()["id"]

        # Stale expected_version -> 409; valid update bumps version
        stale_patch = await admin_client.patch(
            f"/api/v1/sales/price-books/{rep_book_id}",
            json={"expected_version": 99, "name": "Stale"},
            headers=_csrf(admin_client),
        )
        assert stale_patch.status_code == 409

        updated_book = await admin_client.patch(
            f"/api/v1/sales/price-books/{rep_book_id}",
            json={"expected_version": 1, "name": "Rep Preferred USD"},
            headers=_csrf(admin_client),
        )
        assert updated_book.status_code == 200
        assert updated_book.json()["version"] == 2

        # Sales Rep RBAC & Visibility:
        # Rep cannot mutate products/books (403)
        rep_forb_prod = await rep_client.post(
            "/api/v1/sales/products",
            json={"sku": "FORB", "name": "No", "currency": "USD"},
            headers=_csrf(rep_client),
        )
        assert rep_forb_prod.status_code == 403

        rep_forb_pb = await rep_client.post(
            "/api/v1/sales/price-books",
            json={"name": "No", "code": "no_pb", "currency": "USD"},
            headers=_csrf(rep_client),
        )
        assert rep_forb_pb.status_code == 403

        # Rep sees EUR default book & own rep_cust_book, NEVER admin_cust_book (404)
        rep_list = await rep_client.get("/api/v1/sales/price-books")
        assert rep_list.status_code == 200
        rep_book_ids = {b["id"] for b in rep_list.json()["items"]}
        assert {eur_book_id, rep_book_id} == rep_book_ids
        assert admin_book_id not in rep_book_ids
        hidden_get = await rep_client.get(f"/api/v1/sales/price-books/{admin_book_id}")
        assert hidden_get.status_code == 404
        ok_get = await rep_client.get(f"/api/v1/sales/price-books/{eur_book_id}")
        assert ok_get.status_code == 200

        # Rep resolves EUR price via /sales/pricing/resolve cleanly (Amendment G)
        resolved = await rep_client.get(
            "/api/v1/sales/pricing/resolve",
            params={"product_id": prod_id, "currency": "EUR", "quantity": "2"},
        )
        assert resolved.status_code == 200, resolved.text
        assert resolved.json()["unit_price"] == "92.5000"
        assert resolved.json()["source"] == "default_book"

        # Resolving against hidden admin_acc or hidden admin_book returns 404
        hidden_resolve = await rep_client.get(
            "/api/v1/sales/pricing/resolve",
            params={"product_id": prod_id, "currency": "USD", "account_id": admin_acc_id},
        )
        assert hidden_resolve.status_code == 404
