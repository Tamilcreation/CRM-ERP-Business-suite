"""SQLite schema & constraint tests for Phase 3D-1 models and COA template."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from app.common.models import Base
from app.modules.ar.models import (
    ArCreditDebitNote,
    ArInvoice,
    ArNumberSequence,
    FinTaxRate,
)
from app.modules.finance.coa_template import GENERIC_SMB_COA_TEMPLATE
from app.modules.organizations.models import Organization, OrganizationSetting
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


def test_coa_template_contains_4300_and_3d_gst_accounts() -> None:
    by_code = {spec.code: spec for spec in GENERIC_SMB_COA_TEMPLATE}
    by_subtype = {
        spec.account_subtype: spec
        for spec in GENERIC_SMB_COA_TEMPLATE
        if spec.account_subtype
    }

    # Existing 3C system accounts required by 3D-1 (A6, A19)
    assert by_subtype["accounts_receivable"].code == "1200"
    assert by_subtype["sales_revenue"].code == "4100"
    assert by_subtype["service_revenue"].code == "4200"
    assert by_subtype["sales_contra"].code == "4300"
    assert by_subtype["sales_contra"].is_contra is True

    # New 3D GST & round-off accounts (2300 remains a leaf so existing orgs are unaffected)
    assert by_code["2300"].is_group is False
    for code, subtype in (
        ("1450", "input_gst_group"),
        ("1451", "input_cgst"),
        ("1452", "input_sgst"),
        ("1453", "input_igst"),
        ("2310", "output_cgst"),
        ("2320", "output_sgst"),
        ("2330", "output_igst"),
        ("4950", "round_off_income"),
        ("5950", "round_off_expense"),
    ):
        assert code in by_code
        assert by_code[code].account_subtype == subtype
        assert by_code[code].is_system is True


def test_ar_schema_amendment_invariants() -> None:
    # A2 / A15: Credit/Debit notes must NOT have affects_billed_qty
    assert "affects_billed_qty" not in ArCreditDebitNote.__table__.columns
    # A18: sequence must track last_issued_date
    assert "last_issued_date" in ArNumberSequence.__table__.columns
    # A13 / A16 / A22: void_date on invoices and notes
    assert "void_date" in ArInvoice.__table__.columns
    assert "void_date" in ArCreditDebitNote.__table__.columns
    # A5 / A20: default einvoice_applicability is 'unknown', default rounding is 'none'
    assert OrganizationSetting.__table__.columns["einvoice_applicability"].default.arg == "unknown"
    assert OrganizationSetting.__table__.columns["invoice_rounding_mode"].default.arg == "none"


@pytest.mark.asyncio
async def test_tax_rate_rejects_positive_rate_generic_and_non_gst() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            org = Organization(
                id=uuid.uuid4(), name="Tax Check Co", slug=f"tc-{uuid.uuid4().hex[:8]}"
            )
            db.add(org)
            await db.flush()

            bad_generic = FinTaxRate(
                tenant_id=org.id,
                code="GEN10",
                name="Generic 10%",
                tax_regime="generic",
                rate_pct=Decimal("10.000"),
                cgst_rate_pct=Decimal("0.000"),
                sgst_rate_pct=Decimal("0.000"),
                igst_rate_pct=Decimal("0.000"),
                effective_from=date(2026, 4, 1),
            )
            db.add(bad_generic)
            with pytest.raises(IntegrityError):
                await db.flush()
            await db.rollback()

            db.add(org)
            await db.flush()
            bad_non_gst = FinTaxRate(
                tenant_id=org.id,
                code="NG5",
                name="Non-GST 5%",
                tax_regime="non_gst",
                rate_pct=Decimal("5.000"),
                cgst_rate_pct=Decimal("0.000"),
                sgst_rate_pct=Decimal("0.000"),
                igst_rate_pct=Decimal("0.000"),
                effective_from=date(2026, 4, 1),
            )
            db.add(bad_non_gst)
            with pytest.raises(IntegrityError):
                await db.flush()
    finally:
        await engine.dispose()
