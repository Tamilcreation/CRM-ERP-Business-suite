"""Live PostgreSQL tests for Phase 3D-3b Supplier Payments (B2, B8, B9, B10).

Executed only when RUN_LIVE_INFRA_TESTS=1 against an isolated CI/disposable PostgreSQL instance.
All runtime queries connect strictly as `app_runtime` (NOBYPASSRLS).
"""

from __future__ import annotations

import asyncio
import os
import subprocess  # noqa: S404
import sys
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from app.core.config import get_settings
from app.core.database import get_db_session, set_tenant_context
from app.core.db_target_guard import is_target_guard_required, verify_async_connection_target
from app.core.exceptions import AppError
from app.core.idempotency import IdempotencyKey
from app.core.redis import close_redis_client
from app.core.security import require_csrf_protection
from app.main import create_app
from app.modules.ap.bills_service import create_bill, post_bill, void_bill
from app.modules.ap.models import (
    ApBillKind,
    ApNoteReasonCode,
    ApNoteType,
    ApStandaloneClassification,
)
from app.modules.ap.notes_service import create_ap_note, post_ap_note, void_ap_note
from app.modules.ap.reconciliation_service import get_ap_control_reconciliation
from app.modules.ap.schemas import (
    ApBillCreate,
    ApBillLineInput,
    ApNoteCreate,
    ApNoteLineInput,
    ApPostRequest,
    ApVoidRequest,
)
from app.modules.ar.invoices_service import create_invoice, issue_invoice
from app.modules.ar.schemas import ArInvoiceCreate, ArInvoiceLineInput, ArIssueRequest
from app.modules.audit.models import AuditLog
from app.modules.authentication.dependencies import (
    TenantPrincipalContext,
    require_active_organization,
)
from app.modules.crm.models import CrmAccount
from app.modules.finance.coa_service import initialize_finance, list_accounts
from app.modules.finance.models import AccountType, FinAccount, FinJournalLine, NormalBalance
from app.modules.finance.schemas import FinanceInitializeRequest
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.payments.accounts_service import (
    activate_receipts,
    activate_supplier_payments,
    create_payment_account,
)
from app.modules.payments.models import (
    FinBankMovement,
    FinPayment,
    FinPaymentAllocation,
    PaymentDirection,
    PaymentStatus,
)
from app.modules.payments.receipts_service import (
    create_receipt_draft,
    post_receipt,
    submit_receipt,
)
from app.modules.payments.reconciliation_service import (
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
    SupplierPaymentReverseRequest,
    SupplierPaymentsActivateRequest,
    SupplierPaymentUnapplyRequest,
    SupplierPaymentVersionActionRequest,
)
from app.modules.payments.supplier_payments_service import (
    allocate_supplier_payment,
    create_supplier_payment_draft,
    post_supplier_payment,
    reverse_supplier_payment,
    submit_supplier_payment,
    unapply_supplier_payment_allocation,
)
from app.modules.procurement.models import ProcSupplier
from app.modules.rbac.catalog import ALL_PERMISSIONS
from app.modules.rbac.service import backfill_organization_rbac_3d3b
from app.modules.users.models import OrganizationMembership, User
from app.scripts.backfill_supplier_payments_3d3b import backfill_supplier_payments_coa_accounts
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_INFRA_TESTS") != "1",
    reason="Set RUN_LIVE_INFRA_TESTS=1 to run live PostgreSQL 3D-3b Supplier Payments tests.",
)

_RACE_ITERATIONS = 20
_BACKEND_DIR = Path(__file__).resolve().parents[2]


async def _wait_for_pg_lock_waiter(
    factory: async_sessionmaker[AsyncSession], *, baseline_waiting: int
) -> None:
    """Poll `pg_locks` deterministically (no timing sleeps) until a waiter blocks."""
    for _ in range(4000):
        async with factory() as obs:
            cnt = int(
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
            if cnt > baseline_waiting:
                return
        await asyncio.sleep(0)
    raise AssertionError("Expected a blocked lock waiter in pg_locks.")


async def _bootstrap_org(
    factory: async_sessionmaker[AsyncSession],
    *,
    slug_prefix: str,
    activate_sup: bool = True,
    activate_rcpt: bool = True,
) -> dict[str, object]:
    today = datetime.now(UTC).date()
    async with factory.begin() as db:
        if is_target_guard_required():
            await verify_async_connection_target(await db.connection(), role_kind="runtime")
        org_id = uuid.uuid4()
        await set_tenant_context(db, org_id)
        u1 = User(
            id=uuid.uuid4(),
            email=f"{slug_prefix}-m-{uuid.uuid4().hex[:6]}@sp3b.local",
            password_hash="$x",
            status="active",
            is_email_verified=True,
        )
        u2 = User(
            id=uuid.uuid4(),
            email=f"{slug_prefix}-c-{uuid.uuid4().hex[:6]}@sp3b.local",
            password_hash="$x",
            status="active",
            is_email_verified=True,
        )
        org = Organization(
            id=org_id,
            name=f"Live SP {slug_prefix}",
            slug=f"{slug_prefix}-{uuid.uuid4().hex[:8]}",
            status="active",
        )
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
            code=f"SUP-{uuid.uuid4().hex[:5]}",
            name="Race Vendor",
            currency="INR",
            is_active=True,
        )
        cust = CrmAccount(tenant_id=org.id, name="Race Buyer", status="active")
        db.add_all([m1, m2, sup, cust])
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
        bank = await create_payment_account(
            db,
            principal=maker,
            payload=PaymentAccountCreateRequest(
                gl_account_id=by_code["1120"],
                account_kind="bank",
                code="HDFC-SP",
                name="HDFC Supplier",
                method_allowlist=["bank_transfer", "upi", "card", "cheque"],
                effective_from=date(today.year, 1, 1),
            ),
            idempotency_key=f"pa-{uuid.uuid4().hex}",
        )

    if activate_rcpt:
        async with factory() as db:
            await set_tenant_context(db, org_id)
            await activate_receipts(
                db,
                principal=maker,
                payload=ReceiptsActivateRequest(allow_self_post=False),
                idempotency_key=f"actr-{uuid.uuid4().hex}",
            )
    if activate_sup:
        async with factory() as db:
            await set_tenant_context(db, org_id)
            await activate_supplier_payments(
                db,
                principal=maker,
                payload=SupplierPaymentsActivateRequest(allow_self_post=False),
                idempotency_key=f"acts-{uuid.uuid4().hex}",
            )

    exp_id = by_code["5200"]
    grni_id = by_code.get("2150")
    return {
        "org_id": org_id,
        "sup_id": sup.id,
        "cust_id": cust.id,
        "maker": maker,
        "checker": checker,
        "bank_id": bank.id,
        "exp_id": exp_id,
        "grni_id": grni_id,
        "today": today,
    }


