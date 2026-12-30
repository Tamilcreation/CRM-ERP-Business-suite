"""Regression tests for Step 1 Phase 3D-2b read-only backend contract hardening."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from app.core.database import get_db_session
from app.core.security import require_csrf_protection
from app.main import create_app
from app.modules.ap.bills_service import (
    create_bill,
    get_bill_match_details,
    list_bills,
    post_bill,
    void_bill,
)
from app.modules.ap.models import (
    ApBillKind,
    ApBillStatus,
    ApNoteReasonCode,
    ApNoteStatus,
    ApNoteType,
    ApStandaloneClassification,
)
from app.modules.ap.notes_service import (
    create_ap_note,
    list_ap_notes,
    post_ap_note,
    void_ap_note,
)
from app.modules.ap.schemas import (
    ApBillCreate,
    ApBillLineInput,
    ApNoteCreate,
    ApNoteLineInput,
    ApPostRequest,
    ApVoidRequest,
)
from app.modules.authentication.dependencies import (
    TenantPrincipalContext,
    require_active_organization,
)
from app.modules.finance.models import FinJournalLine
from app.modules.procurement.models import (
    ProcGoodsReceipt,
    ProcGoodsReceiptLine,
    ProcGoodsReceiptReversalLine,
    ProcSupplier,
)
from app.modules.procurement.orders_service import approve_purchase_order, create_purchase_order
from app.modules.procurement.receipts_service import (
    create_goods_receipt,
    get_goods_receipt_detail,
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
from app.modules.sales.models import SalesProduct
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.test_ap_3d2b import _create_po_and_grn, _make_ap_env


@pytest.mark.asyncio
async def test_grn_and_match_details_partial_billing_rts_void_and_security() -> None:
    """Verify authoritative billing/RTS fields, draft/void exclusion & procurement-only gating."""
    env = await _make_ap_env()
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    sup: ProcSupplier = env["sup"]  # type: ignore[assignment]
    good: SalesProduct = env["good"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]

    proc_only = TenantPrincipalContext(
        user_id=maker.user_id,
        email=maker.email,
        session_id=uuid.uuid4(),
        active_organization_id=maker.active_organization_id,
        membership_id=maker.membership_id,
        permissions=frozenset({"procurement:receipts:read", "procurement:orders:read"}),
    )

    async with factory.begin() as db:
        # Create PO with 10 units and TWO separate GRNs (6 + 4)
        po = await create_purchase_order(
            db,
            principal=maker,
            payload=PurchaseOrderCreate(
                supplier_id=sup.id,
                warehouse_id=env["wh"].id,  # type: ignore[attr-defined]
                currency="INR",
                lines=[
                    PurchaseOrderLineInput(
                        product_id=good.id,
                        quantity=Decimal("10.0000"),
                        unit_cost=Decimal("100.0000"),
                    )
                ],
            ),
            idempotency_key="ct-po",
        )
        po = await approve_purchase_order(
            db,
            principal=maker,
            po_id=po.id,
            payload=ProcurementVersionActionRequest(expected_version=po.version),
            idempotency_key="ct-po-app",
        )
        po_line_id = po.lines[0].id
        grn1 = await create_goods_receipt(
            db,
            principal=maker,
            payload=GoodsReceiptCreate(
                purchase_order_id=po.id,
                received_date=today,
                lines=[
                    GoodsReceiptLineInput(po_line_id=po_line_id, quantity_received=Decimal("6"))
                ],
            ),
            idempotency_key="ct-g1-c",
        )
        grn1 = await post_goods_receipt(
            db,
            principal=maker,
            grn_id=grn1.id,
            payload=ProcurementVersionActionRequest(expected_version=grn1.version),
            idempotency_key="ct-g1-p",
        )
        grn2 = await create_goods_receipt(
            db,
            principal=maker,
            payload=GoodsReceiptCreate(
                purchase_order_id=po.id,
                received_date=today,
                lines=[
                    GoodsReceiptLineInput(po_line_id=po_line_id, quantity_received=Decimal("4"))
                ],
            ),
            idempotency_key="ct-g2-c",
        )
        grn2 = await post_goods_receipt(
            db,
            principal=maker,
            grn_id=grn2.id,
            payload=ProcurementVersionActionRequest(expected_version=grn2.version),
            idempotency_key="ct-g2-p",
        )
        gl1_id = grn1.lines[0].id
        gl2_id = grn2.lines[0].id

        # Bill 4 of GRN1 (posted), keep a draft of 1 of GRN1 (must NOT count in previously_billed)
        b1 = await create_bill(
            db,
            principal=maker,
            payload=ApBillCreate(
                bill_kind=ApBillKind.PO_GRN,
                supplier_id=sup.id,
                purchase_order_id=po.id,
                supplier_invoice_number="CT-B1",
                supplier_invoice_date=today,
                posting_date=today,
                due_date=today,
                lines=[
                    ApBillLineInput(
                        po_line_id=po_line_id,
                        grn_line_id=gl1_id,
                        description="GRN1 part 1",
                        quantity=Decimal("4.0000"),
                        unit_price=Decimal("100.0000"),
                    )
                ],
            ),
            idempotency_key="ct-b1-c",
        )
        b1 = await post_bill(
            db,
            principal=maker,
            bill_id=b1.id,
            payload=ApPostRequest(expected_version=b1.version),
            idempotency_key="ct-b1-p",
        )

        # Voided bill on GRN2 must NOT affect billed_qty or remaining_billable_qty
        bv = await create_bill(
            db,
            principal=maker,
            payload=ApBillCreate(
                bill_kind=ApBillKind.PO_GRN,
                supplier_id=sup.id,
                purchase_order_id=po.id,
                supplier_invoice_number="CT-B2-VOID",
                supplier_invoice_date=today,
                posting_date=today,
                due_date=today,
                lines=[
                    ApBillLineInput(
                        po_line_id=po_line_id,
                        grn_line_id=gl2_id,
                        description="Voided",
                        quantity=Decimal("2.0000"),
                        unit_price=Decimal("100.0000"),
                    )
                ],
            ),
            idempotency_key="ct-bv-c",
        )
        bv = await post_bill(
            db,
            principal=maker,
            bill_id=bv.id,
            payload=ApPostRequest(expected_version=bv.version),
            idempotency_key="ct-bv-p",
        )
        bv = await void_bill(
            db,
            principal=maker,
            bill_id=bv.id,
            payload=ApVoidRequest(
                expected_version=bv.version, void_date=today, reason="Entered wrong GRN"
            ),
            idempotency_key="ct-bv-v",
        )

        # Draft bill on GRN1 for 1 unit
        bd = await create_bill(
            db,
            principal=maker,
            payload=ApBillCreate(
                bill_kind=ApBillKind.PO_GRN,
                supplier_id=sup.id,
                purchase_order_id=po.id,
                supplier_invoice_number="CT-BDRAFT",
                supplier_invoice_date=today,
                posting_date=today,
                due_date=today,
                lines=[
                    ApBillLineInput(
                        po_line_id=po_line_id,
                        grn_line_id=gl1_id,
                        description="Draft 1",
                        quantity=Decimal("1.0000"),
                        unit_price=Decimal("100.0000"),
                    )
                ],
            ),
            idempotency_key="ct-bd-c",
        )

        # RTS 3 units on GRN1 (auto: 2 unbilled + 1 already_billed)
        g1_row = await db.scalar(select(ProcGoodsReceipt).where(ProcGoodsReceipt.id == grn1.id))
        assert g1_row is not None
        await reverse_goods_receipt(
            db,
            principal=maker,
            grn_id=g1_row.id,
            payload=GoodsReceiptReverseRequest(
                expected_version=g1_row.version,
                reason="Damaged",
                lines=[
                    GoodsReceiptReversalLineInput(
                        grn_line_id=gl1_id,
                        quantity_returned=Decimal("3.0000"),
                        return_attribution="auto",
                    )
                ],
            ),
            idempotency_key="ct-rts-1",
        )
        rl = await db.scalar(
            select(ProcGoodsReceiptReversalLine).where(
                ProcGoodsReceiptReversalLine.grn_line_id == gl1_id
            )
        )
        assert rl is not None

        # Settle 0.4 via posted DNAP + 0.6 via voided DNAP (pending must be 0.6000!)
        dn_ok = await create_ap_note(
            db,
            principal=maker,
            payload=ApNoteCreate(
                note_type=ApNoteType.DEBIT_NOTE,
                original_bill_id=b1.id,
                supplier_note_number="CT-DN-OK",
                supplier_note_date=today,
                posting_date=today,
                reason_code=ApNoteReasonCode.PURCHASE_RETURN,
                lines=[
                    ApNoteLineInput(
                        original_bill_line_id=b1.lines[0].id,
                        grn_reversal_line_id=rl.id,
                        is_quantity_settlement=True,
                        description="Settle 0.4",
                        quantity=Decimal("0.4000"),
                        unit_price=Decimal("100.0000"),
                    )
                ],
            ),
            idempotency_key="ct-dn-ok-c",
        )
        await post_ap_note(
            db,
            principal=maker,
            note_id=dn_ok.id,
            payload=ApPostRequest(expected_version=dn_ok.version),
            idempotency_key="ct-dn-ok-p",
        )
        dn_void = await create_ap_note(
            db,
            principal=maker,
            payload=ApNoteCreate(
                note_type=ApNoteType.DEBIT_NOTE,
                original_bill_id=b1.id,
                supplier_note_number="CT-DN-VOID",
                supplier_note_date=today,
                posting_date=today,
                reason_code=ApNoteReasonCode.PURCHASE_RETURN,
                lines=[
                    ApNoteLineInput(
                        original_bill_line_id=b1.lines[0].id,
                        grn_reversal_line_id=rl.id,
                        is_quantity_settlement=True,
                        description="Settle 0.6 voided",
                        quantity=Decimal("0.6000"),
                        unit_price=Decimal("100.0000"),
                    )
                ],
            ),
            idempotency_key="ct-dn-v-c",
        )
        dn_void = await post_ap_note(
            db,
            principal=maker,
            note_id=dn_void.id,
            payload=ApPostRequest(expected_version=dn_void.version),
            idempotency_key="ct-dn-v-p",
        )
        await void_ap_note(
            db,
            principal=maker,
            note_id=dn_void.id,
            payload=ApVoidRequest(
                expected_version=dn_void.version, void_date=today, reason="Oops"
            ),
            idempotency_key="ct-dn-v-v",
        )

        # 1. Authorized AP user sees exact GRN & reversal line contract fields
        g1_auth = await get_goods_receipt_detail(db, principal=maker, grn_id=grn1.id)
        ln1 = g1_auth.lines[0]
        assert ln1.ap_summary_status == "available"
        assert ln1.grni_pool_kind == "post_cutover"
        assert ln1.grni_credit_amount == Decimal("600.00")
        assert ln1.billed_qty == Decimal("4.0000")
        assert ln1.remaining_billable_qty == Decimal("0.0000")  # 6 - 4 billed - 2 unbilled RTS
        assert ln1.pending_credit_qty == Decimal("0.6000")
        rv1 = g1_auth.reversals[0].lines[0]
        assert rv1.ap_summary_status == "available"
        assert rv1.return_attribution == "auto"
        assert rv1.grni_qty_reversed == Decimal("2.0000")
        assert rv1.billed_qty_returned == Decimal("1.0000")
        assert rv1.settled_credit_qty == Decimal("0.4000")
        assert rv1.pending_credit_qty == Decimal("0.6000")

        # 2. GRN2 voided bill excluded -> remaining is full genuine 4.0000 (billed = 0.0000)
        g2_auth = await get_goods_receipt_detail(db, principal=maker, grn_id=grn2.id)
        assert g2_auth.lines[0].billed_qty == Decimal("0.0000")
        assert g2_auth.lines[0].remaining_billable_qty == Decimal("4.0000")

        # 3. Procurement-only user receives 'restricted' & ALL AP fields are None!
        g1_proc = await get_goods_receipt_detail(db, principal=proc_only, grn_id=grn1.id)
        pl = g1_proc.lines[0]
        assert pl.ap_summary_status == "restricted"
        assert pl.grni_pool_kind is None
        assert pl.grni_credit_amount is None
        assert pl.billed_qty is None
        assert pl.remaining_billable_qty is None
        assert pl.pending_credit_qty is None
        prl = g1_proc.reversals[0].lines[0]
        assert prl.ap_summary_status == "restricted"
        assert prl.return_attribution is None
        assert prl.billed_qty_returned is None
        assert prl.grni_debit_amount is None
        assert prl.settled_credit_qty is None
        assert prl.pending_credit_qty is None

        # 4. Match details on DRAFT excludes draft itself from previously_billed_qty!
        md_draft = await get_bill_match_details(db, principal=maker, bill_id=bd.id)
        ml_d = md_draft.lines[0]
        assert ml_d.availability_status == "available"
        assert ml_d.po_qty == Decimal("10.0000")
        assert ml_d.grn_qty_received == Decimal("6.0000")
        assert ml_d.grn_returned_qty == Decimal("3.0000")
        assert ml_d.previously_billed_qty == Decimal("4.0000")
        assert ml_d.current_draft_qty == Decimal("1.0000")
        assert ml_d.remaining_billable_qty == Decimal("0.0000")
        assert ml_d.over_billed_qty == Decimal("1.0000")
        assert ml_d.qty_within_limit is False

        # 5. Match details on POSTED bill preserves stored snapshots & excludes self!
        md_post = await get_bill_match_details(db, principal=maker, bill_id=b1.id)
        ml_p = md_post.lines[0]
        assert ml_p.stored_grni_amount == Decimal("400.00")
        assert ml_p.stored_ppv_amount == Decimal("0.00")
        assert ml_p.previously_billed_qty == Decimal("0.0000")  # excludes self!
        assert ml_p.current_draft_qty == Decimal("0.0000")

        # 6. Filters: goods_receipt_id separates GRN1 vs GRN2 bills
        g1_bills = await list_bills(db, principal=maker, goods_receipt_id=grn1.id)
        g2_bills = await list_bills(db, principal=maker, goods_receipt_id=grn2.id)
        po_bills = await list_bills(db, principal=maker, purchase_order_id=po.id)
        assert {b.supplier_invoice_number for b in g1_bills.items} == {"CT-B1", "CT-BDRAFT"}
        assert {b.supplier_invoice_number for b in g2_bills.items} == {"CT-B2-VOID"}
        assert po_bills.total == 3

        # 7. AP note filters: status + q
        void_notes = await list_ap_notes(db, principal=maker, status=ApNoteStatus.VOID)
        assert void_notes.total == 1 and void_notes.items[0].supplier_note_number == "CT-DN-VOID"
        q_notes = await list_ap_notes(db, principal=maker, q="dn-ok")
        assert q_notes.total == 1 and q_notes.items[0].supplier_note_number == "CT-DN-OK"
    await env["engine"].dispose()


@pytest.mark.asyncio
async def test_historical_mismatch_returns_null_not_zero() -> None:
    """Historical GRN mismatch must surface explicit status + None (never 0.00)."""
    env = await _make_ap_env()
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    sup: ProcSupplier = env["sup"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]

    async with factory.begin() as db:
        po_id, po_line_id, grn_id, grn_line_id = await _create_po_and_grn(
            db, env, qty=Decimal("5.0000"), unit_cost=Decimal("100.0000")
        )
        assert grn_id is not None and grn_line_id is not None
        bill = await create_bill(
            db,
            principal=maker,
            payload=ApBillCreate(
                bill_kind=ApBillKind.PO_GRN,
                supplier_id=sup.id,
                purchase_order_id=po_id,
                supplier_invoice_number="HIST-MATCH",
                supplier_invoice_date=today,
                posting_date=today,
                due_date=today,
                lines=[
                    ApBillLineInput(
                        po_line_id=po_line_id,
                        grn_line_id=grn_line_id,
                        description="Hist line",
                        quantity=Decimal("1.0000"),
                        unit_price=Decimal("100.0000"),
                    )
                ],
            ),
            idempotency_key="hm-b",
        )
        # Corrupt historical line metadata + posted JE to trigger mismatch
        gl = await db.scalar(
            select(ProcGoodsReceiptLine).where(ProcGoodsReceiptLine.id == grn_line_id)
        )
        grn = await db.scalar(select(ProcGoodsReceipt).where(ProcGoodsReceipt.id == grn_id))
        assert gl is not None and grn is not None and grn.journal_entry_id is not None
        gl.grni_credit_amount = None
        for jl in (
            await db.execute(
                select(FinJournalLine).where(
                    FinJournalLine.journal_entry_id == grn.journal_entry_id
                )
            )
        ).scalars():
            if jl.credit_amount == Decimal("500.00"):
                jl.credit_amount = Decimal("498.00")
            elif jl.debit_amount == Decimal("500.00"):
                jl.debit_amount = Decimal("498.00")
        await db.flush()

        gd = await get_goods_receipt_detail(db, principal=maker, grn_id=grn_id)
        assert gd.lines[0].ap_summary_status == "historical_mismatch"
        assert gd.lines[0].ap_summary_message is not None
        assert gd.lines[0].remaining_billable_qty is None
        assert gd.lines[0].billed_qty is None
        assert gd.lines[0].grni_credit_amount is None

        md = await get_bill_match_details(db, principal=maker, bill_id=bill.id)
        assert md.lines[0].availability_status == "historical_mismatch"
        assert md.lines[0].remaining_billable_qty is None
        assert md.lines[0].previously_billed_qty is None
    await env["engine"].dispose()


@pytest.mark.asyncio
async def test_pagination_over_100_csv_parity_http_contract_and_bounded_queries() -> None:
    """105 bills: deterministic pagination, filter/CSV parity, HTTP endpoint & O(1) queries."""
    env = await _make_ap_env()
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    engine = env["engine"]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    sup: ProcSupplier = env["sup"]  # type: ignore[assignment]
    acct_by_code: dict[str, uuid.UUID] = env["acct_by_code"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]

    # Seed 105 standalone bills (3 matching "SPECIAL-TARGET")
    async with factory.begin() as db:
        for i in range(105):
            inv_no = f"SPECIAL-TARGET-{i}" if i in (2, 55, 103) else f"BULK-INV-{i:03d}"
            await create_bill(
                db,
                principal=maker,
                payload=ApBillCreate(
                    bill_kind=ApBillKind.STANDALONE,
                    standalone_classification=ApStandaloneClassification.EXPENSE,
                    supplier_id=sup.id,
                    supplier_invoice_number=inv_no,
                    supplier_invoice_date=today,
                    posting_date=today,
                    due_date=today + timedelta(days=1),
                    lines=[
                        ApBillLineInput(
                            debit_account_id=acct_by_code["5200"],
                            description="Bulk expense",
                            quantity=Decimal("1.0000"),
                            unit_price=Decimal("10.0000"),
                        )
                    ],
                ),
                idempotency_key=f"bulk-{i}",
            )

    app = create_app()

    async def _override_db() -> object:
        async with factory() as s:
            yield s

    async def _override_org() -> TenantPrincipalContext:
        return maker

    async def _noop_csrf() -> None:
        return None

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[require_active_organization] = _override_org
    app.dependency_overrides[require_csrf_protection] = _noop_csrf

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        p1 = await client.get("/api/v1/finance/bills?limit=100&offset=0")
        p2 = await client.get("/api/v1/finance/bills?limit=100&offset=100")
        assert p1.status_code == 200 and p2.status_code == 200
        assert p1.json()["total"] == 105
        assert len(p1.json()["items"]) == 100
        assert len(p2.json()["items"]) == 5
        ids1 = {x["id"] for x in p1.json()["items"]}
        ids2 = {x["id"] for x in p2.json()["items"]}
        assert ids1.isdisjoint(ids2)

        filt = await client.get(
            f"/api/v1/finance/bills?q=special-target&supplier_id={sup.id}&status={ApBillStatus.DRAFT.value}"
        )
        csv_r = await client.get(
            f"/api/v1/finance/bills/export?q=special-target&supplier_id={sup.id}&status={ApBillStatus.DRAFT.value}"
        )
        assert filt.status_code == 200 and filt.json()["total"] == 3
        assert csv_r.status_code == 200
        csv_lines = [ln for ln in csv_r.text.strip().splitlines() if ln]
        assert len(csv_lines) == 4  # header + 3 matching rows

        # Verify GET /bills/{id}/match-details HTTP response contract for standalone bill
        one_id = filt.json()["items"][0]["id"]
        md_r = await client.get(f"/api/v1/finance/bills/{one_id}/match-details")
        assert md_r.status_code == 200
        assert md_r.json()["lines"][0]["availability_status"] == "not_applicable"

    # Bounded query count check on get_bill_match_details (must NOT scale with bill count)
    queries = 0

    def _count_sql(*_args: object) -> None:
        nonlocal queries
        queries += 1

    sync_engine = engine.sync_engine  # type: ignore[attr-defined]
    event.listen(sync_engine, "before_cursor_execute", _count_sql)
    try:
        async with factory() as db:
            one_uuid = uuid.UUID(one_id)
            queries = 0
            await get_bill_match_details(db, principal=maker, bill_id=one_uuid)
            assert queries <= 6, f"Expected bounded query count, got {queries}"
    finally:
        event.remove(sync_engine, "before_cursor_execute", _count_sql)
    app.dependency_overrides.clear()
    await engine.dispose()
