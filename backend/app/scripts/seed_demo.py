"""Fail-closed bootstrap & idempotent synthetic demo seed for Business Suite (bs-demo).

STRICT ISOLATION:
- Only runs when POSTGRES_DB and PostgreSQL current_database() are EXACTLY
  `business_suite_demo`. No override flag exists for dev or QA targets.
- Never prints database passwords, JWT secrets, or DEMO_USER_PASSWORD to logs.
- All financial, GST, and tax records are synthetic DEMO DATA only and require
  qualified Chartered Accountant (CA) review before any production use.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

import psycopg
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.database import set_tenant_context
from app.core.security import hash_password
from app.core.windows_loop import configure_windows_event_loop
from app.modules.ap.bills_service import create_bill, post_bill
from app.modules.ap.models import ApBill, ApBillKind, ApStandaloneClassification
from app.modules.ap.schemas import ApBillCreate, ApBillLineInput, ApPostRequest
from app.modules.ar.gst import compute_gstin_check_char
from app.modules.ar.invoices_service import create_invoice, issue_invoice
from app.modules.ar.models import (
    ArInvoice,
    FinTaxRate,
    InvoicePriceMode,
    NoteReasonCode,
    NoteType,
    TaxRegime,
)
from app.modules.ar.notes_service import create_note, issue_note
from app.modules.ar.schemas import (
    ArInvoiceCreate,
    ArInvoiceLineInput,
    ArIssueRequest,
    ArNoteCreate,
    ArNoteLineInput,
    TaxRateCreate,
)
from app.modules.ar.tax_rates_service import create_tax_rate
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.models import CrmAccount, CrmContact, CrmLead, CrmLeadSource
from app.modules.finance.coa_service import initialize_finance, list_accounts
from app.modules.finance.journals_service import create_journal_entry
from app.modules.finance.models import FinJournalEntry
from app.modules.finance.posting_service import post_journal_entry
from app.modules.finance.schemas import (
    FinanceInitializeRequest,
    JournalEntryCreate,
    JournalLineInput,
    JournalPostRequest,
)
from app.modules.inventory.models import (
    InvStockLedger,
    InvWarehouse,
    StockMovementType,
    StockReferenceType,
)
from app.modules.inventory.stock_service import (
    apply_stock_movement,
    ensure_and_lock_stock_balances,
)
from app.modules.inventory_gl.posting import org_today
from app.modules.inventory_gl.schemas import InventoryGlActivateRequest
from app.modules.inventory_gl.service import activate_inventory_gl
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.organizations.schemas import OrganizationSettingUpdate
from app.modules.organizations.service import update_organization_settings
from app.modules.payments.accounts_service import (
    activate_receipts,
    activate_supplier_payments,
    create_payment_account,
)
from app.modules.payments.models import FinPayment, FinPaymentAccount, PaymentDirection
from app.modules.payments.receipts_service import (
    create_receipt_draft,
    post_receipt,
    submit_receipt,
)
from app.modules.payments.schemas import (
    PaymentAccountCreateRequest,
    ReceiptAllocationInput,
    ReceiptCreateRequest,
    ReceiptPostRequest,
    ReceiptsActivateRequest,
    ReceiptVersionActionRequest,
    SupplierPaymentAllocationInput,
    SupplierPaymentCreateRequest,
    SupplierPaymentPostRequest,
    SupplierPaymentsActivateRequest,
    SupplierPaymentVersionActionRequest,
)
from app.modules.payments.supplier_payments_service import (
    create_supplier_payment_draft,
    post_supplier_payment,
    submit_supplier_payment,
)
from app.modules.procurement.models import ProcGoodsReceipt, ProcPurchaseOrder, ProcSupplier
from app.modules.procurement.orders_service import (
    approve_purchase_order,
    create_purchase_order,
    send_purchase_order,
)
from app.modules.procurement.receipts_service import create_goods_receipt, post_goods_receipt
from app.modules.procurement.schemas import (
    GoodsReceiptCreate,
    GoodsReceiptLineInput,
    ProcurementVersionActionRequest,
    PurchaseOrderCreate,
    PurchaseOrderLineInput,
)
from app.modules.rbac.catalog import ALL_PERMISSIONS
from app.modules.rbac.models import MembershipRoleAssignment, Permission, Role, RolePermission
from app.modules.sales.models import ProductType, SalesOrder, SalesProduct
from app.modules.sales.orders_service import confirm_order, create_order
from app.modules.sales.schemas import (
    SalesOrderCreate,
    SalesOrderLineInput,
)
from app.modules.users.models import OrganizationMembership, User, UserProfile

DEMO_DATABASE_NAME = "business_suite_demo"
APEX_SLUG = "apex-industrial-demo"
NORTHWIND_SLUG = "northwind-services-demo"

_CATALOG_BACKFILL_MODULES: tuple[str, ...] = (
    "app.scripts.backfill_crm_2d",
    "app.scripts.backfill_sales_2e",
    "app.scripts.backfill_inventory_3a",
    "app.scripts.backfill_procurement_3b",
    "app.scripts.backfill_finance_3c",
    "app.scripts.backfill_ar_3d1",
    "app.scripts.backfill_inventory_gl_3d2a",
    "app.scripts.backfill_ap_3d2b",
    "app.scripts.backfill_payments_3d3a",
    "app.scripts.backfill_supplier_payments_3d3b",
)

_TENANT_BACKFILL_MODULES: tuple[str, ...] = (
    "app.scripts.backfill_crm_2a",
    "app.scripts.backfill_crm_2b",
    "app.scripts.backfill_crm_2c",
    "app.scripts.backfill_crm_2d",
    "app.scripts.backfill_sales_2e",
    "app.scripts.backfill_inventory_3a",
    "app.scripts.backfill_procurement_3b",
    "app.scripts.backfill_finance_3c",
    "app.scripts.backfill_ar_3d1",
    "app.scripts.backfill_inventory_gl_3d2a",
    "app.scripts.backfill_ap_3d2b",
    "app.scripts.backfill_payments_3d3a",
    "app.scripts.backfill_supplier_payments_3d3b",
)


class DemoGuardError(RuntimeError):
    """Raised when demo bootstrap/seed target fails closed safety checks."""


def assert_demo_db_name(db_name: str | None) -> None:
    """Strictly allow ONLY `business_suite_demo` with zero override."""
    if (db_name or "").strip() != DEMO_DATABASE_NAME:
        raise DemoGuardError(
            f"Refusing demo bootstrap/seed: target database must be exactly "
            f"'{DEMO_DATABASE_NAME}', got '{db_name or ''}'."
        )


def assert_verified_demo_connection_db(actual_db_name: str | None) -> None:
    """Fail closed if the live PostgreSQL connection is not `business_suite_demo`."""
    assert_demo_db_name(actual_db_name)


def require_demo_password(raw_password: str | None) -> str:
    """Validate demo login password without ever echoing its value."""
    pw = (raw_password or "").strip()
    if len(pw) < 12:
        raise DemoGuardError(
            "DEMO_USER_PASSWORD must be set and at least 12 characters long."
        )
    return pw


def _run_module(module: str, *args: str) -> None:
    cmd = [sys.executable, "-m", module, *args]
    res = subprocess.run(cmd, check=False)  # noqa: S603
    if res.returncode != 0:
        raise RuntimeError(f"Bootstrap step failed: {' '.join(cmd)} (exit {res.returncode})")


def _apply_post_migration_tenant_discovery_grants() -> None:
    """Grant SELECT(id, status, deleted_at) ON organizations to tenant_discovery."""
    settings = get_settings()
    assert_demo_db_name(settings.POSTGRES_DB)
    pg_user = os.environ.get("POSTGRES_USER", "postgres")
    pg_password = os.environ.get("POSTGRES_PASSWORD", "")
    if not pg_password:
        raise DemoGuardError("POSTGRES_PASSWORD is required for tenant_discovery grant step.")

    sql_path = Path("/opt/db-init/provision-tenant-discovery.sql")
    if not sql_path.is_file():
        sql_path = (
            Path(__file__).resolve().parents[3] / "scripts" / "provision-tenant-discovery.sql"
        )
    sql_body = sql_path.read_text(encoding="utf-8")

    with psycopg.connect(
        host=settings.POSTGRES_HOST,
        port=settings.POSTGRES_PORT,
        dbname=DEMO_DATABASE_NAME,
        user=pg_user,
        password=pg_password,
    ) as conn:
        actual_db = conn.execute("SELECT current_database()").fetchone()
        assert_verified_demo_connection_db(actual_db[0] if actual_db else None)
        conn.execute(sql_body)
        conn.commit()
    print("Demo bootstrap: tenant_discovery read-only grants verified.", flush=True)


async def _ensure_user(
    session: AsyncSession, *, email: str, full_name: str, password_hash: str
) -> User:
    user = await session.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(
            id=uuid.uuid4(),
            email=email,
            password_hash=password_hash,
            status="active",
            is_email_verified=True,
        )
        session.add(user)
        await session.flush()
        session.add(UserProfile(id=uuid.uuid4(), user_id=user.id, full_name=full_name))
        await session.flush()
    return user


async def _ensure_org(
    session: AsyncSession, *, name: str, slug: str, default_currency: str
) -> Organization:
    org_id = uuid.uuid5(uuid.NAMESPACE_DNS, f"business-suite.demo.{slug}")
    await set_tenant_context(session, org_id)
    org = await session.scalar(select(Organization).where(Organization.id == org_id))
    if org is None:
        org = Organization(id=org_id, name=name, slug=slug, status="active")
        session.add(org)
        await session.flush()
        session.add(OrganizationSetting(tenant_id=org.id, default_currency=default_currency))
        await session.flush()
    return org


async def _ensure_membership(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    role_id: uuid.UUID,
) -> OrganizationMembership:
    mem = await session.scalar(
        select(OrganizationMembership).where(
            OrganizationMembership.tenant_id == tenant_id,
            OrganizationMembership.user_id == user_id,
        )
    )
    if mem is None:
        mem = OrganizationMembership(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            user_id=user_id,
            status="active",
        )
        session.add(mem)
        await session.flush()

    existing_assign = await session.scalar(
        select(MembershipRoleAssignment).where(
            MembershipRoleAssignment.tenant_id == tenant_id,
            MembershipRoleAssignment.membership_id == mem.id,
            MembershipRoleAssignment.role_id == role_id,
        )
    )
    if existing_assign is None:
        session.add(
            MembershipRoleAssignment(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                membership_id=mem.id,
                role_id=role_id,
            )
        )
        await session.flush()
    return mem


async def _load_system_roles(session: AsyncSession, *, tenant_id: uuid.UUID) -> dict[str, Role]:
    roles = list(
        (
            await session.execute(
                select(Role).where(Role.tenant_id == tenant_id, Role.is_system.is_(True))
            )
        )
        .scalars()
        .all()
    )
    return {r.slug: r for r in roles}


async def _ensure_custom_role(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    name: str,
    slug: str,
    perm_codes: tuple[str, ...],
) -> Role:
    role = await session.scalar(
        select(Role).where(Role.tenant_id == tenant_id, Role.slug == slug)
    )
    if role is None:
        role = Role(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            name=name,
            slug=slug,
            description=f"Synthetic demo role ({name})",
            is_system=False,
        )
        session.add(role)
        await session.flush()

    perms = list(
        (
            await session.execute(
                select(Permission).where(Permission.code.in_(perm_codes))
            )
        )
        .scalars()
        .all()
    )
    existing_ids = set(
        (
            await session.execute(
                select(RolePermission.permission_id).where(
                    RolePermission.tenant_id == tenant_id,
                    RolePermission.role_id == role.id,
                )
            )
        )
        .scalars()
        .all()
    )
    for perm in perms:
        if perm.id not in existing_ids:
            session.add(
                RolePermission(tenant_id=tenant_id, role_id=role.id, permission_id=perm.id)
            )
    await session.flush()
    return role


async def _seed_apex_domain_data(
    factory: async_sessionmaker[AsyncSession],
    *,
    apex_id: uuid.UUID,
    admin_user: User,
    admin_mem: OrganizationMembership,
    acct_user: User,
    acct_mem: OrganizationMembership,
) -> None:
    """Idempotently seed synthetic CRM, Sales, Inventory, Procurement, Finance GL & AR records."""
    all_perms = frozenset(spec.code for spec in ALL_PERMISSIONS)
    admin_p = TenantPrincipalContext(
        user_id=admin_user.id,
        email=admin_user.email,
        session_id=uuid.uuid4(),
        active_organization_id=apex_id,
        membership_id=admin_mem.id,
        permissions=all_perms,
    )
    acct_p = TenantPrincipalContext(
        user_id=acct_user.id,
        email=acct_user.email,
        session_id=uuid.uuid4(),
        active_organization_id=apex_id,
        membership_id=acct_mem.id,
        permissions=all_perms,
    )

    async with factory.begin() as db:
        await set_tenant_context(db, apex_id)

        # 1. Finance GL initialization (idempotent check)
        org_set = await db.scalar(
            select(OrganizationSetting).where(OrganizationSetting.tenant_id == apex_id)
        )
        if org_set is not None and org_set.gl_initialized_at is None:
            await initialize_finance(
                db,
                principal=admin_p,
                payload=FinanceInitializeRequest(
                    functional_currency="INR",
                    fiscal_year_start_month=4,
                    initial_fiscal_year_start_year=2026,
                ),
                idempotency_key=f"demo-gl-init-{apex_id}",
            )

        # Ensure GST policy settings (synthetic demo GSTIN; CA review required before prod)
        await update_organization_settings(
            db,
            tenant_id=apex_id,
            actor_user_id=admin_p.user_id,
            actor_membership_id=admin_p.membership_id,
            payload=OrganizationSettingUpdate(
                gst_registered=True,
                gst_state_code="27",
                gstin="27AAPFU0939F1ZV",
                einvoice_applicability="not_applicable",
                invoice_rounding_mode="rupee_nearest",
                allow_self_issue_invoice=False,
                ap_allow_self_issue_bill=False,
                allow_negative_stock=False,
            ),
        )

        # 2. CRM seed (idempotent by name/email)
        src = await db.scalar(
            select(CrmLeadSource).where(
                CrmLeadSource.tenant_id == apex_id, CrmLeadSource.code == "WEB_DEMO"
            )
        )
        if src is None:
            src = CrmLeadSource(
                id=uuid.uuid4(),
                tenant_id=apex_id,
                code="WEB_DEMO",
                name="Website Inquiry (Demo)",
                is_active=True,
            )
            db.add(src)
            await db.flush()

        mh_gstin = "27AABCU9603R1Z" + compute_gstin_check_char("27AABCU9603R1Z")
        mh_buyer = await db.scalar(
            select(CrmAccount).where(
                CrmAccount.tenant_id == apex_id,
                CrmAccount.name == "Bharat Precision Works (Demo)",
            )
        )
        if mh_buyer is None:
            mh_buyer = CrmAccount(
                id=uuid.uuid4(),
                tenant_id=apex_id,
                name="Bharat Precision Works (Demo)",
                status="active",
                country_code="IN",
                state_code="27",
                tax_registration_type="registered",
                tax_id=mh_gstin,
            )
            db.add(mh_buyer)
            await db.flush()

        ka_gstin = "29AABCU9603R1Z" + compute_gstin_check_char("29AABCU9603R1Z")
        ka_buyer = await db.scalar(
            select(CrmAccount).where(
                CrmAccount.tenant_id == apex_id,
                CrmAccount.name == "Deccan Systems Pvt Ltd (Demo)",
            )
        )
        if ka_buyer is None:
            ka_buyer = CrmAccount(
                id=uuid.uuid4(),
                tenant_id=apex_id,
                name="Deccan Systems Pvt Ltd (Demo)",
                status="active",
                country_code="IN",
                state_code="29",
                tax_registration_type="registered",
                tax_id=ka_gstin,
            )
            db.add(ka_buyer)
            await db.flush()

        existing_contact = await db.scalar(
            select(CrmContact).where(
                CrmContact.tenant_id == apex_id, CrmContact.email == "anita@bharat-demo.app"
            )
        )
        if existing_contact is None:
            db.add(
                CrmContact(
                    id=uuid.uuid4(),
                    tenant_id=apex_id,
                    account_id=mh_buyer.id,
                    first_name="Anita",
                    last_name="Deshmukh",
                    email="anita@bharat-demo.app",
                )
            )
            await db.flush()

        existing_lead = await db.scalar(
            select(CrmLead).where(
                CrmLead.tenant_id == apex_id, CrmLead.email == "vikram@horizon-demo.app"
            )
        )
        if existing_lead is None:
            db.add(
                CrmLead(
                    id=uuid.uuid4(),
                    tenant_id=apex_id,
                    first_name="Vikram",
                    last_name="Rao",
                    company_name="Horizon Fabrication (Demo)",
                    email="vikram@horizon-demo.app",
                    status="new",
                    source_id=src.id,
                    owner_membership_id=admin_mem.id,
                )
            )
            await db.flush()

        # 3. Sales products (good + service)
        good_prod = await db.scalar(
            select(SalesProduct).where(
                SalesProduct.tenant_id == apex_id, SalesProduct.sku == "DEMO-VALVE-01"
            )
        )
        if good_prod is None:
            good_prod = SalesProduct(
                id=uuid.uuid4(),
                tenant_id=apex_id,
                sku="DEMO-VALVE-01",
                name="Industrial Control Valve (Demo)",
                product_type=ProductType.GOOD.value,
                unit_of_measure="unit",
                hsn_sac_code="8481",
                currency="INR",
                default_unit_price=Decimal("1250.00"),
                is_active=True,
            )
            db.add(good_prod)
            await db.flush()

        svc_prod = await db.scalar(
            select(SalesProduct).where(
                SalesProduct.tenant_id == apex_id, SalesProduct.sku == "DEMO-AMC-01"
            )
        )
        if svc_prod is None:
            svc_prod = SalesProduct(
                id=uuid.uuid4(),
                tenant_id=apex_id,
                sku="DEMO-AMC-01",
                name="Annual Maintenance Support (Demo)",
                product_type=ProductType.SERVICE.value,
                unit_of_measure="service",
                hsn_sac_code="9987",
                currency="INR",
                default_unit_price=Decimal("5000.00"),
                is_active=True,
            )
            db.add(svc_prod)
            await db.flush()

        # 4. Inventory warehouse opening stock (via supported stock_service)
        wh = await db.scalar(
            select(InvWarehouse).where(
                InvWarehouse.tenant_id == apex_id, InvWarehouse.code == "MAIN"
            )
        )
        if wh is None:
            wh = InvWarehouse(
                id=uuid.uuid4(),
                tenant_id=apex_id,
                code="MAIN",
                name="Main Warehouse (Demo)",
                is_active=True,
                is_default=True,
            )
            db.add(wh)
            await db.flush()

        ob_stk = await db.scalar(
            select(InvStockLedger.id).where(
                InvStockLedger.tenant_id == apex_id,
                InvStockLedger.reference_number == "DEMO-OB-STK",
            )
        )
        if ob_stk is None:
            bal_map = await ensure_and_lock_stock_balances(
                db, tenant_id=apex_id, pairs=[(wh.id, good_prod.id)]
            )
            await apply_stock_movement(
                db,
                tenant_id=apex_id,
                balance=bal_map[(wh.id, good_prod.id)],
                warehouse=wh,
                product=good_prod,
                movement_type=StockMovementType.OPENING_BALANCE,
                quantity_delta=Decimal("50.0000"),
                allow_negative_stock=False,
                unit_cost=Decimal("800.0000"),
                currency="INR",
                reference_type=StockReferenceType.OPENING,
                reference_id=apex_id,
                reference_number="DEMO-OB-STK",
                reason="Synthetic demo opening balance",
                actor_user_id=admin_user.id,
                actor_membership_id=admin_mem.id,
            )

        # 5. Procurement suppliers (intra-state MH & inter-state KA; synthetic GSTINs)
        sup_mh_gstin = "27AAECW1234F1Z" + compute_gstin_check_char("27AAECW1234F1Z")
        sup = await db.scalar(
            select(ProcSupplier).where(
                ProcSupplier.tenant_id == apex_id, ProcSupplier.code == "SUP-DEMO-01"
            )
        )
        if sup is None:
            sup = ProcSupplier(
                id=uuid.uuid4(),
                tenant_id=apex_id,
                code="SUP-DEMO-01",
                name="Western Alloys & Fittings (Demo)",
                is_active=True,
                currency="INR",
                email="orders@western-demo.app",
                state_code="27",
                tax_id=sup_mh_gstin,
            )
            db.add(sup)
            await db.flush()

        sup_ka_gstin = "29AAECS5678F1Z" + compute_gstin_check_char("29AAECS5678F1Z")
        sup2 = await db.scalar(
            select(ProcSupplier).where(
                ProcSupplier.tenant_id == apex_id, ProcSupplier.code == "SUP-DEMO-02"
            )
        )
        if sup2 is None:
            sup2 = ProcSupplier(
                id=uuid.uuid4(),
                tenant_id=apex_id,
                code="SUP-DEMO-02",
                name="Southern Precision Tools (Demo)",
                is_active=True,
                currency="INR",
                email="billing@southern-demo.app",
                state_code="29",
                tax_id=sup_ka_gstin,
            )
            db.add(sup2)
            await db.flush()

        # 5b. Confirmed Sales Order (reserves 2 units in MAIN)
        existing_so = await db.scalar(
            select(SalesOrder).where(
                SalesOrder.tenant_id == apex_id,
                SalesOrder.notes == "DEMO confirmed sales order (synthetic)",
            )
        )
        if existing_so is None:
            so_draft = await create_order(
                db,
                principal=admin_p,
                payload=SalesOrderCreate(
                    account_id=mh_buyer.id,
                    currency="INR",
                    notes="DEMO confirmed sales order (synthetic)",
                    lines=[
                        SalesOrderLineInput(
                            product_id=good_prod.id,
                            quantity=Decimal("2.0000"),
                            unit_price=Decimal("1250.00"),
                        )
                    ],
                ),
                idempotency_key=f"demo-so1-{apex_id}",
            )
            await confirm_order(
                db,
                principal=admin_p,
                order_id=so_draft.id,
                expected_version=so_draft.version,
                warehouse_id=wh.id,
                idempotency_key=f"demo-so1-cfm-{apex_id}",
            )

        # 6. Finance accounts & balanced opening-balance JE (admin creates, accountant posts)
        accts = (await list_accounts(db, principal=admin_p, limit=100)).items
        by_code = {a.code: a.id for a in accts}

        existing_ob = await db.scalar(
            select(FinJournalEntry).where(
                FinJournalEntry.tenant_id == apex_id,
                FinJournalEntry.description == "DEMO Opening Balance (Synthetic)",
            )
        )
        if existing_ob is None and "1120" in by_code and "3100" in by_code:
            ob_draft = await create_journal_entry(
                db,
                principal=admin_p,
                payload=JournalEntryCreate(
                    posting_date=date(2026, 4, 1),
                    description="DEMO Opening Balance (Synthetic)",
                    reference="DEMO-OB-2026",
                    lines=[
                        JournalLineInput(
                            account_id=by_code["1120"],
                            debit_amount=Decimal("250000.00"),
                            credit_amount=Decimal("0.00"),
                            memo="Synthetic opening bank balance",
                        ),
                        JournalLineInput(
                            account_id=by_code["3100"],
                            debit_amount=Decimal("0.00"),
                            credit_amount=Decimal("250000.00"),
                            memo="Synthetic owner equity",
                        ),
                    ],
                ),
                idempotency_key=f"demo-ob-{apex_id}",
            )
            await post_journal_entry(
                db,
                principal=acct_p,
                entry_id=ob_draft.id,
                payload=JournalPostRequest(expected_version=ob_draft.version),
                idempotency_key=f"demo-ob-post-{apex_id}",
            )

        # 7. Synthetic DEMO GST tax rates (explicitly marked DEMO — requires CA review before prod)
        tax18 = await db.scalar(
            select(FinTaxRate).where(FinTaxRate.tenant_id == apex_id, FinTaxRate.code == "DEMO18")
        )
        if tax18 is None and "2310" in by_code and "2320" in by_code and "2330" in by_code:
            tr18_dto = await create_tax_rate(
                db,
                principal=admin_p,
                payload=TaxRateCreate(
                    code="DEMO18",
                    name="DEMO Synthetic GST 18% (CA Review Req)",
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
                idempotency_key=f"demo-tr18-{apex_id}",
            )
            tax18 = await db.scalar(select(FinTaxRate).where(FinTaxRate.id == tr18_dto.id))

        # 8. Sample AR invoices & credit note (SoD respected: admin creates, accountant issues)
        inv1 = await db.scalar(
            select(ArInvoice).where(
                ArInvoice.tenant_id == apex_id,
                ArInvoice.notes == "DEMO intra-state invoice (synthetic)",
            )
        )
        if inv1 is None and tax18 is not None and "4100" in by_code:
            d1 = await create_invoice(
                db,
                principal=admin_p,
                payload=ArInvoiceCreate(
                    crm_account_id=mh_buyer.id,
                    invoice_date=date(2026, 4, 10),
                    due_date=date(2026, 5, 10),
                    price_mode=InvoicePriceMode.EXCLUSIVE,
                    series_prefix="INV",
                    notes="DEMO intra-state invoice (synthetic)",
                    lines=[
                        ArInvoiceLineInput(
                            product_id=good_prod.id,
                            revenue_account_id=by_code["4100"],
                            tax_rate_id=tax18.id,
                            description="Industrial Control Valve (Demo)",
                            product_type="good",
                            hsn_sac_code="8481",
                            quantity=Decimal("10"),
                            unit_price=Decimal("1250.00"),
                        )
                    ],
                ),
                idempotency_key=f"demo-inv1-{apex_id}",
            )
            issued1 = await issue_invoice(
                db,
                principal=acct_p,
                invoice_id=d1.id,
                payload=ArIssueRequest(expected_version=d1.version),
                idempotency_key=f"demo-inv1-iss-{apex_id}",
            )
            if issued1.lines:
                cn_draft = await create_note(
                    db,
                    principal=admin_p,
                    payload=ArNoteCreate(
                        note_type=NoteType.CREDIT_NOTE,
                        original_invoice_id=issued1.id,
                        note_date=date(2026, 4, 15),
                        reason_code=NoteReasonCode.SALES_RETURN,
                        reason_text="DEMO partial return (synthetic)",
                        series_prefix="CN",
                        lines=[
                            ArNoteLineInput(
                                original_invoice_line_id=issued1.lines[0].id,
                                quantity=Decimal("1"),
                            )
                        ],
                    ),
                    idempotency_key=f"demo-cn1-{apex_id}",
                )
                await issue_note(
                    db,
                    principal=acct_p,
                    note_id=cn_draft.id,
                    payload=ArIssueRequest(expected_version=cn_draft.version),
                    idempotency_key=f"demo-cn1-iss-{apex_id}",
                )

        inv2 = await db.scalar(
            select(ArInvoice).where(
                ArInvoice.tenant_id == apex_id,
                ArInvoice.notes == "DEMO inter-state invoice (synthetic)",
            )
        )
        if inv2 is None and tax18 is not None and "4200" in by_code:
            d2 = await create_invoice(
                db,
                principal=admin_p,
                payload=ArInvoiceCreate(
                    crm_account_id=ka_buyer.id,
                    invoice_date=date(2026, 4, 12),
                    due_date=date(2026, 5, 12),
                    price_mode=InvoicePriceMode.EXCLUSIVE,
                    series_prefix="INV",
                    notes="DEMO inter-state invoice (synthetic)",
                    lines=[
                        ArInvoiceLineInput(
                            product_id=svc_prod.id,
                            revenue_account_id=by_code["4200"],
                            tax_rate_id=tax18.id,
                            description="Annual Maintenance Support (Demo)",
                            product_type="service",
                            hsn_sac_code="9987",
                            quantity=Decimal("1"),
                            unit_price=Decimal("5000.00"),
                        )
                    ],
                ),
                idempotency_key=f"demo-inv2-{apex_id}",
            )
            await issue_invoice(
                db,
                principal=acct_p,
                invoice_id=d2.id,
                payload=ArIssueRequest(expected_version=d2.version),
                idempotency_key=f"demo-inv2-iss-{apex_id}",
            )

        # Synthetic purchase input GST rate (DEMO18P — CA review required before prod)
        tax18_in = await db.scalar(
            select(FinTaxRate).where(
                FinTaxRate.tenant_id == apex_id, FinTaxRate.code == "DEMO18P"
            )
        )
        if (
            tax18_in is None
            and "1451" in by_code
            and "1452" in by_code
            and "1453" in by_code
        ):
            tr_in_dto = await create_tax_rate(
                db,
                principal=admin_p,
                payload=TaxRateCreate(
                    code="DEMO18P",
                    name="DEMO Synthetic Input GST 18% (CA Review Req)",
                    tax_regime=TaxRegime.GST,
                    rate_pct=Decimal("18.000"),
                    cgst_rate_pct=Decimal("9.000"),
                    sgst_rate_pct=Decimal("9.000"),
                    igst_rate_pct=Decimal("18.000"),
                    input_cgst_account_id=by_code["1451"],
                    input_sgst_account_id=by_code["1452"],
                    input_igst_account_id=by_code["1453"],
                    effective_from=date(2026, 4, 1),
                ),
                idempotency_key=f"demo-tr18p-{apex_id}",
            )
            tax18_in = await db.scalar(
                select(FinTaxRate).where(FinTaxRate.id == tr_in_dto.id)
            )

    # Phase B (fresh tx): 3D-2a Inventory GL activation (Apex only), PO -> GRN -> AP Bills (3D-2b)
    async with factory.begin() as db:
        await set_tenant_context(db, apex_id)
        org_set_b = await db.scalar(
            select(OrganizationSetting).where(OrganizationSetting.tenant_id == apex_id)
        )
        if org_set_b is None:
            raise RuntimeError("Missing organization_settings for Apex demo org.")
        demo_today = org_today(org_set_b)

        if org_set_b is not None and not org_set_b.inventory_gl_enabled:
            await activate_inventory_gl(
                db,
                principal=admin_p,
                payload=InventoryGlActivateRequest(
                    cutover_date=demo_today,
                    notes="DEMO synthetic Inventory-to-GL cutover (Apex only)",
                ),
                idempotency_key=f"demo-invgl-act-{apex_id}",
            )

        wh_b = await db.scalar(
            select(InvWarehouse).where(
                InvWarehouse.tenant_id == apex_id, InvWarehouse.code == "MAIN"
            )
        )
        good_b = await db.scalar(
            select(SalesProduct).where(
                SalesProduct.tenant_id == apex_id, SalesProduct.sku == "DEMO-VALVE-01"
            )
        )
        sup_b = await db.scalar(
            select(ProcSupplier).where(
                ProcSupplier.tenant_id == apex_id, ProcSupplier.code == "SUP-DEMO-01"
            )
        )
        sup2_b = await db.scalar(
            select(ProcSupplier).where(
                ProcSupplier.tenant_id == apex_id, ProcSupplier.code == "SUP-DEMO-02"
            )
        )
        tax18_in_b = await db.scalar(
            select(FinTaxRate).where(
                FinTaxRate.tenant_id == apex_id, FinTaxRate.code == "DEMO18P"
            )
        )
        accts_b = (await list_accounts(db, principal=admin_p, limit=100)).items
        by_code_b = {a.code: a.id for a in accts_b}

        po_obj = await db.scalar(
            select(ProcPurchaseOrder).where(
                ProcPurchaseOrder.tenant_id == apex_id,
                ProcPurchaseOrder.notes == "DEMO PO for GRNI & 3-way match (synthetic)",
            )
        )
        if po_obj is None and wh_b is not None and good_b is not None and sup_b is not None:
            po_draft = await create_purchase_order(
                db,
                principal=admin_p,
                payload=PurchaseOrderCreate(
                    supplier_id=sup_b.id,
                    warehouse_id=wh_b.id,
                    currency="INR",
                    payment_terms_days=30,
                    notes="DEMO PO for GRNI & 3-way match (synthetic)",
                    lines=[
                        PurchaseOrderLineInput(
                            product_id=good_b.id,
                            quantity=Decimal("10.0000"),
                            unit_cost=Decimal("800.0000"),
                        )
                    ],
                ),
                idempotency_key=f"demo-po1-{apex_id}",
            )
            po_app = await approve_purchase_order(
                db,
                principal=acct_p,
                po_id=po_draft.id,
                payload=ProcurementVersionActionRequest(expected_version=po_draft.version),
                idempotency_key=f"demo-po1-app-{apex_id}",
            )
            po_sent = await send_purchase_order(
                db,
                principal=acct_p,
                po_id=po_app.id,
                payload=ProcurementVersionActionRequest(expected_version=po_app.version),
                idempotency_key=f"demo-po1-send-{apex_id}",
            )
            grn_draft = await create_goods_receipt(
                db,
                principal=admin_p,
                payload=GoodsReceiptCreate(
                    purchase_order_id=po_sent.id,
                    received_date=demo_today,
                    supplier_delivery_ref="DEMO-DC-001",
                    notes="DEMO goods receipt (synthetic)",
                    lines=[
                        GoodsReceiptLineInput(
                            po_line_id=po_sent.lines[0].id,
                            quantity_received=Decimal("10.0000"),
                        )
                    ],
                ),
                idempotency_key=f"demo-grn1-{apex_id}",
            )
            grn_posted = await post_goods_receipt(
                db,
                principal=acct_p,
                grn_id=grn_draft.id,
                payload=ProcurementVersionActionRequest(expected_version=grn_draft.version),
                idempotency_key=f"demo-grn1-post-{apex_id}",
            )
            # AP Bill 1 (po_grn): clears GRNI 2150 (8000.00) + 18% intra GST (1440.00) = 9440.00
            bill1_draft = await create_bill(
                db,
                principal=admin_p,
                payload=ApBillCreate(
                    bill_kind="po_grn",
                    supplier_id=sup_b.id,
                    purchase_order_id=po_sent.id,
                    supplier_invoice_number="DEMO-SINV-001",
                    supplier_invoice_date=demo_today,
                    posting_date=demo_today,
                    due_date=demo_today,
                    price_mode="exclusive",
                    notes="DEMO PO/GRN matched bill (synthetic)",
                    lines=[
                        ApBillLineInput(
                            po_line_id=po_sent.lines[0].id,
                            grn_line_id=grn_posted.lines[0].id,
                            tax_rate_id=tax18_in_b.id if tax18_in_b else None,
                            itc_eligibility="eligible" if tax18_in_b else None,
                            description="Industrial Control Valve (Demo)",
                            hsn_sac_code="8481",
                            quantity=Decimal("10.0000"),
                            unit_price=Decimal("800.0000"),
                        )
                    ],
                ),
                idempotency_key=f"demo-bill1-{apex_id}",
            )
            await post_bill(
                db,
                principal=acct_p,
                bill_id=bill1_draft.id,
                payload=ApPostRequest(expected_version=bill1_draft.version),
                idempotency_key=f"demo-bill1-post-{apex_id}",
            )

        bill2_obj = await db.scalar(
            select(ApBill).where(
                ApBill.tenant_id == apex_id,
                ApBill.supplier_invoice_number == "DEMO-SINV-002",
            )
        )
        if bill2_obj is None and sup2_b is not None and "5200" in by_code_b:
            bill2_draft = await create_bill(
                db,
                principal=admin_p,
                payload=ApBillCreate(
                    bill_kind=ApBillKind.STANDALONE,
                    standalone_classification=ApStandaloneClassification.SERVICE,
                    standalone_justification="DEMO synthetic calibration service",
                    supplier_id=sup2_b.id,
                    supplier_invoice_number="DEMO-SINV-002",
                    supplier_invoice_date=demo_today,
                    posting_date=demo_today,
                    due_date=demo_today,
                    price_mode="exclusive",
                    notes="DEMO standalone service bill (synthetic)",
                    lines=[
                        ApBillLineInput(
                            debit_account_id=by_code_b["5200"],
                            description="Calibration & Freight Service (Demo)",
                            quantity=Decimal("1.0000"),
                            unit_price=Decimal("4000.0000"),
                        )
                    ],
                ),
                idempotency_key=f"demo-bill2-{apex_id}",
            )
            await post_bill(
                db,
                principal=acct_p,
                bill_id=bill2_draft.id,
                payload=ApPostRequest(expected_version=bill2_draft.version),
                idempotency_key=f"demo-bill2-post-{apex_id}",
            )

        # Ensure unused import stays referenced cleanly for readers
        _ = ProcGoodsReceipt

    # Phase C (self-committing payment services): accounts, activations, receipts & payments
    async with factory() as db:
        await set_tenant_context(db, apex_id)
        org_set_c = await db.scalar(
            select(OrganizationSetting).where(OrganizationSetting.tenant_id == apex_id)
        )
        if org_set_c is None:
            raise RuntimeError("Missing organization_settings for Apex demo org.")
        demo_today_c = org_today(org_set_c)
        accts_c = (await list_accounts(db, principal=admin_p, limit=100)).items
        by_code_c = {a.code: a.id for a in accts_c}
        await db.commit()

        await set_tenant_context(db, apex_id)
        bank_pa = await db.scalar(
            select(FinPaymentAccount).where(
                FinPaymentAccount.tenant_id == apex_id,
                FinPaymentAccount.code == "DEMO-BANK",
            )
        )
        if bank_pa is None and "1120" in by_code_c:
            bank_dto = await create_payment_account(
                db,
                principal=admin_p,
                payload=PaymentAccountCreateRequest(
                    gl_account_id=by_code_c["1120"],
                    account_kind="bank",
                    code="DEMO-BANK",
                    name="Operating Bank Account (Demo)",
                    masked_label="XXXX-1120",
                    method_allowlist=["bank_transfer", "upi", "cheque", "card"],
                    effective_from=date(2026, 4, 1),
                ),
                idempotency_key=f"demo-pa-bank-{apex_id}",
            )
            await set_tenant_context(db, apex_id)
            bank_pa = await db.scalar(
                select(FinPaymentAccount).where(FinPaymentAccount.id == bank_dto.id)
            )
        await db.commit()

        await set_tenant_context(db, apex_id)
        cash_pa = await db.scalar(
            select(FinPaymentAccount).where(
                FinPaymentAccount.tenant_id == apex_id,
                FinPaymentAccount.code == "DEMO-CASH",
            )
        )
        if cash_pa is None and "1110" in by_code_c:
            await create_payment_account(
                db,
                principal=admin_p,
                payload=PaymentAccountCreateRequest(
                    gl_account_id=by_code_c["1110"],
                    account_kind="cash",
                    code="DEMO-CASH",
                    name="Petty Cash (Demo)",
                    method_allowlist=["cash"],
                    effective_from=date(2026, 4, 1),
                ),
                idempotency_key=f"demo-pa-cash-{apex_id}",
            )
        await db.commit()

        # Activate Customer Receipts (3D-3a) & Supplier Payments (3D-3b) on Apex ONLY; SoD kept ON
        await set_tenant_context(db, apex_id)
        rc_enabled = bool(
            await db.scalar(
                select(OrganizationSetting.receipts_enabled).where(
                    OrganizationSetting.tenant_id == apex_id
                )
            )
        )
        if not rc_enabled:
            await activate_receipts(
                db,
                principal=admin_p,
                payload=ReceiptsActivateRequest(allow_self_post=False),
                idempotency_key=f"demo-rc-act-{apex_id}",
            )
        await set_tenant_context(db, apex_id)
        sp_enabled = bool(
            await db.scalar(
                select(OrganizationSetting.supplier_payments_enabled).where(
                    OrganizationSetting.tenant_id == apex_id
                )
            )
        )
        if not sp_enabled:
            await activate_supplier_payments(
                db,
                principal=admin_p,
                payload=SupplierPaymentsActivateRequest(allow_self_post=False),
                idempotency_key=f"demo-sp-act-{apex_id}",
            )

        await set_tenant_context(db, apex_id)
        bank_pa_id = bank_pa.id if bank_pa is not None else None
        mh_buyer_c = await db.scalar(
            select(CrmAccount).where(
                CrmAccount.tenant_id == apex_id,
                CrmAccount.name == "Bharat Precision Works (Demo)",
            )
        )
        ka_buyer_c = await db.scalar(
            select(CrmAccount).where(
                CrmAccount.tenant_id == apex_id,
                CrmAccount.name == "Deccan Systems Pvt Ltd (Demo)",
            )
        )
        inv1_c = await db.scalar(
            select(ArInvoice).where(
                ArInvoice.tenant_id == apex_id,
                ArInvoice.notes == "DEMO intra-state invoice (synthetic)",
            )
        )
        inv2_c = await db.scalar(
            select(ArInvoice).where(
                ArInvoice.tenant_id == apex_id,
                ArInvoice.notes == "DEMO inter-state invoice (synthetic)",
            )
        )
        # Partial Customer Receipt: 10000.00 against INV-1 (13275.00 net -> 3275.00 open)
        rc1_exists = await db.scalar(
            select(FinPayment).where(
                FinPayment.tenant_id == apex_id,
                FinPayment.direction == PaymentDirection.RECEIPT.value,
                FinPayment.canonical_transaction_id == "DEMO-UTR-RC-10000",
            )
        )
        mh_buyer_id = mh_buyer_c.id if mh_buyer_c is not None else None
        ka_buyer_id = ka_buyer_c.id if ka_buyer_c is not None else None
        inv1_id = inv1_c.id if inv1_c is not None else None
        inv2_id = inv2_c.id if inv2_c is not None else None
        if (
            rc1_exists is None
            and bank_pa_id is not None
            and mh_buyer_id is not None
            and inv1_id is not None
        ):
            rc1_d = await create_receipt_draft(
                db,
                principal=admin_p,
                payload=ReceiptCreateRequest(
                    crm_account_id=mh_buyer_id,
                    payment_account_id=bank_pa_id,
                    effective_date=demo_today_c,
                    method="bank_transfer",
                    gross_amount="10000.00",
                    canonical_transaction_id="DEMO-UTR-RC-10000",
                    memo="DEMO partial receipt vs INV-1 (synthetic)",
                    initial_allocations=[
                        ReceiptAllocationInput(invoice_id=inv1_id, amount="10000.00")
                    ],
                ),
                idempotency_key=f"demo-rc1-{apex_id}",
            )
            await set_tenant_context(db, apex_id)
            rc1_s = await submit_receipt(
                db,
                principal=admin_p,
                receipt_id=rc1_d.id,
                payload=ReceiptVersionActionRequest(expected_version=rc1_d.version),
                idempotency_key=f"demo-rc1-sub-{apex_id}",
            )
            await set_tenant_context(db, apex_id)
            await post_receipt(
                db,
                principal=acct_p,
                receipt_id=rc1_s.id,
                payload=ReceiptPostRequest(
                    expected_version=rc1_s.version, confirm_unallocated_advance=False
                ),
                idempotency_key=f"demo-rc1-post-{apex_id}",
            )

        # Customer Receipt with Advance: 8000.00 -> 5900.00 to INV-2 + 2100.00 advance (2410)
        await set_tenant_context(db, apex_id)
        rc2_exists = await db.scalar(
            select(FinPayment).where(
                FinPayment.tenant_id == apex_id,
                FinPayment.direction == PaymentDirection.RECEIPT.value,
                FinPayment.canonical_transaction_id == "DEMO-UTR-RC-8000",
            )
        )
        if (
            rc2_exists is None
            and bank_pa_id is not None
            and ka_buyer_id is not None
            and inv2_id is not None
        ):
            rc2_d = await create_receipt_draft(
                db,
                principal=admin_p,
                payload=ReceiptCreateRequest(
                    crm_account_id=ka_buyer_id,
                    payment_account_id=bank_pa_id,
                    effective_date=demo_today_c,
                    method="bank_transfer",
                    gross_amount="8000.00",
                    canonical_transaction_id="DEMO-UTR-RC-8000",
                    memo="DEMO receipt + 2100.00 customer advance (synthetic)",
                    initial_allocations=[
                        ReceiptAllocationInput(invoice_id=inv2_id, amount="5900.00")
                    ],
                ),
                idempotency_key=f"demo-rc2-{apex_id}",
            )
            await set_tenant_context(db, apex_id)
            rc2_s = await submit_receipt(
                db,
                principal=admin_p,
                receipt_id=rc2_d.id,
                payload=ReceiptVersionActionRequest(expected_version=rc2_d.version),
                idempotency_key=f"demo-rc2-sub-{apex_id}",
            )
            await set_tenant_context(db, apex_id)
            await post_receipt(
                db,
                principal=acct_p,
                receipt_id=rc2_s.id,
                payload=ReceiptPostRequest(
                    expected_version=rc2_s.version, confirm_unallocated_advance=True
                ),
                idempotency_key=f"demo-rc2-post-{apex_id}",
            )

        await set_tenant_context(db, apex_id)
        sup1_c = await db.scalar(
            select(ProcSupplier).where(
                ProcSupplier.tenant_id == apex_id, ProcSupplier.code == "SUP-DEMO-01"
            )
        )
        sup2_c = await db.scalar(
            select(ProcSupplier).where(
                ProcSupplier.tenant_id == apex_id, ProcSupplier.code == "SUP-DEMO-02"
            )
        )
        bill1_c = await db.scalar(
            select(ApBill).where(
                ApBill.tenant_id == apex_id,
                ApBill.supplier_invoice_number == "DEMO-SINV-001",
            )
        )
        bill2_c = await db.scalar(
            select(ApBill).where(
                ApBill.tenant_id == apex_id,
                ApBill.supplier_invoice_number == "DEMO-SINV-002",
            )
        )
        sup1_id = sup1_c.id if sup1_c is not None else None
        sup2_id = sup2_c.id if sup2_c is not None else None
        bill1_id = bill1_c.id if bill1_c is not None else None
        bill2_id = bill2_c.id if bill2_c is not None else None
        # Partial Supplier Payment: 5000.00 against Bill 1 (9440.00 -> 4440.00 open)
        sp1_exists = await db.scalar(
            select(FinPayment).where(
                FinPayment.tenant_id == apex_id,
                FinPayment.direction == PaymentDirection.SUPPLIER_PAYMENT.value,
                FinPayment.canonical_transaction_id == "DEMO-UTR-SP-5000",
            )
        )
        if (
            sp1_exists is None
            and bank_pa_id is not None
            and sup1_id is not None
            and bill1_id is not None
        ):
            sp1_d = await create_supplier_payment_draft(
                db,
                principal=admin_p,
                payload=SupplierPaymentCreateRequest(
                    supplier_id=sup1_id,
                    payment_account_id=bank_pa_id,
                    effective_date=demo_today_c,
                    method="bank_transfer",
                    gross_amount="5000.00",
                    canonical_transaction_id="DEMO-UTR-SP-5000",
                    memo="DEMO partial supplier payment vs Bill 1 (synthetic)",
                    initial_allocations=[
                        SupplierPaymentAllocationInput(bill_id=bill1_id, amount="5000.00")
                    ],
                ),
                idempotency_key=f"demo-sp1-{apex_id}",
            )
            await set_tenant_context(db, apex_id)
            sp1_s = await submit_supplier_payment(
                db,
                principal=admin_p,
                payment_id=sp1_d.id,
                payload=SupplierPaymentVersionActionRequest(expected_version=sp1_d.version),
                idempotency_key=f"demo-sp1-sub-{apex_id}",
            )
            await set_tenant_context(db, apex_id)
            await post_supplier_payment(
                db,
                principal=acct_p,
                payment_id=sp1_s.id,
                payload=SupplierPaymentPostRequest(
                    expected_version=sp1_s.version, confirm_unallocated_advance=False
                ),
                idempotency_key=f"demo-sp1-post-{apex_id}",
            )

        # Supplier Payment with Advance: 6000.00 -> 4000.00 to Bill 2 + 2000.00 advance (1410)
        await set_tenant_context(db, apex_id)
        sp2_exists = await db.scalar(
            select(FinPayment).where(
                FinPayment.tenant_id == apex_id,
                FinPayment.direction == PaymentDirection.SUPPLIER_PAYMENT.value,
                FinPayment.canonical_transaction_id == "DEMO-UTR-SP-6000",
            )
        )
        if (
            sp2_exists is None
            and bank_pa_id is not None
            and sup2_id is not None
            and bill2_id is not None
        ):
            sp2_d = await create_supplier_payment_draft(
                db,
                principal=admin_p,
                payload=SupplierPaymentCreateRequest(
                    supplier_id=sup2_id,
                    payment_account_id=bank_pa_id,
                    effective_date=demo_today_c,
                    method="bank_transfer",
                    gross_amount="6000.00",
                    canonical_transaction_id="DEMO-UTR-SP-6000",
                    memo="DEMO supplier payment + 2000.00 advance (synthetic)",
                    initial_allocations=[
                        SupplierPaymentAllocationInput(bill_id=bill2_id, amount="4000.00")
                    ],
                ),
                idempotency_key=f"demo-sp2-{apex_id}",
            )
            await set_tenant_context(db, apex_id)
            sp2_s = await submit_supplier_payment(
                db,
                principal=admin_p,
                payment_id=sp2_d.id,
                payload=SupplierPaymentVersionActionRequest(expected_version=sp2_d.version),
                idempotency_key=f"demo-sp2-sub-{apex_id}",
            )
            await set_tenant_context(db, apex_id)
            await post_supplier_payment(
                db,
                principal=acct_p,
                payment_id=sp2_s.id,
                payload=SupplierPaymentPostRequest(
                    expected_version=sp2_s.version, confirm_unallocated_advance=True
                ),
                idempotency_key=f"demo-sp2-post-{apex_id}",
            )


async def seed_demo() -> None:
    """Idempotently seed synthetic demo orgs, role users, and sample records."""
    settings = get_settings()
    assert_demo_db_name(settings.POSTGRES_DB)
    raw_pw = require_demo_password(os.environ.get("DEMO_USER_PASSWORD"))
    pw_hash = hash_password(raw_pw)

    engine = create_async_engine(settings.sqlalchemy_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        # Verify live connection DB name before ANY write
        async with engine.connect() as probe:
            row = (await probe.execute(text("SELECT current_database()"))).fetchone()
            assert_verified_demo_connection_db(row[0] if row else None)

        async with factory.begin() as db:
            apex = await _ensure_org(
                db,
                name="Apex Industrial Demo",
                slug=APEX_SLUG,
                default_currency="INR",
            )
            northwind = await _ensure_org(
                db,
                name="Northwind Services Demo",
                slug=NORTHWIND_SLUG,
                default_currency="USD",
            )
            apex_id = apex.id
            nw_id = northwind.id

        # Run per-tenant backfills cleanly using existing CLI modules (idempotent)
        for mod in _TENANT_BACKFILL_MODULES:
            _run_module(mod, "--tenant-id", str(apex_id))
            _run_module(mod, "--tenant-id", str(nw_id))

        async with factory.begin() as db:
            await set_tenant_context(db, apex_id)
            sys_roles_apex = await _load_system_roles(db, tenant_id=apex_id)
            billing_role = await _ensure_custom_role(
                db,
                tenant_id=apex_id,
                name="Billing Clerk",
                slug="billing_clerk",
                perm_codes=(
                    "crm:accounts:read",
                    "sales:products:read",
                    "sales:orders:read",
                    "finance:accounts:read",
                    "finance:taxes:read",
                    "finance:invoices:read",
                    "finance:invoices:create",
                    "finance:invoices:update",
                    "finance:notes:read",
                    "finance:notes:create",
                    "procurement:suppliers:read",
                    "procurement:orders:read",
                    "procurement:receipts:read",
                    "finance:ap_bills:read",
                    "finance:ap_bills:create",
                    "finance:ap_bills:update",
                    "finance:ap_notes:read",
                    "finance:ap_notes:create",
                    "finance:payment_accounts:read",
                    "finance:receipts:read",
                    "finance:receipts:create",
                    "finance:receipts:update",
                    "finance:receipts:submit",
                    "finance:supplier_payments:read",
                    "finance:supplier_payments:create",
                    "finance:supplier_payments:update",
                    "finance:supplier_payments:submit",
                ),
            )
            acct_role = await _ensure_custom_role(
                db,
                tenant_id=apex_id,
                name="Accountant",
                slug="accountant",
                perm_codes=(
                    "crm:accounts:read",
                    "sales:products:read",
                    "sales:orders:read",
                    "procurement:suppliers:read",
                    "procurement:orders:read",
                    "procurement:receipts:read",
                    "finance:settings:read",
                    "finance:accounts:read",
                    "finance:periods:read",
                    "finance:journals:read",
                    "finance:journals:post",
                    "finance:journals:reverse",
                    "finance:reports:read",
                    "finance:taxes:read",
                    "finance:invoices:read",
                    "finance:invoices:issue",
                    "finance:invoices:void",
                    "finance:notes:read",
                    "finance:notes:issue",
                    "finance:notes:void",
                    "finance:reconciliation:read",
                    "finance:inventory_gl:read",
                    "finance:ap_bills:read",
                    "finance:ap_bills:post",
                    "finance:ap_bills:void",
                    "finance:ap_notes:read",
                    "finance:ap_notes:post",
                    "finance:ap_notes:void",
                    "finance:ap_reconciliation:read",
                    "finance:payment_accounts:read",
                    "finance:receipts:read",
                    "finance:receipts:post",
                    "finance:receipts:allocate",
                    "finance:receipts:unapply",
                    "finance:receipts:reverse",
                    "finance:receipts:export",
                    "finance:supplier_payments:read",
                    "finance:supplier_payments:post",
                    "finance:supplier_payments:allocate",
                    "finance:supplier_payments:unapply",
                    "finance:supplier_payments:reverse",
                    "finance:supplier_payments:export",
                ),
            )
            admin_u = await _ensure_user(
                db,
                email="admin@demo.businesssuite.app",
                full_name="Demo Admin",
                password_hash=pw_hash,
            )
            sm_u = await _ensure_user(
                db,
                email="sales.manager@demo.businesssuite.app",
                full_name="Demo Sales Manager",
                password_hash=pw_hash,
            )
            sr_u = await _ensure_user(
                db,
                email="sales.rep@demo.businesssuite.app",
                full_name="Demo Sales Rep",
                password_hash=pw_hash,
            )
            ro_u = await _ensure_user(
                db,
                email="readonly@demo.businesssuite.app",
                full_name="Demo Read Only",
                password_hash=pw_hash,
            )
            bill_u = await _ensure_user(
                db,
                email="billing@demo.businesssuite.app",
                full_name="Demo Billing Clerk",
                password_hash=pw_hash,
            )
            acct_u = await _ensure_user(
                db,
                email="accountant@demo.businesssuite.app",
                full_name="Demo Accountant",
                password_hash=pw_hash,
            )

            admin_mem = await _ensure_membership(
                db,
                tenant_id=apex_id,
                user_id=admin_u.id,
                role_id=sys_roles_apex["organization_admin"].id,
            )
            await _ensure_membership(
                db,
                tenant_id=apex_id,
                user_id=sm_u.id,
                role_id=sys_roles_apex["sales_manager"].id,
            )
            await _ensure_membership(
                db,
                tenant_id=apex_id,
                user_id=sr_u.id,
                role_id=sys_roles_apex["sales_rep"].id,
            )
            await _ensure_membership(
                db,
                tenant_id=apex_id,
                user_id=ro_u.id,
                role_id=sys_roles_apex["read_only"].id,
            )
            await _ensure_membership(
                db, tenant_id=apex_id, user_id=bill_u.id, role_id=billing_role.id
            )
            acct_mem = await _ensure_membership(
                db, tenant_id=apex_id, user_id=acct_u.id, role_id=acct_role.id
            )

        async with factory.begin() as db:
            await set_tenant_context(db, nw_id)
            sys_roles_nw = await _load_system_roles(db, tenant_id=nw_id)
            await _ensure_membership(
                db,
                tenant_id=nw_id,
                user_id=admin_u.id,
                role_id=sys_roles_nw["organization_admin"].id,
            )

        await _seed_apex_domain_data(
            factory,
            apex_id=apex_id,
            admin_user=admin_u,
            admin_mem=admin_mem,
            acct_user=acct_u,
            acct_mem=acct_mem,
        )
        print(
            "Demo seed complete (synthetic data only; CA review required before production use). "
            f"Organizations: '{APEX_SLUG}', '{NORTHWIND_SLUG}'. "
            "Accounts: admin@demo.businesssuite.app, sales.manager@demo.businesssuite.app, "
            "sales.rep@demo.businesssuite.app, readonly@demo.businesssuite.app, "
            "billing@demo.businesssuite.app, accountant@demo.businesssuite.app.",
            flush=True,
        )
    finally:
        await engine.dispose()


def run_bootstrap() -> None:
    """Fail-closed idempotent bootstrap: migrate -> grants -> catalogs -> synthetic demo seed."""
    settings = get_settings()
    assert_demo_db_name(settings.POSTGRES_DB)
    require_demo_password(os.environ.get("DEMO_USER_PASSWORD"))

    print("Demo bootstrap: running alembic upgrade head...", flush=True)
    _run_module("alembic", "upgrade", "head")

    _apply_post_migration_tenant_discovery_grants()

    print("Demo bootstrap: running catalog-only backfills (2D through 3D-3b)...", flush=True)
    for mod in _CATALOG_BACKFILL_MODULES:
        _run_module(mod, "--catalog-only")

    print("Demo bootstrap: seeding synthetic demo data...", flush=True)
    asyncio.run(seed_demo())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bootstrap", action="store_true", help="Migrate, grant, backfill, and seed."
    )
    parser.add_argument("--seed-only", action="store_true", help="Run synthetic demo seed only.")
    args = parser.parse_args()
    configure_windows_event_loop()
    try:
        if args.bootstrap:
            run_bootstrap()
        elif args.seed_only:
            asyncio.run(seed_demo())
        else:
            parser.error("Specify --bootstrap or --seed-only.")
    except DemoGuardError as exc:
        parser.exit(1, f"DEMO GUARD BLOCKED: {exc}\n")


if __name__ == "__main__":
    main()
