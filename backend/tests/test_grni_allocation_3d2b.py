"""Unit tests for approved 3D-2a GRNI/RTS prerequisite correction (Option 1, Safeguards 1-5)."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest
from app.core.exceptions import AppError, ConflictError
from app.modules.procurement.grni_allocation import (
    GrniLinePoolState,
    allocate_cumulative,
    compute_rts_line_allocation,
)


def test_fractional_cumulative_allocation_full_qty_exact_zero_residual() -> None:
    """Safeguard #5: 3.3333 + 3.3333 + 3.3334 = 10.0000 @ 10.3333 clears 103.33 exactly."""
    total_qty = Decimal("10.0000")
    total_amt = Decimal("103.33")

    a1 = allocate_cumulative(
        total_qty=total_qty,
        total_amount=total_amt,
        prior_qty=Decimal("0.0000"),
        prior_amount=Decimal("0.00"),
        delta_qty=Decimal("3.3333"),
    )
    a2 = allocate_cumulative(
        total_qty=total_qty,
        total_amount=total_amt,
        prior_qty=Decimal("3.3333"),
        prior_amount=a1,
        delta_qty=Decimal("3.3333"),
    )
    a3 = allocate_cumulative(
        total_qty=total_qty,
        total_amount=total_amt,
        prior_qty=Decimal("6.6666"),
        prior_amount=a1 + a2,
        delta_qty=Decimal("3.3334"),
    )
    assert Decimal("3.3333") + Decimal("3.3333") + Decimal("3.3334") == total_qty
    assert (a1, a2, a3) == (Decimal("34.44"), Decimal("34.45"), Decimal("34.44"))
    assert a1 + a2 + a3 == total_amt


def test_option1_auto_fallback_unseeded_then_opening_seeded_then_already_billed() -> None:
    """Unseeded qty drains first (5600), then opening_seeded (2150 at seeded cost), then billed."""
    pool = GrniLinePoolState(
        grn_line_id=uuid4(),
        kind="opening_seeded",
        original_grni_qty=Decimal("6.0000"),
        original_grni_amount=Decimal("588.00"),  # seeded_unit_cost = 98.00 (!= grn 100.00)
        seeded_unit_cost=Decimal("98.0000"),
        unseeded_qty_remaining=Decimal("4.0000"),
        unbilled_grni_qty_remaining=Decimal("3.0000"),
        unbilled_grni_amount_remaining=Decimal("294.00"),
        prior_unbilled_grni_qty_consumed=Decimal("3.0000"),
        prior_unbilled_grni_amount_consumed=Decimal("294.00"),
        prior_billed_qty=Decimal("3.0000"),
        prior_billed_grni_amount=Decimal("294.00"),
        prior_billed_returned_qty=Decimal("0.0000"),
        prior_billed_returned_grni_amount=Decimal("0.00"),
        billed_returnable_qty_remaining=Decimal("3.0000"),
        billed_returnable_amount_remaining=Decimal("294.00"),
        pending_credit_qty=Decimal("0.0000"),
        historical_verified=True,
    )
    # Return 8 units: 4 unseeded (@ 100 = 400.00 -> 5600), 3 opening_seeded (@ 98 = 294.00 -> 2150),
    # 1 already_billed (@ 98 = 98.00 -> 2150 awaiting AP Debit Note).
    alloc = compute_rts_line_allocation(
        pool=pool,
        quantity_returned=Decimal("8.0000"),
        commercial_unit_cost=Decimal("100.0000"),
        return_attribution="auto",
    )
    assert alloc.legacy_qty_reversed == Decimal("4.0000")
    assert alloc.legacy_adj_debit_amount == Decimal("400.00")
    assert alloc.grni_qty_reversed == Decimal("3.0000")
    assert alloc.billed_qty_returned == Decimal("1.0000")
    assert alloc.billed_grni_debit_amount == Decimal("98.00")
    assert alloc.grni_debit_amount == Decimal("392.00")


def test_explicit_already_billed_never_consumes_unseeded_stock() -> None:
    """Safeguard #3: Explicit already_billed return debits 2150 and tracks pending credit."""
    pool = GrniLinePoolState(
        grn_line_id=uuid4(),
        kind="opening_seeded",
        original_grni_qty=Decimal("6.0000"),
        original_grni_amount=Decimal("588.00"),
        seeded_unit_cost=Decimal("98.0000"),
        unseeded_qty_remaining=Decimal("4.0000"),
        unbilled_grni_qty_remaining=Decimal("0.0000"),
        unbilled_grni_amount_remaining=Decimal("0.00"),
        prior_unbilled_grni_qty_consumed=Decimal("6.0000"),
        prior_unbilled_grni_amount_consumed=Decimal("588.00"),
        prior_billed_qty=Decimal("6.0000"),
        prior_billed_grni_amount=Decimal("588.00"),
        prior_billed_returned_qty=Decimal("0.0000"),
        prior_billed_returned_grni_amount=Decimal("0.00"),
        billed_returnable_qty_remaining=Decimal("6.0000"),
        billed_returnable_amount_remaining=Decimal("588.00"),
        pending_credit_qty=Decimal("0.0000"),
        historical_verified=True,
    )
    alloc = compute_rts_line_allocation(
        pool=pool,
        quantity_returned=Decimal("2.0000"),
        commercial_unit_cost=Decimal("100.0000"),
        return_attribution="already_billed",
    )
    assert alloc.legacy_qty_reversed == Decimal("0.0000")
    assert alloc.legacy_adj_debit_amount == Decimal("0.00")
    assert alloc.grni_qty_reversed == Decimal("0.0000")
    assert alloc.billed_qty_returned == Decimal("2.0000")
    assert alloc.billed_grni_debit_amount == Decimal("196.00")
    assert alloc.grni_debit_amount == Decimal("196.00")


def test_explicit_attribution_errors_when_bucket_invalid_or_insufficient() -> None:
    pool = GrniLinePoolState(
        grn_line_id=uuid4(),
        kind="post_cutover",
        original_grni_qty=Decimal("5.0000"),
        original_grni_amount=Decimal("500.00"),
        seeded_unit_cost=None,
        unseeded_qty_remaining=Decimal("0.0000"),
        unbilled_grni_qty_remaining=Decimal("5.0000"),
        unbilled_grni_amount_remaining=Decimal("500.00"),
        prior_unbilled_grni_qty_consumed=Decimal("0.0000"),
        prior_unbilled_grni_amount_consumed=Decimal("0.00"),
        prior_billed_qty=Decimal("0.0000"),
        prior_billed_grni_amount=Decimal("0.00"),
        prior_billed_returned_qty=Decimal("0.0000"),
        prior_billed_returned_grni_amount=Decimal("0.00"),
        billed_returnable_qty_remaining=Decimal("0.0000"),
        billed_returnable_amount_remaining=Decimal("0.00"),
        pending_credit_qty=Decimal("0.0000"),
        historical_verified=True,
    )
    with pytest.raises(AppError) as exc1:
        compute_rts_line_allocation(
            pool=pool,
            quantity_returned=Decimal("1.0000"),
            commercial_unit_cost=Decimal("100.0000"),
            return_attribution="opening_seeded",
        )
    assert exc1.value.status_code == 422

    with pytest.raises(ConflictError):
        compute_rts_line_allocation(
            pool=pool,
            quantity_returned=Decimal("1.0000"),
            commercial_unit_cost=Decimal("100.0000"),
            return_attribution="already_billed",
        )
