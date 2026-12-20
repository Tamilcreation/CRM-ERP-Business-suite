"""Shared numeric bounds, currency precision, locking, and error helpers for Finance 3C."""

from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    AppError,
    BadRequestError,
    ConflictError,
    ForbiddenError,
)
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.common import EXPORT_MAX_ROWS, render_csv_rows
from app.modules.crm.schemas import validate_iso_currency
from app.modules.finance.models import AccountType, NormalBalance
from app.modules.organizations.models import OrganizationSetting

MAX_LINES_PER_JOURNAL = 200
MAX_LINE_AMOUNT = Decimal("9999999999999.99")
MAX_JOURNAL_TOTAL = Decimal("999999999999999.99")
MONEY_QUANT = Decimal("0.01")

# ISO 4217 currencies whose minor-unit exponent is != 2 (rejected in 3C until multi-exponent math).
UNSUPPORTED_NON_2_DECIMAL_CURRENCIES = frozenset(
    {
        "BHD",  # 3
        "CLP",  # 0
        "DJF",  # 0
        "GNF",  # 0
        "IDR",  # 0
        "IQD",  # 3
        "ISK",  # 0
        "JOD",  # 3
        "JPY",  # 0
        "KMF",  # 0
        "KRW",  # 0
        "KWD",  # 3
        "LYD",  # 3
        "OMR",  # 3
        "PYG",  # 0
        "RWF",  # 0
        "TND",  # 3
        "UGX",  # 0
        "VND",  # 0
        "VUV",  # 0
        "XAF",  # 0
        "XOF",  # 0
        "XPF",  # 0
    }
)

__all__ = [
    "EXPORT_MAX_ROWS",
    "MAX_JOURNAL_TOTAL",
    "MAX_LINES_PER_JOURNAL",
    "MAX_LINE_AMOUNT",
    "MONEY_QUANT",
    "UNSUPPORTED_NON_2_DECIMAL_CURRENCIES",
    "acquire_coa_advisory_lock",
    "compute_normal_balance",
    "get_finance_org_settings",
    "normalize_gl_currency_or_422",
    "quantize_money",
    "render_csv_rows",
    "require_idempotency_key",
    "require_permission_code",
    "require_valid_inventory_cost",
    "unprocessable_entity",
]


def unprocessable_entity(message: str, details: Any = None) -> AppError:
    """Return a structured HTTP 422 Unprocessable Entity application exception."""
    return AppError(message, code="unprocessable_entity", status_code=422, details=details)


def require_idempotency_key(idempotency_key: str | None) -> str:
    """Require a non-blank Idempotency-Key header or raise HTTP 400."""
    if not idempotency_key or not idempotency_key.strip():
        raise BadRequestError("Idempotency-Key header is required.")
    return idempotency_key.strip()


def require_permission_code(principal: TenantPrincipalContext, permission_code: str) -> None:
    """Verify the principal holds a required permission code."""
    if permission_code not in principal.permissions:
        raise ForbiddenError(f"Missing required permission: {permission_code}")


def quantize_money(value: Decimal) -> Decimal:
    """Quantize a monetary amount to exactly 2 decimal places using ROUND_HALF_UP."""
    return Decimal(value).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def normalize_gl_currency_or_422(value: str) -> str:
    """Validate an ISO 4217 currency code and enforce 2-decimal precision support."""
    try:
        normalized = validate_iso_currency(value)
    except ValueError as exc:
        raise unprocessable_entity(str(exc)) from exc
    if normalized is None:
        raise unprocessable_entity("Currency is required.")
    if normalized in UNSUPPORTED_NON_2_DECIMAL_CURRENCIES:
        raise unprocessable_entity(
            f"Currency '{normalized}' is not supported by Phase 3C 2-decimal GL precision rules."
        )
    return normalized


def compute_normal_balance(account_type: AccountType, *, is_contra: bool) -> NormalBalance:
    """Compute the canonical normal balance side honoring contra-account inversion."""
    natural_debit = account_type in (AccountType.ASSET, AccountType.EXPENSE)
    is_debit = (not natural_debit) if is_contra else natural_debit
    return NormalBalance.DEBIT if is_debit else NormalBalance.CREDIT


async def get_finance_org_settings(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    for_share: bool = False,
    for_update: bool = False,
) -> OrganizationSetting:
    """Load organization settings with optional row lock following global lock order."""
    stmt = select(OrganizationSetting).where(OrganizationSetting.tenant_id == tenant_id)
    if session.get_bind().dialect.name == "postgresql":
        if for_update:
            stmt = stmt.with_for_update()
        elif for_share:
            stmt = stmt.with_for_update(read=True)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise ConflictError("Organization settings are missing.")
    return row


async def acquire_coa_advisory_lock(session: AsyncSession, *, tenant_id: UUID) -> None:
    """Serialize COA hierarchy mutations per tenant to eliminate concurrent cycle races."""
    if session.get_bind().dialect.name != "postgresql":
        return
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
        {"lock_key": f"{tenant_id}:fin_coa"},
    )


def require_valid_inventory_cost(
    *,
    wac_status: str,
    wac_unit_cost: Decimal | None,
    cost_currency: str | None,
) -> tuple[Decimal, str]:
    """Fail closed when inventory valuation cost is unknown or incomplete (Decision #8)."""
    if wac_status != "valid" or wac_unit_cost is None or not cost_currency:
        raise AppError(
            "Inventory valuation cost is incomplete or uninitialized; cannot post zero valuation.",
            code="incomplete_inventory_valuation",
            status_code=409,
        )
    return Decimal(wac_unit_cost), cost_currency.upper()


async def next_fy_lock_check(session: AsyncSession, *, tenant_id: UUID) -> bool:
    """Return True if at least one fiscal year exists for the tenant."""
    from app.modules.finance.models import FinFiscalYear

    cnt = await session.scalar(
        select(func.count(FinFiscalYear.id)).where(FinFiscalYear.tenant_id == tenant_id)
    )
    return bool(cnt and cnt > 0)
