"""Live PostgreSQL tests for Phase 3D-2b AP RLS, triggers, races, HTTP persistence & backfill.

Executed only when RUN_LIVE_INFRA_TESTS=1 against an isolated PostgreSQL instance.
All runtime queries connect strictly as `app_runtime` (NOBYPASSRLS).
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from app.core.config import get_settings
from app.core.database import get_db_session, set_tenant_context
from app.core.db_target_guard import is_target_guard_required, verify_async_connection_target
from app.core.exceptions import AppError, ConflictError
from app.core.redis import close_redis_client
from app.core.security import require_csrf_protection
from app.main import create_app
from app.modules.ap.bills_service import (
    create_bill,
    post_bill,
)
from app.modules.ap.models import (
    ApBill,
    ApBillKind,
    ApCreditDebitNote,
    ApNoteReasonCode,
    ApNoteType,
    ApNumberSequence,
    ApStandaloneClassification,
)
from app.modules.ap.notes_service import create_ap_note, post_ap_note
from app.modules.ap.reconciliation_service import (
    get_ap_control_reconciliation,
    get_grni_control_reconciliation,
)
from app.modules.ap.schemas import (
    ApBillCreate,
    ApBillLineInput,
    ApNoteCreate,
    ApNoteLineInput,
    ApPostRequest,
)
from app.modules.audit.models import AuditLog
from app.modules.authentication.dependencies import (
    TenantPrincipalContext,
    require_active_organization,
)
from app.modules.finance.coa_service import initialize_finance, list_accounts
from app.modules.finance.models import FinAccount
from app.modules.finance.schemas import FinanceInitializeRequest
from app.modules.inventory.models import InvWarehouse
from app.modules.inventory_gl.posting import org_today
from app.modules.inventory_gl.schemas import InventoryGlActivateRequest
from app.modules.inventory_gl.service import (
    activate_inventory_gl,
    get_inventory_control_reconciliation,
)
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.procurement.models import (
    ProcGoodsReceipt,
    ProcGoodsReceiptReversalLine,
    ProcSupplier,
)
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
from app.modules.rbac.service import backfill_organization_rbac_3d2b
from app.modules.sales.models import ProductType, SalesProduct
from app.modules.users.models import OrganizationMembership, User
from app.scripts.backfill_ap_3d2b import backfill_ap_coa_accounts
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_INFRA_TESTS") != "1",
    reason="Set RUN_LIVE_INFRA_TESTS=1 to run live PostgreSQL 3D-2b AP tests.",
)


async def _wait_for_blocked_waiter(
    factory: async_sessionmaker[AsyncSession],
    *,
    baseline_waiting: int,
    max_wait_seconds: float = 5.0,
) -> None:
    """Wait deterministically via `pg_locks` until another session blocks on a row lock."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + max_wait_seconds
    while loop.time() < deadline:
        async with factory() as obs:
            waiting = int(
                (
                    await obs.scalar(
                        text(
                            "SELECT count(*) FROM pg_locks "
                            "WHERE NOT granted AND pid <> pg_backend_pid()"
                        )
                    )
                )
                or 0
            )
            if waiting > baseline_waiting:
                return
        await asyncio.sleep(0.02)
    raise AssertionError("Timed out waiting for blocked lock waiter in pg_locks.")


