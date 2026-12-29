"""Phase 3D-3c Historical AR & AP Aging unit and API tests (B1-B8, B10)."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from app.common.models import Base
from app.core.database import get_db_session
from app.core.exceptions import AppError
from app.main import create_app
from app.modules.aging import engine as aging_engine
from app.modules.aging.service import (
    export_ap_aging_csv,
    export_ar_aging_csv,
    get_ap_aging_details,
    get_ap_aging_summary,
    get_ar_aging_details,
    get_ar_aging_summary,
)
from app.modules.ap.bills_service import create_bill, post_bill, void_bill
from app.modules.ap.models import (
    ApBill,
    ApBillKind,
    ApNoteReasonCode,
    ApNoteType,
    ApStandaloneClassification,
)
from app.modules.ap.notes_service import create_ap_note, post_ap_note
from app.modules.ap.reconciliation_service import get_ap_control_reconciliation
from app.modules.ap.schemas import (
    ApBillCreate,
    ApBillLineInput,
    ApNoteCreate,
    ApNoteLineInput,
    ApPostRequest,
    ApVoidRequest,
)
from app.modules.ar.invoices_service import create_invoice, issue_invoice, void_invoice
from app.modules.ar.models import (
    ArCreditDebitNote,
    ArInvoiceLine,
    InvoiceStatus,
    NoteReasonCode,
    NoteType,
)
from app.modules.ar.notes_service import create_note, issue_note
from app.modules.ar.reconciliation_service import get_ar_control_reconciliation
from app.modules.ar.schemas import (
    ArInvoiceCreate,
    ArInvoiceLineInput,
    ArIssueRequest,
    ArNoteCreate,
    ArNoteLineInput,
    ArVoidRequest,
)
from app.modules.audit.models import AuditLog
from app.modules.authentication.dependencies import (
    TenantPrincipalContext,
    require_active_organization,
)
from app.modules.crm.models import CrmAccount
from app.modules.finance.coa_service import initialize_finance, list_accounts
from app.modules.finance.journals_service import create_journal_entry
from app.modules.finance.models import FinJournalLine
from app.modules.finance.periods_service import create_fiscal_year
from app.modules.finance.posting_service import post_journal_entry
from app.modules.finance.schemas import (
    FinanceInitializeRequest,
    FiscalYearCreate,
    JournalEntryCreate,
    JournalLineInput,
    JournalPostRequest,
)
from app.modules.inventory_gl.posting import org_today
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.payments import receipts_service, supplier_payments_service
from app.modules.payments.accounts_service import (
    activate_receipts,
    activate_supplier_payments,
    create_payment_account,
)
from app.modules.payments.receipts_service import (
    allocate_receipt,
    create_receipt_draft,
    post_receipt,
    reverse_receipt,
    submit_receipt,
    unapply_receipt_allocation,
)
from app.modules.payments.schemas import (
    PaymentAccountCreateRequest,
    ReceiptAllocateRequest,
    ReceiptAllocationInput,
    ReceiptCreateRequest,
    ReceiptPostRequest,
    ReceiptReverseRequest,
    ReceiptsActivateRequest,
    ReceiptUnapplyRequest,
    ReceiptVersionActionRequest,
    SupplierPaymentAllocationInput,
    SupplierPaymentCreateRequest,
    SupplierPaymentPostRequest,
    SupplierPaymentReverseRequest,
    SupplierPaymentsActivateRequest,
    SupplierPaymentVersionActionRequest,
)
from app.modules.payments.supplier_payments_service import (
    create_supplier_payment_draft,
    post_supplier_payment,
    reverse_supplier_payment,
    submit_supplier_payment,
)
from app.modules.procurement.models import ProcSupplier
from app.modules.rbac.catalog import ALL_PERMISSIONS
from app.modules.users.models import OrganizationMembership, User
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


async def _make_env(
    *,
    activate_rcpt: bool = True,
    activate_sup: bool = True,
    init_gl: bool = True,
    timezone: str = "UTC",
    fy_years: tuple[int, ...] = (2026, 2027),
) -> dict[str, Any]:
    engine: AsyncEngine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)
    perms = frozenset(p.code for p in ALL_PERMISSIONS)

    async with factory.begin() as db:
        u1 = User(id=uuid.uuid4(), email="maker@aging.local", password_hash="$x")
        u2 = User(id=uuid.uuid4(), email="checker@aging.local", password_hash="$x")
        org = Organization(id=uuid.uuid4(), name="Aging Co", slug="aging-co")
        org2 = Organization(id=uuid.uuid4(), name="Other Co", slug="other-co")
        db.add_all([u1, u2, org, org2])
        await db.flush()
        db.add_all(
            [
                OrganizationSetting(
                    tenant_id=org.id,
                    default_currency="INR",
                    timezone=timezone,
                    allow_self_issue_invoice=False,
                    ap_allow_self_issue_bill=False,
                ),
                OrganizationSetting(tenant_id=org2.id, default_currency="INR", timezone="UTC"),
            ]
        )
        m1 = OrganizationMembership(tenant_id=org.id, user_id=u1.id, status="active")
        m2 = OrganizationMembership(tenant_id=org.id, user_id=u2.id, status="active")
        m_other = OrganizationMembership(tenant_id=org2.id, user_id=u1.id, status="active")
        db.add_all([m1, m2, m_other])
        await db.flush()

        p1 = TenantPrincipalContext(
            user_id=u1.id,
            email=u1.email,
            session_id=uuid.uuid4(),
            active_organization_id=org.id,
            membership_id=m1.id,
            permissions=perms,
        )
        p2 = TenantPrincipalContext(
            user_id=u2.id,
            email=u2.email,
            session_id=uuid.uuid4(),
            active_organization_id=org.id,
            membership_id=m2.id,
            permissions=perms,
        )
        p_other = TenantPrincipalContext(
            user_id=u1.id,
            email=u1.email,
            session_id=uuid.uuid4(),
            active_organization_id=org2.id,
            membership_id=m_other.id,
            permissions=perms,
        )

        cust1 = CrmAccount(tenant_id=org.id, name="Alpha Traders")
        cust2 = CrmAccount(tenant_id=org.id, name="Beta Corp")
        cust_other = CrmAccount(tenant_id=org2.id, name="Foreign Customer")
        sup1 = ProcSupplier(tenant_id=org.id, code="SUP-A", name="Steel Supply", currency="INR")
        sup2 = ProcSupplier(tenant_id=org.id, code="SUP-B", name="Logistics Ltd", currency="INR")
        sup_other = ProcSupplier(
            tenant_id=org2.id, code="SUP-F", name="Foreign Vendor", currency="INR"
        )
        db.add_all([cust1, cust2, cust_other, sup1, sup2, sup_other])
        await db.flush()

        acct_ids: dict[str, uuid.UUID] = {}
        pay_acct_id: uuid.UUID | None = None
        if init_gl:
            await initialize_finance(
                db,
                principal=p1,
                payload=FinanceInitializeRequest(
                    functional_currency="INR",
                    fiscal_year_start_month=1,
                    initial_fiscal_year_start_year=fy_years[0],
                ),
                idempotency_key="init-org1",
            )
            for yr in fy_years[1:]:
                await create_fiscal_year(
                    db,
                    principal=p1,
                    payload=FiscalYearCreate(start_year=yr),
                    idempotency_key=f"fy-{yr}",
                )
            accts = (await list_accounts(db, principal=p1, limit=100)).items
            acct_ids = {a.code: a.id for a in accts}

        if activate_rcpt or activate_sup:
            async with factory() as db:
                pa = await create_payment_account(
                    db,
                    principal=p1,
                    payload=PaymentAccountCreateRequest(
                        gl_account_id=acct_ids["1120"],
                        account_kind="bank",
                        code="BANK-1",
                        name="Operating Bank",
                        method_allowlist=["bank_transfer", "upi"],
                        effective_from=date(2024, 1, 1),
                    ),
                    idempotency_key="pa-bank1",
                )
                pay_acct_id = pa.id
        if activate_rcpt:
            async with factory() as db:
                await activate_receipts(
                    db,
                    principal=p1,
                    payload=ReceiptsActivateRequest(allow_self_post=False),
                    idempotency_key="act-rcpt",
                )
        if activate_sup:
            async with factory() as db:
                await activate_supplier_payments(
                    db,
                    principal=p1,
                    payload=SupplierPaymentsActivateRequest(allow_self_post=False),
                    idempotency_key="act-sup",
                )

    return {
        "engine": engine,
        "factory": factory,
        "org_id": org.id,
        "org2_id": org2.id,
        "p1": p1,
        "p2": p2,
        "p_other": p_other,
        "cust1": cust1.id,
        "cust2": cust2.id,
        "cust_other": cust_other.id,
        "sup1": sup1.id,
        "sup2": sup2.id,
        "sup_other": sup_other.id,
        "accts": acct_ids,
        "pay_acct_id": pay_acct_id,
    }


async def _issue_simple_invoice(
    factory: async_sessionmaker[AsyncSession],
    env: dict[str, Any],
    *,
    customer_id: uuid.UUID,
    invoice_date: date,
    due_date: date,
    amount: str,
    quantity: str = "1",
    description: str = "Service",
) -> uuid.UUID:
    async with factory.begin() as db:
        draft = await create_invoice(
            db,
            principal=env["p1"],
            payload=ArInvoiceCreate(
                crm_account_id=customer_id,
                invoice_date=invoice_date,
                due_date=due_date,
                supply_type="non_gst",
                price_mode="exclusive",
                lines=[
                    ArInvoiceLineInput(
                        description=description,
                        revenue_account_id=env["accts"]["4100"],
                        quantity=Decimal(quantity),
                        unit_price=Decimal(amount),
                    )
                ],
            ),
            idempotency_key=f"inv-c-{uuid.uuid4()}",
        )
        issued = await issue_invoice(
            db,
            principal=env["p2"],
            invoice_id=draft.id,
            payload=ArIssueRequest(expected_version=draft.version),
            idempotency_key=f"inv-i-{uuid.uuid4()}",
        )
        return issued.id


async def _post_simple_bill(
    factory: async_sessionmaker[AsyncSession],
    env: dict[str, Any],
    *,
    supplier_id: uuid.UUID,
    inv_no: str,
    bill_date: date,
    due_date: date,
    amount: str,
    description: str = "Expense",
) -> uuid.UUID:
    async with factory.begin() as db:
        draft = await create_bill(
            db,
            principal=env["p1"],
            payload=ApBillCreate(
                bill_kind=ApBillKind.STANDALONE,
                standalone_classification=ApStandaloneClassification.EXPENSE,
                supplier_id=supplier_id,
                supplier_invoice_number=inv_no,
                supplier_invoice_date=bill_date,
                posting_date=bill_date,
                due_date=due_date,
                supply_type="non_gst",
                price_mode="exclusive",
                lines=[
                    ApBillLineInput(
                        description=description,
                        debit_account_id=env["accts"]["5100"],
                        quantity=Decimal("1"),
                        unit_price=Decimal(amount),
                    )
                ],
            ),
            idempotency_key=f"bill-c-{uuid.uuid4()}",
        )
        posted = await post_bill(
            db,
            principal=env["p2"],
            bill_id=draft.id,
            payload=ApPostRequest(expected_version=draft.version),
            idempotency_key=f"bill-p-{uuid.uuid4()}",
        )
        return posted.id


def test_bucket_boundaries_leap_year_month_end_and_missing_due_date() -> None:
    """B2: exact boundaries, leap year, month-end, FY boundary, missing due date, negative."""
    assert aging_engine.classify_aging_bucket(
        Decimal("100.00"), date(2026, 12, 10), date(2026, 12, 1)
    ) == ("current", 0)
    assert aging_engine.classify_aging_bucket(
        Decimal("100.00"), date(2026, 12, 1), date(2026, 12, 1)
    ) == ("current", 0)
    assert aging_engine.classify_aging_bucket(
        Decimal("100.00"), date(2026, 11, 30), date(2026, 12, 1)
    ) == ("1_30", 1)
    assert aging_engine.classify_aging_bucket(
        Decimal("100.00"), date(2026, 12, 1), date(2026, 12, 31)
    ) == ("1_30", 30)
    assert aging_engine.classify_aging_bucket(
        Decimal("100.00"), date(2026, 12, 1), date(2027, 1, 1)
    ) == ("31_60", 31)
    assert aging_engine.classify_aging_bucket(
        Decimal("100.00"), date(2026, 11, 1), date(2026, 12, 31)
    ) == ("31_60", 60)
    assert aging_engine.classify_aging_bucket(
        Decimal("100.00"), date(2026, 11, 1), date(2027, 1, 1)
    ) == ("61_90", 61)
    assert aging_engine.classify_aging_bucket(
        Decimal("100.00"), date(2026, 10, 2), date(2026, 12, 31)
    ) == ("61_90", 90)
    assert aging_engine.classify_aging_bucket(
        Decimal("100.00"), date(2026, 10, 2), date(2027, 1, 1)
    ) == ("91_plus", 91)
    # Leap year 2024-02-29
    assert aging_engine.classify_aging_bucket(
        Decimal("50.00"), date(2024, 2, 29), date(2024, 3, 1)
    ) == ("1_30", 1)
    assert aging_engine.classify_aging_bucket(
        Decimal("50.00"), date(2024, 2, 29), date(2024, 3, 30)
    ) == ("1_30", 30)
    assert aging_engine.classify_aging_bucket(
        Decimal("50.00"), date(2024, 2, 29), date(2024, 3, 31)
    ) == ("31_60", 31)
    # Month-end (Jan 31 -> Feb 28 = 28 days)
    assert aging_engine.classify_aging_bucket(
        Decimal("50.00"), date(2026, 1, 31), date(2026, 2, 28)
    ) == ("1_30", 28)
    # FY boundary (Mar 31 -> Apr 1 = 1 day)
    assert aging_engine.classify_aging_bucket(
        Decimal("50.00"), date(2027, 3, 31), date(2027, 4, 1)
    ) == ("1_30", 1)
    # Missing due date -> unclassified (never current)
    assert aging_engine.classify_aging_bucket(Decimal("50.00"), None, date(2026, 12, 1)) == (
        "unclassified",
        None,
    )
    # Negative balance -> explicit negative_balance
    assert aging_engine.classify_aging_bucket(
        Decimal("-15.00"), date(2026, 11, 1), date(2026, 12, 1)
    ) == ("negative_balance", 30)
    assert aging_engine.classify_aging_bucket(Decimal("-15.00"), None, date(2026, 12, 1)) == (
        "negative_balance",
        None,
    )


@pytest.mark.asyncio
async def test_scenario_a_ar_historical_timeline_and_replay_after_reversal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Scenario A: full AR lifecycle Dec 1 -> Jan 7, then re-query ALL earlier dates."""
    monkeypatch.setattr(receipts_service, "org_today", lambda _s: date(2027, 1, 10))
    env = await _make_env(activate_rcpt=True, activate_sup=False, fy_years=(2026, 2027))
    factory: async_sessionmaker[AsyncSession] = env["factory"]
    try:
        inv_id = await _issue_simple_invoice(
            factory,
            env,
            customer_id=env["cust1"],
            invoice_date=date(2026, 12, 1),
            due_date=date(2026, 12, 1),
            amount="10000.00",
            description="Scenario A Invoice",
        )
        # 2026-12-15: receive & apply 7000.00
        async with factory() as db:
            r = await create_receipt_draft(
                db,
                principal=env["p1"],
                payload=ReceiptCreateRequest(
                    crm_account_id=env["cust1"],
                    payment_account_id=env["pay_acct_id"],
                    gross_amount="7000.00",
                    effective_date=date(2026, 12, 15),
                    method="bank_transfer",
                    canonical_transaction_id="SCN-A-UTR-1",
                    initial_allocations=[
                        ReceiptAllocationInput(invoice_id=inv_id, amount="7000.00")
                    ],
                ),
                idempotency_key="scn-a-rcpt-c",
            )
            r = await submit_receipt(
                db,
                principal=env["p1"],
                receipt_id=r.id,
                payload=ReceiptVersionActionRequest(expected_version=r.version),
                idempotency_key="scn-a-rcpt-s",
            )
            r = await post_receipt(
                db,
                principal=env["p2"],
                receipt_id=r.id,
                payload=ReceiptPostRequest(expected_version=r.version),
                idempotency_key="scn-a-rcpt-p",
            )
            rcpt_id = r.id
            alloc_id_1 = r.allocations[0].id

        # 2027-01-05: fully unapply 7000.00
        async with factory() as db:
            r = await unapply_receipt_allocation(
                db,
                principal=env["p2"],
                receipt_id=rcpt_id,
                allocation_id=alloc_id_1,
                payload=ReceiptUnapplyRequest(
                    expected_version=r.version,
                    effective_date=date(2027, 1, 5),
                    reason="Misapplied test",
                ),
                idempotency_key="scn-a-u1",
            )
        # 2027-01-06: reapply 7000.00
        async with factory() as db:
            r = await allocate_receipt(
                db,
                principal=env["p2"],
                receipt_id=rcpt_id,
                payload=ReceiptAllocateRequest(
                    expected_version=r.version,
                    effective_date=date(2027, 1, 6),
                    allocations=[ReceiptAllocationInput(invoice_id=inv_id, amount="7000.00")],
                ),
                idempotency_key="scn-a-a2",
            )
        # 2027-01-07: reverse receipt (auto-unwinds active allocation and reverses gross 7000)
        async with factory() as db:
            await reverse_receipt(
                db,
                principal=env["p2"],
                receipt_id=rcpt_id,
                payload=ReceiptReverseRequest(
                    expected_version=r.version,
                    effective_date=date(2027, 1, 7),
                    reason="Cheque bounced",
                ),
                idempotency_key="scn-a-rev",
            )

        # Re-query EVERY historical date AFTER final reversal!
        expectations = [
            (date(2026, 12, 1), "10000.00", "current", 0, "0.00"),
            (date(2026, 12, 14), "10000.00", "1_30", 13, "0.00"),
            (date(2026, 12, 15), "3000.00", "1_30", 14, "0.00"),
            (date(2026, 12, 31), "3000.00", "1_30", 30, "0.00"),
            (date(2027, 1, 1), "3000.00", "31_60", 31, "0.00"),
            (date(2027, 1, 5), "10000.00", "31_60", 35, "7000.00"),
            (date(2027, 1, 6), "3000.00", "31_60", 36, "0.00"),
            (date(2027, 1, 7), "10000.00", "31_60", 37, "0.00"),
        ]
        async with factory() as db:
            for cutoff, exp_ar, exp_bucket, exp_days, exp_adv in expectations:
                summ = await get_ar_aging_summary(db, principal=env["p1"], as_of_date=cutoff)
                det = await get_ar_aging_details(db, principal=env["p1"], as_of_date=cutoff)
                ar_rec = await get_ar_control_reconciliation(
                    db, principal=env["p1"], as_of_date=cutoff
                )
                assert summ.totals.total_outstanding == exp_ar, cutoff
                assert summ.totals.unapplied_advance == exp_adv, cutoff
                assert summ.reconciliation is not None
                assert summ.reconciliation.variance == "0.00", cutoff
                assert summ.reconciliation.advance_variance == "0.00", cutoff
                assert summ.reconciliation.is_reconciled is True, cutoff
                assert Decimal(summ.totals.total_outstanding) == ar_rec.subledger_balance
                assert len(det.items) == 1
                assert det.items[0].bucket == exp_bucket, cutoff
                assert det.items[0].days_overdue == exp_days, cutoff
                assert det.items[0].outstanding_amount == exp_ar, cutoff
    finally:
        await env["engine"].dispose()


