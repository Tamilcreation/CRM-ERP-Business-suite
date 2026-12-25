"""Shared Phase 3D-2b AP guards, B2 normalization/FY identity, GST/ITC, and B8 protection."""

from __future__ import annotations

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, BadRequestError, ForbiddenError
from app.modules.ap.models import ItcEligibility
from app.modules.ar.gst import (
    SupplyType,
    validate_gstin,
    validate_hsn_sac_code,
    validate_indian_state_code,
)
from app.modules.ar.money import ZERO, ZERO_QTY, round2, round4
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.finance.models import AccountType, FinAccount, FinFiscalYear
from app.modules.inventory_gl.posting import get_controlled_inventory_account_ids
from app.modules.organizations.models import OrganizationSetting
from app.modules.procurement.models import ProcSupplier

ASSET_TYPES: frozenset[str] = frozenset({AccountType.ASSET.value})
LIABILITY_TYPES: frozenset[str] = frozenset({AccountType.LIABILITY.value})
EXPENSE_TYPES: frozenset[str] = frozenset({AccountType.EXPENSE.value})
REVENUE_TYPES: frozenset[str] = frozenset({AccountType.REVENUE.value})
STANDALONE_DEBIT_TYPES: frozenset[str] = frozenset(
    {AccountType.EXPENSE.value, AccountType.ASSET.value}
)

AP_SYSTEM_SOURCE_TYPES: frozenset[str] = frozenset({"ap_bill", "ap_debit_note", "ap_credit_note"})

_OVERRIDE_FIELD_BY_SUBTYPE: dict[str, str] = {
    "accounts_payable": "ap_control_account_id",
    "grni": "grni_account_id",
    "purchase_price_variance": "ppv_account_id",
    "blocked_itc_expense": "blocked_itc_account_id",
    "round_off_income": "round_off_income_account_id",
    "round_off_expense": "round_off_expense_account_id",
}

_WS_RE = re.compile(r"\s+")


def ap_conflict(message: str, *, code: str = "conflict") -> AppError:
    return AppError(message, code=code, status_code=409)


def ap_unprocessable(message: str, *, code: str = "validation_error") -> AppError:
    return AppError(message, code=code, status_code=422)


def require_ap_permission(principal: TenantPrincipalContext, code: str) -> None:
    if code not in principal.permissions:
        raise ForbiddenError(f"Missing required permission '{code}'.")


def require_ap_idem_key(raw_key: str | None) -> str:
    if not raw_key or not raw_key.strip():
        raise BadRequestError("Idempotency-Key header is required.")
    return raw_key.strip()


def normalize_supplier_doc_number(raw: str) -> str:
    """B2: Trim, collapse internal whitespace, and uppercase for duplicate identity checks."""
    cleaned = _WS_RE.sub(" ", raw.strip()).upper()
    if not cleaned:
        raise ap_unprocessable("Supplier document number cannot be blank.")
    if len(cleaned) > 64:
        raise ap_unprocessable("Supplier document number cannot exceed 64 characters.")
    return cleaned


def compute_supplier_doc_fy_code(doc_date: date, fiscal_year_start_month: int) -> str:
    """B2: Deterministic non-null FY identity code independent of open GL fiscal_year rows.

    - For start month 1 (Jan–Dec): `FY2026`.
    - For start month > 1 (e.g., Apr–Mar = 4): `FY2026-27`.
    """
    start_month = fiscal_year_start_month if 1 <= fiscal_year_start_month <= 12 else 1
    if start_month == 1:
        return f"FY{doc_date.year}"
    start_year = doc_date.year if doc_date.month >= start_month else doc_date.year - 1
    end_short = (start_year + 1) % 100
    return f"FY{start_year}-{end_short:02d}"


async def find_optional_fiscal_year_id(
    session: AsyncSession, *, tenant_id: UUID, target_date: date
) -> UUID | None:
    fy_id: UUID | None = await session.scalar(
        select(FinFiscalYear.id).where(
            FinFiscalYear.tenant_id == tenant_id,
            FinFiscalYear.start_date <= target_date,
            FinFiscalYear.end_date >= target_date,
        )
    )
    return fy_id


async def load_org_settings_ap(
    session: AsyncSession, *, tenant_id: UUID, for_share: bool = False
) -> OrganizationSetting:
    stmt = select(OrganizationSetting).where(OrganizationSetting.tenant_id == tenant_id)
    if for_share and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise ap_conflict("Organization settings not found.", code="org_settings_missing")
    return row


def require_ap_gl_ready(settings_row: OrganizationSetting) -> str:
    if (
        settings_row.gl_initialized_at is None
        or not settings_row.gl_posting_enabled
        or not settings_row.gl_functional_currency
    ):
        raise ap_conflict(
            "Finance GL is not initialized or posting is disabled.",
            code="gl_not_initialized",
        )
    return settings_row.gl_functional_currency


