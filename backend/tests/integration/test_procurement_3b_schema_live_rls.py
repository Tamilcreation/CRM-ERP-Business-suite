"""Live PostgreSQL 16 schema, composite FK, reversal immutability, and FORCE RLS tests for 3B."""

import os
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from app.core.config import get_settings
from app.core.database import get_session_factory, set_tenant_context
from app.modules.inventory.models import (
    InvStockBalance,
    InvStockLedger,
    InvWarehouse,
    StockMovementType,
    StockReferenceType,
    WacStatus,
)
from app.modules.organizations.models import OrganizationSetting
from app.modules.procurement.models import (
    GoodsReceiptStatus,
    ProcGoodsReceipt,
    ProcGoodsReceiptLine,
    ProcGoodsReceiptReversal,
    ProcGoodsReceiptReversalLine,
    ProcPurchaseOrder,
    ProcPurchaseOrderLine,
    ProcSupplier,
    PurchaseOrderStatus,
)
from app.modules.sales.models import ProductType, SalesProduct
from app.modules.users.models import OrganizationMembership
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
    reason="RUN_LIVE_INFRA_TESTS != 1; skipping live 3B schema/RLS tests.",
)

PROCUREMENT_TABLES: tuple[str, ...] = (
    "proc_number_sequences",
    "proc_suppliers",
    "proc_requisitions",
    "proc_requisition_lines",
    "proc_purchase_orders",
    "proc_purchase_order_lines",
    "proc_goods_receipts",
    "proc_goods_receipt_lines",
    "proc_goods_receipt_reversals",
    "proc_goods_receipt_reversal_lines",
)


async def _register_org(client, suffix: str) -> UUID:
    creds = {"email": f"proc-schema-{suffix}@example.com", "password": "Enterprise#Pass2026!"}
    reg = await client.post(
        "/api/v1/auth/register",
        json={**creds, "full_name": "Procurement Schema Admin"},
    )
    assert reg.status_code == 201, reg.text
    login = await client.post("/api/v1/auth/login", json=creds)
    assert login.status_code == 200, login.text
    org = await client.post(
        "/api/v1/organizations",
        json={"name": f"Proc Schema {suffix}", "slug": f"proc-schema-{suffix}"},
        headers=csrf(client),
    )
    assert org.status_code == 201, org.text
    return UUID(org.json()["id"])


async def test_procurement_3b_tables_owned_by_db_migrator_with_force_rls() -> None:
    """Confirm all 10 Procurement 3B tables are owned by db_migrator with FORCE RLS enabled."""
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
                {"tables": list(PROCUREMENT_TABLES)},
            )
        ).all()
        by_name = {name: (owner, rls, force_rls) for name, owner, rls, force_rls in rows}
        assert set(by_name) == set(PROCUREMENT_TABLES)
        for tbl in PROCUREMENT_TABLES:
            assert by_name[tbl] == ("db_migrator", True, True)


async def test_procurement_3b_rls_isolation_fail_closed_and_non_bypass(crm_2c_live_client) -> None:
    """Verify tenant A suppliers stay invisible without context / in tenant B, and bypass fails."""
    suffix = uuid4().hex[:10]
    tenant_a = await _register_org(crm_2c_live_client, f"a-{suffix}")
    tenant_b = await _register_org(crm_2c_live_client, f"b-{suffix}")

    factory = get_session_factory()
    sup_id = uuid4()
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_a)
        db.add(
            ProcSupplier(
                id=sup_id,
                tenant_id=tenant_a,
                code=f"SUP-{suffix[:6].upper()}",
                name="Tenant A Supplier",
                currency="USD",
            )
        )

    async with factory() as db:
        for tbl in PROCUREMENT_TABLES:
            count = int((await db.scalar(select(func.count()).select_from(table(tbl)))) or 0)
            assert count == 0

    async with factory.begin() as db:
        await set_tenant_context(db, tenant_b)
        assert await db.scalar(select(ProcSupplier.id).where(ProcSupplier.id == sup_id)) is None

    async with factory() as db:
        await db.execute(text("SET LOCAL row_security = off"))
        with pytest.raises(ProgrammingError) as exc_info:
            await db.execute(select(ProcSupplier.id))
        assert isinstance(exc_info.value.orig, InsufficientPrivilege)
        await db.rollback()


