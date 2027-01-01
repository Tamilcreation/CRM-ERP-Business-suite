"""Live PostgreSQL tests for Phase 3D-3c Historical AR & AP Aging (B5, B7, B8, B9, B10).

Executed only when RUN_LIVE_INFRA_TESTS=1 against an isolated CI/disposable PostgreSQL instance.
All runtime queries connect strictly as `app_runtime` (NOBYPASSRLS).
"""

from __future__ import annotations

import asyncio
import csv
import io
import os
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from app.core.config import get_settings
from app.core.database import get_db_session, set_tenant_context
from app.core.db_target_guard import is_target_guard_required, verify_async_connection_target
from app.core.redis import close_redis_client
from app.main import create_app
from app.modules.aging.service import (
    get_ap_aging_details,
    get_ap_aging_summary,
    get_ar_aging_details,
    get_ar_aging_summary,
)
from app.modules.ap.bills_service import create_bill, post_bill
from app.modules.ap.models import (
    ApBill,
    ApBillKind,
    ApBillStatus,
    ApCreditDebitNote,
    ApNoteReasonCode,
    ApNoteStatus,
    ApNoteType,
    ApStandaloneClassification,
)
from app.modules.ap.schemas import ApBillCreate, ApBillLineInput, ApPostRequest
from app.modules.ar.invoices_service import create_invoice, issue_invoice
from app.modules.ar.models import (
    ArCreditDebitNote,
    ArInvoice,
    InvoiceStatus,
    NoteReasonCode,
    NoteType,
)
from app.modules.ar.schemas import ArInvoiceCreate, ArInvoiceLineInput, ArIssueRequest
from app.modules.audit.models import AuditLog
from app.modules.authentication.dependencies import (
    TenantPrincipalContext,
    require_active_organization,
)
from app.modules.crm.models import CrmAccount
from app.modules.finance.coa_service import initialize_finance, list_accounts
from app.modules.finance.models import (
    FinFiscalPeriod,
    FinJournalEntry,
    FinJournalLine,
    JournalSourceModule,
)
from app.modules.finance.periods_service import create_fiscal_year
from app.modules.finance.posting_service import post_system_journal_entry
from app.modules.finance.schemas import (
    FinanceInitializeRequest,
    FiscalYearCreate,
    JournalLineInput,
)
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.payments.accounts_service import (
    activate_receipts,
    activate_supplier_payments,
    create_payment_account,
)
from app.modules.payments.models import (
    AllocationKind,
    FinPayment,
    FinPaymentAllocation,
    FinPaymentEvent,
    PaymentDirection,
    PaymentEventKind,
    PaymentStatus,
)
from app.modules.payments.receipts_service import (
    create_receipt_draft,
    post_receipt,
    reverse_receipt,
    submit_receipt,
)
from app.modules.payments.schemas import (
    PaymentAccountCreateRequest,
    ReceiptAllocationInput,
    ReceiptCreateRequest,
    ReceiptPostRequest,
    ReceiptReverseRequest,
    ReceiptsActivateRequest,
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
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_INFRA_TESTS") != "1",
    reason="Set RUN_LIVE_INFRA_TESTS=1 to run live PostgreSQL 3D-3c aging tests.",
)


async def _bootstrap_org(
    factory: async_sessionmaker[AsyncSession],
    *,
    tag: str,
    activate_payments: bool = True,
) -> dict[str, Any]:
    org_id = uuid.uuid4()
    perms = frozenset(p.code for p in ALL_PERMISSIONS)
    async with factory.begin() as db:
        if is_target_guard_required():
            await verify_async_connection_target(await db.connection(), role_kind="runtime")
        await set_tenant_context(db, org_id)
        u1 = User(
            id=uuid.uuid4(),
            email=f"ag-m-{tag}-{uuid.uuid4().hex[:6]}@live.local",
            password_hash="$x",
            status="active",
            is_email_verified=True,
        )
        u2 = User(
            id=uuid.uuid4(),
            email=f"ag-c-{tag}-{uuid.uuid4().hex[:6]}@live.local",
            password_hash="$x",
            status="active",
            is_email_verified=True,
        )
        org = Organization(
            id=org_id,
            name=f"Aging Live {tag}",
            slug=f"aging-live-{tag}-{uuid.uuid4().hex[:6]}",
            status="active",
        )
        db.add_all([u1, u2, org])
        await db.flush()
        db.add(
            OrganizationSetting(
                tenant_id=org_id,
                default_currency="INR",
                timezone="UTC",
                allow_self_issue_invoice=False,
                ap_allow_self_issue_bill=False,
            )
        )
        m1 = OrganizationMembership(tenant_id=org_id, user_id=u1.id, status="active")
        m2 = OrganizationMembership(tenant_id=org_id, user_id=u2.id, status="active")
        db.add_all([m1, m2])
        await db.flush()
        p1 = TenantPrincipalContext(
            user_id=u1.id,
            email=u1.email,
            session_id=uuid.uuid4(),
            active_organization_id=org_id,
            membership_id=m1.id,
            permissions=perms,
        )
        p2 = TenantPrincipalContext(
            user_id=u2.id,
            email=u2.email,
            session_id=uuid.uuid4(),
            active_organization_id=org_id,
            membership_id=m2.id,
            permissions=perms,
        )
        cur_year = datetime.now(UTC).date().year
        await initialize_finance(
            db,
            principal=p1,
            payload=FinanceInitializeRequest(
                functional_currency="INR",
                fiscal_year_start_month=1,
                initial_fiscal_year_start_year=cur_year - 1,
            ),
            idempotency_key=f"init-{org_id}",
        )
        await create_fiscal_year(
            db,
            principal=p1,
            payload=FiscalYearCreate(start_year=cur_year),
            idempotency_key=f"fy-{org_id}",
        )
        accts = {a.code: a.id for a in (await list_accounts(db, principal=p1, limit=100)).items}
        cust = CrmAccount(tenant_id=org_id, name=f"Cust {tag}")
        sup = ProcSupplier(
            tenant_id=org_id, code=f"S-{tag[:6].upper()}", name=f"Sup {tag}", currency="INR"
        )
        db.add_all([cust, sup])
        await db.flush()

    pay_acct_id: uuid.UUID | None = None
    if activate_payments:
        async with factory() as db:
            await set_tenant_context(db, org_id)
            pa = await create_payment_account(
                db,
                principal=p1,
                payload=PaymentAccountCreateRequest(
                    gl_account_id=accts["1120"],
                    account_kind="bank",
                    code=f"BK-{tag[:6]}",
                    name=f"Bank {tag}",
                    method_allowlist=["bank_transfer", "upi"],
                    effective_from=date(2024, 1, 1),
                ),
                idempotency_key=f"pa-{org_id}",
            )
            pay_acct_id = pa.id
        async with factory() as db:
            await set_tenant_context(db, org_id)
            await activate_receipts(
                db,
                principal=p1,
                payload=ReceiptsActivateRequest(allow_self_post=False),
                idempotency_key=f"ar-act-{org_id}",
            )
        async with factory() as db:
            await set_tenant_context(db, org_id)
            await activate_supplier_payments(
                db,
                principal=p1,
                payload=SupplierPaymentsActivateRequest(allow_self_post=False),
                idempotency_key=f"ap-act-{org_id}",
            )
    return {
        "org_id": org_id,
        "p1": p1,
        "p2": p2,
        "accts": accts,
        "cust_id": cust.id,
        "sup_id": sup.id,
        "pay_acct_id": pay_acct_id,
    }


