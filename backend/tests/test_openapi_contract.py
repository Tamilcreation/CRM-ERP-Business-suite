"""Deterministic OpenAPI snapshot & Procurement 3B endpoint surface contract tests."""

import json
from pathlib import Path

from app.main import create_app


def test_openapi_snapshot_is_up_to_date() -> None:
    """Fail if `docs/api/openapi.json` drifts from FastAPI's generated OpenAPI document."""
    snapshot_path = Path(__file__).resolve().parents[2] / "docs" / "api" / "openapi.json"
    assert snapshot_path.exists(), f"Missing OpenAPI snapshot at {snapshot_path}"

    expected = json.loads(snapshot_path.read_text(encoding="utf-8"))
    actual = create_app().openapi()
    assert actual == expected, (
        "OpenAPI specification drifted from docs/api/openapi.json. "
        "Regenerate docs/api/openapi.json from create_app().openapi()."
    )


def test_procurement_3b_endpoints_and_org_settings_present_in_openapi() -> None:
    """Assert every documented 3B endpoint and org setting field exists in OpenAPI."""
    doc = create_app().openapi()
    paths = doc["paths"]

    expected_endpoints: list[tuple[str, str]] = [
        ("/api/v1/procurement/suppliers", "get"),
        ("/api/v1/procurement/suppliers", "post"),
        ("/api/v1/procurement/suppliers/export", "get"),
        ("/api/v1/procurement/suppliers/{supplier_id}", "get"),
        ("/api/v1/procurement/suppliers/{supplier_id}", "patch"),
        ("/api/v1/procurement/suppliers/{supplier_id}", "delete"),
        ("/api/v1/procurement/requisitions", "get"),
        ("/api/v1/procurement/requisitions", "post"),
        ("/api/v1/procurement/requisitions/{pr_id}", "get"),
        ("/api/v1/procurement/requisitions/{pr_id}", "patch"),
        ("/api/v1/procurement/requisitions/{pr_id}", "delete"),
        ("/api/v1/procurement/requisitions/{pr_id}/submit", "post"),
        ("/api/v1/procurement/requisitions/{pr_id}/approve", "post"),
        ("/api/v1/procurement/requisitions/{pr_id}/reject", "post"),
        ("/api/v1/procurement/requisitions/{pr_id}/convert-to-po", "post"),
        ("/api/v1/procurement/orders", "get"),
        ("/api/v1/procurement/orders", "post"),
        ("/api/v1/procurement/orders/export", "get"),
        ("/api/v1/procurement/orders/{po_id}", "get"),
        ("/api/v1/procurement/orders/{po_id}", "patch"),
        ("/api/v1/procurement/orders/{po_id}", "delete"),
        ("/api/v1/procurement/orders/{po_id}/approve", "post"),
        ("/api/v1/procurement/orders/{po_id}/send", "post"),
        ("/api/v1/procurement/orders/{po_id}/cancel", "post"),
        ("/api/v1/procurement/orders/{po_id}/close", "post"),
        ("/api/v1/procurement/receipts", "get"),
        ("/api/v1/procurement/receipts", "post"),
        ("/api/v1/procurement/receipts/export", "get"),
        ("/api/v1/procurement/receipts/{grn_id}", "get"),
        ("/api/v1/procurement/receipts/{grn_id}", "patch"),
        ("/api/v1/procurement/receipts/{grn_id}", "delete"),
        ("/api/v1/procurement/receipts/{grn_id}/post", "post"),
        ("/api/v1/procurement/receipts/{grn_id}/reverse", "post"),
    ]
    for path, method in expected_endpoints:
        assert path in paths, f"Missing OpenAPI path: {path}"
        assert method in paths[path], f"Missing HTTP method {method.upper()} on {path}"

    schemas = doc["components"]["schemas"]
    org_read_props = schemas["OrganizationSettingRead"]["properties"]
    assert "allow_self_approval_procurement" in org_read_props
    assert "default_over_receipt_tolerance_pct" in org_read_props

    po_line_props = schemas["PurchaseOrderLineRead"]["properties"]
    assert "over_receipt_tolerance_pct" in po_line_props
    rev_line_props = schemas["GoodsReceiptReversalLineRead"]["properties"]
    assert "commercial_unit_cost" in rev_line_props
    assert "valuation_unit_cost" in rev_line_props
    assert "valuation_currency" in rev_line_props