async def test_procurement_3b_reversals_append_only_and_safe_downgrade_abort(
    crm_2c_live_client,
) -> None:
    """Verify RTS reversals block UPDATE/DELETE and receipt ledger rows abort strict 3A CHECK."""
    suffix = uuid4().hex[:10]
    tenant_id = await _register_org(crm_2c_live_client, f"rev-{suffix}")
    factory = get_session_factory()

    rev_id = uuid4()
    rev_line_id = uuid4()
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_id)
        wh = await db.scalar(select(InvWarehouse).where(InvWarehouse.is_default.is_(True)))
        mem = await db.scalar(
            select(OrganizationMembership).where(OrganizationMembership.tenant_id == tenant_id)
        )
        assert wh is not None and mem is not None
        prod = SalesProduct(
            tenant_id=tenant_id,
            sku=f"PROC-{suffix}",
            name="Procurement Widget",
            currency="USD",
            default_unit_price=Decimal("10.0000"),
        )
        sup = ProcSupplier(
            tenant_id=tenant_id,
            code=f"SUP-{suffix[:6].upper()}",
            name="Test Supplier",
            currency="USD",
        )
        db.add_all([prod, sup])
        await db.flush()

        po = ProcPurchaseOrder(
            tenant_id=tenant_id,
            po_number=f"PO-2026-{suffix[:6]}",
            supplier_id=sup.id,
            warehouse_id=wh.id,
            creator_membership_id=mem.id,
            status=PurchaseOrderStatus.PARTIALLY_RECEIVED.value,
            currency="USD",
            approved_by_membership_id=mem.id,
            approved_at=func.now(),
        )
        db.add(po)
        await db.flush()
        po_line = ProcPurchaseOrderLine(
            tenant_id=tenant_id,
            purchase_order_id=po.id,
            product_id=prod.id,
            line_number=1,
            sku_snapshot=prod.sku,
            name_snapshot=prod.name,
            product_type_snapshot=ProductType.GOOD.value,
            unit_of_measure="unit",
            quantity=Decimal("10.0000"),
            received_qty=Decimal("5.0000"),
            unit_cost=Decimal("10.0000"),
            line_total=Decimal("100.00"),
            currency="USD",
        )
        ledger_in = InvStockLedger(
            tenant_id=tenant_id,
            warehouse_id=wh.id,
            product_id=prod.id,
            movement_type=StockMovementType.RECEIPT.value,
            quantity_delta=Decimal("5.0000"),
            balance_after=Decimal("5.0000"),
            unit_cost=Decimal("10.0000"),
            currency="USD",
            reference_type=StockReferenceType.GOODS_RECEIPT.value,
            reference_number=f"GRN-2026-{suffix[:6]}",
        )
        db.add_all([po_line, ledger_in])
        await db.flush()

        grn = ProcGoodsReceipt(
            tenant_id=tenant_id,
            grn_number=f"GRN-2026-{suffix[:6]}",
            purchase_order_id=po.id,
            supplier_id=sup.id,
            warehouse_id=wh.id,
            receiver_membership_id=mem.id,
            status=GoodsReceiptStatus.POSTED.value,
            received_date=date(2026, 12, 15),
            posted_at=func.now(),
            posted_by_membership_id=mem.id,
        )
        db.add(grn)
        await db.flush()
        grn_line = ProcGoodsReceiptLine(
            tenant_id=tenant_id,
            goods_receipt_id=grn.id,
            po_line_id=po_line.id,
            product_id=prod.id,
            line_number=1,
            sku_snapshot=prod.sku,
            name_snapshot=prod.name,
            unit_of_measure="unit",
            quantity_received=Decimal("5.0000"),
            returned_qty=Decimal("1.0000"),
            unit_cost=Decimal("10.0000"),
            currency="USD",
            ledger_entry_id=ledger_in.id,
        )
        ledger_out = InvStockLedger(
            tenant_id=tenant_id,
            warehouse_id=wh.id,
            product_id=prod.id,
            movement_type=StockMovementType.RETURN_TO_SUPPLIER.value,
            quantity_delta=Decimal("-1.0000"),
            balance_after=Decimal("4.0000"),
            unit_cost=Decimal("10.0000"),
            currency="USD",
            reference_type=StockReferenceType.GRN_REVERSAL.value,
            reference_number=f"RTS-2026-{suffix[:6]}",
        )
        db.add_all([grn_line, ledger_out])
        await db.flush()

        rev = ProcGoodsReceiptReversal(
            id=rev_id,
            tenant_id=tenant_id,
            reversal_number=f"RTS-2026-{suffix[:6]}",
            goods_receipt_id=grn.id,
            purchase_order_id=po.id,
            warehouse_id=wh.id,
            actor_membership_id=mem.id,
            reason="Damaged box",
        )
        db.add(rev)
        await db.flush()
        db.add(
            ProcGoodsReceiptReversalLine(
                id=rev_line_id,
                tenant_id=tenant_id,
                reversal_id=rev.id,
                grn_line_id=grn_line.id,
                po_line_id=po_line.id,
                product_id=prod.id,
                line_number=1,
                quantity_returned=Decimal("1.0000"),
                commercial_unit_cost=Decimal("10.0000"),
                currency="USD",
                valuation_unit_cost=Decimal("10.0000"),
                valuation_currency="USD",
                ledger_entry_id=ledger_out.id,
            )
        )

    # 1. app_runtime lacks UPDATE/DELETE privileges on reversal tables
    async with factory() as db:
        await set_tenant_context(db, tenant_id)
        with pytest.raises(ProgrammingError) as exc_upd:
            await db.execute(
                update(ProcGoodsReceiptReversal)
                .where(ProcGoodsReceiptReversal.id == rev_id)
                .values(reason="Tamper")
            )
        assert isinstance(exc_upd.value.orig, InsufficientPrivilege)
        await db.rollback()

        await set_tenant_context(db, tenant_id)
        with pytest.raises(ProgrammingError) as exc_del:
            await db.execute(
                delete(ProcGoodsReceiptReversalLine).where(
                    ProcGoodsReceiptReversalLine.id == rev_line_id
                )
            )
        assert isinstance(exc_del.value.orig, InsufficientPrivilege)
        await db.rollback()

    # 2. db_migrator triggers active and strict 3A CHECK restoration aborts cleanly on receipt rows
    migrator_engine = create_async_engine(get_settings().migration_database_url)
    try:
        async with migrator_engine.connect() as conn:
            async with conn.begin():
                for tbl in (
                    "proc_goods_receipt_reversals",
                    "proc_goods_receipt_reversal_lines",
                ):
                    trg_enabled = await conn.scalar(
                        text(
                            "SELECT t.tgenabled FROM pg_trigger t "
                            "JOIN pg_class c ON c.oid = t.tgrelid "
                            "WHERE c.relname = :tbl AND t.tgname = :trg"
                        ),
                        {"tbl": tbl, "trg": f"trg_{tbl}_immutable"},
                    )
                    assert trg_enabled == "O"

            # Verify transactional downgrade CHECK restoration aborts with CheckViolation
            with pytest.raises(IntegrityError) as chk_exc:
                async with conn.begin():
                    await conn.execute(
                        text(
                            "ALTER TABLE inv_stock_ledger "
                            "DROP CONSTRAINT ck_inv_stock_ledger_movement_type_valid"
                        )
                    )
                    await conn.execute(
                        text(
                            "ALTER TABLE inv_stock_ledger "
                            "ADD CONSTRAINT ck_inv_stock_ledger_movement_type_valid "
                            "CHECK (movement_type IN ('opening_balance', 'adjustment_in', "
                            "'adjustment_out', 'transfer_out', 'transfer_in', "
                            "'reservation_fulfill'))"
                        )
                    )
            assert isinstance(chk_exc.value.orig, CheckViolation)
    finally:
        await migrator_engine.dispose()


