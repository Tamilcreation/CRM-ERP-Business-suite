"""Unit tests for Phase 3D-1 tax rates service, GL validation, and org tax fields."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from app.common.models import Base
from app.core.exceptions import AppError
from app.modules.ar.models import ArInvoice, ArInvoiceLine, TaxRegime
from app.modules.ar.schemas import TaxRateCreate, TaxRateUpdate
from app.modules.ar.tax_rates_service import (
    create_tax_rate,
    delete_tax_rate,
    list_tax_rates,
    update_tax_rate,
)
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.models import CrmAccount
from app.modules.finance.coa_service import initialize_finance, list_accounts
from app.modules.finance.schemas import FinanceInitializeRequest
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.organizations.schemas import OrganizationSettingUpdate
from app.modules.organizations.service import update_organization_settings
from app.modules.rbac.catalog import ALL_PERMISSIONS
from app.modules.users.models import OrganizationMembership, User
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


async def _setup() -> tuple[
    async_sessionmaker[AsyncSession],
    object,
    Organization,
    TenantPrincipalContext,
    dict[str, uuid.UUID],
]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    async with factory.begin() as db:
        user = User(id=uuid.uuid4(), email=f"u-{uuid.uuid4().hex[:6]}@tax.test", password_hash="$x")
        org = Organization(id=uuid.uuid4(), name="GST Co", slug=f"gst-{uuid.uuid4().hex[:8]}")
        db.add_all([user, org])
        await db.flush()
        db.add(OrganizationSetting(tenant_id=org.id, default_currency="INR"))
        mem = OrganizationMembership(tenant_id=org.id, user_id=user.id, status="active")
        db.add(mem)
        await db.flush()

        p = TenantPrincipalContext(
            user_id=user.id,
            email=user.email,
            session_id=uuid.uuid4(),
            active_organization_id=org.id,
            membership_id=mem.id,
            permissions=frozenset(spec.code for spec in ALL_PERMISSIONS),
        )
        await initialize_finance(
            db,
            principal=p,
            payload=FinanceInitializeRequest(
                functional_currency="INR",
                fiscal_year_start_month=4,
                initial_fiscal_year_start_year=2026,
            ),
            idempotency_key=f"init-{org.id}",
        )
        accts = (await list_accounts(db, principal=p, limit=100)).items
        by_code = {a.code: a.id for a in accts}
    return factory, engine, org, p, by_code


def test_tax_rate_schema_rejects_positive_non_gst_and_bad_gst_split() -> None:
    with pytest.raises(ValidationError, match="must have 0% rate"):
        TaxRateCreate(
            code="GEN10",
            name="Generic 10%",
            tax_regime=TaxRegime.GENERIC,
            rate_pct=Decimal("10.000"),
            effective_from=date(2026, 4, 1),
        )
    with pytest.raises(ValidationError, match="cgst_rate_pct \\+ sgst_rate_pct"):
        TaxRateCreate(
            code="BAD18",
            name="Bad Split",
            tax_regime=TaxRegime.GST,
            rate_pct=Decimal("18.000"),
            cgst_rate_pct=Decimal("10.000"),
            sgst_rate_pct=Decimal("9.000"),
            igst_rate_pct=Decimal("18.000"),
            effective_from=date(2026, 4, 1),
        )


@pytest.mark.asyncio
async def test_tax_rate_crud_lock_in_use_and_account_type_validation() -> None:
    factory, engine, org, p, by_code = await _setup()
    try:
        async with factory.begin() as db:
            # Wrong account type (asset for output tax) rejected cleanly
            with pytest.raises(AppError) as exc:
                await create_tax_rate(
                    db,
                    principal=p,
                    payload=TaxRateCreate(
                        code="BADACCT",
                        name="Bad Acct",
                        tax_regime=TaxRegime.GST,
                        rate_pct=Decimal("18.000"),
                        cgst_rate_pct=Decimal("9.000"),
                        sgst_rate_pct=Decimal("9.000"),
                        igst_rate_pct=Decimal("18.000"),
                        output_cgst_account_id=by_code["1200"],
                        effective_from=date(2026, 4, 1),
                    ),
                    idempotency_key="tr-bad-1",
                )
            assert exc.value.status_code == 409

            # Valid test GST rate (test data only - A4)
            created = await create_tax_rate(
                db,
                principal=p,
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
                    input_cgst_account_id=by_code["1451"],
                    input_sgst_account_id=by_code["1452"],
                    input_igst_account_id=by_code["1453"],
                    effective_from=date(2026, 4, 1),
                ),
                idempotency_key="tr-ok-1",
            )
            assert created.code == "GST18"
            listed = await list_tax_rates(db, principal=p)
            assert listed.total == 1

            # Update unused rate works
            updated = await update_tax_rate(
                db,
                principal=p,
                rate_id=created.id,
                payload=TaxRateUpdate(expected_version=1, name="Updated GST 18%"),
            )
            assert updated.version == 2
            assert updated.name == "Updated GST 18%"

            # Delete unused rate works
            exempt = await create_tax_rate(
                db,
                principal=p,
                payload=TaxRateCreate(
                    code="EXEMPT",
                    name="Exempt 0%",
                    tax_regime=TaxRegime.EXEMPT,
                    rate_pct=Decimal("0.000"),
                    effective_from=date(2026, 4, 1),
                ),
                idempotency_key="tr-ex-1",
            )
            await delete_tax_rate(db, principal=p, rate_id=exempt.id, expected_version=1)

            # Simulate issued invoice line referencing GST18 -> locks rate_pct changes
            acct = CrmAccount(
                id=uuid.uuid4(), tenant_id=org.id, name="Buyer", currency="INR"
            )
            db.add(acct)
            await db.flush()
            inv = ArInvoice(
                id=uuid.uuid4(),
                tenant_id=org.id,
                crm_account_id=acct.id,
                status="issued",
                invoice_number="INV-2627-000001",
                series_prefix="INV",
                invoice_date=date(2026, 4, 10),
                due_date=date(2026, 4, 20),
                currency="INR",
                supply_type="intra_state",
                price_mode="exclusive",
                taxable_subtotal=Decimal("100.00"),
                cgst_total=Decimal("9.00"),
                sgst_total=Decimal("9.00"),
                tax_total=Decimal("18.00"),
                grand_total=Decimal("118.00"),
                creator_membership_id=p.membership_id,
                issued_by_membership_id=p.membership_id,
                issued_at=created.created_at,
                journal_entry_id=uuid.uuid4(),
            )
            db.add(inv)
            await db.flush()
            db.add(
                ArInvoiceLine(
                    id=uuid.uuid4(),
                    tenant_id=org.id,
                    invoice_id=inv.id,
                    line_number=1,
                    revenue_account_id=by_code["4100"],
                    tax_rate_id=created.id,
                    description="Widget",
                    quantity=Decimal("1.0000"),
                    unit_price=Decimal("100.0000"),
                    line_gross=Decimal("100.00"),
                    taxable_amount=Decimal("100.00"),
                    tax_regime_snapshot="gst",
                    tax_rate_pct_snapshot=Decimal("18.000"),
                    cgst_rate_pct_snapshot=Decimal("9.000"),
                    sgst_rate_pct_snapshot=Decimal("9.000"),
                    cgst_amount=Decimal("9.00"),
                    sgst_amount=Decimal("9.00"),
                    tax_amount=Decimal("18.00"),
                    line_total=Decimal("118.00"),
                )
            )
            await db.flush()

            with pytest.raises(AppError) as lock_exc:
                await update_tax_rate(
                    db,
                    principal=p,
                    rate_id=created.id,
                    payload=TaxRateUpdate(
                        expected_version=2,
                        rate_pct=Decimal("5.000"),
                        cgst_rate_pct=Decimal("2.500"),
                        sgst_rate_pct=Decimal("2.500"),
                        igst_rate_pct=Decimal("5.000"),
                    ),
                )
            assert lock_exc.value.code == "tax_rate_locked_in_use"

            # Verify org settings GSTIN validation & mismatch rejection (A4, A20)
            updated_s = await update_organization_settings(
                db,
                tenant_id=org.id,
                actor_user_id=p.user_id,
                actor_membership_id=p.membership_id,
                payload=OrganizationSettingUpdate(
                    gst_registered=True,
                    gst_state_code="27",
                    gstin="27AAPFU0939F1ZV",
                    einvoice_applicability="not_applicable",
                    invoice_rounding_mode="rupee_nearest",
                ),
            )
            assert updated_s.gstin == "27AAPFU0939F1ZV"
            assert updated_s.einvoice_applicability == "not_applicable"

            with pytest.raises(AppError, match="does not match state_code"):
                await update_organization_settings(
                    db,
                    tenant_id=org.id,
                    actor_user_id=p.user_id,
                    actor_membership_id=p.membership_id,
                    payload=OrganizationSettingUpdate(gst_state_code="29"),
                )
    finally:
        await engine.dispose()  # type: ignore[attr-defined]
