"""Live PostgreSQL tests for Phase 3D-3a Receipts RLS, triggers, races, HTTP & backfill.

Executed only when RUN_LIVE_INFRA_TESTS=1 against an isolated PostgreSQL instance.
All runtime queries connect strictly as `app_runtime` (NOBYPASSRLS).
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from app.core.config import get_settings
from app.core.database import get_db_session, set_tenant_context
from app.core.db_target_guard import is_target_guard_required, verify_async_connection_target
from app.core.exceptions import AppError
from app.core.security import require_csrf_protection
from app.main import create_app
from app.modules.ar.invoices_service import create_invoice, issue_invoice
from app.modules.ar.reconciliation_service import get_ar_control_reconciliation
from app.modules.ar.schemas import ArInvoiceCreate, ArInvoiceLineInput, ArIssueRequest
from app.modules.audit.models import AuditLog
from app.modules.authentication.dependencies import (
    TenantPrincipalContext,
    require_active_organization,
)
from app.modules.crm.models import CrmAccount
from app.modules.finance.coa_service import initialize_finance, list_accounts
from app.modules.finance.schemas import FinanceInitializeRequest
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.payments.accounts_service import activate_receipts, create_payment_account
from app.modules.payments.models import (
    AllocationKind,
    FinPayment,
    FinPaymentAllocation,
    FinPaymentEvent,
    PaymentEventKind,
    PaymentStatus,
)
from app.modules.payments.receipts_service import (
    allocate_receipt,
    create_receipt_draft,
    post_receipt,
    reverse_receipt,
    submit_receipt,
    unapply_receipt_allocation,
)
from app.modules.payments.reconciliation_service import get_customer_advances_reconciliation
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
)
from app.modules.rbac.catalog import ALL_PERMISSIONS
from app.modules.rbac.service import backfill_organization_rbac_3d3a
from app.modules.users.models import OrganizationMembership, User
from app.scripts.backfill_payments_3d3a import backfill_receipts_coa_accounts
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_INFRA_TESTS") != "1",
    reason="Set RUN_LIVE_INFRA_TESTS=1 to run live PostgreSQL 3D-3a Receipts tests.",
)


async def _bootstrap_pay_org(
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
            name=f"Live Pay {slug_prefix}",
            slug=f"{slug_prefix}-{uuid.uuid4().hex[:8]}",
            status="active",
        )
        db.add_all([u1, u2, org])
        await db.flush()
        settings = OrganizationSetting(
            tenant_id=org.id,
            default_currency="INR",
            timezone="UTC",
            allow_self_posting_journal=True,
            allow_self_issue_invoice=True,
            gst_registered=False,
        )
        m1 = OrganizationMembership(tenant_id=org.id, user_id=u1.id, status="active")
        m2 = OrganizationMembership(tenant_id=org.id, user_id=u2.id, status="active")
        cust = CrmAccount(tenant_id=org.id, name="Live Buyer", status="active")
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
        await initialize_finance(
            db,
            principal=maker,
            payload=FinanceInitializeRequest(
                functional_currency="INR",
                fiscal_year_start_month=1,
                initial_fiscal_year_start_year=today.year,
            ),
            idempotency_key=f"init-{uuid.uuid4().hex}",
        )
        accts = (await list_accounts(db, principal=maker, limit=200)).items
        by_code = {a.code: a.id for a in accts}

    async with factory() as db:
        await set_tenant_context(db, org_id)
        bank_pa = await create_payment_account(
            db,
            principal=maker,
            payload=PaymentAccountCreateRequest(
                gl_account_id=by_code["1120"],
                account_kind="bank",
                code="HDFC-L",
                name="HDFC Live",
                method_allowlist=["bank_transfer", "upi", "card", "cheque"],
                effective_from=date(today.year, 1, 1),
            ),
            idempotency_key=f"pa-{uuid.uuid4().hex}",
        )
    async with factory() as db:
        await set_tenant_context(db, org_id)
        await activate_receipts(
            db,
            principal=maker,
            payload=ReceiptsActivateRequest(allow_self_post=False),
            idempotency_key=f"act-{uuid.uuid4().hex}",
        )
    return {
        "org_id": org_id,
        "cust_id": cust.id,
        "maker": maker,
        "checker": checker,
        "bank_pa_id": bank_pa.id,
        "today": today,
        "by_code": by_code,
    }


async def _issue_inv(
    factory: async_sessionmaker[AsyncSession],
    *,
    org_id: uuid.UUID,
    maker: TenantPrincipalContext,
    cust_id: uuid.UUID,
    today: date,
    amt: Decimal,
) -> uuid.UUID:
    async with factory() as db:
        await set_tenant_context(db, org_id)
        inv = await create_invoice(
            db,
            principal=maker,
            payload=ArInvoiceCreate(
                crm_account_id=cust_id,
                invoice_date=today,
                due_date=today + timedelta(days=15),
                lines=[
                    ArInvoiceLineInput(
                        description="Live item",
                        product_type="service",
                        quantity=Decimal("1"),
                        unit_price=amt,
                    )
                ],
            ),
            idempotency_key=f"inv-c-{uuid.uuid4().hex}",
        )
        await db.commit()
    async with factory() as db:
        await set_tenant_context(db, org_id)
        issued = await issue_invoice(
            db,
            principal=maker,
            invoice_id=inv.id,
            payload=ArIssueRequest(expected_version=inv.version),
            idempotency_key=f"inv-i-{uuid.uuid4().hex}",
        )
        await db.commit()
        return issued.id


@pytest.mark.asyncio
async def test_live_receipts_rls_triggers_append_only_and_backfill() -> None:
    engine = create_async_engine(get_settings().sqlalchemy_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        env_a = await _bootstrap_pay_org(factory, slug_prefix="paya")
        env_b = await _bootstrap_pay_org(factory, slug_prefix="payb")
        org_a: uuid.UUID = env_a["org_id"]  # type: ignore[assignment]
        org_b: uuid.UUID = env_b["org_id"]  # type: ignore[assignment]
        maker_a: TenantPrincipalContext = env_a["maker"]  # type: ignore[assignment]
        checker_a: TenantPrincipalContext = env_a["checker"]  # type: ignore[assignment]
        cust_a: uuid.UUID = env_a["cust_id"]  # type: ignore[assignment]
        bank_a: uuid.UUID = env_a["bank_pa_id"]  # type: ignore[assignment]
        today: date = env_a["today"]  # type: ignore[assignment]

        inv_a = await _issue_inv(
            factory, org_id=org_a, maker=maker_a, cust_id=cust_a, today=today, amt=Decimal("100.00")
        )
        async with factory() as db:
            await set_tenant_context(db, org_a)
            d = await create_receipt_draft(
                db,
                principal=maker_a,
                payload=ReceiptCreateRequest(
                    crm_account_id=cust_a,
                    payment_account_id=bank_a,
                    effective_date=today,
                    method="bank_transfer",
                    gross_amount="100.00",
                    canonical_transaction_id=f"UTR-IMM-{uuid.uuid4().hex[:6]}",
                    initial_allocations=[
                        ReceiptAllocationInput(invoice_id=inv_a, amount="100.00")
                    ],
                ),
                idempotency_key=f"imm-c-{uuid.uuid4().hex}",
            )
        async with factory() as db:
            await set_tenant_context(db, org_a)
            s = await submit_receipt(
                db,
                principal=maker_a,
                receipt_id=d.id,
                payload=ReceiptVersionActionRequest(expected_version=d.version),
                idempotency_key=f"imm-s-{uuid.uuid4().hex}",
            )
        async with factory() as db:
            await set_tenant_context(db, org_a)
            p = await post_receipt(
                db,
                principal=checker_a,
                receipt_id=s.id,
                payload=ReceiptPostRequest(expected_version=s.version),
                idempotency_key=f"imm-p-{uuid.uuid4().hex}",
            )
            apply_evt_id = next(e.id for e in p.events if e.event_kind == "apply")
            apply_alloc_id = p.allocations[0].id

        # 1. Cross-tenant RLS isolation: Org B sees zero rows from Org A
        async with factory() as db:
            await set_tenant_context(db, org_b)
            cnt = int(
                (await db.scalar(select(func.count()).select_from(FinPayment))) or 0
            )
            assert cnt == 0

        # 2. Missing tenant context fails closed
        async with factory() as db:
            await db.execute(text("SELECT set_config('app.tenant_id', '', false)"))
            cnt_empty = int(
                (await db.scalar(select(func.count()).select_from(FinPayment))) or 0
            )
            assert cnt_empty == 0

        # 3. Append-only triggers block UPDATE & DELETE on events/allocations/movements/commands
        for sql, params in (
            (
                "UPDATE fin_payment_events SET reason = 'tamper' WHERE id = :id",
                {"id": apply_evt_id},
            ),
            (
                "DELETE FROM fin_payment_events WHERE id = :id",
                {"id": apply_evt_id},
            ),
            (
                "UPDATE fin_payment_allocations SET amount = 1.00 WHERE id = :id",
                {"id": apply_alloc_id},
            ),
            (
                "DELETE FROM fin_payment_allocations WHERE id = :id",
                {"id": apply_alloc_id},
            ),
        ):
            async with factory() as db:
                await set_tenant_context(db, org_a)
                with pytest.raises(DBAPIError):
                    await db.execute(text(sql), params)
                    await db.flush()
                await db.rollback()

        # 4. DB trigger `enforce_exact_payment_unapply` rejects partial undo even via raw SQL!
        from app.modules.finance.models import JournalSourceModule, PartnerType
        from app.modules.finance.posting_service import post_system_journal_entry
        from app.modules.finance.schemas import JournalLineInput

        by_code_a: dict[str, uuid.UUID] = env_a["by_code"]  # type: ignore[assignment]
        async with factory() as db:
            await set_tenant_context(db, org_a)
            orig_evt_row = (
                await db.execute(
                    select(FinPaymentEvent).where(FinPaymentEvent.id == apply_evt_id)
                )
            ).scalar_one()
            dummy_je = await post_system_journal_entry(
                db,
                tenant_id=org_a,
                source_module=JournalSourceModule.PAYMENTS,
                source_type="receipt_unapply",
                source_id=uuid.uuid4(),
                source_event="unapply",
                posting_date=today,
                description="Trigger test JE (rolled back)",
                lines=[
                    JournalLineInput(
                        account_id=by_code_a["2410"],
                        debit_amount=Decimal("50.00"),
                        credit_amount=Decimal("0.00"),
                        partner_type=PartnerType.CRM_ACCOUNT,
                        partner_id=cust_a,
                    ),
                    JournalLineInput(
                        account_id=by_code_a["1200"],
                        debit_amount=Decimal("0.00"),
                        credit_amount=Decimal("50.00"),
                        partner_type=PartnerType.CRM_ACCOUNT,
                        partner_id=cust_a,
                    ),
                ],
                actor_membership_id=checker_a.membership_id,
                actor_user_id=checker_a.user_id,
            )
            fake_evt = FinPaymentEvent(
                tenant_id=org_a,
                payment_id=p.id,
                event_kind=PaymentEventKind.UNAPPLY.value,
                batch_id=uuid.uuid4(),
                batch_ordinal=1,
                payment_sequence=99,
                effective_date=today,
                advance_delta=Decimal("50.00"),
                journal_entry_id=dummy_je.id,
                original_event_id=apply_evt_id,
                fiscal_year_id=orig_evt_row.fiscal_year_id,
                fiscal_period_id=orig_evt_row.fiscal_period_id,
                account_snapshot={},
                reason="partial illegal",
                actor_membership_id=checker_a.membership_id,
            )
            db.add(fake_evt)
            await db.flush()
            bad_alloc = FinPaymentAllocation(
                tenant_id=org_a,
                event_id=fake_evt.id,
                payment_id=p.id,
                allocation_kind=AllocationKind.UNAPPLY.value,
                invoice_id=inv_a,
                amount=Decimal("50.00"),  # partial undo!
                original_allocation_id=apply_alloc_id,
            )
            db.add(bad_alloc)
            with pytest.raises(DBAPIError) as trig_err:
                await db.flush()
            assert "exact" in str(trig_err.value).lower() or (
                "unapply" in str(trig_err.value).lower()
            )
            await db.rollback()

        # 5. Backfill idempotency (run twice)
        async with factory.begin() as db:
            await set_tenant_context(db, org_a)
            await backfill_organization_rbac_3d3a(db, tenant_id=org_a)
            added1, col1 = await backfill_receipts_coa_accounts(db, tenant_id=org_a)
            assert added1 == 0 and col1 == []
            added2, col2 = await backfill_receipts_coa_accounts(db, tenant_id=org_a)
            assert added2 == 0 and col2 == []
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_live_receipts_concurrency_races_and_zero_variance() -> None:
    engine = create_async_engine(get_settings().sqlalchemy_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        env = await _bootstrap_pay_org(factory, slug_prefix="payrace")
        org_id: uuid.UUID = env["org_id"]  # type: ignore[assignment]
        maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
        checker: TenantPrincipalContext = env["checker"]  # type: ignore[assignment]
        cust_id: uuid.UUID = env["cust_id"]  # type: ignore[assignment]
        bank_id: uuid.UUID = env["bank_pa_id"]  # type: ignore[assignment]
        today: date = env["today"]  # type: ignore[assignment]

        inv_100 = await _issue_inv(
            factory, org_id=org_id, maker=maker, cust_id=cust_id, today=today, amt=Decimal("100.00")
        )
        inv_200 = await _issue_inv(
            factory, org_id=org_id, maker=maker, cust_id=cust_id, today=today, amt=Decimal("200.00")
        )

        # Prepare two distinct unallocated receipts of 100.00 each
        async def _make_unalloc(tx_id: str) -> tuple[uuid.UUID, int]:
            async with factory() as db:
                await set_tenant_context(db, org_id)
                d = await create_receipt_draft(
                    db,
                    principal=maker,
                    payload=ReceiptCreateRequest(
                        crm_account_id=cust_id,
                        payment_account_id=bank_id,
                        effective_date=today,
                        method="bank_transfer",
                        gross_amount="100.00",
                        canonical_transaction_id=tx_id,
                    ),
                    idempotency_key=f"rc-{uuid.uuid4().hex}",
                )
            async with factory() as db:
                await set_tenant_context(db, org_id)
                s = await submit_receipt(
                    db,
                    principal=maker,
                    receipt_id=d.id,
                    payload=ReceiptVersionActionRequest(expected_version=d.version),
                    idempotency_key=f"rs-{uuid.uuid4().hex}",
                )
            async with factory() as db:
                await set_tenant_context(db, org_id)
                p = await post_receipt(
                    db,
                    principal=checker,
                    receipt_id=s.id,
                    payload=ReceiptPostRequest(
                        expected_version=s.version, confirm_unallocated_advance=True
                    ),
                    idempotency_key=f"rp-{uuid.uuid4().hex}",
                )
                return p.id, p.version

        r1_id, r1_ver = await _make_unalloc(f"UTR-RACE-1-{uuid.uuid4().hex[:5]}")
        r2_id, r2_ver = await _make_unalloc(f"UTR-RACE-2-{uuid.uuid4().hex[:5]}")

        # Race 1: Concurrent last-cent allocation (80 + 80 against 100 open invoice)
        async def _alloc_80(pid: uuid.UUID, ver: int) -> str:
            async with factory() as db:
                await set_tenant_context(db, org_id)
                try:
                    await allocate_receipt(
                        db,
                        principal=checker,
                        receipt_id=pid,
                        payload=ReceiptAllocateRequest(
                            expected_version=ver,
                            effective_date=today,
                            allocations=[
                                ReceiptAllocationInput(invoice_id=inv_100, amount="80.00")
                            ],
                        ),
                        idempotency_key=f"al-{uuid.uuid4().hex}",
                    )
                    return "ok"
                except AppError:
                    await db.rollback()
                    return "err"

        res_inv = await asyncio.gather(_alloc_80(r1_id, r1_ver), _alloc_80(r2_id, r2_ver))
        assert sorted(res_inv) == ["err", "ok"], f"Unexpected invoice race: {res_inv}"

        # Race 2: Concurrent advance draw (70 + 70 against remaining 100 advance on winning receipt)
        loser_id = r2_id
        async with factory() as db:
            await set_tenant_context(db, org_id)
            rr1 = (await db.execute(select(FinPayment).where(FinPayment.id == r1_id))).scalar_one()
            rr2 = (await db.execute(select(FinPayment).where(FinPayment.id == r2_id))).scalar_one()
            # whichever still has version == r_ver hasn't allocated yet
            if rr1.version == r1_ver:
                loser_id, loser_ver = r1_id, rr1.version
            else:
                loser_id, loser_ver = r2_id, rr2.version

        async def _draw_70() -> str:
            async with factory() as db:
                await set_tenant_context(db, org_id)
                try:
                    await allocate_receipt(
                        db,
                        principal=checker,
                        receipt_id=loser_id,
                        payload=ReceiptAllocateRequest(
                            expected_version=loser_ver,
                            effective_date=today,
                            allocations=[
                                ReceiptAllocationInput(invoice_id=inv_200, amount="70.00")
                            ],
                        ),
                        idempotency_key=f"dr-{uuid.uuid4().hex}",
                    )
                    return "ok"
                except AppError:
                    await db.rollback()
                    return "err"

        res_adv = await asyncio.gather(_draw_70(), _draw_70())
        assert sorted(res_adv) == ["err", "ok"], f"Unexpected advance race: {res_adv}"

        # Race 3: Concurrent double unapply on loser receipt's 70 allocation
        async with factory() as db:
            await set_tenant_context(db, org_id)
            p_row = (
                await db.execute(select(FinPayment).where(FinPayment.id == loser_id))
            ).scalar_one()
            a_row = (
                await db.execute(
                    select(FinPaymentAllocation).where(
                        FinPaymentAllocation.payment_id == loser_id,
                        FinPaymentAllocation.allocation_kind == AllocationKind.APPLY.value,
                    )
                )
            ).scalar_one()
            u_ver, u_alloc = p_row.version, a_row.id

        async def _undo() -> str:
            async with factory() as db:
                await set_tenant_context(db, org_id)
                try:
                    await unapply_receipt_allocation(
                        db,
                        principal=checker,
                        receipt_id=loser_id,
                        allocation_id=u_alloc,
                        payload=ReceiptUnapplyRequest(
                            expected_version=u_ver, effective_date=today, reason="race undo"
                        ),
                        idempotency_key=f"un-{uuid.uuid4().hex}",
                    )
                    return "ok"
                except AppError:
                    await db.rollback()
                    return "err"

        res_undo = await asyncio.gather(_undo(), _undo())
        assert sorted(res_undo) == ["err", "ok"], f"Unexpected undo race: {res_undo}"

        # Race 4: Permanent cross-direction duplicate bank movement race
        dup_utr = f"UTR-DUP-RACE-{uuid.uuid4().hex[:6]}"
        async with factory() as db:
            await set_tenant_context(db, org_id)
            da = await create_receipt_draft(
                db,
                principal=maker,
                payload=ReceiptCreateRequest(
                    crm_account_id=cust_id,
                    payment_account_id=bank_id,
                    effective_date=today,
                    method="bank_transfer",
                    gross_amount="15.00",
                    canonical_transaction_id=dup_utr,
                ),
                idempotency_key=f"da-{uuid.uuid4().hex}",
            )
        async with factory() as db:
            await set_tenant_context(db, org_id)
            sa = await submit_receipt(
                db,
                principal=maker,
                receipt_id=da.id,
                payload=ReceiptVersionActionRequest(expected_version=da.version),
                idempotency_key=f"sa-{uuid.uuid4().hex}",
            )
        async with factory() as db:
            await set_tenant_context(db, org_id)
            db_r = await create_receipt_draft(
                db,
                principal=maker,
                payload=ReceiptCreateRequest(
                    crm_account_id=cust_id,
                    payment_account_id=bank_id,
                    effective_date=today,
                    method="bank_transfer",
                    gross_amount="15.00",
                    canonical_transaction_id=dup_utr,
                ),
                idempotency_key=f"db-{uuid.uuid4().hex}",
            )
        async with factory() as db:
            await set_tenant_context(db, org_id)
            sb = await submit_receipt(
                db,
                principal=maker,
                receipt_id=db_r.id,
                payload=ReceiptVersionActionRequest(expected_version=db_r.version),
                idempotency_key=f"sb-{uuid.uuid4().hex}",
            )

        async def _post_dup(pid: uuid.UUID, ver: int) -> str:
            async with factory() as db:
                await set_tenant_context(db, org_id)
                try:
                    await post_receipt(
                        db,
                        principal=checker,
                        receipt_id=pid,
                        payload=ReceiptPostRequest(
                            expected_version=ver, confirm_unallocated_advance=True
                        ),
                        idempotency_key=f"pd-{uuid.uuid4().hex}",
                    )
                    return "ok"
                except AppError:
                    await db.rollback()
                    return "err"

        res_dup = await asyncio.gather(_post_dup(sa.id, sa.version), _post_dup(sb.id, sb.version))
        assert sorted(res_dup) == ["err", "ok"], f"Unexpected dup bank mvt race: {res_dup}"

        # Reverse the winning dup receipt and verify BOTH AR 1200 and Advances 2410 tie out 0.00!
        async with factory() as db:
            await set_tenant_context(db, org_id)
            winner = (
                await db.execute(
                    select(FinPayment).where(
                        FinPayment.tenant_id == org_id,
                        FinPayment.canonical_transaction_id == dup_utr,
                        FinPayment.status == PaymentStatus.POSTED.value,
                    )
                )
            ).scalar_one()
            await reverse_receipt(
                db,
                principal=checker,
                receipt_id=winner.id,
                payload=ReceiptReverseRequest(
                    expected_version=winner.version, effective_date=today, reason="race cleanup"
                ),
                idempotency_key=f"rv-{uuid.uuid4().hex}",
            )
        async with factory() as db:
            await set_tenant_context(db, org_id)
            ar_r = await get_ar_control_reconciliation(db, principal=maker, as_of_date=today)
            adv_r = await get_customer_advances_reconciliation(
                db, principal=maker, as_of_date=today
            )
            assert ar_r.variance == Decimal("0.00")
            assert ar_r.is_reconciled is True
            assert adv_r.variance == "0.00"
            assert adv_r.is_reconciled is True
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_live_receipts_http_commit_visible_in_new_session() -> None:
    engine = create_async_engine(get_settings().sqlalchemy_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        env = await _bootstrap_pay_org(factory, slug_prefix="payhttp")
        org_id: uuid.UUID = env["org_id"]  # type: ignore[assignment]
        maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
        checker: TenantPrincipalContext = env["checker"]  # type: ignore[assignment]
        cust_id: uuid.UUID = env["cust_id"]  # type: ignore[assignment]
        bank_id: uuid.UUID = env["bank_pa_id"]  # type: ignore[assignment]
        today_s = env["today"].isoformat()  # type: ignore[attr-defined]
        active_principal = maker

        app = create_app()

        async def _override_db() -> object:
            async with factory() as s:
                await set_tenant_context(s, org_id)
                yield s

        async def _override_org() -> TenantPrincipalContext:
            return active_principal

        async def _noop_csrf() -> None:
            return None

        app.dependency_overrides[get_db_session] = _override_db
        app.dependency_overrides[require_active_organization] = _override_org
        app.dependency_overrides[require_csrf_protection] = _noop_csrf

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_c = await client.post(
                "/api/v1/finance/receipts",
                headers={"Idempotency-Key": f"hc-{uuid.uuid4()}"},
                json={
                    "crm_account_id": str(cust_id),
                    "payment_account_id": str(bank_id),
                    "effective_date": today_s,
                    "method": "bank_transfer",
                    "gross_amount": "55.00",
                    "canonical_transaction_id": f"HTTP-UTR-{uuid.uuid4().hex[:6]}",
                },
            )
            assert r_c.status_code == 201, r_c.text
            d = r_c.json()

            r_s = await client.post(
                f"/api/v1/finance/receipts/{d['id']}/submit",
                headers={"Idempotency-Key": f"hs-{uuid.uuid4()}"},
                json={"expected_version": d["version"]},
            )
            assert r_s.status_code == 200, r_s.text
            s = r_s.json()

            active_principal = checker
            r_p = await client.post(
                f"/api/v1/finance/receipts/{d['id']}/post",
                headers={"Idempotency-Key": f"hp-{uuid.uuid4()}"},
                json={"expected_version": s["version"], "confirm_unallocated_advance": True},
            )
            assert r_p.status_code == 200, r_p.text

            r_exp = await client.get("/api/v1/finance/receipts/export")
            assert r_exp.status_code == 200, r_exp.text
            assert "55.00" in r_exp.text

        # Verify persisted row AND export audit event from a brand-new DB session!
        async with factory() as fresh:
            await set_tenant_context(fresh, org_id)
            row = (
                await fresh.execute(
                    select(FinPayment).where(FinPayment.id == uuid.UUID(d["id"]))
                )
            ).scalar_one()
            assert row.status == PaymentStatus.POSTED.value
            exp_audit = await fresh.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(
                    AuditLog.tenant_id == org_id,
                    AuditLog.action == "finance.receipts.exported",
                )
            )
            assert int(exp_audit or 0) >= 1
    finally:
        await engine.dispose()
