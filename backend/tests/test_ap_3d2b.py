"""Comprehensive Phase 3D-2b AP tests covering #4-#6, #9-#12, B1-B10 & GRNI Option 1."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from app.common.models import Base
from app.core.db_target_guard import DatabaseTargetGuardError
from app.core.exceptions import AppError, ForbiddenError
from app.modules.ap import models as _ap_models  # noqa: F401
from app.modules.ap.bills_service import (
    approve_bill_match_override,
    create_bill,
    create_bill_from_grn,
    export_bills_csv,
    post_bill,
    update_bill,
    void_bill,
)
from app.modules.ap.common import compute_supplier_doc_fy_code, normalize_supplier_doc_number
from app.modules.ap.models import (
    ApBillKind,
    ApBillStatus,
    ApMatchStatus,
    ApNoteReasonCode,
    ApNoteStatus,
    ApNoteType,
    ApStandaloneClassification,
    ItcEligibility,
)
from app.modules.ap.notes_service import (
    create_ap_note,
    export_ap_notes_csv,
    post_ap_note,
    update_ap_note,
    void_ap_note,
)
from app.modules.ap.reconciliation_service import (
    get_ap_control_reconciliation,
    get_grni_control_reconciliation,
    get_supplier_outstanding,
)
from app.modules.ap.schemas import (
    ApBillCreate,
    ApBillFromGrnRequest,
    ApBillLineInput,
    ApBillUpdate,
    ApMatchOverrideRequest,
    ApNoteCreate,
    ApNoteLineInput,
    ApNoteUpdate,
    ApPostRequest,
    ApVoidRequest,
)
from app.modules.ar.gst import compute_gstin_check_char
from app.modules.ar.models import FinTaxRate
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.finance.coa_service import initialize_finance, list_accounts
from app.modules.finance.journals_service import (
    create_journal_entry,
    delete_journal_entry,
    update_journal_entry,
)
from app.modules.finance.models import FinAccount, FinJournalEntry, FinJournalLine
from app.modules.finance.periods_service import list_periods, soft_close_period
from app.modules.finance.posting_service import post_journal_entry, reverse_journal_entry
from app.modules.finance.schemas import (
    FinanceInitializeRequest,
    JournalEntryCreate,
    JournalEntryUpdate,
    JournalLineInput,
    JournalPostRequest,
    JournalReverseRequest,
    VersionActionRequest,
)
from app.modules.inventory.models import InvWarehouse
from app.modules.inventory.schemas import StockAdjustmentCreate
from app.modules.inventory.stock_service import create_stock_adjustment
from app.modules.inventory_gl.posting import org_today
from app.modules.inventory_gl.schemas import InventoryGlActivateRequest, OpeningGrnLineInput
from app.modules.inventory_gl.service import (
    activate_inventory_gl,
    get_inventory_control_reconciliation,
)
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.procurement.models import (
    ProcGoodsReceipt,
    ProcGoodsReceiptLine,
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
from app.modules.sales.models import ProductType, SalesProduct
from app.modules.users.models import OrganizationMembership, User
from app.scripts.backfill_ap_3d2b import backfill_ap_coa_accounts, run_backfill
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


def _valid_gstin(state_code: str, pan_middle: str = "AABCU9603R") -> str:
    prefix14 = f"{state_code}{pan_middle}1Z"
    return prefix14 + compute_gstin_check_char(prefix14)


async def _dump_je(
    db: AsyncSession, je_id: uuid.UUID, acct_code_by_id: dict[uuid.UUID, str]
) -> list[tuple[str, Decimal, Decimal]]:
    rows = list(
        (
            await db.execute(
                select(FinJournalLine)
                .where(FinJournalLine.journal_entry_id == je_id)
                .order_by(FinJournalLine.line_number.asc())
            )
        )
        .scalars()
        .all()
    )
    out = [
        (acct_code_by_id[r.account_id], r.debit_amount, r.credit_amount)
        for r in rows
    ]
    assert sum((d for _, d, _ in out), Decimal("0.00")) == sum(
        (c for _, _, c in out), Decimal("0.00")
    )
    return out


_CREATED_ENGINES: list[AsyncEngine] = []


@pytest_asyncio.fixture(autouse=True)
async def _dispose_ap_test_engines() -> AsyncIterator[None]:
    """Dispose every SQLite async engine created in this test so aiosqlite threads exit cleanly."""
    try:
        yield
    finally:
        while _CREATED_ENGINES:
            eng = _CREATED_ENGINES.pop()
            await eng.dispose()


async def _make_ap_env(
    *,
    activate_inv_gl: bool = True,
    allow_self_issue_bill: bool = True,
    gst_registered: bool = True,
    org_state: str = "27",
    sup_state: str = "27",
    sup_reg_type: str = "registered",
    rounding_mode: str = "none",
    price_tolerance_pct: Decimal = Decimal("0.00"),
    fy_start_month: int = 1,
    init_gl: bool = True,
) -> dict[str, object]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    _CREATED_ENGINES.append(engine)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)
    today = datetime.now(UTC).date()
    fy_start_year = today.year if today.month >= fy_start_month else today.year - 1

    async with factory.begin() as db:
        u1 = User(id=uuid.uuid4(), email="maker@ap.local", password_hash="$x")
        u2 = User(id=uuid.uuid4(), email="checker@ap.local", password_hash="$x")
        org = Organization(id=uuid.uuid4(), name="AP Test Org", slug=f"ap-{uuid.uuid4().hex[:6]}")
        db.add_all([u1, u2, org])
        await db.flush()

        settings = OrganizationSetting(
            tenant_id=org.id,
            default_currency="INR",
            timezone="UTC",
            allow_self_approval_procurement=True,
            allow_self_posting_journal=True,
            gst_registered=gst_registered,
            gst_state_code=org_state if gst_registered else None,
            gstin=_valid_gstin(org_state) if gst_registered else None,
            annual_turnover_over_5cr=False,
            invoice_rounding_mode=rounding_mode,
            ap_allow_self_issue_bill=allow_self_issue_bill,
            ap_price_variance_tolerance_pct=price_tolerance_pct,
        )
        m1 = OrganizationMembership(tenant_id=org.id, user_id=u1.id, status="active")
        m2 = OrganizationMembership(tenant_id=org.id, user_id=u2.id, status="active")
        wh = InvWarehouse(tenant_id=org.id, code="MAIN", name="Main", is_default=True)
        good = SalesProduct(
            tenant_id=org.id,
            sku="GOOD-01",
            name="Widget Good",
            product_type=ProductType.GOOD.value,
            unit_of_measure="unit",
            currency="INR",
            default_unit_price=Decimal("100.00"),
        )
        svc = SalesProduct(
            tenant_id=org.id,
            sku="SVC-01",
            name="Consulting Service",
            product_type=ProductType.SERVICE.value,
            unit_of_measure="hr",
            currency="INR",
            default_unit_price=Decimal("500.00"),
        )
        sup = ProcSupplier(
            tenant_id=org.id,
            code="SUP-AP",
            name="Acme Supplier",
            currency="INR",
            is_active=True,
            state_code=sup_state,
            tax_id=_valid_gstin(sup_state, "BBBCU1234R") if sup_reg_type == "registered" else None,
            tax_registration_type=sup_reg_type,
        )
        db.add_all([settings, m1, m2, wh, good, svc, sup])
        await db.flush()

        all_perms = frozenset(spec.code for spec in ALL_PERMISSIONS)
        maker = TenantPrincipalContext(
            user_id=u1.id,
            email=u1.email,
            session_id=uuid.uuid4(),
            active_organization_id=org.id,
            membership_id=m1.id,
            permissions=all_perms,
        )
        checker = TenantPrincipalContext(
            user_id=u2.id,
            email=u2.email,
            session_id=uuid.uuid4(),
            active_organization_id=org.id,
            membership_id=m2.id,
            permissions=all_perms,
        )
        acct_by_code: dict[str, uuid.UUID] = {}
        code_by_id: dict[uuid.UUID, str] = {}
        gst18: FinTaxRate | None = None
        if init_gl:
            await initialize_finance(
                db,
                principal=maker,
                payload=FinanceInitializeRequest(
                    functional_currency="INR",
                    fiscal_year_start_month=fy_start_month,
                    initial_fiscal_year_start_year=fy_start_year,
                ),
                idempotency_key=f"init-gl-{org.id}",
            )
            accts = (await list_accounts(db, principal=maker, limit=200)).items
            acct_by_code = {a.code: a.id for a in accts}
            code_by_id = {a.id: a.code for a in accts}
            gst18 = FinTaxRate(
                tenant_id=org.id,
                code="GST18",
                name="GST 18%",
                tax_regime="gst",
                rate_pct=Decimal("18.000"),
                cgst_rate_pct=Decimal("9.000"),
                sgst_rate_pct=Decimal("9.000"),
                igst_rate_pct=Decimal("18.000"),
                effective_from=date(fy_start_year, 1, 1),
                is_active=True,
                version=1,
            )
            db.add(gst18)
            await db.flush()
            if activate_inv_gl:
                cutover = org_today(settings)
                await activate_inventory_gl(
                    db,
                    principal=maker,
                    payload=InventoryGlActivateRequest(
                        cutover_date=cutover,
                        confirm_cutover_date=cutover,
                        opening_grn_lines=[],
                    ),
                    idempotency_key=f"act-invgl-{org.id}",
                )
    return {
        "factory": factory,
        "engine": engine,
        "org": org,
        "settings": settings,
        "wh": wh,
        "good": good,
        "svc": svc,
        "sup": sup,
        "maker": maker,
        "checker": checker,
        "acct_by_code": acct_by_code,
        "code_by_id": code_by_id,
        "gst18": gst18,
        "today": today,
    }


async def _create_po_and_grn(
    db: AsyncSession,
    env: dict[str, object],
    *,
    qty: Decimal,
    unit_cost: Decimal,
    discount_pct: Decimal = Decimal("0.00"),
    post_grn: bool = True,
    product: SalesProduct | None = None,
    receive_date: date | None = None,
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID | None, uuid.UUID | None]:
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    sup: ProcSupplier = env["sup"]  # type: ignore[assignment]
    wh: InvWarehouse = env["wh"]  # type: ignore[assignment]
    prod = product or env["good"]
    assert isinstance(prod, SalesProduct)
    today: date = env["today"]  # type: ignore[assignment]
    r_date = receive_date or today

    po = await create_purchase_order(
        db,
        principal=maker,
        payload=PurchaseOrderCreate(
            supplier_id=sup.id,
            warehouse_id=wh.id,
            currency="INR",
            lines=[
                PurchaseOrderLineInput(
                    product_id=prod.id,
                    quantity=qty,
                    unit_cost=unit_cost,
                    discount_pct=discount_pct,
                )
            ],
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
    po_line_id = po.lines[0].id
    if not post_grn:
        return po.id, po_line_id, None, None

    grn = await create_goods_receipt(
        db,
        principal=maker,
        payload=GoodsReceiptCreate(
            purchase_order_id=po.id,
            received_date=r_date,
            lines=[GoodsReceiptLineInput(po_line_id=po_line_id, quantity_received=qty)],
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
    return po.id, po_line_id, grn.id, grn.lines[0].id


@pytest.mark.asyncio
async def test_full_bill_gst_intra_and_reconciliations() -> None:
    """Example 1: 10 @ 100.00 + 18% intra GST excl; 1300=1000, 2150=0, 2100=1180."""
    env = await _make_ap_env()
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    sup: ProcSupplier = env["sup"]  # type: ignore[assignment]
    gst18: FinTaxRate = env["gst18"]  # type: ignore[assignment]
    code_by_id: dict[uuid.UUID, str] = env["code_by_id"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]

    async with factory.begin() as db:
        po_id, po_line_id, grn_id, grn_line_id = await _create_po_and_grn(
            db, env, qty=Decimal("10.0000"), unit_cost=Decimal("100.0000")
        )
        bill = await create_bill_from_grn(
            db,
            principal=maker,
            grn_id=grn_id,  # type: ignore[arg-type]
            payload=ApBillFromGrnRequest(
                supplier_invoice_number="INV-FULL-01",
                supplier_invoice_date=today,
                posting_date=today,
                due_date=today + timedelta(days=30),
            ),
            idempotency_key="bill-full-c",
        )
        # Attach 18% GST eligible ITC via update
        bill = await update_bill(
            db,
            principal=maker,
            bill_id=bill.id,
            payload=ApBillUpdate(
                expected_version=bill.version,
                lines=[
                    ApBillLineInput(
                        po_line_id=po_line_id,
                        grn_line_id=grn_line_id,
                        tax_rate_id=gst18.id,
                        description="Widget Good",
                        hsn_sac_code="8471",
                        quantity=Decimal("10.0000"),
                        unit_price=Decimal("100.0000"),
                        itc_eligibility=ItcEligibility.ELIGIBLE,
                    )
                ],
            ),
        )
        posted = await post_bill(
            db,
            principal=maker,
            bill_id=bill.id,
            payload=ApPostRequest(expected_version=bill.version),
            idempotency_key="bill-full-p",
        )
        assert posted.bill_number is not None and posted.bill_number.startswith("BILL-")
        assert posted.journal_entry_id is not None
        assert posted.grand_total == Decimal("1180.00")
        assert posted.eligible_itc_total == Decimal("180.00")

        je = await _dump_je(db, posted.journal_entry_id, code_by_id)
        print("JOURNAL full_bill_gst_intra:", je)
        assert je == [
            ("2150", Decimal("1000.00"), Decimal("0.00")),
            ("1451", Decimal("90.00"), Decimal("0.00")),
            ("1452", Decimal("90.00"), Decimal("0.00")),
            ("2100", Decimal("0.00"), Decimal("1180.00")),
        ]

        # Idempotent replay on post returns identical response
        replay = await post_bill(
            db,
            principal=maker,
            bill_id=bill.id,
            payload=ApPostRequest(expected_version=bill.version),
            idempotency_key="bill-full-p",
        )
        assert replay.bill_number == posted.bill_number

        ap_rec = await get_ap_control_reconciliation(db, principal=maker, as_of_date=today)
        grni_rec = await get_grni_control_reconciliation(db, principal=maker, as_of_date=today)
        inv_rec = await get_inventory_control_reconciliation(
            db, principal=maker, as_of_date=today
        )
        sup_out = await get_supplier_outstanding(
            db, principal=maker, supplier_id=sup.id, as_of_date=today
        )
        assert ap_rec.is_reconciled and ap_rec.variance == Decimal("0.00")
        assert ap_rec.gl_control_balance == Decimal("1180.00")
        assert grni_rec.is_reconciled and grni_rec.gl_grni_balance == Decimal("0.00")
        assert inv_rec.variance_on_hand == Decimal("0.00")
        assert inv_rec.gl_on_hand_balance == Decimal("1000.00")
        assert sup_out.outstanding_balance == Decimal("1180.00")
        assert sup_out.amount_paid == Decimal("0.00")
        _ = po_id


@pytest.mark.asyncio
async def test_partial_billing_and_fractional_cumulative_clearing() -> None:
    """Safeguard #5: 3.3333 + 3.3333 + 3.3334 = 10.0000 @ 10.3333 clears 103.33 exact."""
    env = await _make_ap_env()
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    sup: ProcSupplier = env["sup"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]

    async with factory.begin() as db:
        po_id, po_line_id, grn_id, grn_line_id = await _create_po_and_grn(
            db, env, qty=Decimal("10.0000"), unit_cost=Decimal("10.3333")
        )
        grni_amounts: list[Decimal] = []
        # Mix partial bill (3.3333) + partial unbilled RTS (3.3333) + final bill (3.3334)
        b1 = await create_bill(
            db,
            principal=maker,
            payload=ApBillCreate(
                bill_kind=ApBillKind.PO_GRN,
                supplier_id=sup.id,
                purchase_order_id=po_id,
                supplier_invoice_number="FRAC-1",
                supplier_invoice_date=today,
                posting_date=today,
                due_date=today,
                lines=[
                    ApBillLineInput(
                        po_line_id=po_line_id,
                        grn_line_id=grn_line_id,
                        description="Frac 1",
                        quantity=Decimal("3.3333"),
                        unit_price=Decimal("10.3333"),
                    )
                ],
            ),
            idempotency_key="frac-1-c",
        )
        b1 = await approve_bill_match_override(
            db,
            principal=maker,
            bill_id=b1.id,
            payload=ApMatchOverrideRequest(
                expected_version=b1.version,
                reason="Sub-paise rounding on 3.3333 qty @ 10.3333",
            ),
            idempotency_key="frac-1-ov",
        )
        b1 = await post_bill(
            db,
            principal=maker,
            bill_id=b1.id,
            payload=ApPostRequest(expected_version=b1.version),
            idempotency_key="frac-1-p",
        )
        grni_amounts.append(b1.lines[0].grni_amount)

        grn_row = await db.scalar(select(ProcGoodsReceipt).where(ProcGoodsReceipt.id == grn_id))
        assert grn_row is not None
        await reverse_goods_receipt(
            db,
            principal=maker,
            grn_id=grn_row.id,
            payload=GoodsReceiptReverseRequest(
                expected_version=grn_row.version,
                reason="Partial damaged goods",
                lines=[
                    GoodsReceiptReversalLineInput(
                        grn_line_id=grn_line_id,
                        quantity_returned=Decimal("3.3333"),
                        return_attribution="auto",
                    )
                ],
            ),
            idempotency_key="frac-rts",
        )
        rev_line = await db.scalar(
            select(ProcGoodsReceiptReversalLine).where(
                ProcGoodsReceiptReversalLine.grn_line_id == grn_line_id
            )
        )
        assert rev_line is not None and rev_line.grni_debit_amount is not None
        grni_amounts.append(rev_line.grni_debit_amount)

        b2 = await create_bill(
            db,
            principal=maker,
            payload=ApBillCreate(
                bill_kind=ApBillKind.PO_GRN,
                supplier_id=sup.id,
                purchase_order_id=po_id,
                supplier_invoice_number="FRAC-2",
                supplier_invoice_date=today,
                posting_date=today,
                due_date=today,
                lines=[
                    ApBillLineInput(
                        po_line_id=po_line_id,
                        grn_line_id=grn_line_id,
                        description="Frac 2",
                        quantity=Decimal("3.3334"),
                        unit_price=Decimal("10.3333"),
                    )
                ],
            ),
            idempotency_key="frac-2-c",
        )
        b2 = await approve_bill_match_override(
            db,
            principal=maker,
            bill_id=b2.id,
            payload=ApMatchOverrideRequest(
                expected_version=b2.version,
                reason="Sub-paise rounding on 3.3334 qty @ 10.3333",
            ),
            idempotency_key="frac-2-ov",
        )
        b2 = await post_bill(
            db,
            principal=maker,
            bill_id=b2.id,
            payload=ApPostRequest(expected_version=b2.version),
            idempotency_key="frac-2-p",
        )
        grni_amounts.append(b2.lines[0].grni_amount)

        print("FRACTIONAL GRNI CLEARING:", grni_amounts, "sum=", sum(grni_amounts))
        assert tuple(grni_amounts) == (Decimal("34.44"), Decimal("34.45"), Decimal("34.44"))
        assert sum(grni_amounts, Decimal("0.00")) == Decimal("103.33")

        grni_rec = await get_grni_control_reconciliation(db, principal=maker, as_of_date=today)
        assert grni_rec.is_reconciled
        assert grni_rec.gl_grni_balance == Decimal("0.00")
        assert grni_rec.variance == Decimal("0.00")