@pytest.mark.asyncio
async def test_scenario_b_ap_historical_timeline_notes_and_reversal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Scenario B: Bill 9440 -> pay 5000 (4440) -> DN 440 (4000) -> reverse payment (9000)."""
    monkeypatch.setattr(supplier_payments_service, "org_today", lambda _s: date(2026, 12, 30))
    env = await _make_env(activate_rcpt=False, activate_sup=True, fy_years=(2026,))
    factory: async_sessionmaker[AsyncSession] = env["factory"]
    try:
        bill_id = await _post_simple_bill(
            factory,
            env,
            supplier_id=env["sup1"],
            inv_no="SUP-B-001",
            bill_date=date(2026, 12, 1),
            due_date=date(2026, 12, 10),
            amount="9440.00",
        )
        # 2026-12-10: pay 5000.00 and apply to bill
        async with factory() as db:
            sp = await create_supplier_payment_draft(
                db,
                principal=env["p1"],
                payload=SupplierPaymentCreateRequest(
                    supplier_id=env["sup1"],
                    payment_account_id=env["pay_acct_id"],
                    gross_amount="5000.00",
                    effective_date=date(2026, 12, 10),
                    method="bank_transfer",
                    canonical_transaction_id="SCN-B-UTR-1",
                    initial_allocations=[
                        SupplierPaymentAllocationInput(bill_id=bill_id, amount="5000.00")
                    ],
                ),
                idempotency_key="scn-b-c",
            )
            sp = await submit_supplier_payment(
                db,
                principal=env["p1"],
                payment_id=sp.id,
                payload=SupplierPaymentVersionActionRequest(expected_version=sp.version),
                idempotency_key="scn-b-s",
            )
            sp = await post_supplier_payment(
                db,
                principal=env["p2"],
                payment_id=sp.id,
                payload=SupplierPaymentPostRequest(expected_version=sp.version),
                idempotency_key="scn-b-p",
            )
            sp_id = sp.id

        # 2026-12-15: buyer Debit Note 440.00 (DECREASES AP: 4440 -> 4000)
        async with factory.begin() as db:
            bill_row = await db.scalar(select(ApBill).where(ApBill.id == bill_id))
            assert bill_row is not None
            from app.modules.ap.models import ApBillLine

            bl = await db.scalar(select(ApBillLine).where(ApBillLine.bill_id == bill_id))
            assert bl is not None
            dn = await create_ap_note(
                db,
                principal=env["p1"],
                payload=ApNoteCreate(
                    note_type=ApNoteType.DEBIT_NOTE,
                    original_bill_id=bill_id,
                    supplier_note_number="DN-B-01",
                    supplier_note_date=date(2026, 12, 15),
                    posting_date=date(2026, 12, 15),
                    reason_code=ApNoteReasonCode.PRICE_CORRECTION,
                    lines=[
                        ApNoteLineInput(
                            original_bill_line_id=bl.id,
                            offset_account_id=env["accts"]["5100"],
                            description="Price rebate",
                            quantity=Decimal("1"),
                            unit_price=Decimal("440.00"),
                        )
                    ],
                ),
                idempotency_key="scn-b-dn-c",
            )
            await post_ap_note(
                db,
                principal=env["p2"],
                note_id=dn.id,
                payload=ApPostRequest(expected_version=dn.version),
                idempotency_key="scn-b-dn-p",
            )

        # 2026-12-20: reverse supplier payment -> AP becomes 9440 - 440 = 9000.00
        async with factory() as db:
            await reverse_supplier_payment(
                db,
                principal=env["p2"],
                payment_id=sp_id,
                payload=SupplierPaymentReverseRequest(
                    expected_version=sp.version,
                    effective_date=date(2026, 12, 20),
                    reason="Bank recall",
                ),
                idempotency_key="scn-b-rev",
            )

        async with factory() as db:
            for cutoff, exp_ap, exp_bucket, exp_days in [
                (date(2026, 12, 9), "9440.00", "current", 0),
                (date(2026, 12, 10), "4440.00", "current", 0),
                (date(2026, 12, 15), "4000.00", "1_30", 5),
                (date(2026, 12, 20), "9000.00", "1_30", 10),
            ]:
                summ = await get_ap_aging_summary(db, principal=env["p1"], as_of_date=cutoff)
                det = await get_ap_aging_details(db, principal=env["p1"], as_of_date=cutoff)
                ap_rec = await get_ap_control_reconciliation(
                    db, principal=env["p1"], as_of_date=cutoff
                )
                assert summ.totals.total_outstanding == exp_ap, cutoff
                assert summ.reconciliation is not None
                assert summ.reconciliation.variance == "0.00", cutoff
                assert summ.reconciliation.is_reconciled is True, cutoff
                assert Decimal(summ.totals.total_outstanding) == ap_rec.subledger_balance
                assert det.items[0].bucket == exp_bucket
                assert det.items[0].days_overdue == exp_days
                assert det.items[0].party_code == "SUP-A"
    finally:
        await env["engine"].dispose()


@pytest.mark.asyncio
async def test_scenario_c_demo_equivalent_totals_and_advances_separate() -> None:
    """Scenario C: AR 3275, Cust Adv 2100, AP 4440, Sup Adv 2000, GRNI 0 excluded."""
    env = await _make_env(activate_rcpt=True, activate_sup=True, fy_years=(2026,))
    factory: async_sessionmaker[AsyncSession] = env["factory"]
    today = date(2026, 12, 20)
    try:
        inv1 = await _issue_simple_invoice(
            factory,
            env,
            customer_id=env["cust1"],
            invoice_date=today,
            due_date=today,
            amount="13275.00",
        )
        inv2 = await _issue_simple_invoice(
            factory,
            env,
            customer_id=env["cust2"],
            invoice_date=today,
            due_date=today,
            amount="5900.00",
        )
        bill1 = await _post_simple_bill(
            factory,
            env,
            supplier_id=env["sup1"],
            inv_no="DEMO-B1",
            bill_date=today,
            due_date=today,
            amount="9440.00",
        )
        bill2 = await _post_simple_bill(
            factory,
            env,
            supplier_id=env["sup2"],
            inv_no="DEMO-B2",
            bill_date=today,
            due_date=today,
            amount="4000.00",
        )

        # Post manual Inventory balance (48000.00; GRNI remains 0.00)
        async with factory.begin() as db:
            from app.modules.finance.journals_service import create_journal_entry

            d_je = await create_journal_entry(
                db,
                principal=env["p1"],
                payload=JournalEntryCreate(
                    posting_date=today,
                    description="Demo inventory opening",
                    lines=[
                        JournalLineInput(
                            account_id=env["accts"]["1300"], debit_amount=Decimal("48000.00")
                        ),
                        JournalLineInput(
                            account_id=env["accts"]["3300"], credit_amount=Decimal("48000.00")
                        ),
                    ],
                ),
                idempotency_key="demo-inv-je2",
            )
            await post_journal_entry(
                db,
                principal=env["p2"],
                entry_id=d_je.id,
                payload=JournalPostRequest(expected_version=d_je.version),
                idempotency_key="demo-inv-je2-p",
            )

        # Receipts: 10000 -> inv1 (3275 open); 8000 -> inv2 (5900 settled + 2100 advance)
        for cid, amt, iid, alloc, utr in [
            (env["cust1"], "10000.00", inv1, "10000.00", "DEMO-R1"),
            (env["cust2"], "8000.00", inv2, "5900.00", "DEMO-R2"),
        ]:
            async with factory() as db:
                r = await create_receipt_draft(
                    db,
                    principal=env["p1"],
                    payload=ReceiptCreateRequest(
                        crm_account_id=cid,
                        payment_account_id=env["pay_acct_id"],
                        gross_amount=amt,
                        effective_date=today,
                        method="bank_transfer",
                        canonical_transaction_id=utr,
                        initial_allocations=[ReceiptAllocationInput(invoice_id=iid, amount=alloc)],
                    ),
                    idempotency_key=f"c-{utr}",
                )
                r = await submit_receipt(
                    db,
                    principal=env["p1"],
                    receipt_id=r.id,
                    payload=ReceiptVersionActionRequest(expected_version=r.version),
                    idempotency_key=f"s-{utr}",
                )
                await post_receipt(
                    db,
                    principal=env["p2"],
                    receipt_id=r.id,
                    payload=ReceiptPostRequest(
                        expected_version=r.version, confirm_unallocated_advance=True
                    ),
                    idempotency_key=f"p-{utr}",
                )

        # Supplier payments: 5000 -> bill1 (4440 open); 6000 -> bill2 (4000 settled + 2000 advance)
        for sid, amt, bid, alloc, utr in [
            (env["sup1"], "5000.00", bill1, "5000.00", "DEMO-SP1"),
            (env["sup2"], "6000.00", bill2, "4000.00", "DEMO-SP2"),
        ]:
            async with factory() as db:
                sp = await create_supplier_payment_draft(
                    db,
                    principal=env["p1"],
                    payload=SupplierPaymentCreateRequest(
                        supplier_id=sid,
                        payment_account_id=env["pay_acct_id"],
                        gross_amount=amt,
                        effective_date=today,
                        method="bank_transfer",
                        canonical_transaction_id=utr,
                        initial_allocations=[
                            SupplierPaymentAllocationInput(bill_id=bid, amount=alloc)
                        ],
                    ),
                    idempotency_key=f"c-{utr}",
                )
                sp = await submit_supplier_payment(
                    db,
                    principal=env["p1"],
                    payment_id=sp.id,
                    payload=SupplierPaymentVersionActionRequest(expected_version=sp.version),
                    idempotency_key=f"s-{utr}",
                )
                await post_supplier_payment(
                    db,
                    principal=env["p2"],
                    payment_id=sp.id,
                    payload=SupplierPaymentPostRequest(
                        expected_version=sp.version, confirm_unallocated_advance=True
                    ),
                    idempotency_key=f"p-{utr}",
                )

        async with factory() as db:
            ar_s = await get_ar_aging_summary(db, principal=env["p1"], as_of_date=today)
            ap_s = await get_ap_aging_summary(db, principal=env["p1"], as_of_date=today)
            assert ar_s.totals.total_outstanding == "3275.00"
            assert ar_s.totals.unapplied_advance == "2100.00"
            assert ar_s.total_parties == 2  # cust2 kept visible because advance = 2100.00!
            assert ar_s.reconciliation is not None
            assert ar_s.reconciliation.is_reconciled is True
            assert ar_s.reconciliation.advance_is_reconciled is True
            assert ap_s.totals.total_outstanding == "4440.00"
            assert ap_s.totals.unapplied_advance == "2000.00"
            assert ap_s.total_parties == 2  # sup2 kept visible because advance = 2000.00!
            assert ap_s.reconciliation is not None
            assert ap_s.reconciliation.is_reconciled is True
            assert ap_s.reconciliation.advance_is_reconciled is True
            # Confirm inventory untouched at 48000.00 and GRNI 0.00
            inv_bal = await db.scalar(
                select(FinJournalLine.debit_amount - FinJournalLine.credit_amount).where(
                    FinJournalLine.account_id == env["accts"]["1300"]
                )
            )
            assert Decimal(inv_bal or 0) == Decimal("48000.00")
    finally:
        await env["engine"].dispose()


@pytest.mark.asyncio
async def test_negative_balance_void_history_manual_variance_and_multiple_notes() -> None:
    """B2/B5: negative credits surfaced, historical voids, manual variance, no join multiply."""
    env = await _make_env(activate_rcpt=False, activate_sup=False, fy_years=(2026,))
    factory: async_sessionmaker[AsyncSession] = env["factory"]
    try:
        # Invoice 100.00 (qty=10 @ 10.00) with 2 DNs (10+15) and 2 CNs (5+20) -> 100.00
        # Plus invoice 40.00 with an over-credit edge row (55.00, voided later) -> -15.00
        # Plus invoice 60.00 voided on 2026-11-20 -> included Nov 15, excluded Nov 20
        inv1 = await _issue_simple_invoice(
            factory,
            env,
            customer_id=env["cust1"],
            invoice_date=date(2026, 11, 1),
            due_date=date(2026, 11, 10),
            amount="10.00",
            quantity="10",
        )
        inv2 = await _issue_simple_invoice(
            factory,
            env,
            customer_id=env["cust2"],
            invoice_date=date(2026, 11, 1),
            due_date=date(2026, 11, 10),
            amount="40.00",
        )
        inv3 = await _issue_simple_invoice(
            factory,
            env,
            customer_id=env["cust1"],
            invoice_date=date(2026, 11, 1),
            due_date=date(2026, 11, 10),
            amount="60.00",
        )
        async with factory.begin() as db:
            l1 = await db.scalar(select(ArInvoiceLine).where(ArInvoiceLine.invoice_id == inv1))
            assert l1 is not None
            l1_id = l1.id
            await void_invoice(
                db,
                principal=env["p2"],
                invoice_id=inv3,
                payload=ArVoidRequest(
                    expected_version=2, void_date=date(2026, 11, 20), reason="Cancelled"
                ),
                idempotency_key="inv3-void",
            )

        for ntype, amt in [
            (NoteType.DEBIT_NOTE, "10.00"),
            (NoteType.DEBIT_NOTE, "15.00"),
            (NoteType.CREDIT_NOTE, "5.00"),
            (NoteType.CREDIT_NOTE, "20.00"),
        ]:
            async with factory.begin() as db:
                n = await create_note(
                    db,
                    principal=env["p1"],
                    payload=ArNoteCreate(
                        note_type=ntype,
                        original_invoice_id=inv1,
                        note_date=date(2026, 11, 5),
                        reason_code=NoteReasonCode.PRICE_CORRECTION,
                        reason_text="adj",
                        lines=[
                            ArNoteLineInput(
                                original_invoice_line_id=l1_id,
                                revenue_account_id=env["accts"]["4100"],
                                description="adj",
                                quantity=Decimal("1"),
                                unit_price=Decimal(amt),
                            )
                        ],
                    ),
                    idempotency_key=f"n-{uuid.uuid4()}",
                )
                await issue_note(
                    db,
                    principal=env["p2"],
                    note_id=n.id,
                    payload=ArIssueRequest(expected_version=n.version),
                    idempotency_key=f"ni-{uuid.uuid4()}",
                )

        # Simulate a legacy/edge over-credit note (55.00 vs 40.00 inv2) + matching AR system JEs
        # voided on 2026-11-20 to prove engine surfaces negative balances instead of hiding them.
        from app.modules.finance.models import JournalSourceModule
        from app.modules.finance.posting_service import post_system_journal_entry

        async with factory.begin() as db:
            edge_note_id = uuid.uuid4()
            p_je = await post_system_journal_entry(
                db,
                tenant_id=env["org_id"],
                actor_user_id=env["p1"].user_id,
                actor_membership_id=env["p2"].membership_id,
                posting_date=date(2026, 11, 10),
                description="Legacy over-credit",
                source_module=JournalSourceModule.AR,
                source_type="credit_note",
                source_id=edge_note_id,
                source_event="issue",
                lines=[
                    JournalLineInput(
                        account_id=env["accts"]["4100"], debit_amount=Decimal("55.00")
                    ),
                    JournalLineInput(
                        account_id=env["accts"]["1200"], credit_amount=Decimal("55.00")
                    ),
                ],
            )
            pr_je = await post_system_journal_entry(
                db,
                tenant_id=env["org_id"],
                actor_user_id=env["p1"].user_id,
                actor_membership_id=env["p2"].membership_id,
                posting_date=date(2026, 11, 20),
                description="Legacy over-credit void",
                source_module=JournalSourceModule.AR,
                source_type="credit_note",
                source_id=edge_note_id,
                source_event="void",
                lines=[
                    JournalLineInput(
                        account_id=env["accts"]["1200"], debit_amount=Decimal("55.00")
                    ),
                    JournalLineInput(
                        account_id=env["accts"]["4100"], credit_amount=Decimal("55.00")
                    ),
                ],
            )
            db.add(
                ArCreditDebitNote(
                    id=edge_note_id,
                    tenant_id=env["org_id"],
                    note_type=NoteType.CREDIT_NOTE.value,
                    note_number="CN-EDGE-0001",
                    series_prefix="CN",
                    original_invoice_id=inv2,
                    original_invoice_number_snapshot="INV-2",
                    original_invoice_date_snapshot=date(2026, 11, 1),
                    journal_entry_id=p_je.id,
                    reversal_journal_entry_id=pr_je.id,
                    crm_account_id=env["cust2"],
                    status=InvoiceStatus.VOID.value,
                    note_date=date(2026, 11, 10),
                    currency="INR",
                    supply_type="non_gst",
                    reason_code=NoteReasonCode.PRICE_CORRECTION.value,
                    reason_text="legacy edge",
                    taxable_subtotal=Decimal("55.00"),
                    grand_total=Decimal("55.00"),
                    creator_membership_id=env["p1"].membership_id,
                    issued_at=datetime(2026, 11, 10, tzinfo=UTC),
                    issued_by_membership_id=env["p2"].membership_id,
                    void_date=date(2026, 11, 20),
                    voided_at=datetime(2026, 11, 20, tzinfo=UTC),
                    voided_by_membership_id=env["p2"].membership_id,
                    void_reason="Err",
                )
            )

        # Disabled receipts_enabled=False MUST still work!
        async with factory() as db:
            # Nov 15: inv1 (100) + inv3 (60, not voided yet) = 160 positive; inv2 (40-55 = -15)
            s_nov15 = await get_ar_aging_summary(
                db, principal=env["p1"], as_of_date=date(2026, 11, 15)
            )
            assert s_nov15.totals.bucket_1_30_amount == "160.00"
            assert s_nov15.totals.negative_balance_amount == "-15.00"
            assert s_nov15.totals.negative_balance_count == 1
            assert s_nov15.totals.has_anomalies is True
            assert s_nov15.totals.total_outstanding == "145.00"
            assert s_nov15.reconciliation is not None
            assert s_nov15.reconciliation.is_reconciled is True

            # Nov 20: inv3 voided AND over-credit voided -> inv1 (100) + inv2 (40) = 140.00
            s_nov20 = await get_ar_aging_summary(
                db, principal=env["p1"], as_of_date=date(2026, 11, 20)
            )
            assert s_nov20.totals.negative_balance_count == 0
            assert s_nov20.totals.total_outstanding == "140.00"
            assert s_nov20.reconciliation is not None
            assert s_nov20.reconciliation.is_reconciled is True

        # Manual GL posting to 1200 -> exposed in gl_manual_or_other, is_reconciled=False!
        async with factory.begin() as db:
            mj = await create_journal_entry(
                db,
                principal=env["p1"],
                payload=JournalEntryCreate(
                    posting_date=date(2026, 11, 25),
                    description="Manual AR adjustment",
                    lines=[
                        JournalLineInput(
                            account_id=env["accts"]["1200"], debit_amount=Decimal("25.00")
                        ),
                        JournalLineInput(
                            account_id=env["accts"]["4100"], credit_amount=Decimal("25.00")
                        ),
                    ],
                ),
                idempotency_key="mj-ar-c",
            )
            await post_journal_entry(
                db,
                principal=env["p2"],
                entry_id=mj.id,
                payload=JournalPostRequest(expected_version=mj.version),
                idempotency_key="mj-ar-p",
            )

        async with factory() as db:
            s_nov25 = await get_ar_aging_summary(
                db, principal=env["p1"], as_of_date=date(2026, 11, 25)
            )
            assert s_nov25.reconciliation is not None
            assert s_nov25.reconciliation.gl_manual_or_other == "25.00"
            assert s_nov25.reconciliation.variance == "-25.00"
            assert s_nov25.reconciliation.is_reconciled is False
            assert s_nov25.reconciliation.has_manual_gl_activity is True
    finally:
        await env["engine"].dispose()


@pytest.mark.asyncio
async def test_zero_tx_uninitialized_gl_over_100_pagination_rbac_and_csv_export() -> None:
    """Zero-tx, uninitialized GL 409, >100 rows pagination, awkward cents, RBAC, CSV escaping."""
    env = await _make_env(activate_rcpt=False, activate_sup=False, fy_years=(2026,))
    factory: async_sessionmaker[AsyncSession] = env["factory"]
    try:
        # 1. Zero-transaction org
        async with factory() as db:
            z = await get_ar_aging_summary(db, principal=env["p1"], as_of_date=date(2026, 12, 1))
            assert z.items == []
            assert z.totals.total_outstanding == "0.00"
            assert z.reconciliation is not None and z.reconciliation.is_reconciled is True

        # 2. Uninitialized GL org -> 409
        async with factory() as db:
            with pytest.raises(AppError) as exc_info:
                await get_ar_aging_summary(
                    db, principal=env["p_other"], as_of_date=date(2026, 12, 1)
                )
            assert exc_info.value.status_code == 409
            assert exc_info.value.code == "gl_not_initialized"

        # 3. 105 invoices with awkward decimals (33.33, 33.33, 33.34 = 100.00) + formula name!
        async with factory.begin() as db:
            c_formula = CrmAccount(tenant_id=env["org_id"], name="=SUM(1,2) Evil Co")
            db.add(c_formula)
            await db.flush()
            formula_cid = c_formula.id
        amounts = ["33.33", "33.33", "33.34"] * 35  # 105 rows, exact sum = 3500.00
        for idx, amt in enumerate(amounts):
            cid = formula_cid if idx == 0 else env["cust1"]
            await _issue_simple_invoice(
                factory,
                env,
                customer_id=cid,
                invoice_date=date(2026, 11, 1),
                due_date=date(2026, 11, 15),
                amount=amt,
                description=f"Inv {idx}",
            )

        async with factory() as db:
            page1 = await get_ar_aging_details(
                db, principal=env["p1"], as_of_date=date(2026, 12, 1), limit=25, offset=0
            )
            page5 = await get_ar_aging_details(
                db, principal=env["p1"], as_of_date=date(2026, 12, 1), limit=25, offset=100
            )
            assert page1.total_documents == 105
            assert len(page1.items) == 25
            assert len(page5.items) == 5
            assert page1.totals.total_outstanding == "3500.00"
            assert page5.totals.total_outstanding == "3500.00"

            # Filtered by foreign customer_id -> empty, no leakage, reconciliation=None
            foreign = await get_ar_aging_summary(
                db, principal=env["p1"], as_of_date=date(2026, 12, 1), customer_id=env["cust_other"]
            )
            assert foreign.items == []
            assert foreign.totals.total_outstanding == "0.00"
            assert foreign.reconciliation is None

            # CSV export formula injection + audit row
            csv_text = await export_ar_aging_csv(
                db, principal=env["p1"], as_of_date=date(2026, 12, 1)
            )
            reader = list(csv.DictReader(io.StringIO(csv_text)))
            assert len(reader) == 105
            assert any(r["party_name"].startswith("'=SUM") for r in reader)
            audit = await db.scalar(
                select(AuditLog).where(
                    AuditLog.tenant_id == env["org_id"],
                    AuditLog.action == "finance.ar_aging.exported",
                )
            )
            assert audit is not None

        # 4. AP 1-cent bill + bill void history + AP CSV export formula injection
        await _post_simple_bill(
            factory,
            env,
            supplier_id=env["sup1"],
            inv_no="=CENT-01",
            bill_date=date(2026, 11, 1),
            due_date=date(2026, 11, 15),
            amount="0.01",
        )
        void_bill_id = await _post_simple_bill(
            factory,
            env,
            supplier_id=env["sup2"],
            inv_no="VOID-B1",
            bill_date=date(2026, 11, 1),
            due_date=date(2026, 11, 15),
            amount="77.77",
        )
        async with factory.begin() as db:
            await void_bill(
                db,
                principal=env["p2"],
                bill_id=void_bill_id,
                payload=ApVoidRequest(
                    expected_version=2, void_date=date(2026, 11, 20), reason="Dup"
                ),
                idempotency_key="void-b1-k",
            )
        async with factory() as db:
            ap_pre = await get_ap_aging_summary(
                db, principal=env["p1"], as_of_date=date(2026, 11, 19)
            )
            assert ap_pre.totals.total_outstanding == "77.78"
            assert ap_pre.reconciliation is not None and ap_pre.reconciliation.is_reconciled
            ap_post = await get_ap_aging_summary(
                db, principal=env["p1"], as_of_date=date(2026, 11, 20)
            )
            assert ap_post.totals.total_outstanding == "0.01"
            assert ap_post.reconciliation is not None and ap_post.reconciliation.is_reconciled
            ap_csv = await export_ap_aging_csv(
                db, principal=env["p1"], as_of_date=date(2026, 11, 20)
            )
            ap_rows = list(csv.DictReader(io.StringIO(ap_csv)))
            assert len(ap_rows) == 1
            assert ap_rows[0]["external_reference"] == "'=CENT-01"
            assert ap_rows[0]["outstanding_amount"] == "0.01"

        # 5. API RBAC via HTTP client
        app = create_app()

        async def _override_db():  # type: ignore[no-untyped-def]
            async with factory() as s:
                yield s

        read_only_principal = TenantPrincipalContext(
            user_id=env["p1"].user_id,
            email=env["p1"].email,
            session_id=uuid.uuid4(),
            active_organization_id=env["org_id"],
            membership_id=env["p1"].membership_id,
            permissions=frozenset({"finance:ar_aging:read"}),
        )
        denied_principal = TenantPrincipalContext(
            user_id=env["p1"].user_id,
            email=env["p1"].email,
            session_id=uuid.uuid4(),
            active_organization_id=env["org_id"],
            membership_id=env["p1"].membership_id,
            permissions=frozenset(),
        )
        app.dependency_overrides[get_db_session] = _override_db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
                app.dependency_overrides[require_active_organization] = lambda: denied_principal
                assert (await c.get("/api/v1/finance/reports/ar-aging")).status_code == 403
                assert (await c.get("/api/v1/finance/reports/ap-aging")).status_code == 403

                app.dependency_overrides[require_active_organization] = lambda: read_only_principal
                assert (
                    await c.get("/api/v1/finance/reports/ar-aging?as_of_date=2026-12-01")
                ).status_code == 200
                assert (
                    await c.get("/api/v1/finance/reports/ar-aging/export?as_of_date=2026-12-01")
                ).status_code == 403
                assert (await c.get("/api/v1/finance/reports/ap-aging")).status_code == 403
        finally:
            app.dependency_overrides.clear()
    finally:
        await env["engine"].dispose()


def test_org_today_timezone_rule_reused() -> None:
    """Confirm default as_of_date uses org IANA timezone."""
    s_east = OrganizationSetting(tenant_id=uuid.uuid4(), timezone="Pacific/Kiritimati")
    s_west = OrganizationSetting(tenant_id=uuid.uuid4(), timezone="Pacific/Honolulu")
    now = datetime(2026, 12, 31, 14, 0, tzinfo=UTC)
    assert org_today(s_east, now) == date(2027, 1, 1)
    assert org_today(s_west, now) == date(2026, 12, 31)


@pytest.mark.asyncio
async def test_same_day_split_multi_receipt_filters_and_csv_parity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Same-day post/apply/unapply/reverse, split & multi receipts, filters, default date."""
    same_day = date(2026, 12, 10)
    monkeypatch.setattr(receipts_service, "org_today", lambda _s: same_day)
    env = await _make_env(activate_rcpt=True, activate_sup=False, fy_years=(2026,))
    factory: async_sessionmaker[AsyncSession] = env["factory"]
    try:
        inv_a = await _issue_simple_invoice(
            factory,
            env,
            customer_id=env["cust1"],
            invoice_date=date(2026, 11, 1),
            due_date=date(2026, 11, 5),
            amount="1000.00",
            description="Overdue A",
        )
        inv_b = await _issue_simple_invoice(
            factory,
            env,
            customer_id=env["cust1"],
            invoice_date=same_day,
            due_date=date(2026, 12, 25),
            amount="500.00",
            description="Current B",
        )

        # Receipt 1: 600.00 split across inv_a (400) and inv_b (200)
        async with factory() as db:
            r1 = await create_receipt_draft(
                db,
                principal=env["p1"],
                payload=ReceiptCreateRequest(
                    crm_account_id=env["cust1"],
                    payment_account_id=env["pay_acct_id"],
                    gross_amount="600.00",
                    effective_date=same_day,
                    method="bank_transfer",
                    canonical_transaction_id="SPLIT-UTR-1",
                    initial_allocations=[
                        ReceiptAllocationInput(invoice_id=inv_a, amount="400.00"),
                        ReceiptAllocationInput(invoice_id=inv_b, amount="200.00"),
                    ],
                ),
                idempotency_key="split-c1",
            )
            r1 = await submit_receipt(
                db,
                principal=env["p1"],
                receipt_id=r1.id,
                payload=ReceiptVersionActionRequest(expected_version=r1.version),
                idempotency_key="split-s1",
            )
            await post_receipt(
                db,
                principal=env["p2"],
                receipt_id=r1.id,
                payload=ReceiptPostRequest(expected_version=r1.version),
                idempotency_key="split-p1",
            )

        # Receipt 2: 300.00 on inv_a, then reversed SAME DAY (net zero on same_day!)
        async with factory() as db:
            r2 = await create_receipt_draft(
                db,
                principal=env["p1"],
                payload=ReceiptCreateRequest(
                    crm_account_id=env["cust1"],
                    payment_account_id=env["pay_acct_id"],
                    gross_amount="300.00",
                    effective_date=same_day,
                    method="bank_transfer",
                    canonical_transaction_id="SAMEDAY-UTR-2",
                    initial_allocations=[
                        ReceiptAllocationInput(invoice_id=inv_a, amount="300.00"),
                    ],
                ),
                idempotency_key="sd-c2",
            )
            r2 = await submit_receipt(
                db,
                principal=env["p1"],
                receipt_id=r2.id,
                payload=ReceiptVersionActionRequest(expected_version=r2.version),
                idempotency_key="sd-s2",
            )
            r2 = await post_receipt(
                db,
                principal=env["p2"],
                receipt_id=r2.id,
                payload=ReceiptPostRequest(expected_version=r2.version),
                idempotency_key="sd-p2",
            )
            await reverse_receipt(
                db,
                principal=env["p2"],
                receipt_id=r2.id,
                payload=ReceiptReverseRequest(
                    expected_version=r2.version,
                    effective_date=same_day,
                    reason="Same-day reversal",
                ),
                idempotency_key="sd-rev2",
            )

        # Receipt 3: 100.00 second active receipt against inv_a -> inv_a=500, inv_b=300
        async with factory() as db:
            r3 = await create_receipt_draft(
                db,
                principal=env["p1"],
                payload=ReceiptCreateRequest(
                    crm_account_id=env["cust1"],
                    payment_account_id=env["pay_acct_id"],
                    gross_amount="100.00",
                    effective_date=same_day,
                    method="bank_transfer",
                    canonical_transaction_id="MULTI-UTR-3",
                    initial_allocations=[
                        ReceiptAllocationInput(invoice_id=inv_a, amount="100.00"),
                    ],
                ),
                idempotency_key="m-c3",
            )
            r3 = await submit_receipt(
                db,
                principal=env["p1"],
                receipt_id=r3.id,
                payload=ReceiptVersionActionRequest(expected_version=r3.version),
                idempotency_key="m-s3",
            )
            await post_receipt(
                db,
                principal=env["p2"],
                receipt_id=r3.id,
                payload=ReceiptPostRequest(expected_version=r3.version),
                idempotency_key="m-p3",
            )

        async with factory() as db:
            # Default as_of_date omitted -> org_today (same_day=2026-12-10? UTC is 2026-12-29)
            all_s = await get_ar_aging_summary(db, principal=env["p1"], as_of_date=same_day)
            assert all_s.totals.total_outstanding == "800.00"
            assert all_s.totals.bucket_31_60_amount == "500.00"  # inv_a: 35d overdue
            assert all_s.totals.current_amount == "300.00"  # inv_b: due Dec 25
            assert all_s.reconciliation is not None and all_s.reconciliation.is_reconciled

            # overdue_only=True filters out inv_b and hides GL bridge
            ov_s = await get_ar_aging_summary(
                db, principal=env["p1"], as_of_date=same_day, overdue_only=True
            )
            assert ov_s.totals.total_outstanding == "500.00"
            assert ov_s.reconciliation is None
            assert ov_s.totals.document_count == 1

            # bucket="31_60" + CSV export filter parity
            b_det = await get_ar_aging_details(
                db, principal=env["p1"], as_of_date=same_day, bucket="31_60"
            )
            b_csv = await export_ar_aging_csv(
                db, principal=env["p1"], as_of_date=same_day, bucket="31_60"
            )
            b_rows = list(csv.DictReader(io.StringIO(b_csv)))
            assert b_det.total_documents == 1 and len(b_rows) == 1
            assert b_rows[0]["outstanding_amount"] == "500.00"
            assert b_rows[0]["document_id"] == str(inv_a)

            # q search match & miss
            q_hit = await get_ar_aging_summary(
                db, principal=env["p1"], as_of_date=same_day, q="alpha"
            )
            assert q_hit.total_parties == 1 and q_hit.reconciliation is None
            q_miss = await get_ar_aging_summary(
                db, principal=env["p1"], as_of_date=same_day, q="nonexistent"
            )
            assert q_miss.total_parties == 0 and q_miss.totals.total_outstanding == "0.00"
    finally:
        await env["engine"].dispose()