async def resolve_ap_system_account(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting,
    subtype: str,
    expected_types: frozenset[str],
    for_share: bool = True,
) -> FinAccount:
    """Resolve AP system GL account via org override UUID first, else unique `account_subtype`."""
    override_field = _OVERRIDE_FIELD_BY_SUBTYPE.get(subtype)
    override_id: UUID | None = (
        getattr(settings_row, override_field, None) if override_field else None
    )
    stmt = select(FinAccount).where(
        FinAccount.tenant_id == tenant_id,
        FinAccount.deleted_at.is_(None),
    )
    if override_id is not None:
        stmt = stmt.where(FinAccount.id == override_id)
    else:
        stmt = stmt.where(FinAccount.account_subtype == subtype)
    if for_share and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    rows = list((await session.execute(stmt)).scalars().all())
    if len(rows) > 1:
        raise ap_conflict(
            f"Multiple GL accounts match subtype '{subtype}'. Configure an explicit override.",
            code="invalid_account_mapping",
        )
    acct = rows[0] if rows else None
    if acct is None:
        raise ap_conflict(
            f"Required GL system account '{subtype}' is missing. Run backfill_ap_3d2b.",
            code="invalid_account_mapping",
        )
    if not acct.is_active or acct.is_group or acct.account_type not in expected_types:
        raise ap_conflict(
            f"Mapped GL account '{acct.code}' ({subtype}) is invalid for posting.",
            code="invalid_account_mapping",
        )
    return acct


async def lock_and_validate_posting_account(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    account_id: UUID,
    expected_types: frozenset[str],
    label: str,
    for_share: bool = True,
) -> FinAccount:
    stmt = select(FinAccount).where(
        FinAccount.tenant_id == tenant_id,
        FinAccount.id == account_id,
        FinAccount.deleted_at.is_(None),
    )
    if for_share and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    acct = (await session.execute(stmt)).scalar_one_or_none()
    if (
        acct is None
        or not acct.is_active
        or acct.is_group
        or acct.account_type not in expected_types
    ):
        raise ap_conflict(
            f"Account for {label} is missing, inactive, a group, or has an invalid type.",
            code="invalid_account_mapping",
        )
    return acct


async def assert_standalone_account_not_controlled(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting,
    account_id: UUID,
) -> None:
    """B6: Standalone bills must NEVER debit controlled 1300 / 1310 / 2150 accounts."""
    controlled = await get_controlled_inventory_account_ids(
        session, tenant_id=tenant_id, settings_row=settings_row
    )
    if account_id in controlled:
        raise ap_conflict(
            "Standalone supplier bills cannot debit controlled inventory (1300), "
            "in-transit (1310), or GRNI (2150) accounts.",
            code="controlled_account_manual_posting_blocked",
        )


def reject_if_rcm_requested(reverse_charge: bool) -> None:
    """#4 / #11: Defer ALL RCM posting until CA review and approved settlement/ITC lifecycle."""
    if reverse_charge:
        raise ap_unprocessable(
            "Reverse charge (RCM) posting is deferred in Phase 3D-2b pending qualified CA "
            "review and an approved settlement/ITC lifecycle.",
            code="unsupported_rcm_scenario",
        )


