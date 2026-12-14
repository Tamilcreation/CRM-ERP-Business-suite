"""Live PostgreSQL 16 schema, composite FK, ledger immutability, and FORCE RLS checks for 3A."""

import os
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from app.core.config import get_settings
from app.core.database import get_session_factory, set_tenant_context
from app.modules.crm.models import CrmAccount
from app.modules.inventory.models import (
    InvStockBalance,
    InvStockLedger,
    InvStockReservation,
    InvStockTransfer,
    InvStockTransferLine,
    InvWarehouse,
    StockMovementType,
    StockReferenceType,
)
from app.modules.organizations.models import OrganizationSetting
from app.modules.rbac.catalog import INVENTORY_3A_PERMISSION_CODES
from app.modules.rbac.models import Permission, Role, RolePermission
from app.modules.sales.models import SalesOrder, SalesOrderLine, SalesProduct
from app.scripts.backfill_inventory_3a import run_backfill
from psycopg.errors import (
    CheckViolation,
    ForeignKeyViolation,
    InsufficientPrivilege,
    UniqueViolation,
)
from sqlalchemy import delete, func, select, table, text, update
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.ext.asyncio import create_async_engine

from integration.test_crm_2c_live_rls import crm_2c_live_client as crm_2c_live_client
from integration.test_crm_2c_live_rls import csrf

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LIVE_INFRA_TESTS") != "1",
    reason="RUN_LIVE_INFRA_TESTS != 1; skipping live 3A schema/RLS tests.",
)

INVENTORY_TABLES: tuple[str, ...] = (
    "inv_number_sequences",
    "inv_warehouses",
    "inv_stock_balances",
    "inv_stock_ledger",
    "inv_stock_reservations",
    "inv_stock_transfers",
    "inv_stock_transfer_lines",
)


async def _register_org(client, suffix: str) -> UUID:
    creds = {"email": f"inv-schema-{suffix}@example.com", "password": "Enterprise#Pass2026!"}
    reg = await client.post(
        "/api/v1/auth/register",
        json={**creds, "full_name": "Inventory Schema Admin"},
    )
    assert reg.status_code == 201, reg.text
    login = await client.post("/api/v1/auth/login", json=creds)
    assert login.status_code == 200, login.text
    org = await client.post(
        "/api/v1/organizations",
        json={"name": f"Inv Schema {suffix}", "slug": f"inv-schema-{suffix}"},
        headers=csrf(client),
    )
    assert org.status_code == 201, org.text
    return UUID(org.json()["id"])


async def test_inventory_3a_tables_owned_by_db_migrator_with_force_rls() -> None:
    """Confirm all 7 Inventory 3A tables are owned by db_migrator with FORCE RLS enabled."""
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
                {"tables": list(INVENTORY_TABLES)},
            )
        ).all()
        by_name = {name: (owner, rls, force_rls) for name, owner, rls, force_rls in rows}
        assert set(by_name) == set(INVENTORY_TABLES)
        for tbl in INVENTORY_TABLES:
            assert by_name[tbl] == ("db_migrator", True, True)


async def test_inventory_3a_rls_isolation_fail_closed_and_non_bypass(crm_2c_live_client) -> None:
    """Verify tenant A warehouses stay invisible without context / in tenant B, and bypass fails."""
    suffix = uuid4().hex[:10]
    tenant_a = await _register_org(crm_2c_live_client, f"a-{suffix}")
    tenant_b = await _register_org(crm_2c_live_client, f"b-{suffix}")

    factory = get_session_factory()
    wh_id = uuid4()
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_a)
        db.add(
            InvWarehouse(
                id=wh_id,
                tenant_id=tenant_a,
                code=f"WH-{suffix[:6]}",
                name="Tenant A Warehouse",
                is_default=False,
            )
        )

    async with factory() as db:
        for tbl in INVENTORY_TABLES:
            count = int((await db.scalar(select(func.count()).select_from(table(tbl)))) or 0)
            assert count == 0

    async with factory.begin() as db:
        await set_tenant_context(db, tenant_b)
        assert await db.scalar(select(InvWarehouse.id).where(InvWarehouse.id == wh_id)) is None

    async with factory() as db:
        await db.execute(text("SET LOCAL row_security = off"))
        with pytest.raises(ProgrammingError) as exc_info:
            await db.execute(select(InvWarehouse.id))
        assert isinstance(exc_info.value.orig, InsufficientPrivilege)
        await db.rollback()


