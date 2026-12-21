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
from app.modules.ar.gst import compute_gstin_check_char
from app.modules.ar.invoices_service import create_invoice, issue_invoice
from app.modules.ar.models import FinTaxRate, InvoicePriceMode, NoteReasonCode, NoteType, TaxRegime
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
from app.modules.inventory.models import InvWarehouse, StockMovementType, StockReferenceType
from app.modules.inventory.stock_service import (
    apply_stock_movement,
    ensure_and_lock_stock_balances,
)
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.organizations.schemas import OrganizationSettingUpdate
from app.modules.organizations.service import update_organization_settings
from app.modules.procurement.models import ProcSupplier
from app.modules.rbac.catalog import ALL_PERMISSIONS
from app.modules.rbac.models import MembershipRoleAssignment, Permission, Role, RolePermission
from app.modules.sales.models import ProductType, SalesProduct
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

        # 5. Procurement supplier
        sup = await db.scalar(
            select(ProcSupplier).where(
                ProcSupplier.tenant_id == apex_id, ProcSupplier.code == "SUP-DEMO-01"
            )
        )
        if sup is None:
            db.add(
                ProcSupplier(
                    id=uuid.uuid4(),
                    tenant_id=apex_id,
                    code="SUP-DEMO-01",
                    name="Western Alloys & Fittings (Demo)",
                    is_active=True,
                    currency="INR",
                    email="orders@western-demo.app",
                )
            )
            await db.flush()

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
        from app.modules.ar.models import ArInvoice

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

    print("Demo bootstrap: running catalog-only backfills (2D through 3D-1)...", flush=True)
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