def resolve_purchase_supply_and_validate_supplier(
    *,
    settings_row: OrganizationSetting,
    supplier: ProcSupplier,
    place_of_supply_override: str | None = None,
    has_positive_tax: bool = False,
) -> tuple[SupplyType, str | None, str, str | None, str | None]:
    """Resolve purchase GST supply_type, PoS, rule, validated supplier GSTIN and state code.

    Direction: supplier is the supplying party; our organization is the recipient.
    Rejects unsupported composition-supplier tax charging and missing state codes on GST bills.
    """
    sup_reg = (supplier.tax_registration_type or "").strip().lower() or None
    if has_positive_tax and sup_reg == "composition":
        raise ap_unprocessable(
            "Composition-scheme suppliers cannot charge GST on tax invoices.",
            code="unsupported_gst_scenario",
        )

    if not settings_row.gst_registered:
        if has_positive_tax:
            raise ap_unprocessable(
                "Organization is not GST-registered; cannot claim GST input tax.",
                code="gst_not_registered",
            )
        return "non_gst", None, "non_gst", None, None

    # Validate supplier state/GSTIN when registered or charging GST
    sup_gstin: str | None = None
    sup_state: str | None = None
    raw_state = (supplier.state_code or "").strip() or None
    raw_gstin = (supplier.tax_id or "").strip() or None

    if raw_state is not None:
        try:
            sup_state = validate_indian_state_code(raw_state, field_name="supplier.state_code")
        except ValueError as exc:
            if has_positive_tax:
                raise ap_unprocessable(str(exc), code="invalid_supplier_gst") from exc
            sup_state = None

    if raw_gstin is not None and has_positive_tax:
        try:
            sup_gstin = validate_gstin(
                raw_gstin,
                expected_state_code=sup_state,
                field_name="supplier.gstin",
            )
            if sup_state is None:
                sup_state = sup_gstin[:2]
        except ValueError as exc:
            raise ap_unprocessable(str(exc), code="invalid_supplier_gst") from exc
    elif raw_gstin is not None:
        sup_gstin = raw_gstin[:15]

    pos_state: str | None = None
    rule_code = "non_gst"
    if place_of_supply_override is not None:
        try:
            pos_state = validate_indian_state_code(
                place_of_supply_override, field_name="place_of_supply_state_code"
            )
            rule_code = "manual_override"
        except ValueError as exc:
            raise ap_unprocessable(str(exc), code="invalid_place_of_supply") from exc
    elif settings_row.gst_state_code:
        try:
            pos_state = validate_indian_state_code(
                settings_row.gst_state_code, field_name="organization.gst_state_code"
            )
            rule_code = "recipient_location"
        except ValueError as exc:
            raise ap_unprocessable(str(exc), code="invalid_place_of_supply") from exc

    if not has_positive_tax and (sup_state is None or pos_state is None):
        return "non_gst", pos_state, rule_code, sup_gstin, sup_state

    if sup_state is None or pos_state is None:
        raise ap_unprocessable(
            "Both supplier GST state code and organization GST state code (or PoS override) "
            "are required for GST purchase bills.",
            code="missing_gst_state_code",
        )
    supply_type: SupplyType = "intra_state" if sup_state == pos_state else "inter_state"
    return supply_type, pos_state, rule_code, sup_gstin, sup_state


def validate_purchase_hsn(
    hsn_sac_code: str | None,
    *,
    settings_row: OrganizationSetting,
    has_positive_tax: bool,
    line_label: str,
) -> str | None:
    if not has_positive_tax and (hsn_sac_code is None or not hsn_sac_code.strip()):
        return None
    try:
        return validate_hsn_sac_code(
            hsn_sac_code,
            gst_registered=settings_row.gst_registered,
            annual_turnover_over_5cr=settings_row.annual_turnover_over_5cr,
            is_b2b=bool(has_positive_tax),
            line_label=line_label,
        )
    except ValueError as exc:
        raise ap_unprocessable(str(exc), code="invalid_hsn_sac") from exc


def validate_itc_and_tax_regime(
    *,
    tax_regime: str | None,
    tax_amount: Decimal,
    itc_eligibility: ItcEligibility,
    is_inventory_or_capital_line: bool,
) -> str:
    """Validate line ITC eligibility (#4/#9): blocked ITC expense allowed on expense lines only."""
    if tax_regime in ("generic",) and tax_amount > ZERO:
        raise ap_unprocessable(
            "Positive-rate generic tax regime is unsupported for purchase GST.",
            code="unsupported_gst_scenario",
        )
    if tax_amount <= ZERO:
        return ItcEligibility.NOT_APPLICABLE.value
    if itc_eligibility == ItcEligibility.NOT_APPLICABLE:
        raise ap_unprocessable(
            "Lines with positive GST tax must specify itc_eligibility='eligible' or 'ineligible'.",
            code="invalid_itc_eligibility",
        )
    if itc_eligibility == ItcEligibility.INELIGIBLE and is_inventory_or_capital_line:
        raise ap_unprocessable(
            "Blocked ITC on inventory or capital-good lines requires CA capitalization review "
            "and is not supported as an expense in Phase 3D-2b.",
            code="blocked_itc_capitalization_review_required",
        )
    return itc_eligibility.value


def compute_effective_excl_unit_price(*, taxable_amount: Decimal, quantity: Decimal) -> Decimal:
    """B7: Effective tax-exclusive unit price AFTER discounts (for 3-way price match)."""
    if quantity <= ZERO_QTY:
        return ZERO
    return round4(
        (taxable_amount / quantity).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    )


def evaluate_price_match(
    *,
    effective_unit_price: Decimal,
    expected_unit_cost: Decimal,
    tolerance_pct: Decimal,
) -> bool:
    """B7: Return True iff effective excl price is within org tolerance (safe for 0.00 cost!)."""
    if expected_unit_cost == ZERO:
        return effective_unit_price == ZERO
    diff = abs(effective_unit_price - expected_unit_cost)
    variance_pct = (diff * Decimal("100")) / expected_unit_cost
    return bool(variance_pct <= tolerance_pct)


def round_money(val: Decimal) -> Decimal:
    return round2(val)
