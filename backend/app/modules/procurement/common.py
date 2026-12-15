"""Shared numeric bounds, money arithmetic, locks, and visibility helpers for Procurement 3B."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from app.core.exceptions import (
    AppError,
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.common import EXPORT_MAX_ROWS, render_csv_rows
from app.modules.crm.schemas import validate_iso_currency
from app.modules.inventory.models import InvWarehouse
from app.modules.organizations.models import OrganizationSetting
from app.modules.procurement.models import (
    ProcPurchaseOrder,
    ProcRequisition,
    ProcSupplier,
)
from app.modules.sales.models import SalesProduct
from app.modules.users.models import OrganizationMembership, User, UserProfile
from sqlalchemy import Select, and_, exists, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

MAX_LINES_PER_DOCUMENT = 200
MAX_PROC_QUANTITY = Decimal("1000000.0000")
MAX_PROC_UNIT_COST = Decimal("9999999.9999")
MAX_DISCOUNT_PCT = Decimal("100.00")
MAX_TOLERANCE_PCT = Decimal("100.00")
MAX_MONEY_TOTAL = Decimal("9999999999999999.99")

QTY_QUANT = Decimal("0.0001")
COST_QUANT = Decimal("0.0001")
PCT_QUANT = Decimal("0.01")
MONEY_QUANT = Decimal("0.01")

__all__ = [
    "COST_QUANT",
    "EXPORT_MAX_ROWS",
    "MAX_DISCOUNT_PCT",
    "MAX_LINES_PER_DOCUMENT",
    "MAX_MONEY_TOTAL",
    "MAX_PROC_QUANTITY",
    "MAX_PROC_UNIT_COST",
    "MAX_TOLERANCE_PCT",
    "MONEY_QUANT",
    "PCT_QUANT",
    "QTY_QUANT",
    "LineAmounts",
    "DocumentTotals",
    "apply_po_visibility_filter",
    "apply_pr_visibility_filter",
    "compute_document_totals",
    "compute_line_amounts",
    "compute_max_receivable",
    "get_procurement_org_policy",
    "load_membership_display_names",
    "lock_active_products_for_share",
    "lock_active_suppliers_for_share",
    "lock_active_warehouse_for_share",
    "normalize_country_code_or_422",
    "normalize_currency_or_422",
    "quantize_cost",
    "quantize_money",
    "quantize_pct",
    "quantize_qty",
    "render_csv_rows",
    "require_idempotency_key",
    "require_permission_code",
    "require_visible_po",
    "require_visible_pr",
    "unprocessable_entity",
]


@dataclass(frozen=True, slots=True)
class LineAmounts:
    """Exact pre-tax monetary calculation for one procurement line."""

    gross: Decimal
    line_discount: Decimal
    line_total: Decimal


@dataclass(frozen=True, slots=True)
class DocumentTotals:
    """Exact summed pre-tax totals for a procurement document."""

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


def require_idempotency_key(idempotency_key: str | None) -> str:
    """Require a non-blank Idempotency-Key header or raise 400 Bad Request."""
    if not idempotency_key or not idempotency_key.strip():
        raise BadRequestError("Idempotency-Key header is required.")
    return idempotency_key.strip()


def require_permission_code(principal: TenantPrincipalContext, permission_code: str) -> None:
    """Ensure the principal holds a required permission code."""
    if permission_code not in principal.permissions:
        raise ForbiddenError(f"Missing required permission: {permission_code}")


def quantize_qty(value: Decimal) -> Decimal:
    """Quantize a quantity to 4 decimal places using ROUND_HALF_UP."""
    return Decimal(value).quantize(QTY_QUANT, rounding=ROUND_HALF_UP)


def quantize_cost(value: Decimal) -> Decimal:
    """Quantize a unit cost to 4 decimal places using ROUND_HALF_UP."""
    return Decimal(value).quantize(COST_QUANT, rounding=ROUND_HALF_UP)


def quantize_pct(value: Decimal) -> Decimal:
    """Quantize a percentage to 2 decimal places using ROUND_HALF_UP."""
    return Decimal(value).quantize(PCT_QUANT, rounding=ROUND_HALF_UP)


def quantize_money(value: Decimal) -> Decimal:
    """Quantize a monetary amount to 2 decimal places using ROUND_HALF_UP."""
    return Decimal(value).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def compute_max_receivable(quantity: Decimal, tolerance_pct: Decimal) -> Decimal:
    """Compute exact 4-decimal max receivable quantity matching DB CHECK expression."""
    qty_q = quantize_qty(quantity)
    tol_q = quantize_pct(tolerance_pct)
    factor = Decimal("1") + (tol_q / Decimal("100"))
    return (qty_q * factor).quantize(QTY_QUANT, rounding=ROUND_HALF_UP)


def normalize_currency_or_422(value: str) -> str:
    """Normalize and validate an ISO 4217 currency code, raising HTTP 422 on failure."""
    try:
        normalized = validate_iso_currency(value)
    except ValueError as exc:
        raise unprocessable_entity(str(exc)) from exc
    if normalized is None:
        raise unprocessable_entity("Currency is required.")
    return normalized


def normalize_country_code_or_422(value: str | None) -> str | None:
    """Normalize optional 2-letter ISO 3166-1 alpha-2 country code."""
    if value is None:
        return None
    cleaned = value.strip().upper()
    if not cleaned:
        return None
    if len(cleaned) != 2 or not cleaned.isalpha():
        raise unprocessable_entity("Country code must be a 2-letter ISO code.")
    return cleaned


def compute_line_amounts(
    *,
    quantity: Decimal,
    unit_cost: Decimal,
    discount_pct: Decimal = Decimal("0.00"),
) -> LineAmounts:
    """Compute pre-tax line gross, discount, and line_total with strict bounds."""
    qty = Decimal(quantity)
    cost = Decimal(unit_cost)
    disc = Decimal(discount_pct)

    if qty <= Decimal("0") or qty > MAX_PROC_QUANTITY:
        raise unprocessable_entity(
            f"Quantity must be greater than 0 and at most {MAX_PROC_QUANTITY}."
        )
    if cost < Decimal("0") or cost > MAX_PROC_UNIT_COST:
        raise unprocessable_entity(f"Unit cost must be between 0 and {MAX_PROC_UNIT_COST}.")
    if disc < Decimal("0") or disc > MAX_DISCOUNT_PCT:
        raise unprocessable_entity("Discount percentage must be between 0 and 100.")

    qty_q = quantize_qty(qty)
    cost_q = quantize_cost(cost)
    disc_q = quantize_pct(disc)

    gross = quantize_money(qty_q * cost_q)
    line_discount = quantize_money(gross * disc_q / Decimal("100"))
    line_total = gross - line_discount

    if gross > MAX_MONEY_TOTAL or line_total < Decimal("0") or line_total > MAX_MONEY_TOTAL:
        raise unprocessable_entity("Computed line amount exceeds supported numeric bounds.")

    return LineAmounts(gross=gross, line_discount=line_discount, line_total=line_total)


def compute_document_totals(lines: Sequence[LineAmounts]) -> DocumentTotals:
    """Sum line amounts into header subtotal, discount_total, and grand_total."""
    if len(lines) > MAX_LINES_PER_DOCUMENT:
        raise unprocessable_entity(
            f"Documents cannot contain more than {MAX_LINES_PER_DOCUMENT} line items."
        )

    subtotal = Decimal("0.00")
    discount_total = Decimal("0.00")
    for line in lines:
        subtotal += line.gross
        discount_total += line.line_discount

    subtotal = quantize_money(subtotal)
    discount_total = quantize_money(discount_total)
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


async def get_procurement_org_policy(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    for_share: bool = True,
) -> tuple[bool, Decimal, str]:
    """Return `(allow_self_approval_procurement, default_over_receipt_tolerance_pct, currency)`."""
    stmt = select(OrganizationSetting).where(OrganizationSetting.tenant_id == tenant_id)
    if for_share and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        return False, Decimal("0.00"), "USD"
    return (
        bool(row.allow_self_approval_procurement),
        quantize_pct(row.default_over_receipt_tolerance_pct),
        row.default_currency.upper(),
    )


async def load_membership_display_names(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    membership_ids: Sequence[UUID | None],
) -> dict[UUID, str]:
    """Resolve membership IDs to display names (`full_name` fallback `email`)."""
    unique_ids = sorted({mid for mid in membership_ids if mid is not None}, key=str)
    if not unique_ids:
        return {}
    rows = (
        await session.execute(
            select(OrganizationMembership.id, UserProfile.full_name, User.email)
            .join(User, User.id == OrganizationMembership.user_id)
            .outerjoin(UserProfile, UserProfile.user_id == User.id)
            .where(
                OrganizationMembership.tenant_id == tenant_id,
                OrganizationMembership.id.in_(unique_ids),
            )
        )
    ).all()
    result: dict[UUID, str] = {}
    for mid, full_name, email in rows:
        label = (full_name or "").strip() or (email or "").strip() or str(mid)
        result[mid] = label
    return result


async def lock_active_suppliers_for_share(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    supplier_ids: Sequence[UUID],
    allow_inactive: bool = False,
) -> dict[UUID, ProcSupplier]:
    """Lock distinct suppliers in ascending ID order and verify existence/active status."""
    unique_ids = sorted(set(supplier_ids), key=str)
    if not unique_ids:
        return {}
    stmt = (
        select(ProcSupplier)
        .where(
            ProcSupplier.tenant_id == tenant_id,
            ProcSupplier.id.in_(unique_ids),
            ProcSupplier.deleted_at.is_(None),
        )
        .order_by(ProcSupplier.id.asc())
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    rows = list((await session.execute(stmt)).scalars().all())
    by_id = {row.id: row for row in rows}
    if len(by_id) != len(unique_ids):
        raise NotFoundError("Supplier not found.")
    if not allow_inactive:
        for sid in unique_ids:
            sup = by_id[sid]
            if not sup.is_active:
                raise ConflictError(f"Supplier '{sup.code}' is inactive.")
    return by_id


async def lock_active_warehouse_for_share(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    warehouse_id: UUID,
    allow_inactive: bool = False,
) -> InvWarehouse:
    """Lock target warehouse FOR SHARE and verify it exists and is active."""
    stmt = select(InvWarehouse).where(
        InvWarehouse.tenant_id == tenant_id,
        InvWarehouse.id == warehouse_id,
        InvWarehouse.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    wh = (await session.execute(stmt)).scalar_one_or_none()
    if wh is None:
        raise NotFoundError("Warehouse not found.")
    if not allow_inactive and not wh.is_active:
        raise ConflictError(f"Warehouse '{wh.code}' is inactive.")
    return wh


async def lock_active_products_for_share(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    product_ids: Sequence[UUID],
    allow_inactive: bool = False,
) -> dict[UUID, SalesProduct]:
    """Lock distinct catalog products in ascending ID order (supports good and service)."""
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
    if not allow_inactive:
        for pid in unique_ids:
            prod = by_id[pid]
            if not prod.is_active:
                raise ConflictError(f"Product '{prod.sku}' is inactive.")
    return by_id


def apply_pr_visibility_filter(
    stmt: Select[Any],
    principal: TenantPrincipalContext,
) -> Select[Any]:
    """Scope purchase requisition queries to own vs read_all."""
    if "procurement:requisitions:read_all" in principal.permissions:
        return stmt
    if "procurement:requisitions:read" not in principal.permissions:
        return stmt.where(literal(False))
    return stmt.where(ProcRequisition.requester_membership_id == principal.membership_id)


def apply_po_visibility_filter(
    stmt: Select[Any],
    principal: TenantPrincipalContext,
) -> Select[Any]:
    """Scope purchase order queries to own vs read_all."""
    if "procurement:orders:read_all" in principal.permissions:
        return stmt
    if "procurement:orders:read" not in principal.permissions:
        return stmt.where(literal(False))
    return stmt.where(ProcPurchaseOrder.creator_membership_id == principal.membership_id)


def visible_po_exists_expr(
    child_model: Any,
    principal: TenantPrincipalContext,
) -> Any:
    """Build correlated EXISTS predicate restricting child records to visible parent POs."""
    po_stmt = select(literal(1)).where(
        ProcPurchaseOrder.tenant_id == child_model.tenant_id,
        ProcPurchaseOrder.id == child_model.purchase_order_id,
        ProcPurchaseOrder.deleted_at.is_(None),
    )
    po_stmt = apply_po_visibility_filter(po_stmt, principal)
    return exists(po_stmt)


async def require_visible_pr(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    pr_id: UUID,
    for_update: bool = False,
    allow_read_all_bypass: bool = False,
) -> ProcRequisition:
    """Return active caller-visible PR or raise 404 without disclosing hidden records."""
    stmt = select(ProcRequisition).where(
        ProcRequisition.tenant_id == principal.active_organization_id,
        ProcRequisition.id == pr_id,
        ProcRequisition.deleted_at.is_(None),
    )
    if not allow_read_all_bypass:
        stmt = apply_pr_visibility_filter(stmt, principal)
    if for_update:
        stmt = stmt.with_for_update()
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Purchase requisition not found.")
    return row


async def require_visible_po(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    po_id: UUID,
    for_update: bool = False,
    allow_read_all_bypass: bool = False,
) -> ProcPurchaseOrder:
    """Return active caller-visible PO or raise 404 without disclosing hidden records."""
    stmt = select(ProcPurchaseOrder).where(
        ProcPurchaseOrder.tenant_id == principal.active_organization_id,
        ProcPurchaseOrder.id == po_id,
        ProcPurchaseOrder.deleted_at.is_(None),
    )
    if not allow_read_all_bypass:
        stmt = apply_po_visibility_filter(stmt, principal)
    if for_update:
        stmt = stmt.with_for_update()
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Purchase order not found.")
    return row


def is_pr_visible_to_principal(pr: ProcRequisition, principal: TenantPrincipalContext) -> bool:
    """Check in-memory visibility for a locked PR row."""
    if pr.deleted_at is not None:
        return False
    if "procurement:requisitions:read_all" in principal.permissions:
        return True
    return (
        "procurement:requisitions:read" in principal.permissions
        and pr.requester_membership_id == principal.membership_id
    )


def is_po_visible_to_principal(po: ProcPurchaseOrder, principal: TenantPrincipalContext) -> bool:
    """Check in-memory visibility for a locked PO row."""
    if po.deleted_at is not None:
        return False
    if "procurement:orders:read_all" in principal.permissions:
        return True
    return (
        "procurement:orders:read" in principal.permissions
        and po.creator_membership_id == principal.membership_id
    )


def require_visible_po_or_404(
    po: ProcPurchaseOrder | None, principal: TenantPrincipalContext
) -> ProcPurchaseOrder:
    """Verify locked PO is active and visible, raising identical 404 otherwise."""
    if po is None or not is_po_visible_to_principal(po, principal):
        raise NotFoundError("Purchase order not found.")
    return po


def require_visible_pr_or_404(
    pr: ProcRequisition | None, principal: TenantPrincipalContext
) -> ProcRequisition:
    """Verify locked PR is active and visible, raising identical 404 otherwise."""
    if pr is None or not is_pr_visible_to_principal(pr, principal):
        raise NotFoundError("Purchase requisition not found.")
    return pr


def visible_pr_scope_ok(principal: TenantPrincipalContext) -> bool:
    """Return True if principal has any PR read capability."""
    return (
        "procurement:requisitions:read" in principal.permissions
        or "procurement:requisitions:read_all" in principal.permissions
    )


def visible_po_scope_ok(principal: TenantPrincipalContext) -> bool:
    """Return True if principal has any PO read capability."""
    return (
        "procurement:orders:read" in principal.permissions
        or "procurement:orders:read_all" in principal.permissions
    )


def check_pr_action_visibility(
    pr: ProcRequisition, principal: TenantPrincipalContext, *, action_perm: str
) -> None:
    """Enforce action permission and PR visibility for 3B workflows."""
    require_permission_code(principal, action_perm)
    if action_perm in (
        "procurement:requisitions:approve",
        "procurement:requisitions:reject",
        "procurement:requisitions:convert",
    ):
        # Approvers/rejecters/converters need read_all or own-record access.
        if (
            "procurement:requisitions:read_all" not in principal.permissions
            and pr.requester_membership_id != principal.membership_id
        ):
            raise NotFoundError("Purchase requisition not found.")
    elif (
        "procurement:requisitions:read_all" not in principal.permissions
        and pr.requester_membership_id != principal.membership_id
    ):
        raise NotFoundError("Purchase requisition not found.")


def check_po_action_visibility(
    po: ProcPurchaseOrder, principal: TenantPrincipalContext, *, action_perm: str
) -> None:
    """Enforce action permission and PO visibility."""
    require_permission_code(principal, action_perm)
    if (
        "procurement:orders:read_all" not in principal.permissions
        and po.creator_membership_id != principal.membership_id
    ):
        raise NotFoundError("Purchase order not found.")
    _ = and_