@pytest.mark.asyncio
async def test_aging_live_rls_isolation_independent_sql_and_export_audit() -> None:
    """Verify FORCE RLS, missing tenant context, independent SQL oracle, and new-session audit."""
    url = get_settings().sqlalchemy_database_url
    engine: AsyncEngine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    today = datetime.now(UTC).date()
    due_past = today - timedelta(days=31)
    inv_date = min(today, due_past)
    try:
        await close_redis_client()
        org_a = await _bootstrap_org(factory, tag="A")
        org_b = await _bootstrap_org(factory, tag="B")

        # Seed Org A: Invoice 13275 - 10000 = 3275 open + 2100 advance;
        #             Bill 9440 - 5000 = 4440 open + 2000 advance.
        # Seed Org B: Invoice 7777 open; Bill 5555 open.
        for org, inv_amt, rcpt_amt, inv_alloc, bill_amt, sp_amt, sp_alloc in [
            (org_a, "13275.00", "12100.00", "10000.00", "9440.00", "7000.00", "5000.00"),
            (org_b, "7777.00", None, None, "5555.00", None, None),
        ]:
            oid = org["org_id"]
            async with factory.begin() as db:
                await set_tenant_context(db, oid)
                d_inv = await create_invoice(
                    db,
                    principal=org["p1"],
                    payload=ArInvoiceCreate(
                        crm_account_id=org["cust_id"],
                        invoice_date=inv_date,
                        due_date=due_past,
                        supply_type="non_gst",
                        price_mode="exclusive",
                        lines=[
                            ArInvoiceLineInput(
                                description="Live Item",
                                revenue_account_id=org["accts"]["4100"],
                                quantity=Decimal("1"),
                                unit_price=Decimal(inv_amt),
                            )
                        ],
                    ),
                    idempotency_key=f"inv-c-{oid}",
                )
                i_inv = await issue_invoice(
                    db,
                    principal=org["p2"],
                    invoice_id=d_inv.id,
                    payload=ArIssueRequest(expected_version=d_inv.version),
                    idempotency_key=f"inv-i-{oid}",
                )
                d_bill = await create_bill(
                    db,
                    principal=org["p1"],
                    payload=ApBillCreate(
                        bill_kind=ApBillKind.STANDALONE,
                        standalone_classification=ApStandaloneClassification.EXPENSE,
                        supplier_id=org["sup_id"],
                        supplier_invoice_number=f"LIVE-{oid.hex[:6]}",
                        supplier_invoice_date=inv_date,
                        posting_date=inv_date,
                        due_date=due_past,
                        supply_type="non_gst",
                        price_mode="exclusive",
                        lines=[
                            ApBillLineInput(
                                description="Live Bill",
                                debit_account_id=org["accts"]["5100"],
                                quantity=Decimal("1"),
                                unit_price=Decimal(bill_amt),
                            )
                        ],
                    ),
                    idempotency_key=f"b-c-{oid}",
                )
                i_bill = await post_bill(
                    db,
                    principal=org["p2"],
                    bill_id=d_bill.id,
                    payload=ApPostRequest(expected_version=d_bill.version),
                    idempotency_key=f"b-p-{oid}",
                )
            if rcpt_amt is not None and inv_alloc is not None:
                async with factory() as db:
                    await set_tenant_context(db, oid)
                    r = await create_receipt_draft(
                        db,
                        principal=org["p1"],
                        payload=ReceiptCreateRequest(
                            crm_account_id=org["cust_id"],
                            payment_account_id=org["pay_acct_id"],
                            gross_amount=rcpt_amt,
                            effective_date=today,
                            method="bank_transfer",
                            canonical_transaction_id=f"LV-RC-{oid.hex[:6]}",
                            initial_allocations=[
                                ReceiptAllocationInput(invoice_id=i_inv.id, amount=inv_alloc)
                            ],
                        ),
                        idempotency_key=f"rc-c-{oid}",
                    )
                async with factory() as db:
                    await set_tenant_context(db, oid)
                    r = await submit_receipt(
                        db,
                        principal=org["p1"],
                        receipt_id=r.id,
                        payload=ReceiptVersionActionRequest(expected_version=r.version),
                        idempotency_key=f"rc-s-{oid}",
                    )
                async with factory() as db:
                    await set_tenant_context(db, oid)
                    await post_receipt(
                        db,
                        principal=org["p2"],
                        receipt_id=r.id,
                        payload=ReceiptPostRequest(
                            expected_version=r.version, confirm_unallocated_advance=True
                        ),
                        idempotency_key=f"rc-p-{oid}",
                    )
            if sp_amt is not None and sp_alloc is not None:
                async with factory() as db:
                    await set_tenant_context(db, oid)
                    sp = await create_supplier_payment_draft(
                        db,
                        principal=org["p1"],
                        payload=SupplierPaymentCreateRequest(
                            supplier_id=org["sup_id"],
                            payment_account_id=org["pay_acct_id"],
                            gross_amount=sp_amt,
                            effective_date=today,
                            method="bank_transfer",
                            canonical_transaction_id=f"LV-SP-{oid.hex[:6]}",
                            initial_allocations=[
                                SupplierPaymentAllocationInput(bill_id=i_bill.id, amount=sp_alloc)
                            ],
                        ),
                        idempotency_key=f"sp-c-{oid}",
                    )
                async with factory() as db:
                    await set_tenant_context(db, oid)
                    sp = await submit_supplier_payment(
                        db,
                        principal=org["p1"],
                        payment_id=sp.id,
                        payload=SupplierPaymentVersionActionRequest(expected_version=sp.version),
                        idempotency_key=f"sp-s-{oid}",
                    )
                async with factory() as db:
                    await set_tenant_context(db, oid)
                    await post_supplier_payment(
                        db,
                        principal=org["p2"],
                        payment_id=sp.id,
                        payload=SupplierPaymentPostRequest(
                            expected_version=sp.version, confirm_unallocated_advance=True
                        ),
                        idempotency_key=f"sp-p-{oid}",
                    )

        # 1. Missing tenant context under app_runtime returns 0 rows
        async with factory() as db:
            await db.execute(text("RESET app.current_tenant_id"))
            cnt_inv = await db.scalar(select(text("count(*)")).select_from(text("ar_invoices")))
            cnt_bill = await db.scalar(select(text("count(*)")).select_from(text("ap_bills")))
            assert int(cnt_inv or 0) == 0
            assert int(cnt_bill or 0) == 0

        # 2. FastAPI HTTP endpoints + cross-tenant isolation + CSV export audit persistence
        app = create_app()
        active_org = {"ctx": org_a["p1"]}

        async def _override_db():  # type: ignore[no-untyped-def]
            async with factory() as s:
                await set_tenant_context(s, active_org["ctx"].active_organization_id)
                try:
                    yield s
                except Exception:
                    await s.rollback()
                    raise

        app.dependency_overrides[get_db_session] = _override_db
        app.dependency_overrides[require_active_organization] = lambda: active_org["ctx"]
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                ar_res = await client.get(
                    "/api/v1/finance/reports/ar-aging", params={"as_of_date": today.isoformat()}
                )
                assert ar_res.status_code == 200, ar_res.text
                ar_json = ar_res.json()
                assert ar_json["totals"]["total_outstanding"] == "3275.00"
                assert ar_json["totals"]["bucket_31_60_amount"] == "3275.00"
                assert ar_json["totals"]["unapplied_advance"] == "2100.00"
                assert ar_json["reconciliation"]["variance"] == "0.00"
                assert ar_json["reconciliation"]["advance_variance"] == "0.00"

                ap_res = await client.get(
                    "/api/v1/finance/reports/ap-aging", params={"as_of_date": today.isoformat()}
                )
                assert ap_res.status_code == 200, ap_res.text
                ap_json = ap_res.json()
                assert ap_json["totals"]["total_outstanding"] == "4440.00"
                assert ap_json["totals"]["bucket_31_60_amount"] == "4440.00"
                assert ap_json["totals"]["unapplied_advance"] == "2000.00"
                assert ap_json["reconciliation"]["variance"] == "0.00"
                assert ap_json["reconciliation"]["advance_variance"] == "0.00"

                # Cross-tenant customer/supplier filters leak nothing
                x_ar = await client.get(
                    "/api/v1/finance/reports/ar-aging",
                    params={
                        "as_of_date": today.isoformat(),
                        "customer_id": str(org_b["cust_id"]),
                    },
                )
                assert x_ar.status_code == 200
                assert x_ar.json()["items"] == []
                assert x_ar.json()["totals"]["total_outstanding"] == "0.00"
                assert x_ar.json()["reconciliation"] is None

                x_ap = await client.get(
                    "/api/v1/finance/reports/ap-aging",
                    params={
                        "as_of_date": today.isoformat(),
                        "supplier_id": str(org_b["sup_id"]),
                    },
                )
                assert x_ap.status_code == 200
                assert x_ap.json()["items"] == []
                assert x_ap.json()["totals"]["total_outstanding"] == "0.00"
                assert x_ap.json()["reconciliation"] is None

                # Exports (commit audit rows)
                exp_ar = await client.get(
                    "/api/v1/finance/reports/ar-aging/export",
                    params={"as_of_date": today.isoformat()},
                )
                assert exp_ar.status_code == 200
                ar_csv_rows = list(csv.DictReader(io.StringIO(exp_ar.text)))
                assert len(ar_csv_rows) == 1
                assert ar_csv_rows[0]["outstanding_amount"] == "3275.00"
                assert str(org_b["cust_id"]) not in exp_ar.text

                exp_ap = await client.get(
                    "/api/v1/finance/reports/ap-aging/export",
                    params={"as_of_date": today.isoformat()},
                )
                assert exp_ap.status_code == 200
                ap_csv_rows = list(csv.DictReader(io.StringIO(exp_ap.text)))
                assert len(ap_csv_rows) == 1
                assert ap_csv_rows[0]["outstanding_amount"] == "4440.00"
                assert str(org_b["sup_id"]) not in exp_ap.text
        finally:
            app.dependency_overrides.clear()

        # 3. Verify BOTH export audit rows persisted in a BRAND-NEW session!
        async with factory() as verify_db:
            await set_tenant_context(verify_db, org_a["org_id"])
            actions = set(
                (
                    await verify_db.execute(
                        select(AuditLog.action).where(AuditLog.tenant_id == org_a["org_id"])
                    )
                )
                .scalars()
                .all()
            )
            assert "finance.ar_aging.exported" in actions
            assert "finance.ap_aging.exported" in actions

        # 4. Independent raw SQL oracle tie-out (never calls aging engine!)
        async with factory() as oracle_db:
            await set_tenant_context(oracle_db, org_a["org_id"])
            ar_gl = await oracle_db.scalar(
                text(
                    """
                    SELECT COALESCE(SUM(l.debit_amount - l.credit_amount), 0)
                    FROM fin_journal_lines l
                    JOIN fin_journal_entries e
                      ON e.tenant_id = l.tenant_id AND e.id = l.journal_entry_id
                    WHERE l.tenant_id = :tid AND l.account_id = :aid
                      AND e.status IN ('posted', 'reversed') AND e.posting_date <= :d
                    """
                ),
                {"tid": org_a["org_id"], "aid": org_a["accts"]["1200"], "d": today},
            )
            adv_2410 = await oracle_db.scalar(
                text(
                    """
                    SELECT COALESCE(SUM(l.credit_amount - l.debit_amount), 0)
                    FROM fin_journal_lines l
                    JOIN fin_journal_entries e
                      ON e.tenant_id = l.tenant_id AND e.id = l.journal_entry_id
                    WHERE l.tenant_id = :tid AND l.account_id = :aid
                      AND e.status IN ('posted', 'reversed') AND e.posting_date <= :d
                    """
                ),
                {"tid": org_a["org_id"], "aid": org_a["accts"]["2410"], "d": today},
            )
            ap_gl = await oracle_db.scalar(
                text(
                    """
                    SELECT COALESCE(SUM(l.credit_amount - l.debit_amount), 0)
                    FROM fin_journal_lines l
                    JOIN fin_journal_entries e
                      ON e.tenant_id = l.tenant_id AND e.id = l.journal_entry_id
                    WHERE l.tenant_id = :tid AND l.account_id = :aid
                      AND e.status IN ('posted', 'reversed') AND e.posting_date <= :d
                    """
                ),
                {"tid": org_a["org_id"], "aid": org_a["accts"]["2100"], "d": today},
            )
            adv_1410 = await oracle_db.scalar(
                text(
                    """
                    SELECT COALESCE(SUM(l.debit_amount - l.credit_amount), 0)
                    FROM fin_journal_lines l
                    JOIN fin_journal_entries e
                      ON e.tenant_id = l.tenant_id AND e.id = l.journal_entry_id
                    WHERE l.tenant_id = :tid AND l.account_id = :aid
                      AND e.status IN ('posted', 'reversed') AND e.posting_date <= :d
                    """
                ),
                {"tid": org_a["org_id"], "aid": org_a["accts"]["1410"], "d": today},
            )
            assert Decimal(str(ar_gl)) == Decimal("3275.00")
            assert Decimal(str(adv_2410)) == Decimal("2100.00")
            assert Decimal(str(ap_gl)) == Decimal("4440.00")
            assert Decimal(str(adv_1410)) == Decimal("2000.00")
    finally:
        await close_redis_client()
        await engine.dispose()


