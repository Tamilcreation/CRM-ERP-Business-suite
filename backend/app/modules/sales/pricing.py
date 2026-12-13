"""Per-product price resolution and price/discount override enforcement for Sales 2E."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal
from uuid import UUID

from sqlalchemy import nulls_last, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.sales.common import (
    PCT_QUANT,
    PRICE_QUANT,
    LineAmounts,
    apply_price_book_visibility_filter,
    compute_line_amounts,
    normalize_currency_or_422,
    require_visible_crm_account,
    unprocessable_entity,
)
from app.modules.sales.models import SalesPriceBook, SalesPriceBookEntry, SalesProduct

PriceSource = Literal["explicit_book", "customer_book", "default_book", "product_default"]
OVERRIDE_PRICE_PERMISSION = "sales:quotations:override_price"


@dataclass(frozen=True, slots=True)
class ResolvedPrice:
    """Resolved product price, book entry provenance, and max-discount ceiling."""

    product_id: UUID
    sku: str
    name: str
    description: str | None
    unit_of_measure: str
    product_type: str
    is_active: bool
    price_book_id: UUID | None
    price_book_entry_id: UUID | None
    source: PriceSource
    currency: str
    resolved_unit_price: Decimal
    max_discount_pct: Decimal | None


@dataclass(frozen=True, slots=True)
class PricedLineResult:
    """Validated and priced commercial line ready for DB persistence."""

    resolved: ResolvedPrice
    unit_price: Decimal
    discount_pct: Decimal
    amounts: LineAmounts


async def _find_best_book_entry(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    price_book_id: UUID,
    product_id: UUID,
    quantity: Decimal,
) -> SalesPriceBookEntry | None:
    """Pick highest matching min_quantity <= quantity, deterministically tie-broken."""
    stmt = (
        select(SalesPriceBookEntry)
        .where(
            SalesPriceBookEntry.tenant_id == tenant_id,
            SalesPriceBookEntry.price_book_id == price_book_id,
            SalesPriceBookEntry.product_id == product_id,
            SalesPriceBookEntry.is_active.is_(True),
            SalesPriceBookEntry.deleted_at.is_(None),
            SalesPriceBookEntry.min_quantity <= quantity,
        )
        .order_by(
            SalesPriceBookEntry.min_quantity.desc(),
            SalesPriceBookEntry.unit_price.asc(),
            SalesPriceBookEntry.id.asc(),
        )
        .limit(1)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def resolve_product_price(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    principal: TenantPrincipalContext,
    product_id: UUID,
    currency: str,
    quantity: Decimal = Decimal("1.0000"),
    account_id: UUID | None = None,
    price_book_id: UUID | None = None,
    as_of_date: date | None = None,
    require_active_product: bool = True,
) -> ResolvedPrice:
    """Resolve unit price for one product using per-product fall-through precedence."""
    today_utc = as_of_date or datetime.now(UTC).date()
    norm_currency = normalize_currency_or_422(currency)
    if quantity <= Decimal("0"):
        raise unprocessable_entity("Quantity must be greater than 0.")

    product = (
        await session.execute(
            select(SalesProduct).where(
                SalesProduct.tenant_id == tenant_id,
                SalesProduct.id == product_id,
                SalesProduct.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if product is None:
        raise NotFoundError("Product not found.")
    if require_active_product and not product.is_active:
        raise ConflictError(f"Product {product.sku} is inactive and cannot be added or modified.")

    if account_id is not None:
        await require_visible_crm_account(
            session,
            tenant_id=tenant_id,
            account_id=account_id,
            principal=principal,
        )

    def _to_resolved(
        *,
        source: PriceSource,
        book_id: UUID | None,
        entry: SalesPriceBookEntry | None,
        unit_price: Decimal,
        max_discount_pct: Decimal | None,
    ) -> ResolvedPrice:
        return ResolvedPrice(
            product_id=product.id,
            sku=product.sku,
            name=product.name,
            description=product.description,
            unit_of_measure=product.unit_of_measure,
            product_type=product.product_type,
            is_active=product.is_active,
            price_book_id=book_id,
            price_book_entry_id=entry.id if entry is not None else None,
            source=source,
            currency=norm_currency,
            resolved_unit_price=Decimal(unit_price).quantize(PRICE_QUANT, rounding=ROUND_HALF_UP),
            max_discount_pct=(
                Decimal(max_discount_pct).quantize(PCT_QUANT, rounding=ROUND_HALF_UP)
                if max_discount_pct is not None
                else None
            ),
        )

    # 1. Explicit price_book_id (validate currency/active/dates, then fall through if no entry)
    if price_book_id is not None:
        book_stmt = select(SalesPriceBook).where(
            SalesPriceBook.tenant_id == tenant_id,
            SalesPriceBook.id == price_book_id,
            SalesPriceBook.deleted_at.is_(None),
        )
        book_stmt = apply_price_book_visibility_filter(book_stmt, SalesPriceBook, principal)
        explicit_book = (await session.execute(book_stmt)).scalar_one_or_none()
        if explicit_book is None:
            raise NotFoundError("Price book not found.")
        if explicit_book.currency != norm_currency:
            raise unprocessable_entity(
                f"Price book currency {explicit_book.currency} does not match {norm_currency}."
            )
        if not explicit_book.is_active:
            raise unprocessable_entity("Selected price book is inactive.")
        if (explicit_book.valid_from is not None and explicit_book.valid_from > today_utc) or (
            explicit_book.valid_to is not None and explicit_book.valid_to < today_utc
        ):
            raise unprocessable_entity("Selected price book is outside its valid date window.")

        entry = await _find_best_book_entry(
            session,
            tenant_id=tenant_id,
            price_book_id=explicit_book.id,
            product_id=product.id,
            quantity=quantity,
        )
        if entry is not None:
            return _to_resolved(
                source="explicit_book",
                book_id=explicit_book.id,
                entry=entry,
                unit_price=entry.unit_price,
                max_discount_pct=entry.max_discount_pct,
            )

    # 2. Active customer account book matching (tenant_id, account_id, currency)
    if account_id is not None:
        customer_book_stmt = (
            select(SalesPriceBook)
            .where(
                SalesPriceBook.tenant_id == tenant_id,
                SalesPriceBook.account_id == account_id,
                SalesPriceBook.currency == norm_currency,
                SalesPriceBook.is_active.is_(True),
                SalesPriceBook.deleted_at.is_(None),
                or_(SalesPriceBook.valid_from.is_(None), SalesPriceBook.valid_from <= today_utc),
                or_(SalesPriceBook.valid_to.is_(None), SalesPriceBook.valid_to >= today_utc),
            )
            .order_by(
                nulls_last(SalesPriceBook.valid_from.desc()),
                SalesPriceBook.code.asc(),
                SalesPriceBook.id.asc(),
            )
        )
        customer_books = (await session.execute(customer_book_stmt)).scalars().all()
        for customer_book in customer_books:
            entry = await _find_best_book_entry(
                session,
                tenant_id=tenant_id,
                price_book_id=customer_book.id,
                product_id=product.id,
                quantity=quantity,
            )
            if entry is not None:
                return _to_resolved(
                    source="customer_book",
                    book_id=customer_book.id,
                    entry=entry,
                    unit_price=entry.unit_price,
                    max_discount_pct=entry.max_discount_pct,
                )

    # 3. Active organization default book matching (tenant_id, currency, is_default=True)
    default_book = (
        await session.execute(
            select(SalesPriceBook).where(
                SalesPriceBook.tenant_id == tenant_id,
                SalesPriceBook.currency == norm_currency,
                SalesPriceBook.is_default.is_(True),
                SalesPriceBook.is_active.is_(True),
                SalesPriceBook.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if default_book is not None:
        entry = await _find_best_book_entry(
            session,
            tenant_id=tenant_id,
            price_book_id=default_book.id,
            product_id=product.id,
            quantity=quantity,
        )
        if entry is not None:
            return _to_resolved(
                source="default_book",
                book_id=default_book.id,
                entry=entry,
                unit_price=entry.unit_price,
                max_discount_pct=entry.max_discount_pct,
            )

    # 4. Product default fallback ONLY when product.currency == document currency (Amendment G)
    if product.currency == norm_currency:
        return _to_resolved(
            source="product_default",
            book_id=None,
            entry=None,
            unit_price=product.default_unit_price,
            max_discount_pct=None,
        )

    raise unprocessable_entity(
        f"No pricing found for product {product.sku} in currency {norm_currency}."
    )


async def validate_and_price_line(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    principal: TenantPrincipalContext,
    product_id: UUID,
    currency: str,
    quantity: Decimal,
    unit_price: Decimal | None = None,
    discount_pct: Decimal = Decimal("0.00"),
    account_id: UUID | None = None,
    price_book_id: UUID | None = None,
    as_of_date: date | None = None,
) -> PricedLineResult:
    """Resolve pricing and enforce `override_price` permission on new or changed lines."""
    resolved = await resolve_product_price(
        session,
        tenant_id=tenant_id,
        principal=principal,
        product_id=product_id,
        currency=currency,
        quantity=quantity,
        account_id=account_id,
        price_book_id=price_book_id,
        as_of_date=as_of_date,
        require_active_product=True,
    )

    has_override = OVERRIDE_PRICE_PERMISSION in principal.permissions
    effective_price = (
        Decimal(unit_price).quantize(PRICE_QUANT, rounding=ROUND_HALF_UP)
        if unit_price is not None
        else resolved.resolved_unit_price
    )
    effective_discount = Decimal(discount_pct).quantize(PCT_QUANT, rounding=ROUND_HALF_UP)

    if effective_price != resolved.resolved_unit_price and not has_override:
        raise ForbiddenError(
            "Overriding unit price requires the sales:quotations:override_price permission."
        )

    max_allowed = (
        resolved.max_discount_pct if resolved.max_discount_pct is not None else Decimal("0.00")
    )
    if effective_discount > max_allowed and not has_override:
        if resolved.max_discount_pct is None:
            raise ForbiddenError(
                "Discounts require sales:quotations:override_price when no discount cap is "
                "configured."
            )
        raise ForbiddenError(
            f"Discount exceeds price book limit ({max_allowed}%) without "
            "sales:quotations:override_price permission."
        )

    amounts = compute_line_amounts(
        quantity=quantity,
        unit_price=effective_price,
        discount_pct=effective_discount,
    )
    return PricedLineResult(
        resolved=resolved,
        unit_price=effective_price,
        discount_pct=effective_discount,
        amounts=amounts,
    )
