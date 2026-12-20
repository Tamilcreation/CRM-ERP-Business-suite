"""Exact Decimal arithmetic, tax calculation, and CGST Section 170 round-off helpers (A10)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from app.modules.ar.gst import SupplyType

PriceMode = Literal["exclusive", "inclusive"]
RoundingMode = Literal["none", "rupee_nearest"]

CENT = Decimal("0.01")
UNIT = Decimal("1")
QTY_QUANT = Decimal("0.0001")
ZERO = Decimal("0.00")
ZERO_QTY = Decimal("0.0000")
HUNDRED = Decimal("100")

MAX_LINES_PER_AR_DOC = 200
MAX_QTY = Decimal("1000000.0000")
MAX_UNIT_PRICE = Decimal("9999999.9999")
MAX_LINE_AMOUNT = Decimal("9999999999999.99")
MAX_DOC_TOTAL = Decimal("999999999999999.99")
MIN_ROUND_OFF = Decimal("-0.49")
MAX_ROUND_OFF = Decimal("0.50")


def round2(value: Decimal) -> Decimal:
    """Round a Decimal to 2 decimal places using statutory ROUND_HALF_UP."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def round4(value: Decimal) -> Decimal:
    """Round a Decimal quantity or unit price to 4 decimal places using ROUND_HALF_UP."""
    return value.quantize(QTY_QUANT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True, slots=True)
class ArLineAmounts:
    """Computed exact monetary amounts for one AR invoice or credit/debit note line."""

    line_gross: Decimal
    discount_amount: Decimal
    taxable_amount: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    tax_amount: Decimal
    line_total: Decimal


@dataclass(frozen=True, slots=True)
class ArDocumentTotals:
    """Computed header totals with optional CGST Section 170 whole-rupee round-off."""

    taxable_subtotal: Decimal
    discount_total: Decimal
    cgst_total: Decimal
    sgst_total: Decimal
    igst_total: Decimal
    tax_total: Decimal
    round_off_amount: Decimal
    grand_total: Decimal


def compute_ar_line_amounts(
    *,
    quantity: Decimal,
    unit_price: Decimal,
    discount_pct: Decimal,
    price_mode: PriceMode,
    supply_type: SupplyType,
    tax_regime: str,
    rate_pct: Decimal,
    cgst_rate_pct: Decimal,
    sgst_rate_pct: Decimal,
    igst_rate_pct: Decimal,
) -> ArLineAmounts:
    """Compute exact per-line taxable value and GST component splits with zero 1-paise drift."""
    if quantity <= ZERO_QTY or quantity > MAX_QTY:
        raise ValueError(f"Line quantity must be > 0 and <= {MAX_QTY}.")
    if unit_price < ZERO or unit_price > MAX_UNIT_PRICE:
        raise ValueError(f"Line unit_price must be >= 0 and <= {MAX_UNIT_PRICE}.")
    if discount_pct < ZERO or discount_pct > HUNDRED:
        raise ValueError("Line discount_pct must be between 0 and 100.")

    line_gross = round2(quantity * unit_price)
    if line_gross > MAX_LINE_AMOUNT:
        raise ValueError(f"Line gross amount exceeds maximum allowed {MAX_LINE_AMOUNT}.")
    discount_amount = round2(line_gross * discount_pct / HUNDRED)
    net_amount = line_gross - discount_amount

    is_taxable_gst = tax_regime == "gst" and supply_type in ("intra_state", "inter_state")
    eff_rate = rate_pct if is_taxable_gst else ZERO

    if price_mode == "inclusive" and eff_rate > ZERO:
        divisor = Decimal("1") + (eff_rate / HUNDRED)
        taxable_amount = round2(net_amount / divisor)
        line_tax_total = net_amount - taxable_amount
        if supply_type == "intra_state":
            # Split exact inclusive tax so CGST + SGST == line_tax_total with zero 1-paise drift.
            cgst_amount = round2(line_tax_total / Decimal("2"))
            sgst_amount = line_tax_total - cgst_amount
            igst_amount = ZERO
        else:
            cgst_amount = ZERO
            sgst_amount = ZERO
            igst_amount = line_tax_total
        tax_amount = cgst_amount + sgst_amount + igst_amount
        line_total = taxable_amount + tax_amount
    else:
        taxable_amount = net_amount
        if is_taxable_gst and eff_rate > ZERO:
            if supply_type == "intra_state":
                cgst_amount = round2(taxable_amount * cgst_rate_pct / HUNDRED)
                sgst_amount = round2(taxable_amount * sgst_rate_pct / HUNDRED)
                igst_amount = ZERO
            else:
                cgst_amount = ZERO
                sgst_amount = ZERO
                igst_amount = round2(taxable_amount * igst_rate_pct / HUNDRED)
        else:
            cgst_amount = ZERO
            sgst_amount = ZERO
            igst_amount = ZERO
        tax_amount = cgst_amount + sgst_amount + igst_amount
        line_total = taxable_amount + tax_amount

    if line_total > MAX_LINE_AMOUNT:
        raise ValueError(f"Line total exceeds maximum allowed {MAX_LINE_AMOUNT}.")

    return ArLineAmounts(
        line_gross=line_gross,
        discount_amount=discount_amount,
        taxable_amount=taxable_amount,
        cgst_amount=cgst_amount,
        sgst_amount=sgst_amount,
        igst_amount=igst_amount,
        tax_amount=tax_amount,
        line_total=line_total,
    )


def compute_ar_document_totals(
    lines: list[ArLineAmounts],
    *,
    rounding_mode: RoundingMode = "none",
) -> ArDocumentTotals:
    """Aggregate rounded lines and apply optional CGST Section 170 round-off (-0.49..+0.50)."""
    if len(lines) > MAX_LINES_PER_AR_DOC:
        raise ValueError(f"Document cannot exceed {MAX_LINES_PER_AR_DOC} lines.")
    taxable_subtotal = sum((ln.taxable_amount for ln in lines), ZERO)
    discount_total = sum((ln.discount_amount for ln in lines), ZERO)
    cgst_total = sum((ln.cgst_amount for ln in lines), ZERO)
    sgst_total = sum((ln.sgst_amount for ln in lines), ZERO)
    igst_total = sum((ln.igst_amount for ln in lines), ZERO)
    tax_total = cgst_total + sgst_total + igst_total
    unrounded_total = taxable_subtotal + tax_total

    if rounding_mode == "rupee_nearest":
        grand_total = unrounded_total.quantize(UNIT, rounding=ROUND_HALF_UP)
        round_off_amount = round2(grand_total - unrounded_total)
        if round_off_amount < MIN_ROUND_OFF or round_off_amount > MAX_ROUND_OFF:
            raise ValueError(
                f"Computed round_off_amount {round_off_amount} outside allowed "
                f"{MIN_ROUND_OFF}..{MAX_ROUND_OFF}."
            )
    else:
        round_off_amount = ZERO
        grand_total = unrounded_total

    if grand_total > MAX_DOC_TOTAL:
        raise ValueError(f"Document total exceeds maximum allowed {MAX_DOC_TOTAL}.")

    return ArDocumentTotals(
        taxable_subtotal=round2(taxable_subtotal),
        discount_total=round2(discount_total),
        cgst_total=round2(cgst_total),
        sgst_total=round2(sgst_total),
        igst_total=round2(igst_total),
        tax_total=round2(tax_total),
        round_off_amount=round_off_amount,
        grand_total=round2(grand_total),
    )