@pytest.mark.asyncio
async def test_aging_live_concurrent_snapshot_consistency_during_post_and_reversal() -> None:
    """Barrier-synchronized races: single-statement MVCC never mixes pre/post totals."""
    url = get_settings().sqlalchemy_database_url
    engine: AsyncEngine = create_async_engine(url, pool_size=6, max_overflow=4)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    today = datetime.now(UTC).date()
    try:
        await close_redis_client()
        org = await _bootstrap_org(factory, tag="RACE")
        oid = org["org_id"]

        for iteration in range(5):
            async with factory.begin() as db:
                await set_tenant_context(db, oid)
                d_inv = await create_invoice(
                    db,
                    principal=org["p1"],
                    payload=ArInvoiceCreate(
                        crm_account_id=org["cust_id"],
                        invoice_date=today,
                        due_date=today,
                        supply_type="non_gst",
                        price_mode="exclusive",
                        lines=[
                            ArInvoiceLineInput(
                                description=f"Race Inv {iteration}",
                                revenue_account_id=org["accts"]["4100"],
                                quantity=Decimal("1"),
                                unit_price=Decimal("10000.00"),
                            )
                        ],
                    ),
                    idempotency_key=f"r-inv-c-{oid}-{iteration}",
                )
                inv = await issue_invoice(
                    db,
                    principal=org["p2"],
                    invoice_id=d_inv.id,
                    payload=ArIssueRequest(expected_version=d_inv.version),
                    idempotency_key=f"r-inv-i-{oid}-{iteration}",
                )
            async with factory() as db:
                await set_tenant_context(db, oid)
                rcpt = await create_receipt_draft(
                    db,
                    principal=org["p1"],
                    payload=ReceiptCreateRequest(
                        crm_account_id=org["cust_id"],
                        payment_account_id=org["pay_acct_id"],
                        gross_amount="7000.00",
                        effective_date=today,
                        method="bank_transfer",
                        canonical_transaction_id=f"RACE-UTR-{oid.hex[:5]}-{iteration}",
                        initial_allocations=[
                            ReceiptAllocationInput(invoice_id=inv.id, amount="7000.00")
                        ],
                    ),
                    idempotency_key=f"r-rc-c-{oid}-{iteration}",
                )
            async with factory() as db:
                await set_tenant_context(db, oid)
                rcpt = await submit_receipt(
                    db,
                    principal=org["p1"],
                    receipt_id=rcpt.id,
                    payload=ReceiptVersionActionRequest(expected_version=rcpt.version),
                    idempotency_key=f"r-rc-s-{oid}-{iteration}",
                )

            base_before = Decimal("10000.00") * (iteration + 1)
            base_after = base_before - Decimal("7000.00")

            # Race 1: post receipt vs aging report reader
            barrier1 = asyncio.Barrier(2)

            async def _post_task(
                rid: uuid.UUID = rcpt.id,
                ver: int = rcpt.version,
                it: int = iteration,
                bar: asyncio.Barrier = barrier1,
            ) -> Any:
                async with factory() as s:
                    await set_tenant_context(s, oid)
                    await bar.wait()
                    return await post_receipt(
                        s,
                        principal=org["p2"],
                        receipt_id=rid,
                        payload=ReceiptPostRequest(expected_version=ver),
                        idempotency_key=f"r-rc-p-{oid}-{it}",
                    )

            async def _read_task_1(bar: asyncio.Barrier = barrier1) -> Any:
                async with factory() as s:
                    await set_tenant_context(s, oid)
                    await bar.wait()
                    return await get_ar_aging_summary(s, principal=org["p1"], as_of_date=today)

            posted_rcpt, snap1 = await asyncio.gather(_post_task(), _read_task_1())
            assert snap1.reconciliation is not None
            assert snap1.reconciliation.variance == "0.00"
            assert snap1.reconciliation.advance_variance == "0.00"
            assert Decimal(snap1.totals.total_outstanding) in {base_before, base_after}

            # Race 2: reverse receipt vs aging report reader
            barrier2 = asyncio.Barrier(2)

            async def _rev_task(
                rid: uuid.UUID = posted_rcpt.id,
                ver: int = posted_rcpt.version,
                it: int = iteration,
                bar: asyncio.Barrier = barrier2,
            ) -> Any:
                async with factory() as s:
                    await set_tenant_context(s, oid)
                    await bar.wait()
                    return await reverse_receipt(
                        s,
                        principal=org["p2"],
                        receipt_id=rid,
                        payload=ReceiptReverseRequest(
                            expected_version=ver, effective_date=today, reason="Race rev"
                        ),
                        idempotency_key=f"r-rc-rev-{oid}-{it}",
                    )

            async def _read_task_2(bar: asyncio.Barrier = barrier2) -> Any:
                async with factory() as s:
                    await set_tenant_context(s, oid)
                    await bar.wait()
                    return await get_ar_aging_summary(s, principal=org["p1"], as_of_date=today)

            _, snap2 = await asyncio.gather(_rev_task(), _read_task_2())
            assert snap2.reconciliation is not None
            assert snap2.reconciliation.variance == "0.00"
            assert snap2.reconciliation.advance_variance == "0.00"
            assert Decimal(snap2.totals.total_outstanding) in {base_before, base_after}

        # AP Race: supplier payment post & reversal vs AP aging summary reader
        for iteration in range(5):
            async with factory.begin() as db:
                await set_tenant_context(db, oid)
                d_b = await create_bill(
                    db,
                    principal=org["p1"],
                    payload=ApBillCreate(
                        bill_kind=ApBillKind.STANDALONE,
                        standalone_classification=ApStandaloneClassification.EXPENSE,
                        supplier_id=org["sup_id"],
                        supplier_invoice_number=f"RB-{iteration}",
                        supplier_invoice_date=today,
                        posting_date=today,
                        due_date=today,
                        supply_type="non_gst",
                        price_mode="exclusive",
                        lines=[
                            ApBillLineInput(
                                description=f"Race Bill {iteration}",
                                debit_account_id=org["accts"]["5100"],
                                quantity=Decimal("1"),
                                unit_price=Decimal("9440.00"),
                            )
                        ],
                    ),
                    idempotency_key=f"r-b-c-{oid}-{iteration}",
                )
                bill = await post_bill(
                    db,
                    principal=org["p2"],
                    bill_id=d_b.id,
                    payload=ApPostRequest(expected_version=d_b.version),
                    idempotency_key=f"r-b-p-{oid}-{iteration}",
                )
            async with factory() as db:
                await set_tenant_context(db, oid)
                sp = await create_supplier_payment_draft(
                    db,
                    principal=org["p1"],
                    payload=SupplierPaymentCreateRequest(
                        supplier_id=org["sup_id"],
                        payment_account_id=org["pay_acct_id"],
                        gross_amount="5000.00",
                        effective_date=today,
                        method="bank_transfer",
                        canonical_transaction_id=f"RACE-SP-{oid.hex[:5]}-{iteration}",
                        initial_allocations=[
                            SupplierPaymentAllocationInput(bill_id=bill.id, amount="5000.00")
                        ],
                    ),
                    idempotency_key=f"r-sp-c-{oid}-{iteration}",
                )
            async with factory() as db:
                await set_tenant_context(db, oid)
                sp = await submit_supplier_payment(
                    db,
                    principal=org["p1"],
                    payment_id=sp.id,
                    payload=SupplierPaymentVersionActionRequest(expected_version=sp.version),
                    idempotency_key=f"r-sp-s-{oid}-{iteration}",
                )
            ap_before = Decimal("9440.00") * (iteration + 1)
            ap_after = ap_before - Decimal("5000.00")
            b_ap1 = asyncio.Barrier(2)

            async def _sp_post(
                pid: uuid.UUID = sp.id,
                ver: int = sp.version,
                it: int = iteration,
                bar: asyncio.Barrier = b_ap1,
            ) -> Any:
                async with factory() as s:
                    await set_tenant_context(s, oid)
                    await bar.wait()
                    return await post_supplier_payment(
                        s,
                        principal=org["p2"],
                        payment_id=pid,
                        payload=SupplierPaymentPostRequest(expected_version=ver),
                        idempotency_key=f"r-sp-p-{oid}-{it}",
                    )

            async def _ap_read1(bar: asyncio.Barrier = b_ap1) -> Any:
                async with factory() as s:
                    await set_tenant_context(s, oid)
                    await bar.wait()
                    return await get_ap_aging_summary(s, principal=org["p1"], as_of_date=today)

            posted_sp, ap_snap1 = await asyncio.gather(_sp_post(), _ap_read1())
            assert ap_snap1.reconciliation is not None
            assert ap_snap1.reconciliation.variance == "0.00"
            assert ap_snap1.reconciliation.advance_variance == "0.00"
            assert Decimal(ap_snap1.totals.total_outstanding) in {ap_before, ap_after}

            b_ap2 = asyncio.Barrier(2)

            async def _sp_rev(
                pid: uuid.UUID = posted_sp.id,
                ver: int = posted_sp.version,
                it: int = iteration,
                bar: asyncio.Barrier = b_ap2,
            ) -> Any:
                async with factory() as s:
                    await set_tenant_context(s, oid)
                    await bar.wait()
                    return await reverse_supplier_payment(
                        s,
                        principal=org["p2"],
                        payment_id=pid,
                        payload=SupplierPaymentReverseRequest(
                            expected_version=ver, effective_date=today, reason="Race sp rev"
                        ),
                        idempotency_key=f"r-sp-rev-{oid}-{it}",
                    )

            async def _ap_read2(bar: asyncio.Barrier = b_ap2) -> Any:
                async with factory() as s:
                    await set_tenant_context(s, oid)
                    await bar.wait()
                    return await get_ap_aging_summary(s, principal=org["p1"], as_of_date=today)

            _, ap_snap2 = await asyncio.gather(_sp_rev(), _ap_read2())
            assert ap_snap2.reconciliation is not None
            assert ap_snap2.reconciliation.variance == "0.00"
            assert ap_snap2.reconciliation.advance_variance == "0.00"
            assert Decimal(ap_snap2.totals.total_outstanding) in {ap_before, ap_after}
    finally:
        await close_redis_client()
        await engine.dispose()


