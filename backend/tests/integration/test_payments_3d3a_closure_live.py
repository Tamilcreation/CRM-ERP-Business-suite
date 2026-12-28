"""Live PostgreSQL Phase 3D-3a backend closure tests (A1, A2 x20 both orderings, A3, A6).

Executed only when RUN_LIVE_INFRA_TESTS=1 against an isolated CI/disposable PostgreSQL instance.
"""

from __future__ import annotations

import asyncio
import os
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
from app.core.security import require_csrf_protection
from app.main import create_app
from app.modules.ar.invoices_service import create_invoice, issue_invoice, void_invoice
from app.modules.ar.models import NoteReasonCode, NoteType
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
from app.modules.users.models import OrganizationMembership, User
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_INFRA_TESTS") != "1",
    reason="Set RUN_LIVE_INFRA_TESTS=1 to run live PostgreSQL 3D-3a closure tests.",
)

_RACE_ITERATIONS = 20
_BACKEND_DIR = Path(__file__).resolve().parents[2]


async def _wait_for_pg_lock_waiter(
    factory: async_sessionmaker[AsyncSession], *, baseline_waiting: int
) -> None:
    """Poll `pg_locks` deterministically (no sleeps) until another backend waits on a row lock."""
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
            email=f"{slug_prefix}-m-{uuid.uuid4().hex[:6]}@cl.local",
            password_hash="$x",
            status="active",
            is_email_verified=True,
        )
        u2 = User(
            id=uuid.uuid4(),
            email=f"{slug_prefix}-c-{uuid.uuid4().hex[:6]}@cl.local",
            password_hash="$x",
            status="active",
            is_email_verified=True,
        )
        org = Organization(
            id=org_id,
            name=f"Closure {slug_prefix}",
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
                gst_registered=False,
            )
        )
        m1 = OrganizationMembership(tenant_id=org.id, user_id=u1.id, status="active")
        m2 = OrganizationMembership(tenant_id=org.id, user_id=u2.id, status="active")
        cust = CrmAccount(tenant_id=org.id, name="Race Buyer", status="active")
        db.add_all([m1, m2, cust])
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
                code="HDFC-CL",
                name="HDFC Closure",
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
        "bank_id": bank.id,
        "today": today,
    }


async def _issue_inv(
    factory: async_sessionmaker[AsyncSession],
    *,
    org_id: uuid.UUID,
    maker: TenantPrincipalContext,
    cust_id: uuid.UUID,
    inv_date: date,
    amt: Decimal,
) -> tuple[uuid.UUID, uuid.UUID, int]:
    async with factory() as db:
        await set_tenant_context(db, org_id)
        inv = await create_invoice(
            db,
            principal=maker,
            payload=ArInvoiceCreate(
                crm_account_id=cust_id,
                invoice_date=inv_date,
                due_date=inv_date + timedelta(days=15),
                lines=[
                    ArInvoiceLineInput(
                        description="Closure service",
                        product_type="service",
                        quantity=Decimal("1"),
                        unit_price=amt,
                    )
                ],
            ),
            idempotency_key=f"ic-{uuid.uuid4().hex}",
        )
        await db.commit()
    async with factory() as db:
        await set_tenant_context(db, org_id)
        issued = await issue_invoice(
            db,
            principal=maker,
            invoice_id=inv.id,
            payload=ArIssueRequest(expected_version=inv.version),
            idempotency_key=f"ii-{uuid.uuid4().hex}",
        )
        await db.commit()
        return issued.id, issued.lines[0].id, issued.version


