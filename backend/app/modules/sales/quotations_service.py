"""Service layer for Sub-Phase 2E Sales Quotations, versions, and UTC expiry."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import Request
from sqlalchemy import func, select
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
from app.modules.organizations.models import Organization, OrganizationStatus
from app.modules.rbac.service import get_membership_effective_permissions
from app.modules.sales.common import (
    MAX_LINES_PER_DOCUMENT,
    LineAmounts,
    apply_price_book_visibility_filter,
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
from app.modules.sales.models import (
    QuotationStatus,
    QuotationVersionStatus,
    SalesDealLine,
    SalesPriceBook,
    SalesProduct,
    SalesQuotation,
    SalesQuotationLine,
    SalesQuotationVersion,
    SequenceDocType,
)
from app.modules.sales.numbering import allocate_document_number
from app.modules.sales.pricing import validate_and_price_line
from app.modules.sales.schemas import (
    QuotationCreate,
    QuotationDetailRead,
    QuotationLineInput,
    QuotationLineRead,
    QuotationLineUpdate,
    QuotationRead,
    QuotationRejectRequest,
    QuotationReviseRequest,
    QuotationUpdate,
    QuotationVersionSummaryRead,
)


def _line_amounts_from_model(line: SalesQuotationLine) -> LineAmounts:
    return compute_line_amounts(
        quantity=Decimal(line.quantity),
        unit_price=Decimal(line.unit_price),
        discount_pct=Decimal(line.discount_pct),
    )


async def _load_quotation_read_bundle(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    quotation: SalesQuotation,
) -> QuotationDetailRead:
    await session.refresh(quotation)
    versions = (
        await session.execute(
            select(SalesQuotationVersion)
            .where(
                SalesQuotationVersion.tenant_id == tenant_id,
                SalesQuotationVersion.quotation_id == quotation.id,
            )
            .order_by(SalesQuotationVersion.version_number.asc())
        )
    ).scalars().all()
    for version_row in versions:
        await session.refresh(version_row)
    current_ver = next(
        (v for v in versions if v.version_number == quotation.current_version_number),
        versions[-1],
    )
    lines = (
        await session.execute(
            select(SalesQuotationLine)
            .where(
                SalesQuotationLine.tenant_id == tenant_id,
                SalesQuotationLine.quotation_version_id == current_ver.id,
            )
            .order_by(SalesQuotationLine.line_number.asc(), SalesQuotationLine.id.asc())
        )
    ).scalars().all()

    return QuotationDetailRead(
        id=quotation.id,
        quote_number=quotation.quote_number,
        deal_id=quotation.deal_id,
        account_id=quotation.account_id,
        contact_id=quotation.contact_id,
        owner_membership_id=quotation.owner_membership_id,
        price_book_id=quotation.price_book_id,
        status=quotation.status,
        current_version_number=quotation.current_version_number,
        currency=quotation.currency,
        valid_until=quotation.valid_until,
        subtotal_amount=current_ver.subtotal_amount,
        discount_total=current_ver.discount_total,
        grand_total=current_ver.grand_total,
        sent_at=quotation.sent_at,
        accepted_at=quotation.accepted_at,
        rejected_at=quotation.rejected_at,
        rejection_reason=quotation.rejection_reason,
        notes=quotation.notes,
        version=quotation.version,
        created_at=quotation.created_at,
        updated_at=quotation.updated_at,
        versions=[QuotationVersionSummaryRead.model_validate(v) for v in versions],
        lines=[QuotationLineRead.model_validate(line) for line in lines],
    )


async def _visible_quotation(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    quotation_id: UUID,
    for_update: bool = False,
) -> SalesQuotation:
    tenant_id = principal.active_organization_id
    stmt = select(SalesQuotation).where(
        SalesQuotation.tenant_id == tenant_id,
        SalesQuotation.id == quotation_id,
        SalesQuotation.deleted_at.is_(None),
    )
    stmt = apply_sales_document_visibility_filter(
        stmt,
        SalesQuotation,
        principal,
        read_all_permission="sales:quotations:read_all",
    )
    if for_update:
        stmt = stmt.with_for_update()
    quote = (await session.execute(stmt)).scalar_one_or_none()
    if quote is None:
        raise NotFoundError("Quotation not found.")
    return quote


async def _lock_visible_price_book_for_share(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    price_book_id: UUID,
    currency: str,
    for_share: bool = False,
) -> SalesPriceBook:
    stmt = select(SalesPriceBook).where(
        SalesPriceBook.tenant_id == principal.active_organization_id,
        SalesPriceBook.id == price_book_id,
        SalesPriceBook.deleted_at.is_(None),
    )
    stmt = apply_price_book_visibility_filter(stmt, SalesPriceBook, principal)
    if for_share and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    book = (await session.execute(stmt)).scalar_one_or_none()
    if book is None:
        raise NotFoundError("Price book not found.")
    if book.currency != currency:
        raise unprocessable_entity(
            f"Price book currency {book.currency} does not match quotation currency {currency}."
        )
    today_utc = datetime.now(UTC).date()
    if not book.is_active:
        raise unprocessable_entity("Selected price book is inactive.")
    if (book.valid_from is not None and book.valid_from > today_utc) or (
        book.valid_to is not None and book.valid_to < today_utc
    ):
        raise unprocessable_entity("Selected price book is outside its valid date window.")
    return book


async def _lock_products_for_share(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    product_ids: list[UUID],
) -> None:
    if not product_ids or session.get_bind().dialect.name != "postgresql":
        return
    ordered_ids = sorted(set(product_ids))
    await session.execute(
        select(SalesProduct.id)
        .where(
            SalesProduct.tenant_id == tenant_id,
            SalesProduct.id.in_(ordered_ids),
            SalesProduct.deleted_at.is_(None),
        )
        .order_by(SalesProduct.id.asc())
        .with_for_update(read=True)
    )


async def list_quotations(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    status_filter: QuotationStatus | None = None,
    account_id: UUID | None = None,
    deal_id: UUID | None = None,
    owner_membership_id: UUID | None = None,
    unassigned: bool = False,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[QuotationRead], int]:
    """List quotations scoped by CRM parent visibility and own vs read_all permissions."""
    if unassigned and owner_membership_id is not None:
        raise BadRequestError("Cannot combine unassigned=true with owner_membership_id filter.")

    tenant_id = principal.active_organization_id
    stmt = (
        select(SalesQuotation, SalesQuotationVersion)
        .join(
            SalesQuotationVersion,
            (SalesQuotationVersion.tenant_id == SalesQuotation.tenant_id)
            & (SalesQuotationVersion.quotation_id == SalesQuotation.id)
            & (SalesQuotationVersion.version_number == SalesQuotation.current_version_number),
        )
        .where(
            SalesQuotation.tenant_id == tenant_id,
            SalesQuotation.deleted_at.is_(None),
        )
    )
    stmt = apply_sales_document_visibility_filter(
        stmt,
        SalesQuotation,
        principal,
        read_all_permission="sales:quotations:read_all",
    )

    if status_filter is not None:
        stmt = stmt.where(SalesQuotation.status == status_filter.value)
    if account_id is not None:
        stmt = stmt.where(SalesQuotation.account_id == account_id)
    if deal_id is not None:
        stmt = stmt.where(SalesQuotation.deal_id == deal_id)
    if unassigned:
        stmt = stmt.where(SalesQuotation.owner_membership_id.is_(None))
    elif owner_membership_id is not None:
        stmt = stmt.where(SalesQuotation.owner_membership_id == owner_membership_id)
    if q:
        stmt = stmt.where(SalesQuotation.quote_number.ilike(escape_like_pattern(q), escape="\\"))

    total = int(
        (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    )
    rows = (
        await session.execute(
            stmt.order_by(SalesQuotation.created_at.desc(), SalesQuotation.id.asc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    items = [
        QuotationRead(
            id=q_row.id,
            quote_number=q_row.quote_number,
            deal_id=q_row.deal_id,
            account_id=q_row.account_id,
            contact_id=q_row.contact_id,
            owner_membership_id=q_row.owner_membership_id,
            price_book_id=q_row.price_book_id,
            status=q_row.status,
            current_version_number=q_row.current_version_number,
            currency=q_row.currency,
            valid_until=q_row.valid_until,
            subtotal_amount=ver_row.subtotal_amount,
            discount_total=ver_row.discount_total,
            grand_total=ver_row.grand_total,
            sent_at=q_row.sent_at,
            accepted_at=q_row.accepted_at,
            rejected_at=q_row.rejected_at,
            rejection_reason=q_row.rejection_reason,
            notes=q_row.notes,
            version=q_row.version,
            created_at=q_row.created_at,
            updated_at=q_row.updated_at,
        )
        for q_row, ver_row in rows
    ]
    return items, total


async def create_quotation(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: QuotationCreate,
    idempotency_key: str | None,
    request: Request | None = None,
) -> QuotationDetailRead:
    """Create a draft quotation following Amendment A-F ordering and mandatory Idempotency-Key."""
    if not idempotency_key or not idempotency_key.strip():
        raise BadRequestError("Idempotency-Key header is required.")

    tenant_id = principal.active_organization_id

    # 1. Plain visibility & permission validation BEFORE begin_idempotency (Amendment E)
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

    # Amendment C: creator owns by default; assigning another owner needs sales:quotations:assign
    owner_membership_id = principal.membership_id
    if (
        payload.owner_membership_id is not None
        and payload.owner_membership_id != principal.membership_id
    ):
        if "sales:quotations:assign" not in principal.permissions:
            raise ForbiddenError(
                "Assigning a quotation to another owner requires sales:quotations:assign."
            )
        await validate_active_membership(
            session, tenant_id=tenant_id, membership_id=payload.owner_membership_id
        )
        _, target_perms = await get_membership_effective_permissions(
            session, tenant_id=tenant_id, membership_id=payload.owner_membership_id
        )
        if not await can_member_view_sales_parents(
            session,
            tenant_id=tenant_id,
            target_membership_id=payload.owner_membership_id,
            target_permissions=frozenset(target_perms),
            account_id=payload.account_id,
            deal_id=payload.deal_id,
            contact_id=payload.contact_id,
        ):
            raise BadRequestError("Target owner cannot access one or more linked CRM records.")
        owner_membership_id = payload.owner_membership_id

    # 2. Begin idempotency cleanly after visibility/RBAC
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="sales.quotations.create",
        raw_key=idempotency_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        return QuotationDetailRead.model_validate(replay.body)

    # 3. Locks in strict parent-first order (§5.5)
    if deal is not None:
        if session.get_bind().dialect.name == "postgresql":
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
            session,
            tenant_id=tenant_id,
            contact_id=contact.id,
            principal=principal,
            for_share=True,
        )
    if payload.price_book_id is not None:
        await _lock_visible_price_book_for_share(
            session,
            principal=principal,
            price_book_id=payload.price_book_id,
            currency=currency,
            for_share=True,
        )

    line_models: list[SalesQuotationLine] = []
    line_amounts_list: list[LineAmounts] = []

    if payload.lines is not None:
        if len(payload.lines) > MAX_LINES_PER_DOCUMENT:
            raise unprocessable_entity(
                f"Quotations cannot contain more than {MAX_LINES_PER_DOCUMENT} line items."
            )
        await _lock_products_for_share(
            session,
            tenant_id=tenant_id,
            product_ids=[ln.product_id for ln in payload.lines],
        )
        for idx, line_in in enumerate(payload.lines, start=1):
            priced = await validate_and_price_line(
                session,
                tenant_id=tenant_id,
                principal=principal,
                product_id=line_in.product_id,
                currency=currency,
                quantity=line_in.quantity,
                unit_price=line_in.unit_price,
                discount_pct=line_in.discount_pct,
                account_id=payload.account_id,
                price_book_id=line_in.price_book_id or payload.price_book_id,
            )
            desc = (
                line_in.description.strip()
                if line_in.description is not None and line_in.description.strip()
                else priced.resolved.description
            )
            line_amounts_list.append(priced.amounts)
            line_models.append(
                SalesQuotationLine(
                    tenant_id=tenant_id,
                    quotation_version_id=UUID(int=0),  # replaced after version flush
                    product_id=priced.resolved.product_id,
                    price_book_entry_id=priced.resolved.price_book_entry_id,
                    line_number=idx,
                    sku_snapshot=priced.resolved.sku,
                    name_snapshot=priced.resolved.name,
                    description_snapshot=desc,
                    unit_of_measure=priced.resolved.unit_of_measure,
                    quantity=line_in.quantity,
                    unit_price=priced.unit_price,
                    discount_pct=priced.discount_pct,
                    line_total=priced.amounts.line_total,
                    currency=currency,
                )
            )
    elif deal is not None and payload.copy_deal_lines:
        deal_lines = (
            await session.execute(
                select(SalesDealLine, SalesProduct)
                .join(
                    SalesProduct,
                    (SalesProduct.tenant_id == SalesDealLine.tenant_id)
                    & (SalesProduct.id == SalesDealLine.product_id),
                )
                .where(
                    SalesDealLine.tenant_id == tenant_id,
                    SalesDealLine.deal_id == deal.id,
                    SalesDealLine.deleted_at.is_(None),
                )
                .order_by(SalesDealLine.line_number.asc(), SalesDealLine.id.asc())
            )
        ).all()
        if len(deal_lines) > MAX_LINES_PER_DOCUMENT:
            raise unprocessable_entity(
                f"Quotations cannot contain more than {MAX_LINES_PER_DOCUMENT} line items."
            )
        for idx, (d_line, prod) in enumerate(deal_lines, start=1):
            if d_line.currency != currency:
                raise unprocessable_entity(
                    f"Deal line currency {d_line.currency} does not match quotation currency "
                    f"{currency}."
                )
            # Amendment A: preserve deal line snapshotted prices/discounts without re-pricing
            amounts = compute_line_amounts(
                quantity=Decimal(d_line.quantity),
                unit_price=Decimal(d_line.unit_price),
                discount_pct=Decimal(d_line.discount_pct),
            )
            line_amounts_list.append(amounts)
            line_models.append(
                SalesQuotationLine(
                    tenant_id=tenant_id,
                    quotation_version_id=UUID(int=0),
                    product_id=d_line.product_id,
                    price_book_entry_id=d_line.price_book_entry_id,
                    line_number=idx,
                    sku_snapshot=prod.sku,
                    name_snapshot=prod.name,
                    description_snapshot=d_line.description or prod.description,
                    unit_of_measure=prod.unit_of_measure,
                    quantity=d_line.quantity,
                    unit_price=d_line.unit_price,
                    discount_pct=d_line.discount_pct,
                    line_total=amounts.line_total,
                    currency=currency,
                )
            )

    totals = compute_document_totals(line_amounts_list)

    # 4. Allocate sequence number LAST
    quote_number = await allocate_document_number(
        session,
        tenant_id=tenant_id,
        doc_type=SequenceDocType.QUOTATION,
    )

    quotation = SalesQuotation(
        tenant_id=tenant_id,
        quote_number=quote_number,
        deal_id=deal.id if deal else None,
        account_id=payload.account_id,
        contact_id=contact.id if contact else None,
        owner_membership_id=owner_membership_id,
        price_book_id=payload.price_book_id,
        status=QuotationStatus.DRAFT.value,
        current_version_number=1,
        currency=currency,
        valid_until=payload.valid_until,
        notes=payload.notes.strip() if payload.notes and payload.notes.strip() else None,
        version=1,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(quotation)
    await session.flush()

    q_version = SalesQuotationVersion(
        tenant_id=tenant_id,
        quotation_id=quotation.id,
        version_number=1,
        status=QuotationVersionStatus.DRAFT.value,
        currency=currency,
        subtotal_amount=totals.subtotal_amount,
        discount_total=totals.discount_total,
        grand_total=totals.grand_total,
        terms_text=(
            payload.terms_text.strip()
            if payload.terms_text and payload.terms_text.strip()
            else None
        ),
        created_by_membership_id=principal.membership_id,
    )
    session.add(q_version)
    await session.flush()

    for lm in line_models:
        lm.quotation_version_id = q_version.id
        session.add(lm)
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.quotation.created",
        resource_type="sales_quotation",
        resource_id=str(quotation.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "quote_number": quotation.quote_number,
            "account_id": str(quotation.account_id),
            "deal_id": str(quotation.deal_id) if quotation.deal_id else None,
            "currency": quotation.currency,
            "grand_total": str(q_version.grand_total),
            "line_count": len(line_models),
        },
    )
    detail = await _load_quotation_read_bundle(
        session, tenant_id=tenant_id, quotation=quotation
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=201,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def get_quotation_detail(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    quotation_id: UUID,
) -> QuotationDetailRead:
    """Return full quotation detail if visible (`404` otherwise)."""
    quote = await _visible_quotation(session, principal=principal, quotation_id=quotation_id)
    return await _load_quotation_read_bundle(
        session, tenant_id=principal.active_organization_id, quotation=quote
    )


async def _get_draft_quotation_and_version(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    quotation_id: UUID,
    expected_version: int,
) -> tuple[SalesQuotation, SalesQuotationVersion]:
    await _visible_quotation(session, principal=principal, quotation_id=quotation_id)
    quote = await _visible_quotation(
        session, principal=principal, quotation_id=quotation_id, for_update=True
    )
    if quote.version != expected_version:
        raise ConflictError("Quotation was updated concurrently; refresh and retry.")
    if quote.status != QuotationStatus.DRAFT.value:
        raise ConflictError("Only draft quotations can be modified.")
    current_ver = (
        await session.execute(
            select(SalesQuotationVersion)
            .where(
                SalesQuotationVersion.tenant_id == principal.active_organization_id,
                SalesQuotationVersion.quotation_id == quote.id,
                SalesQuotationVersion.version_number == quote.current_version_number,
            )
            .with_for_update()
        )
    ).scalar_one()
    return quote, current_ver


async def _recompute_version_totals(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    version_row: SalesQuotationVersion,
) -> list[SalesQuotationLine]:
    lines = list(
        (
            await session.execute(
                select(SalesQuotationLine)
                .where(
                    SalesQuotationLine.tenant_id == tenant_id,
                    SalesQuotationLine.quotation_version_id == version_row.id,
                )
                .order_by(SalesQuotationLine.line_number.asc(), SalesQuotationLine.id.asc())
            )
        )
        .scalars()
        .all()
    )
    totals = compute_document_totals([_line_amounts_from_model(ln) for ln in lines])
    version_row.subtotal_amount = totals.subtotal_amount
    version_row.discount_total = totals.discount_total
    version_row.grand_total = totals.grand_total
    return lines


async def update_quotation(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    quotation_id: UUID,
    payload: QuotationUpdate,
    request: Request | None = None,
) -> QuotationDetailRead:
    """Update draft quotation metadata/links with expected_version and Amendment F check."""
    tenant_id = principal.active_organization_id
    quote, current_ver = await _get_draft_quotation_and_version(
        session,
        principal=principal,
        quotation_id=quotation_id,
        expected_version=payload.expected_version,
    )
    fields_set = payload.model_fields_set
    changed: list[str] = []

    target_account_id = (
        payload.account_id
        if "account_id" in fields_set and payload.account_id
        else quote.account_id
    )
    target_deal_id = payload.deal_id if "deal_id" in fields_set else quote.deal_id
    target_contact_id = payload.contact_id if "contact_id" in fields_set else quote.contact_id
    target_currency = (
        payload.currency if "currency" in fields_set and payload.currency else quote.currency
    )
    target_book_id = payload.price_book_id if "price_book_id" in fields_set else quote.price_book_id

    if target_currency != quote.currency:
        existing_count = int(
            (
                await session.execute(
                    select(func.count())
                    .select_from(SalesQuotationLine)
                    .where(
                        SalesQuotationLine.tenant_id == tenant_id,
                        SalesQuotationLine.quotation_version_id == current_ver.id,
                    )
                )
            ).scalar_one()
        )
        if existing_count > 0:
            raise ConflictError(
                "Cannot change quotation currency while the draft version contains lines."
            )
        quote.currency = target_currency
        current_ver.currency = target_currency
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

    if target_book_id is not None:
        await _lock_visible_price_book_for_share(
            session,
            principal=principal,
            price_book_id=target_book_id,
            currency=target_currency,
            for_share=True,
        )

    for attr, next_val in (
        ("account_id", target_account_id),
        ("deal_id", target_deal_id),
        ("contact_id", target_contact_id),
        ("price_book_id", target_book_id),
    ):
        if attr in fields_set and getattr(quote, attr) != next_val:
            setattr(quote, attr, next_val)
            changed.append(attr)

    if "valid_until" in fields_set and quote.valid_until != payload.valid_until:
        quote.valid_until = payload.valid_until
        changed.append("valid_until")
    if "notes" in fields_set:
        new_notes = payload.notes.strip() if payload.notes and payload.notes.strip() else None
        if quote.notes != new_notes:
            quote.notes = new_notes
            changed.append("notes")
    if "terms_text" in fields_set:
        new_terms = (
            payload.terms_text.strip()
            if payload.terms_text and payload.terms_text.strip()
            else None
        )
        if current_ver.terms_text != new_terms:
            current_ver.terms_text = new_terms
            changed.append("terms_text")

    quote.version += 1
    quote.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.quotation.updated",
        resource_type="sales_quotation",
        resource_id=str(quote.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"quote_number": quote.quote_number, "changed_fields": changed},
    )
    return await _load_quotation_read_bundle(session, tenant_id=tenant_id, quotation=quote)


async def add_quotation_line(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    quotation_id: UUID,
    expected_version: int,
    payload: QuotationLineInput,
    request: Request | None = None,
) -> QuotationDetailRead:
    """Append a priced product line to a draft quotation version."""
    tenant_id = principal.active_organization_id
    quote, current_ver = await _get_draft_quotation_and_version(
        session,
        principal=principal,
        quotation_id=quotation_id,
        expected_version=expected_version,
    )
    existing = (
        await session.execute(
            select(SalesQuotationLine)
            .where(
                SalesQuotationLine.tenant_id == tenant_id,
                SalesQuotationLine.quotation_version_id == current_ver.id,
            )
            .order_by(SalesQuotationLine.line_number.asc(), SalesQuotationLine.id.asc())
        )
    ).scalars().all()
    if len(existing) >= MAX_LINES_PER_DOCUMENT:
        raise unprocessable_entity(
            f"Quotations cannot contain more than {MAX_LINES_PER_DOCUMENT} line items."
        )

    await require_visible_crm_account(
        session,
        tenant_id=tenant_id,
        account_id=quote.account_id,
        principal=principal,
        for_share=True,
    )
    book_id = payload.price_book_id or quote.price_book_id
    if book_id is not None:
        await _lock_visible_price_book_for_share(
            session,
            principal=principal,
            price_book_id=book_id,
            currency=quote.currency,
            for_share=True,
        )
    await _lock_products_for_share(session, tenant_id=tenant_id, product_ids=[payload.product_id])

    priced = await validate_and_price_line(
        session,
        tenant_id=tenant_id,
        principal=principal,
        product_id=payload.product_id,
        currency=quote.currency,
        quantity=payload.quantity,
        unit_price=payload.unit_price,
        discount_pct=payload.discount_pct,
        account_id=quote.account_id,
        price_book_id=book_id,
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
        SalesQuotationLine(
            tenant_id=tenant_id,
            quotation_version_id=current_ver.id,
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
            currency=quote.currency,
        )
    )
    await session.flush()
    await _recompute_version_totals(session, tenant_id=tenant_id, version_row=current_ver)
    quote.version += 1
    quote.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.quotation.updated",
        resource_type="sales_quotation",
        resource_id=str(quote.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "quote_number": quote.quote_number,
            "changed_fields": ["lines_added"],
            "grand_total": str(current_ver.grand_total),
        },
    )
    return await _load_quotation_read_bundle(session, tenant_id=tenant_id, quotation=quote)


async def update_quotation_line(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    quotation_id: UUID,
    line_id: UUID,
    payload: QuotationLineUpdate,
    request: Request | None = None,
) -> QuotationDetailRead:
    """Update a draft quotation line; re-price only when pricing inputs change (Amendment A)."""
    tenant_id = principal.active_organization_id
    quote, current_ver = await _get_draft_quotation_and_version(
        session,
        principal=principal,
        quotation_id=quotation_id,
        expected_version=payload.expected_version,
    )
    line = (
        await session.execute(
            select(SalesQuotationLine)
            .where(
                SalesQuotationLine.tenant_id == tenant_id,
                SalesQuotationLine.quotation_version_id == current_ver.id,
                SalesQuotationLine.id == line_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if line is None:
        raise NotFoundError("Quotation line not found.")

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
            payload.discount_pct
            if payload.discount_pct is not None
            else Decimal(line.discount_pct)
        )
        book_id = payload.price_book_id if "price_book_id" in fields_set else quote.price_book_id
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
            account_id=quote.account_id,
            principal=principal,
            for_share=True,
        )
        if book_id is not None:
            await _lock_visible_price_book_for_share(
                session,
                principal=principal,
                price_book_id=book_id,
                currency=quote.currency,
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
            currency=quote.currency,
            quantity=target_qty,
            unit_price=target_unit_price,
            discount_pct=target_discount,
            account_id=quote.account_id,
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
    await _recompute_version_totals(session, tenant_id=tenant_id, version_row=current_ver)
    quote.version += 1
    quote.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.quotation.updated",
        resource_type="sales_quotation",
        resource_id=str(quote.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "quote_number": quote.quote_number,
            "changed_fields": ["lines_updated"],
            "grand_total": str(current_ver.grand_total),
        },
    )
    return await _load_quotation_read_bundle(session, tenant_id=tenant_id, quotation=quote)


async def delete_quotation_line(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    quotation_id: UUID,
    line_id: UUID,
    expected_version: int,
    request: Request | None = None,
) -> QuotationDetailRead:
    """Remove a line from a draft quotation version and re-compact remaining line numbers."""
    tenant_id = principal.active_organization_id
    quote, current_ver = await _get_draft_quotation_and_version(
        session,
        principal=principal,
        quotation_id=quotation_id,
        expected_version=expected_version,
    )
    line = (
        await session.execute(
            select(SalesQuotationLine)
            .where(
                SalesQuotationLine.tenant_id == tenant_id,
                SalesQuotationLine.quotation_version_id == current_ver.id,
                SalesQuotationLine.id == line_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if line is None:
        raise NotFoundError("Quotation line not found.")

    await session.delete(line)
    await session.flush()

    remaining = (
        await session.execute(
            select(SalesQuotationLine)
            .where(
                SalesQuotationLine.tenant_id == tenant_id,
                SalesQuotationLine.quotation_version_id == current_ver.id,
            )
            .order_by(SalesQuotationLine.line_number.asc(), SalesQuotationLine.id.asc())
        )
    ).scalars().all()
    for idx, row in enumerate(remaining, start=1):
        if row.line_number != idx:
            row.line_number = idx

    await _recompute_version_totals(session, tenant_id=tenant_id, version_row=current_ver)
    quote.version += 1
    quote.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.quotation.updated",
        resource_type="sales_quotation",
        resource_id=str(quote.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "quote_number": quote.quote_number,
            "changed_fields": ["lines_deleted"],
            "grand_total": str(current_ver.grand_total),
        },
    )
    return await _load_quotation_read_bundle(session, tenant_id=tenant_id, quotation=quote)


async def send_quotation(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    quotation_id: UUID,
    expected_version: int,
    request: Request | None = None,
) -> QuotationDetailRead:
    """Issue a draft quotation (`draft` -> `sent`) and freeze its current version."""
    tenant_id = principal.active_organization_id
    quote, current_ver = await _get_draft_quotation_and_version(
        session,
        principal=principal,
        quotation_id=quotation_id,
        expected_version=expected_version,
    )
    line_count = int(
        (
            await session.execute(
                select(func.count())
                .select_from(SalesQuotationLine)
                .where(
                    SalesQuotationLine.tenant_id == tenant_id,
                    SalesQuotationLine.quotation_version_id == current_ver.id,
                )
            )
        ).scalar_one()
    )
    if line_count < 1:
        raise ConflictError("Quotation must contain at least one line item before sending.")

    now = datetime.now(UTC)
    quote.status = QuotationStatus.SENT.value
    quote.sent_at = now
    quote.version += 1
    quote.updated_by = principal.user_id
    current_ver.status = QuotationVersionStatus.ISSUED.value
    current_ver.issued_at = now
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.quotation.sent",
        resource_type="sales_quotation",
        resource_id=str(quote.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "quote_number": quote.quote_number,
            "version_number": quote.current_version_number,
            "grand_total": str(current_ver.grand_total),
        },
    )
    return await _load_quotation_read_bundle(session, tenant_id=tenant_id, quotation=quote)


async def accept_quotation(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    quotation_id: UUID,
    expected_version: int,
    idempotency_key: str | None,
    request: Request | None = None,
) -> QuotationDetailRead:
    """Accept an active sent quotation with mandatory Idempotency-Key (`409` if expired)."""
    if not idempotency_key or not idempotency_key.strip():
        raise BadRequestError("Idempotency-Key header is required.")

    tenant_id = principal.active_organization_id
    await _visible_quotation(session, principal=principal, quotation_id=quotation_id)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"sales.quotations.accept:{quotation_id}",
        raw_key=idempotency_key,
        payload={"quotation_id": str(quotation_id), "expected_version": expected_version},
    )
    if replay is not None:
        return QuotationDetailRead.model_validate(replay.body)

    quote = await _visible_quotation(
        session, principal=principal, quotation_id=quotation_id, for_update=True
    )
    if quote.version != expected_version:
        raise ConflictError("Quotation was updated concurrently; refresh and retry.")
    if quote.status != QuotationStatus.SENT.value:
        raise ConflictError("Only sent quotations can be accepted.")

    today_utc = datetime.now(UTC).date()
    if quote.valid_until is not None and quote.valid_until < today_utc:
        raise ConflictError("Quotation has expired and cannot be accepted; revise it first.")

    current_ver = (
        await session.execute(
            select(SalesQuotationVersion)
            .where(
                SalesQuotationVersion.tenant_id == tenant_id,
                SalesQuotationVersion.quotation_id == quote.id,
                SalesQuotationVersion.version_number == quote.current_version_number,
            )
            .with_for_update()
        )
    ).scalar_one()

    now = datetime.now(UTC)
    quote.status = QuotationStatus.ACCEPTED.value
    quote.accepted_at = now
    quote.version += 1
    quote.updated_by = principal.user_id
    current_ver.status = QuotationVersionStatus.ACCEPTED.value
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.quotation.accepted",
        resource_type="sales_quotation",
        resource_id=str(quote.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "quote_number": quote.quote_number,
            "version_number": quote.current_version_number,
            "grand_total": str(current_ver.grand_total),
        },
    )
    detail = await _load_quotation_read_bundle(session, tenant_id=tenant_id, quotation=quote)
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=detail.model_dump(mode="json"),
    )
    return detail


async def reject_quotation(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    quotation_id: UUID,
    payload: QuotationRejectRequest,
    request: Request | None = None,
) -> QuotationDetailRead:
    """Reject a sent quotation with mandatory reason (reason never logged in audit metadata)."""
    tenant_id = principal.active_organization_id
    await _visible_quotation(session, principal=principal, quotation_id=quotation_id)
    quote = await _visible_quotation(
        session, principal=principal, quotation_id=quotation_id, for_update=True
    )
    if quote.version != payload.expected_version:
        raise ConflictError("Quotation was updated concurrently; refresh and retry.")
    if quote.status != QuotationStatus.SENT.value:
        raise ConflictError("Only sent quotations can be rejected.")

    quote.status = QuotationStatus.REJECTED.value
    quote.rejected_at = datetime.now(UTC)
    quote.rejection_reason = payload.rejection_reason
    quote.version += 1
    quote.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.quotation.rejected",
        resource_type="sales_quotation",
        resource_id=str(quote.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "quote_number": quote.quote_number,
            "version_number": quote.current_version_number,
        },
    )
    return await _load_quotation_read_bundle(session, tenant_id=tenant_id, quotation=quote)


async def revise_quotation(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    quotation_id: UUID,
    payload: QuotationReviseRequest,
    request: Request | None = None,
) -> QuotationDetailRead:
    """Create draft revision `v+1` copying prior snapshot lines verbatim without re-pricing."""
    tenant_id = principal.active_organization_id
    await _visible_quotation(session, principal=principal, quotation_id=quotation_id)
    quote = await _visible_quotation(
        session, principal=principal, quotation_id=quotation_id, for_update=True
    )
    if quote.version != payload.expected_version:
        raise ConflictError("Quotation was updated concurrently; refresh and retry.")
    if quote.status not in (
        QuotationStatus.SENT.value,
        QuotationStatus.REJECTED.value,
        QuotationStatus.EXPIRED.value,
    ):
        raise ConflictError(
            "Only sent, rejected, or expired quotations can be revised."
        )

    prior_ver = (
        await session.execute(
            select(SalesQuotationVersion)
            .where(
                SalesQuotationVersion.tenant_id == tenant_id,
                SalesQuotationVersion.quotation_id == quote.id,
                SalesQuotationVersion.version_number == quote.current_version_number,
            )
            .with_for_update()
        )
    ).scalar_one()
    prior_lines = (
        await session.execute(
            select(SalesQuotationLine)
            .where(
                SalesQuotationLine.tenant_id == tenant_id,
                SalesQuotationLine.quotation_version_id == prior_ver.id,
            )
            .order_by(SalesQuotationLine.line_number.asc(), SalesQuotationLine.id.asc())
        )
    ).scalars().all()

    prior_ver.status = QuotationVersionStatus.SUPERSEDED.value
    next_version_number = quote.current_version_number + 1
    new_ver = SalesQuotationVersion(
        tenant_id=tenant_id,
        quotation_id=quote.id,
        version_number=next_version_number,
        status=QuotationVersionStatus.DRAFT.value,
        currency=prior_ver.currency,
        subtotal_amount=prior_ver.subtotal_amount,
        discount_total=prior_ver.discount_total,
        grand_total=prior_ver.grand_total,
        terms_text=(
            payload.terms_text.strip()
            if payload.terms_text and payload.terms_text.strip()
            else prior_ver.terms_text
        ),
        created_by_membership_id=principal.membership_id,
    )
    session.add(new_ver)
    await session.flush()

    # Amendment A: copy prior version line snapshots without re-pricing or product active checks
    for old in prior_lines:
        session.add(
            SalesQuotationLine(
                tenant_id=tenant_id,
                quotation_version_id=new_ver.id,
                product_id=old.product_id,
                price_book_entry_id=old.price_book_entry_id,
                line_number=old.line_number,
                sku_snapshot=old.sku_snapshot,
                name_snapshot=old.name_snapshot,
                description_snapshot=old.description_snapshot,
                unit_of_measure=old.unit_of_measure,
                quantity=old.quantity,
                unit_price=old.unit_price,
                discount_pct=old.discount_pct,
                line_total=old.line_total,
                currency=old.currency,
            )
        )

    quote.status = QuotationStatus.DRAFT.value
    quote.current_version_number = next_version_number
    quote.sent_at = None
    quote.rejected_at = None
    quote.rejection_reason = None
    if "valid_until" in payload.model_fields_set:
        quote.valid_until = payload.valid_until
    quote.version += 1
    quote.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.quotation.revised",
        resource_type="sales_quotation",
        resource_id=str(quote.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "quote_number": quote.quote_number,
            "new_version_number": next_version_number,
            "grand_total": str(new_ver.grand_total),
        },
    )
    return await _load_quotation_read_bundle(session, tenant_id=tenant_id, quotation=quote)


async def cancel_quotation(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    quotation_id: UUID,
    expected_version: int,
    request: Request | None = None,
) -> QuotationDetailRead:
    """Cancel a draft, sent, or rejected quotation (`409` if accepted/expired/cancelled)."""
    tenant_id = principal.active_organization_id
    await _visible_quotation(session, principal=principal, quotation_id=quotation_id)
    quote = await _visible_quotation(
        session, principal=principal, quotation_id=quotation_id, for_update=True
    )
    if quote.version != expected_version:
        raise ConflictError("Quotation was updated concurrently; refresh and retry.")
    if quote.status not in (
        QuotationStatus.DRAFT.value,
        QuotationStatus.SENT.value,
        QuotationStatus.REJECTED.value,
    ):
        raise ConflictError("Quotation cannot be cancelled from its current state.")

    quote.status = QuotationStatus.CANCELLED.value
    quote.version += 1
    quote.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.quotation.cancelled",
        resource_type="sales_quotation",
        resource_id=str(quote.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"quote_number": quote.quote_number},
    )
    return await _load_quotation_read_bundle(session, tenant_id=tenant_id, quotation=quote)


async def delete_quotation(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    quotation_id: UUID,
    request: Request | None = None,
) -> None:
    """Soft-delete a draft or cancelled quotation."""
    tenant_id = principal.active_organization_id
    await _visible_quotation(session, principal=principal, quotation_id=quotation_id)
    quote = await _visible_quotation(
        session, principal=principal, quotation_id=quotation_id, for_update=True
    )
    if quote.status not in (QuotationStatus.DRAFT.value, QuotationStatus.CANCELLED.value):
        raise ConflictError("Only draft or cancelled quotations can be deleted.")

    quote.deleted_at = datetime.now(UTC)
    quote.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.quotation.deleted",
        resource_type="sales_quotation",
        resource_id=str(quote.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"quote_number": quote.quote_number},
    )


async def expire_overdue_quotations_for_tenant(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    today_utc: date | None = None,
) -> int:
    """Idempotently expire overdue sent quotations inside one tenant context."""
    await set_tenant_context(session, tenant_id)
    cutoff = today_utc or datetime.now(UTC).date()
    overdue = (
        await session.execute(
            select(SalesQuotation)
            .where(
                SalesQuotation.tenant_id == tenant_id,
                SalesQuotation.status == QuotationStatus.SENT.value,
                SalesQuotation.valid_until.is_not(None),
                SalesQuotation.valid_until < cutoff,
                SalesQuotation.deleted_at.is_(None),
            )
            .order_by(SalesQuotation.id.asc())
            .with_for_update()
        )
    ).scalars().all()

    for quote in overdue:
        quote.status = QuotationStatus.EXPIRED.value
        quote.version += 1
        await record_audit_event(
            session,
            tenant_id=tenant_id,
            action="sales.quotation.expired",
            resource_type="sales_quotation",
            resource_id=str(quote.id),
            actor_user_id=None,
            actor_membership_id=None,
            request=None,
            metadata={
                "quote_number": quote.quote_number,
                "valid_until": quote.valid_until.isoformat() if quote.valid_until else None,
                "cutoff_utc": cutoff.isoformat(),
            },
        )
    await session.flush()
    return len(overdue)


async def expire_all_overdue_quotations(
    session_factory: object,
    *,
    today_utc: date | None = None,
    tenant_ids: tuple[UUID, ...] | list[UUID] | None = None,
) -> dict[str, int]:
    """Expire overdue sent quotations across provided active tenants (isolating failures)."""
    from sqlalchemy.ext.asyncio import async_sessionmaker

    maker: async_sessionmaker[AsyncSession] = session_factory  # type: ignore[assignment]
    if tenant_ids is None:
        async with maker() as probe:
            bind = probe.get_bind()
            if bind.dialect.name == "postgresql":
                raise RuntimeError(
                    "Cross-tenant quotation expiry requires tenant_ids from the "
                    "tenant_discovery Celery dispatcher on PostgreSQL."
                )
            resolved_ids = list(
                (
                    await probe.scalars(
                        select(Organization.id)
                        .where(
                            Organization.status == OrganizationStatus.ACTIVE.value,
                            Organization.deleted_at.is_(None),
                        )
                        .order_by(Organization.id.asc())
                    )
                ).all()
            )
    else:
        resolved_ids = list(tenant_ids)

    expired_total = 0
    processed = 0
    failed = 0
    for tid in resolved_ids:
        try:
            async with maker.begin() as tenant_session:
                expired_total += await expire_overdue_quotations_for_tenant(
                    tenant_session, tenant_id=tid, today_utc=today_utc
                )
            processed += 1
        except Exception:
            failed += 1
    return {
        "organizations_processed": processed,
        "organizations_failed": failed,
        "expired": expired_total,
    }