@pytest.mark.asyncio
async def test_ppv_after_partial_consumption_and_favorable_igst() -> None:
    """Example 3: Unfavorable PPV after 6 consumed + favorable PPV with inter-state IGST."""
    env = await _make_ap_env(org_state="27", sup_state="29")  # inter-state IGST
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    sup: ProcSupplier = env["sup"]  # type: ignore[assignment]
    wh: InvWarehouse = env["wh"]  # type: ignore[assignment]
    good: SalesProduct = env["good"]  # type: ignore[assignment]
    gst18: FinTaxRate = env["gst18"]  # type: ignore[assignment]
    code_by_id: dict[uuid.UUID, str] = env["code_by_id"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]

    async with factory.begin() as db:
        po_id, po_line_id, _grn_id, grn_line_id = await _create_po_and_grn(
            db, env, qty=Decimal("10.0000"), unit_cost=Decimal("100.0000")
        )
        # Consume 6 units BEFORE billing (1300 drops to 400.00)
        await create_stock_adjustment(
            db,
            principal=maker,
            payload=StockAdjustmentCreate(
                warehouse_id=wh.id,
                product_id=good.id,
                movement_type="adjustment_out",
                quantity=Decimal("6.0000"),
                reason="Production consumption",
            ),
            idempotency_key="consume-6",
        )
        # Bill 6 @ 110.00 (unfavorable PPV = +60.00) + 18% IGST
        b1 = await create_bill(
            db,
            principal=maker,
            payload=ApBillCreate(
                bill_kind=ApBillKind.PO_GRN,
                supplier_id=sup.id,
                purchase_order_id=po_id,
                supplier_invoice_number="PPV-UNFAV",
                supplier_invoice_date=today,
                posting_date=today,
                due_date=today,
                lines=[
                    ApBillLineInput(
                        po_line_id=po_line_id,
                        grn_line_id=grn_line_id,
                        tax_rate_id=gst18.id,
                        description="Widget Unfav",
                        hsn_sac_code="8471",
                        quantity=Decimal("6.0000"),
                        unit_price=Decimal("110.0000"),
                        itc_eligibility=ItcEligibility.ELIGIBLE,
                    )
                ],
            ),
            idempotency_key="ppv-1-c",
        )
        assert b1.status == ApBillStatus.PENDING_APPROVAL
        assert b1.match_status == ApMatchStatus.MISMATCH_PENDING_OVERRIDE
        # Posting without override must fail 409
        with pytest.raises(AppError) as exc_info:
            await post_bill(
                db,
                principal=maker,
                bill_id=b1.id,
                payload=ApPostRequest(expected_version=b1.version),
                idempotency_key="ppv-1-fail",
            )
        assert exc_info.value.code == "match_tolerance_exceeded"

        b1 = await approve_bill_match_override(
            db,
            principal=maker,
            bill_id=b1.id,
            payload=ApMatchOverrideRequest(
                expected_version=b1.version, reason="Approved supplier surcharge"
            ),
            idempotency_key="ppv-1-ov",
        )
        # B7: Relevant draft edit invalidates override approval!
        b1 = await update_bill(
            db,
            principal=maker,
            bill_id=b1.id,
            payload=ApBillUpdate(expected_version=b1.version, price_mode="exclusive"),
        )
        assert b1.match_status == ApMatchStatus.MISMATCH_PENDING_OVERRIDE
        b1 = await approve_bill_match_override(
            db,
            principal=maker,
            bill_id=b1.id,
            payload=ApMatchOverrideRequest(
                expected_version=b1.version, reason="Re-approved after review"
            ),
            idempotency_key="ppv-1-ov2",
        )
        b1 = await post_bill(
            db,
            principal=maker,
            bill_id=b1.id,
            payload=ApPostRequest(expected_version=b1.version),
            idempotency_key="ppv-1-p",
        )
        assert b1.journal_entry_id is not None
        je1 = await _dump_je(db, b1.journal_entry_id, code_by_id)
        print("JOURNAL ppv_unfavorable_igst:", je1)
        assert je1 == [
            ("2150", Decimal("600.00"), Decimal("0.00")),
            ("5150", Decimal("60.00"), Decimal("0.00")),
            ("1453", Decimal("118.80"), Decimal("0.00")),
            ("2100", Decimal("0.00"), Decimal("778.80")),
        ]

        # Bill remaining 4 @ 95.00 (favorable PPV = -20.00) + 18% IGST
        b2 = await create_bill(
            db,
            principal=maker,
            payload=ApBillCreate(
                bill_kind=ApBillKind.PO_GRN,
                supplier_id=sup.id,
                purchase_order_id=po_id,
                supplier_invoice_number="PPV-FAV",
                supplier_invoice_date=today,
                posting_date=today,
                due_date=today,
                lines=[
                    ApBillLineInput(
                        po_line_id=po_line_id,
                        grn_line_id=grn_line_id,
                        tax_rate_id=gst18.id,
                        description="Widget Fav",
                        hsn_sac_code="8471",
                        quantity=Decimal("4.0000"),
                        unit_price=Decimal("95.0000"),
                        itc_eligibility=ItcEligibility.ELIGIBLE,
                    )
                ],
            ),
            idempotency_key="ppv-2-c",
        )
        b2 = await approve_bill_match_override(
            db,
            principal=maker,
            bill_id=b2.id,
            payload=ApMatchOverrideRequest(
                expected_version=b2.version, reason="Favorable rebate"
            ),
            idempotency_key="ppv-2-ov",
        )
        b2 = await post_bill(
            db,
            principal=maker,
            bill_id=b2.id,
            payload=ApPostRequest(expected_version=b2.version),
            idempotency_key="ppv-2-p",
        )
        assert b2.journal_entry_id is not None
        je2 = await _dump_je(db, b2.journal_entry_id, code_by_id)
        print("JOURNAL ppv_favorable_igst:", je2)
        assert je2 == [
            ("2150", Decimal("400.00"), Decimal("0.00")),
            ("5150", Decimal("0.00"), Decimal("20.00")),
            ("1453", Decimal("68.40"), Decimal("0.00")),
            ("2100", Decimal("0.00"), Decimal("448.40")),
        ]

        inv_rec = await get_inventory_control_reconciliation(
            db, principal=maker, as_of_date=today
        )
        grni_rec = await get_grni_control_reconciliation(db, principal=maker, as_of_date=today)
        assert inv_rec.gl_on_hand_balance == Decimal("400.00")
        assert inv_rec.variance_on_hand == Decimal("0.00")
        assert grni_rec.gl_grni_balance == Decimal("0.00") and grni_rec.is_reconciled


