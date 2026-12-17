"""Contract, AST column-length, OpenAPI schema, and real-HTTP payload tests for Procurement 3B."""

import ast
import inspect
import re
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from app.core.idempotency import IdempotencyKey
from app.main import create_app
from app.modules.audit.models import AuditLog
from app.modules.authentication.rate_limit import reset_local_rate_limits
from app.modules.inventory.models import (
    InvStockBalance,
    InvStockLedger,
    StockMovementType,
    StockReferenceType,
    WacStatus,
)
from app.modules.procurement.models import (
    GoodsReceiptStatus,
    ProcGoodsReceipt,
    ProcGoodsReceiptLine,
    ProcGoodsReceiptReversal,
    ProcNumberSequence,
    ProcPurchaseOrder,
    ProcPurchaseOrderLine,
    ProcRequisition,
    ProcRequisitionLine,
    ProcSupplier,
    PurchaseOrderStatus,
    RequisitionStatus,
)
from app.modules.procurement.numbering import _DOC_PREFIXES
from app.modules.procurement.router import router as procurement_router
from app.modules.procurement.schemas import (
    GoodsReceiptCreate,
    GoodsReceiptReverseRequest,
    GoodsReceiptUpdate,
    PurchaseOrderCreate,
    PurchaseOrderReasonActionRequest,
    PurchaseOrderUpdate,
    PurchaseRequisitionConvertRequest,
    PurchaseRequisitionCreate,
    PurchaseRequisitionLineInput,
    PurchaseRequisitionRejectRequest,
    PurchaseRequisitionUpdate,
    SupplierCreate,
    SupplierUpdate,
)
from app.modules.rbac.catalog import ALL_PERMISSIONS
from app.modules.sales.models import SalesProduct
from fastapi.routing import APIRoute
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from test_crm_2a import _csrf, _register_and_login
from test_crm_2a import crm_client as crm_client
from test_sales_2e_catalog import _invite_and_join_role


def _resolve_openapi_schema(schema: dict[str, Any], components: dict[str, Any]) -> dict[str, Any]:
    if "$ref" in schema:
        ref_name = schema["$ref"].split("/")[-1]
        return components[ref_name]
    return schema


def _assert_matches_openapi_schema(
    value: Any,
    schema: dict[str, Any],
    components: dict[str, Any],
    *,
    path: str = "$",
) -> None:
    """Recursively validate a real JSON API response against an OpenAPI 3.x schema."""
    resolved = _resolve_openapi_schema(schema, components)

    for combinator in ("anyOf", "oneOf"):
        if combinator in resolved:
            errors: list[str] = []
            for option in resolved[combinator]:
                try:
                    _assert_matches_openapi_schema(value, option, components, path=path)
                    return
                except AssertionError as exc:
                    errors.append(str(exc))
            raise AssertionError(
                f"{path}: value {value!r} matched none of {combinator} options: {errors}"
            )

    schema_type = resolved.get("type")
    if schema_type == "null":
        assert value is None, f"{path}: expected null, got {value!r}"
        return
    if schema_type == "boolean":
        assert isinstance(value, bool), f"{path}: expected boolean, got {type(value).__name__}"
        return
    if schema_type == "integer":
        assert isinstance(value, int) and not isinstance(value, bool), (
            f"{path}: expected integer, got {value!r}"
        )
        return
    if schema_type == "number":
        assert isinstance(value, (int, float)) and not isinstance(value, bool), (
            f"{path}: expected number, got {value!r}"
        )
        return
    if schema_type == "string":
        assert isinstance(value, str), f"{path}: expected string, got {value!r}"
        return
    if schema_type == "array":
        assert isinstance(value, list), f"{path}: expected list, got {type(value).__name__}"
        item_schema = resolved.get("items", {})
        for idx, elem in enumerate(value):
            _assert_matches_openapi_schema(elem, item_schema, components, path=f"{path}[{idx}]")
        return
    if schema_type == "object" or "properties" in resolved:
        assert isinstance(value, dict), f"{path}: expected object, got {type(value).__name__}"
        props = resolved.get("properties", {})
        for req_key in resolved.get("required", []):
            assert req_key in value, f"{path}: missing required key {req_key!r}"
        if resolved.get("additionalProperties") is False and props:
            extra_keys = set(value.keys()) - set(props.keys())
            assert not extra_keys, f"{path}: unexpected keys {sorted(extra_keys)}"
        for key, prop_schema in props.items():
            if key in value:
                _assert_matches_openapi_schema(
                    value[key], prop_schema, components, path=f"{path}.{key}"
                )
        return


