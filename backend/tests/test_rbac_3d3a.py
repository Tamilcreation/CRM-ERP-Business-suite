"""Unit tests for Phase 3D-3a Receipts permissions, 2410 COA, and Admin-only defaults."""

from app.modules.finance.coa_template import GENERIC_SMB_COA_TEMPLATE
from app.modules.finance.models import AccountType
from app.modules.rbac.catalog import (
    ALL_PERMISSIONS,
    ORG_ADMIN_PERMISSION_CODES,
    ORG_MEMBER_PERMISSION_CODES,
    READ_ONLY_PERMISSION_CODES,
    RECEIPTS_3D3A_PERMISSION_CODES,
    RECEIPTS_3D3A_PERMISSIONS,
    SALES_MANAGER_PERMISSION_CODES,
    SALES_REP_PERMISSION_CODES,
)


def test_receipts_3d3a_permissions_catalog_and_admin_only_defaults() -> None:
    assert len(RECEIPTS_3D3A_PERMISSIONS) == 10
    assert len(RECEIPTS_3D3A_PERMISSION_CODES) == 10
    for code in (
        "finance:receipts:read",
        "finance:receipts:create",
        "finance:receipts:update",
        "finance:receipts:submit",
        "finance:receipts:post",
        "finance:receipts:allocate",
        "finance:receipts:unapply",
        "finance:receipts:reverse",
        "finance:receipts:manage_settings",
        "finance:receipts:export",
    ):
        assert code in RECEIPTS_3D3A_PERMISSION_CODES

    all_codes = {p.code for p in ALL_PERMISSIONS}
    assert RECEIPTS_3D3A_PERMISSION_CODES.issubset(all_codes)
    assert RECEIPTS_3D3A_PERMISSION_CODES.issubset(set(ORG_ADMIN_PERMISSION_CODES))
    for non_admin in (
        ORG_MEMBER_PERMISSION_CODES,
        SALES_MANAGER_PERMISSION_CODES,
        SALES_REP_PERMISSION_CODES,
        READ_ONLY_PERMISSION_CODES,
    ):
        assert RECEIPTS_3D3A_PERMISSION_CODES.isdisjoint(set(non_admin))


def test_coa_template_has_dedicated_2410_customer_advances() -> None:
    by_code = {spec.code: spec for spec in GENERIC_SMB_COA_TEMPLATE}
    assert "2400" in by_code
    assert by_code["2400"].account_subtype == "deferred_revenue"
    assert "2410" in by_code
    adv = by_code["2410"]
    assert adv.name == "Customer Advances"
    assert adv.account_type == AccountType.LIABILITY
    assert adv.account_subtype == "customer_advances"
    assert adv.parent_code == "2000"
    assert adv.is_group is False
    assert adv.is_system is True