@pytest.mark.asyncio
async def test_inclusive_gst_round_off_blocked_itc_and_rcm_rejected() -> None:
    """Inclusive GST + rupee_nearest round-off + 5650 blocked ITC + #4/#9/#11 rejections."""
    env = await _make_ap_env(rounding_mode="rupee_nearest")
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    sup: ProcSupplier = env["sup"]  # type: ignore[assignment]
    gst18: FinTaxRate = env["gst18"]  # type: ignore[assignment]
    acct_by_code: dict[str, uuid.UUID] = env["acct_by_code"]  # type: ignore[assignment]
    code_by_id: dict[uuid.UUID, str] = env["code_by_id"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]

    async with factory.begin() as db:
        # 1. Blocked ITC on expense standalone bill with inclusive GST + Sec 170 round-off
        b = await create_bill(
            db,
            principal=maker,
            payload=ApBillCreate(
                bill_kind=ApBillKind.STANDALONE,
                standalone_classification=ApStandaloneClassification.EXPENSE,
                supplier_id=sup.id,
                supplier_invoice_number="BLK-01",
                supplier_invoice_date=today,
                posting_date=today,
                due_date=today,
                price_mode="inclusive",
                lines=[
                    ApBillLineInput(
                        debit_account_id=acct_by_code["5200"],
                        tax_rate_id=gst18.id,
                        description="Team lunch (Sec 17(5) blocked ITC)",
                        hsn_sac_code="9963",
                        quantity=Decimal("1.0000"),
                        unit_price=Decimal("118.5000"),
                        itc_eligibility=ItcEligibility.INELIGIBLE,
                    )
                ],
            ),
            idempotency_key="blk-c",
        )
        b = await post_bill(
            db,
            principal=maker,
            bill_id=b.id,
            payload=ApPostRequest(expected_version=b.version),
            idempotency_key="blk-p",
        )
        assert b.journal_entry_id is not None
        assert b.grand_total == Decimal("119.00")
        assert b.round_off_amount == Decimal("0.50")
        assert b.ineligible_itc_total == Decimal("18.08")
        je = await _dump_je(db, b.journal_entry_id, code_by_id)
        print("JOURNAL blocked_itc_inclusive_round_off:", je)
        assert je == [
            ("5200", Decimal("100.42"), Decimal("0.00")),
            ("5650", Decimal("18.08"), Decimal("0.00")),
            ("5950", Decimal("0.50"), Decimal("0.00")),
            ("2100", Decimal("0.00"), Decimal("119.00")),
        ]

        # 2. Blocked ITC on asset line MUST fail 422
        with pytest.raises(AppError) as exc_cap:
            await create_bill(
                db,
                principal=maker,
                payload=ApBillCreate(
                    bill_kind=ApBillKind.STANDALONE,
                    standalone_classification=ApStandaloneClassification.ASSET,
                    supplier_id=sup.id,
                    supplier_invoice_number="BLK-CAP",
                    supplier_invoice_date=today,
                    posting_date=today,
                    due_date=today,
                    lines=[
                        ApBillLineInput(
                            debit_account_id=acct_by_code["1510"],
                            tax_rate_id=gst18.id,
                            description="Vehicle capital good",
                            hsn_sac_code="8703",
                            quantity=Decimal("1.0000"),
                            unit_price=Decimal("1000.0000"),
                            itc_eligibility=ItcEligibility.INELIGIBLE,
                        )
                    ],
                ),
                idempotency_key="blk-cap-fail",
            )
        assert exc_cap.value.code == "blocked_itc_capitalization_review_required"

        # 3. ALL RCM requests rejected 422 unsupported_rcm_scenario
        with pytest.raises(AppError) as exc_rcm:
            await create_bill(
                db,
                principal=maker,
                payload=ApBillCreate(
                    bill_kind=ApBillKind.STANDALONE,
                    standalone_classification=ApStandaloneClassification.EXPENSE,
                    supplier_id=sup.id,
                    supplier_invoice_number="RCM-01",
                    supplier_invoice_date=today,
                    posting_date=today,
                    due_date=today,
                    reverse_charge=True,
                    lines=[
                        ApBillLineInput(
                            debit_account_id=acct_by_code["5200"],
                            description="GTA service",
                            quantity=Decimal("1.0000"),
                            unit_price=Decimal("1000.0000"),
                        )
                    ],
                ),
                idempotency_key="rcm-fail",
            )
        assert exc_rcm.value.status_code == 422
        assert exc_rcm.value.code == "unsupported_rcm_scenario"