async def test_inventory_3a_ledger_append_only_enforced_by_privileges_and_trigger(
    crm_2c_live_client,
) -> None:
    """Verify inv_stock_ledger blocks UPDATE/DELETE for both app_runtime and db_migrator."""
    suffix = uuid4().hex[:10]
    tenant_id = await _register_org(crm_2c_live_client, f"ledger-{suffix}")
    factory = get_session_factory()

    ledger_id = uuid4()
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_id)
        wh = await db.scalar(select(InvWarehouse).where(InvWarehouse.is_default.is_(True)))
        assert wh is not None
        prod = SalesProduct(
            tenant_id=tenant_id,
            sku=f"LDG-{suffix}",
            name="Ledger Widget",
            currency="USD",
            default_unit_price=Decimal("10.0000"),
        )
        db.add(prod)
        await db.flush()
        db.add(
            InvStockLedger(
                id=ledger_id,
                tenant_id=tenant_id,
                warehouse_id=wh.id,
                product_id=prod.id,
                movement_type=StockMovementType.OPENING_BALANCE.value,
                quantity_delta=Decimal("10.0000"),
                balance_after=Decimal("10.0000"),
                reference_type=StockReferenceType.OPENING.value,
                reason="Initial load",
            )
        )

    # 1. app_runtime lacks UPDATE/DELETE privileges
    async with factory() as db:
        await set_tenant_context(db, tenant_id)
        with pytest.raises(ProgrammingError) as exc_upd:
            await db.execute(
                update(InvStockLedger)
                .where(InvStockLedger.id == ledger_id)
                .values(quantity_delta=Decimal("99.0000"))
            )
        assert isinstance(exc_upd.value.orig, InsufficientPrivilege)
        await db.rollback()

        await set_tenant_context(db, tenant_id)
        with pytest.raises(ProgrammingError) as exc_del:
            await db.execute(delete(InvStockLedger).where(InvStockLedger.id == ledger_id))
        assert isinstance(exc_del.value.orig, InsufficientPrivilege)
        await db.rollback()

    # 2. Even table owner (db_migrator) is blocked by trg_inv_stock_ledger_immutable
    migrator_engine = create_async_engine(get_settings().migration_database_url)
    try:
        async with migrator_engine.connect() as conn:
            async with conn.begin():
                await conn.execute(
                    text("SELECT set_config('app.current_tenant_id', :tid, true)"),
                    {"tid": str(tenant_id)},
                )
                visible_count = await conn.scalar(
                    text("SELECT count(*) FROM inv_stock_ledger WHERE id = :lid"),
                    {"lid": ledger_id},
                )
                assert visible_count == 1
                with pytest.raises(ProgrammingError) as mig_upd:
                    await conn.execute(
                        text("UPDATE inv_stock_ledger SET quantity_delta = 99 WHERE id = :lid"),
                        {"lid": ledger_id},
                    )
                assert isinstance(mig_upd.value.orig, InsufficientPrivilege)

            async with conn.begin():
                await conn.execute(
                    text("SELECT set_config('app.current_tenant_id', :tid, true)"),
                    {"tid": str(tenant_id)},
                )
                visible_count = await conn.scalar(
                    text("SELECT count(*) FROM inv_stock_ledger WHERE id = :lid"),
                    {"lid": ledger_id},
                )
                assert visible_count == 1
                with pytest.raises(ProgrammingError) as mig_del:
                    await conn.execute(
                        text("DELETE FROM inv_stock_ledger WHERE id = :lid"),
                        {"lid": ledger_id},
                    )
                assert isinstance(mig_del.value.orig, InsufficientPrivilege)
    finally:
        await migrator_engine.dispose()


