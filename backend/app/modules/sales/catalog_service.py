"""Service layer for Sub-Phase 2E Sales catalog: products, price books, and pricing entries."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import Request
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.common import apply_patch_fields, escape_like_pattern
from app.modules.procurement.models import (
    GoodsReceiptStatus,
    ProcGoodsReceipt,
    ProcGoodsReceiptLine,
    ProcPurchaseOrder,
    ProcPurchaseOrderLine,
    ProcRequisition,
    ProcRequisitionLine,
    PurchaseOrderStatus,
    RequisitionStatus,
)
from app.modules.sales.common import (
    apply_price_book_visibility_filter,
    normalize_currency_or_422,
    require_visible_crm_account,
    unprocessable_entity,
)
from app.modules.sales.models import (
    ProductType,
    QuotationStatus,
    SalesDealLine,
    SalesOrder,
    SalesOrderLine,
    SalesOrderStatus,
    SalesPriceBook,
    SalesPriceBookEntry,
    SalesProduct,
    SalesQuotation,
    SalesQuotationLine,
    SalesQuotationVersion,
)
from app.modules.sales.schemas import (
    PriceBookCreate,
    PriceBookDetailRead,
    PriceBookEntryCreate,
    PriceBookEntryRead,
    PriceBookEntryUpdate,
    PriceBookRead,
    PriceBookUpdate,
    ProductCreate,
    ProductRead,
    ProductUpdate,
)

_PRODUCT_PATCH_FIELDS = (
    "sku",
    "name",
    "description",
    "product_type",
    "unit_of_measure",
    "default_unit_price",
    "currency",
    "is_active",
    "hsn_sac_code",
    "default_tax_rate_id",
)

_PRICE_BOOK_PATCH_FIELDS = (
    "name",
    "code",
    "is_default",
    "is_active",
    "valid_from",
    "valid_to",
)

_ENTRY_PATCH_FIELDS = (
    "min_quantity",
    "unit_price",
    "max_discount_pct",
    "is_active",
)


# --- Products ---


async def list_products(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    q: str | None = None,
    is_active: bool | None = None,
    product_type: ProductType | None = None,
    currency: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[SalesProduct], int]:
    """List tenant catalog products with safe search and filtering."""
    base_stmt = select(SalesProduct).where(
        SalesProduct.tenant_id == tenant_id,
        SalesProduct.deleted_at.is_(None),
    )
    if is_active is not None:
        base_stmt = base_stmt.where(SalesProduct.is_active.is_(is_active))
    if product_type is not None:
        base_stmt = base_stmt.where(SalesProduct.product_type == product_type.value)
    if currency is not None:
        norm_ccy = normalize_currency_or_422(currency)
        base_stmt = base_stmt.where(SalesProduct.currency == norm_ccy)
    if q:
        pattern = escape_like_pattern(q)
        base_stmt = base_stmt.where(
            or_(
                SalesProduct.sku.ilike(pattern, escape="\\"),
                SalesProduct.name.ilike(pattern, escape="\\"),
            )
        )

    total = int(
        (await session.execute(select(func.count()).select_from(base_stmt.subquery()))).scalar_one()
    )
    rows = (
        await session.execute(
            base_stmt.order_by(
                SalesProduct.name.asc(),
                SalesProduct.sku.asc(),
                SalesProduct.id.asc(),
            )
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()
    return list(rows), total


async def create_product(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: ProductCreate,
    idempotency_key: str | None = None,
    request: Request | None = None,
) -> ProductRead:
    """Create a catalog product with duplicate SKU detection and optional idempotency."""
    tenant_id = principal.active_organization_id

    idem_id: UUID | None = None
    if idempotency_key and idempotency_key.strip():
        idem_id, replay = await begin_idempotency(
            session,
            tenant_id=tenant_id,
            actor_user_id=principal.user_id,
            scope="sales.products.create",
            raw_key=idempotency_key,
            payload=payload.model_dump(mode="json"),
        )
        if replay is not None:
            return ProductRead.model_validate(replay.body)

    dup = (
        await session.execute(
            select(SalesProduct.id).where(
                SalesProduct.tenant_id == tenant_id,
                func.lower(SalesProduct.sku) == payload.sku.lower(),
                SalesProduct.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise ConflictError(f"A catalog product with SKU {payload.sku!r} already exists.")

    if payload.default_tax_rate_id is not None:
        from app.modules.ar.models import FinTaxRate

        tr_ok = await session.scalar(
            select(FinTaxRate.id).where(
                FinTaxRate.tenant_id == tenant_id,
                FinTaxRate.id == payload.default_tax_rate_id,
                FinTaxRate.deleted_at.is_(None),
            )
        )
        if tr_ok is None:
            raise NotFoundError("Default tax rate not found.")

    product = SalesProduct(
        tenant_id=tenant_id,
        sku=payload.sku,
        name=payload.name,
        description=payload.description,
        product_type=payload.product_type.value,
        unit_of_measure=payload.unit_of_measure,
        default_unit_price=payload.default_unit_price,
        currency=payload.currency,
        is_active=payload.is_active,
        hsn_sac_code=payload.hsn_sac_code,
        default_tax_rate_id=payload.default_tax_rate_id,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(product)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError("Product SKU conflicts with an existing catalog item.") from exc

    result = ProductRead.model_validate(product)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.product.created",
        resource_type="sales_product",
        resource_id=str(product.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "sku": product.sku,
            "product_type": product.product_type,
            "currency": product.currency,
            "default_unit_price": str(product.default_unit_price),
            "is_active": product.is_active,
        },
    )
    if idem_id is not None:
        await complete_idempotency(
            session,
            idempotency_id=idem_id,
            response_status=201,
            response_body=result.model_dump(mode="json"),
        )
    return result


async def get_product(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    product_id: UUID,
) -> SalesProduct:
    """Fetch an active (non-deleted) catalog product."""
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
    return product


async def update_product(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    product_id: UUID,
    payload: ProductUpdate,
    request: Request | None = None,
) -> ProductRead:
    """Update product fields using explicit `model_fields_set` semantics."""
    tenant_id = principal.active_organization_id
    product = (
        await session.execute(
            select(SalesProduct)
            .where(
                SalesProduct.tenant_id == tenant_id,
                SalesProduct.id == product_id,
                SalesProduct.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if product is None:
        raise NotFoundError("Product not found.")

    changed = apply_patch_fields(product, payload, _PRODUCT_PATCH_FIELDS)
    if (
        "default_tax_rate_id" in changed
        and product.default_tax_rate_id is not None
    ):
        from app.modules.ar.models import FinTaxRate

        tr_ok = await session.scalar(
            select(FinTaxRate.id).where(
                FinTaxRate.tenant_id == tenant_id,
                FinTaxRate.id == product.default_tax_rate_id,
                FinTaxRate.deleted_at.is_(None),
            )
        )
        if tr_ok is None:
            raise NotFoundError("Default tax rate not found.")
    if isinstance(product.product_type, ProductType):
        product.product_type = product.product_type.value
    product.updated_by = principal.user_id

    if "sku" in changed:
        dup = (
            await session.execute(
                select(SalesProduct.id).where(
                    SalesProduct.tenant_id == tenant_id,
                    func.lower(SalesProduct.sku) == product.sku.lower(),
                    SalesProduct.id != product.id,
                    SalesProduct.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise ConflictError(f"A catalog product with SKU {product.sku!r} already exists.")

    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError("Product SKU conflicts with an existing catalog item.") from exc

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.product.updated",
        resource_type="sales_product",
        resource_id=str(product.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "sku": product.sku,
            "changed_fields": changed,
            "currency": product.currency,
            "is_active": product.is_active,
        },
    )
    await session.refresh(product)
    return ProductRead.model_validate(product)


async def delete_product(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    product_id: UUID,
    request: Request | None = None,
) -> None:
    """Soft-delete an unused catalog product (409 if active entries/deal/draft lines exist)."""
    tenant_id = principal.active_organization_id
    product = (
        await session.execute(
            select(SalesProduct)
            .where(
                SalesProduct.tenant_id == tenant_id,
                SalesProduct.id == product_id,
                SalesProduct.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if product is None:
        raise NotFoundError("Product not found.")

    active_entries = int(
        (
            await session.execute(
                select(func.count())
                .select_from(SalesPriceBookEntry)
                .where(
                    SalesPriceBookEntry.tenant_id == tenant_id,
                    SalesPriceBookEntry.product_id == product.id,
                    SalesPriceBookEntry.deleted_at.is_(None),
                )
            )
        ).scalar_one()
    )
    if active_entries > 0:
        raise ConflictError(
            "Cannot delete product while active price book entries reference it."
        )

    active_deal_lines = int(
        (
            await session.execute(
                select(func.count())
                .select_from(SalesDealLine)
                .where(
                    SalesDealLine.tenant_id == tenant_id,
                    SalesDealLine.product_id == product.id,
                    SalesDealLine.deleted_at.is_(None),
                )
            )
        ).scalar_one()
    )
    if active_deal_lines > 0:
        raise ConflictError("Cannot delete product while active deal line items reference it.")

    active_quote_lines = int(
        (
            await session.execute(
                select(func.count())
                .select_from(SalesQuotationLine)
                .join(
                    SalesQuotationVersion,
                    (SalesQuotationVersion.tenant_id == SalesQuotationLine.tenant_id)
                    & (SalesQuotationVersion.id == SalesQuotationLine.quotation_version_id),
                )
                .join(
                    SalesQuotation,
                    (SalesQuotation.tenant_id == SalesQuotationVersion.tenant_id)
                    & (SalesQuotation.id == SalesQuotationVersion.quotation_id),
                )
                .where(
                    SalesQuotationLine.tenant_id == tenant_id,
                    SalesQuotationLine.product_id == product.id,
                    SalesQuotation.deleted_at.is_(None),
                    SalesQuotation.status.in_(
                        (QuotationStatus.DRAFT.value, QuotationStatus.SENT.value)
                    ),
                )
            )
        ).scalar_one()
    )
    if active_quote_lines > 0:
        raise ConflictError(
            "Cannot delete product while draft or sent quotations reference it."
        )

    active_order_lines = int(
        (
            await session.execute(
                select(func.count())
                .select_from(SalesOrderLine)
                .join(
                    SalesOrder,
                    (SalesOrder.tenant_id == SalesOrderLine.tenant_id)
                    & (SalesOrder.id == SalesOrderLine.order_id),
                )
                .where(
                    SalesOrderLine.tenant_id == tenant_id,
                    SalesOrderLine.product_id == product.id,
                    SalesOrder.deleted_at.is_(None),
                    SalesOrder.status == SalesOrderStatus.DRAFT.value,
                )
            )
        ).scalar_one()
    )
    if active_order_lines > 0:
        raise ConflictError("Cannot delete product while draft sales orders reference it.")

    open_pr_lines = int(
        (
            await session.execute(
                select(func.count())
                .select_from(ProcRequisitionLine)
                .join(
                    ProcRequisition,
                    (ProcRequisition.tenant_id == ProcRequisitionLine.tenant_id)
                    & (ProcRequisition.id == ProcRequisitionLine.requisition_id),
                )
                .where(
                    ProcRequisitionLine.tenant_id == tenant_id,
                    ProcRequisitionLine.product_id == product.id,
                    ProcRequisition.deleted_at.is_(None),
                    ProcRequisition.status.in_(
                        (
                            RequisitionStatus.DRAFT.value,
                            RequisitionStatus.SUBMITTED.value,
                            RequisitionStatus.APPROVED.value,
                        )
                    ),
                )
            )
        ).scalar_one()
    )
    if open_pr_lines > 0:
        raise ConflictError("Cannot delete product referenced by open purchase requisitions.")

    open_po_lines = int(
        (
            await session.execute(
                select(func.count())
                .select_from(ProcPurchaseOrderLine)
                .join(
                    ProcPurchaseOrder,
                    (ProcPurchaseOrder.tenant_id == ProcPurchaseOrderLine.tenant_id)
                    & (ProcPurchaseOrder.id == ProcPurchaseOrderLine.purchase_order_id),
                )
                .where(
                    ProcPurchaseOrderLine.tenant_id == tenant_id,
                    ProcPurchaseOrderLine.product_id == product.id,
                    ProcPurchaseOrder.deleted_at.is_(None),
                    ProcPurchaseOrder.status.in_(
                        (
                            PurchaseOrderStatus.DRAFT.value,
                            PurchaseOrderStatus.APPROVED.value,
                            PurchaseOrderStatus.SENT.value,
                            PurchaseOrderStatus.PARTIALLY_RECEIVED.value,
                        )
                    ),
                )
            )
        ).scalar_one()
    )
    if open_po_lines > 0:
        raise ConflictError("Cannot delete product referenced by open purchase orders.")

    draft_grn_lines = int(
        (
            await session.execute(
                select(func.count())
                .select_from(ProcGoodsReceiptLine)
                .join(
                    ProcGoodsReceipt,
                    (ProcGoodsReceipt.tenant_id == ProcGoodsReceiptLine.tenant_id)
                    & (ProcGoodsReceipt.id == ProcGoodsReceiptLine.goods_receipt_id),
                )
                .where(
                    ProcGoodsReceiptLine.tenant_id == tenant_id,
                    ProcGoodsReceiptLine.product_id == product.id,
                    ProcGoodsReceipt.deleted_at.is_(None),
                    ProcGoodsReceipt.status == GoodsReceiptStatus.DRAFT.value,
                )
            )
        ).scalar_one()
    )
    if draft_grn_lines > 0:
        raise ConflictError("Cannot delete product referenced by draft goods receipts.")

    product.deleted_at = datetime.now(UTC)
    product.is_active = False
    product.updated_by = principal.user_id
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.product.deleted",
        resource_type="sales_product",
        resource_id=str(product.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"sku": product.sku, "currency": product.currency},
    )


# --- Price Books & Entries ---


def _validate_book_rules(
    *,
    account_id: UUID | None,
    is_default: bool,
    valid_from: object,
    valid_to: object,
) -> None:
    if is_default and account_id is not None:
        raise unprocessable_entity("Customer price books cannot be marked as tenant defaults.")
    if is_default and (valid_from is not None or valid_to is not None):
        raise unprocessable_entity("Default price books cannot specify validity dates.")
    if valid_from is not None and valid_to is not None and valid_to < valid_from:  # type: ignore[operator]
        raise unprocessable_entity("valid_to cannot precede valid_from.")


async def list_price_books(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    is_active: bool | None = None,
    is_default: bool | None = None,
    currency: str | None = None,
    account_id: UUID | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[SalesPriceBook], int]:
    """List global and caller-visible customer price books."""
    tenant_id = principal.active_organization_id
    stmt = select(SalesPriceBook).where(
        SalesPriceBook.tenant_id == tenant_id,
        SalesPriceBook.deleted_at.is_(None),
    )
    stmt = apply_price_book_visibility_filter(stmt, SalesPriceBook, principal)

    if is_active is not None:
        stmt = stmt.where(SalesPriceBook.is_active.is_(is_active))
    if is_default is not None:
        stmt = stmt.where(SalesPriceBook.is_default.is_(is_default))
    if currency is not None:
        stmt = stmt.where(SalesPriceBook.currency == normalize_currency_or_422(currency))
    if account_id is not None:
        stmt = stmt.where(SalesPriceBook.account_id == account_id)
    if q:
        pattern = escape_like_pattern(q)
        stmt = stmt.where(
            or_(
                SalesPriceBook.code.ilike(pattern, escape="\\"),
                SalesPriceBook.name.ilike(pattern, escape="\\"),
            )
        )

    total = int(
        (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    )
    rows = (
        await session.execute(
            stmt.order_by(
                SalesPriceBook.is_default.desc(),
                SalesPriceBook.name.asc(),
                SalesPriceBook.id.asc(),
            )
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()
    return list(rows), total


async def create_price_book(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: PriceBookCreate,
    idempotency_key: str | None = None,
    request: Request | None = None,
) -> PriceBookRead:
    """Create a default, promotional, or customer-specific price book."""
    tenant_id = principal.active_organization_id
    _validate_book_rules(
        account_id=payload.account_id,
        is_default=payload.is_default,
        valid_from=payload.valid_from,
        valid_to=payload.valid_to,
    )

    # Amendment E: plain visibility check -> idempotency -> FOR SHARE lock on account
    if payload.account_id is not None:
        await require_visible_crm_account(
            session,
            tenant_id=tenant_id,
            account_id=payload.account_id,
            principal=principal,
        )

    idem_id: UUID | None = None
    if idempotency_key and idempotency_key.strip():
        idem_id, replay = await begin_idempotency(
            session,
            tenant_id=tenant_id,
            actor_user_id=principal.user_id,
            scope="sales.price_books.create",
            raw_key=idempotency_key,
            payload=payload.model_dump(mode="json"),
        )
        if replay is not None:
            return PriceBookRead.model_validate(replay.body)

    if payload.account_id is not None:
        await require_visible_crm_account(
            session,
            tenant_id=tenant_id,
            account_id=payload.account_id,
            principal=principal,
            for_share=True,
        )

    await _check_price_book_uniqueness(
        session,
        tenant_id=tenant_id,
        code=payload.code,
        currency=payload.currency,
        is_default=payload.is_default,
        is_active=payload.is_active,
        account_id=payload.account_id,
        exclude_book_id=None,
    )

    book = SalesPriceBook(
        tenant_id=tenant_id,
        name=payload.name,
        code=payload.code,
        account_id=payload.account_id,
        currency=payload.currency,
        is_default=payload.is_default,
        is_active=payload.is_active,
        valid_from=payload.valid_from,
        valid_to=payload.valid_to,
        version=1,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(book)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError("Price book conflicts with an existing price book rule.") from exc

    result = PriceBookRead.model_validate(book)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.price_book.created",
        resource_type="sales_price_book",
        resource_id=str(book.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "code": book.code,
            "currency": book.currency,
            "is_default": book.is_default,
            "is_active": book.is_active,
            "account_id": str(book.account_id) if book.account_id else None,
        },
    )
    if idem_id is not None:
        await complete_idempotency(
            session,
            idempotency_id=idem_id,
            response_status=201,
            response_body=result.model_dump(mode="json"),
        )
    return result


async def _check_price_book_uniqueness(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    code: str,
    currency: str,
    is_default: bool,
    is_active: bool,
    account_id: UUID | None,
    exclude_book_id: UUID | None,
) -> None:
    code_stmt = select(SalesPriceBook.id).where(
        SalesPriceBook.tenant_id == tenant_id,
        func.lower(SalesPriceBook.code) == code.lower(),
        SalesPriceBook.deleted_at.is_(None),
    )
    if exclude_book_id is not None:
        code_stmt = code_stmt.where(SalesPriceBook.id != exclude_book_id)
    if (await session.execute(code_stmt)).scalar_one_or_none() is not None:
        raise ConflictError(f"A price book with code {code!r} already exists.")

    if is_default:
        def_stmt = select(SalesPriceBook.id).where(
            SalesPriceBook.tenant_id == tenant_id,
            SalesPriceBook.currency == currency,
            SalesPriceBook.is_default.is_(True),
            SalesPriceBook.deleted_at.is_(None),
        )
        if exclude_book_id is not None:
            def_stmt = def_stmt.where(SalesPriceBook.id != exclude_book_id)
        if (await session.execute(def_stmt)).scalar_one_or_none() is not None:
            raise ConflictError(f"A default price book for currency {currency} already exists.")

    if account_id is not None and is_active:
        acc_stmt = select(SalesPriceBook.id).where(
            SalesPriceBook.tenant_id == tenant_id,
            SalesPriceBook.account_id == account_id,
            SalesPriceBook.currency == currency,
            SalesPriceBook.is_active.is_(True),
            SalesPriceBook.deleted_at.is_(None),
        )
        if exclude_book_id is not None:
            acc_stmt = acc_stmt.where(SalesPriceBook.id != exclude_book_id)
        if (await session.execute(acc_stmt)).scalar_one_or_none() is not None:
            raise ConflictError(
                f"An active price book for this account in {currency} already exists."
            )


async def _get_visible_price_book(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    price_book_id: UUID,
    for_update: bool = False,
    for_share: bool = False,
) -> SalesPriceBook:
    tenant_id = principal.active_organization_id
    stmt = select(SalesPriceBook).where(
        SalesPriceBook.tenant_id == tenant_id,
        SalesPriceBook.id == price_book_id,
        SalesPriceBook.deleted_at.is_(None),
    )
    stmt = apply_price_book_visibility_filter(stmt, SalesPriceBook, principal)
    if for_update:
        stmt = stmt.with_for_update()
    elif for_share and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)

    book = (await session.execute(stmt)).scalar_one_or_none()
    if book is None:
        raise NotFoundError("Price book not found.")
    return book


async def get_price_book_detail(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    price_book_id: UUID,
) -> PriceBookDetailRead:
    """Fetch a price book and its non-deleted entries (`404` if linked account is hidden)."""
    book = await _get_visible_price_book(
        session,
        principal=principal,
        price_book_id=price_book_id,
    )
    rows = (
        await session.execute(
            select(SalesPriceBookEntry, SalesProduct.sku, SalesProduct.name)
            .join(
                SalesProduct,
                (SalesProduct.tenant_id == SalesPriceBookEntry.tenant_id)
                & (SalesProduct.id == SalesPriceBookEntry.product_id),
            )
            .where(
                SalesPriceBookEntry.tenant_id == principal.active_organization_id,
                SalesPriceBookEntry.price_book_id == book.id,
                SalesPriceBookEntry.deleted_at.is_(None),
            )
            .order_by(SalesProduct.name.asc(), SalesPriceBookEntry.min_quantity.asc())
        )
    ).all()

    entries = [
        PriceBookEntryRead(
            id=entry.id,
            price_book_id=entry.price_book_id,
            product_id=entry.product_id,
            product_sku=sku,
            product_name=name,
            min_quantity=entry.min_quantity,
            unit_price=entry.unit_price,
            max_discount_pct=entry.max_discount_pct,
            is_active=entry.is_active,
            created_at=entry.created_at,
            updated_at=entry.updated_at,
        )
        for entry, sku, name in rows
    ]
    return PriceBookDetailRead(
        id=book.id,
        name=book.name,
        code=book.code,
        account_id=book.account_id,
        currency=book.currency,
        is_default=book.is_default,
        is_active=book.is_active,
        valid_from=book.valid_from,
        valid_to=book.valid_to,
        version=book.version,
        created_at=book.created_at,
        updated_at=book.updated_at,
        entries=entries,
    )


async def update_price_book(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    price_book_id: UUID,
    payload: PriceBookUpdate,
    request: Request | None = None,
) -> PriceBookRead:
    """Update a price book header enforcing optimistic lock `expected_version` and invariants."""
    tenant_id = principal.active_organization_id
    await _get_visible_price_book(session, principal=principal, price_book_id=price_book_id)
    book = await _get_visible_price_book(
        session,
        principal=principal,
        price_book_id=price_book_id,
        for_update=True,
    )
    if book.version != payload.expected_version:
        raise ConflictError("Price book was updated concurrently; refresh and retry.")

    changed = apply_patch_fields(book, payload, _PRICE_BOOK_PATCH_FIELDS)
    _validate_book_rules(
        account_id=book.account_id,
        is_default=book.is_default,
        valid_from=book.valid_from,
        valid_to=book.valid_to,
    )
    await _check_price_book_uniqueness(
        session,
        tenant_id=tenant_id,
        code=book.code,
        currency=book.currency,
        is_default=book.is_default,
        is_active=book.is_active,
        account_id=book.account_id,
        exclude_book_id=book.id,
    )
    book.version += 1
    book.updated_by = principal.user_id
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError("Price book conflicts with an existing price book rule.") from exc

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.price_book.updated",
        resource_type="sales_price_book",
        resource_id=str(book.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "code": book.code,
            "changed_fields": changed,
            "is_default": book.is_default,
            "is_active": book.is_active,
            "version": book.version,
        },
    )
    await session.refresh(book)
    return PriceBookRead.model_validate(book)


async def delete_price_book(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    price_book_id: UUID,
    request: Request | None = None,
) -> None:
    """Soft-delete a non-default price book after checking draft quotation references."""
    tenant_id = principal.active_organization_id
    await _get_visible_price_book(session, principal=principal, price_book_id=price_book_id)
    book = await _get_visible_price_book(
        session,
        principal=principal,
        price_book_id=price_book_id,
        for_update=True,
    )
    if book.is_default:
        raise ConflictError("Default price books cannot be deleted.")

    draft_quote_refs = int(
        (
            await session.execute(
                select(func.count())
                .select_from(SalesQuotation)
                .where(
                    SalesQuotation.tenant_id == tenant_id,
                    SalesQuotation.price_book_id == book.id,
                    SalesQuotation.deleted_at.is_(None),
                    SalesQuotation.status.in_(
                        (QuotationStatus.DRAFT.value, QuotationStatus.SENT.value)
                    ),
                )
            )
        ).scalar_one()
    )
    if draft_quote_refs > 0:
        raise ConflictError(
            "Cannot delete price book while draft or sent quotations reference it."
        )

    now = datetime.now(UTC)
    book.deleted_at = now
    book.is_active = False
    book.updated_by = principal.user_id
    await session.execute(
        update(SalesPriceBookEntry)
        .where(
            SalesPriceBookEntry.tenant_id == tenant_id,
            SalesPriceBookEntry.price_book_id == book.id,
            SalesPriceBookEntry.deleted_at.is_(None),
        )
        .values(deleted_at=now, is_active=False, updated_by=principal.user_id)
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.price_book.deleted",
        resource_type="sales_price_book",
        resource_id=str(book.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"code": book.code, "currency": book.currency},
    )


async def create_price_book_entry(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    price_book_id: UUID,
    payload: PriceBookEntryCreate,
    request: Request | None = None,
) -> PriceBookEntryRead:
    """Add a quantity-tiered entry for any catalog product inside a visible price book."""
    tenant_id = principal.active_organization_id
    await _get_visible_price_book(session, principal=principal, price_book_id=price_book_id)
    book = await _get_visible_price_book(
        session,
        principal=principal,
        price_book_id=price_book_id,
        for_share=True,
    )

    prod_stmt = select(SalesProduct).where(
        SalesProduct.tenant_id == tenant_id,
        SalesProduct.id == payload.product_id,
        SalesProduct.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        prod_stmt = prod_stmt.with_for_update(read=True)
    product = (await session.execute(prod_stmt)).scalar_one_or_none()
    if product is None:
        raise NotFoundError("Product not found.")

    dup = (
        await session.execute(
            select(SalesPriceBookEntry.id).where(
                SalesPriceBookEntry.tenant_id == tenant_id,
                SalesPriceBookEntry.price_book_id == book.id,
                SalesPriceBookEntry.product_id == product.id,
                SalesPriceBookEntry.min_quantity == Decimal(payload.min_quantity),
                SalesPriceBookEntry.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise ConflictError(
            "An entry for this product and minimum quantity already exists in this price book."
        )

    entry = SalesPriceBookEntry(
        tenant_id=tenant_id,
        price_book_id=book.id,
        product_id=product.id,
        min_quantity=payload.min_quantity,
        unit_price=payload.unit_price,
        max_discount_pct=payload.max_discount_pct,
        is_active=payload.is_active,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(entry)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError("Duplicate product tier in price book.") from exc

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.price_book_entry.created",
        resource_type="sales_price_book_entry",
        resource_id=str(entry.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "price_book_id": str(book.id),
            "product_id": str(product.id),
            "currency": book.currency,
            "min_quantity": str(entry.min_quantity),
            "unit_price": str(entry.unit_price),
        },
    )
    return PriceBookEntryRead(
        id=entry.id,
        price_book_id=entry.price_book_id,
        product_id=entry.product_id,
        product_sku=product.sku,
        product_name=product.name,
        min_quantity=entry.min_quantity,
        unit_price=entry.unit_price,
        max_discount_pct=entry.max_discount_pct,
        is_active=entry.is_active,
        created_at=entry.created_at,
        updated_at=entry.updated_at,
    )


async def update_price_book_entry(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    price_book_id: UUID,
    entry_id: UUID,
    payload: PriceBookEntryUpdate,
    request: Request | None = None,
) -> PriceBookEntryRead:
    """Update pricing, minimum quantity tier, discount cap, or active state on an entry."""
    tenant_id = principal.active_organization_id
    book = await _get_visible_price_book(
        session,
        principal=principal,
        price_book_id=price_book_id,
        for_share=True,
    )
    entry = (
        await session.execute(
            select(SalesPriceBookEntry)
            .where(
                SalesPriceBookEntry.tenant_id == tenant_id,
                SalesPriceBookEntry.price_book_id == book.id,
                SalesPriceBookEntry.id == entry_id,
                SalesPriceBookEntry.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if entry is None:
        raise NotFoundError("Price book entry not found.")

    changed = apply_patch_fields(entry, payload, _ENTRY_PATCH_FIELDS)
    entry.updated_by = principal.user_id

    if "min_quantity" in changed:
        dup = (
            await session.execute(
                select(SalesPriceBookEntry.id).where(
                    SalesPriceBookEntry.tenant_id == tenant_id,
                    SalesPriceBookEntry.price_book_id == book.id,
                    SalesPriceBookEntry.product_id == entry.product_id,
                    SalesPriceBookEntry.min_quantity == entry.min_quantity,
                    SalesPriceBookEntry.id != entry.id,
                    SalesPriceBookEntry.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise ConflictError(
                "An entry for this product and minimum quantity already exists in this price book."
            )

    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError("Duplicate product tier in price book.") from exc

    product = (
        await session.execute(
            select(SalesProduct).where(
                SalesProduct.tenant_id == tenant_id,
                SalesProduct.id == entry.product_id,
            )
        )
    ).scalar_one()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.price_book_entry.updated",
        resource_type="sales_price_book_entry",
        resource_id=str(entry.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "price_book_id": str(book.id),
            "product_id": str(entry.product_id),
            "changed_fields": changed,
            "currency": book.currency,
        },
    )
    await session.refresh(entry)
    return PriceBookEntryRead(
        id=entry.id,
        price_book_id=entry.price_book_id,
        product_id=entry.product_id,
        product_sku=product.sku,
        product_name=product.name,
        min_quantity=entry.min_quantity,
        unit_price=entry.unit_price,
        max_discount_pct=entry.max_discount_pct,
        is_active=entry.is_active,
        created_at=entry.created_at,
        updated_at=entry.updated_at,
    )


async def delete_price_book_entry(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    price_book_id: UUID,
    entry_id: UUID,
    request: Request | None = None,
) -> None:
    """Soft-delete a price book entry cleanly."""
    tenant_id = principal.active_organization_id
    book = await _get_visible_price_book(
        session,
        principal=principal,
        price_book_id=price_book_id,
        for_share=True,
    )
    entry = (
        await session.execute(
            select(SalesPriceBookEntry)
            .where(
                SalesPriceBookEntry.tenant_id == tenant_id,
                SalesPriceBookEntry.price_book_id == book.id,
                SalesPriceBookEntry.id == entry_id,
                SalesPriceBookEntry.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if entry is None:
        raise NotFoundError("Price book entry not found.")

    entry.deleted_at = datetime.now(UTC)
    entry.is_active = False
    entry.updated_by = principal.user_id
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.price_book_entry.deleted",
        resource_type="sales_price_book_entry",
        resource_id=str(entry.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "price_book_id": str(book.id),
            "product_id": str(entry.product_id),
            "currency": book.currency,
        },
    )