async def _post_bill_live(
    factory: async_sessionmaker[AsyncSession],
    *,
    org_id: uuid.UUID,
    maker: TenantPrincipalContext,
    sup_id: uuid.UUID,
    exp_id: uuid.UUID,
    bill_date: date,
    amt: Decimal,
) -> tuple[uuid.UUID, uuid.UUID, int]:
    async with factory() as db:
        await set_tenant_context(db, org_id)
        b = await create_bill(
            db,
            principal=maker,
            payload=ApBillCreate(
                bill_kind=ApBillKind.STANDALONE,
                standalone_classification=ApStandaloneClassification.SERVICE,
                standalone_justification="Live SP test service bill",
                supplier_id=sup_id,
                supplier_invoice_number=f"SINV-{uuid.uuid4().hex[:10].upper()}",
                supplier_invoice_date=bill_date,
                posting_date=bill_date,
                due_date=bill_date + timedelta(days=15),
                lines=[
                    ApBillLineInput(
                        description="Live SP service",
                        quantity=Decimal("1"),
                        unit_price=amt,
                        debit_account_id=exp_id,
                    )
                ],
            ),
            idempotency_key=f"bc-{uuid.uuid4().hex}",
        )
        await db.commit()
    async with factory() as db:
        await set_tenant_context(db, org_id)
        posted = await post_bill(
            db,
            principal=maker,
            bill_id=b.id,
            payload=ApPostRequest(expected_version=b.version),
            idempotency_key=f"bp-{uuid.uuid4().hex}",
        )
        await db.commit()
        return posted.id, posted.lines[0].id, posted.version


async def _post_sup_pay_live(
    factory: async_sessionmaker[AsyncSession],
    *,
    org_id: uuid.UUID,
    maker: TenantPrincipalContext,
    checker: TenantPrincipalContext,
    sup_id: uuid.UUID,
    bank_id: uuid.UUID,
    eff_date: date,
    gross: str,
    allocs: list[SupplierPaymentAllocationInput] | None = None,
    canonical_tx_id: str | None = None,
) -> tuple[uuid.UUID, int, list[uuid.UUID]]:
    async with factory() as db:
        await set_tenant_context(db, org_id)
        d = await create_supplier_payment_draft(
            db,
            principal=maker,
            payload=SupplierPaymentCreateRequest(
                supplier_id=sup_id,
                payment_account_id=bank_id,
                effective_date=eff_date,
                method="bank_transfer",
                gross_amount=gross,
                canonical_transaction_id=canonical_tx_id or f"SPUTR-{uuid.uuid4().hex[:10]}",
                initial_allocations=allocs or [],
            ),
            idempotency_key=f"spc-{uuid.uuid4().hex}",
        )
    async with factory() as db:
        await set_tenant_context(db, org_id)
        s = await submit_supplier_payment(
            db,
            principal=maker,
            payment_id=d.id,
            payload=SupplierPaymentVersionActionRequest(expected_version=d.version),
            idempotency_key=f"sps-{uuid.uuid4().hex}",
        )
    async with factory() as db:
        await set_tenant_context(db, org_id)
        p = await post_supplier_payment(
            db,
            principal=checker,
            payment_id=s.id,
            payload=SupplierPaymentPostRequest(
                expected_version=s.version, confirm_unallocated_advance=True
            ),
            idempotency_key=f"spp-{uuid.uuid4().hex}",
        )
        return p.id, p.version, [a.id for a in p.allocations if a.allocation_kind == "apply"]


