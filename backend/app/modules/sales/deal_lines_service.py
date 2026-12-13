"""Service layer for Sub-Phase 2E CRM Deal Line Items and `crm_deals.amount` sync."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.models import CrmDeal, CrmPipelineStage
from app.modules.sales.common import (
    MAX_LINES_PER_DOCUMENT,
    MONEY_QUANT,
    apply_price_book_visibility_filter,
    compute_line_amounts,
    normalize_currency_or_422,
    require_visible_crm_account,
    require_visible_crm_deal,
    unprocessable_entity,
)
from app.modules.sales.models import SalesDealLine, SalesPriceBook, SalesProduct
from app.modules.sales.pricing import validate_and_price_line
from app.modules.sales.schemas import (
    DealLineCreate,
    DealLineMutationRead,
    DealLineRead,
    DealLinesCollectionRead,
    DealLineUpdate,
)


async def _load_deal_line_reads(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    deal_id: UUID,
) -> list[DealLineRead]:
    rows = (
        await session.execute(
            select(SalesDealLine, SalesProduct.sku, SalesProduct.name)
            .join(
                SalesProduct,
                (SalesProduct.tenant_id == SalesDealLine.tenant_id)
                & (SalesProduct.id == SalesDealLine.product_id),
            )
            .where(
                SalesDealLine.tenant_id == tenant_id,
                SalesDealLine.deal_id == deal_id,
                SalesDealLine.deleted_at.is_(None),
            )
            .order_by(SalesDealLine.line_number.asc(), SalesDealLine.id.asc())
        )
    ).all()
    return [
        DealLineRead(
            id=line.id,
            deal_id=line.deal_id,
            product_id=line.product_id,
            product_sku=sku,
            product_name=name,
            price_book_entry_id=line.price_book_entry_id,
            line_number=line.line_number,
            description=line.description,
            quantity=line.quantity,
            unit_price=line.unit_price,
            discount_pct=line.discount_pct,
            line_total=line.line_total,
            currency=line.currency,
            created_at=line.created_at,
            updated_at=line.updated_at,
        )
        for line, sku, name in rows
    ]


async def _lock_open_deal_and_verify_version(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    deal_id: UUID,
    expected_version: int,
) -> CrmDeal:
    tenant_id = principal.active_organization_id
    # Plain visibility check first (no lock leaked on unauthorized access)
    await require_visible_crm_deal(
        session,
        tenant_id=tenant_id,
        deal_id=deal_id,
        principal=principal,
        for_update=False,
    )
    deal = await require_visible_crm_deal(
        session,
        tenant_id=tenant_id,
        deal_id=deal_id,
        principal=principal,
        for_update=True,
    )
    stage = (
        await session.execute(
            select(CrmPipelineStage).where(
                CrmPipelineStage.tenant_id == tenant_id,
                CrmPipelineStage.id == deal.stage_id,
            )
        )
    ).scalar_one()
    if deal.closed_at is not None or stage.is_closed:
        raise ConflictError("Closed deals cannot edit line items; reopen the deal first.")
    if deal.version != expected_version:
        raise ConflictError("Deal was updated concurrently; refresh the deal and retry.")
    return deal


async def _recompute_deal_amount(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    deal: CrmDeal,
    actor_user_id: UUID,
) -> Decimal:
    active_lines = (
        await session.execute(
            select(SalesDealLine)
            .where(
                SalesDealLine.tenant_id == tenant_id,
                SalesDealLine.deal_id == deal.id,
                SalesDealLine.deleted_at.is_(None),
            )
            .order_by(SalesDealLine.line_number.asc(), SalesDealLine.id.asc())
        )
    ).scalars().all()
    total = sum((Decimal(line.line_total) for line in active_lines), Decimal("0.00"))
    deal.amount = total.quantize(MONEY_QUANT)
    deal.version += 1
    deal.updated_by = actor_user_id
    await session.flush()
    return deal.amount


async def _resolve_deal_account_for_pricing(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    deal: CrmDeal,
) -> UUID | None:
    if deal.account_id is None:
        return None
    await require_visible_crm_account(
        session,
        tenant_id=principal.active_organization_id,
        account_id=deal.account_id,
        principal=principal,
        for_share=True,
    )
    return deal.account_id


async def _lock_book_and_product_for_share(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    price_book_id: UUID | None,
    product_id: UUID,
) -> None:
    tenant_id = principal.active_organization_id
    if price_book_id is not None:
        book_stmt = select(SalesPriceBook.id).where(
            SalesPriceBook.tenant_id == tenant_id,
            SalesPriceBook.id == price_book_id,
            SalesPriceBook.deleted_at.is_(None),
        )
        book_stmt = apply_price_book_visibility_filter(book_stmt, SalesPriceBook, principal)
        if session.get_bind().dialect.name == "postgresql":
            book_stmt = book_stmt.with_for_update(read=True)
        if (await session.execute(book_stmt)).scalar_one_or_none() is None:
            raise NotFoundError("Price book not found.")

    prod_stmt = select(SalesProduct.id).where(
        SalesProduct.tenant_id == tenant_id,
        SalesProduct.id == product_id,
        SalesProduct.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        prod_stmt = prod_stmt.with_for_update(read=True)
    if (await session.execute(prod_stmt)).scalar_one_or_none() is None:
        raise NotFoundError("Product not found.")


async def list_deal_lines(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    deal_id: UUID,
) -> DealLinesCollectionRead:
    """List active line items on a visible CRM deal alongside synced deal metadata."""
    tenant_id = principal.active_organization_id
    deal = await require_visible_crm_deal(
        session,
        tenant_id=tenant_id,
        deal_id=deal_id,
        principal=principal,
    )
    items = await _load_deal_line_reads(session, tenant_id=tenant_id, deal_id=deal.id)
    return DealLinesCollectionRead(
        deal_id=deal.id,
        deal_version=deal.version,
        currency=deal.currency,
        deal_amount=deal.amount,
        items=items,
    )


async def add_deal_line(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    deal_id: UUID,
    payload: DealLineCreate,
    request: Request | None = None,
) -> DealLineMutationRead:
    """Add a product line to an open deal, enforce price policy, and sync crm_deals.amount."""
    tenant_id = principal.active_organization_id
    deal = await _lock_open_deal_and_verify_version(
        session,
        principal=principal,
        deal_id=deal_id,
        expected_version=payload.deal_expected_version,
    )

    if payload.currency is not None:
        req_ccy = normalize_currency_or_422(payload.currency)
        if req_ccy != deal.currency:
            raise unprocessable_entity(
                f"Line currency {req_ccy} must match deal currency {deal.currency}."
            )

    existing_lines = (
        await session.execute(
            select(SalesDealLine)
            .where(
                SalesDealLine.tenant_id == tenant_id,
                SalesDealLine.deal_id == deal.id,
                SalesDealLine.deleted_at.is_(None),
            )
            .order_by(SalesDealLine.line_number.asc(), SalesDealLine.id.asc())
        )
    ).scalars().all()
    if len(existing_lines) >= MAX_LINES_PER_DOCUMENT:
        raise unprocessable_entity(
            f"Deals cannot contain more than {MAX_LINES_PER_DOCUMENT} active line items."
        )

    account_id = await _resolve_deal_account_for_pricing(
        session, principal=principal, deal=deal
    )
    await _lock_book_and_product_for_share(
        session,
        principal=principal,
        price_book_id=payload.price_book_id,
        product_id=payload.product_id,
    )

    priced = await validate_and_price_line(
        session,
        tenant_id=tenant_id,
        principal=principal,
        product_id=payload.product_id,
        currency=deal.currency,
        quantity=payload.quantity,
        unit_price=payload.unit_price,
        discount_pct=payload.discount_pct,
        account_id=account_id,
        price_book_id=payload.price_book_id,
    )

    next_line_number = (existing_lines[-1].line_number + 1) if existing_lines else 1
    if next_line_number > MAX_LINES_PER_DOCUMENT:
        for idx, existing in enumerate(existing_lines, start=1):
            if existing.line_number != idx:
                existing.line_number = idx
        await session.flush()
        next_line_number = len(existing_lines) + 1

    desc = (
        payload.description.strip()
        if payload.description is not None and payload.description.strip()
        else None
    )
    line = SalesDealLine(
        tenant_id=tenant_id,
        deal_id=deal.id,
        product_id=priced.resolved.product_id,
        price_book_entry_id=priced.resolved.price_book_entry_id,
        line_number=next_line_number,
        description=desc,
        quantity=payload.quantity,
        unit_price=priced.unit_price,
        discount_pct=priced.discount_pct,
        line_total=priced.amounts.line_total,
        currency=deal.currency,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(line)
    await session.flush()
    new_amount = await _recompute_deal_amount(
        session, tenant_id=tenant_id, deal=deal, actor_user_id=principal.user_id
    )

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.deal_line.created",
        resource_type="sales_deal_line",
        resource_id=str(line.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "deal_id": str(deal.id),
            "product_id": str(line.product_id),
            "currency": line.currency,
            "line_total": str(line.line_total),
            "deal_amount": str(new_amount),
            "deal_version": deal.version,
        },
    )
    await session.refresh(line)
    return DealLineMutationRead(
        line=DealLineRead(
            id=line.id,
            deal_id=line.deal_id,
            product_id=line.product_id,
            product_sku=priced.resolved.sku,
            product_name=priced.resolved.name,
            price_book_entry_id=line.price_book_entry_id,
            line_number=line.line_number,
            description=line.description,
            quantity=line.quantity,
            unit_price=line.unit_price,
            discount_pct=line.discount_pct,
            line_total=line.line_total,
            currency=line.currency,
            created_at=line.created_at,
            updated_at=line.updated_at,
        ),
        deal_id=deal.id,
        deal_version=deal.version,
        currency=deal.currency,
        deal_amount=new_amount,
    )


async def update_deal_line(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    deal_id: UUID,
    line_id: UUID,
    payload: DealLineUpdate,
    request: Request | None = None,
) -> DealLineMutationRead:
    """Update a deal line item; re-price only when pricing inputs actually change (Amendment A)."""
    tenant_id = principal.active_organization_id
    deal = await _lock_open_deal_and_verify_version(
        session,
        principal=principal,
        deal_id=deal_id,
        expected_version=payload.deal_expected_version,
    )

    line = (
        await session.execute(
            select(SalesDealLine)
            .where(
                SalesDealLine.tenant_id == tenant_id,
                SalesDealLine.deal_id == deal.id,
                SalesDealLine.id == line_id,
                SalesDealLine.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if line is None:
        raise NotFoundError("Deal line not found.")

    fields_set = payload.model_fields_set
    changed_fields: list[str] = []
    if "description" in fields_set:
        new_desc = (
            payload.description.strip()
            if payload.description is not None and payload.description.strip()
            else None
        )
        if new_desc != line.description:
            line.description = new_desc
            changed_fields.append("description")

    pricing_fields = {"product_id", "price_book_id", "quantity", "unit_price", "discount_pct"}
    if pricing_fields.intersection(fields_set):
        target_product_id = (
            payload.product_id if payload.product_id is not None else line.product_id
        )
        target_qty = payload.quantity if payload.quantity is not None else Decimal(line.quantity)
        target_discount = (
            payload.discount_pct
            if payload.discount_pct is not None
            else Decimal(line.discount_pct)
        )
        explicit_book_id = payload.price_book_id if "price_book_id" in fields_set else None
        if "unit_price" in fields_set and payload.unit_price is not None:
            target_unit_price: Decimal | None = payload.unit_price
        elif (
            target_product_id == line.product_id
            and "price_book_id" not in fields_set
            and target_qty == Decimal(line.quantity)
        ):
            target_unit_price = Decimal(line.unit_price)
        else:
            target_unit_price = None

        account_id = await _resolve_deal_account_for_pricing(
            session, principal=principal, deal=deal
        )
        await _lock_book_and_product_for_share(
            session,
            principal=principal,
            price_book_id=explicit_book_id,
            product_id=target_product_id,
        )
        priced = await validate_and_price_line(
            session,
            tenant_id=tenant_id,
            principal=principal,
            product_id=target_product_id,
            currency=deal.currency,
            quantity=target_qty,
            unit_price=target_unit_price,
            discount_pct=target_discount,
            account_id=account_id,
            price_book_id=explicit_book_id,
        )
        line.product_id = priced.resolved.product_id
        line.price_book_entry_id = priced.resolved.price_book_entry_id
        line.quantity = target_qty
        line.unit_price = priced.unit_price
        line.discount_pct = priced.discount_pct
        line.line_total = priced.amounts.line_total
        changed_fields.extend(sorted(pricing_fields.intersection(fields_set)))
        sku: str | None = priced.resolved.sku
        prod_name: str | None = priced.resolved.name
    else:
        # Ensure line_total invariant without re-pricing existing line snapshot
        recomputed = compute_line_amounts(
            quantity=Decimal(line.quantity),
            unit_price=Decimal(line.unit_price),
            discount_pct=Decimal(line.discount_pct),
        )
        line.line_total = recomputed.line_total
        prod_row = (
            await session.execute(
                select(SalesProduct.sku, SalesProduct.name).where(
                    SalesProduct.tenant_id == tenant_id,
                    SalesProduct.id == line.product_id,
                )
            )
        ).one_or_none()
        sku = prod_row[0] if prod_row else None
        prod_name = prod_row[1] if prod_row else None

    line.updated_by = principal.user_id
    await session.flush()
    new_amount = await _recompute_deal_amount(
        session, tenant_id=tenant_id, deal=deal, actor_user_id=principal.user_id
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.deal_line.updated",
        resource_type="sales_deal_line",
        resource_id=str(line.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "deal_id": str(deal.id),
            "changed_fields": changed_fields,
            "currency": line.currency,
            "line_total": str(line.line_total),
            "deal_amount": str(new_amount),
            "deal_version": deal.version,
        },
    )
    await session.refresh(line)
    return DealLineMutationRead(
        line=DealLineRead(
            id=line.id,
            deal_id=line.deal_id,
            product_id=line.product_id,
            product_sku=sku,
            product_name=prod_name,
            price_book_entry_id=line.price_book_entry_id,
            line_number=line.line_number,
            description=line.description,
            quantity=line.quantity,
            unit_price=line.unit_price,
            discount_pct=line.discount_pct,
            line_total=line.line_total,
            currency=line.currency,
            created_at=line.created_at,
            updated_at=line.updated_at,
        ),
        deal_id=deal.id,
        deal_version=deal.version,
        currency=deal.currency,
        deal_amount=new_amount,
    )


async def delete_deal_line(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    deal_id: UUID,
    line_id: UUID,
    deal_expected_version: int,
    request: Request | None = None,
) -> DealLinesCollectionRead:
    """Soft-delete a deal line, compact line_numbers, and resync crm_deals.amount."""
    tenant_id = principal.active_organization_id
    deal = await _lock_open_deal_and_verify_version(
        session,
        principal=principal,
        deal_id=deal_id,
        expected_version=deal_expected_version,
    )

    line = (
        await session.execute(
            select(SalesDealLine)
            .where(
                SalesDealLine.tenant_id == tenant_id,
                SalesDealLine.deal_id == deal.id,
                SalesDealLine.id == line_id,
                SalesDealLine.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if line is None:
        raise NotFoundError("Deal line not found.")

    line.deleted_at = datetime.now(UTC)
    line.updated_by = principal.user_id
    await session.flush()

    remaining = (
        await session.execute(
            select(SalesDealLine)
            .where(
                SalesDealLine.tenant_id == tenant_id,
                SalesDealLine.deal_id == deal.id,
                SalesDealLine.deleted_at.is_(None),
            )
            .order_by(SalesDealLine.line_number.asc(), SalesDealLine.id.asc())
        )
    ).scalars().all()
    for idx, rem in enumerate(remaining, start=1):
        if rem.line_number != idx:
            rem.line_number = idx

    new_amount = await _recompute_deal_amount(
        session, tenant_id=tenant_id, deal=deal, actor_user_id=principal.user_id
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.deal_line.deleted",
        resource_type="sales_deal_line",
        resource_id=str(line.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "deal_id": str(deal.id),
            "currency": line.currency,
            "deal_amount": str(new_amount),
            "deal_version": deal.version,
        },
    )
    items = await _load_deal_line_reads(session, tenant_id=tenant_id, deal_id=deal.id)
    return DealLinesCollectionRead(
        deal_id=deal.id,
        deal_version=deal.version,
        currency=deal.currency,
        deal_amount=new_amount,
        items=items,
    )