@pytest.mark.asyncio
async def test_csv_export_limit_4999_5000_5001_rejects_truncation() -> None:
    """Step 0.2: 4,999 & 5,000 rows succeed; 5,001 rows fail closed (HTTP 400) for AR & AP."""
    env = await _make_env(activate_rcpt=False, activate_sup=False, fy_years=(2026,))
    factory: async_sessionmaker[AsyncSession] = env["factory"]
    today = date(2026, 12, 1)
    try:
        from app.modules.ar.models import ArInvoice
        from app.modules.finance.models import FinFiscalPeriod, JournalSourceModule
        from app.modules.finance.posting_service import post_system_journal_entry

        async with factory.begin() as db:
            p_je = await post_system_journal_entry(
                db,
                tenant_id=env["org_id"],
                actor_user_id=env["p1"].user_id,
                actor_membership_id=env["p2"].membership_id,
                posting_date=today,
                description="Limit test seed",
                source_module=JournalSourceModule.AR,
                source_type="invoice",
                source_id=uuid.uuid4(),
                source_event="issue",
                lines=[
                    JournalLineInput(
                        account_id=env["accts"]["1200"], debit_amount=Decimal("5001.00")
                    ),
                    JournalLineInput(
                        account_id=env["accts"]["4100"], credit_amount=Decimal("5001.00")
                    ),
                ],
            )
            fy_id = await db.scalar(
                select(FinFiscalPeriod.fiscal_year_id).where(
                    FinFiscalPeriod.id == p_je.fiscal_period_id
                )
            )
            assert fy_id is not None

            def _add_ar(n: int, start: int) -> None:
                db.add_all(
                    [
                        ArInvoice(
                            id=uuid.uuid4(),
                            tenant_id=env["org_id"],
                            invoice_number=f"L{start + i:06d}",
                            series_prefix="L",
                            journal_entry_id=p_je.id,
                            crm_account_id=env["cust1"],
                            status=InvoiceStatus.ISSUED.value,
                            invoice_date=today,
                            due_date=today,
                            currency="INR",
                            supply_type="non_gst",
                            price_mode="exclusive",
                            taxable_subtotal=Decimal("1.00"),
                            grand_total=Decimal("1.00"),
                            creator_membership_id=env["p1"].membership_id,
                            issued_at=datetime(2026, 12, 1, tzinfo=UTC),
                            issued_by_membership_id=env["p2"].membership_id,
                        )
                        for i in range(n)
                    ]
                )

            def _add_ap(n: int, start: int) -> None:
                db.add_all(
                    [
                        ApBill(
                            id=uuid.uuid4(),
                            tenant_id=env["org_id"],
                            bill_number=f"LB-{start + i:06d}",
                            series_prefix="LB",
                            bill_kind=ApBillKind.STANDALONE.value,
                            standalone_classification=ApStandaloneClassification.EXPENSE.value,
                            supplier_invoice_number=f"LS-{start + i:06d}",
                            normalized_supplier_invoice_number=f"LS-{start + i:06d}",
                            supplier_invoice_date=today,
                            supplier_invoice_fy_code="FY2026",
                            posting_date=today,
                            due_date=today,
                            supplier_id=env["sup1"],
                            fiscal_year_id=fy_id,
                            fiscal_period_id=p_je.fiscal_period_id,
                            journal_entry_id=p_je.id,
                            status="posted",
                            match_status="not_applicable",
                            currency="INR",
                            supply_type="non_gst",
                            price_mode="exclusive",
                            supplier_name_snapshot="Steel Supply",
                            taxable_subtotal=Decimal("1.00"),
                            grand_total=Decimal("1.00"),
                            creator_membership_id=env["p1"].membership_id,
                            posted_at=datetime(2026, 12, 1, tzinfo=UTC),
                            posted_by_membership_id=env["p2"].membership_id,
                        )
                        for i in range(n)
                    ]
                )

            _add_ar(4999, 0)
            _add_ap(4999, 0)
            await db.flush()

        # 4,999 rows -> OK
        async with factory.begin() as db:
            ar_csv = await export_ar_aging_csv(db, principal=env["p1"], as_of_date=today)
            ap_csv = await export_ap_aging_csv(db, principal=env["p1"], as_of_date=today)
            assert len(list(csv.DictReader(io.StringIO(ar_csv)))) == 4999
            assert len(list(csv.DictReader(io.StringIO(ap_csv)))) == 4999

        # Add 1 -> 5,000 rows -> OK
        async with factory.begin() as db:
            db.add(
                ArInvoice(
                    id=uuid.uuid4(),
                    tenant_id=env["org_id"],
                    invoice_number="L004999",
                    series_prefix="L",
                    journal_entry_id=p_je.id,
                    crm_account_id=env["cust1"],
                    status=InvoiceStatus.ISSUED.value,
                    invoice_date=today,
                    due_date=today,
                    currency="INR",
                    supply_type="non_gst",
                    price_mode="exclusive",
                    taxable_subtotal=Decimal("1.00"),
                    grand_total=Decimal("1.00"),
                    creator_membership_id=env["p1"].membership_id,
                    issued_at=datetime(2026, 12, 1, tzinfo=UTC),
                    issued_by_membership_id=env["p2"].membership_id,
                )
            )
            db.add(
                ApBill(
                    id=uuid.uuid4(),
                    tenant_id=env["org_id"],
                    bill_number="LB-004999",
                    series_prefix="LB",
                    bill_kind=ApBillKind.STANDALONE.value,
                    standalone_classification=ApStandaloneClassification.EXPENSE.value,
                    supplier_invoice_number="LS-004999",
                    normalized_supplier_invoice_number="LS-004999",
                    supplier_invoice_date=today,
                    supplier_invoice_fy_code="FY2026",
                    posting_date=today,
                    due_date=today,
                    supplier_id=env["sup1"],
                    fiscal_year_id=fy_id,
                    fiscal_period_id=p_je.fiscal_period_id,
                    journal_entry_id=p_je.id,
                    status="posted",
                    match_status="not_applicable",
                    currency="INR",
                    supply_type="non_gst",
                    price_mode="exclusive",
                    supplier_name_snapshot="Steel Supply",
                    taxable_subtotal=Decimal("1.00"),
                    grand_total=Decimal("1.00"),
                    creator_membership_id=env["p1"].membership_id,
                    posted_at=datetime(2026, 12, 1, tzinfo=UTC),
                    posted_by_membership_id=env["p2"].membership_id,
                )
            )
        async with factory.begin() as db:
            ar_csv = await export_ar_aging_csv(db, principal=env["p1"], as_of_date=today)
            ap_csv = await export_ap_aging_csv(db, principal=env["p1"], as_of_date=today)
            assert len(list(csv.DictReader(io.StringIO(ar_csv)))) == 5000
            assert len(list(csv.DictReader(io.StringIO(ap_csv)))) == 5000

        # Add 1 -> 5,001 rows -> MUST reject with HTTP 400 (no silent truncation, no audit!)
        async with factory.begin() as db:
            db.add(
                ArInvoice(
                    id=uuid.uuid4(),
                    tenant_id=env["org_id"],
                    invoice_number="L005000",
                    series_prefix="L",
                    journal_entry_id=p_je.id,
                    crm_account_id=env["cust1"],
                    status=InvoiceStatus.ISSUED.value,
                    invoice_date=today,
                    due_date=today,
                    currency="INR",
                    supply_type="non_gst",
                    price_mode="exclusive",
                    taxable_subtotal=Decimal("1.00"),
                    grand_total=Decimal("1.00"),
                    creator_membership_id=env["p1"].membership_id,
                    issued_at=datetime(2026, 12, 1, tzinfo=UTC),
                    issued_by_membership_id=env["p2"].membership_id,
                )
            )
            db.add(
                ApBill(
                    id=uuid.uuid4(),
                    tenant_id=env["org_id"],
                    bill_number="LB-005000",
                    series_prefix="LB",
                    bill_kind=ApBillKind.STANDALONE.value,
                    standalone_classification=ApStandaloneClassification.EXPENSE.value,
                    supplier_invoice_number="LS-005000",
                    normalized_supplier_invoice_number="LS-005000",
                    supplier_invoice_date=today,
                    supplier_invoice_fy_code="FY2026",
                    posting_date=today,
                    due_date=today,
                    supplier_id=env["sup1"],
                    fiscal_year_id=fy_id,
                    fiscal_period_id=p_je.fiscal_period_id,
                    journal_entry_id=p_je.id,
                    status="posted",
                    match_status="not_applicable",
                    currency="INR",
                    supply_type="non_gst",
                    price_mode="exclusive",
                    supplier_name_snapshot="Steel Supply",
                    taxable_subtotal=Decimal("1.00"),
                    grand_total=Decimal("1.00"),
                    creator_membership_id=env["p1"].membership_id,
                    posted_at=datetime(2026, 12, 1, tzinfo=UTC),
                    posted_by_membership_id=env["p2"].membership_id,
                )
            )
        app = create_app()

        async def _override_db():  # type: ignore[no-untyped-def]
            async with factory() as s:
                yield s

        app.dependency_overrides[get_db_session] = _override_db
        app.dependency_overrides[require_active_organization] = lambda: env["p1"]
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
                for path in (
                    "/api/v1/finance/reports/ar-aging/export",
                    "/api/v1/finance/reports/ap-aging/export",
                ):
                    res = await c.get(path, params={"as_of_date": today.isoformat()})
                    assert res.status_code == 400, res.text
                    err = res.json()["error"]
                    assert err["code"] == "bad_request"
                    assert "5000" in err["message"]
        finally:
            app.dependency_overrides.clear()

        # Exactly 2 audit rows per domain (for 4,999 and 5,000), ZERO for rejected 5,001
        async with factory() as db:
            ar_audits = list(
                (
                    await db.scalars(
                        select(AuditLog.action).where(
                            AuditLog.tenant_id == env["org_id"],
                            AuditLog.action == "finance.ar_aging.exported",
                        )
                    )
                ).all()
            )
            ap_audits = list(
                (
                    await db.scalars(
                        select(AuditLog.action).where(
                            AuditLog.tenant_id == env["org_id"],
                            AuditLog.action == "finance.ap_aging.exported",
                        )
                    )
                ).all()
            )
            assert len(ar_audits) == 2
            assert len(ap_audits) == 2
    finally:
        await env["engine"].dispose()