@pytest.mark.asyncio
async def test_b2_populated_0022_downgrade_refuses_without_data_loss() -> None:
    """Verify migration 0022 downgrade fails closed when supplier payment rows exist."""
    engine = create_async_engine(get_settings().sqlalchemy_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    if not os.environ.get("MIGRATION_DB_USER") or not os.environ.get("MIGRATION_DB_PASSWORD"):
        pytest.skip("MIGRATION_DB_USER/PASSWORD required for populated downgrade guard test.")
    try:
        env = await _bootstrap_org(factory, slug_prefix="b2down", activate_rcpt=False)
        org_id: uuid.UUID = env["org_id"]  # type: ignore[assignment]
        maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
        checker: TenantPrincipalContext = env["checker"]  # type: ignore[assignment]
        sup_id: uuid.UUID = env["sup_id"]  # type: ignore[assignment]
        bank_id: uuid.UUID = env["bank_id"]  # type: ignore[assignment]
        today: date = env["today"]  # type: ignore[assignment]

        pid, _, _ = await _post_sup_pay_live(
            factory,
            org_id=org_id,
            maker=maker,
            checker=checker,
            sup_id=sup_id,
            bank_id=bank_id,
            eff_date=today,
            gross="25.00",
        )
        assert os.environ.get("APP_ENV") == "test"

        def _run_alembic_downgrade() -> subprocess.CompletedProcess[str]:
            return subprocess.run(  # noqa: S603
                [sys.executable, "-m", "alembic", "downgrade", "20261225_0021"],
                cwd=_BACKEND_DIR,
                capture_output=True,
                text=True,
                check=False,
            )

        proc = await asyncio.to_thread(_run_alembic_downgrade)
        combined = (proc.stdout + "\n" + proc.stderr).lower()
        assert proc.returncode != 0, f"Expected populated 0022 downgrade to fail: {combined}"
        assert (
            "ck_os_sup_pay_off_downgrade" in combined
            or "ck_fp_no_sup_pay_downgrade" in combined
            or "violated by some row" in combined
        ), combined

        async with factory() as db:
            await set_tenant_context(db, org_id)
            row = await db.scalar(select(FinPayment).where(FinPayment.id == pid))
            assert row is not None and row.status == PaymentStatus.POSTED.value
            rev = await db.scalar(text("SELECT version_num FROM alembic_version"))
            assert rev == "20261228_0022"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_b2_rls_cross_tenant_direction_trigger_and_backfill_collision() -> None:
    """Verify RLS, cross-tenant rejection, direction trigger, and 1410 collision safety."""
    engine = create_async_engine(get_settings().sqlalchemy_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        env_a = await _bootstrap_org(factory, slug_prefix="rlsa")
        env_b = await _bootstrap_org(factory, slug_prefix="rlsb")
        org_a: uuid.UUID = env_a["org_id"]  # type: ignore[assignment]
        org_b: uuid.UUID = env_b["org_id"]  # type: ignore[assignment]
        maker_a: TenantPrincipalContext = env_a["maker"]  # type: ignore[assignment]
        checker_a: TenantPrincipalContext = env_a["checker"]  # type: ignore[assignment]
        sup_a: uuid.UUID = env_a["sup_id"]  # type: ignore[assignment]
        cust_a: uuid.UUID = env_a["cust_id"]  # type: ignore[assignment]
        bank_a: uuid.UUID = env_a["bank_id"]  # type: ignore[assignment]
        exp_a: uuid.UUID = env_a["exp_id"]  # type: ignore[assignment]
        today: date = env_a["today"]  # type: ignore[assignment]

        bill_a, _, _ = await _post_bill_live(
            factory,
            org_id=org_a,
            maker=maker_a,
            sup_id=sup_a,
            exp_id=exp_a,
            bill_date=today,
            amt=Decimal("100.00"),
        )
        pay_a, _, alloc_ids = await _post_sup_pay_live(
            factory,
            org_id=org_a,
            maker=maker_a,
            checker=checker_a,
            sup_id=sup_a,
            bank_id=bank_a,
            eff_date=today,
            gross="100.00",
            allocs=[SupplierPaymentAllocationInput(bill_id=bill_a, amount="50.00")],
        )

        # Missing tenant context hides rows under FORCE RLS
        async with factory() as db:
            cnt = int(
                (await db.scalar(select(func.count()).select_from(FinPayment).where(
                    FinPayment.id == pay_a
                )))
                or 0
            )
            assert cnt == 0

        # Tenant B cannot read Tenant A's payment or allocate across tenants
        async with factory() as db:
            await set_tenant_context(db, org_b)
            assert (
                await db.scalar(select(FinPayment).where(FinPayment.id == pay_a)) is None
            )

        # DB trigger rejects cross-direction allocation (supplier_payment -> invoice_id)
        async with factory() as db:
            await set_tenant_context(db, org_a)
            inv_a = await create_invoice(
                db,
                principal=maker_a,
                payload=ArInvoiceCreate(
                    crm_account_id=cust_a,
                    invoice_date=today,
                    due_date=today + timedelta(days=10),
                    lines=[
                        ArInvoiceLineInput(
                            description="Trig check",
                            product_type="service",
                            quantity=Decimal("1"),
                            unit_price=Decimal("20.00"),
                        )
                    ],
                ),
                idempotency_key=f"trigi-{uuid.uuid4().hex}",
            )
            await db.commit()
            await set_tenant_context(db, org_a)
            issued = await issue_invoice(
                db,
                principal=maker_a,
                invoice_id=inv_a.id,
                payload=ArIssueRequest(expected_version=inv_a.version),
                idempotency_key=f"trigii-{uuid.uuid4().hex}",
            )
            await db.commit()

        async with factory() as db:
            await set_tenant_context(db, org_a)
            orig_alloc = await db.scalar(
                select(FinPaymentAllocation).where(FinPaymentAllocation.id == alloc_ids[0])
            )
            assert orig_alloc is not None
            with pytest.raises(DBAPIError, match="supplier_payment|bill_id|direction"):
                await db.execute(
                    text(
                        "INSERT INTO fin_payment_allocations "
                        "(id, tenant_id, event_id, payment_id, allocation_kind, invoice_id, "
                        "bill_id, amount, original_allocation_id) "
                        "VALUES (:id, :tid, :eid, :pid, 'apply', :iid, NULL, 1.00, NULL)"
                    ),
                    {
                        "id": str(uuid.uuid4()),
                        "tid": str(org_a),
                        "eid": str(orig_alloc.event_id),
                        "pid": str(pay_a),
                        "iid": str(issued.id),
                    },
                )

        # Backfill idempotency + 1410 collision report without overwriting custom account
        async with factory.begin() as db:
            await set_tenant_context(db, org_b)
            res1 = await backfill_organization_rbac_3d3b(db, tenant_id=org_b)
            res2 = await backfill_organization_rbac_3d3b(db, tenant_id=org_b)
            assert res1 == res2 or res2.get("added", 0) == 0
            added1, col1 = await backfill_supplier_payments_coa_accounts(db, tenant_id=org_b)
            assert added1 == 0 and col1 == []

            # Simulate org with custom 1410 account & no supplier_advances subtype
            org_c_id = uuid.uuid4()
            await set_tenant_context(db, org_c_id)
            org_c = Organization(
                id=org_c_id,
                name="Collision Org",
                slug=f"col-{uuid.uuid4().hex[:8]}",
                status="active",
            )
            db.add(org_c)
            await db.flush()
            db.add(
                OrganizationSetting(
                    tenant_id=org_c_id,
                    default_currency="INR",
                    timezone="UTC",
                    gl_initialized_at=datetime.now(UTC),
                )
            )
            db.add(
                FinAccount(
                    tenant_id=org_c.id,
                    code="1410",
                    name="Custom Prepayment",
                    account_type=AccountType.ASSET.value,
                    account_subtype="custom_other",
                    normal_balance=NormalBalance.DEBIT.value,
                    is_group=False,
                    is_system=False,
                )
            )
            await db.flush()
            added_c, cols_c = await backfill_supplier_payments_coa_accounts(db, tenant_id=org_c.id)
            assert added_c == 0
            assert len(cols_c) == 1 and "1410" in cols_c[0]
            custom_row = await db.scalar(
                select(FinAccount).where(
                    FinAccount.tenant_id == org_c.id, FinAccount.code == "1410"
                )
            )
            assert custom_row is not None and custom_row.name == "Custom Prepayment"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_b8_deterministic_races_all_8_scenarios_both_orderings_20x() -> None:
    """Run all 8 required B8 race scenarios x 2 lock orderings x 20 iterations (320 races)."""
    engine = create_async_engine(get_settings().sqlalchemy_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        env = await _bootstrap_org(factory, slug_prefix="b8race")
        org_id: uuid.UUID = env["org_id"]  # type: ignore[assignment]
        maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
        checker: TenantPrincipalContext = env["checker"]  # type: ignore[assignment]
        sup_id: uuid.UUID = env["sup_id"]  # type: ignore[assignment]
        cust_id: uuid.UUID = env["cust_id"]  # type: ignore[assignment]
        bank_id: uuid.UUID = env["bank_id"]  # type: ignore[assignment]
        exp_id: uuid.UUID = env["exp_id"]  # type: ignore[assignment]
        grni_id: uuid.UUID | None = env["grni_id"]  # type: ignore[assignment]
        today: date = env["today"]  # type: ignore[assignment]

        async def _run_ordered_pair(
            first_lock_sql: str,
            first_params: dict[str, object],
            first_coro_fn: object,
            second_coro_fn: object,
        ) -> tuple[str, str]:
            async with factory() as obs:
                base_wait = int(
                    (await obs.scalar(text("SELECT count(*) FROM pg_locks WHERE NOT granted"))) or 0
                )
            holder = await engine.connect()
            tx = await holder.begin()
            await holder.execute(
                text("SELECT set_config('app.current_tenant_id', :tid, true)"),
                {"tid": str(org_id)},
            )
            locked = await holder.scalar(text(first_lock_sql), first_params)
            assert locked is not None, f"Holder failed to lock row for {first_lock_sql}"
            t2 = asyncio.create_task(second_coro_fn())  # type: ignore[operator]
            try:
                await _wait_for_pg_lock_waiter(factory, baseline_waiting=base_wait)
            finally:
                await tx.rollback()
                await holder.close()
            r1 = await first_coro_fn()  # type: ignore[operator]
            r2 = await t2
            return r1, r2

        executed = 0
        for flip in (False, True):
            for i in range(_RACE_ITERATIONS):
                # 1. Concurrent payments against last billable balance (two 60.00 against 100.00)
                b1, _, _ = await _post_bill_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    sup_id=sup_id,
                    exp_id=exp_id,
                    bill_date=today,
                    amt=Decimal("100.00"),
                )
                p1a, v1a, _ = await _post_sup_pay_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    checker=checker,
                    sup_id=sup_id,
                    bank_id=bank_id,
                    eff_date=today,
                    gross="60.00",
                )
                p1b, v1b, _ = await _post_sup_pay_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    checker=checker,
                    sup_id=sup_id,
                    bank_id=bank_id,
                    eff_date=today,
                    gross="60.00",
                )

                async def _s1a(
                    _p: uuid.UUID = p1a, _v: int = v1a, _b: uuid.UUID = b1
                ) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await allocate_supplier_payment(
                                db,
                                principal=checker,
                                payment_id=_p,
                                payload=SupplierPaymentAllocateRequest(
                                    expected_version=_v,
                                    effective_date=today,
                                    allocations=[
                                        SupplierPaymentAllocationInput(bill_id=_b, amount="60.00")
                                    ],
                                ),
                                idempotency_key=f"s1a-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                async def _s1b(
                    _p: uuid.UUID = p1b, _v: int = v1b, _b: uuid.UUID = b1
                ) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await allocate_supplier_payment(
                                db,
                                principal=checker,
                                payment_id=_p,
                                payload=SupplierPaymentAllocateRequest(
                                    expected_version=_v,
                                    effective_date=today,
                                    allocations=[
                                        SupplierPaymentAllocationInput(bill_id=_b, amount="60.00")
                                    ],
                                ),
                                idempotency_key=f"s1b-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                r1 = await _run_ordered_pair(
                    "SELECT id FROM ap_bills WHERE id = :id FOR UPDATE",
                    {"id": b1},
                    _s1b if flip else _s1a,
                    _s1a if flip else _s1b,
                )
                assert sorted(r1) == ["err", "ok"], f"s1 iter={i} flip={flip} r={r1}"
                executed += 1

                # 2. Concurrent supplier advance allocation from same 100.00 advance
                b2a, _, _ = await _post_bill_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    sup_id=sup_id,
                    exp_id=exp_id,
                    bill_date=today,
                    amt=Decimal("80.00"),
                )
                b2b, _, _ = await _post_bill_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    sup_id=sup_id,
                    exp_id=exp_id,
                    bill_date=today,
                    amt=Decimal("80.00"),
                )
                p2, v2, _ = await _post_sup_pay_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    checker=checker,
                    sup_id=sup_id,
                    bank_id=bank_id,
                    eff_date=today,
                    gross="100.00",
                )

                async def _s2a(_p: uuid.UUID = p2, _v: int = v2, _b: uuid.UUID = b2a) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await allocate_supplier_payment(
                                db,
                                principal=checker,
                                payment_id=_p,
                                payload=SupplierPaymentAllocateRequest(
                                    expected_version=_v,
                                    effective_date=today,
                                    allocations=[
                                        SupplierPaymentAllocationInput(bill_id=_b, amount="80.00")
                                    ],
                                ),
                                idempotency_key=f"s2a-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                async def _s2b(_p: uuid.UUID = p2, _v: int = v2, _b: uuid.UUID = b2b) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await allocate_supplier_payment(
                                db,
                                principal=checker,
                                payment_id=_p,
                                payload=SupplierPaymentAllocateRequest(
                                    expected_version=_v,
                                    effective_date=today,
                                    allocations=[
                                        SupplierPaymentAllocationInput(bill_id=_b, amount="80.00")
                                    ],
                                ),
                                idempotency_key=f"s2b-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                r2 = await _run_ordered_pair(
                    "SELECT id FROM fin_payments WHERE id = :id FOR UPDATE",
                    {"id": p2},
                    _s2b if flip else _s2a,
                    _s2a if flip else _s2b,
                )
                assert sorted(r2) == ["err", "ok"], f"s2 iter={i} flip={flip} r={r2}"
                executed += 1

                # 3. Concurrent duplicate unapplication
                b3, _, _ = await _post_bill_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    sup_id=sup_id,
                    exp_id=exp_id,
                    bill_date=today,
                    amt=Decimal("50.00"),
                )
                p3, v3, a3_ids = await _post_sup_pay_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    checker=checker,
                    sup_id=sup_id,
                    bank_id=bank_id,
                    eff_date=today,
                    gross="50.00",
                    allocs=[SupplierPaymentAllocationInput(bill_id=b3, amount="50.00")],
                )

                async def _s3(
                    _p: uuid.UUID = p3, _v: int = v3, _aid: uuid.UUID = a3_ids[0]
                ) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await unapply_supplier_payment_allocation(
                                db,
                                principal=checker,
                                payment_id=_p,
                                allocation_id=_aid,
                                payload=SupplierPaymentUnapplyRequest(
                                    expected_version=_v,
                                    effective_date=today,
                                    reason="race dup unapply",
                                ),
                                idempotency_key=f"s3-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                r3 = await _run_ordered_pair(
                    "SELECT id FROM fin_payments WHERE id = :id FOR UPDATE",
                    {"id": p3},
                    _s3,
                    _s3,
                )
                assert sorted(r3) == ["err", "ok"], f"s3 iter={i} flip={flip} r={r3}"
                executed += 1

                # 4. Allocation vs payment reversal
                b4, _, _ = await _post_bill_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    sup_id=sup_id,
                    exp_id=exp_id,
                    bill_date=today,
                    amt=Decimal("40.00"),
                )
                p4, v4, _ = await _post_sup_pay_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    checker=checker,
                    sup_id=sup_id,
                    bank_id=bank_id,
                    eff_date=today,
                    gross="40.00",
                )

                async def _s4a(_p: uuid.UUID = p4, _v: int = v4, _b: uuid.UUID = b4) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await allocate_supplier_payment(
                                db,
                                principal=checker,
                                payment_id=_p,
                                payload=SupplierPaymentAllocateRequest(
                                    expected_version=_v,
                                    effective_date=today,
                                    allocations=[
                                        SupplierPaymentAllocationInput(bill_id=_b, amount="40.00")
                                    ],
                                ),
                                idempotency_key=f"s4a-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                async def _s4r(_p: uuid.UUID = p4, _v: int = v4) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await reverse_supplier_payment(
                                db,
                                principal=checker,
                                payment_id=_p,
                                payload=SupplierPaymentReverseRequest(
                                    expected_version=_v,
                                    effective_date=today,
                                    reason="race s4 rev",
                                ),
                                idempotency_key=f"s4r-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                r4 = await _run_ordered_pair(
                    "SELECT id FROM fin_payments WHERE id = :id FOR UPDATE",
                    {"id": p4},
                    _s4r if flip else _s4a,
                    _s4a if flip else _s4r,
                )
                assert sorted(r4) == ["err", "ok"], f"s4 iter={i} flip={flip} r={r4}"
                executed += 1

                # 5. Unapplication vs payment reversal
                b5, _, _ = await _post_bill_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    sup_id=sup_id,
                    exp_id=exp_id,
                    bill_date=today,
                    amt=Decimal("60.00"),
                )
                p5, v5, a5_ids = await _post_sup_pay_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    checker=checker,
                    sup_id=sup_id,
                    bank_id=bank_id,
                    eff_date=today,
                    gross="60.00",
                    allocs=[SupplierPaymentAllocationInput(bill_id=b5, amount="40.00")],
                )

                async def _s5u(
                    _p: uuid.UUID = p5, _v: int = v5, _aid: uuid.UUID = a5_ids[0]
                ) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await unapply_supplier_payment_allocation(
                                db,
                                principal=checker,
                                payment_id=_p,
                                allocation_id=_aid,
                                payload=SupplierPaymentUnapplyRequest(
                                    expected_version=_v,
                                    effective_date=today,
                                    reason="race s5 unapply",
                                ),
                                idempotency_key=f"s5u-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                async def _s5r(_p: uuid.UUID = p5, _v: int = v5) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await reverse_supplier_payment(
                                db,
                                principal=checker,
                                payment_id=_p,
                                payload=SupplierPaymentReverseRequest(
                                    expected_version=_v,
                                    effective_date=today,
                                    reason="race s5 rev",
                                ),
                                idempotency_key=f"s5r-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                r5 = await _run_ordered_pair(
                    "SELECT id FROM fin_payments WHERE id = :id FOR UPDATE",
                    {"id": p5},
                    _s5r if flip else _s5u,
                    _s5u if flip else _s5r,
                )
                assert sorted(r5) == ["err", "ok"], f"s5 iter={i} flip={flip} r={r5}"
                executed += 1

                # 6. Payment allocation vs supplier bill void
                b6, _, bv6 = await _post_bill_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    sup_id=sup_id,
                    exp_id=exp_id,
                    bill_date=today,
                    amt=Decimal("70.00"),
                )
                p6, v6, _ = await _post_sup_pay_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    checker=checker,
                    sup_id=sup_id,
                    bank_id=bank_id,
                    eff_date=today,
                    gross="70.00",
                )

                async def _s6a(_p: uuid.UUID = p6, _v: int = v6, _b: uuid.UUID = b6) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await allocate_supplier_payment(
                                db,
                                principal=checker,
                                payment_id=_p,
                                payload=SupplierPaymentAllocateRequest(
                                    expected_version=_v,
                                    effective_date=today,
                                    allocations=[
                                        SupplierPaymentAllocationInput(bill_id=_b, amount="70.00")
                                    ],
                                ),
                                idempotency_key=f"s6a-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                async def _s6v(_b: uuid.UUID = b6, _bv: int = bv6) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await void_bill(
                                db,
                                principal=maker,
                                bill_id=_b,
                                payload=ApVoidRequest(
                                    expected_version=_bv, void_date=today, reason="race void bill"
                                ),
                                idempotency_key=f"s6v-{uuid.uuid4().hex}",
                            )
                            await db.commit()
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                r6 = await _run_ordered_pair(
                    "SELECT id FROM ap_bills WHERE id = :id FOR UPDATE",
                    {"id": b6},
                    _s6v if flip else _s6a,
                    _s6a if flip else _s6v,
                )
                assert sorted(r6) == ["err", "ok"], f"s6 iter={i} flip={flip} r={r6}"
                executed += 1

                # 7. Payment allocation vs AP debit note issue (both reduce 100.00 payable by 80.00)
                b7, ln7, _ = await _post_bill_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    sup_id=sup_id,
                    exp_id=exp_id,
                    bill_date=today,
                    amt=Decimal("100.00"),
                )
                async with factory() as db:
                    await set_tenant_context(db, org_id)
                    dn = await create_ap_note(
                        db,
                        principal=maker,
                        payload=ApNoteCreate(
                            note_type=ApNoteType.DEBIT_NOTE,
                            original_bill_id=b7,
                            supplier_note_number=f"SDN-{uuid.uuid4().hex[:8].upper()}",
                            supplier_note_date=today,
                            posting_date=today,
                            reason_code=ApNoteReasonCode.PRICE_CORRECTION,
                            reason_text="race dn",
                            lines=[
                                ApNoteLineInput(
                                    original_bill_line_id=ln7,
                                    offset_account_id=exp_id,
                                    description="Race DN price reduction",
                                    quantity=Decimal("1"),
                                    unit_price=Decimal("80.00"),
                                )
                            ],
                        ),
                        idempotency_key=f"s7dnc-{uuid.uuid4().hex}",
                    )
                    await db.commit()
                p7, v7, _ = await _post_sup_pay_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    checker=checker,
                    sup_id=sup_id,
                    bank_id=bank_id,
                    eff_date=today,
                    gross="80.00",
                )

                async def _s7a(_p: uuid.UUID = p7, _v: int = v7, _b: uuid.UUID = b7) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await allocate_supplier_payment(
                                db,
                                principal=checker,
                                payment_id=_p,
                                payload=SupplierPaymentAllocateRequest(
                                    expected_version=_v,
                                    effective_date=today,
                                    allocations=[
                                        SupplierPaymentAllocationInput(bill_id=_b, amount="80.00")
                                    ],
                                ),
                                idempotency_key=f"s7a-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                async def _s7n(_nid: uuid.UUID = dn.id, _nv: int = dn.version) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await post_ap_note(
                                db,
                                principal=maker,
                                note_id=_nid,
                                payload=ApPostRequest(expected_version=_nv),
                                idempotency_key=f"s7n-{uuid.uuid4().hex}",
                            )
                            await db.commit()
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                r7 = await _run_ordered_pair(
                    "SELECT id FROM ap_bills WHERE id = :id FOR UPDATE",
                    {"id": b7},
                    _s7n if flip else _s7a,
                    _s7a if flip else _s7n,
                )
                assert sorted(r7) == ["err", "ok"], f"s7 iter={i} flip={flip} r={r7}"
                executed += 1

                # 8. Customer receipt vs supplier payment claiming the same bank UTR
                shared_utr = f"XDIR-{uuid.uuid4().hex[:10].upper()}"
                async with factory() as db:
                    await set_tenant_context(db, org_id)
                    rc_d = await create_receipt_draft(
                        db,
                        principal=maker,
                        payload=ReceiptCreateRequest(
                            crm_account_id=cust_id,
                            payment_account_id=bank_id,
                            effective_date=today,
                            method="bank_transfer",
                            gross_amount="33.00",
                            canonical_transaction_id=shared_utr,
                        ),
                        idempotency_key=f"s8rc-{uuid.uuid4().hex}",
                    )
                    await set_tenant_context(db, org_id)
                    rc_s = await submit_receipt(
                        db,
                        principal=maker,
                        receipt_id=rc_d.id,
                        payload=ReceiptVersionActionRequest(expected_version=rc_d.version),
                        idempotency_key=f"s8rs-{uuid.uuid4().hex}",
                    )
                async with factory() as db:
                    await set_tenant_context(db, org_id)
                    sp_d = await create_supplier_payment_draft(
                        db,
                        principal=maker,
                        payload=SupplierPaymentCreateRequest(
                            supplier_id=sup_id,
                            payment_account_id=bank_id,
                            effective_date=today,
                            method="bank_transfer",
                            gross_amount="33.00",
                            canonical_transaction_id=shared_utr,
                        ),
                        idempotency_key=f"s8sc-{uuid.uuid4().hex}",
                    )
                    await set_tenant_context(db, org_id)
                    sp_s = await submit_supplier_payment(
                        db,
                        principal=maker,
                        payment_id=sp_d.id,
                        payload=SupplierPaymentVersionActionRequest(expected_version=sp_d.version),
                        idempotency_key=f"s8ss-{uuid.uuid4().hex}",
                    )

                async def _s8_rc(_pid: uuid.UUID = rc_s.id, _v: int = rc_s.version) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await post_receipt(
                                db,
                                principal=checker,
                                receipt_id=_pid,
                                payload=ReceiptPostRequest(
                                    expected_version=_v, confirm_unallocated_advance=True
                                ),
                                idempotency_key=f"s8rp-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                async def _s8_sp(_pid: uuid.UUID = sp_s.id, _v: int = sp_s.version) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await post_supplier_payment(
                                db,
                                principal=checker,
                                payment_id=_pid,
                                payload=SupplierPaymentPostRequest(
                                    expected_version=_v, confirm_unallocated_advance=True
                                ),
                                idempotency_key=f"s8sp-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                r8 = await _run_ordered_pair(
                    "SELECT id FROM fin_payment_accounts WHERE id = :id FOR UPDATE",
                    {"id": bank_id},
                    _s8_sp if flip else _s8_rc,
                    _s8_rc if flip else _s8_sp,
                )
                assert sorted(r8) == ["err", "ok"], f"s8 iter={i} flip={flip} r={r8}"
                executed += 1

        assert executed == 8 * 2 * _RACE_ITERATIONS

        # Reconcile from fresh session: exact 0.00 variance, GRNI untouched
        async with factory() as fresh:
            await set_tenant_context(fresh, org_id)
            ap_r = await get_ap_control_reconciliation(fresh, principal=maker, as_of_date=today)
            sa_r = await get_supplier_advances_reconciliation(
                fresh, principal=maker, as_of_date=today
            )
            assert ap_r.variance == Decimal("0.00") and ap_r.is_reconciled is True
            assert sa_r.variance == "0.00" and sa_r.is_reconciled is True
            if grni_id is not None:
                grni_net = await fresh.scalar(
                    select(
                        func.coalesce(
                            func.sum(FinJournalLine.debit_amount - FinJournalLine.credit_amount), 0
                        )
                    ).where(
                        FinJournalLine.tenant_id == org_id,
                        FinJournalLine.account_id == grni_id,
                    )
                )
                assert Decimal(str(grni_net or 0)) == Decimal("0.00")
            # Confirm permanent bank claims exist for winning direction
            claims = int(
                (
                    await fresh.scalar(
                        select(func.count())
                        .select_from(FinBankMovement)
                        .where(FinBankMovement.tenant_id == org_id)
                    )
                )
                or 0
            )
            assert claims >= 2 * _RACE_ITERATIONS
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_b8_b10_api_durable_replay_disabled_orgs_audit_and_csv() -> None:
    """Verify HTTP routes: disabled-org gating, durable replay, revoked 403, audit & CSV."""
    engine = create_async_engine(get_settings().sqlalchemy_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        env_a = await _bootstrap_org(
            factory, slug_prefix="spapi-a", activate_sup=True, activate_rcpt=False
        )
        env_b = await _bootstrap_org(
            factory, slug_prefix="spapi-b", activate_sup=False, activate_rcpt=True
        )
        org_a: uuid.UUID = env_a["org_id"]  # type: ignore[assignment]
        org_b: uuid.UUID = env_b["org_id"]  # type: ignore[assignment]
        maker_a: TenantPrincipalContext = env_a["maker"]  # type: ignore[assignment]
        checker_a: TenantPrincipalContext = env_a["checker"]  # type: ignore[assignment]
        maker_b: TenantPrincipalContext = env_b["maker"]  # type: ignore[assignment]
        sup_a: uuid.UUID = env_a["sup_id"]  # type: ignore[assignment]
        sup_b: uuid.UUID = env_b["sup_id"]  # type: ignore[assignment]
        bank_a: uuid.UUID = env_a["bank_id"]  # type: ignore[assignment]
        bank_b: uuid.UUID = env_b["bank_id"]  # type: ignore[assignment]
        today_s = env_a["today"].isoformat()  # type: ignore[attr-defined]

        active_org = org_a
        active_principal = maker_a
        app = create_app()

        async def _override_db() -> object:
            async with factory() as s:
                await set_tenant_context(s, active_org)
                yield s

        async def _override_org() -> TenantPrincipalContext:
            return active_principal

        async def _noop_csrf() -> None:
            return None

        app.dependency_overrides[get_db_session] = _override_db
        app.dependency_overrides[require_active_organization] = _override_org
        app.dependency_overrides[require_csrf_protection] = _noop_csrf

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Org B (supplier_payments disabled, receipts enabled) MUST reject SP create
            active_org, active_principal = org_b, maker_b
            r_dis = await client.post(
                "/api/v1/finance/supplier-payments",
                headers={"Idempotency-Key": f"dis-{uuid.uuid4().hex}"},
                json={
                    "supplier_id": str(sup_b),
                    "payment_account_id": str(bank_b),
                    "effective_date": today_s,
                    "method": "bank_transfer",
                    "gross_amount": "10.00",
                    "canonical_transaction_id": f"DIS-{uuid.uuid4().hex[:6]}",
                },
            )
            assert r_dis.status_code == 409, r_dis.text

            # Org A (supplier_payments enabled, receipts disabled) creates & posts SP
            active_org, active_principal = org_a, maker_a
            rc_dis = await client.post(
                "/api/v1/finance/receipts",
                headers={"Idempotency-Key": f"rdis-{uuid.uuid4().hex}"},
                json={
                    "crm_account_id": str(env_a["cust_id"]),
                    "payment_account_id": str(bank_a),
                    "effective_date": today_s,
                    "method": "bank_transfer",
                    "gross_amount": "10.00",
                    "canonical_transaction_id": f"RDIS-{uuid.uuid4().hex[:6]}",
                },
            )
            assert rc_dis.status_code == 409, rc_dis.text

            c_key = f"sp-hc-{uuid.uuid4().hex}"
            r_c = await client.post(
                "/api/v1/finance/supplier-payments",
                headers={"Idempotency-Key": c_key},
                json={
                    "supplier_id": str(sup_a),
                    "payment_account_id": str(bank_a),
                    "effective_date": today_s,
                    "method": "bank_transfer",
                    "gross_amount": "85.00",
                    "canonical_transaction_id": f"API-UTR-{uuid.uuid4().hex[:6]}",
                    "cash_voucher_no": "=SUM(A1:A2)",
                },
            )
            assert r_c.status_code == 201, r_c.text
            d = r_c.json()
            r_s = await client.post(
                f"/api/v1/finance/supplier-payments/{d['id']}/submit",
                headers={"Idempotency-Key": f"sp-hs-{uuid.uuid4().hex}"},
                json={"expected_version": d["version"]},
            )
            assert r_s.status_code == 200
            s = r_s.json()

            active_principal = checker_a
            p_key = f"sp-hp-{uuid.uuid4().hex}"
            p_body = {"expected_version": s["version"], "confirm_unallocated_advance": True}
            r_p1 = await client.post(
                f"/api/v1/finance/supplier-payments/{d['id']}/post",
                headers={"Idempotency-Key": p_key},
                json=p_body,
            )
            assert r_p1.status_code == 200, r_p1.text

            # Wipe idempotency_keys to simulate TTL expiry / lost response after commit
            async with factory.begin() as db:
                await set_tenant_context(db, org_a)
                await db.execute(delete(IdempotencyKey).where(IdempotencyKey.tenant_id == org_a))

            # Same key + same payload -> 200 exact replay
            r_p2 = await client.post(
                f"/api/v1/finance/supplier-payments/{d['id']}/post",
                headers={"Idempotency-Key": p_key},
                json=p_body,
            )
            assert r_p2.status_code == 200
            assert r_p2.json()["payment_number"] == r_p1.json()["payment_number"]

            # Same key + changed payload -> 409/422
            r_p_bad = await client.post(
                f"/api/v1/finance/supplier-payments/{d['id']}/post",
                headers={"Idempotency-Key": p_key},
                json={"expected_version": s["version"], "confirm_unallocated_advance": False},
            )
            assert r_p_bad.status_code in (409, 422), r_p_bad.text

            # Revoked permission -> 403 even on replay
            active_principal = TenantPrincipalContext(
                user_id=checker_a.user_id,
                email=checker_a.email,
                session_id=checker_a.session_id,
                active_organization_id=org_a,
                membership_id=checker_a.membership_id,
                permissions=frozenset(),
            )
            r_p_403 = await client.post(
                f"/api/v1/finance/supplier-payments/{d['id']}/post",
                headers={"Idempotency-Key": p_key},
                json=p_body,
            )
            assert r_p_403.status_code == 403

            # CSV export: 403 without export permission, escaped formula & isolated when allowed
            r_csv_403 = await client.get("/api/v1/finance/supplier-payments/export")
            assert r_csv_403.status_code == 403
            active_principal = maker_a
            r_csv = await client.get("/api/v1/finance/supplier-payments/export")
            assert r_csv.status_code == 200
            assert r_p1.json()["payment_number"] in r_csv.text
            assert "'=SUM(A1:A2)" in r_csv.text
            active_org, active_principal = org_b, maker_b
            r_csv_b = await client.get("/api/v1/finance/supplier-payments/export")
            assert r_csv_b.status_code == 200
            assert r_p1.json()["payment_number"] not in r_csv_b.text

        # Audit rows persisted in a NEW DB session
        async with factory() as fresh:
            await set_tenant_context(fresh, org_a)
            aud_cnt = int(
                (
                    await fresh.scalar(
                        select(func.count())
                        .select_from(AuditLog)
                        .where(
                            AuditLog.tenant_id == org_a,
                            AuditLog.action.like("finance.supplier_payment%"),
                        )
                    )
                )
                or 0
            )
            assert aud_cnt >= 4
            exp_aud = await fresh.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(
                    AuditLog.tenant_id == org_a,
                    AuditLog.action == "finance.supplier_payments.exported",
                )
            )
            assert int(exp_aud or 0) == 1
            pay_cnt = int(
                (
                    await fresh.scalar(
                        select(func.count())
                        .select_from(FinPayment)
                        .where(
                            FinPayment.tenant_id == org_a,
                            FinPayment.direction == PaymentDirection.SUPPLIER_PAYMENT.value,
                        )
                    )
                )
                or 0
            )
            assert pay_cnt == 1
    finally:
        await close_redis_client()
        await engine.dispose()