def test_every_procurement_route_required_permission_exists_in_catalog() -> None:
    """Assert every Procurement 3B route & service permission string is registered."""
    catalog_codes = {spec.code for spec in ALL_PERMISSIONS}

    def _extract_dep_permissions(dep: object) -> set[str]:
        found: set[str] = set()
        call = getattr(dep, "call", None)
        if call is not None:
            cv = inspect.getclosurevars(call)
            for vals in (cv.nonlocals, cv.globals):
                for key, val in vals.items():
                    if key == "permission_code" and isinstance(val, str):
                        found.add(val)
                    elif key == "permission_codes" and isinstance(
                        val, (tuple, list, set, frozenset)
                    ):
                        found.update(str(item) for item in val)
        for sub in getattr(dep, "dependencies", []):
            found.update(_extract_dep_permissions(sub))
        return found

    proc_routes = [r for r in procurement_router.routes if isinstance(r, APIRoute)]
    assert len(proc_routes) == 33

    for route in proc_routes:
        perms: set[str] = set()
        for dep in route.dependant.dependencies:
            perms.update(_extract_dep_permissions(dep))
        assert perms, f"Route {route.methods} {route.path} missing permission check"
        assert perms.issubset(catalog_codes), (
            f"Route {route.path} references unknown permissions: {perms - catalog_codes}"
        )

    proc_dir = Path(__file__).resolve().parents[1] / "app" / "modules" / "procurement"
    for py_file in proc_dir.glob("*.py"):
        text_src = py_file.read_text(encoding="utf-8")
        for code in re.findall(r'"(procurement:[a-z_]+:[a-z_]+)"', text_src):
            assert code in catalog_codes, f"{py_file.name} references unknown permission {code}"


