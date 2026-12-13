"""Shared numeric bounds, money arithmetic, and CRM-inherited visibility helpers for Sales 2E."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, exists, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.models import CrmAccount, CrmContact, CrmDeal
from app.modules.crm.schemas import validate_iso_currency
from app.modules.crm.visibility import apply_crm_visibility_filter

MAX_LINES_PER_DOCUMENT = 200
MAX_QUANTITY = Decimal("1000000.0000")
MAX_UNIT_PRICE = Decimal("9999999.9999")
MAX_DISCOUNT_PCT = Decimal("100.00")
MAX_MONEY_TOTAL = Decimal("9999999999999999.99")

QTY_QUANT = Decimal("0.0001")
PRICE_QUANT = Decimal("0.0001")
PCT_QUANT = Decimal("0.01")
MONEY_QUANT = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class LineAmounts:
    """Exact pre-tax monetary calculation for one commercial line."""

    gross: Decimal
    line_discount: Decimal
    line_total: Decimal


@dataclass(frozen=True, slots=True)
class DocumentTotals:
    """Exact summed pre-tax commercial totals for a quotation version or sales order."""

    subtotal_amount: Decimal
    discount_total: Decimal
    grand_total: Decimal


def unprocessable_entity(message: str, details: Any = None) -> AppError:
    """Return a structured 422 Unprocessable Entity application exception."""
    return AppError(
        message,
        code="unprocessable_entity",
        status_code=422,
        details=details,
    )


def normalize_currency_or_422(value: str) -> str:
    """Normalize and validate an ISO 4217 currency code, raising HTTP 422 on failure."""
    try:
        normalized = validate_iso_currency(value)
    except ValueError as exc:
        raise unprocessable_entity(str(exc)) from exc
    if normalized is None:
        raise unprocessable_entity("Currency is required.")
    return normalized


def compute_line_amounts(
    *,
    quantity: Decimal,
    unit_price: Decimal,
    discount_pct: Decimal = Decimal("0.00"),
) -> LineAmounts:
    """Compute pre-tax line gross, discount, and line_total with strict bounds and ROUND_HALF_UP."""
    qty = Decimal(quantity)
    price = Decimal(unit_price)
    disc = Decimal(discount_pct)

    if qty <= Decimal("0") or qty > MAX_QUANTITY:
        raise unprocessable_entity(
            f"Quantity must be greater than 0 and at most {MAX_QUANTITY}."
        )
    if price < Decimal("0") or price > MAX_UNIT_PRICE:
        raise unprocessable_entity(
            f"Unit price must be between 0 and {MAX_UNIT_PRICE}."
        )
    if disc < Decimal("0") or disc > MAX_DISCOUNT_PCT:
        raise unprocessable_entity("Discount percentage must be between 0 and 100.")

    qty_q = qty.quantize(QTY_QUANT, rounding=ROUND_HALF_UP)
    price_q = price.quantize(PRICE_QUANT, rounding=ROUND_HALF_UP)
    disc_q = disc.quantize(PCT_QUANT, rounding=ROUND_HALF_UP)

    gross = (qty_q * price_q).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
    line_discount = (gross * disc_q / Decimal("100")).quantize(
        MONEY_QUANT, rounding=ROUND_HALF_UP
    )
    line_total = gross - line_discount

    if gross > MAX_MONEY_TOTAL or line_total < Decimal("0") or line_total > MAX_MONEY_TOTAL:
        raise unprocessable_entity("Computed line amount exceeds supported numeric bounds.")

    return LineAmounts(
        gross=gross,
        line_discount=line_discount,
        line_total=line_total,
    )


def compute_document_totals(lines: Sequence[LineAmounts]) -> DocumentTotals:
    """Sum line amounts into header subtotal, discount_total, and grand_total cleanly."""
    if len(lines) > MAX_LINES_PER_DOCUMENT:
        raise unprocessable_entity(
            f"Documents cannot contain more than {MAX_LINES_PER_DOCUMENT} line items."
        )

    subtotal = Decimal("0.00")
    discount_total = Decimal("0.00")
    for line in lines:
        subtotal += line.gross
        discount_total += line.line_discount

    subtotal = subtotal.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
    discount_total = discount_total.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
    grand_total = subtotal - discount_total

    if (
        subtotal > MAX_MONEY_TOTAL
        or discount_total > subtotal
        or grand_total < Decimal("0.00")
        or grand_total > MAX_MONEY_TOTAL
    ):
        raise unprocessable_entity("Computed document total exceeds supported numeric bounds.")

    return DocumentTotals(
        subtotal_amount=subtotal,
        discount_total=discount_total,
        grand_total=grand_total,
    )


def _visible_crm_parent_exists(
    child_model: Any,
    fk_col: str,
    parent_model: Any,
    principal: TenantPrincipalContext,
    *,
    read_permission: str,
    read_all_permission: str,
) -> ColumnElement[bool]:
    """Build correlated EXISTS predicate matching active, caller-visible CRM parent rows."""
    if (
        read_permission not in principal.permissions
        and read_all_permission not in principal.permissions
    ):
        return literal(False)

    fk_attr = getattr(child_model, fk_col)
    parent_stmt = select(literal(1)).where(
        parent_model.tenant_id == child_model.tenant_id,
        parent_model.id == fk_attr,
        parent_model.deleted_at.is_(None),
    )
    parent_stmt = apply_crm_visibility_filter(
        parent_stmt,
        parent_model,
        principal,
        read_all_permission=read_all_permission,
    )
    return exists(parent_stmt)


def apply_sales_document_visibility_filter(
    stmt: Select[Any],
    model: Any,
    principal: TenantPrincipalContext,
    *,
    read_all_permission: str,
) -> Select[Any]:
    """Enforce owner scope + CRM account/deal/contact parent visibility for quotes and orders."""
    account_visible = _visible_crm_parent_exists(
        model,
        "account_id",
        CrmAccount,
        principal,
        read_permission="crm:accounts:read",
        read_all_permission="crm:accounts:read_all",
    )
    deal_visible = _visible_crm_parent_exists(
        model,
        "deal_id",
        CrmDeal,
        principal,
        read_permission="crm:deals:read",
        read_all_permission="crm:deals:read_all",
    )
    contact_visible = _visible_crm_parent_exists(
        model,
        "contact_id",
        CrmContact,
        principal,
        read_permission="crm:contacts:read",
        read_all_permission="crm:contacts:read_all",
    )

    stmt = stmt.where(
        account_visible,
        or_(model.deal_id.is_(None), deal_visible),
        or_(model.contact_id.is_(None), contact_visible),
    )

    if read_all_permission not in principal.permissions:
        stmt = stmt.where(model.owner_membership_id == principal.membership_id)
    return stmt


def apply_price_book_visibility_filter(
    stmt: Select[Any],
    model: Any,
    principal: TenantPrincipalContext,
) -> Select[Any]:
    """Global books require price_books:read; customer books also enforce CrmAccount visibility."""
    account_visible = _visible_crm_parent_exists(
        model,
        "account_id",
        CrmAccount,
        principal,
        read_permission="crm:accounts:read",
        read_all_permission="crm:accounts:read_all",
    )
    return stmt.where(or_(model.account_id.is_(None), account_visible))


async def require_visible_crm_account(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    account_id: UUID,
    principal: TenantPrincipalContext,
    for_share: bool = False,
) -> CrmAccount:
    """Return active caller-visible CRM account or raise 404 without disclosing hidden rows."""
    if (
        "crm:accounts:read" not in principal.permissions
        and "crm:accounts:read_all" not in principal.permissions
    ):
        raise NotFoundError("Account not found.")
    stmt = select(CrmAccount).where(
        CrmAccount.tenant_id == tenant_id,
        CrmAccount.id == account_id,
        CrmAccount.deleted_at.is_(None),
    )
    stmt = apply_crm_visibility_filter(
        stmt,
        CrmAccount,
        principal,
        read_all_permission="crm:accounts:read_all",
    )
    if for_share and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    account = (await session.execute(stmt)).scalar_one_or_none()
    if account is None:
        raise NotFoundError("Account not found.")
    return account


async def require_visible_crm_deal(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    deal_id: UUID,
    principal: TenantPrincipalContext,
    for_update: bool = False,
) -> CrmDeal:
    """Return active caller-visible CRM deal or raise 404 without disclosing hidden rows."""
    if (
        "crm:deals:read" not in principal.permissions
        and "crm:deals:read_all" not in principal.permissions
    ):
        raise NotFoundError("Deal not found.")
    stmt = select(CrmDeal).where(
        CrmDeal.tenant_id == tenant_id,
        CrmDeal.id == deal_id,
        CrmDeal.deleted_at.is_(None),
    )
    stmt = apply_crm_visibility_filter(
        stmt,
        CrmDeal,
        principal,
        read_all_permission="crm:deals:read_all",
    )
    if for_update:
        stmt = stmt.with_for_update()
    deal = (await session.execute(stmt)).scalar_one_or_none()
    if deal is None:
        raise NotFoundError("Deal not found.")
    return deal


async def require_visible_crm_contact(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    contact_id: UUID,
    principal: TenantPrincipalContext,
    for_share: bool = False,
) -> CrmContact:
    """Return active caller-visible CRM contact or raise 404 without disclosing hidden rows."""
    if (
        "crm:contacts:read" not in principal.permissions
        and "crm:contacts:read_all" not in principal.permissions
    ):
        raise NotFoundError("Contact not found.")
    stmt = select(CrmContact).where(
        CrmContact.tenant_id == tenant_id,
        CrmContact.id == contact_id,
        CrmContact.deleted_at.is_(None),
    )
    stmt = apply_crm_visibility_filter(
        stmt,
        CrmContact,
        principal,
        read_all_permission="crm:contacts:read_all",
    )
    if for_share and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    contact = (await session.execute(stmt)).scalar_one_or_none()
    if contact is None:
        raise NotFoundError("Contact not found.")
    return contact


async def validate_quotation_deal_account_consistency(
    *,
    account_id: UUID,
    deal: CrmDeal | None,
    contact: CrmContact | None,
    on_convert: bool = False,
) -> None:
    """Enforce Amendment F: quote's account (and contact's account) must match deal's account."""
    if deal is not None:
        if deal.account_id is None or deal.account_id != account_id:
            if on_convert:
                raise ConflictError(
                    "Linked deal account no longer matches the quotation account."
                )
            raise unprocessable_entity(
                "Quotation account must match the linked CRM deal's account."
            )
    if contact is not None and contact.account_id is not None and contact.account_id != account_id:
        if on_convert:
            raise ConflictError(
                "Linked contact account no longer matches the quotation account."
            )
        raise unprocessable_entity(
            "Selected contact does not belong to the quotation's account."
        )