@pytest.mark.asyncio
async def test_aging_live_performance_benchmark_1000_docs() -> None:
    """B9: >=100 customers, >=100 suppliers, >=1000 AR invoices, >=1000 AP bills + query counts."""
    url = get_settings().sqlalchemy_database_url
    engine: AsyncEngine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    today = datetime.now(UTC).date()
    try:
        await close_redis_client()
        org = await _bootstrap_org(factory, tag="PERF")
        oid = org["org_id"]

        async with factory.begin() as db:
            await set_tenant_context(db, oid)
            p_je = await post_system_journal_entry(
                db,
                tenant_id=oid,
                actor_user_id=org["p1"].user_id,
                actor_membership_id=org["p2"].membership_id,
                posting_date=today - timedelta(days=120),
                description="Benchmark seed",
                source_module=JournalSourceModule.AR,
                source_type="invoice",
                source_id=uuid.uuid4(),
                source_event="issue",
                lines=[
                    JournalLineInput(
                        account_id=org["accts"]["1200"], debit_amount=Decimal("100000.00")
                    ),
                    JournalLineInput(
                        account_id=org["accts"]["4100"], credit_amount=Decimal("100000.00")
                    ),
                ],
            )
            bench_fy_id = await db.scalar(
                select(FinFiscalPeriod.fiscal_year_id).where(
                    FinFiscalPeriod.id == p_je.fiscal_period_id
                )
            )
            assert bench_fy_id is not None
            alloc_date = today - timedelta(days=5)
            alloc_period_id = await db.scalar(
                select(FinFiscalPeriod.id).where(
                    FinFiscalPeriod.tenant_id == oid,
                    FinFiscalPeriod.start_date <= alloc_date,
                    FinFiscalPeriod.end_date >= alloc_date,
                )
            )
            assert alloc_period_id is not None

            customers = [
                CrmAccount(id=uuid.uuid4(), tenant_id=oid, name=f"Perf Cust {i:03d}")
                for i in range(100)
            ]
            suppliers = [
                ProcSupplier(
                    id=uuid.uuid4(),
                    tenant_id=oid,
                    code=f"PS-{i:03d}",
                    name=f"Perf Sup {i:03d}",
                    currency="INR",
                )
                for i in range(100)
            ]
            db.add_all(customers + suppliers)
            await db.flush()

            ar_invs: list[ArInvoice] = []
            ap_bills: list[ApBill] = []
            for i in range(1000):
                age = (i * 13) % 120
                inv_d = today - timedelta(days=120)
                due_d = today - timedelta(days=age)
                ar_invs.append(
                    ArInvoice(
                        id=uuid.uuid4(),
                        tenant_id=oid,
                        invoice_number=f"PI{i:06d}",
                        series_prefix="PI",
                        journal_entry_id=p_je.id,
                        crm_account_id=customers[i % 100].id,
                        status=InvoiceStatus.ISSUED.value,
                        invoice_date=inv_d,
                        due_date=due_d,
                        currency="INR",
                        supply_type="non_gst",
                        price_mode="exclusive",
                        taxable_subtotal=Decimal("100.00"),
                        grand_total=Decimal("100.00"),
                        creator_membership_id=org["p1"].membership_id,
                        issued_at=datetime.now(UTC),
                        issued_by_membership_id=org["p2"].membership_id,
                    )
                )
                ap_bills.append(
                    ApBill(
                        id=uuid.uuid4(),
                        tenant_id=oid,
                        bill_number=f"PB-{i:06d}",
                        series_prefix="PB",
                        bill_kind=ApBillKind.STANDALONE.value,
                        standalone_classification=ApStandaloneClassification.EXPENSE.value,
                        supplier_invoice_number=f"VS-{i:06d}",
                        normalized_supplier_invoice_number=f"VS-{i:06d}",
                        supplier_invoice_date=inv_d,
                        supplier_invoice_fy_code=f"FY{inv_d.year}",
                        posting_date=inv_d,
                        due_date=due_d,
                        supplier_id=suppliers[i % 100].id,
                        fiscal_year_id=bench_fy_id,
                        fiscal_period_id=p_je.fiscal_period_id,
                        journal_entry_id=p_je.id,
                        status=ApBillStatus.POSTED.value,
                        match_status="not_applicable",
                        currency="INR",
                        supply_type="non_gst",
                        price_mode="exclusive",
                        supplier_name_snapshot=suppliers[i % 100].name,
                        taxable_subtotal=Decimal("100.00"),
                        grand_total=Decimal("100.00"),
                        creator_membership_id=org["p1"].membership_id,
                        posted_at=datetime.now(UTC),
                        posted_by_membership_id=org["p2"].membership_id,
                    )
                )
            db.add_all(ar_invs + ap_bills)
            await db.flush()

            # 100 AR notes + 100 AP notes (exercises pre-aggregated notes CTE)
            ar_notes = [
                ArCreditDebitNote(
                    id=uuid.uuid4(),
                    tenant_id=oid,
                    note_type=NoteType.CREDIT_NOTE.value,
                    note_number=f"PC{i:06d}",
                    series_prefix="PC",
                    original_invoice_id=ar_invs[i].id,
                    original_invoice_number_snapshot=ar_invs[i].invoice_number or "",
                    original_invoice_date_snapshot=ar_invs[i].invoice_date,
                    journal_entry_id=p_je.id,
                    crm_account_id=ar_invs[i].crm_account_id,
                    status=InvoiceStatus.ISSUED.value,
                    note_date=today - timedelta(days=10),
                    currency="INR",
                    supply_type="non_gst",
                    reason_code=NoteReasonCode.PRICE_CORRECTION.value,
                    reason_text="bench",
                    taxable_subtotal=Decimal("10.00"),
                    grand_total=Decimal("10.00"),
                    creator_membership_id=org["p1"].membership_id,
                    issued_at=datetime.now(UTC),
                    issued_by_membership_id=org["p2"].membership_id,
                )
                for i in range(100)
            ]
            ap_notes = [
                ApCreditDebitNote(
                    id=uuid.uuid4(),
                    tenant_id=oid,
                    note_number=f"PD-{i:06d}",
                    series_prefix="PD",
                    note_type=ApNoteType.DEBIT_NOTE.value,
                    original_bill_id=ap_bills[i].id,
                    supplier_id=ap_bills[i].supplier_id,
                    supplier_note_number=f"SN-{i:06d}",
                    normalized_supplier_note_number=f"SN-{i:06d}",
                    supplier_note_date=today - timedelta(days=10),
                    supplier_note_fy_code=f"FY{today.year}",
                    posting_date=today - timedelta(days=10),
                    fiscal_year_id=bench_fy_id,
                    fiscal_period_id=p_je.fiscal_period_id,
                    journal_entry_id=p_je.id,
                    status=ApNoteStatus.POSTED.value,
                    reason_code=ApNoteReasonCode.PRICE_CORRECTION.value,
                    currency="INR",
                    supply_type="non_gst",
                    taxable_subtotal=Decimal("10.00"),
                    grand_total=Decimal("10.00"),
                    creator_membership_id=org["p1"].membership_id,
                    posted_at=datetime.now(UTC),
                    posted_by_membership_id=org["p2"].membership_id,
                )
                for i in range(100)
            ]
            db.add_all(ar_notes + ap_notes)
            await db.flush()

            # 100 AR payment allocations + 100 AP payment allocations (real distinct JEs)
            ar_jes: list[FinJournalEntry] = []
            ap_jes: list[FinJournalEntry] = []
            je_lines: list[FinJournalLine] = []
            ar_pays: list[FinPayment] = []
            ap_pays: list[FinPayment] = []
            ar_evts: list[FinPaymentEvent] = []
            ap_evts: list[FinPaymentEvent] = []
            ar_allocs: list[FinPaymentAllocation] = []
            ap_allocs: list[FinPaymentAllocation] = []
            snap_ar = {
                "bank_account_id": str(org["accts"]["1120"]),
                "advance_account_id": str(org["accts"]["2410"]),
                "control_account_id": str(org["accts"]["1200"]),
            }
            snap_ap = {
                "bank_account_id": str(org["accts"]["1120"]),
                "advance_account_id": str(org["accts"]["1410"]),
                "control_account_id": str(org["accts"]["2100"]),
            }
            for i in range(100):
                je_ar_id = uuid.uuid4()
                je_ap_id = uuid.uuid4()
                ar_jes.append(
                    FinJournalEntry(
                        id=je_ar_id,
                        tenant_id=oid,
                        entry_number=f"JE-BAR-{i:06d}",
                        fiscal_period_id=alloc_period_id,
                        posting_date=alloc_date,
                        source_module="payments",
                        source_type="receipt_apply",
                        source_id=uuid.uuid4(),
                        source_event="apply",
                        currency="INR",
                        description="bench alloc",
                        status="draft",
                        total_debit=Decimal("20.00"),
                        total_credit=Decimal("20.00"),
                        creator_membership_id=org["p1"].membership_id,
                        posted_by_membership_id=org["p2"].membership_id,
                        posted_at=datetime.now(UTC),
                    )
                )
                ap_jes.append(
                    FinJournalEntry(
                        id=je_ap_id,
                        tenant_id=oid,
                        entry_number=f"JE-BAP-{i:06d}",
                        fiscal_period_id=alloc_period_id,
                        posting_date=alloc_date,
                        source_module="payments",
                        source_type="supplier_payment_apply",
                        source_id=uuid.uuid4(),
                        source_event="apply",
                        currency="INR",
                        description="bench alloc",
                        status="draft",
                        total_debit=Decimal("20.00"),
                        total_credit=Decimal("20.00"),
                        creator_membership_id=org["p1"].membership_id,
                        posted_by_membership_id=org["p2"].membership_id,
                        posted_at=datetime.now(UTC),
                    )
                )
                rp_id = uuid.uuid4()
                sp_id = uuid.uuid4()
                ar_pays.append(
                    FinPayment(
                        id=rp_id,
                        tenant_id=oid,
                        direction=PaymentDirection.RECEIPT.value,
                        crm_account_id=customers[i].id,
                        payment_account_id=org["pay_acct_id"],
                        advance_account_id=org["accts"]["2410"],
                        currency="INR",
                        gross_amount=Decimal("20.00"),
                        effective_date=today - timedelta(days=5),
                        method="bank_transfer",
                        status=PaymentStatus.POSTED.value,
                        payment_number=f"RCPT-B-{i:06d}",
                        maker_membership_id=org["p1"].membership_id,
                        last_editor_membership_id=org["p1"].membership_id,
                    )
                )
                ap_pays.append(
                    FinPayment(
                        id=sp_id,
                        tenant_id=oid,
                        direction=PaymentDirection.SUPPLIER_PAYMENT.value,
                        supplier_id=suppliers[i].id,
                        payment_account_id=org["pay_acct_id"],
                        advance_account_id=org["accts"]["1410"],
                        currency="INR",
                        gross_amount=Decimal("20.00"),
                        effective_date=today - timedelta(days=5),
                        method="bank_transfer",
                        status=PaymentStatus.POSTED.value,
                        payment_number=f"PAY-B-{i:06d}",
                        maker_membership_id=org["p1"].membership_id,
                        last_editor_membership_id=org["p1"].membership_id,
                    )
                )
                ev_ar_id = uuid.uuid4()
                ev_ap_id = uuid.uuid4()
                ar_evts.append(
                    FinPaymentEvent(
                        id=ev_ar_id,
                        tenant_id=oid,
                        payment_id=rp_id,
                        event_kind=PaymentEventKind.APPLY.value,
                        batch_id=uuid.uuid4(),
                        batch_ordinal=1,
                        payment_sequence=1,
                        effective_date=alloc_date,
                        advance_delta=Decimal("-20.00"),
                        journal_entry_id=je_ar_id,
                        fiscal_year_id=bench_fy_id,
                        fiscal_period_id=alloc_period_id,
                        account_snapshot=snap_ar,
                        actor_membership_id=org["p2"].membership_id,
                    )
                )
                ap_evts.append(
                    FinPaymentEvent(
                        id=ev_ap_id,
                        tenant_id=oid,
                        payment_id=sp_id,
                        event_kind=PaymentEventKind.APPLY.value,
                        batch_id=uuid.uuid4(),
                        batch_ordinal=1,
                        payment_sequence=1,
                        effective_date=alloc_date,
                        advance_delta=Decimal("-20.00"),
                        journal_entry_id=je_ap_id,
                        fiscal_year_id=bench_fy_id,
                        fiscal_period_id=alloc_period_id,
                        account_snapshot=snap_ap,
                        actor_membership_id=org["p2"].membership_id,
                    )
                )
                ar_allocs.append(
                    FinPaymentAllocation(
                        id=uuid.uuid4(),
                        tenant_id=oid,
                        event_id=ev_ar_id,
                        payment_id=rp_id,
                        allocation_kind=AllocationKind.APPLY.value,
                        invoice_id=ar_invs[i].id,
                        amount=Decimal("20.00"),
                    )
                )
                ap_allocs.append(
                    FinPaymentAllocation(
                        id=uuid.uuid4(),
                        tenant_id=oid,
                        event_id=ev_ap_id,
                        payment_id=sp_id,
                        allocation_kind=AllocationKind.APPLY.value,
                        bill_id=ap_bills[i].id,
                        amount=Decimal("20.00"),
                    )
                )
                je_lines.extend(
                    [
                        FinJournalLine(
                            tenant_id=oid,
                            journal_entry_id=je_ar_id,
                            line_number=1,
                            account_id=org["accts"]["2410"],
                            currency="INR",
                            debit_amount=Decimal("20.00"),
                            credit_amount=Decimal("0.00"),
                        ),
                        FinJournalLine(
                            tenant_id=oid,
                            journal_entry_id=je_ar_id,
                            line_number=2,
                            account_id=org["accts"]["1200"],
                            currency="INR",
                            debit_amount=Decimal("0.00"),
                            credit_amount=Decimal("20.00"),
                        ),
                        FinJournalLine(
                            tenant_id=oid,
                            journal_entry_id=je_ap_id,
                            line_number=1,
                            account_id=org["accts"]["2100"],
                            currency="INR",
                            debit_amount=Decimal("20.00"),
                            credit_amount=Decimal("0.00"),
                        ),
                        FinJournalLine(
                            tenant_id=oid,
                            journal_entry_id=je_ap_id,
                            line_number=2,
                            account_id=org["accts"]["1410"],
                            currency="INR",
                            debit_amount=Decimal("0.00"),
                            credit_amount=Decimal("20.00"),
                        ),
                    ]
                )
            db.add_all(ar_jes + ap_jes + ar_pays + ap_pays)
            await db.flush()
            db.add_all(je_lines)
            await db.flush()
            for je_row in ar_jes + ap_jes:
                je_row.status = "posted"
            await db.flush()
            db.add_all(ar_evts + ap_evts)
            await db.flush()
            db.add_all(ar_allocs + ap_allocs)
            await db.flush()

        query_counts: dict[str, int] = {}
        timings_ms: dict[str, float] = {}

        def _count_exec(
            _conn: Any, _cursor: Any, _stmt: str, _params: Any, _ctx: Any, _m: Any
        ) -> None:
            query_counts["current"] = query_counts.get("current", 0) + 1

        event.listen(engine.sync_engine, "before_cursor_execute", _count_exec)
        try:
            for label, fn in [
                (
                    "ar_summary",
                    lambda s: get_ar_aging_summary(
                        s, principal=org["p1"], as_of_date=today, limit=50, offset=0
                    ),
                ),
                (
                    "ar_details_p10",
                    lambda s: get_ar_aging_details(
                        s, principal=org["p1"], as_of_date=today, limit=50, offset=500
                    ),
                ),
                (
                    "ap_summary",
                    lambda s: get_ap_aging_summary(
                        s, principal=org["p1"], as_of_date=today, limit=50, offset=0
                    ),
                ),
                (
                    "ap_details_p10",
                    lambda s: get_ap_aging_details(
                        s, principal=org["p1"], as_of_date=today, limit=50, offset=500
                    ),
                ),
            ]:
                async with factory() as s:
                    await set_tenant_context(s, oid)
                    query_counts["current"] = 0
                    t0 = time.perf_counter()
                    res = await fn(s)
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    # Subtract 1 for set_tenant_context
                    report_queries = max(0, query_counts["current"] - 1)
                    timings_ms[label] = round(elapsed_ms, 2)
                    assert report_queries <= 5, f"{label} ran {report_queries} queries (N+1?)"
                    assert elapsed_ms < 2000.0, f"{label} took {elapsed_ms:.1f} ms"
                    if "summary" in label:
                        assert res.total_parties == 100
                    else:
                        assert res.total_documents == 1000
                    # 1000*100 - 100*10 (notes) - 100*20 (allocs) = 97000.00
                    assert res.totals.total_outstanding == "97000.00"
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", _count_exec)
        print(f"B9 benchmark timings_ms={timings_ms}")

        # Capture EXPLAIN ANALYZE for representative AR/AP aging summary CTE queries
        last_sql: dict[str, tuple[str, Any]] = {}

        def _capture_heavy(
            _conn: Any, _cursor: Any, stmt: str, params: Any, _ctx: Any, _m: Any
        ) -> None:
            if "WITH " in stmt and "_aging_" in stmt:
                last_sql["stmt"] = (stmt, params)

        event.listen(engine.sync_engine, "before_cursor_execute", _capture_heavy)
        try:
            for label, fn in [
                (
                    "ar_summary",
                    lambda s: get_ar_aging_summary(
                        s, principal=org["p1"], as_of_date=today, limit=50, offset=0
                    ),
                ),
                (
                    "ap_summary",
                    lambda s: get_ap_aging_summary(
                        s, principal=org["p1"], as_of_date=today, limit=50, offset=0
                    ),
                ),
            ]:
                async with factory() as s:
                    await set_tenant_context(s, oid)
                    last_sql.clear()
                    await fn(s)
                    if "stmt" in last_sql:
                        sql_txt, sql_params = last_sql["stmt"]
                        raw_conn = await s.connection()
                        driver_conn = await raw_conn.get_raw_connection()
                        assert driver_conn.driver_connection is not None
                        async with driver_conn.driver_connection.cursor() as cur:
                            await cur.execute(f"EXPLAIN ANALYZE {sql_txt}", sql_params)
                            plan_rows = await cur.fetchall()
                        tail_lines = [r[0] for r in plan_rows[-3:]]
                        print(f"EXPLAIN ANALYZE {label}: {' | '.join(tail_lines)}")
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", _capture_heavy)
    finally:
        await close_redis_client()
        await engine.dispose()