@pytest.mark.asyncio
async def test_b1_note_directions_void_and_historical_ap_recon() -> None:
    """B1: DNAP decreases 2100 AP; CNAP increases 2100 AP; exact reciprocal void."""
    env = await _make_ap_env()
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    sup: ProcSupplier = env["sup"]  # type: ignore[assignment]
    gst18: FinTaxRate = env["gst18"]  # type: ignore[assignment]
    acct_by_code: dict[str, uuid.UUID] = env["acct_by_code"]  # type: ignore[assignment]
    code_by_id: dict[uuid.UUID, str] = env["code_by_id"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]

    async with factory.begin() as db:
        bill = await create_bill(
            db,
            principal=maker,
            payload=ApBillCreate(
                bill_kind=ApBillKind.STANDALONE,
                standalone_classification=ApStandaloneClassification.EXPENSE,
                supplier_id=sup.id,
                supplier_invoice_number="B1-BILL",
                supplier_invoice_date=today,
                posting_date=today,
                due_date=today,
                lines=[
                    ApBillLineInput(
                        debit_account_id=acct_by_code["5200"],
                        tax_rate_id=gst18.id,
                        description="Software hosting",
                        hsn_sac_code="9983",
                        quantity=Decimal("1.0000"),
                        unit_price=Decimal("1000.0000"),
                        itc_eligibility=ItcEligibility.ELIGIBLE,
                    )
                ],
            ),
            idempotency_key="b1-b-c",
        )
        bill = await post_bill(
            db,
            principal=maker,
            bill_id=bill.id,
            payload=ApPostRequest(expected_version=bill.version),
            idempotency_key="b1-b-p",
        )
        bl_id = bill.lines[0].id

        # Debit note (DNAP-): reduces AP by 236.00 (200 + 18% GST)
        dn = await create_ap_note(
            db,
            principal=maker,
            payload=ApNoteCreate(
                note_type=ApNoteType.DEBIT_NOTE,
                original_bill_id=bill.id,
                supplier_note_number="dn-01",
                supplier_note_date=today,
                posting_date=today,
                reason_code=ApNoteReasonCode.PRICE_CORRECTION,
                lines=[
                    ApNoteLineInput(
                        original_bill_line_id=bl_id,
                        offset_account_id=acct_by_code["5200"],
                        tax_rate_id=gst18.id,
                        description="Rebate",
                        quantity=Decimal("1.0000"),
                        unit_price=Decimal("200.0000"),
                        itc_eligibility=ItcEligibility.ELIGIBLE,
                    )
                ],
            ),
            idempotency_key="b1-dn-c",
        )
        assert dn.restores_qty is False
        dn = await post_ap_note(
            db,
            principal=maker,
            note_id=dn.id,
            payload=ApPostRequest(expected_version=dn.version),
            idempotency_key="b1-dn-p",
        )
        assert dn.note_number is not None and dn.note_number.startswith("DNAP-")
        assert dn.journal_entry_id is not None
        je_dn = await _dump_je(db, dn.journal_entry_id, code_by_id)
        print("JOURNAL b1_debit_note:", je_dn)
        assert je_dn == [
            ("2100", Decimal("236.00"), Decimal("0.00")),
            ("5200", Decimal("0.00"), Decimal("200.00")),
            ("1451", Decimal("0.00"), Decimal("18.00")),
            ("1452", Decimal("0.00"), Decimal("18.00")),
        ]

        # Credit note (CNAP-): increases AP by 118.00 (100 + 18% GST)
        cn = await create_ap_note(
            db,
            principal=maker,
            payload=ApNoteCreate(
                note_type=ApNoteType.CREDIT_NOTE,
                original_bill_id=bill.id,
                supplier_note_number="cn-01",
                supplier_note_date=today,
                posting_date=today,
                reason_code=ApNoteReasonCode.PRICE_CORRECTION,
                lines=[
                    ApNoteLineInput(
                        original_bill_line_id=bl_id,
                        offset_account_id=acct_by_code["5200"],
                        tax_rate_id=gst18.id,
                        description="Extra seats",
                        quantity=Decimal("1.0000"),
                        unit_price=Decimal("100.0000"),
                        itc_eligibility=ItcEligibility.ELIGIBLE,
                    )
                ],
            ),
            idempotency_key="b1-cn-c",
        )
        cn = await post_ap_note(
            db,
            principal=maker,
            note_id=cn.id,
            payload=ApPostRequest(expected_version=cn.version),
            idempotency_key="b1-cn-p",
        )
        assert cn.note_number is not None and cn.note_number.startswith("CNAP-")
        assert cn.journal_entry_id is not None
        je_cn = await _dump_je(db, cn.journal_entry_id, code_by_id)
        print("JOURNAL b1_credit_note:", je_cn)
        assert je_cn == [
            ("2100", Decimal("0.00"), Decimal("118.00")),
            ("5200", Decimal("100.00"), Decimal("0.00")),
            ("1451", Decimal("9.00"), Decimal("0.00")),
            ("1452", Decimal("9.00"), Decimal("0.00")),
        ]

        # RCM update on draft rejected
        dn_tmp = await create_ap_note(
            db,
            principal=maker,
            payload=ApNoteCreate(
                note_type=ApNoteType.DEBIT_NOTE,
                original_bill_id=bill.id,
                supplier_note_number="dn-rcm-chk",
                supplier_note_date=today,
                posting_date=today,
                reason_code=ApNoteReasonCode.OTHER,
                lines=[
                    ApNoteLineInput(
                        original_bill_line_id=bl_id,
                        offset_account_id=acct_by_code["5200"],
                        description="Temp",
                        quantity=Decimal("1.0000"),
                        unit_price=Decimal("10.0000"),
                    )
                ],
            ),
            idempotency_key="b1-rcm-chk",
        )
        with pytest.raises(AppError) as exc_rcm:
            await update_ap_note(
                db,
                principal=maker,
                note_id=dn_tmp.id,
                payload=ApNoteUpdate(expected_version=dn_tmp.version, reverse_charge=True),
            )
        assert exc_rcm.value.code == "unsupported_rcm_scenario"

        # 1180 + 118 - 236 = 1062.00
        rec = await get_ap_control_reconciliation(db, principal=maker, as_of_date=today)
        out = await get_supplier_outstanding(
            db, principal=maker, supplier_id=sup.id, as_of_date=today
        )
        assert rec.subledger_balance == Decimal("1062.00")
        assert rec.gl_control_balance == Decimal("1062.00")
        assert rec.is_reconciled
        assert out.outstanding_balance == Decimal("1062.00")

        # Void credit note -> back to 1180 - 236 = 944.00
        cn_v = await void_ap_note(
            db,
            principal=maker,
            note_id=cn.id,
            payload=ApVoidRequest(
                expected_version=cn.version, void_date=today, reason="Entered in error"
            ),
            idempotency_key="b1-cn-v",
        )
        assert cn_v.status == ApNoteStatus.VOID
        assert cn_v.reversal_journal_entry_id is not None
        rec2 = await get_ap_control_reconciliation(db, principal=maker, as_of_date=today)
        assert rec2.subledger_balance == Decimal("944.00")
        assert rec2.gl_control_balance == Decimal("944.00")
        assert rec2.is_reconciled


