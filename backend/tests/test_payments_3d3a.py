"""Comprehensive Phase 3D-3a unit & service tests for Customer Receipts, Advances & AR."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from app.common.models import Base
from app.core.exceptions import AppError, ConflictError
from app.modules.ar.invoices_service import (
    create_invoice,
    get_invoice_detail,
    issue_invoice,
    list_invoices,
    void_invoice,
)
from app.modules.ar.models import ArInvoice, NoteReasonCode, NoteType
from app.modules.ar.notes_service import create_note, issue_note, void_note
from app.modules.ar.reconciliation_service import get_ar_control_reconciliation
from app.modules.ar.schemas import (
    ArInvoiceCreate,
    ArInvoiceLineInput,
    ArIssueRequest,
    ArNoteCreate,
    ArNoteLineInput,
    ArVoidRequest,
)
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.models import CrmAccount
from app.modules.finance.coa_service import initialize_finance, list_accounts
from app.modules.finance.journals_service import (
    create_journal_entry,
    delete_journal_entry,
    update_journal_entry,
)
from app.modules.finance.models import FinAccount, FinJournalLine
from app.modules.finance.periods_service import hard_close_period, list_periods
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
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.payments import models as _pay_models  # noqa: F401
from app.modules.payments.accounts_service import (
    activate_receipts,
    create_payment_account,
    get_receipts_settings,
)
from app.modules.payments.common import canonicalize_transaction_id
from app.modules.payments.models import PaymentStatus
from app.modules.payments.receipts_service import (
    allocate_receipt,
    cancel_receipt_draft,
    create_receipt_draft,
    export_receipts_csv,
    get_receipt_detail,
    list_receipts,
    post_receipt,
    reject_receipt,
    reverse_receipt,
    submit_receipt,
    unapply_receipt_allocation,
    update_receipt_draft,
)
from app.modules.payments.reconciliation_service import (
    get_ar_open_items,
    get_customer_advances_reconciliation,
    get_customer_outstanding,
)
from app.modules.payments.schemas import (
    PaymentAccountCreateRequest,
    ReceiptAllocateRequest,
    ReceiptAllocationInput,
    ReceiptCreateRequest,
    ReceiptPostRequest,
    ReceiptRejectRequest,
    ReceiptReverseRequest,
    ReceiptsActivateRequest,
    ReceiptUnapplyRequest,
    ReceiptUpdateRequest,
    ReceiptVersionActionRequest,
)
from app.modules.rbac.catalog import ALL_PERMISSIONS
from app.modules.users.models import OrganizationMembership, User
from app.scripts.backfill_payments_3d3a import backfill_receipts_coa_accounts
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


async def _dump_je(
    db: AsyncSession, je_id: uuid.UUID, code_by_id: dict[uuid.UUID, str]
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
    legs = [(code_by_id[r.account_id], r.debit_amount, r.credit_amount) for r in rows]
    assert sum((d for _, d, _ in legs), Decimal("0.00")) == sum(
        (c for _, _, c in legs), Decimal("0.00")
    )
    return legs


async def _make_env(
    *,
    activate: bool = True,
    allow_self_post: bool = False,
    allow_self_issue_invoice: bool = True,
) -> dict[str, object]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)
    today = datetime.now(UTC).date()
    fy_start_year = today.year

    async with factory.begin() as db:
        u1 = User(id=uuid.uuid4(), email="maker@pay.local", password_hash="$x")
        u2 = User(id=uuid.uuid4(), email="checker@pay.local", password_hash="$x")
        org = Organization(
            id=uuid.uuid4(), name="Payments Test Org", slug=f"pay-{uuid.uuid4().hex[:6]}"
        )
        db.add_all([u1, u2, org])
        await db.flush()
        settings = OrganizationSetting(
            tenant_id=org.id,
            default_currency="INR",
            timezone="UTC",
            allow_self_posting_journal=True,
            allow_self_issue_invoice=allow_self_issue_invoice,
            gst_registered=False,
        )
        m1 = OrganizationMembership(tenant_id=org.id, user_id=u1.id, status="active")
        m2 = OrganizationMembership(tenant_id=org.id, user_id=u2.id, status="active")
        cust = CrmAccount(
            tenant_id=org.id,
            name="Acme Buyer",
            status="active",
        )
        db.add_all([settings, m1, m2, cust])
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

    async with factory() as db:
        await initialize_finance(
            db,
            principal=maker,
            payload=FinanceInitializeRequest(
                functional_currency="INR",
                fiscal_year_start_month=1,
                initial_fiscal_year_start_year=fy_start_year,
            ),
            idempotency_key=f"init-{uuid.uuid4().hex}",
        )
        await db.commit()

    async with factory() as db:
        accts = (await list_accounts(db, principal=maker, limit=200)).items
        code_by_id = {a.id: a.code for a in accts}
        id_by_code = {a.code: a.id for a in accts}

        bank_pa = await create_payment_account(
            db,
            principal=maker,
            payload=PaymentAccountCreateRequest(
                gl_account_id=id_by_code["1120"],
                account_kind="bank",
                code="HDFC-01",
                name="HDFC Operating",
                masked_label="****1234",
                method_allowlist=["bank_transfer", "upi", "card", "cheque"],
                effective_from=date(fy_start_year, 1, 1),
            ),
            idempotency_key=f"pa-bank-{uuid.uuid4().hex}",
        )
        cash_pa = await create_payment_account(
            db,
            principal=maker,
            payload=PaymentAccountCreateRequest(
                gl_account_id=id_by_code["1110"],
                account_kind="cash",
                code="PETTY-01",
                name="Petty Cash",
                method_allowlist=["cash"],
                effective_from=date(fy_start_year, 1, 1),
            ),
            idempotency_key=f"pa-cash-{uuid.uuid4().hex}",
        )
        if activate:
            await activate_receipts(
                db,
                principal=maker,
                payload=ReceiptsActivateRequest(allow_self_post=allow_self_post),
                idempotency_key=f"act-{uuid.uuid4().hex}",
            )

    return {
        "engine": engine,
        "factory": factory,
        "org_id": org.id,
        "cust_id": cust.id,
        "maker": maker,
        "checker": checker,
        "today": today,
        "code_by_id": code_by_id,
        "id_by_code": id_by_code,
        "bank_pa_id": bank_pa.id,
        "cash_pa_id": cash_pa.id,
    }


async def _issue_ar_inv(
    factory: async_sessionmaker[AsyncSession],
    *,
    maker: TenantPrincipalContext,
    cust_id: uuid.UUID,
    inv_date: date,
    amount: Decimal,
    desc: str = "Consulting",
) -> uuid.UUID:
    async with factory() as db:
        inv = await create_invoice(
            db,
            principal=maker,
            payload=ArInvoiceCreate(
                crm_account_id=cust_id,
                invoice_date=inv_date,
                due_date=inv_date + timedelta(days=30),
                lines=[
                    ArInvoiceLineInput(
                        description=desc,
                        product_type="service",
                        quantity=Decimal("1"),
                        unit_price=amount,
                    )
                ],
            ),
            idempotency_key=f"inv-c-{uuid.uuid4().hex}",
        )
        await db.commit()
    async with factory() as db:
        issued = await issue_invoice(
            db,
            principal=maker,
            invoice_id=inv.id,
            payload=ArIssueRequest(expected_version=inv.version),
            idempotency_key=f"inv-i-{uuid.uuid4().hex}",
        )
        await db.commit()
        return issued.id


def test_canonicalize_transaction_id_preserves_case_and_leading_zeros() -> None:
    assert canonicalize_transaction_id("  utr-00AbC-12  ") == "utr-00AbC-12"
    assert canonicalize_transaction_id("00123") != canonicalize_transaction_id("123")
    assert canonicalize_transaction_id("abc") != canonicalize_transaction_id("ABC")
    assert canonicalize_transaction_id("   ") is None


def test_receipt_schema_rejects_floats_bad_scale_and_partial_unapply() -> None:
    with pytest.raises(ValidationError):
        ReceiptCreateRequest(
            crm_account_id=uuid.uuid4(),
            payment_account_id=uuid.uuid4(),
            effective_date=date(2026, 1, 1),
            method="bank_transfer",
            gross_amount=12.5,
        )
    with pytest.raises(ValidationError):
        ReceiptCreateRequest(
            crm_account_id=uuid.uuid4(),
            payment_account_id=uuid.uuid4(),
            effective_date=date(2026, 1, 1),
            method="bank_transfer",
            gross_amount="10.123",
        )
    with pytest.raises(ValidationError):
        ReceiptCreateRequest(
            crm_account_id=uuid.uuid4(),
            payment_account_id=uuid.uuid4(),
            effective_date=date(2026, 1, 1),
            method="bank_transfer",
            gross_amount="0.00",
        )
    with pytest.raises(ValidationError):
        ReceiptUnapplyRequest.model_validate(
            {
                "expected_version": 2,
                "effective_date": "2026-01-01",
                "reason": "test partial",
                "amount": "10.00",
            }
        )


@pytest.mark.asyncio
async def test_full_receipt_472_journals_derived_paid_and_zero_variance() -> None:
    env = await _make_env()
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    checker: TenantPrincipalContext = env["checker"]  # type: ignore[assignment]
    cust_id: uuid.UUID = env["cust_id"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]
    code_by_id: dict[uuid.UUID, str] = env["code_by_id"]  # type: ignore[assignment]
    bank_pa_id: uuid.UUID = env["bank_pa_id"]  # type: ignore[assignment]

    try:
        inv_id = await _issue_ar_inv(
            factory, maker=maker, cust_id=cust_id, inv_date=today, amount=Decimal("472.00")
        )
        async with factory() as db:
            draft = await create_receipt_draft(
                db,
                principal=maker,
                payload=ReceiptCreateRequest(
                    crm_account_id=cust_id,
                    payment_account_id=bank_pa_id,
                    effective_date=today,
                    method="bank_transfer",
                    gross_amount="472.00",
                    canonical_transaction_id="UTR-00472",
                    initial_allocations=[
                        ReceiptAllocationInput(invoice_id=inv_id, amount="472.00")
                    ],
                ),
                idempotency_key="rcpt-472-c",
            )
            sub = await submit_receipt(
                db,
                principal=maker,
                receipt_id=draft.id,
                payload=ReceiptVersionActionRequest(expected_version=draft.version),
                idempotency_key="rcpt-472-s",
            )
            # Maker-checker SoD blocks maker from posting
            with pytest.raises(AppError) as sod_err:
                await post_receipt(
                    db,
                    principal=maker,
                    receipt_id=sub.id,
                    payload=ReceiptPostRequest(expected_version=sub.version),
                    idempotency_key="rcpt-472-p-sod",
                )
            assert sod_err.value.status_code == 403
            await db.rollback()

        async with factory() as db:
            posted = await post_receipt(
                db,
                principal=checker,
                receipt_id=sub.id,
                payload=ReceiptPostRequest(expected_version=sub.version),
                idempotency_key="rcpt-472-p",
            )
            assert posted.status == PaymentStatus.POSTED.value
            assert posted.allocated_amount == "472.00"
            assert posted.available_advance == "0.00"
            assert len(posted.events) == 2

            post_evt = next(e for e in posted.events if e.event_kind == "post")
            apply_evt = next(e for e in posted.events if e.event_kind == "apply")
            assert await _dump_je(db, post_evt.journal_entry_id, code_by_id) == [
                ("1120", Decimal("472.00"), Decimal("0.00")),
                ("2410", Decimal("0.00"), Decimal("472.00")),
            ]
            assert await _dump_je(db, apply_evt.journal_entry_id, code_by_id) == [
                ("2410", Decimal("472.00"), Decimal("0.00")),
                ("1200", Decimal("0.00"), Decimal("472.00")),
            ]

            # Derived amount_paid == 472.00 while stored ar_invoices.amount_paid stays 0.00!
            inv_dto = await get_invoice_detail(db, principal=maker, invoice_id=inv_id)
            assert inv_dto.amount_paid == Decimal("472.00")
            raw_inv = await db.scalar(select(ArInvoice).where(ArInvoice.id == inv_id))
            assert raw_inv is not None and raw_inv.amount_paid == Decimal("0.00")

            # list_invoices also derives amount_paid
            inv_list = await list_invoices(db, principal=maker)
            assert inv_list.items[0].amount_paid == Decimal("472.00")

            # Reconciliations match exactly 0.00 variance
            ar_recon = await get_ar_control_reconciliation(db, principal=maker, as_of_date=today)
            assert ar_recon.subledger_balance == Decimal("0.00")
            assert ar_recon.net_applied_receipts == Decimal("472.00")
            assert ar_recon.payments_module_posted == Decimal("-472.00")
            assert ar_recon.gl_control_balance == Decimal("0.00")
            assert ar_recon.variance == Decimal("0.00")
            assert ar_recon.is_reconciled is True

            adv_recon = await get_customer_advances_reconciliation(
                db, principal=maker, as_of_date=today
            )
            assert adv_recon.subledger_advance_balance == "0.00"
            assert adv_recon.gl_advance_balance == "0.00"
            assert adv_recon.variance == "0.00"
            assert adv_recon.is_reconciled is True
    finally:
        engine: AsyncEngine = env["engine"]  # type: ignore[assignment]
        await engine.dispose()


@pytest.mark.asyncio
async def test_split_advance_dated_replay_unapply_reverse_and_dup_bank_mvt() -> None:
    env = await _make_env()
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    checker: TenantPrincipalContext = env["checker"]  # type: ignore[assignment]
    cust_id: uuid.UUID = env["cust_id"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]
    bank_pa_id: uuid.UUID = env["bank_pa_id"]  # type: ignore[assignment]
    d1 = today - timedelta(days=2)
    d2 = today - timedelta(days=1)
    d3 = today

    try:
        # Ensure d1 is in same open FY (skip backward if Jan 1)
        if d1.year != today.year:
            d1 = d2 = d3 = today
        inv1 = await _issue_ar_inv(
            factory, maker=maker, cust_id=cust_id, inv_date=d1, amount=Decimal("600.00"), desc="I1"
        )
        inv2 = await _issue_ar_inv(
            factory, maker=maker, cust_id=cust_id, inv_date=d1, amount=Decimal("300.00"), desc="I2"
        )

        # D1: Receive 900 -> apply 600 to inv1, 250 to inv2, keep 50 advance
        async with factory() as db:
            r = await create_receipt_draft(
                db,
                principal=maker,
                payload=ReceiptCreateRequest(
                    crm_account_id=cust_id,
                    payment_account_id=bank_pa_id,
                    effective_date=d1,
                    method="bank_transfer",
                    gross_amount="900.00",
                    canonical_transaction_id="UTR-SPLIT-900",
                    initial_allocations=[
                        ReceiptAllocationInput(invoice_id=inv1, amount="600.00"),
                        ReceiptAllocationInput(invoice_id=inv2, amount="250.00"),
                    ],
                ),
                idempotency_key="split-c",
            )
            r = await submit_receipt(
                db,
                principal=maker,
                receipt_id=r.id,
                payload=ReceiptVersionActionRequest(expected_version=r.version),
                idempotency_key="split-s",
            )
            r = await post_receipt(
                db,
                principal=checker,
                receipt_id=r.id,
                payload=ReceiptPostRequest(
                    expected_version=r.version, confirm_unallocated_advance=True
                ),
                idempotency_key="split-p",
            )
            assert r.allocated_amount == "850.00"
            assert r.available_advance == "50.00"

        # D2: Allocate remaining 50 advance to inv2
        async with factory() as db:
            r = await allocate_receipt(
                db,
                principal=checker,
                receipt_id=r.id,
                payload=ReceiptAllocateRequest(
                    expected_version=r.version,
                    effective_date=d2,
                    allocations=[ReceiptAllocationInput(invoice_id=inv2, amount="50.00")],
                ),
                idempotency_key="split-a3",
            )
            assert r.allocated_amount == "900.00"
            assert r.available_advance == "0.00"
            a3 = [a for a in r.allocations if a.allocation_kind == "apply" and a.amount == "50.00"][
                0
            ]

            # Dated replay D1 vs D2
            if d1 != d2:
                ar_d1 = await get_ar_control_reconciliation(db, principal=maker, as_of_date=d1)
                adv_d1 = await get_customer_advances_reconciliation(
                    db, principal=maker, as_of_date=d1
                )
                assert ar_d1.subledger_balance == Decimal("50.00")
                assert ar_d1.variance == Decimal("0.00")
                assert adv_d1.subledger_advance_balance == "50.00"
                assert adv_d1.variance == "0.00"

            ar_d2 = await get_ar_control_reconciliation(db, principal=maker, as_of_date=d2)
            assert ar_d2.subledger_balance == Decimal("0.00")
            assert ar_d2.variance == Decimal("0.00")

        # D3: Unapply A3, double-unapply rejected, then Reverse entire receipt
        async with factory() as db:
            r = await unapply_receipt_allocation(
                db,
                principal=checker,
                receipt_id=r.id,
                allocation_id=a3.id,
                payload=ReceiptUnapplyRequest(
                    expected_version=r.version, effective_date=d3, reason="Misapplied"
                ),
                idempotency_key="split-u3",
            )
            assert r.available_advance == "50.00"

            with pytest.raises(AppError) as dup_u:
                await unapply_receipt_allocation(
                    db,
                    principal=checker,
                    receipt_id=r.id,
                    allocation_id=a3.id,
                    payload=ReceiptUnapplyRequest(
                        expected_version=r.version, effective_date=d3, reason="Duplicate undo"
                    ),
                    idempotency_key="split-u3-dup",
                )
            assert dup_u.value.code == "allocation_already_unapplied"
            await db.rollback()

        async with factory() as db:
            rev = await reverse_receipt(
                db,
                principal=checker,
                receipt_id=r.id,
                payload=ReceiptReverseRequest(
                    expected_version=r.version, effective_date=d3, reason="Cheque bounced"
                ),
                idempotency_key="split-rev",
            )
            assert rev.status == PaymentStatus.REVERSED.value
            assert rev.allocated_amount == "0.00"
            assert rev.available_advance == "0.00"

            ar_d3 = await get_ar_control_reconciliation(db, principal=maker, as_of_date=d3)
            adv_d3 = await get_customer_advances_reconciliation(
                db, principal=maker, as_of_date=d3
            )
            assert ar_d3.subledger_balance == Decimal("900.00")
            assert ar_d3.variance == Decimal("0.00")
            assert adv_d3.subledger_advance_balance == "0.00"
            assert adv_d3.variance == "0.00"

            # Customer outstanding matches 900.00 open, 0.00 advance
            co = await get_customer_outstanding(
                db, principal=maker, crm_account_id=cust_id, as_of_date=d3
            )
            assert co.outstanding_receivable == "900.00"
            assert co.available_customer_advance == "0.00"

            open_items = await get_ar_open_items(db, principal=maker, as_of_date=d3)
            assert len(open_items.items) == 2

        # Permanent bank movement uniqueness: even AFTER reversal, reusing UTR-SPLIT-900 fails!
        async with factory() as db:
            d_dup = await create_receipt_draft(
                db,
                principal=maker,
                payload=ReceiptCreateRequest(
                    crm_account_id=cust_id,
                    payment_account_id=bank_pa_id,
                    effective_date=d3,
                    method="bank_transfer",
                    gross_amount="100.00",
                    canonical_transaction_id="UTR-SPLIT-900",
                ),
                idempotency_key="dup-mvt-c",
            )
            d_dup = await submit_receipt(
                db,
                principal=maker,
                receipt_id=d_dup.id,
                payload=ReceiptVersionActionRequest(expected_version=d_dup.version),
                idempotency_key="dup-mvt-s",
            )
            with pytest.raises(AppError) as dup_mvt:
                await post_receipt(
                    db,
                    principal=checker,
                    receipt_id=d_dup.id,
                    payload=ReceiptPostRequest(
                        expected_version=d_dup.version, confirm_unallocated_advance=True
                    ),
                    idempotency_key="dup-mvt-p",
                )
            assert dup_mvt.value.code == "duplicate_bank_movement"
    finally:
        engine: AsyncEngine = env["engine"]  # type: ignore[assignment]
        await engine.dispose()


@pytest.mark.asyncio
async def test_guards_manual_je_block_system_je_immutability_and_note_void_conflicts() -> None:
    env = await _make_env()
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    checker: TenantPrincipalContext = env["checker"]  # type: ignore[assignment]
    cust_id: uuid.UUID = env["cust_id"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]
    id_by_code: dict[str, uuid.UUID] = env["id_by_code"]  # type: ignore[assignment]
    bank_pa_id: uuid.UUID = env["bank_pa_id"]  # type: ignore[assignment]

    try:
        # 1. Manual JE targeting 2410 is BLOCKED while receipts_enabled=True
        async with factory() as db:
            with pytest.raises(AppError) as blk:
                await create_journal_entry(
                    db,
                    principal=maker,
                    payload=JournalEntryCreate(
                        posting_date=today,
                        description="Illegal manual 2410",
                        lines=[
                            JournalLineInput(
                                account_id=id_by_code["1120"], debit_amount=Decimal("10.00")
                            ),
                            JournalLineInput(
                                account_id=id_by_code["2410"], credit_amount=Decimal("10.00")
                            ),
                        ],
                    ),
                    idempotency_key="bad-je-2410",
                )
            assert blk.value.code == "controlled_account_manual_posting_blocked"
            await db.rollback()

        # 2. Issue invoice 200, apply 150 -> invoice void, credit note > 50 blocked!
        inv_id = await _issue_ar_inv(
            factory, maker=maker, cust_id=cust_id, inv_date=today, amount=Decimal("200.00")
        )
        async with factory() as db:
            inv_det = await get_invoice_detail(db, principal=maker, invoice_id=inv_id)
            orig_line_id = inv_det.lines[0].id
            r = await create_receipt_draft(
                db,
                principal=maker,
                payload=ReceiptCreateRequest(
                    crm_account_id=cust_id,
                    payment_account_id=bank_pa_id,
                    effective_date=today,
                    method="bank_transfer",
                    gross_amount="150.00",
                    canonical_transaction_id="UTR-GUARD-150",
                    initial_allocations=[
                        ReceiptAllocationInput(invoice_id=inv_id, amount="150.00")
                    ],
                ),
                idempotency_key="guard-c",
            )
            r = await submit_receipt(
                db,
                principal=maker,
                receipt_id=r.id,
                payload=ReceiptVersionActionRequest(expected_version=r.version),
                idempotency_key="guard-s",
            )
            r = await post_receipt(
                db,
                principal=checker,
                receipt_id=r.id,
                payload=ReceiptPostRequest(expected_version=r.version),
                idempotency_key="guard-p",
            )
            je_id = r.events[0].journal_entry_id

            # System JE from payments cannot be edited/deleted/reversed via generic endpoints
            with pytest.raises(AppError) as imm_err:
                await update_journal_entry(
                    db,
                    principal=maker,
                    entry_id=je_id,
                    payload=JournalEntryUpdate(expected_version=1, description="hack"),
                )
            assert imm_err.value.code in ("journal_not_draft", "system_journal_immutable")
            with pytest.raises(AppError) as del_err:
                await delete_journal_entry(
                    db,
                    principal=maker,
                    entry_id=je_id,
                    expected_version=1,
                )
            assert del_err.value.code in ("journal_not_draft", "system_journal_immutable")
            from app.modules.finance.models import FinJournalEntry

            je_row = await db.scalar(select(FinJournalEntry).where(FinJournalEntry.id == je_id))
            assert je_row is not None
            with pytest.raises(AppError) as rev_err:
                await reverse_journal_entry(
                    db,
                    principal=maker,
                    entry_id=je_id,
                    payload=JournalReverseRequest(
                        expected_version=je_row.version, reversal_date=today, reason="hack"
                    ),
                    idempotency_key="hack-rev",
                )
            assert rev_err.value.code == "system_journal_immutable"

            # Voiding invoice with active applied receipt is blocked
            with pytest.raises(AppError) as void_inv_err:
                await void_invoice(
                    db,
                    principal=maker,
                    invoice_id=inv_id,
                    payload=ArVoidRequest(
                        expected_version=inv_det.version, void_date=today, reason="Cancel"
                    ),
                    idempotency_key="void-inv-blk",
                )
            assert void_inv_err.value.code == "invoice_has_payments"

        # Credit note of 100 (> 50 remaining unpaid) is blocked
        async with factory() as db:
            cn = await create_note(
                db,
                principal=maker,
                payload=ArNoteCreate(
                    note_type=NoteType.CREDIT_NOTE,
                    original_invoice_id=inv_id,
                    note_date=today,
                    reason_code=NoteReasonCode.PRICE_CORRECTION,
                    reason_text="Discount",
                    lines=[
                        ArNoteLineInput(
                            original_invoice_line_id=orig_line_id,
                            quantity=Decimal("1"),
                            unit_price=Decimal("100.00"),
                        )
                    ],
                ),
                idempotency_key="cn-c",
            )
            await db.commit()
        async with factory() as db:
            with pytest.raises(AppError) as cn_err:
                await issue_note(
                    db,
                    principal=maker,
                    note_id=cn.id,
                    payload=ArIssueRequest(expected_version=cn.version),
                    idempotency_key="cn-i",
                )
            assert cn_err.value.code == "credit_exceeds_unpaid_balance"
            await db.rollback()

        # Debit note +50 -> allocate extra 50 -> voiding debit note blocked!
        async with factory() as db:
            dn = await create_note(
                db,
                principal=maker,
                payload=ArNoteCreate(
                    note_type=NoteType.DEBIT_NOTE,
                    original_invoice_id=inv_id,
                    note_date=today,
                    reason_code=NoteReasonCode.ADDITIONAL_CHARGE,
                    reason_text="Surcharge",
                    lines=[
                        ArNoteLineInput(
                            original_invoice_line_id=orig_line_id,
                            quantity=Decimal("1"),
                            unit_price=Decimal("50.00"),
                        )
                    ],
                ),
                idempotency_key="dn-c",
            )
            await db.commit()
        async with factory() as db:
            dn_i = await issue_note(
                db,
                principal=maker,
                note_id=dn.id,
                payload=ArIssueRequest(expected_version=dn.version),
                idempotency_key="dn-i",
            )
            await db.commit()
        async with factory() as db:
            r2 = await create_receipt_draft(
                db,
                principal=maker,
                payload=ReceiptCreateRequest(
                    crm_account_id=cust_id,
                    payment_account_id=bank_pa_id,
                    effective_date=today,
                    method="bank_transfer",
                    gross_amount="100.00",
                    canonical_transaction_id="UTR-GUARD-100",
                    initial_allocations=[
                        ReceiptAllocationInput(invoice_id=inv_id, amount="100.00")
                    ],
                ),
                idempotency_key="guard-r2-c",
            )
            r2 = await submit_receipt(
                db,
                principal=maker,
                receipt_id=r2.id,
                payload=ReceiptVersionActionRequest(expected_version=r2.version),
                idempotency_key="guard-r2-s",
            )
            await post_receipt(
                db,
                principal=checker,
                receipt_id=r2.id,
                payload=ReceiptPostRequest(expected_version=r2.version),
                idempotency_key="guard-r2-p",
            )
            with pytest.raises(AppError) as dn_void_err:
                await void_note(
                    db,
                    principal=maker,
                    note_id=dn_i.id,
                    payload=ArVoidRequest(
                        expected_version=dn_i.version, void_date=today, reason="Oops"
                    ),
                    idempotency_key="dn-void-blk",
                )
            assert dn_void_err.value.code == "note_void_exceeds_unpaid_balance"
            await db.rollback()
    finally:
        engine: AsyncEngine = env["engine"]  # type: ignore[assignment]
        await engine.dispose()


@pytest.mark.asyncio
async def test_inactive_org_draft_workflow_csv_replay_closed_period_and_backfill() -> None:
    env = await _make_env(activate=False)
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    checker: TenantPrincipalContext = env["checker"]  # type: ignore[assignment]
    org_id: uuid.UUID = env["org_id"]  # type: ignore[assignment]
    cust_id: uuid.UUID = env["cust_id"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]
    id_by_code: dict[str, uuid.UUID] = env["id_by_code"]  # type: ignore[assignment]
    bank_pa_id: uuid.UUID = env["bank_pa_id"]  # type: ignore[assignment]

    try:
        async with factory() as db:
            st = await get_receipts_settings(db, principal=maker)
            assert st.receipts_enabled is False
            assert st.supplier_payments_enabled is False

            # Inactive org CAN post manual JE to 2410 without block
            je = await create_journal_entry(
                db,
                principal=maker,
                payload=JournalEntryCreate(
                    posting_date=today,
                    description="Allowed manual 2410 when inactive",
                    lines=[
                        JournalLineInput(
                            account_id=id_by_code["1120"], debit_amount=Decimal("5.00")
                        ),
                        JournalLineInput(
                            account_id=id_by_code["2410"], credit_amount=Decimal("5.00")
                        ),
                    ],
                ),
                idempotency_key="ok-je-2410",
            )
            await post_journal_entry(
                db,
                principal=maker,
                entry_id=je.id,
                payload=JournalPostRequest(expected_version=je.version),
                idempotency_key="ok-je-2410-p",
            )
            await db.commit()

        # Activation blocked when 2410 carries non-zero GL balance!
        async with factory() as db:
            with pytest.raises(AppError) as bal_err:
                await activate_receipts(
                    db,
                    principal=maker,
                    payload=ReceiptsActivateRequest(),
                    idempotency_key="act-blocked",
                )
            assert bal_err.value.code == "existing_advance_gl_balance"
            await db.rollback()

        # Reverse manual JE -> now activation succeeds & replays idempotently
        async with factory() as db:
            await reverse_journal_entry(
                db,
                principal=maker,
                entry_id=je.id,
                payload=JournalReverseRequest(
                    expected_version=2, reversal_date=today, reason="Clear before activation"
                ),
                idempotency_key="clr-2410",
            )
            await db.commit()

        async with factory() as db:
            a1 = await activate_receipts(
                db,
                principal=maker,
                payload=ReceiptsActivateRequest(),
                idempotency_key="act-idem-1",
            )
            assert a1.receipts_enabled is True
        async with factory() as db:
            a2 = await activate_receipts(
                db,
                principal=maker,
                payload=ReceiptsActivateRequest(),
                idempotency_key="act-idem-1",
            )
            assert a2.receipts_enabled is True
            assert a2.receipts_activated_at == a1.receipts_activated_at

        # Backfill idempotency & collision check
        async with factory.begin() as db:
            added1, col1 = await backfill_receipts_coa_accounts(db, tenant_id=org_id)
            assert added1 == 0 and col1 == []
            adv = await db.scalar(
                select(FinAccount).where(
                    FinAccount.tenant_id == org_id, FinAccount.code == "2410"
                )
            )
            assert adv is not None
            adv.account_subtype = "custom_other"
            await db.flush()
            added2, col2 = await backfill_receipts_coa_accounts(db, tenant_id=org_id)
            assert added2 == 0 and len(col2) == 1
            adv.account_subtype = "customer_advances"
            await db.flush()

        # Draft update, reject, cancel, stale version, CSV formula safety, closed period
        async with factory() as db:
            d = await create_receipt_draft(
                db,
                principal=maker,
                payload=ReceiptCreateRequest(
                    crm_account_id=cust_id,
                    payment_account_id=bank_pa_id,
                    effective_date=today,
                    method="bank_transfer",
                    gross_amount="25.00",
                    canonical_transaction_id="=SUM(1,2)",
                ),
                idempotency_key="draft-csv-c",
            )
            d = await update_receipt_draft(
                db,
                principal=maker,
                receipt_id=d.id,
                payload=ReceiptUpdateRequest(expected_version=d.version, gross_amount="30.00"),
            )
            with pytest.raises(ConflictError):
                await update_receipt_draft(
                    db,
                    principal=maker,
                    receipt_id=d.id,
                    payload=ReceiptUpdateRequest(expected_version=1, gross_amount="35.00"),
                )
            await db.rollback()

        async with factory() as db:
            d_det = await get_receipt_detail(db, principal=maker, receipt_id=d.id)
            d_sub = await submit_receipt(
                db,
                principal=maker,
                receipt_id=d.id,
                payload=ReceiptVersionActionRequest(expected_version=d_det.version),
                idempotency_key="draft-csv-s",
            )
            d_rej = await reject_receipt(
                db,
                principal=checker,
                receipt_id=d.id,
                payload=ReceiptRejectRequest(expected_version=d_sub.version, reason="Need proof"),
                idempotency_key="draft-csv-r",
            )
            assert d_rej.status == PaymentStatus.DRAFT.value

            d_can = await cancel_receipt_draft(
                db,
                principal=maker,
                receipt_id=d.id,
                payload=ReceiptVersionActionRequest(expected_version=d_rej.version),
                idempotency_key="draft-csv-x",
            )
            assert d_can.status == PaymentStatus.CANCELLED.value

            lst = await list_receipts(db, principal=maker, status="cancelled")
            assert lst.total == 1
            csv_txt = await export_receipts_csv(db, principal=maker, status="cancelled")
            assert "'=SUM(1,2)" in csv_txt

        # Hard-closed period blocks posting
        async with factory() as db:
            periods = await list_periods(db, principal=maker)
            cur_p = next(p for p in periods if p.start_date <= today <= p.end_date)
            await hard_close_period(
                db,
                principal=maker,
                period_id=cur_p.id,
                payload=VersionActionRequest(expected_version=cur_p.version),
                idempotency_key="hc-period-1",
            )
            await db.commit()

        async with factory() as db:
            d2 = await create_receipt_draft(
                db,
                principal=maker,
                payload=ReceiptCreateRequest(
                    crm_account_id=cust_id,
                    payment_account_id=bank_pa_id,
                    effective_date=today,
                    method="bank_transfer",
                    gross_amount="10.00",
                    canonical_transaction_id="UTR-CLOSED-10",
                ),
                idempotency_key="closed-c",
            )
            d2 = await submit_receipt(
                db,
                principal=maker,
                receipt_id=d2.id,
                payload=ReceiptVersionActionRequest(expected_version=d2.version),
                idempotency_key="closed-s",
            )
            with pytest.raises(AppError) as cls_err:
                await post_receipt(
                    db,
                    principal=checker,
                    receipt_id=d2.id,
                    payload=ReceiptPostRequest(
                        expected_version=d2.version, confirm_unallocated_advance=True
                    ),
                    idempotency_key="closed-p",
                )
            assert cls_err.value.status_code == 409
    finally:
        engine: AsyncEngine = env["engine"]  # type: ignore[assignment]
        await engine.dispose()