async def _bootstrap_ap_org(
    factory: async_sessionmaker[AsyncSession], *, slug_prefix: str
) -> dict[str, object]:
    today = datetime.now(UTC).date()
    async with factory.begin() as db:
        if is_target_guard_required():
            await verify_async_connection_target(await db.connection(), role_kind="runtime")
        org_id = uuid.uuid4()
        await set_tenant_context(db, org_id)
        u1 = User(
            id=uuid.uuid4(),
            email=f"{slug_prefix}-m-{uuid.uuid4().hex[:6]}@live.local",
            password_hash="$x",
            status="active",
            is_email_verified=True,
        )
        u2 = User(
            id=uuid.uuid4(),
            email=f"{slug_prefix}-c-{uuid.uuid4().hex[:6]}@live.local",
            password_hash="$x",
            status="active",
            is_email_verified=True,
        )
        org = Organization(
            id=org_id,
            name=f"Live AP {slug_prefix}",
            slug=f"{slug_prefix}-{uuid.uuid4().hex[:8]}",
            status="active",
        )
        db.add_all([u1, u2, org])
        await db.flush()
        settings = OrganizationSetting(
            tenant_id=org.id,
            default_currency="INR",
            timezone="UTC",
            allow_self_approval_procurement=True,
            allow_self_posting_journal=True,
            ap_allow_self_issue_bill=True,
        )
        m1 = OrganizationMembership(tenant_id=org.id, user_id=u1.id, status="active")
        m2 = OrganizationMembership(tenant_id=org.id, user_id=u2.id, status="active")
        wh = InvWarehouse(tenant_id=org.id, code="MAIN", name="Main", is_default=True)
        prod = SalesProduct(
            tenant_id=org.id,
            sku=f"AP-{uuid.uuid4().hex[:6]}",
            name="AP Widget",
            product_type=ProductType.GOOD.value,
            unit_of_measure="unit",
            currency="INR",
            default_unit_price=Decimal("100.00"),
        )
        sup = ProcSupplier(
            tenant_id=org.id,
            code=f"SUP-{uuid.uuid4().hex[:5]}",
            name="Live AP Supplier",
            currency="INR",
            is_active=True,
        )
        db.add_all([settings, m1, m2, wh, prod, sup])
        await db.flush()
        perms = frozenset(spec.code for spec in ALL_PERMISSIONS)
        maker = TenantPrincipalContext(
            user_id=u1.id,
            email=u1.email,
            session_id=uuid.uuid4(),
            active_organization_id=org.id,
            membership_id=m1.id,
            permissions=perms,
        )
        checker = TenantPrincipalContext(
            user_id=u2.id,
            email=u2.email,
            session_id=uuid.uuid4(),
            active_organization_id=org.id,
            membership_id=m2.id,
            permissions=perms,
        )
        await initialize_finance(
            db,
            principal=maker,
            payload=FinanceInitializeRequest(
                functional_currency="INR",
                fiscal_year_start_month=1,
                initial_fiscal_year_start_year=today.year,
            ),
            idempotency_key=f"init-ap-{org.id}",
        )
        accts = (await list_accounts(db, principal=maker, limit=200)).items
        acct_by_code = {a.code: a.id for a in accts}
        cutover = org_today(settings)
        await activate_inventory_gl(
            db,
            principal=maker,
            payload=InventoryGlActivateRequest(cutover_date=cutover),
            idempotency_key=f"act-ap-{org.id}",
        )
    return {
        "org_id": org_id,
        "maker": maker,
        "checker": checker,
        "wh": wh,
        "prod": prod,
        "sup": sup,
        "acct_by_code": acct_by_code,
        "today": cutover,
    }


async def _seed_po_and_grn(
    db: AsyncSession, env: dict[str, object], *, qty: Decimal, unit_cost: Decimal
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID]:
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    sup: ProcSupplier = env["sup"]  # type: ignore[assignment]
    wh: InvWarehouse = env["wh"]  # type: ignore[assignment]
    prod: SalesProduct = env["prod"]  # type: ignore[assignment]
    today = env["today"]
    po = await create_purchase_order(
        db,
        principal=maker,
        payload=PurchaseOrderCreate(
            supplier_id=sup.id,
            warehouse_id=wh.id,
            currency="INR",
            lines=[PurchaseOrderLineInput(product_id=prod.id, quantity=qty, unit_cost=unit_cost)],
        ),
        idempotency_key=f"po-{uuid.uuid4()}",
    )
    po = await approve_purchase_order(
        db,
        principal=maker,
        po_id=po.id,
        payload=ProcurementVersionActionRequest(expected_version=po.version),
        idempotency_key=f"po-app-{uuid.uuid4()}",
    )
    grn = await create_goods_receipt(
        db,
        principal=maker,
        payload=GoodsReceiptCreate(
            purchase_order_id=po.id,
            received_date=today,
            lines=[GoodsReceiptLineInput(po_line_id=po.lines[0].id, quantity_received=qty)],
        ),
        idempotency_key=f"grn-c-{uuid.uuid4()}",
    )
    grn = await post_goods_receipt(
        db,
        principal=maker,
        grn_id=grn.id,
        payload=ProcurementVersionActionRequest(expected_version=grn.version),
        idempotency_key=f"grn-p-{uuid.uuid4()}",
    )
    return po.id, po.lines[0].id, grn.id, grn.lines[0].id


