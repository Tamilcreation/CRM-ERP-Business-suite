"""Official Indian GST state codes, GSTIN checksum validator, HSN/SAC & PoS helpers (A4, A7, A20).

Statutory references verified on 2026-12-20 against CBIC / GST Council publications.
Requires qualified Chartered Accountant (CA) review before production use.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Literal

SupplyType = Literal["intra_state", "inter_state", "non_gst"]

# Official GST State/UT Master Codes (Census 2011 + reorganizations).
# Discontinued '25' (Daman & Diu, merged into '26') and old '28' (undivided AP, replaced by '37')
# are intentionally excluded and rejected (A20).
INDIAN_GST_STATE_CODES: dict[str, str] = {
    "01": "Jammu and Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "26": "Dadra and Nagar Haveli and Daman and Diu",
    "27": "Maharashtra",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman and Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
    "97": "Other Territory",
    "99": "Centre Jurisdiction",
}

_GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_HSN_SAC_RE = re.compile(r"^[0-9]{4,8}$")
_BASE36_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def is_valid_indian_state_code(state_code: str | None) -> bool:
    """Return True iff `state_code` is in the authoritative active GST State/UT master table."""
    if not state_code:
        return False
    return state_code.strip() in INDIAN_GST_STATE_CODES


def validate_indian_state_code(state_code: str, *, field_name: str = "state_code") -> str:
    """Normalize and validate an Indian GST state/UT code; raise ValueError otherwise."""
    normalized = state_code.strip()
    if normalized not in INDIAN_GST_STATE_CODES:
        raise ValueError(
            f"Invalid {field_name} '{normalized}'. Must be an active Indian GST state/UT code."
        )
    return normalized


def compute_gstin_check_char(first_14: str) -> str:
    """Compute the 15th GSTIN check character using the official mod-36 weighted algorithm."""
    if len(first_14) != 14:
        raise ValueError("Expected exactly 14 characters to compute GSTIN check digit.")
    total = 0
    for idx, ch in enumerate(first_14):
        code_point = _BASE36_ALPHABET.find(ch)
        if code_point < 0:
            raise ValueError(f"Invalid GSTIN character '{ch}'.")
        factor = 1 if idx % 2 == 0 else 2
        product = code_point * factor
        quotient, remainder = divmod(product, 36)
        total += quotient + remainder
    check_code = (36 - (total % 36)) % 36
    return _BASE36_ALPHABET[check_code]


def validate_gstin(
    gstin: str,
    *,
    expected_state_code: str | None = None,
    field_name: str = "gstin",
) -> str:
    """Validate Indian GSTIN format, active state prefix, checksum, and optional state match."""
    normalized = gstin.strip().upper()
    if not _GSTIN_RE.match(normalized):
        raise ValueError(f"Invalid {field_name} format: must be a 15-character Indian GSTIN.")
    prefix = normalized[:2]
    if prefix not in INDIAN_GST_STATE_CODES:
        raise ValueError(
            f"Invalid {field_name} state prefix '{prefix}'. Not an active Indian GST state/UT code."
        )
    expected_check = compute_gstin_check_char(normalized[:14])
    if normalized[14] != expected_check:
        raise ValueError(f"Invalid {field_name} checksum digit.")
    if expected_state_code is not None:
        norm_state = expected_state_code.strip()
        if prefix != norm_state:
            raise ValueError(
                f"{field_name} state prefix '{prefix}' does not match state_code '{norm_state}'."
            )
    return normalized


def validate_hsn_sac_code(
    hsn_sac_code: str | None,
    *,
    gst_registered: bool,
    annual_turnover_over_5cr: bool,
    is_b2b: bool,
    line_label: str = "line",
) -> str | None:
    """Validate HSN/SAC format and digit length per CBIC Notification 78/2020–Central Tax."""
    if hsn_sac_code is None or not hsn_sac_code.strip():
        if gst_registered and (annual_turnover_over_5cr or is_b2b):
            min_digits = 6 if annual_turnover_over_5cr else 4
            raise ValueError(
                f"HSN/SAC code (minimum {min_digits} digits) is required for {line_label}."
            )
        return None
    normalized = hsn_sac_code.strip()
    if not _HSN_SAC_RE.match(normalized):
        raise ValueError(
            f"Invalid HSN/SAC code '{normalized}' for {line_label} (must be 4-8 digits)."
        )
    if gst_registered:
        if annual_turnover_over_5cr and len(normalized) < 6:
            raise ValueError(
                f"HSN/SAC code '{normalized}' for {line_label} must have at least 6 digits "
                "when annual turnover exceeds 5 Cr (Notification 78/2020)."
            )
        if not annual_turnover_over_5cr and is_b2b and len(normalized) < 4:
            raise ValueError(
                f"HSN/SAC code '{normalized}' for {line_label} must have at least 4 digits for B2B."
            )
    return normalized


@dataclass(frozen=True, slots=True)
class PlaceOfSupplyResolution:
    """Resolved statutory Place of Supply state code, rule identifier, and supply type."""

    state_code: str | None
    rule_code: str
    supply_type: SupplyType


def resolve_place_of_supply(
    *,
    gst_registered: bool,
    supplier_state_code: str | None,
    is_b2b: bool,
    has_goods_line: bool,
    shipping_state_code: str | None = None,
    billing_state_code: str | None = None,
    customer_state_code: str | None = None,
    override_state_code: str | None = None,
    override_rule_code: str | None = None,
) -> PlaceOfSupplyResolution:
    """Resolve GST Place of Supply (`IGST Sec 10 / Sec 12`) and header `supply_type` (A20).

    Note: Header `supply_type` is strictly `intra_state`, `inter_state`, or `non_gst`.
    Exemption is represented strictly at line level via `tax_regime`.
    """
    if not gst_registered:
        return PlaceOfSupplyResolution(
            state_code=None,
            rule_code="non_gst",
            supply_type="non_gst",
        )
    if not supplier_state_code:
        raise ValueError("Supplier GST state code is required for GST-registered organizations.")
    sup_state = validate_indian_state_code(supplier_state_code, field_name="supplier_state_code")

    if override_state_code is not None:
        pos_state = validate_indian_state_code(
            override_state_code, field_name="place_of_supply_state_code"
        )
        rule = (override_rule_code or "manual_override").strip()[:32]
    elif has_goods_line:
        candidate = shipping_state_code or billing_state_code or customer_state_code or sup_state
        pos_state = validate_indian_state_code(candidate, field_name="place_of_supply_state_code")
        if shipping_state_code:
            rule = "igst_10_a"
        elif not is_b2b and (billing_state_code or customer_state_code):
            rule = "igst_10_ca"
        else:
            rule = "igst_10_c"
    else:
        candidate = billing_state_code or customer_state_code or sup_state
        pos_state = validate_indian_state_code(candidate, field_name="place_of_supply_state_code")
        rule = "igst_12_2"

    supply_type: SupplyType = "intra_state" if pos_state == sup_state else "inter_state"
    return PlaceOfSupplyResolution(state_code=pos_state, rule_code=rule, supply_type=supply_type)


def is_sec_34_credit_note_time_limit_exceeded(
    *,
    original_invoice_date: date,
    note_date: date,
    fiscal_year_start_month: int = 4,
) -> bool:
    """Return True if a Credit Note is dated after Nov 30 following the invoice's FY end.

    Per CGST Act Section 34(2), output tax adjustment must be declared by 30 November following
    the end of the financial year in which the original supply was made.
    """
    if fiscal_year_start_month == 1:
        fy_end_year = original_invoice_date.year
    else:
        fy_end_year = (
            original_invoice_date.year + 1
            if original_invoice_date.month >= fiscal_year_start_month
            else original_invoice_date.year
        )
    deadline = date(fy_end_year, 11, 30)
    return note_date > deadline
