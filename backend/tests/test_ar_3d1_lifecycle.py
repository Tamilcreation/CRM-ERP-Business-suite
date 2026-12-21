"""End-to-end SQLite lifecycle tests for Phase 3D-1 AR Invoicing, Notes, Recon & Backfill."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from app.common.models import Base
from app.core.exceptions import AppError
from app.modules.ar.invoices_service import (
    create_invoice,
    create_invoice_from_order,
    issue_invoice,
    update_invoice,
    void_invoice,
)
from app.modules.ar.models import (
    ArInvoiceLine,
    FinTaxRate,
    InvoicePriceMode,
    NoteReasonCode,
    NoteType,
    TaxRegime,
)
from app.modules.ar.notes_service import create_note, issue_note, void_note
from app.modules.ar.reconciliation_service import get_ar_control_reconciliation
from app.modules.ar.schemas import (
    ArInvoiceCreate,
    ArInvoiceFromOrderLineRequest,
    ArInvoiceFromOrderRequest,
    ArInvoiceLineInput,
    ArInvoiceUpdate,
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
from app.modules.finance.journals_service import create_journal_entry
from app.modules.finance.models import FinAccount
from app.modules.finance.posting_service import post_journal_entry
from app.modules.finance.schemas import (
    FinanceInitializeRequest,
    JournalEntryCreate,
    JournalLineInput,
    JournalPostRequest,
)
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
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


async def _bootstrap_gst_org(
    *,
    gst_registered: bool = True,
    einvoice_applicability: str = "not_applicable",
    rounding_mode: str = "rupee_nearest",
    allow_self_issue: bool = False,
) -> tuple[
    async_sessionmaker[AsyncSession],
    object,
    Organization,
    TenantPrincipalContext,
    TenantPrincipalContext,
    dict[str, uuid.UUID],
    CrmAccount,
    FinTaxRate,
]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    async with factory.begin() as db:
        u1 = User(id=uuid.uuid4(), email=f"c-{uuid.uuid4().hex[:6]}@ar.test", password_hash="$x")
        u2 = User(id=uuid.uuid4(), email=f"i-{uuid.uuid4().hex[:6]}@ar.test", password_hash="$x")
        org = Organization(id=uuid.uuid4(), name="Acme India", slug=f"ai-{uuid.uuid4().hex[:8]}")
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
                gst_registered=gst_registered,
                gst_state_code="27" if gst_registered else None,
                gstin="27AAPFU0939F1ZV" if gst_registered else None,
                einvoice_applicability=einvoice_applicability,  # type: ignore[arg-type]
                invoice_rounding_mode=rounding_mode,  # type: ignore[arg-type]
                allow_self_issue_invoice=allow_self_issue,
            ),
        )
        accts = (await list_accounts(db, principal=creator, limit=100)).items
        by_code = {a.code: a.id for a in accts}

        # Test GST rate (test data only — A4)
        tr_dto = await create_tax_rate(
            db,
            principal=creator,
            payload=TaxRateCreate(
                code="GST18",
                name="Test GST 18%",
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
            idempotency_key=f"tr-{org.id}",
        )
        tr = (
            await db.execute(select(FinTaxRate).where(FinTaxRate.id == tr_dto.id))
        ).scalar_one()

        from app.modules.ar.gst import compute_gstin_check_char

        buyer_gstin = "27AABCU9603R1Z" + compute_gstin_check_char("27AABCU9603R1Z")
        buyer = CrmAccount(
            id=uuid.uuid4(),
            tenant_id=org.id,
            name="MH Buyer Pvt Ltd",
            currency="INR",
            tax_registration_type="registered",
            tax_id=buyer_gstin,
            country_code="IN",
            state_code="27",
            billing_address={"state_code": "27"},
        )
        db.add(buyer)
        await db.flush()

    return factory, engine, org, creator, issuer, by_code, buyer, tr


@pytest.mark.asyncio
async def test_invoice_issue_sod_einvoice_monotonic_void_and_as_of_recon() -> None:
    factory, engine, org, creator, issuer, by_code, buyer, tr = await _bootstrap_gst_org(
        einvoice_applicability="unknown",
        rounding_mode="rupee_nearest",
    )
    try:
        async with factory.begin() as db:
            # Draft allowed even when einvoice_applicability='unknown' (A5/A20)
            draft = await create_invoice(
                db,
                principal=creator,
                payload=ArInvoiceCreate(
                    crm_account_id=buyer.id,
                    invoice_date=date(2026, 4, 15),
                    due_date=date(2026, 4, 30),
                    price_mode=InvoicePriceMode.EXCLUSIVE,
                    lines=[
                        ArInvoiceLineInput(
                            tax_rate_id=tr.id,
                            revenue_account_id=by_code["4100"],
                            description="Consulting",
                            product_type="service",
                            hsn_sac_code="9983",
                            quantity=Decimal("1"),
                            unit_price=Decimal("100.42"),
                        )
                    ],
                ),
                idempotency_key="inv-1",
            )
            assert draft.invoice_number is None
            # 100.42 + 18% (9.04 + 9.04 = 18.08) = 118.50 -> Sec 170 rounds UP +0.50 to 119.00!
            assert draft.tax_total == Decimal("18.08")
            assert draft.round_off_amount == Decimal("0.50")
            assert draft.grand_total == Decimal("119.00")

            # A14: SoD blocks self-issue by creator
            with pytest.raises(AppError) as sod_exc:
                await issue_invoice(
                    db,
                    principal=creator,
                    invoice_id=draft.id,
                    payload=ArIssueRequest(expected_version=1),
                    idempotency_key="iss-sod",
                )
            assert sod_exc.value.status_code == 403
            assert sod_exc.value.code == "segregation_of_duties_violation"

            # A5/A20: unknown einvoice_applicability blocks B2B GST issuance
            with pytest.raises(AppError) as ei_exc:
                await issue_invoice(
                    db,
                    principal=issuer,
                    invoice_id=draft.id,
                    payload=ArIssueRequest(expected_version=1),
                    idempotency_key="iss-unk",
                )
            assert ei_exc.value.code == "einvoice_applicability_unknown"

            # Admin attests not_applicable
            await update_organization_settings(
                db,
                tenant_id=org.id,
                actor_user_id=creator.user_id,
                actor_membership_id=creator.membership_id,
                payload=OrganizationSettingUpdate(einvoice_applicability="not_applicable"),
            )

            # Issue succeeds!
            issued = await issue_invoice(
                db,
                principal=issuer,
                invoice_id=draft.id,
                payload=ArIssueRequest(expected_version=1),
                idempotency_key="iss-ok-1",
            )
            assert issued.invoice_number == "INV-2627-000001"
            assert issued.status == "issued"

            # A18: decreasing invoice_date in same series is rejected
            older = await create_invoice(
                db,
                principal=creator,
                payload=ArInvoiceCreate(
                    crm_account_id=buyer.id,
                    invoice_date=date(2026, 4, 10),
                    due_date=date(2026, 4, 30),
                    lines=[
                        ArInvoiceLineInput(
                            tax_rate_id=tr.id,
                            revenue_account_id=by_code["4100"],
                            description="Earlier date",
                            product_type="service",
                            hsn_sac_code="9983",
                            quantity=Decimal("1"),
                            unit_price=Decimal("50.00"),
                        )
                    ],
                ),
                idempotency_key="inv-older",
            )
            with pytest.raises(AppError) as date_exc:
                await issue_invoice(
                    db,
                    principal=issuer,
                    invoice_id=older.id,
                    payload=ArIssueRequest(expected_version=1),
                    idempotency_key="iss-older",
                )
            assert date_exc.value.code == "invoice_date_before_last_issued"

            # A16: void outside original fiscal period (May instead of April) blocked
            with pytest.raises(AppError) as per_exc:
                await void_invoice(
                    db,
                    principal=issuer,
                    invoice_id=issued.id,
                    payload=ArVoidRequest(
                        expected_version=issued.version,
                        void_date=date(2026, 5, 2),
                        reason="Too late",
                    ),
                    idempotency_key="void-may",
                )
            assert per_exc.value.code == "void_outside_original_period"

            # A16: void inside original period (April 20) succeeds
            voided = await void_invoice(
                db,
                principal=issuer,
                invoice_id=issued.id,
                payload=ArVoidRequest(
                    expected_version=issued.version,
                    void_date=date(2026, 4, 20),
                    reason="Entered wrong customer",
                ),
                idempotency_key="void-apr",
            )
            assert voided.status == "void"
            assert voided.invoice_number == "INV-2627-000001"

            # A3 / A22: historical as_of reconciliation!
            # On Apr 17 (after issue, before Apr 20 void) -> 119.00 balanced!
            recon_17 = await get_ar_control_reconciliation(
                db, principal=issuer, as_of_date=date(2026, 4, 17)
            )
            assert recon_17.subledger_balance == Decimal("119.00")
            assert recon_17.gl_control_balance == Decimal("119.00")
            assert recon_17.is_reconciled is True

            # On Apr 21 (after void) -> 0.00 balanced!
            recon_21 = await get_ar_control_reconciliation(
                db, principal=issuer, as_of_date=date(2026, 4, 21)
            )
            assert recon_21.subledger_balance == Decimal("0.00")
            assert recon_21.gl_control_balance == Decimal("0.00")
            assert recon_21.is_reconciled is True

            # Manual JE touching 1200 surfaces cleanly as manual_or_other (A3)
            mje = await create_journal_entry(
                db,
                principal=creator,
                payload=JournalEntryCreate(
                    posting_date=date(2026, 4, 22),
                    description="Manual AR adjustment",
                    lines=[
                        JournalLineInput(
                            account_id=by_code["1200"],
                            debit_amount=Decimal("25.00"),
                            credit_amount=Decimal("0.00"),
                        ),
                        JournalLineInput(
                            account_id=by_code["4900"],
                            debit_amount=Decimal("0.00"),
                            credit_amount=Decimal("25.00"),
                        ),
                    ],
                ),
                idempotency_key="mje-1",
            )
            await post_journal_entry(
                db,
                principal=issuer,
                entry_id=mje.id,
                payload=JournalPostRequest(expected_version=mje.version),
                idempotency_key="mje-post-1",
            )
            recon_22 = await get_ar_control_reconciliation(
                db, principal=issuer, as_of_date=date(2026, 4, 22)
            )
            assert recon_22.manual_or_other == Decimal("25.00")
            assert recon_22.ar_module_posted == Decimal("0.00")
            assert recon_22.variance == Decimal("-25.00")
            assert recon_22.is_reconciled is False
    finally:
        await engine.dispose()  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_partial_invoicing_external_block_credit_note_caps_and_no_qty_release() -> None:
    factory, engine, org, creator, issuer, by_code, buyer, tr = await _bootstrap_gst_org(
        rounding_mode="none"
    )
    try:
        async with factory.begin() as db:
            # A1: Legacy externally invoiced SO blocked
            ext_so = SalesOrder(
                id=uuid.uuid4(),
                tenant_id=org.id,
                order_number="SO-2026-000001",
                account_id=buyer.id,
                status=SalesOrderStatus.CONFIRMED.value,
                invoicing_status=InvoicingStatus.INVOICED.value,
                invoicing_handoff_at=buyer.created_at,
                external_invoice_ref="EXT-100",
                currency="INR",
                subtotal_amount=Decimal("100.00"),
                discount_total=Decimal("0.00"),
                grand_total=Decimal("100.00"),
                confirmed_at=buyer.created_at,
            )
            db.add(ext_so)
            await db.flush()
            with pytest.raises(AppError) as ext_exc:
                await create_invoice_from_order(
                    db,
                    principal=creator,
                    order_id=ext_so.id,
                    payload=ArInvoiceFromOrderRequest(
                        invoice_date=date(2026, 4, 10), due_date=date(2026, 4, 20)
                    ),
                    idempotency_key="so-ext",
                )
            assert ext_exc.value.code == "order_invoiced_externally"

            # Confirmed SO for partial invoicing (qty 10)
            prod = SalesProduct(
                id=uuid.uuid4(),
                tenant_id=org.id,
                sku="SVC-001",
                name="Support Retainer",
                product_type="service",
                currency="INR",
                default_unit_price=Decimal("100.0000"),
                hsn_sac_code="9983",
                default_tax_rate_id=tr.id,
            )
            so = SalesOrder(
                id=uuid.uuid4(),
                tenant_id=org.id,
                order_number="SO-2026-000002",
                account_id=buyer.id,
                status=SalesOrderStatus.CONFIRMED.value,
                invoicing_status=InvoicingStatus.HANDED_OFF.value,
                invoicing_handoff_at=buyer.created_at,
                currency="INR",
                subtotal_amount=Decimal("1000.00"),
                discount_total=Decimal("0.00"),
                grand_total=Decimal("1000.00"),
                confirmed_at=buyer.created_at,
            )
            db.add_all([prod, so])
            await db.flush()
            sol = SalesOrderLine(
                id=uuid.uuid4(),
                tenant_id=org.id,
                order_id=so.id,
                product_id=prod.id,
                line_number=1,
                sku_snapshot=prod.sku,
                name_snapshot=prod.name,
                unit_of_measure="unit",
                quantity=Decimal("10.0000"),
                unit_price=Decimal("100.0000"),
                discount_pct=Decimal("0.00"),
                line_total=Decimal("1000.00"),
                currency="INR",
            )
            db.add(sol)
            await db.flush()

            # Partial invoice 1 (qty 4)
            inv1_d = await create_invoice_from_order(
                db,
                principal=creator,
                order_id=so.id,
                payload=ArInvoiceFromOrderRequest(
                    invoice_date=date(2026, 4, 15),
                    due_date=date(2026, 4, 30),
                    lines=[
                        ArInvoiceFromOrderLineRequest(
                            sales_order_line_id=sol.id, quantity=Decimal("4")
                        )
                    ],
                ),
                idempotency_key="so-p1",
            )
            # Draft PATCH replaces full lines array (A13)
            inv1_d = await update_invoice(
                db,
                principal=creator,
                invoice_id=inv1_d.id,
                payload=ArInvoiceUpdate(
                    expected_version=1,
                    lines=[
                        ArInvoiceLineInput(
                            sales_order_line_id=sol.id,
                            product_id=prod.id,
                            tax_rate_id=tr.id,
                            description="Retainer part 1",
                            product_type="service",
                            hsn_sac_code="9983",
                            quantity=Decimal("4"),
                            unit_price=Decimal("100.00"),
                        )
                    ],
                ),
            )
            inv1 = await issue_invoice(
                db,
                principal=issuer,
                invoice_id=inv1_d.id,
                payload=ArIssueRequest(expected_version=inv1_d.version),
                idempotency_key="so-p1-iss",
            )
            await db.refresh(so)
            assert so.invoicing_status == InvoicingStatus.PARTIALLY_INVOICED.value

            # Over-invoicing (qty 7 when only 6 remain) blocked (A2/A12)
            with pytest.raises(AppError) as ov_exc:
                await create_invoice_from_order(
                    db,
                    principal=creator,
                    order_id=so.id,
                    payload=ArInvoiceFromOrderRequest(
                        invoice_date=date(2026, 4, 16),
                        due_date=date(2026, 4, 30),
                        lines=[
                            ArInvoiceFromOrderLineRequest(
                                sales_order_line_id=sol.id, quantity=Decimal("7")
                            )
                        ],
                    ),
                    idempotency_key="so-over",
                )
            assert ov_exc.value.code == "over_invoicing_blocked"

            # Credit note on inv1 (qty 2) — A15 caps enforced!
            inv1_line = (
                await db.execute(
                    select(ArInvoiceLine).where(ArInvoiceLine.invoice_id == inv1.id)
                )
            ).scalar_one()
            cn_d = await create_note(
                db,
                principal=creator,
                payload=ArNoteCreate(
                    note_type=NoteType.CREDIT_NOTE,
                    original_invoice_id=inv1.id,
                    note_date=date(2026, 4, 18),
                    reason_code=NoteReasonCode.DEFICIENT_SERVICE,
                    reason_text="Partial credit",
                    lines=[
                        ArNoteLineInput(
                            original_invoice_line_id=inv1_line.id,
                            quantity=Decimal("2"),
                        )
                    ],
                ),
                idempotency_key="cn-1",
            )
            cn = await issue_note(
                db,
                principal=issuer,
                note_id=cn_d.id,
                payload=ArIssueRequest(expected_version=1),
                idempotency_key="cn-1-iss",
            )
            assert cn.note_number == "CN-2627-000001"
            assert cn.grand_total == Decimal("236.00")

            # A2 / A15: Credit note MUST NOT release billed quantity! SO stays partially_invoiced,
            # and qty 7 is STILL blocked.
            await db.refresh(so)
            assert so.invoicing_status == InvoicingStatus.PARTIALLY_INVOICED.value
            with pytest.raises(AppError) as cap_exc:
                await create_note(
                    db,
                    principal=creator,
                    payload=ArNoteCreate(
                        note_type=NoteType.CREDIT_NOTE,
                        original_invoice_id=inv1.id,
                        note_date=date(2026, 4, 19),
                        reason_code=NoteReasonCode.PRICE_CORRECTION,
                        reason_text="Too much credit",
                        lines=[
                            ArNoteLineInput(
                                original_invoice_line_id=inv1_line.id,
                                quantity=Decimal("3"),
                            )
                        ],
                    ),
                    idempotency_key="cn-over",
                )
            assert cap_exc.value.code == "credit_note_cap_exceeded"

            # Voiding inv1 is blocked while active CN exists (A16)
            with pytest.raises(AppError) as v_exc:
                await void_invoice(
                    db,
                    principal=issuer,
                    invoice_id=inv1.id,
                    payload=ArVoidRequest(
                        expected_version=inv1.version,
                        void_date=date(2026, 4, 20),
                        reason="Attempt with active CN",
                    ),
                    idempotency_key="inv1-void-blocked",
                )
            assert v_exc.value.code == "invoice_has_active_notes"

            # AR control matches 472 - 236 = 236.00 cleanly!
            recon = await get_ar_control_reconciliation(
                db, principal=issuer, as_of_date=date(2026, 4, 20)
            )
            assert recon.subledger_balance == Decimal("236.00")
            assert recon.gl_control_balance == Decimal("236.00")
            assert recon.is_reconciled is True

            # Void CN in same period -> recon returns to 472.00!
            await void_note(
                db,
                principal=issuer,
                note_id=cn.id,
                payload=ArVoidRequest(
                    expected_version=cn.version,
                    void_date=date(2026, 4, 21),
                    reason="CN reversed",
                ),
                idempotency_key="cn-void-1",
            )
            recon_after = await get_ar_control_reconciliation(
                db, principal=issuer, as_of_date=date(2026, 4, 21)
            )
            assert recon_after.subledger_balance == Decimal("472.00")
            assert recon_after.gl_control_balance == Decimal("472.00")
            assert recon_after.is_reconciled is True
    finally:
        await engine.dispose()  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_backfill_reports_coa_code_collisions_and_skips_rates() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)
    try:
        async with factory.begin() as db:
            org = Organization(
                id=uuid.uuid4(), name="Legacy Co", slug=f"leg-{uuid.uuid4().hex[:8]}"
            )
            db.add(org)
            await db.flush()
            db.add(
                OrganizationSetting(
                    tenant_id=org.id,
                    default_currency="INR",
                    gl_functional_currency="INR",
                    gl_initialized_at=org.created_at,
                    gl_posting_enabled=True,
                )
            )
            # Simulate colliding custom account at code '2310'
            db.add(
                FinAccount(
                    tenant_id=org.id,
                    code="2310",
                    name="Custom Local Tax",
                    account_type="liability",
                    normal_balance="credit",
                    is_group=False,
                    is_contra=False,
                    is_system=False,
                    is_active=True,
                )
            )
            await db.flush()

            added, collisions = await backfill_ar_coa_accounts(db, tenant_id=org.id)
            assert len(collisions) >= 1
            assert any("2310" in c for c in collisions)
            # Never auto-seeds GST tax rates (A4)
            rate_cnt = (
                await db.execute(select(FinTaxRate).where(FinTaxRate.tenant_id == org.id))
            ).scalars().all()
            assert rate_cnt == []
            _ = added
    finally:
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("gst_registered", "customer_is_b2b", "applicability", "expected_code"),
    [
        # Non-GST org is NEVER blocked (B2B or B2C, any applicability)
        (False, False, "unknown", None),
        (False, False, "applicable", None),
        (False, False, "not_applicable", None),
        (False, True, "unknown", None),
        (False, True, "applicable", None),
        (False, True, "not_applicable", None),
        # GST org B2C is NEVER blocked (any applicability)
        (True, False, "unknown", None),
        (True, False, "applicable", None),
        (True, False, "not_applicable", None),
        # GST org B2B enforces fail-closed attestation (A5 / A20)
        (True, True, "unknown", "einvoice_applicability_unknown"),
        (True, True, "applicable", "einvoice_required_not_supported"),
        (True, True, "not_applicable", None),
    ],
)
async def test_einvoicing_decision_matrix(
    gst_registered: bool,
    customer_is_b2b: bool,
    applicability: str,
    expected_code: str | None,
) -> None:
    """Verify every (gst_registered, B2B/B2C, applicability) combination (A5/A20)."""
    factory, engine, org, creator, issuer, accts, b2b_buyer, tr = await _bootstrap_gst_org(
        gst_registered=gst_registered,
        einvoice_applicability=applicability,
    )
    try:
        async with factory.begin() as db:
            if customer_is_b2b:
                buyer_id = b2b_buyer.id
            else:
                b2c_buyer = CrmAccount(
                    id=uuid.uuid4(),
                    tenant_id=org.id,
                    name="Retail B2C Customer",
                    currency="INR",
                    tax_registration_type="unregistered",
                    tax_id=None,
                    country_code="IN",
                    state_code="27",
                    billing_address={"state_code": "27"},
                )
                db.add(b2c_buyer)
                await db.flush()
                buyer_id = b2c_buyer.id

            draft = await create_invoice(
                db,
                principal=creator,
                payload=ArInvoiceCreate(
                    crm_account_id=buyer_id,
                    invoice_date=date(2026, 4, 15),
                    due_date=date(2026, 4, 30),
                    lines=[
                        ArInvoiceLineInput(
                            tax_rate_id=tr.id if gst_registered else None,
                            revenue_account_id=accts["4100"],
                            description="Matrix item",
                            product_type="service",
                            hsn_sac_code="9983" if gst_registered else None,
                            quantity=Decimal("1"),
                            unit_price=Decimal("100.00"),
                        )
                    ],
                ),
                idempotency_key=f"mat-{gst_registered}-{customer_is_b2b}-{applicability}",
            )

            if expected_code is None:
                issued = await issue_invoice(
                    db,
                    principal=issuer,
                    invoice_id=draft.id,
                    payload=ArIssueRequest(expected_version=1),
                    idempotency_key=f"mat-i-{gst_registered}-{customer_is_b2b}-{applicability}",
                )
                assert issued.invoice_number is not None
            else:
                with pytest.raises(AppError) as exc:
                    await issue_invoice(
                        db,
                        principal=issuer,
                        invoice_id=draft.id,
                        payload=ArIssueRequest(expected_version=1),
                        idempotency_key=f"mat-i-{gst_registered}-{customer_is_b2b}-{applicability}",
                    )
                assert exc.value.code == expected_code
    finally:
        await engine.dispose()  # type: ignore[attr-defined]
