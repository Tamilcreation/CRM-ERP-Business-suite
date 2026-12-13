"""Live PostgreSQL 16 schema, composite FK, CHECK, partial index, and FORCE RLS checks for 2E."""

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from app.core.database import get_session_factory, set_tenant_context
from app.modules.crm.models import CrmAccount, CrmDeal, CrmPipeline, CrmPipelineStage
from app.modules.rbac.catalog import SALES_2E_PERMISSION_CODES
from app.modules.rbac.models import Permission, Role, RolePermission
from app.modules.sales.models import (
    FulfillmentStatus,
    InvoicingStatus,
    SalesOrder,
    SalesOrderLine,
    SalesOrderStatus,
    SalesPriceBook,
    SalesPriceBookEntry,
    SalesProduct,
    SalesQuotation,
    SalesQuotationVersion,
)
from app.scripts.backfill_sales_2e import run_backfill
from httpx import AsyncClient
from psycopg.errors import (
    CheckViolation,
    ForeignKeyViolation,
    InsufficientPrivilege,
    UniqueViolation,
)
from sqlalchemy import delete, func, insert, select, table, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from integration.test_crm_2c_live_rls import crm_2c_live_admin as crm_2c_live_admin
from integration.test_crm_2c_live_rls import crm_2c_live_client as crm_2c_live_client
from integration.test_crm_2c_live_rls import csrf

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LIVE_INFRA_TESTS") != "1",
    reason="RUN_LIVE_INFRA_TESTS != 1; skipping live 2E schema/RLS tests.",
)

SALES_TABLES: tuple[str, ...] = (
    "sales_number_sequences",
    "sales_products",
    "sales_price_books",
    "sales_price_book_entries",
    "sales_deal_lines",
    "sales_quotations",
    "sales_quotation_versions",
    "sales_quotation_lines",
    "sales_orders",
    "sales_order_lines",
)


async def _register_org(client, suffix: str) -> UUID:
    creds = {"email": f"sales-schema-{suffix}@example.com", "password": "Enterprise#Pass2026!"}
    reg = await client.post(
        "/api/v1/auth/register",
        json={**creds, "full_name": "Sales Schema Admin"},
    )
    assert reg.status_code == 201, reg.text
    login = await client.post("/api/v1/auth/login", json=creds)
    assert login.status_code == 200, login.text
    org = await client.post(
        "/api/v1/organizations",
        json={"name": f"Sales Schema {suffix}", "slug": f"sales-schema-{suffix}"},
        headers=csrf(client),
    )
    assert org.status_code == 201, org.text
    return UUID(org.json()["id"])


async def test_sales_2e_tables_owned_by_db_migrator_with_force_rls() -> None:
    """Confirm all 10 Sales 2E tables are owned by db_migrator with FORCE RLS enabled."""
    factory = get_session_factory()
    async with factory() as db:
        assert await db.scalar(text("SELECT current_user")) == "app_runtime"
        rows = (
            await db.execute(
                text(
                    "SELECT t.tablename, t.tableowner, c.relrowsecurity, c.relforcerowsecurity "
                    "FROM pg_tables t "
                    "JOIN pg_class c ON c.relname = t.tablename "
                    "WHERE t.schemaname = 'public' AND t.tablename = ANY(:tables)"
                ),
                {"tables": list(SALES_TABLES)},
            )
        ).all()
        by_name = {name: (owner, rls, force_rls) for name, owner, rls, force_rls in rows}
        assert set(by_name) == set(SALES_TABLES)
        for tbl in SALES_TABLES:
            assert by_name[tbl] == ("db_migrator", True, True)


async def test_sales_2e_rls_isolation_fail_closed_and_non_bypass(crm_2c_live_client) -> None:
    """Verify tenant A records stay invisible without context / in tenant B, and bypass fails."""
    suffix = uuid4().hex[:10]
    tenant_a = await _register_org(crm_2c_live_client, f"a-{suffix}")
    tenant_b = await _register_org(crm_2c_live_client, f"b-{suffix}")

    factory = get_session_factory()
    product_id = uuid4()
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_a)
        db.add(
            SalesProduct(
                id=product_id,
                tenant_id=tenant_a,
                sku=f"SKU-{suffix}",
                name="RLS Widget",
                currency="USD",
                default_unit_price=Decimal("25.0000"),
            )
        )

    # No tenant context -> 0 rows fail-closed across every Sales table
    async with factory() as db:
        for tbl in SALES_TABLES:
            count = int((await db.scalar(select(func.count()).select_from(table(tbl)))) or 0)
            assert count == 0

    # Tenant B context -> Tenant A's product invisible
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_b)
        assert await db.scalar(select(SalesProduct.id).where(SalesProduct.id == product_id)) is None

    # Disabling row_security as app_runtime fails with InsufficientPrivilege
    async with factory() as db:
        await db.execute(text("SET LOCAL row_security = off"))
        with pytest.raises(ProgrammingError) as exc_info:
            await db.execute(select(SalesProduct.id))
        assert isinstance(exc_info.value.orig, InsufficientPrivilege)
        await db.rollback()


