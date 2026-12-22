"""Unit tests for Phase 3D-2b AP permission catalog, COA additions, and Admin-only defaults."""

from app.modules.finance.coa_template import GENERIC_SMB_COA_TEMPLATE
from app.modules.rbac.catalog import (
    ALL_PERMISSIONS,
    AP_3D2B_PERMISSION_CODES,
    AP_3D2B_PERMISSIONS,
    ORG_ADMIN_PERMISSION_CODES,
    ORG_MEMBER_PERMISSION_CODES,
    READ_ONLY_PERMISSION_CODES,
    SALES_MANAGER_PERMISSION_CODES,
    SALES_REP_PERMISSION_CODES,
)


def test_ap_3d2b_permissions_catalog_and_admin_only_defaults() -> None:
    assert len(AP_3D2B_PERMISSIONS) == 14
    assert len(AP_3D2B_PERMISSION_CODES) == 14
    assert "finance:ap_bills:override_match" in AP_3D2B_PERMISSION_CODES
    assert "finance:ap_bills:export" in AP_3D2B_PERMISSION_CODES
    assert "finance:ap_notes:export" in AP_3D2B_PERMISSION_CODES
    assert "finance:ap_reconciliation:read" in AP_3D2B_PERMISSION_CODES
    all_codes = {p.code for p in ALL_PERMISSIONS}
    assert AP_3D2B_PERMISSION_CODES.issubset(all_codes)
    assert AP_3D2B_PERMISSION_CODES.issubset(set(ORG_ADMIN_PERMISSION_CODES))
    for non_admin in (
        ORG_MEMBER_PERMISSION_CODES,
        SALES_MANAGER_PERMISSION_CODES,
        SALES_REP_PERMISSION_CODES,
        READ_ONLY_PERMISSION_CODES,
    ):
        assert AP_3D2B_PERMISSION_CODES.isdisjoint(set(non_admin))


def test_coa_template_has_blocked_itc_and_reserved_rcm_accounts() -> None:
    by_code = {spec.code: spec for spec in GENERIC_SMB_COA_TEMPLATE}
    assert by_code["5650"].account_subtype == "blocked_itc_expense"
    assert by_code["5650"].is_system is True
    assert by_code["2341"].account_subtype == "rcm_output_cgst"
    assert by_code["2342"].account_subtype == "rcm_output_sgst"
    assert by_code["2343"].account_subtype == "rcm_output_igst"
    for code in ("2341", "2342", "2343"):
        assert by_code[code].is_system is True
        assert "Reserved" in by_code[code].name