async def test_inventory_3a_composite_fks_checks_and_unique_indexes(crm_2c_live_client) -> None:
    """Validate cross-tenant composite FKs, SQL CHECK constraints, and partial unique indexes."""
    suffix = uuid4().hex[:10]
    tenant_a = await _register_org(crm_2c_live_client, f"fk-a-{suffix}")
    tenant_b = await _register_org(crm_2c_live_client, f"fk-b-{suffix}")
    factory = get_session_factory()

    async with factory.begin() as db:
        await set_tenant_context(db, tenant_a)
        wh_a = await db.scalar(select(InvWarehouse).where(InvWarehouse.is_default.is_(True)))
        assert wh_a is not None
        prod_a = SalesProduct(
            tenant_id=tenant_a,
            sku=f"FK-{suffix}",
            name="FK Product",
            currency="USD",
            default_unit_price=Decimal("5.0000"),
        )
        acc_a = CrmAccount(tenant_id=tenant_a, name="FK Account")
        db.add_all([prod_a, acc_a])
        await db.flush()
        order_a = SalesOrder(
            tenant_id=tenant_a,
            order_number=f"SO-2026-F{suffix[:5]}",
            account_id=acc_a.id,
            currency="USD",
        )
        db.add(order_a)
        await db.flush()
        line_a = SalesOrderLine(
            tenant_id=tenant_a,
            order_id=order_a.id,
            product_id=prod_a.id,
            line_number=1,
            name_snapshot="FK Product",
            unit_of_measure="unit",
            quantity=Decimal("2.0000"),
            unit_price=Decimal("5.0000"),
            line_total=Decimal("10.00"),
            currency="USD",
        )
        db.add(line_a)
        await db.flush()
        wh_a_id = wh_a.id
        prod_a_id = prod_a.id
        order_a_id = order_a.id
        line_a_id = line_a.id

    # Cross-tenant composite FK rejection under tenant_b
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_b)
        wh_b = await db.scalar(select(InvWarehouse).where(InvWarehouse.is_default.is_(True)))
        assert wh_b is not None
        wh_b_id = wh_b.id
        with pytest.raises(IntegrityError) as fk_exc:
            db.add(
                InvStockBalance(
                    tenant_id=tenant_b,
                    warehouse_id=wh_b_id,
                    product_id=prod_a_id,
                )
            )
            await db.flush()
        assert isinstance(fk_exc.value.orig, ForeignKeyViolation)

    # Partial unique: only one default warehouse per tenant
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_a)
        with pytest.raises(IntegrityError) as uniq_exc:
            db.add(
                InvWarehouse(
                    tenant_id=tenant_a,
                    code="ALT",
                    name="Alt Default",
                    is_default=True,
                )
            )
            await db.flush()
        assert isinstance(uniq_exc.value.orig, UniqueViolation)

    # Check constraint: transfer source != destination
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_a)
        with pytest.raises(IntegrityError) as chk_exc:
            db.add(
                InvStockTransfer(
                    tenant_id=tenant_a,
                    transfer_number=f"TRF-2026-{suffix[:6]}",
                    source_warehouse_id=wh_a_id,
                    destination_warehouse_id=wh_a_id,
                )
            )
            await db.flush()
        assert isinstance(chk_exc.value.orig, CheckViolation)

    # Active reservation uniqueness per (order_line_id, warehouse_id)
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_a)
        db.add(
            InvStockReservation(
                tenant_id=tenant_a,
                order_id=order_a_id,
                order_line_id=line_a_id,
                warehouse_id=wh_a_id,
                product_id=prod_a_id,
                reserved_qty=Decimal("2.0000"),
            )
        )
        await db.flush()
        with pytest.raises(IntegrityError) as res_uniq:
            db.add(
                InvStockReservation(
                    tenant_id=tenant_a,
                    order_id=order_a_id,
                    order_line_id=line_a_id,
                    warehouse_id=wh_a_id,
                    product_id=prod_a_id,
                    reserved_qty=Decimal("1.0000"),
                )
            )
            await db.flush()
        assert isinstance(res_uniq.value.orig, UniqueViolation)

    # Cross-tenant transfer line product FK rejection
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_b)
        wh_b2 = InvWarehouse(tenant_id=tenant_b, code="B2", name="B2", is_default=False)
        db.add(wh_b2)
        await db.flush()
        trf_b = InvStockTransfer(
            tenant_id=tenant_b,
            transfer_number=f"TRF-2026-B{suffix[:5]}",
            source_warehouse_id=wh_b_id,
            destination_warehouse_id=wh_b2.id,
        )
        db.add(trf_b)
        await db.flush()
        with pytest.raises(IntegrityError) as trf_fk:
            db.add(
                InvStockTransferLine(
                    tenant_id=tenant_b,
                    transfer_id=trf_b.id,
                    product_id=prod_a_id,
                    line_number=1,
                    quantity=Decimal("1.0000"),
                )
            )
            await db.flush()
        assert isinstance(trf_fk.value.orig, ForeignKeyViolation)