async def test_sales_2e_composite_fks_checks_and_partial_unique_indexes(crm_2c_live_client) -> None:
    """Validate cross-tenant FK rejection, SQL CHECK bounds, and partial unique indexes."""
    suffix = uuid4().hex[:10]
    tenant_a = await _register_org(crm_2c_live_client, f"fk-a-{suffix}")
    tenant_b = await _register_org(crm_2c_live_client, f"fk-b-{suffix}")
    factory = get_session_factory()

    async with factory.begin() as db:
        await set_tenant_context(db, tenant_a)
        acc_a = CrmAccount(tenant_id=tenant_a, name="Account A")
        pipeline_a = CrmPipeline(tenant_id=tenant_a, name="Pipe A", is_default=False)
        prod_a = SalesProduct(
            tenant_id=tenant_a,
            sku=f"PROD-{suffix}",
            name="Product A",
            currency="USD",
            default_unit_price=Decimal("10.0000"),
        )
        book_a = SalesPriceBook(
            tenant_id=tenant_a,
            name="Book A",
            code=f"book-a-{suffix}",
            currency="USD",
        )
        db.add_all([acc_a, pipeline_a, prod_a, book_a])
        await db.flush()
        stage_a = CrmPipelineStage(
            tenant_id=tenant_a,
            pipeline_id=pipeline_a.id,
            name="Open",
            slug="open",
            position=1,
            probability_pct=10,
        )
        pbe_a = SalesPriceBookEntry(
            tenant_id=tenant_a,
            price_book_id=book_a.id,
            product_id=prod_a.id,
            unit_price=Decimal("9.5000"),
        )
        db.add_all([stage_a, pbe_a])
        await db.flush()
        deal_a = CrmDeal(
            tenant_id=tenant_a,
            pipeline_id=pipeline_a.id,
            stage_id=stage_a.id,
            account_id=acc_a.id,
            title="Deal A",
        )
        quote_a = SalesQuotation(
            tenant_id=tenant_a,
            quote_number=f"QT-2026-{suffix[:6]}",
            account_id=acc_a.id,
            status="accepted",
            accepted_at=datetime.now(UTC),
            currency="USD",
        )
        db.add_all([deal_a, quote_a])
        await db.flush()
        qver_a = SalesQuotationVersion(
            tenant_id=tenant_a,
            quotation_id=quote_a.id,
            version_number=1,
            status="accepted",
            currency="USD",
        )
        db.add(qver_a)
        await db.flush()

    # Cross-tenant composite FK violation under Tenant B context
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_b)
        with pytest.raises(IntegrityError) as fk_exc:
            async with db.begin_nested():
                db.add(
                    SalesPriceBook(
                        tenant_id=tenant_b,
                        name="Cross Tenant Customer Book",
                        code=f"cross-{suffix}",
                        account_id=acc_a.id,
                        currency="USD",
                    )
                )
                await db.flush()
        assert isinstance(fk_exc.value.orig, ForeignKeyViolation)

        # CHECK violation: default_unit_price > 9999999.9999
        with pytest.raises(IntegrityError) as ck_price:
            async with db.begin_nested():
                db.add(
                    SalesProduct(
                        tenant_id=tenant_b,
                        sku=f"BIG-{suffix}",
                        name="Overflow Product",
                        currency="USD",
                        default_unit_price=Decimal("10000000.0000"),
                    )
                )
                await db.flush()
        assert isinstance(ck_price.value.orig, CheckViolation)

        # CHECK violation: default price book cannot carry valid_from
        with pytest.raises(IntegrityError) as ck_default_dates:
            async with db.begin_nested():
                db.add(
                    SalesPriceBook(
                        tenant_id=tenant_b,
                        name="Default With Dates",
                        code=f"def-dates-{suffix}",
                        currency="USD",
                        is_default=True,
                        valid_from=date(2026, 1, 1),
                    )
                )
                await db.flush()
        assert isinstance(ck_default_dates.value.orig, CheckViolation)

        # CHECK violation: quotation totals identity mismatch
        acc_b = CrmAccount(tenant_id=tenant_b, name="Account B")
        db.add(acc_b)
        await db.flush()
        q_b = SalesQuotation(
            tenant_id=tenant_b,
            quote_number=f"QT-2026-B{suffix[:5]}",
            account_id=acc_b.id,
            currency="USD",
        )
        db.add(q_b)
        await db.flush()
        with pytest.raises(IntegrityError) as ck_totals:
            async with db.begin_nested():
                db.add(
                    SalesQuotationVersion(
                        tenant_id=tenant_b,
                        quotation_id=q_b.id,
                        version_number=1,
                        currency="USD",
                        subtotal_amount=Decimal("100.00"),
                        discount_total=Decimal("10.00"),
                        grand_total=Decimal("95.00"),
                    )
                )
                await db.flush()
        assert isinstance(ck_totals.value.orig, CheckViolation)

        # CHECK violation: sales_order_lines line_number = 201 rejected
        ord_b = SalesOrder(
            tenant_id=tenant_b,
            order_number=f"SO-2026-B{suffix[:5]}",
            account_id=acc_b.id,
            currency="USD",
        )
        db.add(ord_b)
        await db.flush()
        with pytest.raises(IntegrityError) as ck_line_cap:
            async with db.begin_nested():
                await db.execute(
                    insert(SalesOrderLine).values(
                        id=uuid4(),
                        tenant_id=tenant_b,
                        order_id=ord_b.id,
                        line_number=201,
                        name_snapshot="Too Many Lines",
                        unit_of_measure="unit",
                        quantity=Decimal("1.0000"),
                        unit_price=Decimal("1.0000"),
                        discount_pct=Decimal("0.00"),
                        line_total=Decimal("1.00"),
                        currency="USD",
                    )
                )
        assert isinstance(ck_line_cap.value.orig, CheckViolation)

    # Partial unique index uq_sales_orders_tenant_quotation:
    # blocks 2nd active order, allows conversion again after cancel
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_a)
        ord1 = SalesOrder(
            tenant_id=tenant_a,
            order_number=f"SO-2026-A1{suffix[:4]}",
            quotation_id=quote_a.id,
            quotation_version_id=qver_a.id,
            account_id=acc_a.id,
            currency="USD",
        )
        db.add(ord1)
        await db.flush()

        with pytest.raises(IntegrityError) as uq_active_quote:
            async with db.begin_nested():
                db.add(
                    SalesOrder(
                        tenant_id=tenant_a,
                        order_number=f"SO-2026-A2{suffix[:4]}",
                        quotation_id=quote_a.id,
                        quotation_version_id=qver_a.id,
                        account_id=acc_a.id,
                        currency="USD",
                    )
                )
                await db.flush()
        assert isinstance(uq_active_quote.value.orig, UniqueViolation)

        # Transitioning first order to cancelled frees quote_a for re-conversion
        ord1.status = SalesOrderStatus.CANCELLED.value
        ord1.invoicing_status = InvoicingStatus.NOT_READY.value
        ord1.fulfillment_status = FulfillmentStatus.CANCELLED.value
        await db.flush()

        ord2 = SalesOrder(
            tenant_id=tenant_a,
            order_number=f"SO-2026-A3{suffix[:4]}",
            quotation_id=quote_a.id,
            quotation_version_id=qver_a.id,
            account_id=acc_a.id,
            currency="USD",
        )
        db.add(ord2)
        await db.flush()


