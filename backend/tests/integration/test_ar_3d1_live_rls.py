"""Live PostgreSQL acceptance tests for Phase 3D-1 AR/GST RLS, triggers, races & tie-out.

Executed only when RUN_LIVE_INFRA_TESTS=1 against an isolated PostgreSQL instance
(CI ephemeral Postgres or `business_suite_qa` guarded via `db_target_guard.py` — A11).
All runtime queries connect strictly as `app_runtime` (NOBYPASSRLS).
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import date
from decimal import Decimal

import pytest
from app.core.config import get_settings
from app.core.database import set_tenant_context
from app.core.db_target_guard import (
    is_target_guard_required,
    verify_async_connection_target,
)
from app.core.exceptions import AppError
from app.modules.ar.gst import compute_gstin_check_char
from app.modules.ar.invoices_service import (
    create_invoice,
    create_invoice_from_order,
    issue_invoice,
    void_invoice,
)
from app.modules.ar.models import (
    InvoicePriceMode,
    NoteReasonCode,
    NoteType,
    TaxRegime,
)
from app.modules.ar.notes_service import create_note, issue_note
from app.modules.ar.reconciliation_service import get_ar_control_reconciliation
from app.modules.ar.schemas import (
    ArInvoiceCreate,
    ArInvoiceFromOrderLineRequest,
    ArInvoiceFromOrderRequest,
    ArInvoiceLineInput,
    ArIssueRequest,
    ArNoteCreate,
    ArNoteLineInput,
    ArVoidRequest,
    TaxRateCreate,
)
from app.modules.ar.tax_rates_service import create_tax_rate
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.models import CrmAccount
from app.modules.finance.coa_service import initialize_finance, list_accounts
from app.modules.finance.models import JournalSourceModule, PartnerType
from app.modules.finance.posting_service import post_system_journal_entry
from app.modules.finance.reports_service import generate_trial_balance
from app.modules.finance.schemas import FinanceInitializeRequest, JournalLineInput
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.organizations.schemas import OrganizationSettingUpdate
from app.modules.organizations.service import update_organization_settings
from app.modules.rbac.catalog import ALL_PERMISSIONS
from app.modules.sales.models import (
    InvoicingStatus,
    SalesOrder,
    SalesOrderLine,
    SalesOrderStatus,
    SalesProduct,
)
from app.modules.users.models import OrganizationMembership, User
from app.scripts.backfill_ar_3d1 import backfill_ar_coa_accounts
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_LIVE_INFRA_TESTS") != "1",
        reason="RUN_LIVE_INFRA_TESTS != 1; skipping live PostgreSQL AR 3D-1 tests.",
    ),
]


def _gstin(state: str, body: str = "AABCU9603R") -> str:
    base14 = f"{state}{body}1Z"
    return base14 + compute_gstin_check_char(base14)


async def _seed_live_ar_tenant(
    factory: async_sessionmaker[AsyncSession],
    *,
    state_code: str = "27",
) -> tuple[
    Organization,
    TenantPrincipalContext,
    TenantPrincipalContext,
    dict[str, uuid.UUID],
    CrmAccount,
    CrmAccount,
    uuid.UUID,
    uuid.UUID,
]:
    async with factory.begin() as db:
        org_id = uuid.uuid4()
        await set_tenant_context(db, org_id)
        u1 = User(id=uuid.uuid4(), email=f"c-{uuid.uuid4().hex[:8]}@ar.test", password_hash="$x")
        u2 = User(id=uuid.uuid4(), email=f"i-{uuid.uuid4().hex[:8]}@ar.test", password_hash="$x")
        org = Organization(id=org_id, name="Live AR India", slug=f"lar-{uuid.uuid4().hex[:8]}")
        db.add_all([u1, u2, org])
        await db.flush()
        db.add(OrganizationSetting(tenant_id=org.id, default_currency="INR"))
        m1 = OrganizationMembership(tenant_id=org.id, user_id=u1.id, status="active")
        m2 = OrganizationMembership(tenant_id=org.id, user_id=u2.id, status="active")
        db.add_all([m1, m2])
        await db.flush()

        all_perms = frozenset(spec.code for spec in ALL_PERMISSIONS)
        creator = TenantPrincipalContext(
            user_id=u1.id,
            email=u1.email,
            session_id=uuid.uuid4(),
            active_organization_id=org.id,
            membership_id=m1.id,
            permissions=all_perms,
        )
        issuer = TenantPrincipalContext(
            user_id=u2.id,
            email=u2.email,
            session_id=uuid.uuid4(),
            active_organization_id=org.id,
            membership_id=m2.id,
            permissions=all_perms,
        )
        await initialize_finance(
            db,
            principal=creator,
            payload=FinanceInitializeRequest(
                functional_currency="INR",
                fiscal_year_start_month=4,
                initial_fiscal_year_start_year=2026,
            ),
            idempotency_key=f"init-{org.id}",
        )
        await update_organization_settings(
            db,
            tenant_id=org.id,
            actor_user_id=creator.user_id,
            actor_membership_id=creator.membership_id,
            payload=OrganizationSettingUpdate(
                gst_registered=True,
                gst_state_code=state_code,
                gstin=_gstin(state_code, "AAPFU0939F"),
                einvoice_applicability="not_applicable",
                invoice_rounding_mode="rupee_nearest",
                allow_self_issue_invoice=False,
            ),
        )
        accts = (await list_accounts(db, principal=creator, limit=100)).items
        by_code = {a.code: a.id for a in accts}

        # Test rates (test data only — A4)
        tr18 = await create_tax_rate(
            db,
            principal=creator,
            payload=TaxRateCreate(
                code="GST18",
                name="Test 18%",
                tax_regime=TaxRegime.GST,
                rate_pct=Decimal("18.000"),
                cgst_rate_pct=Decimal("9.000"),
                sgst_rate_pct=Decimal("9.000"),
                igst_rate_pct=Decimal("18.000"),
                output_cgst_account_id=by_code["2310"],
                output_sgst_account_id=by_code["2320"],
                output_igst_account_id=by_code["2330"],
                effective_from=date(2026, 4, 1),
            ),
            idempotency_key=f"tr18-{org.id}",
        )
        tr5 = await create_tax_rate(
            db,
            principal=creator,
            payload=TaxRateCreate(
                code="GST5",
                name="Test 5%",
                tax_regime=TaxRegime.GST,
                rate_pct=Decimal("5.000"),
                cgst_rate_pct=Decimal("2.500"),
                sgst_rate_pct=Decimal("2.500"),
                igst_rate_pct=Decimal("5.000"),
                output_cgst_account_id=by_code["2310"],
                output_sgst_account_id=by_code["2320"],
                output_igst_account_id=by_code["2330"],
                effective_from=date(2026, 4, 1),
            ),
            idempotency_key=f"tr5-{org.id}",
        )
        intra_buyer = CrmAccount(
            id=uuid.uuid4(),
            tenant_id=org.id,
            name="Intra MH Buyer",
            currency="INR",
            tax_registration_type="registered",
            tax_id=_gstin("27", "BBBCU9603R"),
            country_code="IN",
            state_code="27",
            billing_address={"state_code": "27"},
        )
        inter_buyer = CrmAccount(
            id=uuid.uuid4(),
            tenant_id=org.id,
            name="Inter KA Buyer",
            currency="INR",
            tax_registration_type="registered",
            tax_id=_gstin("29", "CCBCU9603R"),
            country_code="IN",
            state_code="29",
            billing_address={"state_code": "29"},
        )
        db.add_all([intra_buyer, inter_buyer])
        await db.flush()
    return org, creator, issuer, by_code, intra_buyer, inter_buyer, tr18.id, tr5.id


async def test_ar_3d1_live_rls_triggers_races_rollback_and_manual_tieout() -> None:
    """Verify FORCE RLS, triggers, races, gapless rollback, double-post, and tie-out."""
    get_settings.cache_clear()
    settings = get_settings()
    engine = create_async_engine(
        settings.sqlalchemy_database_url,
        pool_pre_ping=True,
        pool_size=6,
        max_overflow=4,
    )
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with engine.connect() as probe_conn:
            if is_target_guard_required():
                await verify_async_connection_target(probe_conn, role_kind="runtime")
            role_name = (await probe_conn.execute(text("SELECT current_user"))).scalar_one()
            assert role_name == "app_runtime" or role_name.startswith("qa_runtime")

        org_a, creator_a, issuer_a, code_a, mh_a, ka_a, tr18_a, tr5_a = (
            await _seed_live_ar_tenant(factory)
        )
        org_b, creator_b, issuer_b, code_b, mh_b, _, tr18_b, _ = (
            await _seed_live_ar_tenant(factory)
        )

        # 1. Manual accounting tie-out:
        #    - Inv 1 (Apr 10, intra 18% exclusive): 1000.00 + 90 + 90 = 1180.00
        #    - Inv 2 (Apr 12, inter 5% inclusive): 105.00 -> taxable 100.00 + IGST 5.00 = 105.00
        #    - Inv 3 (Apr 14, intra 18% exclusive + Sec 170 round-off): 100.42 -> 118.50 -> 119.00
        #    - Credit Note against Inv 1 (Apr 15, 20% qty): 200.00 + 18 + 18 = 236.00
        #    - Void Inv 3 on Apr 18 (same period) -> retains INV-2627-000003, nets GL to 0.00
        async with factory.begin() as db:
            await set_tenant_context(db, org_a.id)
            inv1_d = await create_invoice(
                db,
                principal=creator_a,
                payload=ArInvoiceCreate(
                    crm_account_id=mh_a.id,
                    invoice_date=date(2026, 4, 10),
                    due_date=date(2026, 4, 30),
                    price_mode=InvoicePriceMode.EXCLUSIVE,
                    lines=[
                        ArInvoiceLineInput(
                            tax_rate_id=tr18_a,
                            revenue_account_id=code_a["4100"],
                            description="Item A",
                            product_type="service",
                            hsn_sac_code="9983",
                            quantity=Decimal("10"),
                            unit_price=Decimal("100.00"),
                        )
                    ],
                ),
                idempotency_key=f"tie-1-{org_a.id}",
            )
            inv1 = await issue_invoice(
                db,
                principal=issuer_a,
                invoice_id=inv1_d.id,
                payload=ArIssueRequest(expected_version=1),
                idempotency_key=f"tie-1-i-{org_a.id}",
            )
            assert inv1.invoice_number == "INV-2627-000001"
            assert inv1.grand_total == Decimal("1180.00")

            inv2_d = await create_invoice(
                db,
                principal=creator_a,
                payload=ArInvoiceCreate(
                    crm_account_id=ka_a.id,
                    invoice_date=date(2026, 4, 12),
                    due_date=date(2026, 4, 30),
                    price_mode=InvoicePriceMode.INCLUSIVE,
                    lines=[
                        ArInvoiceLineInput(
                            tax_rate_id=tr5_a,
                            revenue_account_id=code_a["4100"],
                            description="Item B",
                            product_type="service",
                            hsn_sac_code="9983",
                            quantity=Decimal("1"),
                            unit_price=Decimal("105.00"),
                        )
                    ],
                ),
                idempotency_key=f"tie-2-{org_a.id}",
            )
            inv2 = await issue_invoice(
                db,
                principal=issuer_a,
                invoice_id=inv2_d.id,
                payload=ArIssueRequest(expected_version=1),
                idempotency_key=f"tie-2-i-{org_a.id}",
            )
            assert inv2.invoice_number == "INV-2627-000002"
            assert inv2.taxable_subtotal == Decimal("100.00")
            assert inv2.igst_total == Decimal("5.00")
            assert inv2.grand_total == Decimal("105.00")

            inv3_d = await create_invoice(
                db,
                principal=creator_a,
                payload=ArInvoiceCreate(
                    crm_account_id=mh_a.id,
                    invoice_date=date(2026, 4, 14),
                    due_date=date(2026, 4, 30),
                    price_mode=InvoicePriceMode.EXCLUSIVE,
                    lines=[
                        ArInvoiceLineInput(
                            tax_rate_id=tr18_a,
                            revenue_account_id=code_a["4100"],
                            description="Item C",
                            product_type="service",
                            hsn_sac_code="9983",
                            quantity=Decimal("1"),
                            unit_price=Decimal("100.42"),
                        )
                    ],
                ),
                idempotency_key=f"tie-3-{org_a.id}",
            )
            inv3 = await issue_invoice(
                db,
                principal=issuer_a,
                invoice_id=inv3_d.id,
                payload=ArIssueRequest(expected_version=1),
                idempotency_key=f"tie-3-i-{org_a.id}",
            )
            assert inv3.invoice_number == "INV-2627-000003"
            assert inv3.round_off_amount == Decimal("0.50")
            assert inv3.grand_total == Decimal("119.00")

            cn_d = await create_note(
                db,
                principal=creator_a,
                payload=ArNoteCreate(
                    note_type=NoteType.CREDIT_NOTE,
                    original_invoice_id=inv1.id,
                    note_date=date(2026, 4, 15),
                    reason_code=NoteReasonCode.DEFICIENT_SERVICE,
                    reason_text="20% credit",
                    lines=[
                        ArNoteLineInput(
                            original_invoice_line_id=inv1.lines[0].id,
                            quantity=Decimal("2"),
                        )
                    ],
                ),
                idempotency_key=f"tie-cn-{org_a.id}",
            )
            cn = await issue_note(
                db,
                principal=issuer_a,
                note_id=cn_d.id,
                payload=ArIssueRequest(expected_version=1),
                idempotency_key=f"tie-cn-i-{org_a.id}",
            )
            assert cn.note_number == "CN-2627-000001"
            assert cn.grand_total == Decimal("236.00")

            await void_invoice(
                db,
                principal=issuer_a,
                invoice_id=inv3.id,
                payload=ArVoidRequest(
                    expected_version=inv3.version,
                    void_date=date(2026, 4, 18),
                    reason="Mistake",
                ),
                idempotency_key=f"tie-v3-{org_a.id}",
            )

            # Historical as-of reconciliation checks (A3, A22)
            r14 = await get_ar_control_reconciliation(
                db, principal=issuer_a, as_of_date=date(2026, 4, 14)
            )
            assert r14.subledger_balance == Decimal("1404.00")  # 1180 + 105 + 119
            assert r14.gl_control_balance == Decimal("1404.00")
            assert r14.is_reconciled is True

            r15 = await get_ar_control_reconciliation(
                db, principal=issuer_a, as_of_date=date(2026, 4, 15)
            )
            assert r15.subledger_balance == Decimal("1168.00")  # 1404 - 236
            assert r15.gl_control_balance == Decimal("1168.00")
            assert r15.is_reconciled is True

            r18 = await get_ar_control_reconciliation(
                db, principal=issuer_a, as_of_date=date(2026, 4, 18)
            )
            assert r18.subledger_balance == Decimal("1049.00")  # 1168 - 119
            assert r18.gl_control_balance == Decimal("1049.00")
            assert r18.is_reconciled is True

            tb = await generate_trial_balance(db, principal=issuer_a, to_date=date(2026, 4, 30))
            assert tb.is_balanced is True

        # 2. FORCE RLS fail-closed (no tenant context returns 0 rows)
        async with factory() as db:
            cnt = (await db.execute(text("SELECT COUNT(*) FROM ar_invoices"))).scalar_one()
            assert cnt == 0

        # 3. Direct SQL immutability trigger rejects UPDATE/DELETE on issued invoice & lines
        async with factory.begin() as db:
            await set_tenant_context(db, org_a.id)
            with pytest.raises(DBAPIError):
                await db.execute(
                    text("DELETE FROM ar_invoices WHERE id = :id"), {"id": str(inv1.id)}
                )
        async with factory.begin() as db:
            await set_tenant_context(db, org_a.id)
            with pytest.raises(DBAPIError):
                await db.execute(
                    text("UPDATE ar_invoice_lines SET quantity = 99 WHERE invoice_id = :id"),
                    {"id": str(inv1.id)},
                )

        # 4. Cross-tenant composite FK rejected
        async with factory.begin() as db:
            await set_tenant_context(db, org_a.id)
            with pytest.raises(IntegrityError, match="fk_ar_invoices_tenant_account"):
                await db.execute(
                    text(
                        "INSERT INTO ar_invoices (id, tenant_id, crm_account_id, status, "
                        "invoice_date, due_date, currency, supply_type, price_mode, "
                        "creator_membership_id) VALUES "
                        "(:id, :tid, :acct, 'draft', '2026-04-20', '2026-04-30', 'INR', "
                        "'intra_state', 'exclusive', :mem)"
                    ),
                    {
                        "id": str(uuid.uuid4()),
                        "tid": str(org_a.id),
                        "acct": str(mh_b.id),  # belongs to org_b!
                        "mem": str(creator_a.membership_id),
                    },
                )

        # 5. Double-post GL protection (`duplicate_source_posting`)
        async with factory.begin() as db:
            await set_tenant_context(db, org_a.id)
            with pytest.raises(AppError) as dup_exc:
                await post_system_journal_entry(
                    db,
                    tenant_id=org_a.id,
                    source_module=JournalSourceModule.AR,
                    source_type="ar_invoice",
                    source_id=inv1.id,
                    source_event="issued",
                    posting_date=date(2026, 4, 10),
                    description="Duplicate attempt",
                    lines=[
                        JournalLineInput(
                            account_id=code_a["1200"],
                            debit_amount=Decimal("10.00"),
                            credit_amount=Decimal("0.00"),
                            partner_type=PartnerType.CRM_ACCOUNT,
                            partner_id=mh_a.id,
                        ),
                        JournalLineInput(
                            account_id=code_a["4100"],
                            debit_amount=Decimal("0.00"),
                            credit_amount=Decimal("10.00"),
                        ),
                    ],
                    actor_membership_id=issuer_a.membership_id,
                )
            assert dup_exc.value.code == "duplicate_source_posting"

        # 6. Concurrent invoice-from-order over-invoicing race (strictly [200, 409])
        async with factory.begin() as db:
            await set_tenant_context(db, org_b.id)
            prod = SalesProduct(
                id=uuid.uuid4(),
                tenant_id=org_b.id,
                sku=f"RACE-{uuid.uuid4().hex[:6]}",
                name="Race Item",
                product_type="service",
                currency="INR",
                default_unit_price=Decimal("100.0000"),
                hsn_sac_code="9983",
                default_tax_rate_id=tr18_b,
            )
            so = SalesOrder(
                id=uuid.uuid4(),
                tenant_id=org_b.id,
                order_number=f"SO-2026-{uuid.uuid4().hex[:6]}",
                account_id=mh_b.id,
                status=SalesOrderStatus.CONFIRMED.value,
                invoicing_status=InvoicingStatus.HANDED_OFF.value,
                invoicing_handoff_at=mh_b.created_at,
                currency="INR",
                subtotal_amount=Decimal("100.00"),
                discount_total=Decimal("0.00"),
                grand_total=Decimal("100.00"),
                confirmed_at=mh_b.created_at,
            )
            db.add_all([prod, so])
            await db.flush()
            sol = SalesOrderLine(
                id=uuid.uuid4(),
                tenant_id=org_b.id,
                order_id=so.id,
                product_id=prod.id,
                line_number=1,
                sku_snapshot=prod.sku,
                name_snapshot=prod.name,
                unit_of_measure="unit",
                quantity=Decimal("1.0000"),
                unit_price=Decimal("100.0000"),
                discount_pct=Decimal("0.00"),
                line_total=Decimal("100.00"),
                currency="INR",
            )
            db.add(sol)
            await db.flush()
            d1 = await create_invoice_from_order(
                db,
                principal=creator_b,
                order_id=so.id,
                payload=ArInvoiceFromOrderRequest(
                    invoice_date=date(2026, 4, 20),
                    due_date=date(2026, 4, 30),
                    lines=[
                        ArInvoiceFromOrderLineRequest(
                            sales_order_line_id=sol.id, quantity=Decimal("1")
                        )
                    ],
                ),
                idempotency_key=f"race-d1-{org_b.id}",
            )
            d2 = await create_invoice_from_order(
                db,
                principal=creator_b,
                order_id=so.id,
                payload=ArInvoiceFromOrderRequest(
                    invoice_date=date(2026, 4, 20),
                    due_date=date(2026, 4, 30),
                    lines=[
                        ArInvoiceFromOrderLineRequest(
                            sales_order_line_id=sol.id, quantity=Decimal("1")
                        )
                    ],
                ),
                idempotency_key=f"race-d2-{org_b.id}",
            )

        async def _try_issue(inv_id: uuid.UUID, key: str) -> str:
            try:
                async with factory.begin() as s:
                    await set_tenant_context(s, org_b.id)
                    await issue_invoice(
                        s,
                        principal=issuer_b,
                        invoice_id=inv_id,
                        payload=ArIssueRequest(expected_version=1),
                        idempotency_key=key,
                    )
                return "ok"
            except AppError as exc:
                return exc.code

        results = await asyncio.gather(
            _try_issue(d1.id, f"race-i1-{org_b.id}"),
            _try_issue(d2.id, f"race-i2-{org_b.id}"),
        )
        assert sorted(results) == ["ok", "order_not_ready_for_invoicing"]

        # 6b. Partial-invoicing over-invoicing race (qty 5: 1 issued -> partially_invoiced,
        #     then concurrent 3 vs 3 -> winner leaves 4/5 billed, loser hits over_invoicing_blocked)
        async with factory.begin() as db:
            await set_tenant_context(db, org_b.id)
            so_p = SalesOrder(
                id=uuid.uuid4(),
                tenant_id=org_b.id,
                order_number=f"SO-2026-{uuid.uuid4().hex[:6]}",
                account_id=mh_b.id,
                status=SalesOrderStatus.CONFIRMED.value,
                invoicing_status=InvoicingStatus.HANDED_OFF.value,
                invoicing_handoff_at=mh_b.created_at,
                currency="INR",
                subtotal_amount=Decimal("500.00"),
                discount_total=Decimal("0.00"),
                grand_total=Decimal("500.00"),
                confirmed_at=mh_b.created_at,
            )
            db.add(so_p)
            await db.flush()
            sol_p = SalesOrderLine(
                id=uuid.uuid4(),
                tenant_id=org_b.id,
                order_id=so_p.id,
                product_id=prod.id,
                line_number=1,
                sku_snapshot=prod.sku,
                name_snapshot=prod.name,
                unit_of_measure="unit",
                quantity=Decimal("5.0000"),
                unit_price=Decimal("100.0000"),
                discount_pct=Decimal("0.00"),
                line_total=Decimal("500.00"),
                currency="INR",
            )
            db.add(sol_p)
            await db.flush()
            dp0 = await create_invoice_from_order(
                db,
                principal=creator_b,
                order_id=so_p.id,
                payload=ArInvoiceFromOrderRequest(
                    invoice_date=date(2026, 4, 20),
                    due_date=date(2026, 4, 30),
                    lines=[
                        ArInvoiceFromOrderLineRequest(
                            sales_order_line_id=sol_p.id, quantity=Decimal("1")
                        )
                    ],
                ),
                idempotency_key=f"prace-d0-{org_b.id}",
            )
            issued_p0 = await issue_invoice(
                db,
                principal=issuer_b,
                invoice_id=dp0.id,
                payload=ArIssueRequest(expected_version=1),
                idempotency_key=f"prace-i0-{org_b.id}",
            )
            assert issued_p0.invoice_number == "INV-2627-000002"
            dp1 = await create_invoice_from_order(
                db,
                principal=creator_b,
                order_id=so_p.id,
                payload=ArInvoiceFromOrderRequest(
                    invoice_date=date(2026, 4, 20),
                    due_date=date(2026, 4, 30),
                    lines=[
                        ArInvoiceFromOrderLineRequest(
                            sales_order_line_id=sol_p.id, quantity=Decimal("3")
                        )
                    ],
                ),
                idempotency_key=f"prace-d1-{org_b.id}",
            )
            dp2 = await create_invoice_from_order(
                db,
                principal=creator_b,
                order_id=so_p.id,
                payload=ArInvoiceFromOrderRequest(
                    invoice_date=date(2026, 4, 20),
                    due_date=date(2026, 4, 30),
                    lines=[
                        ArInvoiceFromOrderLineRequest(
                            sales_order_line_id=sol_p.id, quantity=Decimal("3")
                        )
                    ],
                ),
                idempotency_key=f"prace-d2-{org_b.id}",
            )

        p_results = await asyncio.gather(
            _try_issue(dp1.id, f"prace-i1-{org_b.id}"),
            _try_issue(dp2.id, f"prace-i2-{org_b.id}"),
        )
        assert sorted(p_results) == ["ok", "over_invoicing_blocked"]

        # 7. Failed/rolled-back issue + concurrent gapless numbering leave ZERO gaps
        draft_ids: list[uuid.UUID] = []
        async with factory.begin() as db:
            await set_tenant_context(db, org_b.id)
            for idx in range(3):
                dr = await create_invoice(
                    db,
                    principal=creator_b,
                    payload=ArInvoiceCreate(
                        crm_account_id=mh_b.id,
                        invoice_date=date(2026, 4, 21),
                        due_date=date(2026, 4, 30),
                        lines=[
                            ArInvoiceLineInput(
                                tax_rate_id=tr18_b,
                                revenue_account_id=code_b["4100"],
                                description=f"Seq {idx}",
                                product_type="service",
                                hsn_sac_code="9983",
                                quantity=Decimal("1"),
                                unit_price=Decimal("10.00"),
                            )
                        ],
                    ),
                    idempotency_key=f"seq-d-{idx}-{org_b.id}",
                )
                draft_ids.append(dr.id)

        # 7a. Explicit rollback after successful issue_invoice inside tx releases serial
        with pytest.raises(RuntimeError, match="force_rollback"):
            async with factory.begin() as db:
                await set_tenant_context(db, org_b.id)
                rolled = await issue_invoice(
                    db,
                    principal=issuer_b,
                    invoice_id=draft_ids[0],
                    payload=ArIssueRequest(expected_version=1),
                    idempotency_key=f"seq-rb-{draft_ids[0]}",
                )
                assert rolled.invoice_number == "INV-2627-000004"
                raise RuntimeError("force_rollback")

        async def _issue_seq(inv_id: uuid.UUID, key: str) -> str:
            async with factory.begin() as s:
                await set_tenant_context(s, org_b.id)
                res = await issue_invoice(
                    s,
                    principal=issuer_b,
                    invoice_id=inv_id,
                    payload=ArIssueRequest(expected_version=1),
                    idempotency_key=key,
                )
                assert res.invoice_number is not None
                return res.invoice_number

        nums = await asyncio.gather(
            *[_issue_seq(did, f"seq-i-{did}") for did in draft_ids]
        )
        assert sorted(nums) == [
            "INV-2627-000004",
            "INV-2627-000005",
            "INV-2627-000006",
        ]

        # 7b. Decreasing date rejected without advancing sequence
        async with factory.begin() as db:
            await set_tenant_context(db, org_b.id)
            older_d = await create_invoice(
                db,
                principal=creator_b,
                payload=ArInvoiceCreate(
                    crm_account_id=mh_b.id,
                    invoice_date=date(2026, 4, 19),
                    due_date=date(2026, 4, 30),
                    lines=[
                        ArInvoiceLineInput(
                            tax_rate_id=tr18_b,
                            revenue_account_id=code_b["4100"],
                            description="Backdated fail",
                            product_type="service",
                            hsn_sac_code="9983",
                            quantity=Decimal("1"),
                            unit_price=Decimal("10.00"),
                        )
                    ],
                ),
                idempotency_key=f"older-d-{org_b.id}",
            )
        with pytest.raises(AppError) as back_exc:
            async with factory.begin() as db:
                await set_tenant_context(db, org_b.id)
                await issue_invoice(
                    db,
                    principal=issuer_b,
                    invoice_id=older_d.id,
                    payload=ArIssueRequest(expected_version=1),
                    idempotency_key=f"older-i-{org_b.id}",
                )
        assert back_exc.value.code == "invoice_date_before_last_issued"

        async with factory.begin() as db:
            await set_tenant_context(db, org_b.id)
            next_d = await create_invoice(
                db,
                principal=creator_b,
                payload=ArInvoiceCreate(
                    crm_account_id=mh_b.id,
                    invoice_date=date(2026, 4, 22),
                    due_date=date(2026, 4, 30),
                    lines=[
                        ArInvoiceLineInput(
                            tax_rate_id=tr18_b,
                            revenue_account_id=code_b["4100"],
                            description="After fail",
                            product_type="service",
                            hsn_sac_code="9983",
                            quantity=Decimal("1"),
                            unit_price=Decimal("10.00"),
                        )
                    ],
                ),
                idempotency_key=f"next-d-{org_b.id}",
            )
            next_i = await issue_invoice(
                db,
                principal=issuer_b,
                invoice_id=next_d.id,
                payload=ArIssueRequest(expected_version=1),
                idempotency_key=f"next-i-{org_b.id}",
            )
            assert next_i.invoice_number == "INV-2627-000007"

        # 8. Backfill COA idempotency
        async with factory.begin() as db:
            await set_tenant_context(db, org_b.id)
            added, collisions = await backfill_ar_coa_accounts(db, tenant_id=org_b.id)
            assert added == 0
            assert collisions == []
    finally:
        await engine.dispose()