async def test_procurement_3b_composite_fks_checks_and_unique_indexes(crm_2c_live_client) -> None:
    """Validate cross-tenant composite FKs, SQL CHECK constraints, and partial unique indexes."""
    suffix = uuid4().hex[:10]
    tenant_a = await _register_org(crm_2c_live_client, f"fk-a-{suffix}")
    tenant_b = await _register_org(crm_2c_live_client, f"fk-b-{suffix}")
    factory = get_session_factory()

    async with factory.begin() as db:
        await set_tenant_context(db, tenant_a)
        settings_a = await db.scalar(
            select(OrganizationSetting).where(OrganizationSetting.tenant_id == tenant_a)
        )
        assert settings_a is not None
        assert settings_a.allow_self_approval_procurement is False
        assert settings_a.default_over_receipt_tolerance_pct == Decimal("0.00")

        wh_a = await db.scalar(select(InvWarehouse).where(InvWarehouse.is_default.is_(True)))
        mem_a = await db.scalar(
            select(OrganizationMembership).where(OrganizationMembership.tenant_id == tenant_a)
        )
        assert wh_a is not None and mem_a is not None
        prod_a = SalesProduct(
            tenant_id=tenant_a,
            sku=f"FKP-{suffix}",
            name="FK Good",
            currency="USD",
            default_unit_price=Decimal("5.0000"),
        )
        svc_a = SalesProduct(
            tenant_id=tenant_a,
            sku=f"FKS-{suffix}",
            name="FK Service",
            product_type=ProductType.SERVICE.value,
            currency="USD",
            default_unit_price=Decimal("50.0000"),
        )
        sup_a = ProcSupplier(
            tenant_id=tenant_a,
            code=f"SUPA-{suffix[:5].upper()}",
            name="Supplier A",
            currency="USD",
        )
        db.add_all([prod_a, svc_a, sup_a])
        await db.flush()

        ledger_a = InvStockLedger(
            tenant_id=tenant_a,
            warehouse_id=wh_a.id,
            product_id=prod_a.id,
            movement_type=StockMovementType.OPENING_BALANCE.value,
            quantity_delta=Decimal("1.0000"),
            balance_after=Decimal("1.0000"),
            reference_type=StockReferenceType.OPENING.value,
        )
        po_a = ProcPurchaseOrder(
            tenant_id=tenant_a,
            po_number=f"PO-2026-{suffix[:6]}",
            supplier_id=sup_a.id,
            warehouse_id=wh_a.id,
            creator_membership_id=mem_a.id,
            status=PurchaseOrderStatus.APPROVED.value,
            currency="USD",
            approved_by_membership_id=mem_a.id,
            approved_at=func.now(),
        )
        db.add_all([ledger_a, po_a])
        await db.flush()
        po_line_a = ProcPurchaseOrderLine(
            tenant_id=tenant_a,
            purchase_order_id=po_a.id,
            product_id=prod_a.id,
            line_number=1,
            sku_snapshot=prod_a.sku,
            name_snapshot=prod_a.name,
            product_type_snapshot=ProductType.GOOD.value,
            unit_of_measure="unit",
            quantity=Decimal("10.0000"),
            over_receipt_tolerance_pct=Decimal("10.00"),
            unit_cost=Decimal("5.0000"),
            line_total=Decimal("50.00"),
            currency="USD",
        )
        db.add(po_line_a)
        await db.flush()
        wh_a_id = wh_a.id
        prod_a_id = prod_a.id
        svc_a_id = svc_a.id
        sup_a_id = sup_a.id
        ledger_a_id = ledger_a.id
        po_a_id = po_a.id
        po_line_a_id = po_line_a.id

    # 1. Cross-tenant composite FKs rejected under tenant B
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_b)
        wh_b = await db.scalar(select(InvWarehouse).where(InvWarehouse.is_default.is_(True)))
        mem_b = await db.scalar(
            select(OrganizationMembership).where(OrganizationMembership.tenant_id == tenant_b)
        )
        assert wh_b is not None and mem_b is not None
        with pytest.raises(IntegrityError) as fk_sup:
            db.add(
                ProcPurchaseOrder(
                    tenant_id=tenant_b,
                    po_number=f"PO-2026-B{suffix[:5]}",
                    supplier_id=sup_a_id,
                    warehouse_id=wh_b.id,
                    creator_membership_id=mem_b.id,
                    currency="USD",
                )
            )
            await db.flush()
        assert isinstance(fk_sup.value.orig, ForeignKeyViolation)

    # Cross-tenant inv_stock_ledger composite FK rejected under tenant B
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_b)
        wh_b = await db.scalar(select(InvWarehouse).where(InvWarehouse.is_default.is_(True)))
        mem_b = await db.scalar(
            select(OrganizationMembership).where(OrganizationMembership.tenant_id == tenant_b)
        )
        prod_b = SalesProduct(
            tenant_id=tenant_b,
            sku=f"FKB-{suffix}",
            name="FK B Good",
            currency="USD",
            default_unit_price=Decimal("5.0000"),
        )
        sup_b = ProcSupplier(
            tenant_id=tenant_b,
            code=f"SUPB-{suffix[:5].upper()}",
            name="Supplier B",
            currency="USD",
        )
        db.add_all([prod_b, sup_b])
        await db.flush()
        po_b = ProcPurchaseOrder(
            tenant_id=tenant_b,
            po_number=f"PO-2026-X{suffix[:5]}",
            supplier_id=sup_b.id,
            warehouse_id=wh_b.id,
            creator_membership_id=mem_b.id,
            currency="USD",
        )
        db.add(po_b)
        await db.flush()
        po_line_b = ProcPurchaseOrderLine(
            tenant_id=tenant_b,
            purchase_order_id=po_b.id,
            product_id=prod_b.id,
            line_number=1,
            sku_snapshot=prod_b.sku,
            name_snapshot=prod_b.name,
            product_type_snapshot=ProductType.GOOD.value,
            unit_of_measure="unit",
            quantity=Decimal("10.0000"),
            unit_cost=Decimal("5.0000"),
            line_total=Decimal("50.00"),
            currency="USD",
        )
        grn_b = ProcGoodsReceipt(
            tenant_id=tenant_b,
            grn_number=f"GRN-2026-B{suffix[:5]}",
            purchase_order_id=po_b.id,
            supplier_id=sup_b.id,
            warehouse_id=wh_b.id,
            receiver_membership_id=mem_b.id,
            received_date=date(2026, 12, 15),
        )
        db.add_all([po_line_b, grn_b])
        await db.flush()
        with pytest.raises(IntegrityError) as fk_ldg:
            db.add(
                ProcGoodsReceiptLine(
                    tenant_id=tenant_b,
                    goods_receipt_id=grn_b.id,
                    po_line_id=po_line_b.id,
                    product_id=prod_b.id,
                    line_number=1,
                    sku_snapshot=prod_b.sku,
                    name_snapshot=prod_b.name,
                    unit_of_measure="unit",
                    quantity_received=Decimal("1.0000"),
                    unit_cost=Decimal("5.0000"),
                    currency="USD",
                    ledger_entry_id=ledger_a_id,
                )
            )
            await db.flush()
        assert isinstance(fk_ldg.value.orig, ForeignKeyViolation)

    # 2. CHECK constraints: WAC state consistency, PO line tolerance, service non-receivable
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_a)
        with pytest.raises(IntegrityError) as wac_chk:
            db.add(
                InvStockBalance(
                    tenant_id=tenant_a,
                    warehouse_id=wh_a_id,
                    product_id=prod_a_id,
                    wac_status=WacStatus.VALID.value,
                    wac_unit_cost=None,
                    cost_currency=None,
                )
            )
            await db.flush()
        assert isinstance(wac_chk.value.orig, CheckViolation)

    async with factory.begin() as db:
        await set_tenant_context(db, tenant_a)
        with pytest.raises(IntegrityError) as tol_chk:
            db.add(
                ProcPurchaseOrderLine(
                    tenant_id=tenant_a,
                    purchase_order_id=po_a_id,
                    product_id=prod_a_id,
                    line_number=2,
                    sku_snapshot=f"FKP-{suffix}",
                    name_snapshot="FK Good",
                    product_type_snapshot=ProductType.GOOD.value,
                    unit_of_measure="unit",
                    quantity=Decimal("10.0000"),
                    received_qty=Decimal("11.0001"),
                    over_receipt_tolerance_pct=Decimal("10.00"),
                    unit_cost=Decimal("5.0000"),
                    line_total=Decimal("50.00"),
                    currency="USD",
                )
            )
            await db.flush()
        assert isinstance(tol_chk.value.orig, CheckViolation)

    async with factory.begin() as db:
        await set_tenant_context(db, tenant_a)
        with pytest.raises(IntegrityError) as svc_chk:
            db.add(
                ProcPurchaseOrderLine(
                    tenant_id=tenant_a,
                    purchase_order_id=po_a_id,
                    product_id=svc_a_id,
                    line_number=3,
                    sku_snapshot=f"FKS-{suffix}",
                    name_snapshot="FK Service",
                    product_type_snapshot=ProductType.SERVICE.value,
                    unit_of_measure="unit",
                    quantity=Decimal("1.0000"),
                    received_qty=Decimal("1.0000"),
                    unit_cost=Decimal("50.0000"),
                    line_total=Decimal("50.00"),
                    currency="USD",
                )
            )
            await db.flush()
        assert isinstance(svc_chk.value.orig, CheckViolation)

    # 3. Duplicate po_line_id within same GRN rejected by UNIQUE constraint
    async with factory.begin() as db:
        await set_tenant_context(db, tenant_a)
        grn_a = ProcGoodsReceipt(
            tenant_id=tenant_a,
            grn_number=f"GRN-2026-A{suffix[:5]}",
            purchase_order_id=po_a_id,
            supplier_id=sup_a_id,
            warehouse_id=wh_a_id,
            receiver_membership_id=mem_a.id,
            received_date=date(2026, 12, 15),
        )
        db.add(grn_a)
        await db.flush()
        db.add(
            ProcGoodsReceiptLine(
                tenant_id=tenant_a,
                goods_receipt_id=grn_a.id,
                po_line_id=po_line_a_id,
                product_id=prod_a_id,
                line_number=1,
                sku_snapshot=f"FKP-{suffix}",
                name_snapshot="FK Good",
                unit_of_measure="unit",
                quantity_received=Decimal("2.0000"),
                unit_cost=Decimal("5.0000"),
                currency="USD",
            )
        )
        await db.flush()
        with pytest.raises(IntegrityError) as dup_po_ln:
            db.add(
                ProcGoodsReceiptLine(
                    tenant_id=tenant_a,
                    goods_receipt_id=grn_a.id,
                    po_line_id=po_line_a_id,
                    product_id=prod_a_id,
                    line_number=2,
                    sku_snapshot=f"FKP-{suffix}",
                    name_snapshot="FK Good",
                    unit_of_measure="unit",
                    quantity_received=Decimal("1.0000"),
                    unit_cost=Decimal("5.0000"),
                    currency="USD",
                )
            )
            await db.flush()
        assert isinstance(dup_po_ln.value.orig, UniqueViolation)
