"""CGST Rule 46(b) FY short-code and document serial formatting helpers (Decision #6)."""

from __future__ import annotations

import re
from datetime import date

SERIES_PREFIX_RE = re.compile(r"^[A-Z0-9]{1,4}$")
FY_SHORT_CODE_RE = re.compile(r"^[0-9]{4}$")
DOC_NUMBER_RE = re.compile(r"^[A-Z0-9/-]{1,16}$")
MAX_DOC_SEQUENCE = 999999


def compute_fy_short_code(start_date: date, end_date: date) -> str:
    """Compute the 4-digit FY short code per Decision #6.

    - Same calendar year (e.g. Jan-Dec 2026): `'2026'`
    - Cross-year (e.g. Apr 2026 - Mar 2027): `'2627'`
    """
    if end_date < start_date:
        raise ValueError("Fiscal year end_date must be >= start_date.")
    if start_date.year == end_date.year:
        return f"{start_date.year:04d}"
    return f"{start_date.year % 100:02d}{end_date.year % 100:02d}"


def validate_series_prefix(prefix: str) -> str:
    """Normalize and validate an AR document series prefix (`^[A-Z0-9]{1,4}$`)."""
    normalized = prefix.strip().upper()
    if not SERIES_PREFIX_RE.match(normalized):
        raise ValueError("series_prefix must be 1..4 uppercase alphanumeric characters.")
    return normalized


def format_ar_document_number(prefix: str, fy_short_code: str, sequence_number: int) -> str:
    """Format a Rule 46(b)-compliant <= 16-char document serial number."""
    norm_prefix = validate_series_prefix(prefix)
    if not FY_SHORT_CODE_RE.match(fy_short_code):
        raise ValueError("fy_short_code must be exactly 4 digits.")
    if sequence_number < 1 or sequence_number > MAX_DOC_SEQUENCE:
        raise ValueError(f"sequence_number must be between 1 and {MAX_DOC_SEQUENCE}.")
    doc_number = f"{norm_prefix}-{fy_short_code}-{sequence_number:06d}"
    if len(doc_number) > 16 or not DOC_NUMBER_RE.match(doc_number):
        raise ValueError(f"Generated document number '{doc_number}' violates Rule 46(b) format.")
    return doc_number
