"""Unit tests for Phase 3D-1 pure helpers: tax math, GSTIN, FY code, PoS, round-off, lengths."""

from datetime import date
from decimal import Decimal

import pytest
from app.modules.ar.gst import (
    INDIAN_GST_STATE_CODES,
    compute_gstin_check_char,
    is_sec_34_credit_note_time_limit_exceeded,
    is_valid_indian_state_code,
    resolve_place_of_supply,
    validate_gstin,
    validate_hsn_sac_code,
    validate_indian_state_code,
)
from app.modules.ar.money import (
    MAX_UNIT_PRICE,
    compute_ar_document_totals,
    compute_ar_line_amounts,
)
from app.modules.ar.numbering_format import (
    MAX_DOC_SEQUENCE,
    compute_fy_short_code,
    format_ar_document_number,
    validate_series_prefix,
)


def _make_valid_gstin(state_code: str, pan_body: str = "ABCDE1234F", entity: str = "1") -> str:
    prefix_14 = f"{state_code}{pan_body}{entity}Z"
    return prefix_14 + compute_gstin_check_char(prefix_14)


def test_indian_state_codes_exclude_discontinued_and_old_codes() -> None:
    assert is_valid_indian_state_code("27") is True  # Maharashtra
    assert is_valid_indian_state_code("26") is True  # DNH & Daman and Diu
    assert is_valid_indian_state_code("37") is True  # Andhra Pradesh (new)
    assert is_valid_indian_state_code("38") is True  # Ladakh
    assert is_valid_indian_state_code("97") is True  # Other Territory
    assert is_valid_indian_state_code("99") is True  # Centre Jurisdiction
    # Discontinued/replaced codes must be rejected (A20).
    assert is_valid_indian_state_code("25") is False
    assert is_valid_indian_state_code("28") is False
    assert is_valid_indian_state_code("00") is False
    assert is_valid_indian_state_code("40") is False
    assert len(INDIAN_GST_STATE_CODES) == 38
    with pytest.raises(ValueError, match="active Indian GST"):
        validate_indian_state_code("25")


def test_gstin_validation_format_checksum_and_state_match() -> None:
    valid_mh = _make_valid_gstin("27")
    assert validate_gstin(valid_mh.lower(), expected_state_code="27") == valid_mh
    assert validate_gstin("27AAPFU0939F1ZV", expected_state_code="27") == "27AAPFU0939F1ZV"

    # Bad checksum
    bad_char = "0" if valid_mh[-1] != "0" else "1"
    with pytest.raises(ValueError, match="checksum"):
        validate_gstin(valid_mh[:-1] + bad_char)

    # State prefix mismatch (A4)
    with pytest.raises(ValueError, match="does not match state_code"):
        validate_gstin(valid_mh, expected_state_code="29")

    # Discontinued state prefix 25 / 28
    with pytest.raises(ValueError, match="state prefix"):
        validate_gstin(_make_valid_gstin("25"))

    # Bad format
    with pytest.raises(ValueError, match="format"):
        validate_gstin("INVALID123")


def test_hsn_sac_validation_notification_78_2020() -> None:
    assert (
        validate_hsn_sac_code(
            "9983", gst_registered=True, annual_turnover_over_5cr=False, is_b2b=True
        )
        == "9983"
    )
    assert (
        validate_hsn_sac_code(
            None, gst_registered=True, annual_turnover_over_5cr=False, is_b2b=False
        )
        is None
    )
    with pytest.raises(ValueError, match="minimum 4 digits"):
        validate_hsn_sac_code(
            None, gst_registered=True, annual_turnover_over_5cr=False, is_b2b=True
        )
    with pytest.raises(ValueError, match="at least 6 digits"):
        validate_hsn_sac_code(
            "8471", gst_registered=True, annual_turnover_over_5cr=True, is_b2b=False
        )
    assert (
        validate_hsn_sac_code(
            "847130", gst_registered=True, annual_turnover_over_5cr=True, is_b2b=False
        )
        == "847130"
    )