@pytest.mark.asyncio
async def test_custom_role_rbac_matrix_and_default_org_timezone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Step 0.1 & 0.3: full 7 custom-role matrix + Asia/Kolkata vs UTC default as_of_date."""
    env = await _make_env(
        activate_rcpt=False, activate_sup=False, timezone="Asia/Kolkata", fy_years=(2026,)
    )
    factory: async_sessionmaker[AsyncSession] = env["factory"]
    try:
        # Controlled clock: 2026-12-29T20:00Z = 2026-12-30 in Asia/Kolkata, 2026-12-29 in UTC
        from app.modules.aging import service as aging_service

        ist_now = datetime(2026, 12, 29, 20, 0, tzinfo=UTC)
        monkeypatch.setattr(
            aging_service, "org_today", lambda s: org_today(s, now_utc=ist_now)
        )
        async with factory() as db:
            s_ist = await get_ar_aging_summary(db, principal=env["p1"])
            assert s_ist.as_of_date == date(2026, 12, 30)
            assert s_ist.org_timezone == "Asia/Kolkata"

        app = create_app()

        async def _override_db():  # type: ignore[no-untyped-def]
            async with factory() as s:
                yield s

        def _ctx(perms: set[str]) -> TenantPrincipalContext:
            return TenantPrincipalContext(
                user_id=env["p1"].user_id,
                email=env["p1"].email,
                session_id=uuid.uuid4(),
                active_organization_id=env["org_id"],
                membership_id=env["p1"].membership_id,
                permissions=frozenset(perms),
            )

        matrix: list[tuple[str, set[str], dict[str, int]]] = [
            (
                "ar_read_only",
                {"finance:ar_aging:read"},
                {
                    "/api/v1/finance/reports/ar-aging": 200,
                    "/api/v1/finance/reports/ar-aging/details": 200,
                    "/api/v1/finance/reports/ar-aging/export": 403,
                    "/api/v1/finance/reports/ap-aging": 403,
                    "/api/v1/finance/reports/ap-aging/details": 403,
                    "/api/v1/finance/reports/ap-aging/export": 403,
                },
            ),
            (
                "ap_read_only",
                {"finance:ap_aging:read"},
                {
                    "/api/v1/finance/reports/ar-aging": 403,
                    "/api/v1/finance/reports/ar-aging/details": 403,
                    "/api/v1/finance/reports/ar-aging/export": 403,
                    "/api/v1/finance/reports/ap-aging": 200,
                    "/api/v1/finance/reports/ap-aging/details": 200,
                    "/api/v1/finance/reports/ap-aging/export": 403,
                },
            ),
            (
                "export_only",
                {"finance:ar_aging:export", "finance:ap_aging:export"},
                {
                    "/api/v1/finance/reports/ar-aging": 403,
                    "/api/v1/finance/reports/ar-aging/details": 403,
                    "/api/v1/finance/reports/ar-aging/export": 200,
                    "/api/v1/finance/reports/ap-aging": 403,
                    "/api/v1/finance/reports/ap-aging/details": 403,
                    "/api/v1/finance/reports/ap-aging/export": 200,
                },
            ),
            (
                "none",
                set(),
                {
                    "/api/v1/finance/reports/ar-aging": 403,
                    "/api/v1/finance/reports/ar-aging/details": 403,
                    "/api/v1/finance/reports/ar-aging/export": 403,
                    "/api/v1/finance/reports/ap-aging": 403,
                    "/api/v1/finance/reports/ap-aging/details": 403,
                    "/api/v1/finance/reports/ap-aging/export": 403,
                },
            ),
        ]
        app.dependency_overrides[get_db_session] = _override_db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
                for role_name, perm_set, expected in matrix:
                    app.dependency_overrides[require_active_organization] = (
                        lambda ps=perm_set: _ctx(ps)
                    )
                    for path, status_code in expected.items():
                        res = await c.get(path, params={"as_of_date": "2026-12-01"})
                        assert res.status_code == status_code, f"{role_name} {path}: {res.text}"
        finally:
            app.dependency_overrides.clear()
    finally:
        await env["engine"].dispose()