async def test_inventory_3a_bootstrap_and_backfill_idempotency(crm_2c_live_client) -> None:
    """Confirm new orgs get MAIN + allow_negative_stock=False, and pre-3A backfill sets True."""
    suffix = uuid4().hex[:10]
    tenant_id = await _register_org(crm_2c_live_client, f"bf-{suffix}")

    factory = get_session_factory()
    # New org bootstrapped with MAIN warehouse and allow_negative_stock=False
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_id)
        wh = await db.scalar(select(InvWarehouse).where(InvWarehouse.is_default.is_(True)))
        assert wh is not None and wh.code == "MAIN"
        settings_row = await db.scalar(
            select(OrganizationSetting).where(OrganizationSetting.tenant_id == tenant_id)
        )
        assert settings_row is not None
        assert settings_row.allow_negative_stock is False

        # Simulate a pre-3A org by removing its 3A warehouse and 3A grants
        await db.execute(delete(InvWarehouse).where(InvWarehouse.tenant_id == tenant_id))
        await db.execute(
            delete(RolePermission).where(
                RolePermission.permission_id.in_(
                    select(Permission.id).where(Permission.code.in_(INVENTORY_3A_PERMISSION_CODES))
                )
            )
        )

    assert (await run_backfill(catalog_only=True))["permissions_added"] == 0
    first = await run_backfill(tenant_ids=(tenant_id,))
    assert first["organizations_processed"] == 1
    assert first["grants_added"] > 0
    assert first["warehouses_seeded"] == 1
    assert first["negative_stock_enabled"] == 1

    # Verify MAIN + allow_negative_stock=True + read_only grants
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_id)
        settings_row = await db.scalar(
            select(OrganizationSetting).where(OrganizationSetting.tenant_id == tenant_id)
        )
        assert settings_row is not None and settings_row.allow_negative_stock is True
        ro_codes = set(
            (
                await db.scalars(
                    select(Permission.code)
                    .join(RolePermission, RolePermission.permission_id == Permission.id)
                    .join(Role, Role.id == RolePermission.role_id)
                    .where(
                        Role.slug == "read_only",
                        Permission.code.in_(INVENTORY_3A_PERMISSION_CODES),
                    )
                )
            ).all()
        )
        assert ro_codes == {
            "inventory:warehouses:read",
            "inventory:stock:read",
            "inventory:transfers:read",
            "inventory:reservations:read",
        }
        # Admin turns off allow_negative_stock after loading opening stock
        settings_row.allow_negative_stock = False

    # Re-running backfill is idempotent and preserves allow_negative_stock=False
    second = await run_backfill(tenant_ids=(tenant_id,))
    assert second == {
        "organizations_processed": 1,
        "permissions_added": 0,
        "roles_created": 0,
        "grants_added": 0,
        "warehouses_seeded": 0,
        "negative_stock_enabled": 0,
    }
    async with factory() as db:
        await set_tenant_context(db, tenant_id)
        settings_row = await db.scalar(
            select(OrganizationSetting).where(OrganizationSetting.tenant_id == tenant_id)
        )
        assert settings_row is not None and settings_row.allow_negative_stock is False