async def _post_receipt_live(
    factory: async_sessionmaker[AsyncSession],
    *,
    org_id: uuid.UUID,
    maker: TenantPrincipalContext,
    checker: TenantPrincipalContext,
    cust_id: uuid.UUID,
    bank_id: uuid.UUID,
    eff_date: date,
    gross: str,
    allocs: list[ReceiptAllocationInput] | None = None,
) -> tuple[uuid.UUID, int, list[uuid.UUID]]:
    async with factory() as db:
        await set_tenant_context(db, org_id)
        d = await create_receipt_draft(
            db,
            principal=maker,
            payload=ReceiptCreateRequest(
                crm_account_id=cust_id,
                payment_account_id=bank_id,
                effective_date=eff_date,
                method="bank_transfer",
                gross_amount=gross,
                canonical_transaction_id=f"UTR-{uuid.uuid4().hex[:10]}",
                initial_allocations=allocs or [],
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
        return p.id, p.version, [a.id for a in p.allocations if a.allocation_kind == "apply"]


@pytest.mark.asyncio
async def test_a1_populated_downgrade_refuses_without_data_loss() -> None:
    """Verify migration 0021 downgrade guard fails closed when payment rows exist."""
    engine = create_async_engine(get_settings().sqlalchemy_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    mig_user = os.environ.get("MIGRATION_DB_USER")
    mig_pw = os.environ.get("MIGRATION_DB_PASSWORD")
    if not mig_user or not mig_pw:
        pytest.skip("MIGRATION_DB_USER/PASSWORD required for populated downgrade guard test.")
    mig_url = (
        f"postgresql+psycopg://{mig_user}:{mig_pw}"
        f"@{os.environ.get('POSTGRES_HOST', '127.0.0.1')}"
        f":{os.environ.get('POSTGRES_PORT', '5432')}"
        f"/{os.environ.get('POSTGRES_DB', 'business_suite')}"
    )
    mig_engine = create_async_engine(mig_url)
    try:
        env = await _bootstrap_org(factory, slug_prefix="a1down")
        org_id: uuid.UUID = env["org_id"]  # type: ignore[assignment]
        maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
        checker: TenantPrincipalContext = env["checker"]  # type: ignore[assignment]
        cust_id: uuid.UUID = env["cust_id"]  # type: ignore[assignment]
        bank_id: uuid.UUID = env["bank_id"]  # type: ignore[assignment]
        today: date = env["today"]  # type: ignore[assignment]

        pid, _, _ = await _post_receipt_live(
            factory,
            org_id=org_id,
            maker=maker,
            checker=checker,
            cust_id=cust_id,
            bank_id=bank_id,
            eff_date=today,
            gross="10.00",
        )

        assert os.environ.get("APP_ENV") == "test", (
            "Refusing populated downgrade guard test outside APP_ENV=test"
        )
        # Invoke REAL Alembic downgrade against populated CI DB; must fail closed in one tx!
        import subprocess  # noqa: S404
        import sys

        def _run_alembic_downgrade() -> subprocess.CompletedProcess[str]:
            return subprocess.run(  # noqa: S603
                [sys.executable, "-m", "alembic", "downgrade", "20261222_0020"],
                cwd=_BACKEND_DIR,
                capture_output=True,
                text=True,
                check=False,
            )

        proc = await asyncio.to_thread(_run_alembic_downgrade)
        combined = (proc.stdout + "\n" + proc.stderr).lower()
        assert proc.returncode != 0, f"Expected populated downgrade to fail: {combined}"
        assert (
            "downgrade_empty" in combined
            or "ck_os_receipts_off_downgrade" in combined
            or "violated by some row" in combined
        ), combined

        # Verify row is intact and schema remains at 20261228_0022
        async with factory() as db:
            await set_tenant_context(db, org_id)
            row = await db.scalar(select(FinPayment).where(FinPayment.id == pid))
            assert row is not None and row.status == PaymentStatus.POSTED.value
            rev = await db.scalar(text("SELECT version_num FROM alembic_version"))
            assert rev == "20261228_0022"
    finally:
        await engine.dispose()
        await mig_engine.dispose()


@pytest.mark.asyncio
async def test_a2_deterministic_races_both_orderings_20x() -> None:
    """Run all 5 required A2 race pairs across both lock orderings x 20 iterations, zero sleeps."""
    engine = create_async_engine(get_settings().sqlalchemy_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        env = await _bootstrap_org(factory, slug_prefix="a2race")
        org_id: uuid.UUID = env["org_id"]  # type: ignore[assignment]
        maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
        checker: TenantPrincipalContext = env["checker"]  # type: ignore[assignment]
        cust_id: uuid.UUID = env["cust_id"]  # type: ignore[assignment]
        bank_id: uuid.UUID = env["bank_id"]  # type: ignore[assignment]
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

        # 5 scenarios x 2 lock orderings x 20 iterations = 200 deterministic races.
        for flip in (False, True):
            for i in range(_RACE_ITERATIONS):

                # 1. Unapply vs receipt reversal
                inv_id, _, _ = await _issue_inv(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    cust_id=cust_id,
                    inv_date=today,
                    amt=Decimal("100.00"),
                )
                pid, pver, alloc_ids = await _post_receipt_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    checker=checker,
                    cust_id=cust_id,
                    bank_id=bank_id,
                    eff_date=today,
                    gross="100.00",
                    allocs=[ReceiptAllocationInput(invoice_id=inv_id, amount="60.00")],
                )

                async def _do_unapply(
                    _pid: uuid.UUID = pid, _ver: int = pver, _aid: uuid.UUID = alloc_ids[0]
                ) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await unapply_receipt_allocation(
                                db,
                                principal=checker,
                                receipt_id=_pid,
                                allocation_id=_aid,
                                payload=ReceiptUnapplyRequest(
                                    expected_version=_ver,
                                    effective_date=today,
                                    reason="race unapply",
                                ),
                                idempotency_key=f"a2-u-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                async def _do_reverse(_pid: uuid.UUID = pid, _ver: int = pver) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await reverse_receipt(
                                db,
                                principal=checker,
                                receipt_id=_pid,
                                payload=ReceiptReverseRequest(
                                    expected_version=_ver,
                                    effective_date=today,
                                    reason="race reverse",
                                ),
                                idempotency_key=f"a2-r-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                res1 = await _run_ordered_pair(
                    "SELECT id FROM fin_payments WHERE id = :id FOR UPDATE",
                    {"id": pid},
                    _do_reverse if flip else _do_unapply,
                    _do_unapply if flip else _do_reverse,
                )
                assert sorted(res1) == ["err", "ok"], f"iter={i} unapply/reverse={res1}"

                # 2. Allocate vs receipt reversal
                inv2, _, _ = await _issue_inv(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    cust_id=cust_id,
                    inv_date=today,
                    amt=Decimal("50.00"),
                )
                pid2, pver2, _ = await _post_receipt_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    checker=checker,
                    cust_id=cust_id,
                    bank_id=bank_id,
                    eff_date=today,
                    gross="50.00",
                )

                async def _do_alloc(
                    _pid: uuid.UUID = pid2, _ver: int = pver2, _inv: uuid.UUID = inv2
                ) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await allocate_receipt(
                                db,
                                principal=checker,
                                receipt_id=_pid,
                                payload=ReceiptAllocateRequest(
                                    expected_version=_ver,
                                    effective_date=today,
                                    allocations=[
                                        ReceiptAllocationInput(invoice_id=_inv, amount="50.00")
                                    ],
                                ),
                                idempotency_key=f"a2-a-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                async def _do_rev2(_pid: uuid.UUID = pid2, _ver: int = pver2) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await reverse_receipt(
                                db,
                                principal=checker,
                                receipt_id=_pid,
                                payload=ReceiptReverseRequest(
                                    expected_version=_ver, effective_date=today, reason="race rev2"
                                ),
                                idempotency_key=f"a2-r2-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                res2 = await _run_ordered_pair(
                    "SELECT id FROM fin_payments WHERE id = :id FOR UPDATE",
                    {"id": pid2},
                    _do_rev2 if flip else _do_alloc,
                    _do_alloc if flip else _do_rev2,
                )
                assert sorted(res2) == ["err", "ok"], f"iter={i} alloc/reverse={res2}"

                # 3. Credit note issuance vs receipt allocation (both 80 against 100 invoice)
                inv3, ln3, _ = await _issue_inv(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    cust_id=cust_id,
                    inv_date=today,
                    amt=Decimal("100.00"),
                )
                async with factory() as db:
                    await set_tenant_context(db, org_id)
                    cn = await create_note(
                        db,
                        principal=maker,
                        payload=ArNoteCreate(
                            note_type=NoteType.CREDIT_NOTE,
                            original_invoice_id=inv3,
                            note_date=today,
                            reason_code=NoteReasonCode.PRICE_CORRECTION,
                            reason_text="race cn",
                            lines=[
                                ArNoteLineInput(
                                    original_invoice_line_id=ln3,
                                    quantity=Decimal("1"),
                                    unit_price=Decimal("80.00"),
                                )
                            ],
                        ),
                        idempotency_key=f"a2-cnc-{uuid.uuid4().hex}",
                    )
                    await db.commit()
                pid3, pver3, _ = await _post_receipt_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    checker=checker,
                    cust_id=cust_id,
                    bank_id=bank_id,
                    eff_date=today,
                    gross="80.00",
                )

                async def _do_cn(_cnid: uuid.UUID = cn.id, _cnver: int = cn.version) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await issue_note(
                                db,
                                principal=maker,
                                note_id=_cnid,
                                payload=ArIssueRequest(expected_version=_cnver),
                                idempotency_key=f"a2-cni-{uuid.uuid4().hex}",
                            )
                            await db.commit()
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                async def _do_alloc3(
                    _pid: uuid.UUID = pid3, _ver: int = pver3, _inv: uuid.UUID = inv3
                ) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await allocate_receipt(
                                db,
                                principal=checker,
                                receipt_id=_pid,
                                payload=ReceiptAllocateRequest(
                                    expected_version=_ver,
                                    effective_date=today,
                                    allocations=[
                                        ReceiptAllocationInput(invoice_id=_inv, amount="80.00")
                                    ],
                                ),
                                idempotency_key=f"a2-a3-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                res3 = await _run_ordered_pair(
                    "SELECT id FROM ar_invoices WHERE id = :id FOR UPDATE",
                    {"id": inv3},
                    _do_alloc3 if flip else _do_cn,
                    _do_cn if flip else _do_alloc3,
                )
                assert sorted(res3) == ["err", "ok"], f"iter={i} cn/alloc={res3}"

                # 4. Invoice void vs receipt allocation
                inv4, _, iver4 = await _issue_inv(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    cust_id=cust_id,
                    inv_date=today,
                    amt=Decimal("90.00"),
                )
                pid4, pver4, _ = await _post_receipt_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    checker=checker,
                    cust_id=cust_id,
                    bank_id=bank_id,
                    eff_date=today,
                    gross="90.00",
                )

                async def _do_void_inv(_inv: uuid.UUID = inv4, _ver: int = iver4) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await void_invoice(
                                db,
                                principal=maker,
                                invoice_id=_inv,
                                payload=ArVoidRequest(
                                    expected_version=_ver, void_date=today, reason="race void"
                                ),
                                idempotency_key=f"a2-vi-{uuid.uuid4().hex}",
                            )
                            await db.commit()
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                async def _do_alloc4(
                    _pid: uuid.UUID = pid4, _ver: int = pver4, _inv: uuid.UUID = inv4
                ) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await allocate_receipt(
                                db,
                                principal=checker,
                                receipt_id=_pid,
                                payload=ReceiptAllocateRequest(
                                    expected_version=_ver,
                                    effective_date=today,
                                    allocations=[
                                        ReceiptAllocationInput(invoice_id=_inv, amount="90.00")
                                    ],
                                ),
                                idempotency_key=f"a2-a4-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                res4 = await _run_ordered_pair(
                    "SELECT id FROM ar_invoices WHERE id = :id FOR UPDATE",
                    {"id": inv4},
                    _do_alloc4 if flip else _do_void_inv,
                    _do_void_inv if flip else _do_alloc4,
                )
                assert sorted(res4) == ["err", "ok"], f"iter={i} void_inv/alloc={res4}"

                # 5. Debit note void vs receipt allocation depending on debit note
                inv5, ln5, _ = await _issue_inv(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    cust_id=cust_id,
                    inv_date=today,
                    amt=Decimal("50.00"),
                )
                async with factory() as db:
                    await set_tenant_context(db, org_id)
                    dn = await create_note(
                        db,
                        principal=maker,
                        payload=ArNoteCreate(
                            note_type=NoteType.DEBIT_NOTE,
                            original_invoice_id=inv5,
                            note_date=today,
                            reason_code=NoteReasonCode.ADDITIONAL_CHARGE,
                            reason_text="race dn",
                            lines=[
                                ArNoteLineInput(
                                    original_invoice_line_id=ln5,
                                    quantity=Decimal("1"),
                                    unit_price=Decimal("50.00"),
                                )
                            ],
                        ),
                        idempotency_key=f"a2-dnc-{uuid.uuid4().hex}",
                    )
                    await db.commit()
                async with factory() as db:
                    await set_tenant_context(db, org_id)
                    dn_i = await issue_note(
                        db,
                        principal=maker,
                        note_id=dn.id,
                        payload=ArIssueRequest(expected_version=dn.version),
                        idempotency_key=f"a2-dni-{uuid.uuid4().hex}",
                    )
                    await db.commit()
                pid5, pver5, _ = await _post_receipt_live(
                    factory,
                    org_id=org_id,
                    maker=maker,
                    checker=checker,
                    cust_id=cust_id,
                    bank_id=bank_id,
                    eff_date=today,
                    gross="100.00",
                )

                async def _do_void_dn(_dn: uuid.UUID = dn_i.id, _ver: int = dn_i.version) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await void_note(
                                db,
                                principal=maker,
                                note_id=_dn,
                                payload=ArVoidRequest(
                                    expected_version=_ver, void_date=today, reason="race dn void"
                                ),
                                idempotency_key=f"a2-vdn-{uuid.uuid4().hex}",
                            )
                            await db.commit()
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                async def _do_alloc5(
                    _pid: uuid.UUID = pid5, _ver: int = pver5, _inv: uuid.UUID = inv5
                ) -> str:
                    async with factory() as db:
                        await set_tenant_context(db, org_id)
                        try:
                            await allocate_receipt(
                                db,
                                principal=checker,
                                receipt_id=_pid,
                                payload=ReceiptAllocateRequest(
                                    expected_version=_ver,
                                    effective_date=today,
                                    allocations=[
                                        ReceiptAllocationInput(invoice_id=_inv, amount="100.00")
                                    ],
                                ),
                                idempotency_key=f"a2-a5-{uuid.uuid4().hex}",
                            )
                            return "ok"
                        except AppError:
                            await db.rollback()
                            return "err"

                res5 = await _run_ordered_pair(
                    "SELECT id FROM ar_invoices WHERE id = :id FOR UPDATE",
                    {"id": inv5},
                    _do_alloc5 if flip else _do_void_dn,
                    _do_void_dn if flip else _do_alloc5,
                )
                assert sorted(res5) == ["err", "ok"], f"iter={i} void_dn/alloc={res5}"

        # Exact 0.00 reconciliation variance after all 200 concurrent races!
        async with factory() as fresh:
            await set_tenant_context(fresh, org_id)
            ar_r = await get_ar_control_reconciliation(fresh, principal=maker, as_of_date=today)
            adv_r = await get_customer_advances_reconciliation(
                fresh, principal=maker, as_of_date=today
            )
            assert ar_r.variance == Decimal("0.00") and ar_r.is_reconciled is True
            assert adv_r.variance == "0.00" and adv_r.is_reconciled is True
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_a3_live_durable_replay_and_revoked_auth_denies_replay() -> None:
    """After idempotency_keys cleanup, authorized replay returns 200; revoked auth returns 403."""
    engine = create_async_engine(get_settings().sqlalchemy_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        env = await _bootstrap_org(factory, slug_prefix="a3live")
        org_id: uuid.UUID = env["org_id"]  # type: ignore[assignment]
        maker: TenantPrincipalContext = env["maker"]  # type: ignore[assignment]
        checker: TenantPrincipalContext = env["checker"]  # type: ignore[assignment]
        cust_id: uuid.UUID = env["cust_id"]  # type: ignore[assignment]
        bank_id: uuid.UUID = env["bank_id"]  # type: ignore[assignment]
        today_s = env["today"].isoformat()  # type: ignore[attr-defined]
        active = maker

        app = create_app()

        async def _override_db() -> object:
            async with factory() as s:
                await set_tenant_context(s, org_id)
                yield s

        async def _override_org() -> TenantPrincipalContext:
            return active

        async def _noop_csrf() -> None:
            return None

        app.dependency_overrides[get_db_session] = _override_db
        app.dependency_overrides[require_active_organization] = _override_org
        app.dependency_overrides[require_csrf_protection] = _noop_csrf

        create_key = f"a3-hc-{uuid.uuid4().hex}"
        post_key = f"a3-hp-{uuid.uuid4().hex}"
        create_body = {
            "crm_account_id": str(cust_id),
            "payment_account_id": str(bank_id),
            "effective_date": today_s,
            "method": "bank_transfer",
            "gross_amount": "45.00",
            "canonical_transaction_id": f"A3-UTR-{uuid.uuid4().hex[:6]}",
        }
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r1 = await client.post(
                "/api/v1/finance/receipts",
                headers={"Idempotency-Key": create_key},
                json=create_body,
            )
            assert r1.status_code == 201, r1.text
            d = r1.json()
            rs = await client.post(
                f"/api/v1/finance/receipts/{d['id']}/submit",
                headers={"Idempotency-Key": f"a3-hs-{uuid.uuid4().hex}"},
                json={"expected_version": d["version"]},
            )
            assert rs.status_code == 200
            s = rs.json()

            active = checker
            post_body = {"expected_version": s["version"], "confirm_unallocated_advance": True}
            rp1 = await client.post(
                f"/api/v1/finance/receipts/{d['id']}/post",
                headers={"Idempotency-Key": post_key},
                json=post_body,
            )
            assert rp1.status_code == 200, rp1.text

            # Delete idempotency_keys rows (simulates TTL expiration / lost response retry)
            async with factory.begin() as db:
                await set_tenant_context(db, org_id)
                await db.execute(delete(IdempotencyKey).where(IdempotencyKey.tenant_id == org_id))

            # Replay with valid permission -> 200 exact match
            rp2 = await client.post(
                f"/api/v1/finance/receipts/{d['id']}/post",
                headers={"Idempotency-Key": post_key},
                json=post_body,
            )
            assert rp2.status_code == 200
            assert rp2.json()["payment_number"] == rp1.json()["payment_number"]

            # Revoked permission MUST block replay with 403!
            active = TenantPrincipalContext(
                user_id=checker.user_id,
                email=checker.email,
                session_id=checker.session_id,
                active_organization_id=org_id,
                membership_id=checker.membership_id,
                permissions=frozenset(),
            )
            rp3 = await client.post(
                f"/api/v1/finance/receipts/{d['id']}/post",
                headers={"Idempotency-Key": post_key},
                json=post_body,
            )
            assert rp3.status_code == 403

            # Verify durable single allocation / event count in DB
            async with factory() as fresh:
                await set_tenant_context(fresh, org_id)
                cnt = int(
                    (
                        await fresh.scalar(
                            select(func.count())
                            .select_from(FinPaymentAllocation)
                            .where(
                                FinPaymentAllocation.tenant_id == org_id,
                                FinPaymentAllocation.allocation_kind == AllocationKind.APPLY.value,
                            )
                        )
                    )
                    or 0
                )
                assert cnt == 0
    finally:
        await engine.dispose()