@pytest.mark.asyncio
async def test_b8_ap_credit_note_void_vs_payment_alloc_both_orderings_20x() -> None:
    """Deterministic pg_locks races: AP credit note void vs payment allocation (2 x 20 = 40)."""
    engine = create_async_engine(get_settings().sqlalchemy_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        env = await _bootstrap_org(factory, slug_prefix="b8cnv")
        org_id: uuid.UUID = env["org_id"]  # type: ignore[assignment]
        maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
        checker: TenantPrincipalContext = env["checker"]  # type: ignore[assignment]
        sup_id: uuid.UUID = env["sup_id"]  # type: ignore[assignment]
        bank_id: uuid.UUID = env["bank_id"]  # type: ignore[assignment]
        exp_id: uuid.UUID = env["exp_id"]  # type: ignore[assignment]
        today: date = env["today"]  # type: ignore[assignment]

        executed = 0
        for flip in (False, True):
            for i in range(_RACE_ITERATIONS):
                # Bill 100.00 + posted Credit Note +80.00 = 180.00 total payable
                bill_id, ln_id, _ = await _post_bill_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    sup_id=sup_id,
                    exp_id=exp_id,
                    bill_date=today,
                    amt=Decimal("100.00"),
                )
                async with factory() as db:
                    await set_tenant_context(db, org_id)
                    cn = await create_ap_note(
                        db,
                        principal=maker,
                        payload=ApNoteCreate(
                            note_type=ApNoteType.CREDIT_NOTE,
                            original_bill_id=bill_id,
                            supplier_note_number=f"SCN-{uuid.uuid4().hex[:8].upper()}",
                            supplier_note_date=today,
                            posting_date=today,
                            reason_code=ApNoteReasonCode.ADDITIONAL_CHARGE,
                            reason_text="race cn void",
                            lines=[
                                ApNoteLineInput(
                                    original_bill_line_id=ln_id,
                                    offset_account_id=exp_id,
                                    description="Extra charge",
                                    quantity=Decimal("1"),
                                    unit_price=Decimal("80.00"),
                                )
                            ],
                        ),
                        idempotency_key=f"cnv-c-{uuid.uuid4().hex}",
                    )
                    await db.commit()
                    await set_tenant_context(db, org_id)
                    cnp = await post_ap_note(
                        db,
                        principal=checker,
                        note_id=cn.id,
                        payload=ApPostRequest(expected_version=cn.version),
                        idempotency_key=f"cnv-p-{uuid.uuid4().hex}",
                    )
                    await db.commit()

                # Allocation wants 120.00 (valid if CN stands at 180, invalid if CN voided to 100)
                pay_id, pver, _ = await _post_sup_pay_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    checker=checker,
                    sup_id=sup_id,
                    bank_id=bank_id,
                    eff_date=today,
                    gross="120.00",
                )

                async def _do_void_cn(_nid: uuid.UUID = cnp.id, _nv: int = cnp.version) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await void_ap_note(
                                db,
                                principal=checker,
                                note_id=_nid,
                                payload=ApVoidRequest(
                                    expected_version=_nv, void_date=today, reason="race void cn"
                                ),
                                idempotency_key=f"cnv-v-{uuid.uuid4().hex}",
                            )
                            await db.commit()
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                async def _do_alloc_120(
                    _pid: uuid.UUID = pay_id,
                    _pv: int = pver,
                    _bid: uuid.UUID = bill_id,
                ) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await allocate_supplier_payment(
                                db,
                                principal=checker,
                                payment_id=_pid,
                                payload=SupplierPaymentAllocateRequest(
                                    expected_version=_pv,
                                    effective_date=today,
                                    allocations=[
                                        SupplierPaymentAllocationInput(
                                            bill_id=_bid, amount="120.00"
                                        )
                                    ],
                                ),
                                idempotency_key=f"cnv-a-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                async with factory() as obs:
                    base_wait = int(
                        (await obs.scalar(text("SELECT count(*) FROM pg_locks WHERE NOT granted")))
                        or 0
                    )
                holder = await engine.connect()
                tx = await holder.begin()
                await holder.execute(
                    text("SELECT set_config('app.current_tenant_id', :tid, true)"),
                    {"tid": str(org_id)},
                )
                locked = await holder.scalar(
                    text("SELECT id FROM ap_bills WHERE id = :id FOR UPDATE"), {"id": bill_id}
                )
                assert locked is not None
                t2 = asyncio.create_task(_do_alloc_120() if flip else _do_void_cn())
                try:
                    await _wait_for_pg_lock_waiter(factory, baseline_waiting=base_wait)
                finally:
                    await tx.rollback()
                    await holder.close()
                r1 = await (_do_void_cn() if flip else _do_alloc_120())
                r2 = await t2
                assert sorted((r1, r2)) == ["err", "ok"], f"cnv iter={i} flip={flip} r={(r1, r2)}"
                executed += 1

        assert executed == 2 * _RACE_ITERATIONS
        async with factory() as fresh:
            await set_tenant_context(fresh, org_id)
            ap_r = await get_ap_control_reconciliation(fresh, principal=maker, as_of_date=today)
            sa_r = await get_supplier_advances_reconciliation(
                fresh, principal=maker, as_of_date=today
            )
            assert ap_r.variance == Decimal("0.00") and ap_r.is_reconciled is True
            assert sa_r.variance == "0.00" and sa_r.is_reconciled is True
    finally:
        await close_redis_client()
        await engine.dispose()


@pytest.mark.asyncio
async def test_shared_payment_account_rbac_and_direction_isolation() -> None:
    """Verify read-only, receipt-only, and supplier-payment-only RBAC on shared endpoints."""
    engine = create_async_engine(get_settings().sqlalchemy_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        env = await _bootstrap_org(factory, slug_prefix="pa-rbac")
        org_id: uuid.UUID = env["org_id"]  # type: ignore[assignment]
        maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
        bank_id: uuid.UUID = env["bank_id"]  # type: ignore[assignment]
        today: date = env["today"]  # type: ignore[assignment]

        async with factory() as db:
            await set_tenant_context(db, org_id)
            accts = (await list_accounts(db, principal=maker, limit=200)).items
            cash_gl_id = next(a.id for a in accts if a.code == "1110")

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

        def _ctx(perms: frozenset[str]) -> TenantPrincipalContext:
            return TenantPrincipalContext(
                user_id=maker.user_id,
                email=maker.email,
                session_id=maker.session_id,
                active_organization_id=org_id,
                membership_id=maker.membership_id,
                permissions=perms,
            )

        create_body = {
            "gl_account_id": str(cash_gl_id),
            "account_kind": "cash",
            "code": f"CSH-{uuid.uuid4().hex[:4].upper()}",
            "name": "Petty Cash",
            "method_allowlist": ["cash"],
            "effective_from": date(today.year, 1, 1).isoformat(),
        }
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Read-only supplier payment user: GET 200, POST 403, PATCH 403, receipts GET 403
            active_principal = _ctx(frozenset({"finance:supplier_payments:read"}))
            assert (await client.get("/api/v1/finance/payment-accounts")).status_code == 200
            assert (
                await client.post(
                    "/api/v1/finance/payment-accounts",
                    headers={"Idempotency-Key": f"ro-{uuid.uuid4().hex}"},
                    json=create_body,
                )
            ).status_code == 403
            assert (
                await client.patch(
                    f"/api/v1/finance/payment-accounts/{bank_id}",
                    json={"expected_version": 1, "is_active": False},
                )
            ).status_code == 403
            assert (await client.get("/api/v1/finance/receipts")).status_code == 403

            # Receipt-only user: GET payment-accounts 200, GET supplier-payments 403
            active_principal = _ctx(
                frozenset({"finance:receipts:read", "finance:receipts:manage_settings"})
            )
            assert (await client.get("/api/v1/finance/payment-accounts")).status_code == 200
            assert (await client.get("/api/v1/finance/supplier-payments")).status_code == 403
            assert (
                await client.get("/api/v1/finance/supplier-payments/settings")
            ).status_code == 403

            # Supplier-payment-only settings manager: can create cash account, cannot read receipts
            active_principal = _ctx(
                frozenset(
                    {
                        "finance:supplier_payments:read",
                        "finance:supplier_payments:manage_settings",
                    }
                )
            )
            r_ok = await client.post(
                "/api/v1/finance/payment-accounts",
                headers={"Idempotency-Key": f"sp-{uuid.uuid4().hex}"},
                json=create_body,
            )
            assert r_ok.status_code == 201, r_ok.text
            assert (await client.get("/api/v1/finance/receipts")).status_code == 403
    finally:
        await close_redis_client()
        await engine.dispose()
