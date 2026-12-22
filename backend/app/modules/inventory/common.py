"""Shared numeric bounds, rounding, and lock helpers for Sub-Phase 3A Inventory Core."""

from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.modules.crm.common import EXPORT_MAX_ROWS, render_csv_rows
from app.modules.crm.schemas import validate_iso_currency
from app.modules.organizations.models import OrganizationSetting
from app.modules.sales.models import ProductType, SalesProduct

MAX_LINES_PER_TRANSFER = 200
MAX_INV_QUANTITY = Decimal("1000000.0000")
MAX_INV_UNIT_COST = Decimal("9999999.9999")
INV_QTY_QUANT = Decimal("0.0001")
INV_COST_QUANT = Decimal("0.0001")
INV_MONEY_QUANT = Decimal("0.01")

__all__ = [
    "EXPORT_MAX_ROWS",
    "INV_COST_QUANT",
    "INV_MONEY_QUANT",
    "INV_QTY_QUANT",
    "MAX_INV_QUANTITY",
    "MAX_INV_UNIT_COST",
    "MAX_LINES_PER_TRANSFER",
    "get_allow_negative_stock",
    "get_org_settings_for_share",
    "normalize_currency_or_422",
    "quantize_cost",
    "quantize_qty",
    "render_csv_rows",
    "require_good_products_for_share",
    "unprocessable_entity",
]


def unprocessable_entity(message: str, details: Any = None) -> AppError:
    """Return a structured 422 Unprocessable Entity application exception."""
    return AppError(
        message,
        code="unprocessable_entity",
        status_code=422,
        details=details,
    )


def quantize_qty(value: Decimal) -> Decimal:
    """Quantize a quantity to 4 decimal places using ROUND_HALF_UP."""
    return Decimal(value).quantize(INV_QTY_QUANT, rounding=ROUND_HALF_UP)


def quantize_cost(value: Decimal) -> Decimal:
    """Quantize a unit cost to 4 decimal places using ROUND_HALF_UP."""
    return Decimal(value).quantize(INV_COST_QUANT, rounding=ROUND_HALF_UP)


def normalize_currency_or_422(value: str) -> str:
    """Normalize and validate an ISO 4217 currency code, raising HTTP 422 on failure."""
    try:
        normalized = validate_iso_currency(value)
    except ValueError as exc:
        raise unprocessable_entity(str(exc)) from exc
    if normalized is None:
        raise unprocessable_entity("Currency is required.")
    return normalized


async def get_org_settings_for_share(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    for_share: bool = True,
) -> OrganizationSetting | None:
    """Load OrganizationSetting row locked FOR SHARE before reading inventory_gl_enabled (A2)."""
    stmt = select(OrganizationSetting).where(OrganizationSetting.tenant_id == tenant_id)
    if for_share and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_allow_negative_stock(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    for_share: bool = True,
) -> tuple[bool, str]:
    """Load `(allow_negative_stock, default_currency)` from organization_settings (A2, A4)."""
    row = await get_org_settings_for_share(session, tenant_id=tenant_id, for_share=for_share)
    if row is None:
        return False, "USD"
    # A4: While inventory GL is enabled, negative stock is unconditionally forbidden.
    if row.inventory_gl_enabled:
        return False, row.default_currency
    return bool(row.allow_negative_stock), row.default_currency


async def require_good_products_for_share(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    product_ids: list[UUID],
    require_active: bool = True,
) -> dict[UUID, SalesProduct]:
    """Lock distinct products in ascending ID order and reject non-good or inactive SKUs."""
    unique_ids = sorted(set(product_ids), key=str)
    if not unique_ids:
        return {}
    stmt = (
        select(SalesProduct)
        .where(
            SalesProduct.tenant_id == tenant_id,
            SalesProduct.id.in_(unique_ids),
            SalesProduct.deleted_at.is_(None),
        )
        .order_by(SalesProduct.id.asc())
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    rows = list((await session.execute(stmt)).scalars().all())
    by_id = {row.id: row for row in rows}
    if len(by_id) != len(unique_ids):
        raise NotFoundError("Product not found.")
    for pid in unique_ids:
        product = by_id[pid]
        if product.product_type != ProductType.GOOD.value:
            raise unprocessable_entity(
                f"Service product '{product.sku}' is excluded from inventory tracking."
            )
        if require_active and not product.is_active:
            raise ConflictError(f"Product '{product.sku}' is inactive.")
    return by_id
