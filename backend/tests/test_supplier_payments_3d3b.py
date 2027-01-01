"""Phase 3D-3b Supplier Payments comprehensive backend test suite (B1-B10)."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from app.common.models import Base
from app.core.exceptions import AppError, ConflictError
from app.core.idempotency import IdempotencyKey
from app.modules.ap.bills_service import create_bill, get_bill, post_bill, void_bill
from app.modules.ap.models import ApBill, ApBillKind, ApNoteReasonCode, ApNoteType
from app.modules.ap.notes_service import create_ap_note, post_ap_note, void_ap_note
from app.modules.ap.reconciliation_service import (
    get_ap_control_reconciliation,
    get_supplier_outstanding,
)
from app.modules.ap.schemas import (
    ApBillCreate,
    ApBillLineInput,
    ApNoteCreate,
    ApNoteLineInput,
    ApPostRequest,
    ApVoidRequest,
)
from app.modules.audit.models import AuditLog
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.models import CrmAccount
from app.modules.finance.coa_service import initialize_finance, list_accounts
from app.modules.finance.models import FinAccount, FinJournalEntry, FinJournalLine
from app.modules.finance.periods_service import (
    create_fiscal_year,
    hard_close_period,
    list_periods,
    soft_close_period,
)
from app.modules.finance.posting_service import post_journal_entry
from app.modules.finance.reports_service import generate_trial_balance
from app.modules.finance.schemas import (
    FinanceInitializeRequest,
    FiscalYearCreate,
    JournalEntryCreate,
    JournalLineInput,
    JournalPostRequest,
    VersionActionRequest,
)
from app.modules.inventory_gl.posting import assert_no_manual_posting_to_controlled_accounts
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.payments import models as _pay_models  # noqa: F401
from app.modules.payments.accounts_service import (
    activate_receipts,
    activate_supplier_payments,
    create_payment_account,
    get_receipts_settings,
)
from app.modules.payments.models import (
    FinPayment,
    FinPaymentAllocation,
    FinPaymentEvent,
    PaymentStatus,
)
from app.modules.payments.receipts_service import (
    create_receipt_draft,
    post_receipt,
    submit_receipt,
)
from app.modules.payments.reconciliation_service import (
    get_ap_open_items,
    get_supplier_advances_reconciliation,
)
from app.modules.payments.schemas import (
    PaymentAccountCreateRequest,
    ReceiptCreateRequest,
    ReceiptPostRequest,
    ReceiptsActivateRequest,
    ReceiptVersionActionRequest,
    SupplierPaymentAllocateRequest,
    SupplierPaymentAllocationInput,
    SupplierPaymentCreateRequest,
    SupplierPaymentPostRequest,
    SupplierPaymentRejectRequest,
    SupplierPaymentReverseRequest,
    SupplierPaymentsActivateRequest,
    SupplierPaymentUnapplyRequest,
    SupplierPaymentUpdateRequest,
    SupplierPaymentVersionActionRequest,
)
from app.modules.payments.supplier_payments_service import (
    allocate_supplier_payment,
    cancel_supplier_payment,
    create_supplier_payment_draft,
    post_supplier_payment,
    reject_supplier_payment,
    reverse_supplier_payment,
    submit_supplier_payment,
    unapply_supplier_payment_allocation,
    update_supplier_payment_draft,
)
from app.modules.procurement.models import ProcSupplier
from app.modules.rbac.catalog import ALL_PERMISSIONS
from app.modules.users.models import OrganizationMembership, User
from pydantic import ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


async def _make_env(
    *, activate_sup: bool = True, activate_rcpt: bool = False, allow_self_post: bool = False
) -> dict[str, object]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)
    today = datetime.now(UTC).date()
    fy_start_year = today.year - 1

    async with factory.begin() as db:
        u1 = User(id=uuid.uuid4(), email="maker@sp.com", password_hash="$x")
        u2 = User(id=uuid.uuid4(), email="checker@sp.com", password_hash="$x")
        org = Organization(id=uuid.uuid4(), name="SP Org", slug=f"sp-{uuid.uuid4().hex[:6]}")
        db.add_all([u1, u2, org])
        await db.flush()
        db.add(
            OrganizationSetting(
                tenant_id=org.id,
                default_currency="INR",
                timezone="UTC",
                allow_self_posting_journal=True,
                allow_self_issue_invoice=True,
                ap_allow_self_issue_bill=True,
                gst_registered=False,
            )
        )
        m1 = OrganizationMembership(tenant_id=org.id, user_id=u1.id, status="active")
        m2 = OrganizationMembership(tenant_id=org.id, user_id=u2.id, status="active")
        sup = ProcSupplier(
            tenant_id=org.id,
            code="SUP-01",
            name="Alpha Vendor",
            currency="INR",
            is_active=True,
        )
        cust = CrmAccount(tenant_id=org.id, name="Beta Buyer", status="active")
        db.add_all([m1, m2, sup, cust])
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
        no_ov_checker = TenantPrincipalContext(
            user_id=u2.id,
            email=u2.email,
            session_id=uuid.uuid4(),
            active_organization_id=org.id,
            membership_id=m2.id,
            permissions=frozenset(p for p in all_perms if p != "finance:periods:post_closed"),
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
        await create_fiscal_year(
            db,
            principal=maker,
            payload=FiscalYearCreate(start_year=today.year),
            idempotency_key=f"fy-{uuid.uuid4().hex}",
        )
        await db.commit()

    async with factory() as db:
        accts = (await list_accounts(db, principal=maker, limit=200)).items
        id_by_code = {a.code: a.id for a in accts}
        bank_pa = await create_payment_account(
            db,
            principal=maker,
            payload=PaymentAccountCreateRequest(
                gl_account_id=id_by_code["1120"],
                account_kind="bank",
                code="BANK-SP",
                name="Bank SP",
                method_allowlist=["bank_transfer", "upi", "card", "cheque"],
                effective_from=date(fy_start_year, 1, 1),
            ),
            idempotency_key=f"pa-b-{uuid.uuid4().hex}",
        )
        cash_pa = await create_payment_account(
            db,
            principal=maker,
            payload=PaymentAccountCreateRequest(
                gl_account_id=id_by_code["1110"],
                account_kind="cash",
                code="CASH-SP",
                name="Cash SP",
                method_allowlist=["cash"],
                effective_from=date(fy_start_year, 1, 1),
            ),
            idempotency_key=f"pa-c-{uuid.uuid4().hex}",
        )

    if activate_sup:
        async with factory() as db:
            await activate_supplier_payments(
                db,
                principal=maker,
                payload=SupplierPaymentsActivateRequest(allow_self_post=allow_self_post),
                idempotency_key=f"act-sp-{uuid.uuid4().hex}",
            )
    if activate_rcpt:
        async with factory() as db:
            await activate_receipts(
                db,
                principal=maker,
                payload=ReceiptsActivateRequest(allow_self_post=True),
                idempotency_key=f"act-rc-{uuid.uuid4().hex}",
            )

    return {
        "engine": engine,
        "factory": factory,
        "org_id": org.id,
        "maker": maker,
        "checker": checker,
        "no_ov_checker": no_ov_checker,
        "sup_id": sup.id,
        "cust_id": cust.id,
        "bank_pa_id": bank_pa.id,
        "cash_pa_id": cash_pa.id,
        "id_by_code": id_by_code,
        "today": today,
    }


async def _post_service_bill(
    factory: async_sessionmaker[AsyncSession],
    *,
    maker: TenantPrincipalContext,
    sup_id: uuid.UUID,
    exp_acct_id: uuid.UUID,
    bill_date: date,
    inv_no: str,
    amt: str,
) -> tuple[uuid.UUID, uuid.UUID, int]:
    async with factory() as db:
        b = await create_bill(
            db,
            principal=maker,
            payload=ApBillCreate(
                bill_kind=ApBillKind.STANDALONE,
                standalone_classification="service",
                standalone_justification="Test supplier service bill",
                supplier_id=sup_id,
                supplier_invoice_number=inv_no,
                supplier_invoice_date=bill_date,
                posting_date=bill_date,
                due_date=bill_date + timedelta(days=15),
                lines=[
                    ApBillLineInput(
                        description="Consulting service",
                        debit_account_id=exp_acct_id,
                        quantity=Decimal("1"),
                        unit_price=Decimal(amt),
                    )
                ],
            ),
            idempotency_key=f"bc-{uuid.uuid4().hex}",
        )
        await db.commit()
    async with factory() as db:
        bp = await post_bill(
            db,
            principal=maker,
            bill_id=b.id,
            payload=ApPostRequest(expected_version=b.version),
            idempotency_key=f"bp-{uuid.uuid4().hex}",
        )
        await db.commit()
        return bp.id, bp.lines[0].id, bp.version


@pytest.mark.asyncio
async def test_activation_independence_and_preflight_guards() -> None:
    env = await _make_env(activate_sup=False, activate_rcpt=False)
    engine: AsyncEngine = env["engine"]  # type: ignore[assignment]
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    id_by_code: dict[str, uuid.UUID] = env["id_by_code"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]

    try:
        # 1. Currency-mismatched 1410 rejected
        async with factory.begin() as db:
            adv = await db.get(FinAccount, id_by_code["1410"])
            assert adv is not None
            adv.currency = "USD"
            await db.flush()
        async with factory() as db:
            with pytest.raises(AppError) as err:
                await activate_supplier_payments(
                    db,
                    principal=maker,
                    payload=SupplierPaymentsActivateRequest(default_advance_account_id=adv.id),
                    idempotency_key="act-ccy",
                )
            assert err.value.code == "currency_mismatch_functional_gl"
            await db.rollback()
        async with factory.begin() as db:
            adv = await db.get(FinAccount, id_by_code["1410"])
            assert adv is not None
            adv.currency = "INR"
            await db.flush()

        # 2. Unexplained existing 1410 GL balance rejected
        from app.modules.finance.journals_service import create_journal_entry

        async with factory() as db:
            je_d = await create_journal_entry(
                db,
                principal=maker,
                payload=JournalEntryCreate(
                    posting_date=today,
                    description="Pre-existing 1410 balance",
                    lines=[
                        JournalLineInput(
                            account_id=id_by_code["1410"],
                            debit_amount=Decimal("250.00"),
                            credit_amount=Decimal("0.00"),
                        ),
                        JournalLineInput(
                            account_id=id_by_code["1120"],
                            debit_amount=Decimal("0.00"),
                            credit_amount=Decimal("250.00"),
                        ),
                    ],
                ),
                idempotency_key="pre-1410-create",
            )
            await post_journal_entry(
                db,
                principal=maker,
                entry_id=je_d.id,
                payload=JournalPostRequest(expected_version=je_d.version),
                idempotency_key="pre-1410-post",
            )
            await db.commit()
        async with factory() as db:
            with pytest.raises(AppError) as bal_err:
                await activate_supplier_payments(
                    db,
                    principal=maker,
                    payload=SupplierPaymentsActivateRequest(),
                    idempotency_key="act-bal",
                )
            assert bal_err.value.code == "existing_advance_gl_balance"
            await db.rollback()

        # Zero out 1410 via reversing entry (clean opening state)
        async with factory() as db:
            je_r = await create_journal_entry(
                db,
                principal=maker,
                payload=JournalEntryCreate(
                    posting_date=today,
                    description="Clear 1410",
                    lines=[
                        JournalLineInput(
                            account_id=id_by_code["1120"],
                            debit_amount=Decimal("250.00"),
                            credit_amount=Decimal("0.00"),
                        ),
                        JournalLineInput(
                            account_id=id_by_code["1410"],
                            debit_amount=Decimal("0.00"),
                            credit_amount=Decimal("250.00"),
                        ),
                    ],
                ),
                idempotency_key="clr-1410-create",
            )
            await post_journal_entry(
                db,
                principal=maker,
                entry_id=je_r.id,
                payload=JournalPostRequest(expected_version=je_r.version),
                idempotency_key="clr-1410-post",
            )
            await db.commit()

        # 3. Activation succeeds; receipts_enabled remains independently FALSE!
        async with factory() as db:
            sp_st = await activate_supplier_payments(
                db,
                principal=maker,
                payload=SupplierPaymentsActivateRequest(),
                idempotency_key="act-ok",
            )
            assert sp_st.supplier_payments_enabled is True
            assert sp_st.receipts_enabled is False
            rc_st = await get_receipts_settings(db, principal=maker)
            assert rc_st.receipts_enabled is False
            assert rc_st.supplier_payments_enabled is True

        # 4. Duplicate activation rejected (409)
        async with factory() as db:
            with pytest.raises(ConflictError):
                await activate_supplier_payments(
                    db,
                    principal=maker,
                    payload=SupplierPaymentsActivateRequest(),
                    idempotency_key="act-ok-2",
                )

        # 5. Manual JE targeting 1410 blocked once supplier_payments_enabled=True
        async with factory() as db:
            org_set = await db.scalar(select(OrganizationSetting))
            assert org_set is not None
            with pytest.raises(AppError) as blk:
                await assert_no_manual_posting_to_controlled_accounts(
                    db,
                    tenant_id=org_set.tenant_id,
                    settings_row=org_set,
                    account_ids=[id_by_code["1410"]],
                    source_module="manual",
                )
            assert blk.value.code == "controlled_account_manual_posting_blocked"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_b5_exact_accounting_lifecycle_and_reconciliation() -> None:
    """Prompt B5: pay 10000 -> apply 7000 -> adv 3000 -> unapply -> reapply -> reverse."""
    env = await _make_env(activate_sup=True, activate_rcpt=True, allow_self_post=False)
    engine: AsyncEngine = env["engine"]  # type: ignore[assignment]
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    checker: TenantPrincipalContext = env["checker"]  # type: ignore[assignment]
    sup_id: uuid.UUID = env["sup_id"]  # type: ignore[assignment]
    cust_id: uuid.UUID = env["cust_id"]  # type: ignore[assignment]
    bank_pa_id: uuid.UUID = env["bank_pa_id"]  # type: ignore[assignment]
    id_by_code: dict[str, uuid.UUID] = env["id_by_code"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]
    org_id: uuid.UUID = env["org_id"]  # type: ignore[assignment]

    d0 = today - timedelta(days=3)
    d1 = today - timedelta(days=2)
    d2 = today - timedelta(days=1)
    d3 = today

    try:
        # D0: Post bill for 7000.00
        exp_id = id_by_code["5200"]
        bill_id, _, _ = await _post_service_bill(
            factory,
            maker=maker,
            sup_id=sup_id,
            exp_acct_id=exp_id,
            bill_date=d0,
            inv_no="SUP/2026/001",
            amt="7000.00",
        )

        # Cross-direction bank movement collision: receipt claims UTR-SHARED first
        async with factory() as db:
            rc = await create_receipt_draft(
                db,
                principal=maker,
                payload=ReceiptCreateRequest(
                    crm_account_id=cust_id,
                    payment_account_id=bank_pa_id,
                    effective_date=d0,
                    method="bank_transfer",
                    gross_amount="100.00",
                    canonical_transaction_id="UTR-SHARED",
                ),
                idempotency_key="rc-sh-c",
            )
            rcs = await submit_receipt(
                db,
                principal=maker,
                receipt_id=rc.id,
                payload=ReceiptVersionActionRequest(expected_version=rc.version),
                idempotency_key="rc-sh-s",
            )
            await post_receipt(
                db,
                principal=checker,
                receipt_id=rcs.id,
                payload=ReceiptPostRequest(
                    expected_version=rcs.version, confirm_unallocated_advance=True
                ),
                idempotency_key="rc-sh-p",
            )

        async with factory() as db:
            sp_dup = await create_supplier_payment_draft(
                db,
                principal=maker,
                payload=SupplierPaymentCreateRequest(
                    supplier_id=sup_id,
                    payment_account_id=bank_pa_id,
                    effective_date=d1,
                    method="bank_transfer",
                    gross_amount="100.00",
                    canonical_transaction_id="UTR-SHARED",
                ),
                idempotency_key="sp-dup-c",
            )
            sp_dup_s = await submit_supplier_payment(
                db,
                principal=maker,
                payment_id=sp_dup.id,
                payload=SupplierPaymentVersionActionRequest(expected_version=sp_dup.version),
                idempotency_key="sp-dup-s",
            )
            with pytest.raises(AppError) as dup_err:
                await post_supplier_payment(
                    db,
                    principal=checker,
                    payment_id=sp_dup_s.id,
                    payload=SupplierPaymentPostRequest(
                        expected_version=sp_dup_s.version, confirm_unallocated_advance=True
                    ),
                    idempotency_key="sp-dup-p",
                )
            assert dup_err.value.code == "duplicate_bank_movement"
            await db.rollback()
        async with factory() as db:
            await cancel_supplier_payment(
                db,
                principal=maker,
                payment_id=sp_dup.id,
                payload=SupplierPaymentVersionActionRequest(expected_version=sp_dup_s.version),
                idempotency_key="sp-dup-cancel",
            )

        # Draft edit + reject + cancel + SoD self-post block
        async with factory() as db:
            d_sp = await create_supplier_payment_draft(
                db,
                principal=maker,
                payload=SupplierPaymentCreateRequest(
                    supplier_id=sup_id,
                    payment_account_id=bank_pa_id,
                    effective_date=d1,
                    method="bank_transfer",
                    gross_amount="9500.00",
                    canonical_transaction_id="UTR-B5-10000",
                    initial_allocations=[
                        SupplierPaymentAllocationInput(bill_id=bill_id, amount="7000.00")
                    ],
                ),
                idempotency_key="b5-c",
            )
            u_sp = await update_supplier_payment_draft(
                db,
                principal=maker,
                payment_id=d_sp.id,
                payload=SupplierPaymentUpdateRequest(
                    expected_version=d_sp.version, gross_amount="10000.00"
                ),
            )
            s_sp = await submit_supplier_payment(
                db,
                principal=maker,
                payment_id=u_sp.id,
                payload=SupplierPaymentVersionActionRequest(expected_version=u_sp.version),
                idempotency_key="b5-s1",
            )
            # SoD block for maker
            with pytest.raises(AppError) as sod_err:
                await post_supplier_payment(
                    db,
                    principal=maker,
                    payment_id=s_sp.id,
                    payload=SupplierPaymentPostRequest(
                        expected_version=s_sp.version, confirm_unallocated_advance=True
                    ),
                    idempotency_key="b5-sod",
                )
            assert sod_err.value.status_code == 403
            await db.rollback()
        async with factory() as db:
            rej = await reject_supplier_payment(
                db,
                principal=checker,
                payment_id=s_sp.id,
                payload=SupplierPaymentRejectRequest(
                    expected_version=s_sp.version, reason="Verify UTR"
                ),
                idempotency_key="b5-rej",
            )
            assert rej.status == PaymentStatus.DRAFT.value
            s2 = await submit_supplier_payment(
                db,
                principal=maker,
                payment_id=rej.id,
                payload=SupplierPaymentVersionActionRequest(expected_version=rej.version),
                idempotency_key="b5-s2",
            )
            posted = await post_supplier_payment(
                db,
                principal=checker,
                payment_id=s2.id,
                payload=SupplierPaymentPostRequest(
                    expected_version=s2.version, confirm_unallocated_advance=True
                ),
                idempotency_key="b5-post",
            )
            assert posted.status == PaymentStatus.POSTED.value
            assert posted.allocated_amount == "7000.00"
            assert posted.available_advance == "3000.00"
            assert posted.payment_number is not None and posted.payment_number.startswith("PAY-")
            alloc_id = posted.allocations[0].id

            # Verify exact JE legs for P and A
            p_evt = next(e for e in posted.events if e.event_kind == "post")
            a_evt = next(e for e in posted.events if e.event_kind == "apply")
            p_lines = list(
                (
                    await db.execute(
                        select(FinJournalLine).where(
                            FinJournalLine.journal_entry_id == p_evt.journal_entry_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert any(
                ln.account_id == id_by_code["1410"] and ln.debit_amount == Decimal("10000.00")
                for ln in p_lines
            )
            assert any(
                ln.account_id == id_by_code["1120"] and ln.credit_amount == Decimal("10000.00")
                for ln in p_lines
            )
            a_lines = list(
                (
                    await db.execute(
                        select(FinJournalLine).where(
                            FinJournalLine.journal_entry_id == a_evt.journal_entry_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert any(
                ln.account_id == id_by_code["2100"] and ln.debit_amount == Decimal("7000.00")
                for ln in a_lines
            )
            assert any(
                ln.account_id == id_by_code["1410"] and ln.credit_amount == Decimal("7000.00")
                for ln in a_lines
            )

        # Verify durable replay after idempotency_keys deletion
        async with factory.begin() as db:
            await db.execute(delete(IdempotencyKey).where(IdempotencyKey.tenant_id == org_id))
        async with factory() as db:
            replay = await post_supplier_payment(
                db,
                principal=checker,
                payment_id=s2.id,
                payload=SupplierPaymentPostRequest(
                    expected_version=s2.version, confirm_unallocated_advance=True
                ),
                idempotency_key="b5-post",
            )
            assert replay.payment_number == posted.payment_number

        # Stored ap_bills.amount_paid MUST stay 0.00; API DTO derives 7000.00!
        async with factory() as db:
            raw_bill = await db.get(ApBill, bill_id)
            assert raw_bill is not None and raw_bill.amount_paid == Decimal("0.00")
            dto_bill = await get_bill(db, principal=maker, bill_id=bill_id)
            assert dto_bill.amount_paid == Decimal("7000.00")

        # Partial unapply schema strictly rejected
        with pytest.raises(ValidationError):
            SupplierPaymentUnapplyRequest.model_validate(
                {
                    "expected_version": posted.version,
                    "effective_date": d2.isoformat(),
                    "reason": "partial",
                    "amount": "1000.00",
                }
            )

        # Void bill blocked while payment applied
        async with factory() as db:
            b_cur = await db.get(ApBill, bill_id)
            assert b_cur is not None
            with pytest.raises(AppError) as v_err:
                await void_bill(
                    db,
                    principal=maker,
                    bill_id=bill_id,
                    payload=ApVoidRequest(
                        expected_version=b_cur.version, void_date=d2, reason="Try void"
                    ),
                    idempotency_key="void-blk",
                )
            assert v_err.value.code == "bill_has_payments"
            await db.rollback()

        # D2: Full unapply (adv -> 10000.00, open -> 7000.00)
        async with factory() as db:
            un = await unapply_supplier_payment_allocation(
                db,
                principal=checker,
                payment_id=posted.id,
                allocation_id=alloc_id,
                payload=SupplierPaymentUnapplyRequest(
                    expected_version=posted.version,
                    effective_date=d2,
                    reason="Release to reallocate",
                ),
                idempotency_key="b5-un",
            )
            assert un.available_advance == "10000.00"
            assert un.allocated_amount == "0.00"

        # Duplicate unapply rejected (409)
        async with factory() as db:
            with pytest.raises(AppError) as dup_u:
                await unapply_supplier_payment_allocation(
                    db,
                    principal=checker,
                    payment_id=posted.id,
                    allocation_id=alloc_id,
                    payload=SupplierPaymentUnapplyRequest(
                        expected_version=un.version,
                        effective_date=d2,
                        reason="Duplicate undo",
                    ),
                    idempotency_key="b5-un-dup",
                )
            assert dup_u.value.code == "allocation_already_unapplied"
            await db.rollback()

        # D2: Reapply 7000.00, then D3: Reverse payment (unwind + gross R)
        async with factory() as db:
            re_a = await allocate_supplier_payment(
                db,
                principal=checker,
                payment_id=posted.id,
                payload=SupplierPaymentAllocateRequest(
                    expected_version=un.version,
                    effective_date=d2,
                    allocations=[SupplierPaymentAllocationInput(bill_id=bill_id, amount="7000.00")],
                ),
                idempotency_key="b5-rea",
            )
            assert re_a.allocated_amount == "7000.00"
            assert re_a.available_advance == "3000.00"

        async with factory() as db:
            rev = await reverse_supplier_payment(
                db,
                principal=checker,
                payment_id=posted.id,
                payload=SupplierPaymentReverseRequest(
                    expected_version=re_a.version,
                    effective_date=d3,
                    reason="Bank returned wire",
                ),
                idempotency_key="b5-rev",
            )
            assert rev.status == PaymentStatus.REVERSED.value
            assert rev.available_advance == "0.00"
            assert rev.allocated_amount == "0.00"

        # Historical reconciliations across D1, D2, D3 in a fresh session = 0.00 variance!
        async with factory() as fresh:
            ap_d1 = await get_ap_control_reconciliation(fresh, principal=maker, as_of_date=d1)
            sa_d1 = await get_supplier_advances_reconciliation(
                fresh, principal=maker, as_of_date=d1
            )
            ap_d3 = await get_ap_control_reconciliation(fresh, principal=maker, as_of_date=d3)
            sa_d3 = await get_supplier_advances_reconciliation(
                fresh, principal=maker, as_of_date=d3
            )
            so_d3 = await get_supplier_outstanding(
                fresh, principal=maker, supplier_id=sup_id, as_of_date=d3
            )
            oi_d3 = await get_ap_open_items(fresh, principal=maker, as_of_date=d3)
            tb = await generate_trial_balance(fresh, principal=maker, to_date=d3)
            assert ap_d1.variance == Decimal("0.00") and ap_d1.is_reconciled is True
            assert sa_d1.variance == "0.00" and sa_d1.subledger_advance_balance == "3000.00"
            assert ap_d3.variance == Decimal("0.00")
            assert ap_d3.subledger_balance == Decimal("7000.00")
            assert sa_d3.variance == "0.00" and sa_d3.subledger_advance_balance == "0.00"
            assert so_d3.outstanding_balance == Decimal("7000.00")
            assert oi_d3.total == 1 and oi_d3.items[0].outstanding_amount == "7000.00"
            assert tb.is_balanced is True

            # Verify audit logs persisted
            aud = await fresh.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(
                    AuditLog.tenant_id == org_id,
                    AuditLog.action.like("finance.supplier_payment.%"),
                )
            )
            assert int(aud or 0) >= 5
            _ = (FinPayment, FinPaymentEvent, FinPaymentAllocation, FinJournalEntry)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_ap_note_settlement_guards_and_period_controls() -> None:
    env = await _make_env(activate_sup=True, allow_self_post=False)
    engine: AsyncEngine = env["engine"]  # type: ignore[assignment]
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    checker: TenantPrincipalContext = env["checker"]  # type: ignore[assignment]
    no_ov: TenantPrincipalContext = env["no_ov_checker"]  # type: ignore[assignment]
    sup_id: uuid.UUID = env["sup_id"]  # type: ignore[assignment]
    bank_pa_id: uuid.UUID = env["bank_pa_id"]  # type: ignore[assignment]
    id_by_code: dict[str, uuid.UUID] = env["id_by_code"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]

    try:
        exp_id = id_by_code["5200"]
        bill_id, orig_line_id, _ = await _post_service_bill(
            factory,
            maker=maker,
            sup_id=sup_id,
            exp_acct_id=exp_id,
            bill_date=today,
            inv_no="SUP/NOTE/001",
            amt="1000.00",
        )
        # Post Credit Note (+200 -> payable 1200)
        async with factory() as db:
            cn = await create_ap_note(
                db,
                principal=maker,
                payload=ApNoteCreate(
                    note_type=ApNoteType.CREDIT_NOTE,
                    original_bill_id=bill_id,
                    supplier_note_number="CN-1",
                    supplier_note_date=today,
                    posting_date=today,
                    reason_code=ApNoteReasonCode.PRICE_CORRECTION,
                    lines=[
                        ApNoteLineInput(
                            original_bill_line_id=orig_line_id,
                            offset_account_id=exp_id,
                            description="Extra charge",
                            quantity=Decimal("1"),
                            unit_price=Decimal("200.00"),
                        )
                    ],
                ),
                idempotency_key="cn-c",
            )
            await db.commit()
        async with factory() as db:
            cnp = await post_ap_note(
                db,
                principal=checker,
                note_id=cn.id,
                payload=ApPostRequest(expected_version=cn.version),
                idempotency_key="cn-p",
            )
            await db.commit()

        # Pay 1100.00 against 1200.00 total payable (remaining = 100.00)
        async with factory() as db:
            sp = await create_supplier_payment_draft(
                db,
                principal=maker,
                payload=SupplierPaymentCreateRequest(
                    supplier_id=sup_id,
                    payment_account_id=bank_pa_id,
                    effective_date=today,
                    method="bank_transfer",
                    gross_amount="1100.00",
                    canonical_transaction_id="UTR-NOTE-1100",
                    initial_allocations=[
                        SupplierPaymentAllocationInput(bill_id=bill_id, amount="1100.00")
                    ],
                ),
                idempotency_key="np-c",
            )
            sps = await submit_supplier_payment(
                db,
                principal=maker,
                payment_id=sp.id,
                payload=SupplierPaymentVersionActionRequest(expected_version=sp.version),
                idempotency_key="np-s",
            )
            await post_supplier_payment(
                db,
                principal=checker,
                payment_id=sps.id,
                payload=SupplierPaymentPostRequest(expected_version=sps.version),
                idempotency_key="np-p",
            )

        # Voiding Credit Note (+200) MUST fail because paid 1100 > bill 1000!
        async with factory() as db:
            with pytest.raises(AppError) as vc_err:
                await void_ap_note(
                    db,
                    principal=checker,
                    note_id=cnp.id,
                    payload=ApVoidRequest(
                        expected_version=cnp.version, void_date=today, reason="Try void CN"
                    ),
                    idempotency_key="cn-v-blk",
                )
            assert vc_err.value.code == "note_void_exceeds_unpaid_balance"
            await db.rollback()

        # Posting Debit Note (-150) MUST fail because remaining open is only 100!
        async with factory() as db:
            dn = await create_ap_note(
                db,
                principal=maker,
                payload=ApNoteCreate(
                    note_type=ApNoteType.DEBIT_NOTE,
                    original_bill_id=bill_id,
                    supplier_note_number="DN-1",
                    supplier_note_date=today,
                    posting_date=today,
                    reason_code=ApNoteReasonCode.PRICE_CORRECTION,
                    lines=[
                        ApNoteLineInput(
                            original_bill_line_id=orig_line_id,
                            offset_account_id=exp_id,
                            description="Price cut",
                            quantity=Decimal("1"),
                            unit_price=Decimal("150.00"),
                        )
                    ],
                ),
                idempotency_key="dn-c",
            )
            await db.commit()
        async with factory() as db:
            with pytest.raises(AppError) as dn_err:
                await post_ap_note(
                    db,
                    principal=checker,
                    note_id=dn.id,
                    payload=ApPostRequest(expected_version=dn.version),
                    idempotency_key="dn-p-blk",
                )
            assert dn_err.value.code == "debit_note_exceeds_unpaid_balance"
            await db.rollback()

        # Unauthorized soft-period override MUST fail closed; hard-closed blocks even with perm
        async with factory() as db:
            periods = await list_periods(db, principal=maker)
            cur = next(p for p in periods if p.start_date <= today <= p.end_date)
            await soft_close_period(
                db,
                principal=maker,
                period_id=cur.id,
                payload=VersionActionRequest(expected_version=cur.version),
                idempotency_key="sp-sc",
            )
            await db.commit()
        async with factory() as db:
            sd = await create_supplier_payment_draft(
                db,
                principal=maker,
                payload=SupplierPaymentCreateRequest(
                    supplier_id=sup_id,
                    payment_account_id=bank_pa_id,
                    effective_date=today,
                    method="bank_transfer",
                    gross_amount="25.00",
                    canonical_transaction_id="UTR-SC-25",
                ),
                idempotency_key="sp-sc-c",
            )
            ss = await submit_supplier_payment(
                db,
                principal=maker,
                payment_id=sd.id,
                payload=SupplierPaymentVersionActionRequest(expected_version=sd.version),
                idempotency_key="sp-sc-s",
            )
            with pytest.raises(AppError) as sc_err:
                await post_supplier_payment(
                    db,
                    principal=no_ov,
                    payment_id=ss.id,
                    payload=SupplierPaymentPostRequest(
                        expected_version=ss.version,
                        confirm_unallocated_advance=True,
                        closed_period_override_reason="No permission override",
                    ),
                    idempotency_key="sp-sc-no",
                )
            assert sc_err.value.code == "period_closed"
            await db.rollback()
        # Authorized checker WITH finance:periods:post_closed + reason CAN post into soft-closed
        async with factory() as db:
            sc_ok = await post_supplier_payment(
                db,
                principal=checker,
                payment_id=ss.id,
                payload=SupplierPaymentPostRequest(
                    expected_version=ss.version,
                    confirm_unallocated_advance=True,
                    closed_period_override_reason="Audited month-end wire posting",
                ),
                idempotency_key="sp-sc-ok",
            )
            assert sc_ok.status == PaymentStatus.POSTED.value
        async with factory() as db:
            sd2 = await create_supplier_payment_draft(
                db,
                principal=maker,
                payload=SupplierPaymentCreateRequest(
                    supplier_id=sup_id,
                    payment_account_id=bank_pa_id,
                    effective_date=today,
                    method="bank_transfer",
                    gross_amount="15.00",
                    canonical_transaction_id="UTR-HC-15",
                ),
                idempotency_key="sp-hc-c",
            )
            ss2 = await submit_supplier_payment(
                db,
                principal=maker,
                payment_id=sd2.id,
                payload=SupplierPaymentVersionActionRequest(expected_version=sd2.version),
                idempotency_key="sp-hc-s",
            )
        async with factory() as db:
            periods = await list_periods(db, principal=maker)
            cur = next(p for p in periods if p.start_date <= today <= p.end_date)
            await hard_close_period(
                db,
                principal=maker,
                period_id=cur.id,
                payload=VersionActionRequest(expected_version=cur.version),
                idempotency_key="sp-hc",
            )
            await db.commit()
        async with factory() as db:
            with pytest.raises(AppError) as hc_err:
                await post_supplier_payment(
                    db,
                    principal=checker,
                    payment_id=ss2.id,
                    payload=SupplierPaymentPostRequest(
                        expected_version=ss2.version,
                        confirm_unallocated_advance=True,
                        closed_period_override_reason="Even with perm",
                    ),
                    idempotency_key="sp-hc-blk",
                )
            assert hc_err.value.code == "period_closed"
            await db.rollback()
    finally:
        await engine.dispose()