@pytest.mark.asyncio
async def test_b2_duplicate_normalization_fy_code_and_cross_period_drafts() -> None:
    """B2: Normalized whitespace/case + non-null FY identity independent of GL FY rows."""
    assert normalize_supplier_doc_number("  inv -  001\tab ") == "INV - 001 AB"
    assert compute_supplier_doc_fy_code(date(2026, 3, 31), 4) == "FY2025-26"
    assert compute_supplier_doc_fy_code(date(2026, 4, 1), 4) == "FY2026-27"
    assert compute_supplier_doc_fy_code(date(2026, 12, 22), 1) == "FY2026"

    env = await _make_ap_env(fy_start_month=4)
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    sup: ProcSupplier = env["sup"]  # type: ignore[assignment]
    acct_by_code: dict[str, uuid.UUID] = env["acct_by_code"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]

    # Pick a supplier invoice date in an earlier FY with NO fin_fiscal_years row!
    inv_date_no_fy = date(today.year - 3, 5, 10)
    async with factory.begin() as db:
        b1 = await create_bill(
            db,
            principal=maker,
            payload=ApBillCreate(
                bill_kind=ApBillKind.STANDALONE,
                standalone_classification=ApStandaloneClassification.EXPENSE,
                supplier_id=sup.id,
                supplier_invoice_number="inv  99 / a",
                supplier_invoice_date=inv_date_no_fy,
                posting_date=today,
                due_date=today,
                lines=[
                    ApBillLineInput(
                        debit_account_id=acct_by_code["5200"],
                        description="Prior FY invoice",
                        quantity=Decimal("1.0000"),
                        unit_price=Decimal("100.0000"),
                    )
                ],
            ),
            idempotency_key="b2-1",
        )
        assert b1.supplier_invoice_fy_code.startswith("FY")
        assert b1.normalized_supplier_invoice_number == "INV 99 / A"

    # Duplicate draft with different casing/spacing and different posting_date fails 409!
    with pytest.raises(AppError) as exc_dup:
        async with factory.begin() as db:
            await create_bill(
                db,
                principal=maker,
                payload=ApBillCreate(
                    bill_kind=ApBillKind.STANDALONE,
                    standalone_classification=ApStandaloneClassification.EXPENSE,
                    supplier_id=sup.id,
                    supplier_invoice_number="  INV 99 / A  ",
                    supplier_invoice_date=inv_date_no_fy + timedelta(days=5),
                    posting_date=(
                        today - timedelta(days=1)
                        if today.month == 12 and today.day == 31
                        else today + timedelta(days=1)
                    ),
                    due_date=today + timedelta(days=1),
                    lines=[
                        ApBillLineInput(
                            debit_account_id=acct_by_code["5200"],
                            description="Dup",
                            quantity=Decimal("1.0000"),
                            unit_price=Decimal("100.0000"),
                        )
                    ],
                ),
                idempotency_key="b2-2",
            )
    assert exc_dup.value.code == "duplicate_supplier_invoice"


@pytest.mark.asyncio
async def test_b3_opening_seeded_option1_and_b5_rts_after_billing_settlement() -> None:
    """B3/B4/B5: Unseeded RTS -> opening_seeded -> billed RTS -> DNAP settlement -> 0.00."""
    env = await _make_ap_env(activate_inv_gl=False)
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    settings: OrganizationSetting = env["settings"]  # type: ignore[assignment]
    sup: ProcSupplier = env["sup"]  # type: ignore[assignment]
    code_by_id: dict[uuid.UUID, str] = env["code_by_id"]  # type: ignore[assignment]
    cutover = org_today(settings)

    async with factory.begin() as db:
        # Pre-cutover GRN of 10 @ 100.00 (no GL JE yet)
        po_id, po_line_id, grn_id, grn_line_id = await _create_po_and_grn(
            db, env, qty=Decimal("10.0000"), unit_cost=Decimal("100.0000"), receive_date=cutover
        )
        # Activate 3D-2a with 6 units opening_seeded @ 98.00 (4 remain unseeded!)
        await activate_inventory_gl(
            db,
            principal=maker,
            payload=InventoryGlActivateRequest(
                cutover_date=cutover,
                confirm_cutover_date=cutover,
                opening_grn_lines=[
                    OpeningGrnLineInput(
                        grn_line_id=grn_line_id,
                        quantity=Decimal("6.0000"),
                        unit_cost=Decimal("98.0000"),
                    )
                ],
            ),
            idempotency_key="act-b3",
        )
        # Bill all 6 opening_seeded units @ 98.00 (588.00)
        b1 = await create_bill_from_grn(
            db,
            principal=maker,
            grn_id=grn_id,  # type: ignore[arg-type]
            payload=ApBillFromGrnRequest(
                supplier_invoice_number="SEED-BILL-1",
                supplier_invoice_date=cutover,
                posting_date=cutover,
                due_date=cutover,
            ),
            idempotency_key="seed-bill-c",
        )
        assert b1.lines[0].quantity == Decimal("6.0000")
        assert b1.lines[0].unit_price == Decimal("98.0000")
        # Override needed because PO effective cost is 100.00 vs seeded 98.00
        b1 = await approve_bill_match_override(
            db,
            principal=maker,
            bill_id=b1.id,
            payload=ApMatchOverrideRequest(
                expected_version=b1.version, reason="Frozen opening_seeded unit cost 98.00"
            ),
            idempotency_key="seed-bill-ov",
        )
        b1 = await post_bill(
            db,
            principal=maker,
            bill_id=b1.id,
            payload=ApPostRequest(expected_version=b1.version),
            idempotency_key="seed-bill-p",
        )
        assert b1.lines[0].grni_amount == Decimal("588.00")

        # RTS 6 units using Option 1 'auto': 4 unseeded (@100 -> 5600) + 2 billed (@98 -> 2150)
        grn_row = await db.scalar(select(ProcGoodsReceipt).where(ProcGoodsReceipt.id == grn_id))
        assert grn_row is not None
        await reverse_goods_receipt(
            db,
            principal=maker,
            grn_id=grn_row.id,
            payload=GoodsReceiptReverseRequest(
                expected_version=grn_row.version,
                reason="Mixed unseeded + billed return",
                lines=[
                    GoodsReceiptReversalLineInput(
                        grn_line_id=grn_line_id,
                        quantity_returned=Decimal("6.0000"),
                        return_attribution="auto",
                    )
                ],
            ),
            idempotency_key="b3-rts-mixed",
        )
        rl = await db.scalar(
            select(ProcGoodsReceiptReversalLine).where(
                ProcGoodsReceiptReversalLine.grn_line_id == grn_line_id
            )
        )
        assert rl is not None
        assert rl.legacy_qty_reversed == Decimal("4.0000")
        assert rl.legacy_adj_debit_amount == Decimal("400.00")
        assert rl.billed_qty_returned == Decimal("2.0000")
        assert rl.billed_grni_debit_amount == Decimal("196.00")

        # Voiding bill while already_billed RTS exists MUST fail 409 bill_has_billed_returns!
        with pytest.raises(AppError) as exc_v:
            await void_bill(
                db,
                principal=maker,
                bill_id=b1.id,
                payload=ApVoidRequest(
                    expected_version=b1.version, void_date=cutover, reason="Try void"
                ),
                idempotency_key="b3-void-blocked",
            )
        assert exc_v.value.code == "bill_has_billed_returns"

        # Settle the 2 already_billed units via AP Debit Note (DNAP-)
        dn = await create_ap_note(
            db,
            principal=maker,
            payload=ApNoteCreate(
                note_type=ApNoteType.DEBIT_NOTE,
                original_bill_id=b1.id,
                supplier_note_number="DN-RTS-01",
                supplier_note_date=cutover,
                posting_date=cutover,
                reason_code=ApNoteReasonCode.PURCHASE_RETURN,
                lines=[
                    ApNoteLineInput(
                        original_bill_line_id=b1.lines[0].id,
                        grn_reversal_line_id=rl.id,
                        is_quantity_settlement=True,
                        description="Credit for 2 returned units",
                        quantity=Decimal("2.0000"),
                        unit_price=Decimal("98.0000"),
                    )
                ],
            ),
            idempotency_key="b5-dn-c",
        )
        dn = await post_ap_note(
            db,
            principal=maker,
            note_id=dn.id,
            payload=ApPostRequest(expected_version=dn.version),
            idempotency_key="b5-dn-p",
        )
        assert dn.journal_entry_id is not None
        je_dn = await _dump_je(db, dn.journal_entry_id, code_by_id)
        print("JOURNAL b5_rts_settlement_debit_note:", je_dn)
        assert je_dn == [
            ("2100", Decimal("196.00"), Decimal("0.00")),
            ("2150", Decimal("0.00"), Decimal("196.00")),
        ]

        # Duplicate over-settlement of the same reversal line MUST fail 409!
        with pytest.raises(AppError) as exc_os:
            await create_ap_note(
                db,
                principal=maker,
                payload=ApNoteCreate(
                    note_type=ApNoteType.DEBIT_NOTE,
                    original_bill_id=b1.id,
                    supplier_note_number="DN-RTS-DUP",
                    supplier_note_date=cutover,
                    posting_date=cutover,
                    reason_code=ApNoteReasonCode.PURCHASE_RETURN,
                    lines=[
                        ApNoteLineInput(
                            original_bill_line_id=b1.lines[0].id,
                            grn_reversal_line_id=rl.id,
                            is_quantity_settlement=True,
                            description="Duplicate settlement",
                            quantity=Decimal("0.0001"),
                            unit_price=Decimal("98.0000"),
                        )
                    ],
                ),
                idempotency_key="b5-dn-dup",
            )
        assert exc_os.value.code == "rts_over_settlement_blocked"

        grni_rec = await get_grni_control_reconciliation(db, principal=maker, as_of_date=cutover)
        ap_rec = await get_ap_control_reconciliation(db, principal=maker, as_of_date=cutover)
        print("RECON b3_b5_grni:", grni_rec.model_dump(mode="json"))
        assert grni_rec.is_reconciled
        assert grni_rec.gl_grni_balance == Decimal("0.00")
        assert ap_rec.is_reconciled
        assert ap_rec.gl_control_balance == Decimal("392.00")
        _ = (po_id, po_line_id, sup)


