"""Tests for Phase 3D-2a Inventory-to-GL posting, cutover, and amendments A1-A9."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from app.common.models import Base
from app.core.database import get_db_session
from app.core.exceptions import AppError, ConflictError
from app.core.security import require_csrf_protection
from app.main import create_app
from app.modules.authentication.dependencies import (
    TenantPrincipalContext,
    require_active_organization,
)
from app.modules.finance.coa_service import initialize_finance, list_accounts
from app.modules.finance.journals_service import (
    create_journal_entry,
    delete_journal_entry,
    update_journal_entry,
)
from app.modules.finance.models import FinJournalEntry, FinJournalLine
from app.modules.finance.periods_service import create_fiscal_year
from app.modules.finance.posting_service import post_journal_entry, reverse_journal_entry
from app.modules.finance.schemas import (
    FinanceInitializeRequest,
    FiscalYearCreate,
    JournalEntryCreate,
    JournalEntryUpdate,
    JournalLineInput,
    JournalPostRequest,
    JournalReverseRequest,
)
from app.modules.inventory.models import (
    InvStockBalance,
    InvStockLedger,
    InvWarehouse,
    StockMovementType,
)
from app.modules.inventory.schemas import (
    StockAdjustmentCreate,
    StockTransferCreate,
    StockTransferLineInput,
)
from app.modules.inventory.stock_service import create_stock_adjustment
from app.modules.inventory.transfers_service import (
    cancel_transfer,
    create_transfer,
    dispatch_transfer,
    receive_transfer,
)
from app.modules.inventory_gl import models as _inv_gl_models  # noqa: F401
from app.modules.inventory_gl.models import InvGlOpeningGrnLine, OpeningGrnLineStatus
from app.modules.inventory_gl.posting import org_today
from app.modules.inventory_gl.schemas import InventoryGlActivateRequest, OpeningGrnLineInput
from app.modules.inventory_gl.service import (
    activate_inventory_gl,
    get_cutover_preview,
    get_inventory_control_reconciliation,
)
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.organizations.schemas import OrganizationSettingUpdate
from app.modules.organizations.service import update_organization_settings
from app.modules.procurement.models import ProcSupplier
from app.modules.procurement.orders_service import approve_purchase_order, create_purchase_order
from app.modules.procurement.receipts_service import (
    create_goods_receipt,
    post_goods_receipt,
    reverse_goods_receipt,
)
from app.modules.procurement.schemas import (
    GoodsReceiptCreate,
    GoodsReceiptLineInput,
    GoodsReceiptReversalLineInput,
    GoodsReceiptReverseRequest,
    ProcurementVersionActionRequest,
    PurchaseOrderCreate,
    PurchaseOrderLineInput,
)
from app.modules.rbac.catalog import ALL_PERMISSIONS
from app.modules.sales.models import ProductType, SalesProduct
from app.modules.users.models import OrganizationMembership, User
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

_CREATED_ENGINES: list[AsyncEngine] = []


@pytest_asyncio.fixture(autouse=True)
async def _dispose_inv_gl_test_engines() -> AsyncIterator[None]:
    """Dispose every SQLite async engine created in this test so aiosqlite threads exit cleanly."""
    try:
        yield
    finally:
        while _CREATED_ENGINES:
            eng = _CREATED_ENGINES.pop()
            await eng.dispose()


async def _make_env(
    *, currency: str = "INR", timezone: str = "UTC", init_gl: bool = True
) -> tuple[
    async_sessionmaker[AsyncSession],
    TenantPrincipalContext,
    Organization,
    OrganizationSetting,
    InvWarehouse,
    InvWarehouse,
    SalesProduct,
    ProcSupplier,
    dict[str, uuid.UUID],
]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    _CREATED_ENGINES.append(engine)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    today = datetime.now(UTC).date()
    async with factory.begin() as db:
        u = User(id=uuid.uuid4(), email="invgl@test.local", password_hash="$x")
        org = Organization(id=uuid.uuid4(), name="InvGL Org", slug=f"invgl-{uuid.uuid4().hex[:6]}")
        db.add_all([u, org])
        await db.flush()
        settings = OrganizationSetting(
            tenant_id=org.id,
            default_currency=currency,
            timezone=timezone,
            allow_self_approval_procurement=True,
            allow_self_posting_journal=True,
        )
        m = OrganizationMembership(tenant_id=org.id, user_id=u.id, status="active")
        wh1 = InvWarehouse(tenant_id=org.id, code="MAIN", name="Main", is_default=True)
        wh2 = InvWarehouse(tenant_id=org.id, code="WEST", name="West", is_default=False)
        prod = SalesProduct(
            tenant_id=org.id,
            sku="WIDGET-01",
            name="Widget 01",
            product_type=ProductType.GOOD.value,
            unit_of_measure="unit",
            currency=currency,
            default_unit_price=Decimal("100.00"),
        )
        sup = ProcSupplier(
            tenant_id=org.id, code="SUP-1", name="Supplier 1", currency=currency, is_active=True
        )
        db.add_all([settings, m, wh1, wh2, prod, sup])
        await db.flush()

        principal = TenantPrincipalContext(
            user_id=u.id,
            email=u.email,
            session_id=uuid.uuid4(),
            active_organization_id=org.id,
            membership_id=m.id,
            permissions=frozenset(spec.code for spec in ALL_PERMISSIONS),
        )
        acct_by_code: dict[str, uuid.UUID] = {}
        if init_gl:
            await initialize_finance(
                db,
                principal=principal,
                payload=FinanceInitializeRequest(
                    functional_currency=currency,
                    fiscal_year_start_month=1,
                    initial_fiscal_year_start_year=today.year,
                ),
                idempotency_key=f"gl-init-{org.id}",
            )
            accts = (await list_accounts(db, principal=principal, limit=100)).items
            acct_by_code = {a.code: a.id for a in accts}
    return factory, principal, org, settings, wh1, wh2, prod, sup, acct_by_code


async def _create_and_post_grn(
    db: AsyncSession,
    principal: TenantPrincipalContext,
    sup: ProcSupplier,
    wh: InvWarehouse,
    prod: SalesProduct,
    *,
    qty: Decimal,
    unit_cost: Decimal,
    received_date: date | None = None,
    currency: str = "INR",
):
    po = await create_purchase_order(
        db,
        principal=principal,
        payload=PurchaseOrderCreate(
            supplier_id=sup.id,
            warehouse_id=wh.id,
            currency=currency,
            lines=[
                PurchaseOrderLineInput(
                    product_id=prod.id, quantity=qty, unit_cost=unit_cost, discount_pct=Decimal("0")
                )
            ],
        ),
        idempotency_key=str(uuid.uuid4()),
    )
    po = await approve_purchase_order(
        db,
        principal=principal,
        po_id=po.id,
        payload=ProcurementVersionActionRequest(expected_version=po.version),
        idempotency_key=str(uuid.uuid4()),
    )
    grn = await create_goods_receipt(
        db,
        principal=principal,
        payload=GoodsReceiptCreate(
            purchase_order_id=po.id,
            received_date=received_date or datetime.now(UTC).date(),
            lines=[GoodsReceiptLineInput(po_line_id=po.lines[0].id, quantity_received=qty)],
        ),
        idempotency_key=str(uuid.uuid4()),
    )
    grn = await post_goods_receipt(
        db,
        principal=principal,
        grn_id=grn.id,
        payload=ProcurementVersionActionRequest(expected_version=grn.version),
        idempotency_key=str(uuid.uuid4()),
    )
    return po, grn


@pytest.mark.asyncio
async def test_pre_cutover_org_unchanged_zero_gl_journals() -> None:
    factory, p, org, _s, wh1, _wh2, prod, sup, _accts = await _make_env()
    async with factory.begin() as db:
        await create_stock_adjustment(
            db,
            principal=p,
            payload=StockAdjustmentCreate(
                warehouse_id=wh1.id,
                product_id=prod.id,
                movement_type="opening_balance",
                quantity=Decimal("5.0000"),
                unit_cost=Decimal("100.0000"),
                reason="pre-cutover",
            ),
            idempotency_key=str(uuid.uuid4()),
        )
        await _create_and_post_grn(
            db, p, sup, wh1, prod, qty=Decimal("2.0000"), unit_cost=Decimal("120.0000")
        )
        je_count = len(
            (
                await db.execute(
                    select(FinJournalEntry).where(FinJournalEntry.tenant_id == org.id)
                )
            )
            .scalars()
            .all()
        )
        assert je_count == 0
        ledgers = list(
            (
                await db.execute(
                    select(InvStockLedger).where(InvStockLedger.tenant_id == org.id)
                )
            )
            .scalars()
            .all()
        )
        assert all(not r.is_post_cutover and r.value_delta is None for r in ledgers)


@pytest.mark.asyncio
async def test_activation_a1_delta_a3_date_a4_blockers_a6_grn_a9_replay() -> None:
    factory, p, org, settings, wh1, wh2, prod, sup, accts = await _make_env(timezone="Asia/Kolkata")
    today_org = org_today(settings)

    async with factory.begin() as db:
        # Pre-cutover: GRN1 10 @ 100 (opening_seeded) + GRN2 5 @ 100 (legacy_unposted)
        _, grn1 = await _create_and_post_grn(
            db, p, sup, wh1, prod, qty=Decimal("10.0000"), unit_cost=Decimal("100.0000")
        )
        _, grn2 = await _create_and_post_grn(
            db, p, sup, wh1, prod, qty=Decimal("5.0000"), unit_cost=Decimal("100.0000")
        )
        # Pre-cutover manual JE on 1300 = Dr 300.00 / Cr 3300 300.00 (A1 delta must be 1200.00!)
        je_m = await create_journal_entry(
            db,
            principal=p,
            payload=JournalEntryCreate(
                posting_date=today_org,
                description="Pre-cutover manual 1300",
                lines=[
                    JournalLineInput(account_id=accts["1300"], debit_amount=Decimal("300.00")),
                    JournalLineInput(account_id=accts["3300"], credit_amount=Decimal("300.00")),
                ],
            ),
            idempotency_key=str(uuid.uuid4()),
        )
        await post_journal_entry(
            db,
            principal=p,
            entry_id=je_m.id,
            payload=JournalPostRequest(expected_version=je_m.version),
            idempotency_key=str(uuid.uuid4()),
        )

        # A3: Past/future cutover_date rejected (422)
        with pytest.raises(AppError) as exc_dt:
            await activate_inventory_gl(
                db,
                principal=p,
                payload=InventoryGlActivateRequest(cutover_date=today_org - timedelta(days=1)),
                idempotency_key=str(uuid.uuid4()),
            )
        assert exc_dt.value.status_code == 422
        assert exc_dt.value.code == "invalid_cutover_date"

        # Preview checks A1 current/target/delta
        prev = await get_cutover_preview(db, principal=p)
        assert prev.can_activate is True
        assert prev.accounts["inventory"].current_gl_balance == Decimal("300.00")
        assert prev.accounts["inventory"].target_value == Decimal("1500.00")
        assert prev.accounts["inventory"].delta_amount == Decimal("1200.00")

        # Activate with GRN1 selected as opening_seeded (A6); GRN2 becomes legacy_unposted
        act_key = f"act-{uuid.uuid4()}"
        act_payload = InventoryGlActivateRequest(
            cutover_date=today_org,
            opening_grn_lines=[
                OpeningGrnLineInput(
                    grn_line_id=grn1.lines[0].id,
                    quantity=Decimal("10.0000"),
                    unit_cost=Decimal("100.0000"),
                )
            ],
        )
        res = await activate_inventory_gl(
            db, principal=p, payload=act_payload, idempotency_key=act_key
        )
        assert res.inventory_gl_enabled is True
        assert res.accounts["inventory"].delta_amount == Decimal("1200.00")
        assert res.accounts["grni"].target_value == Decimal("1000.00")
        assert res.opening_balance_equity_delta == Decimal("200.00")
        assert res.opening_grn_seeded_count == 1
        assert res.legacy_unposted_grn_count == 1

        # A9: Replay with same Idempotency-Key returns exact original result post-activation!
        replay = await activate_inventory_gl(
            db, principal=p, payload=act_payload, idempotency_key=act_key
        )
        assert replay.journal_entry_id == res.journal_entry_id
        assert replay.opening_grn_seeded_count == 1

        # A9: New key returns 409 already enabled
        with pytest.raises(AppError) as exc_dup:
            await activate_inventory_gl(
                db, principal=p, payload=act_payload, idempotency_key=str(uuid.uuid4())
            )
        assert exc_dup.value.status_code == 409
        assert exc_dup.value.code == "inventory_gl_already_enabled"

        # Verify A6 frozen classifications
        snaps = {
            r.grn_line_id: r
            for r in (
                await db.execute(
                    select(InvGlOpeningGrnLine).where(InvGlOpeningGrnLine.tenant_id == org.id)
                )
            )
            .scalars()
            .all()
        }
        assert snaps[grn1.lines[0].id].status == OpeningGrnLineStatus.OPENING_SEEDED.value
        assert snaps[grn2.lines[0].id].status == OpeningGrnLineStatus.LEGACY_UNPOSTED.value

        # A4: Enabling allow_negative_stock while active is blocked (409)
        with pytest.raises(ConflictError):
            await update_organization_settings(
                db,
                tenant_id=org.id,
                actor_user_id=p.user_id,
                actor_membership_id=p.membership_id,
                payload=OrganizationSettingUpdate(allow_negative_stock=True),
            )

        # A7: Manual JE targeting 1300/1310/2150 blocked while active
        for code in ("1300", "1310", "2150"):
            with pytest.raises(AppError) as exc_ctrl:
                await create_journal_entry(
                    db,
                    principal=p,
                    payload=JournalEntryCreate(
                        posting_date=today_org,
                        description=f"Forbidden manual {code}",
                        lines=[
                            JournalLineInput(account_id=accts[code], debit_amount=Decimal("10.00")),
                            JournalLineInput(
                                account_id=accts["5900"], credit_amount=Decimal("10.00")
                            ),
                        ],
                    ),
                    idempotency_key=str(uuid.uuid4()),
                )
            assert exc_ctrl.value.code == "controlled_account_manual_posting_blocked"

        # A7: Generic reverse/edit/delete of cutover system JE blocked
        assert res.journal_entry_id is not None
        cut_je = (
            await db.execute(
                select(FinJournalEntry).where(FinJournalEntry.id == res.journal_entry_id)
            )
        ).scalar_one()
        with pytest.raises(AppError) as exc_rev:
            await reverse_journal_entry(
                db,
                principal=p,
                entry_id=cut_je.id,
                payload=JournalReverseRequest(
                    expected_version=cut_je.version,
                    reversal_date=today_org,
                    reason="Should fail",
                ),
                idempotency_key=str(uuid.uuid4()),
            )
        assert exc_rev.value.code == "system_journal_immutable"
        with pytest.raises(AppError):
            await update_journal_entry(
                db,
                principal=p,
                entry_id=cut_je.id,
                payload=JournalEntryUpdate(expected_version=cut_je.version, description="hack"),
            )
        with pytest.raises(AppError):
            await delete_journal_entry(
                db, principal=p, entry_id=cut_je.id, expected_version=cut_je.version
            )

        # Post-cutover RTS on legacy_unposted GRN2 debits 5600 (NOT 2150!)
        grn2_after = await reverse_goods_receipt(
            db,
            principal=p,
            grn_id=grn2.id,
            payload=GoodsReceiptReverseRequest(
                expected_version=grn2.version,
                reason="Return legacy unposted",
                lines=[
                    GoodsReceiptReversalLineInput(
                        grn_line_id=grn2.lines[0].id, quantity_returned=Decimal("2.0000")
                    )
                ],
            ),
            idempotency_key=str(uuid.uuid4()),
        )
        assert len(grn2_after.reversals) == 1
        rts_je = (
            await db.execute(
                select(FinJournalEntry).where(
                    FinJournalEntry.source_type == "grn_reversal",
                    FinJournalEntry.source_id == grn2_after.reversals[0].id,
                )
            )
        ).scalar_one()
        rts_lines = list(
            (
                await db.execute(
                    select(FinJournalLine).where(FinJournalLine.journal_entry_id == rts_je.id)
                )
            )
            .scalars()
            .all()
        )
        assert any(
            ln.account_id == accts["5600"] and ln.debit_amount == Decimal("200.00")
            for ln in rts_lines
        )
        assert all(ln.account_id != accts["2150"] for ln in rts_lines)

        # Reconciliation on activation day matches 1300 & 1310 with 0.00 variance!
        recon = await get_inventory_control_reconciliation(
            db, principal=p, as_of_date=today_org
        )
        assert recon.is_reconciled is True
        assert recon.variance_on_hand == Decimal("0.00")
        assert recon.variance_in_transit == Decimal("0.00")
        assert recon.subledger_on_hand_value == Decimal("1300.00")


@pytest.mark.asyncio
async def test_a4_blockers_and_future_dated_journals() -> None:
    factory, p, org, settings, wh1, _wh2, prod, _sup, accts = await _make_env()
    today_org = org_today(settings)
    async with factory.begin() as db:
        # Uncosted adjustment creates incomplete WAC
        await create_stock_adjustment(
            db,
            principal=p,
            payload=StockAdjustmentCreate(
                warehouse_id=wh1.id,
                product_id=prod.id,
                movement_type="adjustment_in",
                quantity=Decimal("3.0000"),
                reason="uncosted",
            ),
            idempotency_key=str(uuid.uuid4()),
        )
        # Future-dated journal on 1300 (ensure covering FY exists across Dec 30/31 rollover)
        future_date = today_org + timedelta(days=2)
        if future_date.year != today_org.year:
            await create_fiscal_year(
                db,
                principal=p,
                payload=FiscalYearCreate(start_year=future_date.year),
                idempotency_key=f"fy-{future_date.year}-{org.id}",
            )
        je_fut = await create_journal_entry(
            db,
            principal=p,
            payload=JournalEntryCreate(
                posting_date=future_date,
                description="Future 1300",
                lines=[
                    JournalLineInput(account_id=accts["1300"], debit_amount=Decimal("50.00")),
                    JournalLineInput(account_id=accts["3300"], credit_amount=Decimal("50.00")),
                ],
            ),
            idempotency_key=str(uuid.uuid4()),
        )
        await post_journal_entry(
            db,
            principal=p,
            entry_id=je_fut.id,
            payload=JournalPostRequest(expected_version=je_fut.version),
            idempotency_key=str(uuid.uuid4()),
        )
        prev = await get_cutover_preview(db, principal=p)
        codes = {b.code for b in prev.blockers}
        assert "incomplete_wac_exists" in codes
        assert "future_dated_inventory_journals_exist" in codes
        assert prev.can_activate is False


@pytest.mark.asyncio
async def test_mixed_awkward_decimal_operations_tie_out_exact_zero_variance() -> None:
    factory, p, org, settings, wh1, wh2, prod, sup, accts = await _make_env()
    today_org = org_today(settings)

    async with factory.begin() as db:
        await activate_inventory_gl(
            db,
            principal=p,
            payload=InventoryGlActivateRequest(cutover_date=today_org),
            idempotency_key=str(uuid.uuid4()),
        )

        # Awkward decimal receipt #1: 3.3333 @ 10.1111
        _, grn1 = await _create_and_post_grn(
            db,
            p,
            sup,
            wh1,
            prod,
            qty=Decimal("3.3333"),
            unit_cost=Decimal("10.1111"),
            received_date=today_org,
        )
        # Awkward decimal receipt #2: 7.7777 @ 19.3337 (shifts WAC!)
        await _create_and_post_grn(
            db,
            p,
            sup,
            wh1,
            prod,
            qty=Decimal("7.7777"),
            unit_cost=Decimal("19.3337"),
            received_date=today_org,
        )
        # Adjustment in: 1.1111 @ 14.5555
        await create_stock_adjustment(
            db,
            principal=p,
            payload=StockAdjustmentCreate(
                warehouse_id=wh1.id,
                product_id=prod.id,
                movement_type="adjustment_in",
                quantity=Decimal("1.1111"),
                unit_cost=Decimal("14.5555"),
                reason="cycle count gain",
            ),
            idempotency_key=str(uuid.uuid4()),
        )
        # Transfer dispatch -> receive
        trf1 = await create_transfer(
            db,
            principal=p,
            payload=StockTransferCreate(
                source_warehouse_id=wh1.id,
                destination_warehouse_id=wh2.id,
                lines=[StockTransferLineInput(product_id=prod.id, quantity=Decimal("2.2222"))],
            ),
            idempotency_key=str(uuid.uuid4()),
        )
        trf1 = await dispatch_transfer(
            db,
            principal=p,
            transfer_id=trf1.id,
            expected_version=trf1.version,
            idempotency_key=str(uuid.uuid4()),
        )
        await receive_transfer(
            db,
            principal=p,
            transfer_id=trf1.id,
            expected_version=trf1.version,
            idempotency_key=str(uuid.uuid4()),
        )
        # Transfer dispatch -> CANCEL while in transit (TRANSFER_CANCEL_IN!)
        trf2 = await create_transfer(
            db,
            principal=p,
            payload=StockTransferCreate(
                source_warehouse_id=wh1.id,
                destination_warehouse_id=wh2.id,
                lines=[StockTransferLineInput(product_id=prod.id, quantity=Decimal("1.5000"))],
            ),
            idempotency_key=str(uuid.uuid4()),
        )
        trf2 = await dispatch_transfer(
            db,
            principal=p,
            transfer_id=trf2.id,
            expected_version=trf2.version,
            idempotency_key=str(uuid.uuid4()),
        )
        await cancel_transfer(
            db, principal=p, transfer_id=trf2.id, expected_version=trf2.version
        )
        # Verify TRANSFER_CANCEL_IN movement row exists
        cancel_row = await db.scalar(
            select(InvStockLedger).where(
                InvStockLedger.tenant_id == org.id,
                InvStockLedger.movement_type == StockMovementType.TRANSFER_CANCEL_IN.value,
            )
        )
        assert cancel_row is not None

        # RTS where commercial cost (10.1111) != blended WAC -> posts diff to 5150 PPV!
        await reverse_goods_receipt(
            db,
            principal=p,
            grn_id=grn1.id,
            payload=GoodsReceiptReverseRequest(
                expected_version=grn1.version,
                reason="Damaged awkward decimal batch",
                lines=[
                    GoodsReceiptReversalLineInput(
                        grn_line_id=grn1.lines[0].id, quantity_returned=Decimal("1.3333")
                    )
                ],
            ),
            idempotency_key=str(uuid.uuid4()),
        )
        ppv_lines = list(
            (
                await db.execute(
                    select(FinJournalLine).where(
                        FinJournalLine.tenant_id == org.id,
                        FinJournalLine.account_id == accts["5150"],
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(ppv_lines) == 1

        # Adjustment out
        await create_stock_adjustment(
            db,
            principal=p,
            payload=StockAdjustmentCreate(
                warehouse_id=wh2.id,
                product_id=prod.id,
                movement_type="adjustment_out",
                quantity=Decimal("0.5000"),
                reason="scrap",
            ),
            idempotency_key=str(uuid.uuid4()),
        )

        # Final as-of reconciliation MUST be exact 0.00 variance on BOTH 1300 and 1310!
        recon = await get_inventory_control_reconciliation(
            db, principal=p, as_of_date=today_org
        )
        assert recon.valuation_complete is True
        assert recon.variance_on_hand == Decimal("0.00")
        assert recon.variance_in_transit == Decimal("0.00")
        assert recon.is_reconciled is True
        # Double-check against live inv_stock_balances valuation sum
        live_bals = list(
            (
                await db.execute(
                    select(InvStockBalance).where(
                        InvStockBalance.tenant_id == org.id,
                        InvStockBalance.on_hand_qty > Decimal("0"),
                    )
                )
            )
            .scalars()
            .all()
        )
        live_sum = sum(
            (
                (b.on_hand_qty * b.wac_unit_cost).quantize(Decimal("0.01"))
                for b in live_bals
                if b.wac_unit_cost is not None
            ),
            Decimal("0.00"),
        )
        assert live_sum == recon.gl_on_hand_balance


@pytest.mark.asyncio
async def test_http_activate_persists_across_new_session() -> None:
    factory, p, org, settings, _wh1, _wh2, _prod, _sup, _accts = await _make_env()
    today_org = org_today(settings)
    app = create_app()

    async def _override_session():  # type: ignore[no-untyped-def]
        async with factory() as s:
            try:
                yield s
            except Exception:
                await s.rollback()
                raise

    async def _override_org() -> TenantPrincipalContext:
        return p

    async def _noop_csrf() -> None:
        return None

    app.dependency_overrides[get_db_session] = _override_session
    app.dependency_overrides[require_csrf_protection] = _noop_csrf
    app.dependency_overrides[require_active_organization] = _override_org

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            r = await client.post(
                "/api/v1/finance/inventory-gl/activate",
                json={"cutover_date": today_org.isoformat()},
                headers={"Idempotency-Key": "http-act-1"},
            )
            assert r.status_code == 200, r.text
            assert r.json()["inventory_gl_enabled"] is True

            # Verify persistence from a BRAND-NEW SQLAlchemy session!
            async with factory() as check_db:
                row = await check_db.scalar(
                    select(OrganizationSetting).where(OrganizationSetting.tenant_id == org.id)
                )
                assert row is not None and row.inventory_gl_enabled is True

            r_rec = await client.get(
                "/api/v1/finance/reconciliation/inventory-control",
                params={"as_of_date": today_org.isoformat()},
            )
            assert r_rec.status_code == 200, r_rec.text
            assert r_rec.json()["is_reconciled"] is True
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_a1_zero_delta_activation_skips_journal() -> None:
    factory, p, org, settings, _wh1, _wh2, _prod, _sup, _accts = await _make_env()
    today_org = org_today(settings)
    async with factory.begin() as db:
        res = await activate_inventory_gl(
            db,
            principal=p,
            payload=InventoryGlActivateRequest(cutover_date=today_org),
            idempotency_key=str(uuid.uuid4()),
        )
        assert res.inventory_gl_enabled is True
        assert res.journal_entry_id is None
        je_count = len(
            (
                await db.execute(
                    select(FinJournalEntry).where(FinJournalEntry.tenant_id == org.id)
                )
            )
            .scalars()
            .all()
        )
        assert je_count == 0


@pytest.mark.asyncio
async def test_a3_future_cutover_date_rejected() -> None:
    factory, p, _org, settings, _wh1, _wh2, _prod, _sup, _accts = await _make_env()
    today_org = org_today(settings)
    async with factory.begin() as db:
        with pytest.raises(AppError) as exc:
            await activate_inventory_gl(
                db,
                principal=p,
                payload=InventoryGlActivateRequest(cutover_date=today_org + timedelta(days=1)),
                idempotency_key=str(uuid.uuid4()),
            )
        assert exc.value.status_code == 422
        assert exc.value.code == "invalid_cutover_date"


@pytest.mark.asyncio
async def test_a4_all_cutover_blockers() -> None:
    factory, p, org, settings, wh1, wh2, prod, sup, _accts = await _make_env(currency="INR")
    async with factory.begin() as db:
        # 1. allow_negative_stock=True + negative balance
        s_row = await db.scalar(
            select(OrganizationSetting).where(OrganizationSetting.tenant_id == org.id)
        )
        assert s_row is not None
        s_row.allow_negative_stock = True
        db.add(
            InvStockBalance(
                tenant_id=org.id,
                warehouse_id=wh1.id,
                product_id=prod.id,
                on_hand_qty=Decimal("-2.0000"),
                reserved_qty=Decimal("0.0000"),
                wac_status="uninitialized",
            )
        )
        # 2. Positive balance with non-functional currency (USD on INR org)
        prod_usd = SalesProduct(
            tenant_id=org.id,
            sku="USD-ITEM",
            name="USD Item",
            product_type=ProductType.GOOD.value,
            unit_of_measure="unit",
            currency="USD",
            default_unit_price=Decimal("10.00"),
        )
        db.add(prod_usd)
        await db.flush()
        db.add(
            InvStockBalance(
                tenant_id=org.id,
                warehouse_id=wh1.id,
                product_id=prod_usd.id,
                on_hand_qty=Decimal("1.0000"),
                reserved_qty=Decimal("0.0000"),
                wac_unit_cost=Decimal("10.0000"),
                cost_currency="USD",
                wac_status="valid",
            )
        )
        # 3. Uncosted in-transit transfer
        prod_it = SalesProduct(
            tenant_id=org.id,
            sku="IT-NOCO",
            name="IT No Cost",
            product_type=ProductType.GOOD.value,
            unit_of_measure="unit",
            currency="INR",
            default_unit_price=Decimal("10.00"),
        )
        db.add(prod_it)
        await db.flush()
        await create_stock_adjustment(
            db,
            principal=p,
            payload=StockAdjustmentCreate(
                warehouse_id=wh1.id,
                product_id=prod_it.id,
                movement_type="adjustment_in",
                quantity=Decimal("2.0000"),
                reason="uncosted stock",
            ),
            idempotency_key=str(uuid.uuid4()),
        )
        trf = await create_transfer(
            db,
            principal=p,
            payload=StockTransferCreate(
                source_warehouse_id=wh1.id,
                destination_warehouse_id=wh2.id,
                lines=[StockTransferLineInput(product_id=prod_it.id, quantity=Decimal("1.0000"))],
            ),
            idempotency_key=str(uuid.uuid4()),
        )
        await dispatch_transfer(
            db,
            principal=p,
            transfer_id=trf.id,
            expected_version=trf.version,
            idempotency_key=str(uuid.uuid4()),
        )
        # 4. Open pre-cutover GRN in non-functional currency
        sup_usd = ProcSupplier(
            tenant_id=org.id, code="SUP-USD", name="USD Supplier", currency="USD", is_active=True
        )
        db.add(sup_usd)
        await db.flush()
        await _create_and_post_grn(
            db,
            p,
            sup_usd,
            wh2,
            prod_usd,
            qty=Decimal("1.0000"),
            unit_cost=Decimal("10.0000"),
            currency="USD",
        )

        prev = await get_cutover_preview(db, principal=p)
        codes = {b.code for b in prev.blockers}
        assert "negative_stock_enabled" in codes
        assert "negative_balance_exists" in codes
        assert "incomplete_wac_exists" in codes
        assert "currency_mismatch_functional_gl" in codes
        assert "in_transit_missing_cost" in codes
        assert prev.can_activate is False


@pytest.mark.asyncio
async def test_a5_zero_amount_journal_skipped() -> None:
    factory, p, org, settings, wh1, _wh2, prod, _sup, _accts = await _make_env()
    today_org = org_today(settings)
    async with factory.begin() as db:
        await activate_inventory_gl(
            db,
            principal=p,
            payload=InventoryGlActivateRequest(cutover_date=today_org),
            idempotency_key=str(uuid.uuid4()),
        )
        res = await create_stock_adjustment(
            db,
            principal=p,
            payload=StockAdjustmentCreate(
                warehouse_id=wh1.id,
                product_id=prod.id,
                movement_type="opening_balance",
                quantity=Decimal("5.0000"),
                unit_cost=Decimal("0.0000"),
                reason="zero cost sample",
            ),
            idempotency_key=str(uuid.uuid4()),
        )
        saved_ledger = await db.scalar(
            select(InvStockLedger).where(InvStockLedger.id == res.ledger_entry.id)
        )
        assert saved_ledger is not None and saved_ledger.is_post_cutover is True
        je_count = len(
            (
                await db.execute(
                    select(FinJournalEntry).where(FinJournalEntry.tenant_id == org.id)
                )
            )
            .scalars()
            .all()
        )
        assert je_count == 0


@pytest.mark.asyncio
async def test_a5_randomized_mixed_operations_tie_out_exact_zero_variance() -> None:
    import random

    rng = random.Random(20261222)  # noqa: S311
    factory, p, org, settings, wh1, wh2, prod, sup, _accts = await _make_env()
    today_org = org_today(settings)

    async with factory.begin() as db:
        await activate_inventory_gl(
            db,
            principal=p,
            payload=InventoryGlActivateRequest(cutover_date=today_org),
            idempotency_key=str(uuid.uuid4()),
        )
        open_grns: list[tuple[uuid.UUID, uuid.UUID, int, Decimal]] = []
        in_transit: list[tuple[uuid.UUID, int]] = []

        for step in range(30):
            op = rng.choice(
                [
                    "receipt",
                    "receipt",
                    "adj_in",
                    "adj_out",
                    "rts",
                    "trf_disp",
                    "trf_recv",
                    "trf_cncl",
                ]
            )
            qty = Decimal(str(round(rng.uniform(0.5, 4.5), 4)))
            cost = Decimal(str(round(rng.uniform(7.1111, 29.9997), 4)))
            if op == "receipt" or step < 3:
                _, g = await _create_and_post_grn(db, p, sup, wh1, prod, qty=qty, unit_cost=cost)
                open_grns.append((g.id, g.lines[0].id, g.version, qty))
            elif op == "adj_in":
                await create_stock_adjustment(
                    db,
                    principal=p,
                    payload=StockAdjustmentCreate(
                        warehouse_id=rng.choice([wh1.id, wh2.id]),
                        product_id=prod.id,
                        movement_type="adjustment_in",
                        quantity=qty,
                        unit_cost=cost,
                        reason=f"rng in {step}",
                    ),
                    idempotency_key=str(uuid.uuid4()),
                )
            elif op == "adj_out":
                bal = await db.scalar(
                    select(InvStockBalance).where(
                        InvStockBalance.tenant_id == org.id,
                        InvStockBalance.warehouse_id == wh1.id,
                        InvStockBalance.product_id == prod.id,
                    )
                )
                if bal is not None and bal.on_hand_qty > Decimal("1.0000"):
                    out_q = min(qty, bal.on_hand_qty - Decimal("0.2500"))
                    await create_stock_adjustment(
                        db,
                        principal=p,
                        payload=StockAdjustmentCreate(
                            warehouse_id=wh1.id,
                            product_id=prod.id,
                            movement_type="adjustment_out",
                            quantity=out_q,
                            reason=f"rng out {step}",
                        ),
                        idempotency_key=str(uuid.uuid4()),
                    )
            elif op == "rts" and open_grns:
                gid, glid, gver, gqty = open_grns.pop(0)
                bal = await db.scalar(
                    select(InvStockBalance).where(
                        InvStockBalance.tenant_id == org.id,
                        InvStockBalance.warehouse_id == wh1.id,
                        InvStockBalance.product_id == prod.id,
                    )
                )
                if bal is not None and bal.on_hand_qty > Decimal("0.5000"):
                    ret_q = min(gqty, bal.on_hand_qty - Decimal("0.1000"))
                    await reverse_goods_receipt(
                        db,
                        principal=p,
                        grn_id=gid,
                        payload=GoodsReceiptReverseRequest(
                            expected_version=gver,
                            reason=f"rng rts {step}",
                            lines=[
                                GoodsReceiptReversalLineInput(
                                    grn_line_id=glid, quantity_returned=ret_q
                                )
                            ],
                        ),
                        idempotency_key=str(uuid.uuid4()),
                    )
            elif op == "trf_disp":
                bal = await db.scalar(
                    select(InvStockBalance).where(
                        InvStockBalance.tenant_id == org.id,
                        InvStockBalance.warehouse_id == wh1.id,
                        InvStockBalance.product_id == prod.id,
                    )
                )
                if bal is not None and bal.on_hand_qty > Decimal("1.0000"):
                    tq = min(qty, bal.on_hand_qty - Decimal("0.2500"))
                    trf = await create_transfer(
                        db,
                        principal=p,
                        payload=StockTransferCreate(
                            source_warehouse_id=wh1.id,
                            destination_warehouse_id=wh2.id,
                            lines=[StockTransferLineInput(product_id=prod.id, quantity=tq)],
                        ),
                        idempotency_key=str(uuid.uuid4()),
                    )
                    trf = await dispatch_transfer(
                        db,
                        principal=p,
                        transfer_id=trf.id,
                        expected_version=trf.version,
                        idempotency_key=str(uuid.uuid4()),
                    )
                    in_transit.append((trf.id, trf.version))
            elif op == "trf_recv" and in_transit:
                tid, tver = in_transit.pop(0)
                await receive_transfer(
                    db,
                    principal=p,
                    transfer_id=tid,
                    expected_version=tver,
                    idempotency_key=str(uuid.uuid4()),
                )
            elif op == "trf_cncl" and in_transit:
                tid, tver = in_transit.pop(0)
                await cancel_transfer(db, principal=p, transfer_id=tid, expected_version=tver)

        recon = await get_inventory_control_reconciliation(
            db, principal=p, as_of_date=today_org
        )
        assert recon.valuation_complete is True
        assert recon.variance_on_hand == Decimal("0.00")
        assert recon.variance_in_transit == Decimal("0.00")
        assert recon.is_reconciled is True


def test_a8_migration_0019_strictly_2a_only() -> None:
    from pathlib import Path

    mig_path = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "versions"
        / "20261222_0019_inventory_gl_cutover.py"
    )
    src = mig_path.read_text(encoding="utf-8")
    for forbidden in (
        "ap_allow_self_issue_bill",
        "ap_bills",
        "ap_bill_lines",
        "blocked_itc",
        "rcm_output",
        "2341",
        "5650",
    ):
        assert forbidden not in src, f"Migration 0019 must not include 3D-2b item: {forbidden}"


@pytest.mark.asyncio
async def test_closed_period_and_invalid_mapping_roll_back_stock() -> None:
    factory, p, org, settings, wh1, _wh2, prod, _sup, accts = await _make_env()
    today_org = org_today(settings)
    async with factory.begin() as db:
        await activate_inventory_gl(
            db,
            principal=p,
            payload=InventoryGlActivateRequest(cutover_date=today_org),
            idempotency_key=str(uuid.uuid4()),
        )
        # Deactivate 1300 mapping -> adjustment must fail 409 & leave stock untouched
        s_row = await db.scalar(
            select(OrganizationSetting).where(OrganizationSetting.tenant_id == org.id)
        )
        assert s_row is not None
        s_row.inventory_account_id = accts["5900"]  # wrong type (expense instead of asset)
        await db.flush()
        with pytest.raises(AppError) as exc:
            await create_stock_adjustment(
                db,
                principal=p,
                payload=StockAdjustmentCreate(
                    warehouse_id=wh1.id,
                    product_id=prod.id,
                    movement_type="opening_balance",
                    quantity=Decimal("5.0000"),
                    unit_cost=Decimal("10.0000"),
                    reason="should fail mapping",
                ),
                idempotency_key=str(uuid.uuid4()),
            )
        assert exc.value.code == "invalid_account_mapping"
        ledgers = list(
            (
                await db.execute(
                    select(InvStockLedger).where(InvStockLedger.tenant_id == org.id)
                )
            )
            .scalars()
            .all()
        )
        assert len(ledgers) == 0


@pytest.mark.asyncio
async def test_controlled_accounts_inactive_allowed_and_active_reversal_blocked() -> None:
    """Prove inactive orgs allow manual/opening/reversal JEs on 1300/1310/2150; active blocks."""
    factory, p, _org, settings, _wh1, _wh2, _prod, _sup, accts = await _make_env()
    today_org = org_today(settings)

    async with factory.begin() as db:
        # 1. Inactive org: manual, opening_balance, and reversal all succeed on 1300/1310/2150.
        manual_ids: dict[str, tuple[uuid.UUID, int]] = {}
        for kind, code in (
            ("manual", "1300"),
            ("opening_balance", "1310"),
            ("manual", "2150"),
        ):
            je = await create_journal_entry(
                db,
                principal=p,
                payload=JournalEntryCreate(
                    entry_kind=kind,
                    posting_date=today_org,
                    description=f"Inactive {kind} {code}",
                    lines=[
                        JournalLineInput(account_id=accts[code], debit_amount=Decimal("25.00")),
                        JournalLineInput(account_id=accts["3300"], credit_amount=Decimal("25.00")),
                    ],
                ),
                idempotency_key=str(uuid.uuid4()),
            )
            je_p = await post_journal_entry(
                db,
                principal=p,
                entry_id=je.id,
                payload=JournalPostRequest(expected_version=je.version),
                idempotency_key=str(uuid.uuid4()),
            )
            manual_ids[code] = (je_p.id, je_p.version)

        # Reverse 1310 while still inactive -> MUST succeed
        je_1310_id, je_1310_ver = manual_ids["1310"]
        await reverse_journal_entry(
            db,
            principal=p,
            entry_id=je_1310_id,
            payload=JournalReverseRequest(
                expected_version=je_1310_ver,
                reversal_date=today_org,
                reason="Pre-cutover reversal OK",
            ),
            idempotency_key=str(uuid.uuid4()),
        )

        # Activate inventory GL (target 0 vs current 25/0/25 -> delta JE posts cleanly).
        await activate_inventory_gl(
            db,
            principal=p,
            payload=InventoryGlActivateRequest(cutover_date=today_org),
            idempotency_key=str(uuid.uuid4()),
        )

        # 2. Active org: opening_balance JE on 1300 blocked (409)
        with pytest.raises(AppError) as exc_ob:
            await create_journal_entry(
                db,
                principal=p,
                payload=JournalEntryCreate(
                    entry_kind="opening_balance",
                    posting_date=today_org,
                    description="Blocked post-cutover opening_balance",
                    lines=[
                        JournalLineInput(account_id=accts["1300"], debit_amount=Decimal("10.00")),
                        JournalLineInput(account_id=accts["3300"], credit_amount=Decimal("10.00")),
                    ],
                ),
                idempotency_key=str(uuid.uuid4()),
            )
        assert exc_ob.value.code == "controlled_account_manual_posting_blocked"

        # 3. Active org: reversing pre-cutover manual JE on 1300 or 2150 blocked (409)
        for code in ("1300", "2150"):
            jid, jver = manual_ids[code]
            with pytest.raises(AppError) as exc_rev:
                await reverse_journal_entry(
                    db,
                    principal=p,
                    entry_id=jid,
                    payload=JournalReverseRequest(
                        expected_version=jver,
                        reversal_date=today_org,
                        reason="Blocked post-cutover reversal",
                    ),
                    idempotency_key=str(uuid.uuid4()),
                )
            assert exc_rev.value.code == "controlled_account_manual_posting_blocked"


@pytest.mark.asyncio
async def test_missing_fiscal_period_leaves_documents_journals_and_numbering_unchanged() -> None:
    """Step 0.2: Missing fiscal period rejects with 409 and causes zero side effects."""
    from sqlalchemy import func

    factory, p, org, _settings, _wh1, _wh2, _prod, _sup, accts = await _make_env()
    missing_date = date(2099, 1, 15)
    async with factory.begin() as db:
        before_jes = await db.scalar(
            select(func.count()).select_from(FinJournalEntry).where(
                FinJournalEntry.tenant_id == org.id
            )
        )
        before_lines = await db.scalar(
            select(func.count()).select_from(FinJournalLine).where(
                FinJournalLine.tenant_id == org.id
            )
        )
        with pytest.raises(AppError) as exc_info:
            await create_journal_entry(
                db,
                principal=p,
                payload=JournalEntryCreate(
                    posting_date=missing_date,
                    description="No FY 2099",
                    lines=[
                        JournalLineInput(account_id=accts["5200"], debit_amount=Decimal("25.00")),
                        JournalLineInput(account_id=accts["1110"], credit_amount=Decimal("25.00")),
                    ],
                ),
                idempotency_key=str(uuid.uuid4()),
            )
        assert exc_info.value.status_code == 409
        assert exc_info.value.code == "fiscal_period_missing"
        assert exc_info.value.message == "No fiscal period covers posting date 2099-01-15."
        after_jes = await db.scalar(
            select(func.count()).select_from(FinJournalEntry).where(
                FinJournalEntry.tenant_id == org.id
            )
        )
        after_lines = await db.scalar(
            select(func.count()).select_from(FinJournalLine).where(
                FinJournalLine.tenant_id == org.id
            )
        )
        assert after_jes == before_jes == 0
        assert after_lines == before_lines == 0


def test_org_today_controlled_clock_year_and_leap_boundaries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Step 0.1/A4: Verify org_today for UTC and Asia/Kolkata on Dec 31, Jan 1, and leap Feb 29."""
    from app.modules.inventory_gl import posting as gl_posting

    class _FakeClock:
        current = datetime(2026, 12, 31, 20, 0, tzinfo=UTC)

        @classmethod
        def now(cls, tz: object = None) -> datetime:
            return cls.current if tz is None else cls.current.astimezone(tz)  # type: ignore[arg-type]

    monkeypatch.setattr(gl_posting, "datetime", _FakeClock)

    utc_settings = OrganizationSetting(tenant_id=uuid.uuid4(), timezone="UTC")
    ist_settings = OrganizationSetting(tenant_id=uuid.uuid4(), timezone="Asia/Kolkata")

    # 2026-12-31 20:00Z -> UTC: 2026-12-31, IST (+05:30): 2027-01-01
    _FakeClock.current = datetime(2026, 12, 31, 20, 0, tzinfo=UTC)
    assert org_today(utc_settings) == date(2026, 12, 31)
    assert org_today(ist_settings) == date(2027, 1, 1)

    # 2027-01-01 00:00Z -> both 2027-01-01
    _FakeClock.current = datetime(2027, 1, 1, 0, 0, tzinfo=UTC)
    assert org_today(utc_settings) == date(2027, 1, 1)
    assert org_today(ist_settings) == date(2027, 1, 1)

    # Leap year: 2028-02-28 20:00Z -> UTC: 2028-02-28, IST: 2028-02-29
    _FakeClock.current = datetime(2028, 2, 28, 20, 0, tzinfo=UTC)
    assert org_today(utc_settings) == date(2028, 2, 28)
    assert org_today(ist_settings) == date(2028, 2, 29)