def test_procurement_3b_generated_strings_fit_column_lengths() -> None:
    """Fail if any generated 3B string or Pydantic max_length exceeds its DB limit."""
    sample_uuid = str(uuid4())

    def _eval_string_expr(node: ast.AST) -> str:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.JoinedStr):
            parts: list[str] = []
            for part in node.values:
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    parts.append(part.value)
                elif isinstance(part, ast.FormattedValue):
                    parts.append(sample_uuid)
                else:
                    raise AssertionError(f"Unsupported f-string node: {ast.dump(part)}")
            return "".join(parts)
        raise AssertionError(f"Non-literal string expression in procurement code: {ast.dump(node)}")

    def _max_len_from_field(model_cls: type, field_name: str) -> int:
        field = model_cls.model_fields[field_name]
        for meta in field.metadata:
            max_len = getattr(meta, "max_length", None)
            if isinstance(max_len, int):
                return max_len
        raise AssertionError(f"Missing max_length on {model_cls.__name__}.{field_name}")

    scope_limit = IdempotencyKey.__table__.c.scope.type.length
    action_limit = AuditLog.__table__.c.action.type.length
    res_type_limit = AuditLog.__table__.c.resource_type.type.length
    assert scope_limit == 64
    assert action_limit == 100
    assert res_type_limit == 64

    proc_dir = Path(__file__).resolve().parents[1] / "app" / "modules" / "procurement"
    seen_scopes: list[str] = []
    seen_actions: list[str] = []
    for py_file in proc_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=py_file.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id == "begin_idempotency":
                    for kw in node.keywords:
                        if kw.arg == "scope":
                            val = _eval_string_expr(kw.value)
                            seen_scopes.append(val)
                            assert len(val) <= scope_limit, (
                                f"{py_file.name}: scope {val!r} ({len(val)}) > {scope_limit}"
                            )
                elif node.func.id == "record_audit_event":
                    for kw in node.keywords:
                        if kw.arg == "action":
                            val = _eval_string_expr(kw.value)
                            seen_actions.append(val)
                            assert len(val) <= action_limit, (
                                f"{py_file.name}: action {val!r} ({len(val)}) > {action_limit}"
                            )
                        elif kw.arg == "resource_type":
                            val = _eval_string_expr(kw.value)
                            assert len(val) <= res_type_limit, (
                                f"{py_file.name}: resource_type {val!r} > {res_type_limit}"
                            )

    assert len(seen_scopes) >= 14
    assert len(seen_actions) >= 15

    # Sequences & rendered doc numbers (PR-, PO-, GRN-, RTS- up to 9-digit rollover)
    doc_type_limit = ProcNumberSequence.__table__.c.doc_type.type.length
    prefix_limit = ProcNumberSequence.__table__.c.prefix.type.length
    for doc_type, prefix in _DOC_PREFIXES.items():
        assert len(doc_type.value) <= doc_type_limit
        assert len(prefix) <= prefix_limit
        for seq_no in (1, 999999, 999999999):
            rendered = f"{prefix}-9999-{seq_no:06d}"
            assert len(rendered) <= ProcRequisition.__table__.c.pr_number.type.length
            assert len(rendered) <= ProcPurchaseOrder.__table__.c.po_number.type.length
            assert len(rendered) <= ProcGoodsReceipt.__table__.c.grn_number.type.length
            assert len(rendered) <= ProcGoodsReceiptReversal.__table__.c.reversal_number.type.length
            assert len(rendered) <= InvStockLedger.__table__.c.reference_number.type.length

    # Enums vs DB columns
    for member in StockMovementType:
        assert len(member.value) <= InvStockLedger.__table__.c.movement_type.type.length
    for member in StockReferenceType:
        assert len(member.value) <= InvStockLedger.__table__.c.reference_type.type.length
    for member in WacStatus:
        assert len(member.value) <= InvStockBalance.__table__.c.wac_status.type.length
    for member in RequisitionStatus:
        assert len(member.value) <= ProcRequisition.__table__.c.status.type.length
    for member in PurchaseOrderStatus:
        assert len(member.value) <= ProcPurchaseOrder.__table__.c.status.type.length
    for member in GoodsReceiptStatus:
        assert len(member.value) <= ProcGoodsReceipt.__table__.c.status.type.length

    # Supplier schema max_length vs DB columns
    for field_name in (
        "code",
        "name",
        "legal_name",
        "email",
        "phone",
        "website",
        "contact_name",
        "contact_email",
        "contact_phone",
        "payment_terms_label",
        "currency",
        "tax_id",
        "tax_registration_type",
        "country_code",
        "state_code",
    ):
        col_len = getattr(ProcSupplier.__table__.c, field_name).type.length
        assert _max_len_from_field(SupplierCreate, field_name) <= col_len
        assert _max_len_from_field(SupplierUpdate, field_name) <= col_len
    assert _max_len_from_field(SupplierCreate, "notes") <= 10000
    assert _max_len_from_field(SupplierUpdate, "notes") <= 10000

    # PR, PO, GRN, and Reversal schema limits
    assert (
        _max_len_from_field(PurchaseRequisitionLineInput, "notes")
        <= ProcRequisitionLine.__table__.c.notes.type.length
    )
    assert _max_len_from_field(PurchaseRequisitionCreate, "justification") <= 10000
    assert _max_len_from_field(PurchaseRequisitionUpdate, "justification") <= 10000
    assert (
        _max_len_from_field(PurchaseRequisitionRejectRequest, "rejection_reason")
        <= ProcRequisition.__table__.c.rejection_reason.type.length
    )
    assert _max_len_from_field(PurchaseRequisitionConvertRequest, "notes") <= 10000
    assert _max_len_from_field(PurchaseOrderCreate, "notes") <= 10000
    assert _max_len_from_field(PurchaseOrderUpdate, "notes") <= 10000
    assert (
        _max_len_from_field(PurchaseOrderReasonActionRequest, "reason")
        <= ProcPurchaseOrder.__table__.c.closed_reason.type.length
    )
    assert (
        _max_len_from_field(PurchaseOrderReasonActionRequest, "reason")
        <= ProcPurchaseOrder.__table__.c.cancellation_reason.type.length
    )
    assert (
        _max_len_from_field(GoodsReceiptCreate, "supplier_delivery_ref")
        <= ProcGoodsReceipt.__table__.c.supplier_delivery_ref.type.length
    )
    assert (
        _max_len_from_field(GoodsReceiptUpdate, "supplier_delivery_ref")
        <= ProcGoodsReceipt.__table__.c.supplier_delivery_ref.type.length
    )
    assert _max_len_from_field(GoodsReceiptCreate, "notes") <= 10000
    assert _max_len_from_field(GoodsReceiptUpdate, "notes") <= 10000
    assert (
        _max_len_from_field(GoodsReceiptReverseRequest, "reason")
        <= ProcGoodsReceiptReversal.__table__.c.reason.type.length
    )
    assert (
        _max_len_from_field(GoodsReceiptReverseRequest, "reason")
        <= InvStockLedger.__table__.c.reason.type.length
    )

    # Snapshot widths >= SalesProduct widths
    assert (
        ProcRequisitionLine.__table__.c.sku_snapshot.type.length
        == SalesProduct.__table__.c.sku.type.length
    )
    assert (
        ProcPurchaseOrderLine.__table__.c.sku_snapshot.type.length
        == SalesProduct.__table__.c.sku.type.length
    )
    assert (
        ProcGoodsReceiptLine.__table__.c.sku_snapshot.type.length
        == SalesProduct.__table__.c.sku.type.length
    )