@pytest.mark.asyncio
async def test_live_ap_rls_immutability_rollback_and_backfill() -> None:
    engine = create_async_engine(get_settings().sqlalchemy_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        env_a = await _bootstrap_ap_org(factory, slug_prefix="apa")
        env_b = await _bootstrap_ap_org(factory, slug_prefix="apb")
        org_a: uuid.UUID = env_a["org_id"]  # type: ignore[assignment]
        org_b: uuid.UUID = env_b["org_id"]  # type: ignore[assignment]
        maker_a: TenantPrincipalContext = env_a["maker"]  # type: ignore[assignment]
        sup_a: ProcSupplier = env_a["sup"]  # type: ignore[assignment]
        accts_a: dict[str, uuid.UUID] = env_a["acct_by_code"]  # type: ignore[assignment]
        today = env_a["today"]

        # 1. Create & post a bill and a debit note in Org A
        async with factory.begin() as db:
            await set_tenant_context(db, org_a)
            bill = await create_bill(
                db,
                principal=maker_a,
                payload=ApBillCreate(
                    bill_kind=ApBillKind.STANDALONE,
                    standalone_classification=ApStandaloneClassification.EXPENSE,
                    supplier_id=sup_a.id,
                    supplier_invoice_number="LIVE-IMM-1",
                    supplier_invoice_date=today,
                    posting_date=today,
                    due_date=today,
                    lines=[
                        ApBillLineInput(
                            debit_account_id=accts_a["5200"],
                            description="Expense",
                            quantity=Decimal("1.0000"),
                            unit_price=Decimal("200.0000"),
                        )
                    ],
                ),
                idempotency_key=f"imm-b-c-{uuid.uuid4()}",
            )
            bill = await post_bill(
                db,
                principal=maker_a,
                bill_id=bill.id,
                payload=ApPostRequest(expected_version=bill.version),
                idempotency_key=f"imm-b-p-{uuid.uuid4()}",
            )
            dn = await create_ap_note(
                db,
                principal=maker_a,
                payload=ApNoteCreate(
                    note_type=ApNoteType.DEBIT_NOTE,
                    original_bill_id=bill.id,
                    supplier_note_number="LIVE-DN-1",
                    supplier_note_date=today,
                    posting_date=today,
                    reason_code=ApNoteReasonCode.PRICE_CORRECTION,
                    lines=[
                        ApNoteLineInput(
                            original_bill_line_id=bill.lines[0].id,
                            offset_account_id=accts_a["5200"],
                            description="Rebate",
                            quantity=Decimal("1.0000"),
                            unit_price=Decimal("50.0000"),
                        )
                    ],
                ),
                idempotency_key=f"imm-n-c-{uuid.uuid4()}",
            )
            dn = await post_ap_note(
                db,
                principal=maker_a,
                note_id=dn.id,
                payload=ApPostRequest(expected_version=dn.version),
                idempotency_key=f"imm-n-p-{uuid.uuid4()}",
            )

        # 2. Cross-tenant RLS isolation: Org B sees zero rows from Org A
        async with factory.begin() as db:
            await set_tenant_context(db, org_b)
            assert (
                await db.scalar(
                    select(func.count(ApBill.id)).where(ApBill.tenant_id == org_a)
                )
                == 0
            )
            assert (
                await db.scalar(
                    select(func.count(ApCreditDebitNote.id)).where(
                        ApCreditDebitNote.tenant_id == org_a
                    )
                )
                == 0
            )

        # 3. Append-only immutability triggers block UPDATE/DELETE on posted docs & lines
        for stmt in (
            text("UPDATE ap_bills SET grand_total = 1 WHERE id = :id").bindparams(id=bill.id),
            text("DELETE FROM ap_bills WHERE id = :id").bindparams(id=bill.id),
            text("UPDATE ap_bill_lines SET taxable_amount = 1 WHERE bill_id = :id").bindparams(
                id=bill.id
            ),
            text("UPDATE ap_credit_debit_notes SET grand_total = 1 WHERE id = :id").bindparams(
                id=dn.id
            ),
            text(
                "UPDATE ap_credit_debit_note_lines SET taxable_amount = 1 WHERE note_id = :id"
            ).bindparams(id=dn.id),
        ):
            with pytest.raises(DBAPIError):
                async with factory.begin() as db:
                    await set_tenant_context(db, org_a)
                    await db.execute(stmt)

        # 4. Forced rollback leaves zero BILL sequence gaps
        async with factory.begin() as db:
            await set_tenant_context(db, org_a)
            before_seq = await db.scalar(
                select(ApNumberSequence.last_number).where(
                    ApNumberSequence.tenant_id == org_a,
                    ApNumberSequence.doc_type == "bill",
                )
            )
            rb_draft = await create_bill(
                db,
                principal=maker_a,
                payload=ApBillCreate(
                    bill_kind=ApBillKind.STANDALONE,
                    standalone_classification=ApStandaloneClassification.EXPENSE,
                    supplier_id=sup_a.id,
                    supplier_invoice_number="LIVE-RB-1",
                    supplier_invoice_date=today,
                    posting_date=today,
                    due_date=today,
                    lines=[
                        ApBillLineInput(
                            debit_account_id=accts_a["5200"],
                            description="Rollback bill",
                            quantity=Decimal("1.0000"),
                            unit_price=Decimal("40.0000"),
                        )
                    ],
                ),
                idempotency_key=f"rb-b-c-{uuid.uuid4()}",
            )
        with pytest.raises(RuntimeError, match="forced_rollback"):
            async with factory.begin() as db:
                await set_tenant_context(db, org_a)
                await post_bill(
                    db,
                    principal=maker_a,
                    bill_id=rb_draft.id,
                    payload=ApPostRequest(expected_version=rb_draft.version),
                    idempotency_key=f"rb-b-p-{uuid.uuid4()}",
                )
                raise RuntimeError("forced_rollback")
        async with factory.begin() as db:
            await set_tenant_context(db, org_a)
            after_seq = await db.scalar(
                select(ApNumberSequence.last_number).where(
                    ApNumberSequence.tenant_id == org_a,
                    ApNumberSequence.doc_type == "bill",
                )
            )
            assert after_seq == before_seq

        # 5. Backfill idempotency: running twice adds 0 accounts / 0 roles / 0 grants
        async with factory.begin() as db:
            await set_tenant_context(db, org_a)
            # First ensure 5650 & RBAC are already present after initialize_finance
            res1 = await backfill_organization_rbac_3d2b(db, tenant_id=org_a)
            added1, col1 = await backfill_ap_coa_accounts(db, tenant_id=org_a)
            res2 = await backfill_organization_rbac_3d2b(db, tenant_id=org_a)
            added2, col2 = await backfill_ap_coa_accounts(db, tenant_id=org_a)
            assert added1 == 0 and col1 == []
            assert added2 == 0 and col2 == []
            assert res2["grants_added"] == 0 and res2["roles_created"] == 0
            _ = res1
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_live_ap_concurrency_races_and_zero_variance_tie_out() -> None:
    """Deterministic concurrency: dup draft, double post, bill vs RTS, dup RTS settlement."""
    engine = create_async_engine(get_settings().sqlalchemy_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        env = await _bootstrap_ap_org(factory, slug_prefix="aprace")
        org_id: uuid.UUID = env["org_id"]  # type: ignore[assignment]
        maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
        sup: ProcSupplier = env["sup"]  # type: ignore[assignment]
        accts: dict[str, uuid.UUID] = env["acct_by_code"]  # type: ignore[assignment]
        today = env["today"]

        # 1. Concurrent duplicate supplier invoice drafts (case/whitespace normalized)
        async def _try_dup(raw_no: str) -> str:
            try:
                async with factory.begin() as db:
                    await set_tenant_context(db, org_id)
                    await create_bill(
                        db,
                        principal=maker,
                        payload=ApBillCreate(
                            bill_kind=ApBillKind.STANDALONE,
                            standalone_classification=ApStandaloneClassification.EXPENSE,
                            supplier_id=sup.id,
                            supplier_invoice_number=raw_no,
                            supplier_invoice_date=today,
                            posting_date=today,
                            due_date=today,
                            lines=[
                                ApBillLineInput(
                                    debit_account_id=accts["5200"],
                                    description="Dup race",
                                    quantity=Decimal("1.0000"),
                                    unit_price=Decimal("10.0000"),
                                )
                            ],
                        ),
                        idempotency_key=f"dup-{uuid.uuid4()}",
                    )
                return "ok"
            except AppError as exc:
                return f"err:{exc.code}"

        dup_res = await asyncio.gather(_try_dup("race-dup-1"), _try_dup("  RACE-DUP-1  "))
        assert sorted(dup_res) == ["err:duplicate_supplier_invoice", "ok"]

        # 2. Concurrent double post on the same bill (different idempotency keys)
        async with factory.begin() as db:
            await set_tenant_context(db, org_id)
            dbl = await create_bill(
                db,
                principal=maker,
                payload=ApBillCreate(
                    bill_kind=ApBillKind.STANDALONE,
                    standalone_classification=ApStandaloneClassification.EXPENSE,
                    supplier_id=sup.id,
                    supplier_invoice_number="RACE-DBL-POST",
                    supplier_invoice_date=today,
                    posting_date=today,
                    due_date=today,
                    lines=[
                        ApBillLineInput(
                            debit_account_id=accts["5200"],
                            description="Double post",
                            quantity=Decimal("1.0000"),
                            unit_price=Decimal("20.0000"),
                        )
                    ],
                ),
                idempotency_key=f"dbl-c-{uuid.uuid4()}",
            )

        async def _try_post() -> str:
            try:
                async with factory.begin() as db:
                    await set_tenant_context(db, org_id)
                    await post_bill(
                        db,
                        principal=maker,
                        bill_id=dbl.id,
                        payload=ApPostRequest(expected_version=dbl.version),
                        idempotency_key=f"dbl-p-{uuid.uuid4()}",
                    )
                return "posted"
            except (AppError, ConflictError):
                return "blocked"

        post_res = await asyncio.gather(_try_post(), _try_post())
        assert sorted(post_res) == ["blocked", "posted"]

        # 3. Deterministic barrier race: post_bill (6/10) vs RTS (6/10) on same GRN line!
        async with factory.begin() as db:
            await set_tenant_context(db, org_id)
            po_id, po_line_id, grn_id, grn_line_id = await _seed_po_and_grn(
                db, env, qty=Decimal("10.0000"), unit_cost=Decimal("50.0000")
            )
            race_bill = await create_bill(
                db,
                principal=maker,
                payload=ApBillCreate(
                    bill_kind=ApBillKind.PO_GRN,
                    supplier_id=sup.id,
                    purchase_order_id=po_id,
                    supplier_invoice_number="RACE-BILL-RTS",
                    supplier_invoice_date=today,
                    posting_date=today,
                    due_date=today,
                    lines=[
                        ApBillLineInput(
                            po_line_id=po_line_id,
                            grn_line_id=grn_line_id,
                            description="Race bill 6",
                            quantity=Decimal("6.0000"),
                            unit_price=Decimal("50.0000"),
                        )
                    ],
                ),
                idempotency_key=f"rbr-c-{uuid.uuid4()}",
            )
            grn_hdr = await db.scalar(select(ProcGoodsReceipt).where(ProcGoodsReceipt.id == grn_id))
            assert grn_hdr is not None

        async with factory() as obs:
            baseline_wait = int(
                (
                    await obs.scalar(
                        text(
                            "SELECT count(*) FROM pg_locks "
                            "WHERE NOT granted AND pid <> pg_backend_pid()"
                        )
                    )
                )
                or 0
            )

        holder_ready = asyncio.Event()
        release_holder = asyncio.Event()

        async def _hold_grn_and_bill() -> str:
            async with factory.begin() as db:
                await set_tenant_context(db, org_id)
                # Lock the PO root row (same first lock as post_bill & reverse_goods_receipt).
                await db.execute(
                    text("SELECT id FROM proc_purchase_orders WHERE id = :id FOR UPDATE"),
                    {"id": po_id},
                )
                holder_ready.set()
                await release_holder.wait()
                await post_bill(
                    db,
                    principal=maker,
                    bill_id=race_bill.id,
                    payload=ApPostRequest(expected_version=race_bill.version),
                    idempotency_key=f"rbr-p-{uuid.uuid4()}",
                )
            return "billed"

        async def _rts_waiter() -> str:
            await holder_ready.wait()
            try:
                async with factory.begin() as db:
                    await set_tenant_context(db, org_id)
                    await reverse_goods_receipt(
                        db,
                        principal=maker,
                        grn_id=grn_id,
                        payload=GoodsReceiptReverseRequest(
                            expected_version=grn_hdr.version,
                            reason="Concurrent RTS 6",
                            lines=[
                                GoodsReceiptReversalLineInput(
                                    grn_line_id=grn_line_id,
                                    quantity_returned=Decimal("6.0000"),
                                    return_attribution="auto",
                                )
                            ],
                        ),
                        idempotency_key=f"rbr-rts-{uuid.uuid4()}",
                    )
                return "rts_ok"
            except (AppError, ConflictError) as exc:
                return f"rts_err:{type(exc).__name__}"

        t_bill = asyncio.create_task(_hold_grn_and_bill())
        t_rts = asyncio.create_task(_rts_waiter())
        try:
            await _wait_for_blocked_waiter(factory, baseline_waiting=baseline_wait)
        finally:
            release_holder.set()
        b_out, r_out = await asyncio.wait_for(
            asyncio.gather(t_bill, t_rts), timeout=30.0
        )
        assert b_out == "billed"
        assert r_out == "rts_ok"  # Option 1 allocates 4 unbilled + 2 already_billed!

        # 4. Concurrent duplicate DNAP settlement on that billed RTS reversal line
        async with factory.begin() as db:
            await set_tenant_context(db, org_id)
            rl = await db.scalar(
                select(ProcGoodsReceiptReversalLine).where(
                    ProcGoodsReceiptReversalLine.grn_line_id == grn_line_id
                )
            )
            assert rl is not None and rl.billed_qty_returned == Decimal("2.0000")
            posted_b = await db.scalar(select(ApBill).where(ApBill.id == race_bill.id))
            assert posted_b is not None
            b_lines = list(
                (
                    await db.execute(
                        text("SELECT id FROM ap_bill_lines WHERE bill_id = :bid"),
                        {"bid": race_bill.id},
                    )
                )
                .scalars()
                .all()
            )
            dn1 = await create_ap_note(
                db,
                principal=maker,
                payload=ApNoteCreate(
                    note_type=ApNoteType.DEBIT_NOTE,
                    original_bill_id=race_bill.id,
                    supplier_note_number="DN-RACE-1",
                    supplier_note_date=today,
                    posting_date=today,
                    reason_code=ApNoteReasonCode.PURCHASE_RETURN,
                    lines=[
                        ApNoteLineInput(
                            original_bill_line_id=b_lines[0],
                            grn_reversal_line_id=rl.id,
                            is_quantity_settlement=True,
                            description="Settle 2",
                            quantity=Decimal("2.0000"),
                            unit_price=Decimal("50.0000"),
                        )
                    ],
                ),
                idempotency_key=f"dnr1-c-{uuid.uuid4()}",
            )
            dn2 = await create_ap_note(
                db,
                principal=maker,
                payload=ApNoteCreate(
                    note_type=ApNoteType.DEBIT_NOTE,
                    original_bill_id=race_bill.id,
                    supplier_note_number="DN-RACE-2",
                    supplier_note_date=today,
                    posting_date=today,
                    reason_code=ApNoteReasonCode.PURCHASE_RETURN,
                    lines=[
                        ApNoteLineInput(
                            original_bill_line_id=b_lines[0],
                            grn_reversal_line_id=rl.id,
                            is_quantity_settlement=True,
                            description="Settle 2 dup",
                            quantity=Decimal("2.0000"),
                            unit_price=Decimal("50.0000"),
                        )
                    ],
                ),
                idempotency_key=f"dnr2-c-{uuid.uuid4()}",
            )

        async def _try_post_dn(dn_id: uuid.UUID, ver: int) -> str:
            try:
                async with factory.begin() as db:
                    await set_tenant_context(db, org_id)
                    await post_ap_note(
                        db,
                        principal=maker,
                        note_id=dn_id,
                        payload=ApPostRequest(expected_version=ver),
                        idempotency_key=f"dnrp-{uuid.uuid4()}",
                    )
                return "posted"
            except AppError as exc:
                return f"err:{exc.code}"

        dn_res = await asyncio.gather(
            _try_post_dn(dn1.id, dn1.version), _try_post_dn(dn2.id, dn2.version)
        )
        assert sorted(dn_res) == ["err:rts_over_settlement_blocked", "posted"]

        # Exact 0.00 variance across 1300, 1310, 2150 GRNI, and 2100 AP!
        async with factory.begin() as db:
            await set_tenant_context(db, org_id)
            inv_rec = await get_inventory_control_reconciliation(
                db, principal=maker, as_of_date=today  # type: ignore[arg-type]
            )
            grni_rec = await get_grni_control_reconciliation(
                db, principal=maker, as_of_date=today  # type: ignore[arg-type]
            )
            ap_rec = await get_ap_control_reconciliation(
                db, principal=maker, as_of_date=today  # type: ignore[arg-type]
            )
            assert inv_rec.variance_on_hand == Decimal("0.00")
            assert inv_rec.variance_in_transit == Decimal("0.00")
            assert grni_rec.is_reconciled and grni_rec.variance == Decimal("0.00")
            assert ap_rec.is_reconciled and ap_rec.variance == Decimal("0.00")
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_live_ap_http_routes_commit_visible_in_new_session() -> None:
    """Every mutating/export/audit-writing AP HTTP route persists across a NEW DB session."""
    engine = create_async_engine(get_settings().sqlalchemy_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        env = await _bootstrap_ap_org(factory, slug_prefix="aphttp")
        org_id: uuid.UUID = env["org_id"]  # type: ignore[assignment]
        maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
        sup: ProcSupplier = env["sup"]  # type: ignore[assignment]
        accts: dict[str, uuid.UUID] = env["acct_by_code"]  # type: ignore[assignment]
        today_s = env["today"].isoformat()  # type: ignore[attr-defined]

        app = create_app()

        async def _override_db() -> object:
            async with factory() as s:
                await set_tenant_context(s, org_id)
                yield s

        async def _override_org() -> TenantPrincipalContext:
            return maker

        async def _noop_csrf() -> None:
            return None

        app.dependency_overrides[get_db_session] = _override_db
        app.dependency_overrides[require_active_organization] = _override_org
        app.dependency_overrides[require_csrf_protection] = _noop_csrf

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_cb = await client.post(
                "/api/v1/finance/bills",
                headers={"Idempotency-Key": f"hc-b-{uuid.uuid4()}"},
                json={
                    "bill_kind": "standalone",
                    "standalone_classification": "expense",
                    "supplier_id": str(sup.id),
                    "supplier_invoice_number": "HTTP-BILL-1",
                    "supplier_invoice_date": today_s,
                    "posting_date": today_s,
                    "due_date": today_s,
                    "lines": [
                        {
                            "debit_account_id": str(accts["5200"]),
                            "description": "HTTP expense",
                            "quantity": "1.0000",
                            "unit_price": "150.0000",
                        }
                    ],
                },
            )
            assert r_cb.status_code == 201, r_cb.text
            b = r_cb.json()

            r_pb = await client.post(
                f"/api/v1/finance/bills/{b['id']}/post",
                headers={"Idempotency-Key": f"hp-b-{uuid.uuid4()}"},
                json={"expected_version": b["version"]},
            )
            assert r_pb.status_code == 200, r_pb.text
            bp = r_pb.json()

            r_cn = await client.post(
                "/api/v1/finance/ap-notes",
                headers={"Idempotency-Key": f"hc-n-{uuid.uuid4()}"},
                json={
                    "note_type": "debit_note",
                    "original_bill_id": bp["id"],
                    "supplier_note_number": "HTTP-DN-1",
                    "supplier_note_date": today_s,
                    "posting_date": today_s,
                    "reason_code": "price_correction",
                    "lines": [
                        {
                            "original_bill_line_id": bp["lines"][0]["id"],
                            "offset_account_id": str(accts["5200"]),
                            "description": "HTTP rebate",
                            "quantity": "1.0000",
                            "unit_price": "50.0000",
                        }
                    ],
                },
            )
            assert r_cn.status_code == 201, r_cn.text
            n = r_cn.json()

            r_pn = await client.post(
                f"/api/v1/finance/ap-notes/{n['id']}/post",
                headers={"Idempotency-Key": f"hp-n-{uuid.uuid4()}"},
                json={"expected_version": n["version"]},
            )
            assert r_pn.status_code == 200, r_pn.text

            r_eb = await client.get("/api/v1/finance/bills/export")
            assert r_eb.status_code == 200 and "HTTP-BILL-1" in r_eb.text
            r_en = await client.get("/api/v1/finance/ap-notes/export")
            assert r_en.status_code == 200 and "HTTP-DN-1" in r_en.text
            r_ra = await client.get(
                f"/api/v1/finance/reconciliation/ap-control?as_of_date={today_s}"
            )
            assert r_ra.status_code == 200 and r_ra.json()["subledger_balance"] == "100.00"
            r_rg = await client.get(
                f"/api/v1/finance/reconciliation/grni-control?as_of_date={today_s}"
            )
            assert r_rg.status_code == 200 and r_rg.json()["is_reconciled"] is True
            r_md = await client.get(f"/api/v1/finance/bills/{bp['id']}/match-details")
            assert r_md.status_code == 200
            assert r_md.json()["lines"][0]["availability_status"] == "not_applicable"
            r_fl = await client.get("/api/v1/finance/bills?q=http-bill-1")
            assert r_fl.status_code == 200 and r_fl.json()["total"] == 1
            r_nf = await client.get("/api/v1/finance/ap-notes?status=posted&q=http-dn-1")
            assert r_nf.status_code == 200 and r_nf.json()["total"] == 1

        # Cross-tenant isolation check on match-details under app_runtime
        env_other = await _bootstrap_ap_org(factory, slug_prefix="apother")
        other_org_id: uuid.UUID = env_other["org_id"]  # type: ignore[assignment]
        other_maker: TenantPrincipalContext = env_other["maker"]  # type: ignore[assignment]

        async def _override_other_db() -> object:
            async with factory() as s:
                await set_tenant_context(s, other_org_id)
                yield s

        async def _override_other_org() -> TenantPrincipalContext:
            return other_maker

        app.dependency_overrides[get_db_session] = _override_other_db
        app.dependency_overrides[require_active_organization] = _override_other_org
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_cross = await client.get(f"/api/v1/finance/bills/{bp['id']}/match-details")
            assert r_cross.status_code == 404

        # Verify committed docs AND audit log entries from a BRAND-NEW DB session!
        async with factory() as verify_db:
            await set_tenant_context(verify_db, org_id)
            assert (
                await verify_db.scalar(
                    select(func.count(ApBill.id)).where(ApBill.id == uuid.UUID(bp["id"]))
                )
                == 1
            )
            assert (
                await verify_db.scalar(
                    select(func.count(ApCreditDebitNote.id)).where(
                        ApCreditDebitNote.id == uuid.UUID(n["id"])
                    )
                )
                == 1
            )
            audit_actions = set(
                (
                    await verify_db.scalars(
                        select(AuditLog.action).where(AuditLog.tenant_id == org_id)
                    )
                ).all()
            )
            for expected_action in (
                "finance.ap_bill.created",
                "finance.ap_bill.posted",
                "finance.ap_note.created",
                "finance.ap_note.posted",
                "finance.ap_bills.exported",
                "finance.ap_notes.exported",
                "finance.ap_reconciliation.viewed",
                "finance.grni_reconciliation.viewed",
            ):
                assert expected_action in audit_actions, f"Missing audit log {expected_action}"
        app.dependency_overrides.clear()
        _ = FinAccount
    finally:
        await close_redis_client()
        await engine.dispose()
