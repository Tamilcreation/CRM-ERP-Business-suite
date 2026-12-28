"""Phase 3D-3a backend closure tests (A3 durability, A4 period/SoD, A5 activation, A6 recon)."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from app.common.models import Base
from app.core.exceptions import AppError, ConflictError
from app.core.idempotency import IdempotencyKey
from app.modules.ar.invoices_service import create_invoice, issue_invoice
from app.modules.ar.models import NoteReasonCode, NoteType
from app.modules.ar.notes_service import create_note, issue_note
from app.modules.ar.reconciliation_service import get_ar_control_reconciliation
from app.modules.ar.schemas import (
    ArInvoiceCreate,
    ArInvoiceLineInput,
    ArIssueRequest,
    ArNoteCreate,
    ArNoteLineInput,
)
from app.modules.audit.models import AuditLog
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.models import CrmAccount
from app.modules.finance.coa_service import initialize_finance, list_accounts
from app.modules.finance.models import FinAccount, FinJournalEntry
from app.modules.finance.periods_service import hard_close_period, list_periods, soft_close_period
from app.modules.finance.schemas import FinanceInitializeRequest, VersionActionRequest
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.payments import models as _pay_models  # noqa: F401
from app.modules.payments.accounts_service import (
    activate_receipts,
    create_payment_account,
    get_receipts_settings,
    update_payment_account,
)
from app.modules.payments.models import FinPayment, FinPaymentEvent, PaymentStatus
from app.modules.payments.receipts_service import (
    allocate_receipt,
    create_receipt_draft,
    post_receipt,
    reverse_receipt,
    submit_receipt,
    unapply_receipt_allocation,
)
from app.modules.payments.reconciliation_service import (
    get_ar_open_items,
    get_customer_advances_reconciliation,
    get_customer_outstanding,
)
from app.modules.payments.schemas import (
    PaymentAccountCreateRequest,
    PaymentAccountUpdateRequest,
    ReceiptAllocateRequest,
    ReceiptAllocationInput,
    ReceiptCreateRequest,
    ReceiptPostRequest,
    ReceiptReverseRequest,
    ReceiptsActivateRequest,
    ReceiptUnapplyRequest,
    ReceiptVersionActionRequest,
)
from app.modules.rbac.catalog import ALL_PERMISSIONS
from app.modules.users.models import OrganizationMembership, User
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


async def _make_closure_env(
    *, activate: bool = True, allow_self_post: bool = False
) -> dict[str, object]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)
    today = datetime.now(UTC).date()
    fy_start_year = today.year

    async with factory.begin() as db:
        u1 = User(id=uuid.uuid4(), email="m@cl.local", password_hash="$x")
        u2 = User(id=uuid.uuid4(), email="c@cl.local", password_hash="$x")
        org = Organization(id=uuid.uuid4(), name="Closure Org", slug=f"cl-{uuid.uuid4().hex[:6]}")
        db.add_all([u1, u2, org])
        await db.flush()
        db.add(
            OrganizationSetting(
                tenant_id=org.id,
                default_currency="INR",
                timezone="UTC",
                allow_self_posting_journal=True,
                allow_self_issue_invoice=True,
                gst_registered=False,
            )
        )
        m1 = OrganizationMembership(tenant_id=org.id, user_id=u1.id, status="active")
        m2 = OrganizationMembership(tenant_id=org.id, user_id=u2.id, status="active")
        cust = CrmAccount(tenant_id=org.id, name="Closure Buyer", status="active")
        db.add_all([m1, m2, cust])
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
        no_override_checker = TenantPrincipalContext(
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
                code="BANK-CL",
                name="Bank Closure",
                method_allowlist=["bank_transfer", "upi", "card", "cheque"],
                effective_from=date(fy_start_year, 1, 1),
            ),
            idempotency_key=f"pa-{uuid.uuid4().hex}",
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
        "no_override_checker": no_override_checker,
        "bank_pa_id": bank_pa.id,
        "id_by_code": id_by_code,
        "today": today,
    }


@pytest.mark.asyncio
async def test_a3_durable_command_replay_after_idempotency_ttl_cleanup() -> None:
    """After idempotency_keys cleanup, same key replays durably & changed payload gives 422."""
    env = await _make_closure_env()
    engine: AsyncEngine = env["engine"]  # type: ignore[assignment]
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    checker: TenantPrincipalContext = env["checker"]  # type: ignore[assignment]
    cust_id: uuid.UUID = env["cust_id"]  # type: ignore[assignment]
    bank_pa_id: uuid.UUID = env["bank_pa_id"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]

    try:
        async with factory() as db:
            d = await create_receipt_draft(
                db,
                principal=maker,
                payload=ReceiptCreateRequest(
                    crm_account_id=cust_id,
                    payment_account_id=bank_pa_id,
                    effective_date=today,
                    method="bank_transfer",
                    gross_amount="120.00",
                    canonical_transaction_id="UTR-A3-120",
                ),
                idempotency_key="a3-create-key",
            )
            s = await submit_receipt(
                db,
                principal=maker,
                receipt_id=d.id,
                payload=ReceiptVersionActionRequest(expected_version=d.version),
                idempotency_key="a3-submit-key",
            )
            p = await post_receipt(
                db,
                principal=checker,
                receipt_id=s.id,
                payload=ReceiptPostRequest(
                    expected_version=s.version, confirm_unallocated_advance=True
                ),
                idempotency_key="a3-post-key",
            )

        # Simulate hourly idempotency_keys TTL cleanup
        async with factory.begin() as db:
            await db.execute(delete(IdempotencyKey))

        # 1. Exact same-key retry replays durably (does NOT throw IntegrityError 500!)
        async with factory() as db:
            replayed = await post_receipt(
                db,
                principal=checker,
                receipt_id=s.id,
                payload=ReceiptPostRequest(
                    expected_version=s.version, confirm_unallocated_advance=True
                ),
                idempotency_key="a3-post-key",
            )
            assert replayed.id == p.id
            assert replayed.payment_number == p.payment_number
            assert len(replayed.events) == 1

        # 2. Same key with changed payload fails closed with 422 idempotency_payload_mismatch
        async with factory() as db:
            with pytest.raises(AppError) as mismatch:
                await post_receipt(
                    db,
                    principal=checker,
                    receipt_id=s.id,
                    payload=ReceiptPostRequest(
                        expected_version=s.version,
                        confirm_unallocated_advance=False,
                    ),
                    idempotency_key="a3-post-key",
                )
            assert mismatch.value.status_code == 422
            assert mismatch.value.code == "idempotency_payload_mismatch"
            await db.rollback()

        # 3. Durable counts: exactly 1 payment event and 1 journal entry
        async with factory() as db:
            ev_cnt = int(
                (
                    await db.scalar(
                        select(func.count())
                        .select_from(FinPaymentEvent)
                        .where(FinPaymentEvent.payment_id == p.id)
                    )
                )
                or 0
            )
            assert ev_cnt == 1
            je_cnt = int(
                (
                    await db.scalar(
                        select(func.count())
                        .select_from(FinJournalEntry)
                        .where(FinJournalEntry.source_module == "payments")
                    )
                )
                or 0
            )
            assert je_cnt == 1
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_a4_period_override_requires_permission_and_audits_reason() -> None:
    """Override reason alone cannot bypass soft-closed period; authorized override is audited."""
    env = await _make_closure_env()
    engine: AsyncEngine = env["engine"]  # type: ignore[assignment]
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    checker: TenantPrincipalContext = env["checker"]  # type: ignore[assignment]
    no_ov: TenantPrincipalContext = env["no_override_checker"]  # type: ignore[assignment]
    cust_id: uuid.UUID = env["cust_id"]  # type: ignore[assignment]
    bank_pa_id: uuid.UUID = env["bank_pa_id"]  # type: ignore[assignment]
    org_id: uuid.UUID = env["org_id"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]

    try:
        async with factory() as db:
            periods = await list_periods(db, principal=maker)
            cur_p = next(p for p in periods if p.start_date <= today <= p.end_date)
            await soft_close_period(
                db,
                principal=maker,
                period_id=cur_p.id,
                payload=VersionActionRequest(expected_version=cur_p.version),
                idempotency_key="a4-sc",
            )
            await db.commit()

        async with factory() as db:
            d = await create_receipt_draft(
                db,
                principal=maker,
                payload=ReceiptCreateRequest(
                    crm_account_id=cust_id,
                    payment_account_id=bank_pa_id,
                    effective_date=today,
                    method="bank_transfer",
                    gross_amount="80.00",
                    canonical_transaction_id="UTR-A4-80",
                ),
                idempotency_key="a4-c",
            )
            s = await submit_receipt(
                db,
                principal=maker,
                receipt_id=d.id,
                payload=ReceiptVersionActionRequest(expected_version=d.version),
                idempotency_key="a4-s",
            )
            # 1. Reason WITHOUT finance:periods:post_closed MUST fail closed (409 period_closed)
            with pytest.raises(AppError) as no_perm_err:
                await post_receipt(
                    db,
                    principal=no_ov,
                    receipt_id=s.id,
                    payload=ReceiptPostRequest(
                        expected_version=s.version,
                        confirm_unallocated_advance=True,
                        closed_period_override_reason="CFO approved urgently",
                    ),
                    idempotency_key="a4-p-noperm",
                )
            assert no_perm_err.value.code == "period_closed"
            await db.rollback()

        async with factory() as db:
            # 2. Authorized override succeeds AND persists reason in audit metadata
            posted = await post_receipt(
                db,
                principal=checker,
                receipt_id=s.id,
                payload=ReceiptPostRequest(
                    expected_version=s.version,
                    confirm_unallocated_advance=True,
                    closed_period_override_reason="Month-end bank feed adjustment",
                ),
                idempotency_key="a4-p-ok",
            )
            audit_row = await db.scalar(
                select(AuditLog).where(
                    AuditLog.tenant_id == org_id,
                    AuditLog.action == "finance.receipt.posted",
                    AuditLog.resource_id == str(posted.id),
                )
            )
            assert audit_row is not None
            assert (
                audit_row.metadata_json.get("closed_period_override_reason")
                == "Month-end bank feed adjustment"
            )

        # 3. Hard-closed period blocks EVEN WITH finance:periods:post_closed + override reason
        async with factory() as db:
            periods = await list_periods(db, principal=maker)
            cur_p = next(p for p in periods if p.start_date <= today <= p.end_date)
            await hard_close_period(
                db,
                principal=maker,
                period_id=cur_p.id,
                payload=VersionActionRequest(expected_version=cur_p.version),
                idempotency_key="a4-hc",
            )
            await db.commit()

        async with factory() as db:
            with pytest.raises(AppError) as hc_err:
                await reverse_receipt(
                    db,
                    principal=checker,
                    receipt_id=posted.id,
                    payload=ReceiptReverseRequest(
                        expected_version=posted.version,
                        effective_date=today,
                        reason="Attempt hard-closed reversal",
                        closed_period_override_reason="Override attempt",
                    ),
                    idempotency_key="a4-hc-rev",
                )
            assert hc_err.value.code == "period_closed"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_a5_activation_rejects_currency_mismatch_contra_and_reactivation() -> None:
    """Activation rejects mismatched-currency/contra advance accounts and repeated activation."""
    env = await _make_closure_env(activate=False)
    engine: AsyncEngine = env["engine"]  # type: ignore[assignment]
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    org_id: uuid.UUID = env["org_id"]  # type: ignore[assignment]
    bank_pa_id: uuid.UUID = env["bank_pa_id"]  # type: ignore[assignment]
    id_by_code: dict[str, uuid.UUID] = env["id_by_code"]  # type: ignore[assignment]

    try:
        # 1. Currency-mismatched advance account rejected
        async with factory.begin() as db:
            adv = (
                await db.execute(
                    select(FinAccount).where(FinAccount.id == id_by_code["2410"])
                )
            ).scalar_one()
            adv.currency = "USD"
            await db.flush()

        async with factory() as db:
            with pytest.raises(AppError) as ccy_err:
                await activate_receipts(
                    db,
                    principal=maker,
                    payload=ReceiptsActivateRequest(default_advance_account_id=adv.id),
                    idempotency_key="a5-ccy",
                )
            assert ccy_err.value.code == "currency_mismatch_functional_gl"
            await db.rollback()

        async with factory.begin() as db:
            adv = (
                await db.execute(
                    select(FinAccount).where(FinAccount.id == id_by_code["2410"])
                )
            ).scalar_one()
            adv.currency = "INR"
            adv.is_contra = True
            adv.normal_balance = "debit"
            await db.flush()

        # 2. Contra advance account rejected
        async with factory() as db:
            with pytest.raises(AppError) as contra_err:
                await activate_receipts(
                    db,
                    principal=maker,
                    payload=ReceiptsActivateRequest(default_advance_account_id=adv.id),
                    idempotency_key="a5-contra",
                )
            assert contra_err.value.code == "invalid_account_mapping"
            await db.rollback()

        async with factory.begin() as db:
            adv = (
                await db.execute(
                    select(FinAccount).where(FinAccount.id == id_by_code["2410"])
                )
            ).scalar_one()
            adv.is_contra = False
            adv.normal_balance = "credit"
            await db.flush()

        # 3. Inactive payment account blocks activation (no active INR payment account)
        async with factory() as db:
            await update_payment_account(
                db,
                principal=maker,
                account_id=bank_pa_id,
                payload=PaymentAccountUpdateRequest(expected_version=1, is_active=False),
            )
        async with factory() as db:
            with pytest.raises(AppError) as no_pa_err:
                await activate_receipts(
                    db,
                    principal=maker,
                    payload=ReceiptsActivateRequest(),
                    idempotency_key="a5-nopa",
                )
            assert no_pa_err.value.code == "payment_account_required"
            await db.rollback()

        # Reactivating payment account when underlying GL account is inactive MUST fail!
        async with factory.begin() as db:
            bank_gl = (
                await db.execute(
                    select(FinAccount).where(FinAccount.id == id_by_code["1120"])
                )
            ).scalar_one()
            bank_gl.is_active = False
            await db.flush()
        async with factory() as db:
            with pytest.raises(AppError) as inact_gl_err:
                await update_payment_account(
                    db,
                    principal=maker,
                    account_id=bank_pa_id,
                    payload=PaymentAccountUpdateRequest(expected_version=2, is_active=True),
                )
            assert inact_gl_err.value.code == "invalid_account_mapping"
            await db.rollback()

        async with factory.begin() as db:
            bank_gl = (
                await db.execute(
                    select(FinAccount).where(FinAccount.id == id_by_code["1120"])
                )
            ).scalar_one()
            bank_gl.is_active = True
            await db.flush()
        async with factory() as db:
            await update_payment_account(
                db,
                principal=maker,
                account_id=bank_pa_id,
                payload=PaymentAccountUpdateRequest(expected_version=2, is_active=True),
            )

        # 4. Activation succeeds once; repeated activation with NEW key returns 409
        async with factory() as db:
            res = await activate_receipts(
                db,
                principal=maker,
                payload=ReceiptsActivateRequest(),
                idempotency_key="a5-ok",
            )
            assert res.receipts_enabled is True
        async with factory() as db:
            with pytest.raises(ConflictError):
                await activate_receipts(
                    db,
                    principal=maker,
                    payload=ReceiptsActivateRequest(),
                    idempotency_key="a5-ok-second-key",
                )
        async with factory() as db:
            st = await get_receipts_settings(db, principal=maker)
            assert st.receipts_enabled is True
            assert st.supplier_payments_enabled is False
            _ = org_id
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_a6_historical_multi_date_ar_and_advances_tie_out_new_session() -> None:
    """Invoice, receipt, partial alloc, credit/debit note, unapply, reversal across dates = 0.00."""
    env = await _make_closure_env()
    engine: AsyncEngine = env["engine"]  # type: ignore[assignment]
    factory: async_sessionmaker[AsyncSession] = env["factory"]  # type: ignore[assignment]
    maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
    checker: TenantPrincipalContext = env["checker"]  # type: ignore[assignment]
    cust_id: uuid.UUID = env["cust_id"]  # type: ignore[assignment]
    bank_pa_id: uuid.UUID = env["bank_pa_id"]  # type: ignore[assignment]
    today: date = env["today"]  # type: ignore[assignment]

    d0 = today - timedelta(days=4)
    d1 = today - timedelta(days=3)
    d2 = today - timedelta(days=2)
    d3 = today - timedelta(days=1)
    d4 = today
    if d0.year != today.year:
        d0 = d1 = d2 = d3 = d4 = today

    try:
        # D0: Issue invoice for 1000.00
        async with factory() as db:
            inv = await create_invoice(
                db,
                principal=maker,
                payload=ArInvoiceCreate(
                    crm_account_id=cust_id,
                    invoice_date=d0,
                    due_date=d0 + timedelta(days=30),
                    lines=[
                        ArInvoiceLineInput(
                            description="Platform setup",
                            product_type="service",
                            quantity=Decimal("1"),
                            unit_price=Decimal("1000.00"),
                        )
                    ],
                ),
                idempotency_key="a6-inv-c",
            )
            await db.commit()
        async with factory() as db:
            issued = await issue_invoice(
                db,
                principal=maker,
                invoice_id=inv.id,
                payload=ArIssueRequest(expected_version=inv.version),
                idempotency_key="a6-inv-i",
            )
            orig_line_id = issued.lines[0].id
            await db.commit()

        # D1: Receive 700.00, apply 400.00 (advance = 300.00, AR open = 600.00)
        async with factory() as db:
            r = await create_receipt_draft(
                db,
                principal=maker,
                payload=ReceiptCreateRequest(
                    crm_account_id=cust_id,
                    payment_account_id=bank_pa_id,
                    effective_date=d1,
                    method="bank_transfer",
                    gross_amount="700.00",
                    canonical_transaction_id="UTR-A6-700",
                    initial_allocations=[
                        ReceiptAllocationInput(invoice_id=issued.id, amount="400.00")
                    ],
                ),
                idempotency_key="a6-r-c",
            )
            r = await submit_receipt(
                db,
                principal=maker,
                receipt_id=r.id,
                payload=ReceiptVersionActionRequest(expected_version=r.version),
                idempotency_key="a6-r-s",
            )
            r = await post_receipt(
                db,
                principal=checker,
                receipt_id=r.id,
                payload=ReceiptPostRequest(
                    expected_version=r.version, confirm_unallocated_advance=True
                ),
                idempotency_key="a6-r-p",
            )

        # D2: Issue credit note 100.00 & debit note 50.00; allocate 200.00 more
        async with factory() as db:
            cn = await create_note(
                db,
                principal=maker,
                payload=ArNoteCreate(
                    note_type=NoteType.CREDIT_NOTE,
                    original_invoice_id=issued.id,
                    note_date=d2,
                    reason_code=NoteReasonCode.PRICE_CORRECTION,
                    reason_text="Rebate",
                    lines=[
                        ArNoteLineInput(
                            original_invoice_line_id=orig_line_id,
                            quantity=Decimal("1"),
                            unit_price=Decimal("100.00"),
                        )
                    ],
                ),
                idempotency_key="a6-cn-c",
            )
            await db.commit()
        async with factory() as db:
            await issue_note(
                db,
                principal=maker,
                note_id=cn.id,
                payload=ArIssueRequest(expected_version=cn.version),
                idempotency_key="a6-cn-i",
            )
            await db.commit()
        async with factory() as db:
            dn = await create_note(
                db,
                principal=maker,
                payload=ArNoteCreate(
                    note_type=NoteType.DEBIT_NOTE,
                    original_invoice_id=issued.id,
                    note_date=d2,
                    reason_code=NoteReasonCode.ADDITIONAL_CHARGE,
                    reason_text="Rush fee",
                    lines=[
                        ArNoteLineInput(
                            original_invoice_line_id=orig_line_id,
                            quantity=Decimal("1"),
                            unit_price=Decimal("50.00"),
                        )
                    ],
                ),
                idempotency_key="a6-dn-c",
            )
            await db.commit()
        async with factory() as db:
            await issue_note(
                db,
                principal=maker,
                note_id=dn.id,
                payload=ArIssueRequest(expected_version=dn.version),
                idempotency_key="a6-dn-i",
            )
            await db.commit()
        async with factory() as db:
            r = await allocate_receipt(
                db,
                principal=checker,
                receipt_id=r.id,
                payload=ReceiptAllocateRequest(
                    expected_version=r.version,
                    effective_date=d2,
                    allocations=[ReceiptAllocationInput(invoice_id=issued.id, amount="200.00")],
                ),
                idempotency_key="a6-r-a2",
            )
            a2 = next(
                x for x in r.allocations if x.allocation_kind == "apply" and x.amount == "200.00"
            )

        # D3: Unapply A2 (200.00) -> AR open 550.00, Advance 300.00
        async with factory() as db:
            r = await unapply_receipt_allocation(
                db,
                principal=checker,
                receipt_id=r.id,
                allocation_id=a2.id,
                payload=ReceiptUnapplyRequest(
                    expected_version=r.version, effective_date=d3, reason="Customer split change"
                ),
                idempotency_key="a6-r-u2",
            )

        # D4: Reverse receipt -> AR open 950.00, Advance 0.00
        async with factory() as db:
            await reverse_receipt(
                db,
                principal=checker,
                receipt_id=r.id,
                payload=ReceiptReverseRequest(
                    expected_version=r.version, effective_date=d4, reason="Returned by bank"
                ),
                idempotency_key="a6-r-rev",
            )

        # Verify every historical date from a brand-new session
        expected = [
            (d0, Decimal("1000.00"), "0.00"),
            (d1, Decimal("600.00"), "300.00"),
            (d2, Decimal("350.00"), "100.00"),
            (d3, Decimal("550.00"), "300.00"),
            (d4, Decimal("950.00"), "0.00"),
        ]
        if len({d0, d1, d2, d3, d4}) == 5:
            for dt, exp_ar, exp_adv in expected:
                async with factory() as fresh:
                    ar = await get_ar_control_reconciliation(
                        fresh, principal=maker, as_of_date=dt
                    )
                    adv = await get_customer_advances_reconciliation(
                        fresh, principal=maker, as_of_date=dt
                    )
                    co = await get_customer_outstanding(
                        fresh, principal=maker, crm_account_id=cust_id, as_of_date=dt
                    )
                    assert ar.subledger_balance == exp_ar, f"AR mismatch on {dt}: {ar}"
                    assert ar.variance == Decimal("0.00")
                    assert ar.is_reconciled is True
                    assert adv.subledger_advance_balance == exp_adv, f"Adv mismatch on {dt}: {adv}"
                    assert adv.variance == "0.00"
                    assert adv.is_reconciled is True
                    assert co.outstanding_receivable == f"{exp_ar:.2f}"
                    assert co.available_customer_advance == exp_adv
        async with factory() as fresh:
            items = await get_ar_open_items(fresh, principal=maker, as_of_date=d4)
            assert len(items.items) == 1
            assert items.items[0].outstanding_amount == "950.00"
            final_p = await fresh.scalar(select(FinPayment).where(FinPayment.id == r.id))
            assert final_p is not None and final_p.status == PaymentStatus.REVERSED.value
    finally:
        await engine.dispose()