def test_place_of_supply_and_no_header_exempt() -> None:
    # Non-GST org
    ng = resolve_place_of_supply(
        gst_registered=False, supplier_state_code=None, is_b2b=False, has_goods_line=True
    )
    assert ng.supply_type == "non_gst"
    assert ng.state_code is None

    # Intra-state goods (shipping matches supplier)
    intra = resolve_place_of_supply(
        gst_registered=True,
        supplier_state_code="27",
        is_b2b=True,
        has_goods_line=True,
        shipping_state_code="27",
        billing_state_code="29",
    )
    assert intra.supply_type == "intra_state"
    assert intra.state_code == "27"
    assert intra.rule_code == "igst_10_a"

    # Inter-state B2C goods (Sec 10(ca))
    inter_b2c = resolve_place_of_supply(
        gst_registered=True,
        supplier_state_code="27",
        is_b2b=False,
        has_goods_line=True,
        billing_state_code="33",
    )
    assert inter_b2c.supply_type == "inter_state"
    assert inter_b2c.state_code == "33"
    assert inter_b2c.rule_code == "igst_10_ca"

    # Services (Sec 12(2))
    svc = resolve_place_of_supply(
        gst_registered=True,
        supplier_state_code="27",
        is_b2b=True,
        has_goods_line=False,
        billing_state_code="29",
    )
    assert svc.supply_type == "inter_state"
    assert svc.rule_code == "igst_12_2"

    # Override
    ov = resolve_place_of_supply(
        gst_registered=True,
        supplier_state_code="27",
        is_b2b=True,
        has_goods_line=True,
        override_state_code="24",
        override_rule_code="igst_10_b",
    )
    assert ov.supply_type == "inter_state"
    assert ov.state_code == "24"
    assert ov.rule_code == "igst_10_b"


def test_sec_34_credit_note_time_limit() -> None:
    # Apr 2026 - Mar 2027 FY -> Nov 30, 2027 deadline
    assert (
        is_sec_34_credit_note_time_limit_exceeded(
            original_invoice_date=date(2026, 4, 15),
            note_date=date(2027, 11, 30),
            fiscal_year_start_month=4,
        )
        is False
    )
    assert (
        is_sec_34_credit_note_time_limit_exceeded(
            original_invoice_date=date(2026, 4, 15),
            note_date=date(2027, 12, 1),
            fiscal_year_start_month=4,
        )
        is True
    )
    # Jan - Dec 2026 FY -> Nov 30, 2026 deadline
    assert (
        is_sec_34_credit_note_time_limit_exceeded(
            original_invoice_date=date(2026, 1, 10),
            note_date=date(2026, 12, 1),
            fiscal_year_start_month=1,
        )
        is True
    )


def test_fy_short_codes_and_rule_46b_document_numbering() -> None:
    assert compute_fy_short_code(date(2026, 1, 1), date(2026, 12, 31)) == "2026"
    assert compute_fy_short_code(date(2026, 4, 1), date(2027, 3, 31)) == "2627"

    assert format_ar_document_number("INV", "2627", 1) == "INV-2627-000001"
    assert format_ar_document_number("INV", "2026", 1) == "INV-2026-000001"
    assert format_ar_document_number("CN", "2627", 42) == "CN-2627-000042"
    assert format_ar_document_number("DN", "2627", 7) == "DN-2627-000007"

    # Worst-case 4-char prefix + max 6-digit seq fits Rule 46(b) 16-char cap exactly.
    worst = format_ar_document_number("MUM1", "2627", MAX_DOC_SEQUENCE)
    assert worst == "MUM1-2627-999999"
    assert len(worst) == 16

    with pytest.raises(ValueError, match="1..4"):
        validate_series_prefix("INVOI")
    with pytest.raises(ValueError, match="sequence_number"):
        format_ar_document_number("INV", "2627", 1000000)


def test_exclusive_and_inclusive_tax_math_zero_drift() -> None:
    # Exclusive 18% intra-state (test rate only - A4)
    ex = compute_ar_line_amounts(
        quantity=Decimal("3.0000"),
        unit_price=Decimal("333.3333"),
        discount_pct=Decimal("0.00"),
        price_mode="exclusive",
        supply_type="intra_state",
        tax_regime="gst",
        rate_pct=Decimal("18.000"),
        cgst_rate_pct=Decimal("9.000"),
        sgst_rate_pct=Decimal("9.000"),
        igst_rate_pct=Decimal("18.000"),
    )
    # 3 * 333.3333 = 999.9999 -> 1000.00; 9% = 90.00 each
    assert ex.taxable_amount == Decimal("1000.00")
    assert ex.cgst_amount == Decimal("90.00")
    assert ex.sgst_amount == Decimal("90.00")
    assert ex.igst_amount == Decimal("0.00")
    assert ex.line_total == Decimal("1180.00")

    # Inclusive 5% intra-state with odd paise -> CGST + SGST must equal tax exactly!
    inc = compute_ar_line_amounts(
        quantity=Decimal("1.0000"),
        unit_price=Decimal("100.0000"),
        discount_pct=Decimal("0.00"),
        price_mode="inclusive",
        supply_type="intra_state",
        tax_regime="gst",
        rate_pct=Decimal("5.000"),
        cgst_rate_pct=Decimal("2.500"),
        sgst_rate_pct=Decimal("2.500"),
        igst_rate_pct=Decimal("5.000"),
    )
    # 100 / 1.05 = 95.238... -> 95.24; tax = 4.76 -> 2.38 + 2.38
    assert inc.taxable_amount == Decimal("95.24")
    assert inc.tax_amount == Decimal("4.76")
    assert inc.cgst_amount + inc.sgst_amount == inc.tax_amount
    assert inc.line_total == Decimal("100.00")

    # Awkward inclusive 18% giving odd paise tax (1.01) -> splits .51 + .50 cleanly!
    awk = compute_ar_line_amounts(
        quantity=Decimal("1.0000"),
        unit_price=Decimal("101.0000"),
        discount_pct=Decimal("0.00"),
        price_mode="inclusive",
        supply_type="intra_state",
        tax_regime="gst",
        rate_pct=Decimal("18.000"),
        cgst_rate_pct=Decimal("9.000"),
        sgst_rate_pct=Decimal("9.000"),
        igst_rate_pct=Decimal("18.000"),
    )
    assert awk.taxable_amount + awk.tax_amount == Decimal("101.00")
    assert awk.cgst_amount + awk.sgst_amount == awk.tax_amount


