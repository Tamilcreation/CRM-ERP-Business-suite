"""Service layer for Sub-Phase 2E Sales Orders and Phase 3 Inventory/Finance handoffs."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import set_tenant_context
from app.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.common import (
    default_org_currency,
    escape_like_pattern,
    validate_active_membership,
)
from app.modules.crm.models import CrmContact, CrmDeal
from app.modules.rbac.service import get_membership_effective_permissions
from app.modules.sales.common import (
    MAX_LINES_PER_DOCUMENT,
    LineAmounts,
    apply_sales_document_visibility_filter,
    can_member_view_sales_parents,
    compute_document_totals,
    compute_line_amounts,
    require_visible_crm_account,
    require_visible_crm_contact,
    require_visible_crm_deal,
    unprocessable_entity,
    validate_quotation_deal_account_consistency,
)
from app.modules.sales.events import (
    SalesOrderCancelledEvent,
    SalesOrderConfirmedEvent,
    emit_sales_domain_event,
)
from app.modules.sales.models import (
    FulfillmentStatus,
    InvoicingStatus,
    ProductType,
    QuotationStatus,
    SalesOrder,
    SalesOrderLine,
    SalesOrderStatus,
    SalesProduct,
    SalesQuotationLine,
    SalesQuotationVersion,
    SequenceDocType,
)
from app.modules.sales.numbering import allocate_document_number
from app.modules.sales.pricing import validate_and_price_line
from app.modules.sales.quotations_service import (
    _lock_products_for_share,
    _lock_visible_price_book_for_share,
    _visible_quotation,
)
from app.modules.sales.schemas import (
    QuotationConvertToOrderRequest,
    SalesOrderCreate,
    SalesOrderDetailRead,
    SalesOrderInvoiceHandoffRead,
    SalesOrderLineInput,
    SalesOrderLineRead,
    SalesOrderLineUpdate,
    SalesOrderRead,
    SalesOrderUpdate,
)


@dataclass(frozen=True, slots=True)
class ConfirmedFulfillmentLine:
    """Confirmed good-type order line exposed to Phase 3 Inventory reservation."""

    order_line_id: UUID
    product_id: UUID | None
    sku_snapshot: str | None
    name_snapshot: str
    unit_of_measure: str
    quantity: Decimal


def _order_line_amounts(line: SalesOrderLine) -> LineAmounts:
    return compute_line_amounts(
        quantity=Decimal(line.quantity),
        unit_price=Decimal(line.unit_price),
        discount_pct=Decimal(line.discount_pct),
    )


async def _load_order_detail(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    order: SalesOrder,
) -> SalesOrderDetailRead:
    await session.refresh(order)
    lines = (
        await session.execute(
            select(SalesOrderLine)
            .where(
                SalesOrderLine.tenant_id == tenant_id,
                SalesOrderLine.order_id == order.id,
            )
            .order_by(SalesOrderLine.line_number.asc(), SalesOrderLine.id.asc())
        )
    ).scalars().all()
    return SalesOrderDetailRead(
        id=order.id,
        order_number=order.order_number,
        quotation_id=order.quotation_id,
        quotation_version_id=order.quotation_version_id,
        deal_id=order.deal_id,
        account_id=order.account_id,
        contact_id=order.contact_id,
        owner_membership_id=order.owner_membership_id,
        status=order.status,
        invoicing_status=order.invoicing_status,
        fulfillment_status=order.fulfillment_status,
        currency=order.currency,
        subtotal_amount=order.subtotal_amount,
        discount_total=order.discount_total,
        grand_total=order.grand_total,
        confirmed_at=order.confirmed_at,
        confirmed_by_membership_id=order.confirmed_by_membership_id,
        invoicing_handoff_at=order.invoicing_handoff_at,
        external_invoice_ref=order.external_invoice_ref,
        notes=order.notes,
        version=order.version,
        created_at=order.created_at,
        updated_at=order.updated_at,
        lines=[SalesOrderLineRead.model_validate(line) for line in lines],
    )


async def _visible_order(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    order_id: UUID,
    for_update: bool = False,
) -> SalesOrder:
    stmt = select(SalesOrder).where(
        SalesOrder.tenant_id == principal.active_organization_id,
        SalesOrder.id == order_id,
        SalesOrder.deleted_at.is_(None),
    )
    stmt = apply_sales_document_visibility_filter(
        stmt,
        SalesOrder,
        principal,
        read_all_permission="sales:orders:read_all",
    )
    if for_update:
        stmt = stmt.with_for_update()
    order = (await session.execute(stmt)).scalar_one_or_none()
    if order is None:
        raise NotFoundError("Sales order not found.")
    return order


async def _resolve_new_order_owner(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    requested_owner_id: UUID | None,
    account_id: UUID,
    deal_id: UUID | None,
    contact_id: UUID | None,
) -> UUID:
    if requested_owner_id is None or requested_owner_id == principal.membership_id:
        return principal.membership_id
    if "sales:orders:assign" not in principal.permissions:
        raise ForbiddenError(
            "Assigning a sales order to another owner requires sales:orders:assign."
        )
    tenant_id = principal.active_organization_id
    await validate_active_membership(
        session, tenant_id=tenant_id, membership_id=requested_owner_id
    )
    _, target_perms = await get_membership_effective_permissions(
        session, tenant_id=tenant_id, membership_id=requested_owner_id
    )
    if not await can_member_view_sales_parents(
        session,
        tenant_id=tenant_id,
        target_membership_id=requested_owner_id,
        target_permissions=frozenset(target_perms),
        account_id=account_id,
        deal_id=deal_id,
        contact_id=contact_id,
    ):
        raise BadRequestError("Target owner cannot access one or more linked CRM records.")
    return requested_owner_id


async def _recompute_order_totals(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    order: SalesOrder,
) -> list[SalesOrderLine]:
    lines = list(
        (
            await session.execute(
                select(SalesOrderLine)
                .where(
                    SalesOrderLine.tenant_id == tenant_id,
                    SalesOrderLine.order_id == order.id,
                )
                .order_by(SalesOrderLine.line_number.asc(), SalesOrderLine.id.asc())
            )
        )
        .scalars()
        .all()
    )
    totals = compute_document_totals([_order_line_amounts(ln) for ln in lines])
    order.subtotal_amount = totals.subtotal_amount
    order.discount_total = totals.discount_total
    order.grand_total = totals.grand_total
    return lines


async def convert_quotation_to_order(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    quotation_id: UUID,
    payload: QuotationConvertToOrderRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> SalesOrderDetailRead:
    """Convert an accepted quotation into a draft sales order without re-pricing snapshots."""
    if not idempotency_key or not idempotency_key.strip():
        raise BadRequestError("Idempotency-Key header is required.")

    tenant_id = principal.active_organization_id
    visible_quote = await _visible_quotation(
        session, principal=principal, quotation_id=quotation_id
    )
    owner_membership_id = await _resolve_new_order_owner(
        session,
        principal=principal,
        requested_owner_id=payload.owner_membership_id,
        account_id=visible_quote.account_id,
        deal_id=visible_quote.deal_id,
        contact_id=visible_quote.contact_id,
    )

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"sales.quotations.convert:{quotation_id}",
        raw_key=idempotency_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        return SalesOrderDetailRead.model_validate(replay.body)

    # Lock CRM parents first if referenced (parent-first order, no lock upgrades), then quotation
    deal_obj: CrmDeal | None = None
    if visible_quote.deal_id is not None:
        deal_obj = await require_visible_crm_deal(
            session,
            tenant_id=tenant_id,
            deal_id=visible_quote.deal_id,
            principal=principal,
        )
        if session.get_bind().dialect.name == "postgresql":
            await session.execute(
                select(CrmDeal.id)
                .where(CrmDeal.tenant_id == tenant_id, CrmDeal.id == deal_obj.id)
                .with_for_update(read=True)
            )
    await require_visible_crm_account(
        session,
        tenant_id=tenant_id,
        account_id=visible_quote.account_id,
        principal=principal,
        for_share=True,
    )
    contact_obj: CrmContact | None = None
    if visible_quote.contact_id is not None:
        contact_obj = await require_visible_crm_contact(
            session,
            tenant_id=tenant_id,
            contact_id=visible_quote.contact_id,
            principal=principal,
            for_share=True,
        )

    quote = await _visible_quotation(
        session, principal=principal, quotation_id=quotation_id, for_update=True
    )
    if quote.version != payload.expected_version:
        raise ConflictError("Quotation was updated concurrently; refresh and retry.")
    if quote.status != QuotationStatus.ACCEPTED.value:
        raise ConflictError("Only accepted quotations can be converted to a sales order.")

    # Re-check Amendment F deal/account consistency on conversion (409 if diverged in CRM)
    await validate_quotation_deal_account_consistency(
        account_id=quote.account_id,
        deal=deal_obj,
        contact=contact_obj,
        on_convert=True,
    )

    existing_active = (
        await session.execute(
            select(SalesOrder.id).where(
                SalesOrder.tenant_id == tenant_id,
                SalesOrder.quotation_id == quote.id,
                SalesOrder.status != SalesOrderStatus.CANCELLED.value,
                SalesOrder.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if existing_active is not None:
        raise ConflictError("An active sales order already exists for this quotation.")

    accepted_ver = (
        await session.execute(
            select(SalesQuotationVersion).where(
                SalesQuotationVersion.tenant_id == tenant_id,
                SalesQuotationVersion.quotation_id == quote.id,
                SalesQuotationVersion.version_number == quote.current_version_number,
            )
        )
    ).scalar_one()
    q_lines = (
        await session.execute(
            select(SalesQuotationLine)
            .where(
                SalesQuotationLine.tenant_id == tenant_id,
                SalesQuotationLine.quotation_version_id == accepted_ver.id,
            )
            .order_by(SalesQuotationLine.line_number.asc(), SalesQuotationLine.id.asc())
        )
    ).scalars().all()

    # Allocate SO number LAST
    order_number = await allocate_document_number(
        session,
        tenant_id=tenant_id,
        doc_type=SequenceDocType.SALES_ORDER,
    )

    notes_val = (
        payload.notes.strip()
        if payload.notes is not None and payload.notes.strip()
        else quote.notes
    )
    order = SalesOrder(
        tenant_id=tenant_id,
        order_number=order_number,
        quotation_id=quote.id,
        quotation_version_id=accepted_ver.id,
        deal_id=quote.deal_id,
        account_id=quote.account_id,
        contact_id=quote.contact_id,
        owner_membership_id=owner_membership_id,
        status=SalesOrderStatus.DRAFT.value,
        invoicing_status=InvoicingStatus.NOT_READY.value,
        fulfillment_status=FulfillmentStatus.PENDING.value,
        currency=quote.currency,
        subtotal_amount=accepted_ver.subtotal_amount,
        discount_total=accepted_ver.discount_total,
        grand_total=accepted_ver.grand_total,
        notes=notes_val,
        version=1,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(order)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError("An active sales order already exists for this quotation.") from exc

    # Amendment A: copy accepted quotation lines verbatim without re-pricing or active checks
    for q_ln in q_lines:
        session.add(
            SalesOrderLine(
                tenant_id=tenant_id,
                order_id=order.id,
                quotation_line_id=q_ln.id,
                product_id=q_ln.product_id,
                price_book_entry_id=q_ln.price_book_entry_id,
                line_number=q_ln.line_number,
                sku_snapshot=q_ln.sku_snapshot,
                name_snapshot=q_ln.name_snapshot,
                description_snapshot=q_ln.description_snapshot,
                unit_of_measure=q_ln.unit_of_measure,
                quantity=q_ln.quantity,
                unit_price=q_ln.unit_price,
                discount_pct=q_ln.discount_pct,
                line_total=q_ln.line_total,
                currency=q_ln.currency,
            )
        )
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.quotation.converted_to_order",
        resource_type="sales_quotation",
        resource_id=str(quote.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "quote_number": quote.quote_number,
            "order_id": str(order.id),
            "order_number": order.order_number,
            "grand_total": str(order.grand_total),
        },
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.order.created",
        resource_type="sales_order",
        resource_id=str(order.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "order_number": order.order_number,
            "quotation_id": str(quote.id),
            "currency": order.currency,
            "grand_total": str(order.grand_total),
        },
    )
    detail = await _load_order_detail(session, tenant_id=tenant_id, order=order)
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=201,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def list_orders(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    status_filter: SalesOrderStatus | None = None,
    invoicing_status: InvoicingStatus | None = None,
    fulfillment_status: FulfillmentStatus | None = None,
    account_id: UUID | None = None,
    deal_id: UUID | None = None,
    quotation_id: UUID | None = None,
    owner_membership_id: UUID | None = None,
    unassigned: bool = False,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[SalesOrderRead], int]:
    """List sales orders scoped by CRM parent visibility and own vs read_all permissions."""
    if unassigned and owner_membership_id is not None:
        raise BadRequestError("Cannot combine unassigned=true with owner_membership_id filter.")

    stmt = select(SalesOrder).where(
        SalesOrder.tenant_id == principal.active_organization_id,
        SalesOrder.deleted_at.is_(None),
    )
    stmt = apply_sales_document_visibility_filter(
        stmt,
        SalesOrder,
        principal,
        read_all_permission="sales:orders:read_all",
    )

    if status_filter is not None:
        stmt = stmt.where(SalesOrder.status == status_filter.value)
    if invoicing_status is not None:
        stmt = stmt.where(SalesOrder.invoicing_status == invoicing_status.value)
    if fulfillment_status is not None:
        stmt = stmt.where(SalesOrder.fulfillment_status == fulfillment_status.value)
    if account_id is not None:
        stmt = stmt.where(SalesOrder.account_id == account_id)
    if deal_id is not None:
        stmt = stmt.where(SalesOrder.deal_id == deal_id)
    if quotation_id is not None:
        stmt = stmt.where(SalesOrder.quotation_id == quotation_id)
    if unassigned:
        stmt = stmt.where(SalesOrder.owner_membership_id.is_(None))
    elif owner_membership_id is not None:
        stmt = stmt.where(SalesOrder.owner_membership_id == owner_membership_id)
    if q:
        stmt = stmt.where(SalesOrder.order_number.ilike(escape_like_pattern(q), escape="\\"))

    total = int(
        (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    )
    rows = (
        await session.execute(
            stmt.order_by(SalesOrder.created_at.desc(), SalesOrder.id.asc())
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()
    return [SalesOrderRead.model_validate(row) for row in rows], total


async def create_order(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: SalesOrderCreate,
    idempotency_key: str | None,
    request: Request | None = None,
) -> SalesOrderDetailRead:
    """Create a direct draft sales order with mandatory Idempotency-Key."""
    if not idempotency_key or not idempotency_key.strip():
        raise BadRequestError("Idempotency-Key header is required.")

    tenant_id = principal.active_organization_id
    deal: CrmDeal | None = None
    if payload.deal_id is not None:
        deal = await require_visible_crm_deal(
            session, tenant_id=tenant_id, deal_id=payload.deal_id, principal=principal
        )
    await require_visible_crm_account(
        session, tenant_id=tenant_id, account_id=payload.account_id, principal=principal
    )
    contact: CrmContact | None = None
    if payload.contact_id is not None:
        contact = await require_visible_crm_contact(
            session, tenant_id=tenant_id, contact_id=payload.contact_id, principal=principal
        )
    await validate_quotation_deal_account_consistency(
        account_id=payload.account_id, deal=deal, contact=contact, on_convert=False
    )

    if payload.currency is not None:
        currency = payload.currency
    elif deal is not None:
        currency = deal.currency
    else:
        currency = await default_org_currency(session, tenant_id)

    if payload.price_book_id is not None:
        await _lock_visible_price_book_for_share(
            session,
            principal=principal,
            price_book_id=payload.price_book_id,
            currency=currency,
            for_share=False,
        )

    owner_membership_id = await _resolve_new_order_owner(
        session,
        principal=principal,
        requested_owner_id=payload.owner_membership_id,
        account_id=payload.account_id,
        deal_id=payload.deal_id,
        contact_id=payload.contact_id,
    )

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="sales.orders.create",
        raw_key=idempotency_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        return SalesOrderDetailRead.model_validate(replay.body)

    if deal is not None and session.get_bind().dialect.name == "postgresql":
        await session.execute(
            select(CrmDeal.id)
            .where(CrmDeal.tenant_id == tenant_id, CrmDeal.id == deal.id)
            .with_for_update(read=True)
        )
    await require_visible_crm_account(
        session,
        tenant_id=tenant_id,
        account_id=payload.account_id,
        principal=principal,
        for_share=True,
    )
    if contact is not None:
        await require_visible_crm_contact(
            session, tenant_id=tenant_id, contact_id=contact.id, principal=principal, for_share=True
        )
    if payload.price_book_id is not None:
        await _lock_visible_price_book_for_share(
            session,
            principal=principal,
            price_book_id=payload.price_book_id,
            currency=currency,
            for_share=True,
        )

    if len(payload.lines) > MAX_LINES_PER_DOCUMENT:
        raise unprocessable_entity(
            f"Sales orders cannot contain more than {MAX_LINES_PER_DOCUMENT} line items."
        )
    await _lock_products_for_share(
        session, tenant_id=tenant_id, product_ids=[ln.product_id for ln in payload.lines]
    )

    line_models: list[SalesOrderLine] = []
    line_amounts: list[LineAmounts] = []
    for idx, ln in enumerate(payload.lines, start=1):
        priced = await validate_and_price_line(
            session,
            tenant_id=tenant_id,
            principal=principal,
            product_id=ln.product_id,
            currency=currency,
            quantity=ln.quantity,
            unit_price=ln.unit_price,
            discount_pct=ln.discount_pct,
            account_id=payload.account_id,
            price_book_id=ln.price_book_id or payload.price_book_id,
        )
        desc = (
            ln.description.strip()
            if ln.description is not None and ln.description.strip()
            else priced.resolved.description
        )
        line_amounts.append(priced.amounts)
        line_models.append(
            SalesOrderLine(
                tenant_id=tenant_id,
                order_id=UUID(int=0),
                product_id=priced.resolved.product_id,
                price_book_entry_id=priced.resolved.price_book_entry_id,
                line_number=idx,
                sku_snapshot=priced.resolved.sku,
                name_snapshot=priced.resolved.name,
                description_snapshot=desc,
                unit_of_measure=priced.resolved.unit_of_measure,
                quantity=ln.quantity,
                unit_price=priced.unit_price,
                discount_pct=priced.discount_pct,
                line_total=priced.amounts.line_total,
                currency=currency,
            )
        )
    totals = compute_document_totals(line_amounts)

    order_number = await allocate_document_number(
        session,
        tenant_id=tenant_id,
        doc_type=SequenceDocType.SALES_ORDER,
    )
    order = SalesOrder(
        tenant_id=tenant_id,
        order_number=order_number,
        deal_id=deal.id if deal else None,
        account_id=payload.account_id,
        contact_id=contact.id if contact else None,
        owner_membership_id=owner_membership_id,
        status=SalesOrderStatus.DRAFT.value,
        invoicing_status=InvoicingStatus.NOT_READY.value,
        fulfillment_status=FulfillmentStatus.PENDING.value,
        currency=currency,
        subtotal_amount=totals.subtotal_amount,
        discount_total=totals.discount_total,
        grand_total=totals.grand_total,
        notes=payload.notes.strip() if payload.notes and payload.notes.strip() else None,
        version=1,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(order)
    await session.flush()

    for lm in line_models:
        lm.order_id = order.id
        session.add(lm)
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.order.created",
        resource_type="sales_order",
        resource_id=str(order.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "order_number": order.order_number,
            "account_id": str(order.account_id),
            "currency": order.currency,
            "grand_total": str(order.grand_total),
            "line_count": len(line_models),
        },
    )
    detail = await _load_order_detail(session, tenant_id=tenant_id, order=order)
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=201,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def get_order_detail(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    order_id: UUID,
) -> SalesOrderDetailRead:
    """Return full sales order detail if caller-visible (`404` otherwise)."""
    order = await _visible_order(session, principal=principal, order_id=order_id)
    return await _load_order_detail(
        session, tenant_id=principal.active_organization_id, order=order
    )


async def _get_draft_order(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    order_id: UUID,
    expected_version: int,
) -> SalesOrder:
    await _visible_order(session, principal=principal, order_id=order_id)
    order = await _visible_order(session, principal=principal, order_id=order_id, for_update=True)
    if order.version != expected_version:
        raise ConflictError("Sales order was updated concurrently; refresh and retry.")
    if order.status != SalesOrderStatus.DRAFT.value:
        raise ConflictError("Only draft sales orders can be modified.")
    return order


async def update_order(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    order_id: UUID,
    payload: SalesOrderUpdate,
    request: Request | None = None,
) -> SalesOrderDetailRead:
    """Update header fields on a draft sales order."""
    tenant_id = principal.active_organization_id
    order = await _get_draft_order(
        session,
        principal=principal,
        order_id=order_id,
        expected_version=payload.expected_version,
    )
    fields_set = payload.model_fields_set
    changed: list[str] = []

    target_account_id = (
        payload.account_id
        if "account_id" in fields_set and payload.account_id
        else order.account_id
    )
    target_deal_id = payload.deal_id if "deal_id" in fields_set else order.deal_id
    target_contact_id = payload.contact_id if "contact_id" in fields_set else order.contact_id
    target_currency = (
        payload.currency if "currency" in fields_set and payload.currency else order.currency
    )

    if target_currency != order.currency:
        line_count = int(
            (
                await session.execute(
                    select(func.count())
                    .select_from(SalesOrderLine)
                    .where(
                        SalesOrderLine.tenant_id == tenant_id,
                        SalesOrderLine.order_id == order.id,
                    )
                )
            ).scalar_one()
        )
        if line_count > 0:
            raise ConflictError("Cannot change sales order currency while lines exist.")
        order.currency = target_currency
        changed.append("currency")

    deal_obj: CrmDeal | None = None
    if target_deal_id is not None:
        deal_obj = await require_visible_crm_deal(
            session, tenant_id=tenant_id, deal_id=target_deal_id, principal=principal
        )
    await require_visible_crm_account(
        session, tenant_id=tenant_id, account_id=target_account_id, principal=principal
    )
    contact_obj: CrmContact | None = None
    if target_contact_id is not None:
        contact_obj = await require_visible_crm_contact(
            session, tenant_id=tenant_id, contact_id=target_contact_id, principal=principal
        )
    await validate_quotation_deal_account_consistency(
        account_id=target_account_id, deal=deal_obj, contact=contact_obj, on_convert=False
    )

    for attr, val in (
        ("account_id", target_account_id),
        ("deal_id", target_deal_id),
        ("contact_id", target_contact_id),
    ):
        if attr in fields_set and getattr(order, attr) != val:
            setattr(order, attr, val)
            changed.append(attr)
    if "notes" in fields_set:
        new_notes = payload.notes.strip() if payload.notes and payload.notes.strip() else None
        if order.notes != new_notes:
            order.notes = new_notes
            changed.append("notes")

    order.version += 1
    order.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.order.updated",
        resource_type="sales_order",
        resource_id=str(order.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"order_number": order.order_number, "changed_fields": changed},
    )
    return await _load_order_detail(session, tenant_id=tenant_id, order=order)


async def add_order_line(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    order_id: UUID,
    expected_version: int,
    payload: SalesOrderLineInput,
    request: Request | None = None,
) -> SalesOrderDetailRead:
    """Append a line item to a draft sales order."""
    tenant_id = principal.active_organization_id
    order = await _get_draft_order(
        session, principal=principal, order_id=order_id, expected_version=expected_version
    )
    existing = (
        await session.execute(
            select(SalesOrderLine)
            .where(SalesOrderLine.tenant_id == tenant_id, SalesOrderLine.order_id == order.id)
            .order_by(SalesOrderLine.line_number.asc(), SalesOrderLine.id.asc())
        )
    ).scalars().all()
    if len(existing) >= MAX_LINES_PER_DOCUMENT:
        raise unprocessable_entity(
            f"Sales orders cannot contain more than {MAX_LINES_PER_DOCUMENT} line items."
        )

    await require_visible_crm_account(
        session,
        tenant_id=tenant_id,
        account_id=order.account_id,
        principal=principal,
        for_share=True,
    )
    if payload.price_book_id is not None:
        await _lock_visible_price_book_for_share(
            session,
            principal=principal,
            price_book_id=payload.price_book_id,
            currency=order.currency,
            for_share=True,
        )
    await _lock_products_for_share(session, tenant_id=tenant_id, product_ids=[payload.product_id])

    priced = await validate_and_price_line(
        session,
        tenant_id=tenant_id,
        principal=principal,
        product_id=payload.product_id,
        currency=order.currency,
        quantity=payload.quantity,
        unit_price=payload.unit_price,
        discount_pct=payload.discount_pct,
        account_id=order.account_id,
        price_book_id=payload.price_book_id,
    )
    next_line_number = (existing[-1].line_number + 1) if existing else 1
    if next_line_number > MAX_LINES_PER_DOCUMENT:
        for idx, row in enumerate(existing, start=1):
            if row.line_number != idx:
                row.line_number = idx
        await session.flush()
        next_line_number = len(existing) + 1

    desc = (
        payload.description.strip()
        if payload.description is not None and payload.description.strip()
        else priced.resolved.description
    )
    session.add(
        SalesOrderLine(
            tenant_id=tenant_id,
            order_id=order.id,
            product_id=priced.resolved.product_id,
            price_book_entry_id=priced.resolved.price_book_entry_id,
            line_number=next_line_number,
            sku_snapshot=priced.resolved.sku,
            name_snapshot=priced.resolved.name,
            description_snapshot=desc,
            unit_of_measure=priced.resolved.unit_of_measure,
            quantity=payload.quantity,
            unit_price=priced.unit_price,
            discount_pct=priced.discount_pct,
            line_total=priced.amounts.line_total,
            currency=order.currency,
        )
    )
    await session.flush()
    await _recompute_order_totals(session, tenant_id=tenant_id, order=order)
    order.version += 1
    order.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.order.updated",
        resource_type="sales_order",
        resource_id=str(order.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "order_number": order.order_number,
            "changed_fields": ["lines_added"],
            "grand_total": str(order.grand_total),
        },
    )
    return await _load_order_detail(session, tenant_id=tenant_id, order=order)


async def update_order_line(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    order_id: UUID,
    line_id: UUID,
    payload: SalesOrderLineUpdate,
    request: Request | None = None,
) -> SalesOrderDetailRead:
    """Update a draft order line; re-price only when pricing inputs change (Amendment A)."""
    tenant_id = principal.active_organization_id
    order = await _get_draft_order(
        session,
        principal=principal,
        order_id=order_id,
        expected_version=payload.expected_version,
    )
    line = (
        await session.execute(
            select(SalesOrderLine)
            .where(
                SalesOrderLine.tenant_id == tenant_id,
                SalesOrderLine.order_id == order.id,
                SalesOrderLine.id == line_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if line is None:
        raise NotFoundError("Sales order line not found.")

    fields_set = payload.model_fields_set
    if "description" in fields_set:
        line.description_snapshot = (
            payload.description.strip()
            if payload.description is not None and payload.description.strip()
            else None
        )

    pricing_fields = {"product_id", "price_book_id", "quantity", "unit_price", "discount_pct"}
    if pricing_fields.intersection(fields_set):
        target_product_id = (
            payload.product_id if payload.product_id is not None else line.product_id
        )
        if target_product_id is None:
            raise unprocessable_entity("Line has no linked catalog product to re-price.")
        target_qty = payload.quantity if payload.quantity is not None else Decimal(line.quantity)
        target_discount = (
            payload.discount_pct if payload.discount_pct is not None else Decimal(line.discount_pct)
        )
        book_id = payload.price_book_id if "price_book_id" in fields_set else None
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

        await require_visible_crm_account(
            session,
            tenant_id=tenant_id,
            account_id=order.account_id,
            principal=principal,
            for_share=True,
        )
        if book_id is not None:
            await _lock_visible_price_book_for_share(
                session,
                principal=principal,
                price_book_id=book_id,
                currency=order.currency,
                for_share=True,
            )
        await _lock_products_for_share(
            session, tenant_id=tenant_id, product_ids=[target_product_id]
        )

        priced = await validate_and_price_line(
            session,
            tenant_id=tenant_id,
            principal=principal,
            product_id=target_product_id,
            currency=order.currency,
            quantity=target_qty,
            unit_price=target_unit_price,
            discount_pct=target_discount,
            account_id=order.account_id,
            price_book_id=book_id,
        )
        line.product_id = priced.resolved.product_id
        line.price_book_entry_id = priced.resolved.price_book_entry_id
        line.sku_snapshot = priced.resolved.sku
        line.name_snapshot = priced.resolved.name
        line.unit_of_measure = priced.resolved.unit_of_measure
        line.quantity = target_qty
        line.unit_price = priced.unit_price
        line.discount_pct = priced.discount_pct
        line.line_total = priced.amounts.line_total

    await session.flush()
    await _recompute_order_totals(session, tenant_id=tenant_id, order=order)
    order.version += 1
    order.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.order.updated",
        resource_type="sales_order",
        resource_id=str(order.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "order_number": order.order_number,
            "changed_fields": ["lines_updated"],
            "grand_total": str(order.grand_total),
        },
    )
    return await _load_order_detail(session, tenant_id=tenant_id, order=order)


async def delete_order_line(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    order_id: UUID,
    line_id: UUID,
    expected_version: int,
    request: Request | None = None,
) -> SalesOrderDetailRead:
    """Remove a line from a draft sales order and compact remaining line numbers."""
    tenant_id = principal.active_organization_id
    order = await _get_draft_order(
        session, principal=principal, order_id=order_id, expected_version=expected_version
    )
    line = (
        await session.execute(
            select(SalesOrderLine)
            .where(
                SalesOrderLine.tenant_id == tenant_id,
                SalesOrderLine.order_id == order.id,
                SalesOrderLine.id == line_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if line is None:
        raise NotFoundError("Sales order line not found.")

    await session.delete(line)
    await session.flush()

    remaining = (
        await session.execute(
            select(SalesOrderLine)
            .where(SalesOrderLine.tenant_id == tenant_id, SalesOrderLine.order_id == order.id)
            .order_by(SalesOrderLine.line_number.asc(), SalesOrderLine.id.asc())
        )
    ).scalars().all()
    for idx, row in enumerate(remaining, start=1):
        if row.line_number != idx:
            row.line_number = idx

    await _recompute_order_totals(session, tenant_id=tenant_id, order=order)
    order.version += 1
    order.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.order.updated",
        resource_type="sales_order",
        resource_id=str(order.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "order_number": order.order_number,
            "changed_fields": ["lines_deleted"],
            "grand_total": str(order.grand_total),
        },
    )
    return await _load_order_detail(session, tenant_id=tenant_id, order=order)


async def confirm_order(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    order_id: UUID,
    expected_version: int,
    warehouse_id: UUID | None = None,
    idempotency_key: str | None,
    request: Request | None = None,
) -> SalesOrderDetailRead:
    """Confirm a draft order, reserve `good` stock synchronously, and emit event."""
    if not idempotency_key or not idempotency_key.strip():
        raise BadRequestError("Idempotency-Key header is required.")

    tenant_id = principal.active_organization_id
    await _visible_order(session, principal=principal, order_id=order_id)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"sales.orders.confirm:{order_id}",
        raw_key=idempotency_key,
        payload={
            "order_id": str(order_id),
            "expected_version": expected_version,
            "warehouse_id": str(warehouse_id) if warehouse_id is not None else None,
        },
    )
    if replay is not None:
        return SalesOrderDetailRead.model_validate(replay.body)

    order = await _visible_order(session, principal=principal, order_id=order_id, for_update=True)
    if order.version != expected_version:
        raise ConflictError("Sales order was updated concurrently; refresh and retry.")
    if order.status != SalesOrderStatus.DRAFT.value:
        raise ConflictError("Only draft sales orders can be confirmed.")

    order_lines = list(
        (
            await session.execute(
                select(SalesOrderLine)
                .where(SalesOrderLine.tenant_id == tenant_id, SalesOrderLine.order_id == order.id)
                .order_by(SalesOrderLine.line_number.asc(), SalesOrderLine.id.asc())
            )
        )
        .scalars()
        .all()
    )
    if len(order_lines) < 1:
        raise ConflictError("Sales order must contain at least one line item before confirming.")

    now = datetime.now(UTC)
    order.status = SalesOrderStatus.CONFIRMED.value
    order.confirmed_at = now
    order.confirmed_by_membership_id = principal.membership_id
    order.invoicing_status = InvoicingStatus.READY_FOR_INVOICING.value
    order.fulfillment_status = FulfillmentStatus.READY_FOR_RESERVATION.value
    order.version += 1
    order.updated_by = principal.user_id
    await session.flush()

    from app.modules.inventory.reservations_service import reserve_stock_for_confirmed_order

    await reserve_stock_for_confirmed_order(
        session,
        tenant_id=tenant_id,
        order_id=order.id,
        order_number=order.order_number,
        lines=[(ln.id, ln.product_id, ln.quantity) for ln in order_lines],
        warehouse_id=warehouse_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
    )

    await emit_sales_domain_event(
        "sales.order.confirmed",
        SalesOrderConfirmedEvent(
            tenant_id=tenant_id,
            order_id=order.id,
            order_number=order.order_number,
            account_id=order.account_id,
            deal_id=order.deal_id,
            currency=order.currency,
            grand_total=order.grand_total,
        ),
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.order.confirmed",
        resource_type="sales_order",
        resource_id=str(order.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "order_number": order.order_number,
            "currency": order.currency,
            "grand_total": str(order.grand_total),
        },
    )
    detail = await _load_order_detail(session, tenant_id=tenant_id, order=order)
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def cancel_order(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    order_id: UUID,
    expected_version: int,
    request: Request | None = None,
) -> SalesOrderDetailRead:
    """Cancel draft or un-handed-off confirmed order, reset statuses, and emit cancelled event."""
    tenant_id = principal.active_organization_id
    await _visible_order(session, principal=principal, order_id=order_id)
    order = await _visible_order(session, principal=principal, order_id=order_id, for_update=True)
    if order.version != expected_version:
        raise ConflictError("Sales order was updated concurrently; refresh and retry.")
    if order.status == SalesOrderStatus.CANCELLED.value:
        raise ConflictError("Sales order is already cancelled.")
    if order.invoicing_status in (
        InvoicingStatus.HANDED_OFF.value,
        InvoicingStatus.PARTIALLY_INVOICED.value,
        InvoicingStatus.INVOICED.value,
    ):
        raise ConflictError(
            "Confirmed orders already handed off for invoicing cannot be cancelled."
        )

    was_confirmed = order.status == SalesOrderStatus.CONFIRMED.value
    order.status = SalesOrderStatus.CANCELLED.value
    order.invoicing_status = InvoicingStatus.NOT_READY.value
    order.fulfillment_status = FulfillmentStatus.CANCELLED.value
    order.version += 1
    order.updated_by = principal.user_id
    await session.flush()

    if was_confirmed:
        from app.modules.inventory.reservations_service import (
            release_reservations_for_cancelled_order,
        )

        await release_reservations_for_cancelled_order(
            session,
            tenant_id=tenant_id,
            order_id=order.id,
            order_number=order.order_number,
            actor_user_id=principal.user_id,
            actor_membership_id=principal.membership_id,
            request=request,
        )

    await emit_sales_domain_event(
        "sales.order.cancelled",
        SalesOrderCancelledEvent(
            tenant_id=tenant_id,
            order_id=order.id,
            order_number=order.order_number,
            was_confirmed=was_confirmed,
        ),
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.order.cancelled",
        resource_type="sales_order",
        resource_id=str(order.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "order_number": order.order_number,
            "was_confirmed": was_confirmed,
        },
    )
    return await _load_order_detail(session, tenant_id=tenant_id, order=order)


async def handoff_order_invoice(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    order_id: UUID,
    expected_version: int,
    idempotency_key: str | None,
    request: Request | None = None,
) -> SalesOrderInvoiceHandoffRead:
    """Trigger Finance AR handoff (`ready_for_invoicing` -> `handed_off`) cleanly."""
    if not idempotency_key or not idempotency_key.strip():
        raise BadRequestError("Idempotency-Key header is required.")

    tenant_id = principal.active_organization_id
    await _visible_order(session, principal=principal, order_id=order_id)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"sales.orders.handoff:{order_id}",
        raw_key=idempotency_key,
        payload={"order_id": str(order_id), "expected_version": expected_version},
    )
    if replay is not None:
        return SalesOrderInvoiceHandoffRead.model_validate(replay.body)

    order = await _visible_order(session, principal=principal, order_id=order_id, for_update=True)
    if order.version != expected_version:
        raise ConflictError("Sales order was updated concurrently; refresh and retry.")
    if (
        order.status != SalesOrderStatus.CONFIRMED.value
        or order.invoicing_status != InvoicingStatus.READY_FOR_INVOICING.value
    ):
        raise ConflictError(
            "Only confirmed orders ready for invoicing can be handed off for invoicing."
        )

    now = datetime.now(UTC)
    order.invoicing_status = InvoicingStatus.HANDED_OFF.value
    order.invoicing_handoff_at = now
    order.version += 1
    order.updated_by = principal.user_id
    await session.flush()

    detail = await _load_order_detail(session, tenant_id=tenant_id, order=order)
    handoff = SalesOrderInvoiceHandoffRead(
        order_id=detail.id,
        order_number=detail.order_number,
        account_id=detail.account_id,
        deal_id=detail.deal_id,
        contact_id=detail.contact_id,
        currency=detail.currency,
        subtotal_amount=detail.subtotal_amount,
        discount_total=detail.discount_total,
        grand_total=detail.grand_total,
        status=detail.status,
        invoicing_status=detail.invoicing_status,
        invoicing_handoff_at=now,
        version=detail.version,
        lines=detail.lines,
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.order.invoice_handoff_triggered",
        resource_type="sales_order",
        resource_id=str(order.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "order_number": order.order_number,
            "currency": order.currency,
            "grand_total": str(order.grand_total),
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=handoff.model_dump(mode="json"),
    )
    return handoff


async def delete_order(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    order_id: UUID,
    request: Request | None = None,
) -> None:
    """Soft-delete an unconfirmed (draft or cancelled) sales order."""
    tenant_id = principal.active_organization_id
    await _visible_order(session, principal=principal, order_id=order_id)
    order = await _visible_order(session, principal=principal, order_id=order_id, for_update=True)
    if order.status not in (SalesOrderStatus.DRAFT.value, SalesOrderStatus.CANCELLED.value):
        raise ConflictError("Confirmed sales orders cannot be deleted.")

    order.deleted_at = datetime.now(UTC)
    order.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.order.deleted",
        resource_type="sales_order",
        resource_id=str(order.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"order_number": order.order_number},
    )


# --- Public Phase 3 Integration Service Contracts (§9) ---


async def get_confirmed_order_fulfillment_lines(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    order_id: UUID,
) -> list[ConfirmedFulfillmentLine]:
    """Return confirmed `good` lines ready for Phase 3 Inventory reservation."""
    await set_tenant_context(session, tenant_id)
    order = (
        await session.execute(
            select(SalesOrder).where(
                SalesOrder.tenant_id == tenant_id,
                SalesOrder.id == order_id,
                SalesOrder.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if order is None:
        raise NotFoundError("Sales order not found.")
    if order.status != SalesOrderStatus.CONFIRMED.value:
        raise ConflictError("Fulfillment reservation lines require a confirmed sales order.")

    rows = (
        await session.execute(
            select(SalesOrderLine, SalesProduct.product_type)
            .outerjoin(
                SalesProduct,
                (SalesProduct.tenant_id == SalesOrderLine.tenant_id)
                & (SalesProduct.id == SalesOrderLine.product_id),
            )
            .where(SalesOrderLine.tenant_id == tenant_id, SalesOrderLine.order_id == order.id)
            .order_by(SalesOrderLine.line_number.asc(), SalesOrderLine.id.asc())
        )
    ).all()
    return [
        ConfirmedFulfillmentLine(
            order_line_id=ln.id,
            product_id=ln.product_id,
            sku_snapshot=ln.sku_snapshot,
            name_snapshot=ln.name_snapshot,
            unit_of_measure=ln.unit_of_measure,
            quantity=ln.quantity,
        )
        for ln, prod_type in rows
        if prod_type is None or prod_type == ProductType.GOOD.value
    ]


async def record_order_invoiced(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    order_id: UUID,
    external_invoice_ref: str,
    actor_user_id: UUID | None = None,
    actor_membership_id: UUID | None = None,
) -> SalesOrderDetailRead:
    """Phase 3 Finance ACID hook transitioning `handed_off` -> `invoiced`."""
    ref = external_invoice_ref.strip()
    if not ref or len(ref) > 64:
        raise unprocessable_entity("external_invoice_ref must be 1..64 characters.")

    await set_tenant_context(session, tenant_id)
    order = (
        await session.execute(
            select(SalesOrder)
            .where(
                SalesOrder.tenant_id == tenant_id,
                SalesOrder.id == order_id,
                SalesOrder.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if order is None:
        raise NotFoundError("Sales order not found.")
    if (
        order.status != SalesOrderStatus.CONFIRMED.value
        or order.invoicing_status != InvoicingStatus.HANDED_OFF.value
    ):
        raise ConflictError("Order must be confirmed and handed off before recording invoice.")

    order.invoicing_status = InvoicingStatus.INVOICED.value
    order.external_invoice_ref = ref
    order.version += 1
    if actor_user_id is not None:
        order.updated_by = actor_user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.order.invoiced",
        resource_type="sales_order",
        resource_id=str(order.id),
        actor_user_id=actor_user_id,
        actor_membership_id=actor_membership_id,
        request=None,
        metadata={
            "order_number": order.order_number,
            "external_invoice_ref": order.external_invoice_ref,
        },
    )
    return await _load_order_detail(session, tenant_id=tenant_id, order=order)