@pytest.mark.asyncio
async def test_b6_legacy_unposted_inactive_org_and_controlled_accounts_blocked() -> None:
    """B6: legacy_unposted blocked; legacy standalone needs justification; blocks 1300/1310/2150."""
    env = await _make_ap_env(activate_inv_gl=False)
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    settings: OrganizationSetting = env["settings"]  # type: ignore[assignment]
    sup: ProcSupplier = env["sup"]  # type: ignore[assignment]
    acct_by_code: dict[str, uuid.UUID] = env["acct_by_code"]  # type: ignore[assignment]
    today = org_today(settings)

    async with factory.begin() as db:
        po_id, po_line_id, _grn_id, grn_line_id = await _create_po_and_grn(
            db, env, qty=Decimal("5.0000"), unit_cost=Decimal("50.0000"), receive_date=today
        )
        # Inactive org rejects po_grn
        with pytest.raises(AppError) as exc_inact:
            await create_bill(
                db,
                principal=maker,
                payload=ApBillCreate(
                    bill_kind=ApBillKind.PO_GRN,
                    supplier_id=sup.id,
                    purchase_order_id=po_id,
                    supplier_invoice_number="INACT-GRN",
                    supplier_invoice_date=today,
                    posting_date=today,
                    due_date=today,
                    lines=[
                        ApBillLineInput(
                            po_line_id=po_line_id,
                            grn_line_id=grn_line_id,
                            description="Should fail",
                            quantity=Decimal("1.0000"),
                            unit_price=Decimal("50.0000"),
                        )
                    ],
                ),
                idempotency_key="inact-grn",
            )
        assert exc_inact.value.code == "inventory_gl_not_enabled_for_grn_bill"

        # Activate with empty opening_grn_lines -> GRN line becomes legacy_unposted!
        await activate_inventory_gl(
            db,
            principal=maker,
            payload=InventoryGlActivateRequest(
                cutover_date=today, confirm_cutover_date=today, opening_grn_lines=[]
            ),
            idempotency_key="act-empty",
        )
        with pytest.raises(AppError) as exc_leg:
            await create_bill(
                db,
                principal=maker,
                payload=ApBillCreate(
                    bill_kind=ApBillKind.PO_GRN,
                    supplier_id=sup.id,
                    purchase_order_id=po_id,
                    supplier_invoice_number="LEG-GRN",
                    supplier_invoice_date=today,
                    posting_date=today,
                    due_date=today,
                    lines=[
                        ApBillLineInput(
                            po_line_id=po_line_id,
                            grn_line_id=grn_line_id,
                            description="Legacy",
                            quantity=Decimal("1.0000"),
                            unit_price=Decimal("50.0000"),
                        )
                    ],
                ),
                idempotency_key="leg-grn",
            )
        assert exc_leg.value.code == "legacy_unposted_grn_blocked"

        # Standalone legacy_pre_cutover_goods requires justification
        with pytest.raises(AppError):
            await create_bill(
                db,
                principal=maker,
                payload=ApBillCreate(
                    bill_kind=ApBillKind.STANDALONE,
                    standalone_classification=ApStandaloneClassification.LEGACY_PRE_CUTOVER_GOODS,
                    supplier_id=sup.id,
                    supplier_invoice_number="LEG-SA-NOJUST",
                    supplier_invoice_date=today,
                    posting_date=today,
                    due_date=today,
                    lines=[
                        ApBillLineInput(
                            debit_account_id=acct_by_code["5600"],
                            description="No justification",
                            quantity=Decimal("1.0000"),
                            unit_price=Decimal("50.0000"),
                        )
                    ],
                ),
                idempotency_key="leg-sa-nojust",
            )

        # Standalone bill debiting 1300 / 1310 / 2150 MUST be blocked
        for code in ("1300", "1310", "2150"):
            with pytest.raises(AppError) as exc_ctrl:
                await create_bill(
                    db,
                    principal=maker,
                    payload=ApBillCreate(
                        bill_kind=ApBillKind.STANDALONE,
                        standalone_classification=ApStandaloneClassification.LEGACY_PRE_CUTOVER_GOODS,
                        standalone_justification="Pre-cutover vendor invoice received late",
                        supplier_id=sup.id,
                        supplier_invoice_number=f"LEG-SA-{code}",
                        supplier_invoice_date=today,
                        posting_date=today,
                        due_date=today,
                        lines=[
                            ApBillLineInput(
                                debit_account_id=acct_by_code[code],
                                description="Forbidden controlled acct",
                                quantity=Decimal("1.0000"),
                                unit_price=Decimal("50.0000"),
                            )
                        ],
                    ),
                    idempotency_key=f"leg-ctrl-{code}",
                )
            assert exc_ctrl.value.code == "controlled_account_manual_posting_blocked"


@pytest.mark.asyncio
async def test_b7_discount_effective_price_zero_cost_po_and_overbilling_blocked() -> None:
    """B7: Compare effective excl unit price after discount; zero-cost PO safe; no overbilling."""
    env = await _make_ap_env()
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    sup: ProcSupplier = env["sup"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]

    async with factory.begin() as db:
        po_id, po_line_id, _grn_id, grn_line_id = await _create_po_and_grn(
            db,
            env,
            qty=Decimal("5.0000"),
            unit_cost=Decimal("100.0000"),
            discount_pct=Decimal("0.00"),
        )
        # Unit price 125.00 with 20% discount => effective 100.00 => MATCHED!
        b_disc = await create_bill(
            db,
            principal=maker,
            payload=ApBillCreate(
                bill_kind=ApBillKind.PO_GRN,
                supplier_id=sup.id,
                purchase_order_id=po_id,
                supplier_invoice_number="B7-DISC",
                supplier_invoice_date=today,
                posting_date=today,
                due_date=today,
                lines=[
                    ApBillLineInput(
                        po_line_id=po_line_id,
                        grn_line_id=grn_line_id,
                        description="Discounted match",
                        quantity=Decimal("5.0000"),
                        unit_price=Decimal("125.0000"),
                        discount_pct=Decimal("20.00"),
                    )
                ],
            ),
            idempotency_key="b7-disc",
        )
        assert b_disc.match_status == ApMatchStatus.MATCHED
        assert b_disc.lines[0].effective_unit_price == Decimal("100.0000")

        # Overbilling hard-blocked (qty 6 > 5)
        with pytest.raises(AppError) as exc_ov:
            await create_bill(
                db,
                principal=maker,
                payload=ApBillCreate(
                    bill_kind=ApBillKind.PO_GRN,
                    supplier_id=sup.id,
                    purchase_order_id=po_id,
                    supplier_invoice_number="B7-OVER",
                    supplier_invoice_date=today,
                    posting_date=today,
                    due_date=today,
                    lines=[
                        ApBillLineInput(
                            po_line_id=po_line_id,
                            grn_line_id=grn_line_id,
                            description="Overbill",
                            quantity=Decimal("6.0000"),
                            unit_price=Decimal("100.0000"),
                        )
                    ],
                ),
                idempotency_key="b7-over",
            )
        assert exc_ov.value.code == "over_billing_blocked"

        # Zero-cost PO line safe (no division by zero!)
        po0_id, po0_line_id, _g0, gl0_id = await _create_po_and_grn(
            db, env, qty=Decimal("2.0000"), unit_cost=Decimal("0.0000")
        )
        b_zero = await create_bill(
            db,
            principal=maker,
            payload=ApBillCreate(
                bill_kind=ApBillKind.PO_GRN,
                supplier_id=sup.id,
                purchase_order_id=po0_id,
                supplier_invoice_number="B7-ZERO-MM",
                supplier_invoice_date=today,
                posting_date=today,
                due_date=today,
                lines=[
                    ApBillLineInput(
                        po_line_id=po0_line_id,
                        grn_line_id=gl0_id,
                        description="Nonzero on zero-cost PO",
                        quantity=Decimal("2.0000"),
                        unit_price=Decimal("10.0000"),
                    )
                ],
            ),
            idempotency_key="b7-zero",
        )
        assert b_zero.match_status == ApMatchStatus.MISMATCH_PENDING_OVERRIDE


