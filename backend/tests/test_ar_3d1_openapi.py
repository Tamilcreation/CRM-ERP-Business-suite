"""Live `app.openapi()` contract verification for Phase 3D-1 AR/GST endpoints (A9)."""

from __future__ import annotations

import json
from pathlib import Path

from app.main import create_app


def test_ar_3d1_live_openapi_contracts_and_snapshot_parity() -> None:
    app = create_app()
    live_spec = app.openapi()
    snapshot_path = Path(__file__).resolve().parents[2] / "docs" / "api" / "openapi.json"
    snapshot_spec = json.loads(snapshot_path.read_text(encoding="utf-8"))

    # A9: Compare directly against live app.openapi() output AND snapshot parity.
    assert live_spec == snapshot_spec

    expected_routes = {
        ("/api/v1/finance/tax-rates", "get"),
        ("/api/v1/finance/tax-rates", "post"),
        ("/api/v1/finance/tax-rates/{rate_id}", "patch"),
        ("/api/v1/finance/tax-rates/{rate_id}", "delete"),
        ("/api/v1/finance/invoices", "get"),
        ("/api/v1/finance/invoices", "post"),
        ("/api/v1/finance/invoices/export", "get"),
        ("/api/v1/finance/invoices/from-order/{order_id}", "post"),
        ("/api/v1/finance/invoices/{invoice_id}", "get"),
        ("/api/v1/finance/invoices/{invoice_id}", "patch"),
        ("/api/v1/finance/invoices/{invoice_id}", "delete"),
        ("/api/v1/finance/invoices/{invoice_id}/issue", "post"),
        ("/api/v1/finance/invoices/{invoice_id}/void", "post"),
        ("/api/v1/finance/notes", "get"),
        ("/api/v1/finance/notes", "post"),
        ("/api/v1/finance/notes/{note_id}", "get"),
        ("/api/v1/finance/notes/{note_id}", "patch"),
        ("/api/v1/finance/notes/{note_id}", "delete"),
        ("/api/v1/finance/notes/{note_id}/issue", "post"),
        ("/api/v1/finance/notes/{note_id}/void", "post"),
        ("/api/v1/finance/reconciliation/ar-control", "get"),
    }
    paths = live_spec["paths"]
    for path, method in expected_routes:
        assert path in paths, f"Missing path {path}"
        assert method in paths[path], f"Missing {method.upper()} {path}"

    schemas = live_spec["components"]["schemas"]
    # Verify exact decimal-safe & amendment fields in live schemas
    inv_props = schemas["ArInvoiceDetailRead"]["properties"]
    for field in (
        "invoice_number",
        "supply_type",
        "round_off_amount",
        "grand_total",
        "void_date",
        "place_of_supply_override_reason",
        "supplier_gstin_snapshot",
        "customer_gstin_snapshot",
        "lines",
    ):
        assert field in inv_props

    # No affects_billed_qty anywhere on Credit/Debit Notes (A2, A15)
    note_props = schemas["ArNoteDetailRead"]["properties"]
    assert "affects_billed_qty" not in note_props
    assert "sec_34_time_limit_exceeded" in note_props

    # Mandatory original_invoice_line_id on Note lines (A15)
    note_line_req = schemas["ArNoteLineInput"]["required"]
    assert "original_invoice_line_id" in note_line_req

    # Reconciliation contract fields (A3, A22)
    recon_props = schemas["ArControlReconciliationRead"]["properties"]
    for field in (
        "as_of_date",
        "subledger_balance",
        "gl_control_balance",
        "ar_module_posted",
        "manual_or_other",
        "variance",
        "is_reconciled",
    ):
        assert field in recon_props
