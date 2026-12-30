"""Application-wide CSV export boundary tests (4999 / 5000 / 5001 rows) + audit persistence.

Covers the 7 silent-truncation defects discovered in the A3 audit across 4 modules:
- ap:       GET /api/v1/finance/bills/export, GET /api/v1/finance/ap-notes/export
- ar:       GET /api/v1/finance/invoices/export
- finance:  GET /api/v1/finance/reports/trial-balance/export, GET /api/v1/finance/journals/export
- payments: GET /api/v1/finance/receipts/export, GET /api/v1/finance/supplier-payments/export
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from app.common.models import Base
from app.core.database import get_db_session
from app.main import create_app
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
from app.modules.ar.models import ArInvoice, InvoiceStatus
from app.modules.audit.models import AuditLog
from app.modules.authentication.dependencies import (
    TenantPrincipalContext,
    require_active_organization,
)
from app.modules.crm.common import EXPORT_MAX_ROWS
from app.modules.crm.models import CrmAccount
from app.modules.finance.coa_service import initialize_finance, list_accounts
from app.modules.finance.models import (
    AccountType,
    FinAccount,
    FinFiscalPeriod,
    FinJournalEntry,
    FinJournalLine,
    NormalBalance,
)
from app.modules.finance.schemas import FinanceInitializeRequest
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.payments.models import (
    FinPayment,
    FinPaymentAccount,
    PaymentDirection,
    PaymentStatus,
)
from app.modules.procurement.models import ProcSupplier
from app.modules.rbac.catalog import ALL_PERMISSIONS
from app.modules.users.models import OrganizationMembership, User
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


async def _make_export_env() -> dict[str, Any]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    today = datetime.now(UTC).date()
    org_id = uuid.uuid4()
    other_org_id = uuid.uuid4()
    perms = frozenset(p.code for p in ALL_PERMISSIONS)

    async with factory.begin() as db:
        u = User(id=uuid.uuid4(), email="exp@test.local", password_hash="$x")
        org = Organization(id=org_id, name="Exp Org", slug=f"exp-{uuid.uuid4().hex[:6]}")
        other = Organization(id=other_org_id, name="Other Org", slug=f"oth-{uuid.uuid4().hex[:6]}")
        db.add_all([u, org, other])
        await db.flush()
        db.add(OrganizationSetting(tenant_id=org_id, default_currency="INR", timezone="UTC"))
        db.add(OrganizationSetting(tenant_id=other_org_id, default_currency="INR", timezone="UTC"))
        m = OrganizationMembership(tenant_id=org_id, user_id=u.id, status="active")
        m_other = OrganizationMembership(tenant_id=other_org_id, user_id=u.id, status="active")
        db.add_all([m, m_other])
        await db.flush()
        p = TenantPrincipalContext(
            user_id=u.id,
            email=u.email,
            session_id=uuid.uuid4(),
            active_organization_id=org_id,
            membership_id=m.id,
            permissions=perms,
        )
        await initialize_finance(
            db,
            principal=p,
            payload=FinanceInitializeRequest(
                functional_currency="INR",
                fiscal_year_start_month=1,
                initial_fiscal_year_start_year=today.year,
            ),
            idempotency_key=f"init-{org_id}",
        )
        accts = {a.code: a.id for a in (await list_accounts(db, principal=p, limit=100)).items}
        period = await db.scalar(
            select(FinFiscalPeriod).where(
                FinFiscalPeriod.tenant_id == org_id,
                FinFiscalPeriod.start_date <= today,
                FinFiscalPeriod.end_date >= today,
            )
        )
        assert period is not None
        cust = CrmAccount(id=uuid.uuid4(), tenant_id=org_id, name="=FORMULA_CUST")
        sup = ProcSupplier(
            id=uuid.uuid4(), tenant_id=org_id, code="S1", name="=FORMULA_SUP", currency="INR"
        )
        pa = FinPaymentAccount(
            id=uuid.uuid4(),
            tenant_id=org_id,
            gl_account_id=accts["1120"],
            account_kind="bank",
            code="BK1",
            name="Bank 1",
            currency="INR",
            method_allowlist=["bank_transfer"],
            effective_from=date(2024, 1, 1),
            created_by_membership_id=m.id,
        )
        db.add_all([cust, sup, pa])
        await db.flush()

    return {
        "engine": engine,
        "factory": factory,
        "p": p,
        "org_id": org_id,
        "other_org_id": other_org_id,
        "m_id": m.id,
        "fy_id": period.fiscal_year_id,
        "period_id": period.id,
        "accts": accts,
        "cust_id": cust.id,
        "sup_id": sup.id,
        "pa_id": pa.id,
        "today": today,
    }


def _csv_data_rows(text: str) -> int:
    lines = [ln for ln in text.splitlines() if ln]
    return max(0, len(lines) - 1)


async def _audit_count(
    factory: async_sessionmaker[AsyncSession], org_id: uuid.UUID, action: str
) -> int:
    async with factory() as db:
        return int(
            await db.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(AuditLog.tenant_id == org_id, AuditLog.action == action)
            )
            or 0
        )


def _bind_app(factory: async_sessionmaker[AsyncSession], principal: TenantPrincipalContext) -> Any:
    app = create_app()

    async def _db() -> AsyncIterator[AsyncSession]:
        async with factory() as s:
            yield s

    app.dependency_overrides[get_db_session] = _db
    app.dependency_overrides[require_active_organization] = lambda: principal
    return app


@pytest.mark.asyncio
async def test_ap_bills_and_notes_csv_export_limits_4999_5000_5001() -> None:
    env = await _make_export_env()
    factory = env["factory"]
    org_id = env["org_id"]
    today = env["today"]
    p = env["p"]
    app = _bind_app(factory, p)
    bill_id = uuid.uuid4()
    try:
        # Insert 4,999 AP bills + 4,999 AP notes
        async with factory.begin() as db:
            await db.execute(
                insert(ApBill),
                [
                    {
                        "id": bill_id if i == 0 else uuid.uuid4(),
                        "tenant_id": org_id,
                        "bill_kind": ApBillKind.STANDALONE.value,
                        "standalone_classification": ApStandaloneClassification.EXPENSE.value,
                        "supplier_invoice_number": f"B-{i}",
                        "normalized_supplier_invoice_number": f"B-{i}",
                        "supplier_invoice_date": today,
                        "supplier_invoice_fy_code": f"FY{today.year}",
                        "posting_date": today,
                        "due_date": today,
                        "supplier_id": env["sup_id"],
                        "fiscal_year_id": env["fy_id"],
                        "fiscal_period_id": env["period_id"],
                        "status": ApBillStatus.DRAFT.value,
                        "match_status": "not_applicable",
                        "currency": "INR",
                        "supply_type": "non_gst",
                        "price_mode": "exclusive",
                        "supplier_name_snapshot": "=FORMULA_SUP",
                        "taxable_subtotal": Decimal("10.00"),
                        "grand_total": Decimal("10.00"),
                        "creator_membership_id": env["m_id"],
                    }
                    for i in range(EXPORT_MAX_ROWS - 1)
                ],
            )
            await db.execute(
                insert(ApCreditDebitNote),
                [
                    {
                        "id": uuid.uuid4(),
                        "tenant_id": org_id,
                        "note_type": ApNoteType.DEBIT_NOTE.value,
                        "series_prefix": "DNAP",
                        "original_bill_id": bill_id,
                        "supplier_id": env["sup_id"],
                        "supplier_note_number": f"N-{i}",
                        "normalized_supplier_note_number": f"N-{i}",
                        "supplier_note_date": today,
                        "supplier_note_fy_code": f"FY{today.year}",
                        "posting_date": today,
                        "fiscal_year_id": env["fy_id"],
                        "fiscal_period_id": env["period_id"],
                        "status": ApNoteStatus.DRAFT.value,
                        "reason_code": ApNoteReasonCode.PRICE_CORRECTION.value,
                        "currency": "INR",
                        "supply_type": "non_gst",
                        "taxable_subtotal": Decimal("1.00"),
                        "grand_total": Decimal("1.00"),
                        "creator_membership_id": env["m_id"],
                    }
                    for i in range(EXPORT_MAX_ROWS - 1)
                ],
            )

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            # 4,999 OK (formula escaped)
            rb = await c.get("/api/v1/finance/bills/export")
            rn = await c.get("/api/v1/finance/ap-notes/export")
            assert rb.status_code == 200 and _csv_data_rows(rb.text) == EXPORT_MAX_ROWS - 1
            assert "'=FORMULA_SUP" in rb.text
            assert rn.status_code == 200 and _csv_data_rows(rn.text) == EXPORT_MAX_ROWS - 1

            # +1 -> 5,000 OK
            async with factory.begin() as db:
                await db.execute(
                    insert(ApBill),
                    [
                        {
                            "id": uuid.uuid4(),
                            "tenant_id": org_id,
                            "bill_kind": ApBillKind.STANDALONE.value,
                            "standalone_classification": ApStandaloneClassification.EXPENSE.value,
                            "supplier_invoice_number": "B-5000",
                            "normalized_supplier_invoice_number": "B-5000",
                            "supplier_invoice_date": today,
                            "supplier_invoice_fy_code": f"FY{today.year}",
                            "posting_date": today,
                            "due_date": today,
                            "supplier_id": env["sup_id"],
                            "fiscal_year_id": env["fy_id"],
                            "fiscal_period_id": env["period_id"],
                            "status": ApBillStatus.DRAFT.value,
                            "match_status": "not_applicable",
                            "currency": "INR",
                            "supply_type": "non_gst",
                            "price_mode": "exclusive",
                            "supplier_name_snapshot": "Sup",
                            "taxable_subtotal": Decimal("10.00"),
                            "grand_total": Decimal("10.00"),
                            "creator_membership_id": env["m_id"],
                        }
                    ],
                )
                await db.execute(
                    insert(ApCreditDebitNote),
                    [
                        {
                            "id": uuid.uuid4(),
                            "tenant_id": org_id,
                            "note_type": ApNoteType.DEBIT_NOTE.value,
                            "series_prefix": "DNAP",
                            "original_bill_id": bill_id,
                            "supplier_id": env["sup_id"],
                            "supplier_note_number": "N-5000",
                            "normalized_supplier_note_number": "N-5000",
                            "supplier_note_date": today,
                            "supplier_note_fy_code": f"FY{today.year}",
                            "posting_date": today,
                            "fiscal_year_id": env["fy_id"],
                            "fiscal_period_id": env["period_id"],
                            "status": ApNoteStatus.DRAFT.value,
                            "reason_code": ApNoteReasonCode.PRICE_CORRECTION.value,
                            "currency": "INR",
                            "supply_type": "non_gst",
                            "taxable_subtotal": Decimal("1.00"),
                            "grand_total": Decimal("1.00"),
                            "creator_membership_id": env["m_id"],
                        }
                    ],
                )
            rb2 = await c.get("/api/v1/finance/bills/export")
            rn2 = await c.get("/api/v1/finance/ap-notes/export")
            assert rb2.status_code == 200 and _csv_data_rows(rb2.text) == EXPORT_MAX_ROWS
            assert rn2.status_code == 200 and _csv_data_rows(rn2.text) == EXPORT_MAX_ROWS

            # +1 -> 5,001 MUST reject with HTTP 400 (no silent truncation, no audit row)
            async with factory.begin() as db:
                await db.execute(
                    insert(ApBill),
                    [
                        {
                            "id": uuid.uuid4(),
                            "tenant_id": org_id,
                            "bill_kind": ApBillKind.STANDALONE.value,
                            "standalone_classification": ApStandaloneClassification.EXPENSE.value,
                            "supplier_invoice_number": "B-5001",
                            "normalized_supplier_invoice_number": "B-5001",
                            "supplier_invoice_date": today,
                            "supplier_invoice_fy_code": f"FY{today.year}",
                            "posting_date": today,
                            "due_date": today,
                            "supplier_id": env["sup_id"],
                            "fiscal_year_id": env["fy_id"],
                            "fiscal_period_id": env["period_id"],
                            "status": ApBillStatus.DRAFT.value,
                            "match_status": "not_applicable",
                            "currency": "INR",
                            "supply_type": "non_gst",
                            "price_mode": "exclusive",
                            "supplier_name_snapshot": "Sup",
                            "taxable_subtotal": Decimal("10.00"),
                            "grand_total": Decimal("10.00"),
                            "creator_membership_id": env["m_id"],
                        }
                    ],
                )
                await db.execute(
                    insert(ApCreditDebitNote),
                    [
                        {
                            "id": uuid.uuid4(),
                            "tenant_id": org_id,
                            "note_type": ApNoteType.DEBIT_NOTE.value,
                            "series_prefix": "DNAP",
                            "original_bill_id": bill_id,
                            "supplier_id": env["sup_id"],
                            "supplier_note_number": "N-5001",
                            "normalized_supplier_note_number": "N-5001",
                            "supplier_note_date": today,
                            "supplier_note_fy_code": f"FY{today.year}",
                            "posting_date": today,
                            "fiscal_year_id": env["fy_id"],
                            "fiscal_period_id": env["period_id"],
                            "status": ApNoteStatus.DRAFT.value,
                            "reason_code": ApNoteReasonCode.PRICE_CORRECTION.value,
                            "currency": "INR",
                            "supply_type": "non_gst",
                            "taxable_subtotal": Decimal("1.00"),
                            "grand_total": Decimal("1.00"),
                            "creator_membership_id": env["m_id"],
                        }
                    ],
                )
            rb3 = await c.get("/api/v1/finance/bills/export")
            rn3 = await c.get("/api/v1/finance/ap-notes/export")
            assert rb3.status_code == 400
            assert rn3.status_code == 400
            assert await _audit_count(factory, org_id, "finance.ap_bills.exported") == 2
            assert await _audit_count(factory, org_id, "finance.ap_notes.exported") == 2
    finally:
        await env["engine"].dispose()


@pytest.mark.asyncio
async def test_ar_invoices_csv_export_limits_4999_5000_5001() -> None:
    env = await _make_export_env()
    factory = env["factory"]
    org_id = env["org_id"]
    today = env["today"]
    app = _bind_app(factory, env["p"])
    try:
        async with factory.begin() as db:
            await db.execute(
                insert(ArInvoice),
                [
                    {
                        "id": uuid.uuid4(),
                        "tenant_id": org_id,
                        "crm_account_id": env["cust_id"],
                        "status": InvoiceStatus.DRAFT.value,
                        "invoice_date": today,
                        "due_date": today,
                        "currency": "INR",
                        "supply_type": "non_gst",
                        "price_mode": "exclusive",
                        "customer_name_snapshot": "=FORMULA_CUST",
                        "taxable_subtotal": Decimal("10.00"),
                        "grand_total": Decimal("10.00"),
                        "creator_membership_id": env["m_id"],
                    }
                    for _ in range(EXPORT_MAX_ROWS - 1)
                ],
            )
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            r1 = await c.get("/api/v1/finance/invoices/export")
            assert r1.status_code == 200 and _csv_data_rows(r1.text) == EXPORT_MAX_ROWS - 1
            assert "'=FORMULA_CUST" in r1.text

            async with factory.begin() as db:
                await db.execute(
                    insert(ArInvoice),
                    [
                        {
                            "id": uuid.uuid4(),
                            "tenant_id": org_id,
                            "crm_account_id": env["cust_id"],
                            "status": InvoiceStatus.DRAFT.value,
                            "invoice_date": today,
                            "due_date": today,
                            "currency": "INR",
                            "supply_type": "non_gst",
                            "price_mode": "exclusive",
                            "customer_name_snapshot": "Cust",
                            "taxable_subtotal": Decimal("10.00"),
                            "grand_total": Decimal("10.00"),
                            "creator_membership_id": env["m_id"],
                        }
                    ],
                )
            r2 = await c.get("/api/v1/finance/invoices/export")
            assert r2.status_code == 200 and _csv_data_rows(r2.text) == EXPORT_MAX_ROWS

            async with factory.begin() as db:
                await db.execute(
                    insert(ArInvoice),
                    [
                        {
                            "id": uuid.uuid4(),
                            "tenant_id": org_id,
                            "crm_account_id": env["cust_id"],
                            "status": InvoiceStatus.DRAFT.value,
                            "invoice_date": today,
                            "due_date": today,
                            "currency": "INR",
                            "supply_type": "non_gst",
                            "price_mode": "exclusive",
                            "customer_name_snapshot": "Cust",
                            "taxable_subtotal": Decimal("10.00"),
                            "grand_total": Decimal("10.00"),
                            "creator_membership_id": env["m_id"],
                        }
                    ],
                )
            r3 = await c.get("/api/v1/finance/invoices/export")
            assert r3.status_code == 400
            assert await _audit_count(factory, org_id, "finance.invoice.exported") == 2
    finally:
        await env["engine"].dispose()


@pytest.mark.asyncio
async def test_finance_journals_and_trial_balance_csv_export_limits_4999_5000_5001() -> None:
    env = await _make_export_env()
    factory = env["factory"]
    org_id = env["org_id"]
    today = env["today"]
    app = _bind_app(factory, env["p"])
    try:
        # Split TB lines across 50 posted JEs (100 lines max per JE) to satisfy line_number CHECK.
        tb_je_ids = [uuid.uuid4() for _ in range(50)]
        tb_last_je_id = tb_je_ids[-1]
        draft_je_count = EXPORT_MAX_ROWS - 1 - len(tb_je_ids)
        async with factory.begin() as db:
            await db.execute(
                insert(FinJournalEntry),
                [
                    {
                        "id": uuid.uuid4(),
                        "tenant_id": org_id,
                        "entry_number": f"JE-E-{i:05d}",
                        "fiscal_period_id": env["period_id"],
                        "posting_date": today,
                        "source_module": "manual",
                        "currency": "INR",
                        "description": "=FORMULA_JE",
                        "status": "draft",
                        "total_debit": Decimal("1.00"),
                        "total_credit": Decimal("1.00"),
                        "creator_membership_id": env["m_id"],
                    }
                    for i in range(draft_je_count)
                ]
                + [
                    {
                        "id": jid,
                        "tenant_id": org_id,
                        "entry_number": f"JE-TB-{idx:02d}",
                        "fiscal_period_id": env["period_id"],
                        "posting_date": today,
                        "source_module": "manual",
                        "currency": "INR",
                        "description": "tb seed",
                        "status": "posted",
                        "total_debit": Decimal("1.00"),
                        "total_credit": Decimal("1.00"),
                        "creator_membership_id": env["m_id"],
                        "posted_by_membership_id": env["m_id"],
                        "posted_at": datetime.now(UTC),
                    }
                    for idx, jid in enumerate(tb_je_ids)
                ],
            )
            extra_accts = [
                {
                    "id": uuid.uuid4(),
                    "tenant_id": org_id,
                    "code": f"9{i:04d}",
                    "name": f"TB Acct {i}",
                    "account_type": AccountType.EXPENSE.value,
                    "normal_balance": NormalBalance.DEBIT.value,
                    "is_group": False,
                    "is_system": False,
                    "is_active": True,
                }
                for i in range(EXPORT_MAX_ROWS - 1)
            ]
            await db.execute(insert(FinAccount), extra_accts)
            await db.execute(
                insert(FinJournalLine),
                [
                    {
                        "tenant_id": org_id,
                        "journal_entry_id": tb_je_ids[idx // 100],
                        "line_number": (idx % 100) + 1,
                        "account_id": a["id"],
                        "currency": "INR",
                        "debit_amount": Decimal("1.00"),
                        "credit_amount": Decimal("0.00"),
                    }
                    for idx, a in enumerate(extra_accts)
                ],
            )

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            # Both Journals and TB have exactly 4,999 rows -> OK
            rj4999 = await c.get("/api/v1/finance/journals/export")
            assert rj4999.status_code == 200 and _csv_data_rows(rj4999.text) == EXPORT_MAX_ROWS - 1
            assert "'=FORMULA_JE" in rj4999.text
            rtb4999 = await c.get(
                "/api/v1/finance/reports/trial-balance/export",
                params={"to_date": today.isoformat()},
            )
            assert rtb4999.status_code == 200
            assert _csv_data_rows(rtb4999.text) == EXPORT_MAX_ROWS - 1

            # +1 journal (5,000) + +1 TB account with line (5,000) -> OK
            a5000_id = uuid.uuid4()
            async with factory.begin() as db:
                await db.execute(
                    insert(FinJournalEntry),
                    [
                        {
                            "id": uuid.uuid4(),
                            "tenant_id": org_id,
                            "entry_number": "JE-E-5000",
                            "fiscal_period_id": env["period_id"],
                            "posting_date": today,
                            "source_module": "manual",
                            "currency": "INR",
                            "description": "extra",
                            "status": "draft",
                            "total_debit": Decimal("1.00"),
                            "total_credit": Decimal("1.00"),
                            "creator_membership_id": env["m_id"],
                        }
                    ],
                )
                await db.execute(
                    insert(FinAccount),
                    [
                        {
                            "id": a5000_id,
                            "tenant_id": org_id,
                            "code": "99990",
                            "name": "TB Acct 5000",
                            "account_type": AccountType.EXPENSE.value,
                            "normal_balance": NormalBalance.DEBIT.value,
                            "is_group": False,
                            "is_system": False,
                            "is_active": True,
                        }
                    ],
                )
                await db.execute(
                    insert(FinJournalLine),
                    [
                        {
                            "tenant_id": org_id,
                            "journal_entry_id": tb_last_je_id,
                            "line_number": 100,
                            "account_id": a5000_id,
                            "currency": "INR",
                            "debit_amount": Decimal("1.00"),
                            "credit_amount": Decimal("0.00"),
                        }
                    ],
                )
            rj5000 = await c.get("/api/v1/finance/journals/export")
            assert rj5000.status_code == 200 and _csv_data_rows(rj5000.text) == EXPORT_MAX_ROWS
            rtb5000 = await c.get(
                "/api/v1/finance/reports/trial-balance/export",
                params={"to_date": today.isoformat()},
            )
            assert rtb5000.status_code == 200 and _csv_data_rows(rtb5000.text) == EXPORT_MAX_ROWS

            # +1 journal (5,001) + +1 TB account with line (5,001) -> BOTH MUST reject 400
            a5001_id = uuid.uuid4()
            async with factory.begin() as db:
                await db.execute(
                    insert(FinJournalEntry),
                    [
                        {
                            "id": uuid.uuid4(),
                            "tenant_id": org_id,
                            "entry_number": "JE-E-5001",
                            "fiscal_period_id": env["period_id"],
                            "posting_date": today,
                            "source_module": "manual",
                            "currency": "INR",
                            "description": "extra 5001",
                            "status": "draft",
                            "total_debit": Decimal("1.00"),
                            "total_credit": Decimal("1.00"),
                            "creator_membership_id": env["m_id"],
                        }
                    ],
                )
                await db.execute(
                    insert(FinAccount),
                    [
                        {
                            "id": a5001_id,
                            "tenant_id": org_id,
                            "code": "99991",
                            "name": "TB Acct 5001",
                            "account_type": AccountType.EXPENSE.value,
                            "normal_balance": NormalBalance.DEBIT.value,
                            "is_group": False,
                            "is_system": False,
                            "is_active": True,
                        }
                    ],
                )
                await db.execute(
                    insert(FinJournalLine),
                    [
                        {
                            "tenant_id": org_id,
                            "journal_entry_id": tb_je_ids[0],
                            "line_number": 101,
                            "account_id": a5001_id,
                            "currency": "INR",
                            "debit_amount": Decimal("1.00"),
                            "credit_amount": Decimal("0.00"),
                        }
                    ],
                )
            rj5001 = await c.get("/api/v1/finance/journals/export")
            rtb5001 = await c.get(
                "/api/v1/finance/reports/trial-balance/export",
                params={"to_date": today.isoformat()},
            )
            assert rj5001.status_code == 400
            assert rtb5001.status_code == 400
            assert await _audit_count(factory, org_id, "finance.journal.exported") == 2
            assert await _audit_count(factory, org_id, "finance.report.exported") == 2
    finally:
        await env["engine"].dispose()


@pytest.mark.asyncio
async def test_payments_receipts_and_supplier_payments_csv_export_limits_4999_5000_5001() -> None:
    env = await _make_export_env()
    factory = env["factory"]
    org_id = env["org_id"]
    today = env["today"]
    app = _bind_app(factory, env["p"])
    try:
        async with factory.begin() as db:
            for direction, party_col, party_id, adv_code in [
                (PaymentDirection.RECEIPT.value, "crm_account_id", env["cust_id"], "2410"),
                (
                    PaymentDirection.SUPPLIER_PAYMENT.value,
                    "supplier_id",
                    env["sup_id"],
                    "1410",
                ),
            ]:
                await db.execute(
                    insert(FinPayment),
                    [
                        {
                            "id": uuid.uuid4(),
                            "tenant_id": org_id,
                            "direction": direction,
                            party_col: party_id,
                            "payment_account_id": env["pa_id"],
                            "advance_account_id": env["accts"][adv_code],
                            "currency": "INR",
                            "gross_amount": Decimal("10.00"),
                            "effective_date": today,
                            "method": "bank_transfer",
                            "raw_reference": "=FORMULA_REF",
                            "status": PaymentStatus.DRAFT.value,
                            "maker_membership_id": env["m_id"],
                            "last_editor_membership_id": env["m_id"],
                        }
                        for _ in range(EXPORT_MAX_ROWS - 1)
                    ],
                )

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            rr1 = await c.get("/api/v1/finance/receipts/export")
            rs1 = await c.get("/api/v1/finance/supplier-payments/export")
            assert rr1.status_code == 200 and _csv_data_rows(rr1.text) == EXPORT_MAX_ROWS - 1
            assert "'=FORMULA_REF" in rr1.text
            assert rs1.status_code == 200 and _csv_data_rows(rs1.text) == EXPORT_MAX_ROWS - 1

            for step, expected_status, expected_rows in [
                (5000, 200, EXPORT_MAX_ROWS),
                (5001, 400, None),
            ]:
                async with factory.begin() as db:
                    for direction, party_col, party_id, adv_code in [
                        (PaymentDirection.RECEIPT.value, "crm_account_id", env["cust_id"], "2410"),
                        (
                            PaymentDirection.SUPPLIER_PAYMENT.value,
                            "supplier_id",
                            env["sup_id"],
                            "1410",
                        ),
                    ]:
                        await db.execute(
                            insert(FinPayment),
                            [
                                {
                                    "id": uuid.uuid4(),
                                    "tenant_id": org_id,
                                    "direction": direction,
                                    party_col: party_id,
                                    "payment_account_id": env["pa_id"],
                                    "advance_account_id": env["accts"][adv_code],
                                    "currency": "INR",
                                    "gross_amount": Decimal("10.00"),
                                    "effective_date": today,
                                    "method": "bank_transfer",
                                    "raw_reference": f"REF-{step}",
                                    "status": PaymentStatus.DRAFT.value,
                                    "maker_membership_id": env["m_id"],
                                    "last_editor_membership_id": env["m_id"],
                                }
                            ],
                        )
                rr = await c.get("/api/v1/finance/receipts/export")
                rs = await c.get("/api/v1/finance/supplier-payments/export")
                assert rr.status_code == expected_status
                assert rs.status_code == expected_status
                if expected_rows is not None:
                    assert _csv_data_rows(rr.text) == expected_rows
                    assert _csv_data_rows(rs.text) == expected_rows

            assert await _audit_count(factory, org_id, "finance.receipts.exported") == 2
            assert await _audit_count(factory, org_id, "finance.supplier_payments.exported") == 2
    finally:
        await env["engine"].dispose()