async def test_sales_2e_backfill_catalog_and_all_orgs_idempotency(crm_2c_live_client) -> None:
    """Confirm backfill_sales_2e --catalog-only and --all-orgs work idempotently on Postgres."""
    suffix = uuid4().hex[:10]
    tenant_id = await _register_org(crm_2c_live_client, f"bf-{suffix}")

    factory = get_session_factory()
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_id)
        await db.execute(
            delete(RolePermission).where(
                RolePermission.permission_id.in_(
                    select(Permission.id).where(Permission.code.in_(SALES_2E_PERMISSION_CODES))
                )
            )
        )

    assert (await run_backfill(catalog_only=True))["permissions_added"] == 0
    first = await run_backfill(all_orgs=True)
    assert first["organizations_processed"] >= 1
    assert first["grants_added"] > 0

    second = await run_backfill(tenant_ids=(tenant_id,))
    assert second == {
        "organizations_processed": 1,
        "permissions_added": 0,
        "roles_created": 0,
        "grants_added": 0,
    }

    async with factory() as db:
        await set_tenant_context(db, tenant_id)
        ro_codes = set(
            (
                await db.scalars(
                    select(Permission.code)
                    .join(RolePermission, RolePermission.permission_id == Permission.id)
                    .join(Role, Role.id == RolePermission.role_id)
                    .where(
                        Role.slug == "read_only",
                        Permission.code.in_(SALES_2E_PERMISSION_CODES),
                    )
                )
            ).all()
        )
        assert ro_codes == {
            "sales:products:read",
            "sales:price_books:read",
            "sales:quotations:read",
            "sales:quotations:read_all",
            "sales:orders:read",
            "sales:orders:read_all",
        }