def test_sec_170_round_off_examples_and_overflow_guards() -> None:
    # 100.49 -> -0.49, 100.00 (A10)
    ln49 = compute_ar_line_amounts(
        quantity=Decimal("1"),
        unit_price=Decimal("100.49"),
        discount_pct=Decimal("0"),
        price_mode="exclusive",
        supply_type="non_gst",
        tax_regime="non_gst",
        rate_pct=Decimal("0"),
        cgst_rate_pct=Decimal("0"),
        sgst_rate_pct=Decimal("0"),
        igst_rate_pct=Decimal("0"),
    )
    t49 = compute_ar_document_totals([ln49], rounding_mode="rupee_nearest")
    assert t49.round_off_amount == Decimal("-0.49")
    assert t49.grand_total == Decimal("100.00")

    # 100.50 -> +0.50, 101.00 (A10)
    ln50 = compute_ar_line_amounts(
        quantity=Decimal("1"),
        unit_price=Decimal("100.50"),
        discount_pct=Decimal("0"),
        price_mode="exclusive",
        supply_type="non_gst",
        tax_regime="non_gst",
        rate_pct=Decimal("0"),
        cgst_rate_pct=Decimal("0"),
        sgst_rate_pct=Decimal("0"),
        igst_rate_pct=Decimal("0"),
    )
    t50 = compute_ar_document_totals([ln50], rounding_mode="rupee_nearest")
    assert t50.round_off_amount == Decimal("0.50")
    assert t50.grand_total == Decimal("101.00")

    # Rounding mode 'none' leaves paise intact
    t_none = compute_ar_document_totals([ln50], rounding_mode="none")
    assert t_none.round_off_amount == Decimal("0.00")
    assert t_none.grand_total == Decimal("100.50")

    # Overflow unit_price guard
    with pytest.raises(ValueError, match="unit_price"):
        compute_ar_line_amounts(
            quantity=Decimal("1"),
            unit_price=MAX_UNIT_PRICE + Decimal("1"),
            discount_pct=Decimal("0"),
            price_mode="exclusive",
            supply_type="non_gst",
            tax_regime="non_gst",
            rate_pct=Decimal("0"),
            cgst_rate_pct=Decimal("0"),
            sgst_rate_pct=Decimal("0"),
            igst_rate_pct=Decimal("0"),
        )


def test_generated_identifier_column_lengths_fit() -> None:
    sample_id = "12345678-1234-1234-1234-123456789012"
    scopes = [
        "fin.tax.create",
        "ar.inv.create",
        f"ar.inv.so:{sample_id}",
        f"ar.inv.issue:{sample_id}",
        f"ar.inv.void:{sample_id}",
        "ar.note.create",
        f"ar.note.issue:{sample_id}",
        f"ar.note.void:{sample_id}",
    ]
    assert all(len(s) <= 64 for s in scopes)

    audit_actions = [
        "finance.tax_rate.created",
        "finance.tax_rate.updated",
        "finance.tax_rate.deactivated",
        "finance.invoice.created",
        "finance.invoice.updated",
        "finance.invoice.deleted",
        "finance.invoice.issued",
        "finance.invoice.voided",
        "finance.invoice.exported",
        "finance.invoice.pos_overridden",
        "finance.note.created",
        "finance.note.updated",
        "finance.note.deleted",
        "finance.note.issued",
        "finance.note.voided",
        "finance.ar_reconciliation.viewed",
    ]
    assert all(len(a) <= 100 for a in audit_actions)

    source_types = ["ar_invoice", "ar_credit_note", "ar_debit_note"]
    source_events = ["issued", "voided"]
    assert all(len(t) <= 48 for t in source_types)
    assert all(len(e) <= 48 for e in source_events)

    reason_codes = [
        "sales_return",
        "price_correction",
        "deficient_service",
        "tax_correction",
        "additional_charge",
        "other",
    ]
    assert all(len(r) <= 32 for r in reason_codes)

    pos_rules = ["non_gst", "igst_10_a", "igst_10_b", "igst_10_c", "igst_10_ca", "igst_12_2"]
    assert all(len(r) <= 32 for r in pos_rules)