@pytest.mark.asyncio
async def test_procurement_3b_http_real_payloads_and_openapi_validation(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
    crm_offline_redis: None,
) -> None:
    """Exercise live Procurement 3B FastAPI endpoints and validate real JSON vs OpenAPI."""
    reset_local_rate_limits()
    admin_client, factory = crm_client
    openapi_doc = create_app().openapi()
    components = openapi_doc["components"]["schemas"]

    await _register_and_login(
        admin_client,
        email=f"proc-contract-adm-{uuid4().hex[:6]}@example.com",
        full_name="Contract Admin",
    )
    org_resp = await admin_client.post(
        "/api/v1/organizations",
        json={"name": "Contract Proc Org", "slug": f"cproc-{uuid4().hex[:6]}"},
        headers=_csrf(admin_client),
    )
    assert org_resp.status_code == 201, org_resp.text
    org_id = org_resp.json()["id"]

    # Invite a Sales Manager so SoD two-person workflow runs end-to-end over HTTP
    async with AsyncClient(
        transport=admin_client._transport, base_url="http://testserver"
    ) as mgr_client:
        await _invite_and_join_role(
            admin_client,
            mgr_client,
            factory,
            org_id=org_id,
            email=f"proc-contract-mgr-{uuid4().hex[:6]}@example.com",
            full_name="Contract Manager",
            role_slug="sales_manager",
        )

        # 1. Organization settings procurement policy fields
        org_settings_resp = await admin_client.patch(
            "/api/v1/organizations/current/settings",
            json={
                "allow_self_approval_procurement": False,
                "default_over_receipt_tolerance_pct": "5.00",
            },
            headers=_csrf(admin_client),
        )
        assert org_settings_resp.status_code == 200, org_settings_resp.text
        _assert_matches_openapi_schema(
            org_settings_resp.json(),
            components["OrganizationSettingRead"],
            components,
            path="OrganizationSettingRead",
        )

        # Fetch MAIN warehouse & create catalog products
        wh_list_resp = await admin_client.get("/api/v1/inventory/warehouses")
        assert wh_list_resp.status_code == 200
        wh_id = wh_list_resp.json()["items"][0]["id"]

        prod_good_resp = await admin_client.post(
            "/api/v1/sales/products",
            json={
                "sku": "CT-GOOD-1",
                "name": "Contract Gadget",
                "product_type": "good",
                "unit_of_measure": "pcs",
                "currency": "USD",
                "default_unit_price": "25.00",
            },
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert prod_good_resp.status_code == 201
        prod_good_id = prod_good_resp.json()["id"]

        prod_svc_resp = await admin_client.post(
            "/api/v1/sales/products",
            json={
                "sku": "CT-SVC-1",
                "name": "Onboarding",
                "product_type": "service",
                "unit_of_measure": "hrs",
                "currency": "USD",
                "default_unit_price": "100.00",
            },
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert prod_svc_resp.status_code == 201
        prod_svc_id = prod_svc_resp.json()["id"]

        # 2. Supplier endpoints: 400 without Idempotency-Key, 422 extra="forbid", 201 real payload
        bad_sup = await admin_client.post(
            "/api/v1/procurement/suppliers",
            json={"code": "SUP-HTTP", "name": "Missing Key"},
            headers=_csrf(admin_client),
        )
        assert bad_sup.status_code == 400

        extra_field_sup = await admin_client.post(
            "/api/v1/procurement/suppliers",
            json={"code": "SUP-HTTP", "name": "Extra", "unexpected": 1},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert extra_field_sup.status_code == 422

        sup_resp = await admin_client.post(
            "/api/v1/procurement/suppliers",
            json={
                "code": "SUP-HTTP",
                "name": "HTTP Supply Co",
                "legal_name": "HTTP Supply LLC",
                "address": {"line1": "100 Main St", "city": "Austin", "country": "US"},
                "payment_terms_days": 30,
                "currency": "USD",
            },
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert sup_resp.status_code == 201, sup_resp.text
        sup_json = sup_resp.json()
        _assert_matches_openapi_schema(
            sup_json, components["SupplierRead"], components, path="SupplierRead"
        )
        sup_id = sup_json["id"]

        sup_list_resp = await admin_client.get("/api/v1/procurement/suppliers")
        assert sup_list_resp.status_code == 200
        _assert_matches_openapi_schema(
            sup_list_resp.json(),
            components["PaginatedResponse_SupplierRead_"],
            components,
            path="PaginatedResponse_SupplierRead_",
        )

        # 3. PR endpoints + SoD check + convert-to-po
        pr_resp = await mgr_client.post(
            "/api/v1/procurement/requisitions",
            json={
                "warehouse_id": wh_id,
                "justification": "Contract HTTP test",
                "lines": [
                    {
                        "product_id": prod_good_id,
                        "suggested_supplier_id": sup_id,
                        "quantity": "10.0000",
                        "estimated_unit_cost": "12.5000",
                    }
                ],
            },
            headers={**_csrf(mgr_client), "Idempotency-Key": str(uuid4())},
        )
        assert pr_resp.status_code == 201, pr_resp.text
        _assert_matches_openapi_schema(
            pr_resp.json(),
            components["PurchaseRequisitionDetailRead"],
            components,
            path="PurchaseRequisitionDetailRead",
        )
        pr_id = pr_resp.json()["id"]

        pr_submit = await mgr_client.post(
            f"/api/v1/procurement/requisitions/{pr_id}/submit",
            json={"expected_version": 1},
            headers={**_csrf(mgr_client), "Idempotency-Key": str(uuid4())},
        )
        assert pr_submit.status_code == 200

        # SoD: requester mgr_client cannot approve own PR (403)
        pr_sod = await mgr_client.post(
            f"/api/v1/procurement/requisitions/{pr_id}/approve",
            json={"expected_version": 2},
            headers={**_csrf(mgr_client), "Idempotency-Key": str(uuid4())},
        )
        assert pr_sod.status_code == 403
        assert pr_sod.json()["error"]["code"] == "segregation_of_duties_violation"

        pr_approve = await admin_client.post(
            f"/api/v1/procurement/requisitions/{pr_id}/approve",
            json={"expected_version": 2},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert pr_approve.status_code == 200
        _assert_matches_openapi_schema(
            pr_approve.json(),
            components["PurchaseRequisitionDetailRead"],
            components,
            path="PurchaseRequisitionDetailRead.approved",
        )

        pr_list_resp = await admin_client.get("/api/v1/procurement/requisitions")
        assert pr_list_resp.status_code == 200
        _assert_matches_openapi_schema(
            pr_list_resp.json(),
            components["PaginatedResponse_PurchaseRequisitionRead_"],
            components,
            path="PaginatedResponse_PurchaseRequisitionRead_",
        )

        # Convert PR -> PO
        conv_resp = await admin_client.post(
            f"/api/v1/procurement/requisitions/{pr_id}/convert-to-po",
            json={"expected_version": 3, "supplier_id": sup_id, "warehouse_id": wh_id},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert conv_resp.status_code == 201, conv_resp.text
        _assert_matches_openapi_schema(
            conv_resp.json(),
            components["PurchaseOrderDetailRead"],
            components,
            path="PurchaseOrderDetailRead.converted",
        )

        # 4. Create independent PO with good + service lines, approve (by mgr), send, export
        po_resp = await admin_client.post(
            "/api/v1/procurement/orders",
            json={
                "supplier_id": sup_id,
                "warehouse_id": wh_id,
                "lines": [
                    {
                        "product_id": prod_good_id,
                        "quantity": "8.0000",
                        "unit_cost": "15.0000",
                        "discount_pct": "10.00",
                    },
                    {
                        "product_id": prod_svc_id,
                        "quantity": "1.0000",
                        "unit_cost": "50.0000",
                    },
                ],
            },
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert po_resp.status_code == 201, po_resp.text
        po_json = po_resp.json()
        po_id = po_json["id"]
        good_po_line_id = po_json["lines"][0]["id"]
        svc_po_line_id = po_json["lines"][1]["id"]

        po_approve = await mgr_client.post(
            f"/api/v1/procurement/orders/{po_id}/approve",
            json={"expected_version": 1},
            headers={**_csrf(mgr_client), "Idempotency-Key": str(uuid4())},
        )
        assert po_approve.status_code == 200
        po_send = await admin_client.post(
            f"/api/v1/procurement/orders/{po_id}/send",
            json={"expected_version": 2},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert po_send.status_code == 200
        _assert_matches_openapi_schema(
            po_send.json(),
            components["PurchaseOrderDetailRead"],
            components,
            path="PurchaseOrderDetailRead.sent",
        )

        po_list_resp = await admin_client.get("/api/v1/procurement/orders")
        assert po_list_resp.status_code == 200
        _assert_matches_openapi_schema(
            po_list_resp.json(),
            components["PaginatedResponse_PurchaseOrderRead_"],
            components,
            path="PaginatedResponse_PurchaseOrderRead_",
        )

        # 5. GRN create (422 on service line, 201 on good line), post, reverse
        svc_grn = await mgr_client.post(
            "/api/v1/procurement/receipts",
            json={
                "purchase_order_id": po_id,
                "received_date": "2026-12-15",
                "lines": [{"po_line_id": svc_po_line_id, "quantity_received": "1.0000"}],
            },
            headers={**_csrf(mgr_client), "Idempotency-Key": str(uuid4())},
        )
        assert svc_grn.status_code == 422

        grn_resp = await mgr_client.post(
            "/api/v1/procurement/receipts",
            json={
                "purchase_order_id": po_id,
                "received_date": "2026-12-15",
                "supplier_delivery_ref": "DN-HTTP-1",
                "lines": [{"po_line_id": good_po_line_id, "quantity_received": "8.0000"}],
            },
            headers={**_csrf(mgr_client), "Idempotency-Key": str(uuid4())},
        )
        assert grn_resp.status_code == 201, grn_resp.text
        grn_id = grn_resp.json()["id"]

        grn_post = await mgr_client.post(
            f"/api/v1/procurement/receipts/{grn_id}/post",
            json={"expected_version": 1},
            headers={**_csrf(mgr_client), "Idempotency-Key": str(uuid4())},
        )
        assert grn_post.status_code == 200, grn_post.text
        grn_line_id = grn_post.json()["lines"][0]["id"]

        grn_rev = await mgr_client.post(
            f"/api/v1/procurement/receipts/{grn_id}/reverse",
            json={
                "expected_version": 2,
                "reason": "Contract partial RTS",
                "lines": [{"grn_line_id": grn_line_id, "quantity_returned": "2.0000"}],
            },
            headers={**_csrf(mgr_client), "Idempotency-Key": str(uuid4())},
        )
        assert grn_rev.status_code == 200, grn_rev.text
        rev_json = grn_rev.json()
        _assert_matches_openapi_schema(
            rev_json,
            components["GoodsReceiptDetailRead"],
            components,
            path="GoodsReceiptDetailRead.reversed",
        )
        assert Decimal(rev_json["reversals"][0]["lines"][0]["commercial_unit_cost"]) == Decimal(
            "13.5000"
        )
        assert Decimal(rev_json["reversals"][0]["lines"][0]["valuation_unit_cost"]) == Decimal(
            "13.5000"
        )

        grn_list_resp = await mgr_client.get("/api/v1/procurement/receipts")
        assert grn_list_resp.status_code == 200
        _assert_matches_openapi_schema(
            grn_list_resp.json(),
            components["PaginatedResponse_GoodsReceiptRead_"],
            components,
            path="PaginatedResponse_GoodsReceiptRead_",
        )

        # CSV export endpoints + Redis/local rate limit (429 on 11th request)
        for _ in range(10):
            exp_resp = await admin_client.get("/api/v1/procurement/suppliers/export")
            assert exp_resp.status_code == 200
            assert "SUP-HTTP" in exp_resp.text
        throttled = await admin_client.get("/api/v1/procurement/suppliers/export")
        assert throttled.status_code == 429

        po_exp = await admin_client.get("/api/v1/procurement/orders/export")
        assert po_exp.status_code == 200
        grn_exp = await mgr_client.get("/api/v1/procurement/receipts/export")
        assert grn_exp.status_code == 200


@pytest.mark.asyncio
async def test_procurement_3b_idempotent_replays_422_single_admin_sod_and_role_visibility(
    crm_client: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
    crm_offline_redis: None,
) -> None:
    """Verify approve/send/post/reverse replays + 422 mismatch, single-admin SoD, & role matrix."""
    reset_local_rate_limits()
    admin_client, factory = crm_client

    await _register_and_login(
        admin_client,
        email=f"proc-hard-adm-{uuid4().hex[:6]}@example.com",
        full_name="Hardening Admin",
    )
    org_resp = await admin_client.post(
        "/api/v1/organizations",
        json={"name": "Hardening Org", "slug": f"hard-{uuid4().hex[:6]}"},
        headers=_csrf(admin_client),
    )
    assert org_resp.status_code == 201
    org_id = org_resp.json()["id"]

    # Default organization setting enforces strict SoD
    init_settings = await admin_client.get("/api/v1/organizations/current/settings")
    assert init_settings.status_code == 200
    assert init_settings.json()["allow_self_approval_procurement"] is False

    wh_id = (await admin_client.get("/api/v1/inventory/warehouses")).json()["items"][0]["id"]
    prod_id = (
        await admin_client.post(
            "/api/v1/sales/products",
            json={
                "sku": "HARD-GOOD-1",
                "name": "Hardening Item",
                "product_type": "good",
                "default_unit_price": "20.00",
                "currency": "USD",
            },
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
    ).json()["id"]
    sup_id = (
        await admin_client.post(
            "/api/v1/procurement/suppliers",
            json={
                "code": "SUP-SEC",
                "name": "Confidential Supplier",
                "tax_id": "TAX-9988",
                "email": "private@supplier.example",
            },
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
    ).json()["id"]

    async with (
        AsyncClient(transport=admin_client._transport, base_url="http://testserver") as mgr_client,
        AsyncClient(transport=admin_client._transport, base_url="http://testserver") as rep_client,
        AsyncClient(transport=admin_client._transport, base_url="http://testserver") as ro_client,
        AsyncClient(transport=admin_client._transport, base_url="http://testserver") as mem_client,
    ):
        await _invite_and_join_role(
            admin_client,
            mgr_client,
            factory,
            org_id=org_id,
            email=f"hard-mgr-{uuid4().hex[:6]}@example.com",
            full_name="Hardening Mgr",
            role_slug="sales_manager",
        )
        await _invite_and_join_role(
            admin_client,
            rep_client,
            factory,
            org_id=org_id,
            email=f"hard-rep-{uuid4().hex[:6]}@example.com",
            full_name="Hardening Rep",
            role_slug="sales_rep",
        )
        await _invite_and_join_role(
            admin_client,
            ro_client,
            factory,
            org_id=org_id,
            email=f"hard-ro-{uuid4().hex[:6]}@example.com",
            full_name="Hardening RO",
            role_slug="read_only",
        )
        await _invite_and_join_role(
            admin_client,
            mem_client,
            factory,
            org_id=org_id,
            email=f"hard-mem-{uuid4().hex[:6]}@example.com",
            full_name="Hardening Member",
            role_slug="member",
        )

        # Single-admin SoD: self-approval blocked until admin explicitly enables setting
        po_resp = await admin_client.post(
            "/api/v1/procurement/orders",
            json={
                "supplier_id": sup_id,
                "warehouse_id": wh_id,
                "lines": [{"product_id": prod_id, "quantity": "5.0000", "unit_cost": "10.0000"}],
            },
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert po_resp.status_code == 201
        po_id = po_resp.json()["id"]
        po_line_id = po_resp.json()["lines"][0]["id"]

        blocked_self = await admin_client.post(
            f"/api/v1/procurement/orders/{po_id}/approve",
            json={"expected_version": 1},
            headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
        )
        assert blocked_self.status_code == 403
        assert blocked_self.json()["error"]["code"] == "segregation_of_duties_violation"

        # Sales Manager lacks organizations:settings:update -> 403
        mgr_toggle = await mgr_client.patch(
            "/api/v1/organizations/current/settings",
            json={"allow_self_approval_procurement": True},
            headers=_csrf(mgr_client),
        )
        assert mgr_toggle.status_code == 403

        # Admin enables allow_self_approval_procurement -> audited & permits self-approval
        adm_toggle = await admin_client.patch(
            "/api/v1/organizations/current/settings",
            json={"allow_self_approval_procurement": True},
            headers=_csrf(admin_client),
        )
        assert adm_toggle.status_code == 200
        assert adm_toggle.json()["allow_self_approval_procurement"] is True

        async with factory() as db:
            settings_audits = list(
                (
                    await db.execute(
                        select(AuditLog).where(
                            AuditLog.action == "organization.settings.updated",
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(settings_audits) >= 1

        # Idempotent replay (same key -> stored 200; same key + different payload -> 422)
        approve_key = str(uuid4())
        appr_ok = await admin_client.post(
            f"/api/v1/procurement/orders/{po_id}/approve",
            json={"expected_version": 1},
            headers={**_csrf(admin_client), "Idempotency-Key": approve_key},
        )
        assert appr_ok.status_code == 200
        appr_replay = await admin_client.post(
            f"/api/v1/procurement/orders/{po_id}/approve",
            json={"expected_version": 1},
            headers={**_csrf(admin_client), "Idempotency-Key": approve_key},
        )
        assert appr_replay.status_code == 200
        assert appr_replay.json()["version"] == appr_ok.json()["version"]
        appr_mismatch = await admin_client.post(
            f"/api/v1/procurement/orders/{po_id}/approve",
            json={"expected_version": 99},
            headers={**_csrf(admin_client), "Idempotency-Key": approve_key},
        )
        assert appr_mismatch.status_code == 422
        assert appr_mismatch.json()["error"]["code"] == "idempotency_payload_mismatch"

        send_key = str(uuid4())
        send_ok = await admin_client.post(
            f"/api/v1/procurement/orders/{po_id}/send",
            json={"expected_version": 2},
            headers={**_csrf(admin_client), "Idempotency-Key": send_key},
        )
        assert send_ok.status_code == 200
        assert (
            await admin_client.post(
                f"/api/v1/procurement/orders/{po_id}/send",
                json={"expected_version": 2},
                headers={**_csrf(admin_client), "Idempotency-Key": send_key},
            )
        ).status_code == 200
        send_mismatch = await admin_client.post(
            f"/api/v1/procurement/orders/{po_id}/send",
            json={"expected_version": 77},
            headers={**_csrf(admin_client), "Idempotency-Key": send_key},
        )
        assert send_mismatch.status_code == 422

        grn_id = (
            await admin_client.post(
                "/api/v1/procurement/receipts",
                json={
                    "purchase_order_id": po_id,
                    "received_date": "2026-12-15",
                    "lines": [{"po_line_id": po_line_id, "quantity_received": "5.0000"}],
                },
                headers={**_csrf(admin_client), "Idempotency-Key": str(uuid4())},
            )
        ).json()["id"]
        grn_line_id = (await admin_client.get(f"/api/v1/procurement/receipts/{grn_id}")).json()[
            "lines"
        ][0]["id"]

        post_key = str(uuid4())
        post_ok = await admin_client.post(
            f"/api/v1/procurement/receipts/{grn_id}/post",
            json={"expected_version": 1},
            headers={**_csrf(admin_client), "Idempotency-Key": post_key},
        )
        assert post_ok.status_code == 200
        assert (
            await admin_client.post(
                f"/api/v1/procurement/receipts/{grn_id}/post",
                json={"expected_version": 1},
                headers={**_csrf(admin_client), "Idempotency-Key": post_key},
            )
        ).status_code == 200
        assert (
            await admin_client.post(
                f"/api/v1/procurement/receipts/{grn_id}/post",
                json={"expected_version": 55},
                headers={**_csrf(admin_client), "Idempotency-Key": post_key},
            )
        ).status_code == 422

        rev_key = str(uuid4())
        rev_ok = await admin_client.post(
            f"/api/v1/procurement/receipts/{grn_id}/reverse",
            json={
                "expected_version": 2,
                "reason": "Damaged unit",
                "lines": [{"grn_line_id": grn_line_id, "quantity_returned": "1.0000"}],
            },
            headers={**_csrf(admin_client), "Idempotency-Key": rev_key},
        )
        assert rev_ok.status_code == 200
        assert (
            await admin_client.post(
                f"/api/v1/procurement/receipts/{grn_id}/reverse",
                json={
                    "expected_version": 2,
                    "reason": "Damaged unit",
                    "lines": [{"grn_line_id": grn_line_id, "quantity_returned": "1.0000"}],
                },
                headers={**_csrf(admin_client), "Idempotency-Key": rev_key},
            )
        ).status_code == 200
        assert (
            await admin_client.post(
                f"/api/v1/procurement/receipts/{grn_id}/reverse",
                json={
                    "expected_version": 2,
                    "reason": "Different reason",
                    "lines": [{"grn_line_id": grn_line_id, "quantity_returned": "1.0000"}],
                },
                headers={**_csrf(admin_client), "Idempotency-Key": rev_key},
            )
        ).status_code == 422

        # Role visibility & field matrix verification
        mgr_pr = await mgr_client.post(
            "/api/v1/procurement/requisitions",
            json={
                "warehouse_id": wh_id,
                "lines": [
                    {
                        "product_id": prod_id,
                        "suggested_supplier_id": sup_id,
                        "quantity": "1.0000",
                        "estimated_unit_cost": "5.0000",
                    }
                ],
            },
            headers={**_csrf(mgr_client), "Idempotency-Key": str(uuid4())},
        )
        assert mgr_pr.status_code == 201
        mgr_pr_id = mgr_pr.json()["id"]

        rep_pr = await rep_client.post(
            "/api/v1/procurement/requisitions",
            json={
                "warehouse_id": wh_id,
                "lines": [
                    {"product_id": prod_id, "quantity": "2.0000", "estimated_unit_cost": "5.0000"}
                ],
            },
            headers={**_csrf(rep_client), "Idempotency-Key": str(uuid4())},
        )
        assert rep_pr.status_code == 201
        rep_pr_id = rep_pr.json()["id"]
        assert rep_pr.json()["lines"][0]["suggested_supplier_id"] is None
        assert rep_pr.json()["lines"][0]["suggested_supplier_name"] is None

        # Rep sees ONLY own PRs (404 on mgr PR), and 403 on suppliers/orders/receipts/exports
        rep_list = await rep_client.get("/api/v1/procurement/requisitions")
        assert rep_list.status_code == 200
        assert [row["id"] for row in rep_list.json()["items"]] == [rep_pr_id]
        assert (
            await rep_client.get(f"/api/v1/procurement/requisitions/{mgr_pr_id}")
        ).status_code == 404
        for forbidden_url in (
            "/api/v1/procurement/suppliers",
            "/api/v1/procurement/orders",
            "/api/v1/procurement/receipts",
            "/api/v1/procurement/suppliers/export",
        ):
            assert (await rep_client.get(forbidden_url)).status_code == 403

        # Read-Only reads directories & docs cleanly but gets 403 on exports & mutations
        assert (await ro_client.get("/api/v1/procurement/suppliers")).status_code == 200
        assert (await ro_client.get("/api/v1/procurement/requisitions")).status_code == 200
        assert (await ro_client.get("/api/v1/procurement/orders")).status_code == 200
        assert (await ro_client.get("/api/v1/procurement/receipts")).status_code == 200
        assert (await ro_client.get("/api/v1/procurement/suppliers/export")).status_code == 403
        assert (await ro_client.get("/api/v1/procurement/orders/export")).status_code == 403

        # Organization Member receives 403 across all procurement endpoints
        for mem_url in (
            "/api/v1/procurement/suppliers",
            "/api/v1/procurement/requisitions",
            "/api/v1/procurement/orders",
            "/api/v1/procurement/receipts",
        ):
            assert (await mem_client.get(mem_url)).status_code == 403