@pytest.mark.asyncio
async def test_b8_sod_period_system_je_immutability_and_12_manual_ap_je() -> None:
    """B8/#12: SoD enforced, AP system JEs immutable, manual JE to 2100 shown in manual_or_other."""
    env = await _make_ap_env(allow_self_issue_bill=False)
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    checker: TenantPrincipalContext = env["checker"]  # type: ignore[assignment]
    sup: ProcSupplier = env["sup"]  # type: ignore[assignment]
    acct_by_code: dict[str, uuid.UUID] = env["acct_by_code"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]

    async with factory.begin() as db:
        bill = await create_bill(
            db,
            principal=maker,
            payload=ApBillCreate(
                bill_kind=ApBillKind.STANDALONE,
                standalone_classification=ApStandaloneClassification.EXPENSE,
                supplier_id=sup.id,
                supplier_invoice_number="B8-SOD",
                supplier_invoice_date=today,
                posting_date=today,
                due_date=today,
                lines=[
                    ApBillLineInput(
                        debit_account_id=acct_by_code["5200"],
                        description="Office rent",
                        quantity=Decimal("1.0000"),
                        unit_price=Decimal("500.0000"),
                    )
                ],
            ),
            idempotency_key="b8-c",
        )
        # Maker cannot post own bill when SoD is enabled
        with pytest.raises(ForbiddenError):
            await post_bill(
                db,
                principal=maker,
                bill_id=bill.id,
                payload=ApPostRequest(expected_version=bill.version),
                idempotency_key="b8-self-fail",
            )
        # Checker posts cleanly
        posted = await post_bill(
            db,
            principal=checker,
            bill_id=bill.id,
            payload=ApPostRequest(expected_version=bill.version),
            idempotency_key="b8-chk-p",
        )
        assert posted.journal_entry_id is not None

        # Generic journal edit/delete/reverse of AP system JE MUST be blocked!
        je_row = await db.scalar(
            select(FinJournalEntry).where(FinJournalEntry.id == posted.journal_entry_id)
        )
        assert je_row is not None
        with pytest.raises(AppError) as exc_rev:
            await reverse_journal_entry(
                db,
                principal=checker,
                entry_id=je_row.id,
                payload=JournalReverseRequest(
                    expected_version=je_row.version, reversal_date=today, reason="Bypass AP"
                ),
                idempotency_key="b8-je-rev-fail",
            )
        assert exc_rev.value.status_code == 409
        assert exc_rev.value.code == "system_journal_immutable"
        with pytest.raises(AppError) as exc_upd:
            await update_journal_entry(
                db,
                principal=checker,
                entry_id=je_row.id,
                payload=JournalEntryUpdate(
                    expected_version=je_row.version, description="Tamper"
                ),
            )
        assert exc_upd.value.status_code == 409
        assert exc_upd.value.code in ("system_journal_immutable", "journal_not_draft")
        with pytest.raises(AppError) as exc_del:
            await delete_journal_entry(
                db,
                principal=checker,
                entry_id=je_row.id,
                expected_version=je_row.version,
            )
        assert exc_del.value.status_code == 409
        assert exc_del.value.code in ("system_journal_immutable", "journal_not_draft")

        # #12: Manual JE to 2100 AP IS allowed and surfaced separately in manual_or_other!
        mje = await create_journal_entry(
            db,
            principal=checker,
            payload=JournalEntryCreate(
                posting_date=today,
                description="Manual AP accrual adjustment",
                lines=[
                    JournalLineInput(
                        account_id=acct_by_code["5200"],
                        debit_amount=Decimal("25.00"),
                        credit_amount=Decimal("0.00"),
                    ),
                    JournalLineInput(
                        account_id=acct_by_code["2100"],
                        debit_amount=Decimal("0.00"),
                        credit_amount=Decimal("25.00"),
                    ),
                ],
            ),
            idempotency_key="b8-manual-ap-c",
        )
        await post_journal_entry(
            db,
            principal=checker,
            entry_id=mje.id,
            payload=JournalPostRequest(expected_version=mje.version),
            idempotency_key="b8-manual-ap-p",
        )
        rec = await get_ap_control_reconciliation(db, principal=checker, as_of_date=today)
        assert rec.subledger_balance == Decimal("500.00")
        assert rec.gl_ap_module_posted == Decimal("500.00")
        assert rec.gl_manual_or_other == Decimal("25.00")
        assert rec.gl_control_balance == Decimal("525.00")
        assert rec.variance == Decimal("-25.00")
        assert rec.is_reconciled is False

        # Void outside original period blocked (works on any month, including Jan 1).
        periods = await list_periods(db, principal=checker)
        cur_period = next(p for p in periods if p.start_date <= today <= p.end_date)
        earlier_period = next((p for p in periods if p.end_date < today), None)
        if earlier_period is not None:
            other_bill_date, other_void_date = earlier_period.start_date, today
        else:
            later_period = next(p for p in periods if p.start_date > today)
            other_bill_date, other_void_date = today, later_period.start_date
        jan_bill = await create_bill(
            db,
            principal=maker,
            payload=ApBillCreate(
                bill_kind=ApBillKind.STANDALONE,
                standalone_classification=ApStandaloneClassification.EXPENSE,
                supplier_id=sup.id,
                supplier_invoice_number="B8-JAN",
                supplier_invoice_date=other_bill_date,
                posting_date=other_bill_date,
                due_date=other_bill_date,
                lines=[
                    ApBillLineInput(
                        debit_account_id=acct_by_code["5200"],
                        description="Jan bill",
                        quantity=Decimal("1.0000"),
                        unit_price=Decimal("100.0000"),
                    )
                ],
            ),
            idempotency_key="b8-jan-c",
        )
        jan_bill = await post_bill(
            db,
            principal=checker,
            bill_id=jan_bill.id,
            payload=ApPostRequest(expected_version=jan_bill.version),
            idempotency_key="b8-jan-p",
        )
        with pytest.raises(AppError) as exc_out_p:
            await void_bill(
                db,
                principal=checker,
                bill_id=jan_bill.id,
                payload=ApVoidRequest(
                    expected_version=jan_bill.version,
                    void_date=other_void_date,
                    reason="Wrong period",
                ),
                idempotency_key="b8-void-wrong-period",
            )
        assert exc_out_p.value.code == "void_outside_original_period"

        # Soft-closed period blocks posting without override
        await soft_close_period(
            db,
            principal=checker,
            period_id=cur_period.id,
            payload=VersionActionRequest(expected_version=cur_period.version),
            idempotency_key="b8-soft-close",
        )
        closed_draft = await create_bill(
            db,
            principal=maker,
            payload=ApBillCreate(
                bill_kind=ApBillKind.STANDALONE,
                standalone_classification=ApStandaloneClassification.EXPENSE,
                supplier_id=sup.id,
                supplier_invoice_number="B8-CLOSED",
                supplier_invoice_date=today,
                posting_date=today,
                due_date=today,
                lines=[
                    ApBillLineInput(
                        debit_account_id=acct_by_code["5200"],
                        description="Closed period draft",
                        quantity=Decimal("1.0000"),
                        unit_price=Decimal("50.0000"),
                    )
                ],
            ),
            idempotency_key="b8-closed-c",
        )
        with pytest.raises(AppError) as exc_closed:
            await post_bill(
                db,
                principal=checker,
                bill_id=closed_draft.id,
                payload=ApPostRequest(expected_version=closed_draft.version),
                idempotency_key="b8-closed-p",
            )
        assert exc_closed.value.status_code == 422

        # Exports work cleanly
        bills_csv = await export_bills_csv(db, principal=checker)
        notes_csv = await export_ap_notes_csv(db, principal=checker)
        assert "B8-SOD" in bills_csv
        assert "note_number" in notes_csv