async def test_sales_2e_price_book_quantity_tiers_and_book_currency_inheritance(
    crm_2c_live_admin: tuple[AsyncClient, UUID],
) -> None:
    """Confirm live PG indexes allow quantity tiers and entry currency inherits book currency."""
    client, _ = crm_2c_live_admin
    factory = get_session_factory()
    async with factory() as db:
        idx_names = {
            row[0]
            for row in (
                await db.execute(
                    text(
                        "SELECT indexname FROM pg_indexes "
                        "WHERE schemaname = 'public' AND tablename = 'sales_price_book_entries'"
                    )
                )
            ).all()
        }
        assert {
            "pk_sales_price_book_entries",
            "uq_sales_price_book_entries_tenant_id_id",
            "uq_sales_price_book_entries_unique_tier",
            "ix_sales_price_book_entries_lookup",
            "ix_sales_price_book_entries_tenant_id",
        }.issubset(idx_names)

        entry_cols = {
            row[0]
            for row in (
                await db.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = 'sales_price_book_entries'"
                    )
                )
            ).all()
        }
        assert "currency" not in entry_cols

    # Create a USD catalog product and an EUR price book
    prod = await client.post(
        "/api/v1/sales/products",
        json={
            "sku": f"TIER-{uuid4().hex[:6]}",
            "name": "Tiered License",
            "currency": "USD",
            "default_unit_price": "120.0000",
        },
        headers=csrf(client),
    )
    assert prod.status_code == 201, prod.text
    prod_id = prod.json()["id"]

    eur_book = await client.post(
        "/api/v1/sales/price-books",
        json={
            "name": "Euro Standard Tiers",
            "code": f"eur_tier_{uuid4().hex[:6]}",
            "currency": "EUR",
            "is_default": True,
        },
        headers=csrf(client),
    )
    assert eur_book.status_code == 201, eur_book.text
    eur_book_id = eur_book.json()["id"]

    # Same product + same book + different min_quantity tiers succeed; entry carries book EUR
    tier1 = await client.post(
        f"/api/v1/sales/price-books/{eur_book_id}/entries",
        json={
            "product_id": prod_id,
            "min_quantity": "1.0000",
            "unit_price": "100.0000",
            "max_discount_pct": "5.00",
        },
        headers=csrf(client),
    )
    assert tier1.status_code == 201, tier1.text

    tier2 = await client.post(
        f"/api/v1/sales/price-books/{eur_book_id}/entries",
        json={
            "product_id": prod_id,
            "min_quantity": "10.0000",
            "unit_price": "80.0000",
            "max_discount_pct": "15.00",
        },
        headers=csrf(client),
    )
    assert tier2.status_code == 201, tier2.text

    # Same min_quantity in same book -> 409 conflict
    dup_tier = await client.post(
        f"/api/v1/sales/price-books/{eur_book_id}/entries",
        json={
            "product_id": prod_id,
            "min_quantity": "10.0000",
            "unit_price": "75.0000",
        },
        headers=csrf(client),
    )
    assert dup_tier.status_code == 409

    # Resolve qty 5 -> tier1 in EUR; qty 10 -> tier2 in EUR; wrong book currency -> 422
    res_5 = await client.get(
        "/api/v1/sales/pricing/resolve",
        params={"product_id": prod_id, "currency": "EUR", "quantity": "5"},
    )
    assert res_5.status_code == 200
    assert res_5.json()["currency"] == "EUR"
    assert res_5.json()["unit_price"] == "100.0000"
    assert res_5.json()["price_book_entry_id"] == tier1.json()["id"]

    res_10 = await client.get(
        "/api/v1/sales/pricing/resolve",
        params={"product_id": prod_id, "currency": "EUR", "quantity": "10"},
    )
    assert res_10.status_code == 200
    assert res_10.json()["currency"] == "EUR"
    assert res_10.json()["unit_price"] == "80.0000"
    assert res_10.json()["price_book_entry_id"] == tier2.json()["id"]

    wrong_ccy = await client.get(
        "/api/v1/sales/pricing/resolve",
        params={
            "product_id": prod_id,
            "currency": "GBP",
            "quantity": "10",
            "price_book_id": eur_book_id,
        },
    )
    assert wrong_ccy.status_code == 422