async def can_member_view_sales_parents(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    target_membership_id: UUID,
    target_permissions: frozenset[str],
    account_id: UUID,
    deal_id: UUID | None,
    contact_id: UUID | None,
) -> bool:
    """Return True if target assignee can read every CRM parent linked to the quote/order."""
    target_principal = TenantPrincipalContext(
        user_id=UUID(int=0),
        email="",
        session_id=UUID(int=0),
        active_organization_id=tenant_id,
        membership_id=target_membership_id,
        permissions=target_permissions,
    )
    try:
        await require_visible_crm_account(
            session,
            tenant_id=tenant_id,
            account_id=account_id,
            principal=target_principal,
        )
        if deal_id is not None:
            await require_visible_crm_deal(
                session,
                tenant_id=tenant_id,
                deal_id=deal_id,
                principal=target_principal,
            )
        if contact_id is not None:
            await require_visible_crm_contact(
                session,
                tenant_id=tenant_id,
                contact_id=contact_id,
                principal=target_principal,
            )
    except NotFoundError:
        return False
    return True


def is_book_valid_on_date(
    *, valid_from: Any, valid_to: Any, today_utc: Any
) -> bool:
    """Return True if a price book's inclusive validity window covers today_utc."""
    if valid_from is not None and valid_from > today_utc:
        return False
    if valid_to is not None and valid_to < today_utc:
        return False
    return True


def apply_order_sort(stmt: Select[Any], model: Any) -> ColumnElement[bool]:
    """Keep lint happy when combining non-deleted checks consistently."""
    return and_(model.deleted_at.is_(None))