@pytest.mark.asyncio
async def test_b9_coa_collision_reported_without_overwrite_and_b10_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """B9: Backfill reports collisions without overwriting; B10: fails closed before connect."""
    env = await _make_ap_env()
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    org: Organization = env["org"]  # type: ignore[assignment]

    async with factory.begin() as db:
        # Remove subtype & rename existing 5650 to simulate a collision on custom account
        acct = await db.scalar(
            select(FinAccount).where(FinAccount.tenant_id == org.id, FinAccount.code == "5650")
        )
        assert acct is not None
        acct.account_subtype = None
        acct.name = "Custom User Expense"
        await db.flush()

        added, collisions = await backfill_ap_coa_accounts(db, tenant_id=org.id)
        assert added == 0
        assert len(collisions) == 1
        assert "5650" in collisions[0]
        await db.refresh(acct)
        assert acct.name == "Custom User Expense"

    # B10: QA_MODE rejects dev database URL before opening engine connection
    monkeypatch.setenv("QA_MODE", "1")
    monkeypatch.setenv("DISABLE_DOTENV", "1")
    monkeypatch.setenv("EXPECTED_DATABASE_NAME", "business_suite_qa")
    monkeypatch.setenv("EXPECTED_DB_HOST", "127.0.0.1")
    monkeypatch.setenv("EXPECTED_DB_PORT", "5432")
    monkeypatch.setenv("EXPECTED_RUNTIME_DB_USER", "qa_runtime")
    monkeypatch.setenv("EXPECTED_MIGRATION_DB_USER", "qa_migrator")
    monkeypatch.setenv("EXPECTED_DISCOVERY_DB_USER", "qa_discovery")
    monkeypatch.setenv("EXPECTED_REDIS_DB", "15")
    monkeypatch.setenv("EXPECTED_CELERY_BROKER_DB", "14")
    monkeypatch.setenv("EXPECTED_CELERY_RESULT_DB", "13")
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+psycopg://qa_runtime:x@127.0.0.1:5432/business_suite_qa"
    )
    monkeypatch.setenv(
        "MIGRATION_DATABASE_URL",
        "postgresql+psycopg://app_migrator:x@127.0.0.1:5432/business_suite",
    )
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:6379/15")
    monkeypatch.setenv("CELERY_BROKER_URL", "redis://127.0.0.1:6379/14")
    monkeypatch.setenv("CELERY_RESULT_BACKEND", "redis://127.0.0.1:6379/13")
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        with pytest.raises(DatabaseTargetGuardError):
            await run_backfill(catalog_only=True)
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_safeguard4_historical_grn_and_rts_mismatch_halts() -> None:
    """Safeguard #4: Historical rows missing 0020 metadata halt if JE or seeded cost diverges."""
    env = await _make_ap_env()
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    sup: ProcSupplier = env["sup"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]

    async with factory.begin() as db:
        po_id, po_line_id, grn_id, grn_line_id = await _create_po_and_grn(
            db, env, qty=Decimal("5.0000"), unit_cost=Decimal("100.0000")
        )
        # Simulate a pre-0020 post-cutover GRN line lacking grni_credit_amount whose JE differs
        gl = await db.scalar(
            select(ProcGoodsReceiptLine).where(ProcGoodsReceiptLine.id == grn_line_id)
        )
        grn = await db.scalar(select(ProcGoodsReceipt).where(ProcGoodsReceipt.id == grn_id))
        assert gl is not None and grn is not None and grn.journal_entry_id is not None
        gl.grni_credit_amount = None
        # Alter GL credit line on test DB to simulate unexplained residual (500 -> 499)
        je_lines = list(
            (
                await db.execute(
                    select(FinJournalLine).where(
                        FinJournalLine.journal_entry_id == grn.journal_entry_id
                    )
                )
            )
            .scalars()
            .all()
        )
        for jl in je_lines:
            if jl.credit_amount == Decimal("500.00"):
                jl.credit_amount = Decimal("499.00")
            elif jl.debit_amount == Decimal("500.00"):
                jl.debit_amount = Decimal("499.00")
        await db.flush()

        with pytest.raises(AppError) as exc_hist:
            await create_bill(
                db,
                principal=maker,
                payload=ApBillCreate(
                    bill_kind=ApBillKind.PO_GRN,
                    supplier_id=sup.id,
                    purchase_order_id=po_id,
                    supplier_invoice_number="HIST-FAIL",
                    supplier_invoice_date=today,
                    posting_date=today,
                    due_date=today,
                    lines=[
                        ApBillLineInput(
                            po_line_id=po_line_id,
                            grn_line_id=grn_line_id,
                            description="Should halt",
                            quantity=Decimal("1.0000"),
                            unit_price=Decimal("100.0000"),
                        )
                    ],
                ),
                idempotency_key="hist-fail",
            )
        assert exc_hist.value.status_code == 409
        assert exc_hist.value.code == "historical_grni_reconciliation_mismatch"


@pytest.mark.asyncio
async def test_composition_supplier_rejected_and_bill_void_reverses_exact_je() -> None:
    """Composition supplier cannot charge GST; void_bill reverses exact stored JE lines."""
    env_comp = await _make_ap_env(sup_reg_type="composition")
    factory_c: async_sessionmaker[AsyncSession] = env_comp["factory"]  # type: ignore[assignment]
    maker_c: TenantPrincipalContext = env_comp["maker"]  # type: ignore[assignment]
    sup_c: ProcSupplier = env_comp["sup"]  # type: ignore[assignment]
    gst_c: FinTaxRate = env_comp["gst18"]  # type: ignore[assignment]
    acct_c: dict[str, uuid.UUID] = env_comp["acct_by_code"]  # type: ignore[assignment]
    today_c: date = env_comp["today"]  # type: ignore[assignment]

    async with factory_c.begin() as db:
        with pytest.raises(AppError) as exc_comp:
            await create_bill(
                db,
                principal=maker_c,
                payload=ApBillCreate(
                    bill_kind=ApBillKind.STANDALONE,
                    standalone_classification=ApStandaloneClassification.EXPENSE,
                    supplier_id=sup_c.id,
                    supplier_invoice_number="COMP-GST",
                    supplier_invoice_date=today_c,
                    posting_date=today_c,
                    due_date=today_c,
                    lines=[
                        ApBillLineInput(
                            debit_account_id=acct_c["5200"],
                            tax_rate_id=gst_c.id,
                            description="Invalid GST from composition supplier",
                            hsn_sac_code="9983",
                            quantity=Decimal("1.0000"),
                            unit_price=Decimal("100.0000"),
                            itc_eligibility=ItcEligibility.ELIGIBLE,
                        )
                    ],
                ),
                idempotency_key="comp-fail",
            )
        assert exc_comp.value.status_code == 422
        assert exc_comp.value.code == "unsupported_gst_scenario"

    env = await _make_ap_env()
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    sup: ProcSupplier = env["sup"]  # type: ignore[assignment]
    code_by_id: dict[uuid.UUID, str] = env["code_by_id"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]

    async with factory.begin() as db:
        po_id, po_line_id, _grn_id, grn_line_id = await _create_po_and_grn(
            db, env, qty=Decimal("4.0000"), unit_cost=Decimal("75.0000")
        )
        b = await create_bill(
            db,
            principal=maker,
            payload=ApBillCreate(
                bill_kind=ApBillKind.PO_GRN,
                supplier_id=sup.id,
                purchase_order_id=po_id,
                supplier_invoice_number="VOID-HAPPY",
                supplier_invoice_date=today,
                posting_date=today,
                due_date=today,
                lines=[
                    ApBillLineInput(
                        po_line_id=po_line_id,
                        grn_line_id=grn_line_id,
                        description="To be voided",
                        quantity=Decimal("4.0000"),
                        unit_price=Decimal("75.0000"),
                    )
                ],
            ),
            idempotency_key="vh-c",
        )
        b = await post_bill(
            db,
            principal=maker,
            bill_id=b.id,
            payload=ApPostRequest(expected_version=b.version),
            idempotency_key="vh-p",
        )
        bv = await void_bill(
            db,
            principal=maker,
            bill_id=b.id,
            payload=ApVoidRequest(
                expected_version=b.version, void_date=today, reason="Duplicate paper entry"
            ),
            idempotency_key="vh-v",
        )
        assert bv.status == ApBillStatus.VOID
        assert bv.reversal_journal_entry_id is not None
        rev_je = await _dump_je(db, bv.reversal_journal_entry_id, code_by_id)
        print("JOURNAL bill_void_reversal:", rev_je)
        assert rev_je == [
            ("2150", Decimal("0.00"), Decimal("300.00")),
            ("2100", Decimal("300.00"), Decimal("0.00")),
        ]
        grni_rec = await get_grni_control_reconciliation(db, principal=maker, as_of_date=today)
        ap_rec = await get_ap_control_reconciliation(db, principal=maker, as_of_date=today)
        assert grni_rec.is_reconciled and grni_rec.gl_grni_balance == Decimal("300.00")
        assert ap_rec.is_reconciled and ap_rec.gl_control_balance == Decimal("0.00")


@pytest.mark.asyncio
async def test_inactive_org_allows_standalone_and_po_service() -> None:
    """Inactive Inventory GL orgs still permit standalone & po_service bills cleanly."""
    env = await _make_ap_env(activate_inv_gl=False)
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    sup: ProcSupplier = env["sup"]  # type: ignore[assignment]
    svc: SalesProduct = env["svc"]  # type: ignore[assignment]
    acct_by_code: dict[str, uuid.UUID] = env["acct_by_code"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]

    async with factory.begin() as db:
        po_id, po_line_id, _, _ = await _create_po_and_grn(
            db,
            env,
            qty=Decimal("2.0000"),
            unit_cost=Decimal("500.0000"),
            post_grn=False,
            product=svc,
        )
        sb = await create_bill(
            db,
            principal=maker,
            payload=ApBillCreate(
                bill_kind=ApBillKind.PO_SERVICE,
                supplier_id=sup.id,
                purchase_order_id=po_id,
                supplier_invoice_number="SVC-INACT-01",
                supplier_invoice_date=today,
                posting_date=today,
                due_date=today,
                lines=[
                    ApBillLineInput(
                        po_line_id=po_line_id,
                        debit_account_id=acct_by_code["5200"],
                        description="Consulting service",
                        quantity=Decimal("2.0000"),
                        unit_price=Decimal("500.0000"),
                    )
                ],
            ),
            idempotency_key="svc-inact-c",
        )
        sb = await post_bill(
            db,
            principal=maker,
            bill_id=sb.id,
            payload=ApPostRequest(expected_version=sb.version),
            idempotency_key="svc-inact-p",
        )
        assert sb.status == ApBillStatus.POSTED and sb.grand_total == Decimal("1000.00")
        ap_rec = await get_ap_control_reconciliation(db, principal=maker, as_of_date=today)
        assert ap_rec.is_reconciled and ap_rec.gl_control_balance == Decimal("1000.00")
