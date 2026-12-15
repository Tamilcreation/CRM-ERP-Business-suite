"""Service layer for Sub-Phase 3B Suppliers."""

from datetime import UTC, datetime
from uuid import UUID

from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.authentication.rate_limit import _enforce_redis_window_limit
from app.modules.crm.common import (
    EXPORT_MAX_ROWS,
    apply_patch_fields,
    escape_like_pattern,
    render_csv_rows,
)
from app.modules.crm.schemas import validate_iso_currency
from app.modules.procurement.common import (
    get_procurement_org_policy,
    require_idempotency_key,
    require_permission_code,
)
from app.modules.procurement.models import (
    GoodsReceiptStatus,
    ProcGoodsReceipt,
    ProcPurchaseOrder,
    ProcRequisition,
    ProcRequisitionLine,
    ProcSupplier,
    PurchaseOrderStatus,
    RequisitionStatus,
)
from app.modules.procurement.schemas import SupplierCreate, SupplierRead, SupplierUpdate
from fastapi import Request, status
from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession


def _supplier_filtered_query(
    *,
    tenant_id: UUID,
    is_active: bool | None = None,
    currency: str | None = None,
    q: str | None = None,
) -> list[ColumnElement[bool]]:
    filters: list[ColumnElement[bool]] = [
        ProcSupplier.tenant_id == tenant_id,
        ProcSupplier.deleted_at.is_(None),
    ]
    if is_active is not None:
        filters.append(ProcSupplier.is_active.is_(is_active))
    if currency:
        normalized_currency = validate_iso_currency(currency)
        filters.append(ProcSupplier.currency == normalized_currency)
    if q and q.strip():
        pattern = escape_like_pattern(q)
        filters.append(
            or_(
                ProcSupplier.code.ilike(pattern, escape="\\"),
                ProcSupplier.name.ilike(pattern, escape="\\"),
                ProcSupplier.legal_name.ilike(pattern, escape="\\"),
                ProcSupplier.contact_name.ilike(pattern, escape="\\"),
            )
        )
    return filters


async def list_suppliers(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    limit: int = 50,
    offset: int = 0,
    is_active: bool | None = None,
    currency: str | None = None,
    q: str | None = None,
) -> tuple[list[SupplierRead], int]:
    """List non-deleted tenant suppliers with search and currency filters."""
    filters = _supplier_filtered_query(
        tenant_id=tenant_id,
        is_active=is_active,
        currency=currency,
        q=q,
    )
    total = int(
        (
            await session.execute(select(func.count()).select_from(ProcSupplier).where(*filters))
        ).scalar_one()
    )
    rows = list(
        (
            await session.execute(
                select(ProcSupplier)
                .where(*filters)
                .order_by(ProcSupplier.code.asc(), ProcSupplier.id.asc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return [SupplierRead.model_validate(row) for row in rows], total


async def _get_supplier_model(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    supplier_id: UUID,
    for_update: bool = False,
) -> ProcSupplier:
    stmt = select(ProcSupplier).where(
        ProcSupplier.tenant_id == tenant_id,
        ProcSupplier.id == supplier_id,
        ProcSupplier.deleted_at.is_(None),
    )
    if for_update:
        stmt = stmt.with_for_update()
    supplier = (await session.execute(stmt)).scalar_one_or_none()
    if supplier is None:
        raise NotFoundError("Supplier not found.")
    return supplier


async def get_supplier(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    supplier_id: UUID,
) -> SupplierRead:
    """Return a single active or inactive non-deleted supplier."""
    supplier = await _get_supplier_model(session, tenant_id=tenant_id, supplier_id=supplier_id)
    return SupplierRead.model_validate(supplier)


async def create_supplier(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: SupplierCreate,
    idempotency_key: str | None,
    request: Request | None = None,
) -> SupplierRead:
    """Create a tenant-wide supplier master record with mandatory Idempotency-Key."""
    require_permission_code(principal, "procurement:suppliers:manage")
    raw_key = require_idempotency_key(idempotency_key)
    tenant_id = principal.active_organization_id

    idempotency_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="proc.sup.create",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission_code(principal, "procurement:suppliers:manage")
        return SupplierRead.model_validate(replay.body)

    _, _, default_currency = await get_procurement_org_policy(
        session,
        tenant_id=tenant_id,
        for_share=True,
    )

    existing = (
        await session.execute(
            select(ProcSupplier.id).where(
                ProcSupplier.tenant_id == tenant_id,
                func.lower(ProcSupplier.code) == payload.code.lower(),
                ProcSupplier.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(f"Supplier code '{payload.code}' already exists.")

    supplier = ProcSupplier(
        tenant_id=tenant_id,
        code=payload.code,
        name=payload.name,
        legal_name=payload.legal_name.strip() if payload.legal_name else None,
        email=payload.email.strip() if payload.email else None,
        phone=payload.phone.strip() if payload.phone else None,
        website=payload.website.strip() if payload.website else None,
        contact_name=payload.contact_name.strip() if payload.contact_name else None,
        contact_email=payload.contact_email.strip() if payload.contact_email else None,
        contact_phone=payload.contact_phone.strip() if payload.contact_phone else None,
        address=payload.address,
        payment_terms_days=payload.payment_terms_days,
        payment_terms_label=(
            payload.payment_terms_label.strip() if payload.payment_terms_label else None
        ),
        currency=payload.currency or default_currency,
        tax_id=payload.tax_id.strip() if payload.tax_id else None,
        tax_registration_type=(
            payload.tax_registration_type.strip() if payload.tax_registration_type else None
        ),
        country_code=payload.country_code,
        state_code=payload.state_code.strip() if payload.state_code else None,
        notes=payload.notes.strip() if payload.notes else None,
        is_active=payload.is_active,
        version=1,
    )
    session.add(supplier)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(f"Supplier code '{payload.code}' already exists.") from exc

    result = SupplierRead.model_validate(supplier)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.supplier.created",
        resource_type="proc_supplier",
        resource_id=str(supplier.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "id": str(supplier.id),
            "code": supplier.code,
            "currency": supplier.currency,
            "is_active": supplier.is_active,
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idempotency_id,
        response_status=status.HTTP_201_CREATED,
        response_body=result.model_dump(mode="json"),
    )
    return result


_SUPPLIER_PATCH_FIELDS: tuple[str, ...] = (
    "code",
    "name",
    "legal_name",
    "email",
    "phone",
    "website",
    "contact_name",
    "contact_email",
    "contact_phone",
    "address",
    "payment_terms_days",
    "payment_terms_label",
    "currency",
    "tax_id",
    "tax_registration_type",
    "country_code",
    "state_code",
    "notes",
    "is_active",
)


async def update_supplier(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    supplier_id: UUID,
    payload: SupplierUpdate,
    request: Request | None = None,
) -> SupplierRead:
    """Update supplier fields with optimistic version check."""
    require_permission_code(principal, "procurement:suppliers:manage")
    tenant_id = principal.active_organization_id

    supplier = await _get_supplier_model(
        session,
        tenant_id=tenant_id,
        supplier_id=supplier_id,
        for_update=True,
    )
    if supplier.version != payload.expected_version:
        raise ConflictError("Supplier was modified by another request. Reload and retry.")

    if (
        "code" in payload.model_fields_set
        and payload.code is not None
        and payload.code.lower() != supplier.code.lower()
    ):
        duplicate = (
            await session.execute(
                select(ProcSupplier.id).where(
                    ProcSupplier.tenant_id == tenant_id,
                    func.lower(ProcSupplier.code) == payload.code.lower(),
                    ProcSupplier.id != supplier.id,
                    ProcSupplier.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if duplicate is not None:
            raise ConflictError(f"Supplier code '{payload.code}' already exists.")

    changed = apply_patch_fields(supplier, payload, _SUPPLIER_PATCH_FIELDS)
    for text_field in (
        "legal_name",
        "email",
        "phone",
        "website",
        "contact_name",
        "contact_email",
        "contact_phone",
        "payment_terms_label",
        "tax_id",
        "tax_registration_type",
        "state_code",
        "notes",
    ):
        if text_field in changed:
            val = getattr(supplier, text_field)
            if isinstance(val, str):
                setattr(supplier, text_field, val.strip() or None)

    supplier.version += 1
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError("Supplier code already exists.") from exc
    await session.refresh(supplier)

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.supplier.updated",
        resource_type="proc_supplier",
        resource_id=str(supplier.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "id": str(supplier.id),
            "code": supplier.code,
            "changed_fields": sorted(changed),
        },
    )
    return SupplierRead.model_validate(supplier)


async def delete_supplier(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    supplier_id: UUID,
    request: Request | None = None,
) -> None:
    """Soft-delete supplier unless referenced by open PRs, open POs, or draft GRNs."""
    require_permission_code(principal, "procurement:suppliers:manage")
    tenant_id = principal.active_organization_id

    supplier = await _get_supplier_model(
        session,
        tenant_id=tenant_id,
        supplier_id=supplier_id,
        for_update=True,
    )

    open_pr_refs = int(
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
                    ProcRequisitionLine.suggested_supplier_id == supplier.id,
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
    if open_pr_refs > 0:
        raise ConflictError("Cannot delete supplier referenced by open purchase requisitions.")

    open_po_refs = int(
        (
            await session.execute(
                select(func.count())
                .select_from(ProcPurchaseOrder)
                .where(
                    ProcPurchaseOrder.tenant_id == tenant_id,
                    ProcPurchaseOrder.supplier_id == supplier.id,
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
    if open_po_refs > 0:
        raise ConflictError("Cannot delete supplier with open purchase orders.")

    draft_grn_refs = int(
        (
            await session.execute(
                select(func.count())
                .select_from(ProcGoodsReceipt)
                .where(
                    ProcGoodsReceipt.tenant_id == tenant_id,
                    ProcGoodsReceipt.supplier_id == supplier.id,
                    ProcGoodsReceipt.deleted_at.is_(None),
                    ProcGoodsReceipt.status == GoodsReceiptStatus.DRAFT.value,
                )
            )
        ).scalar_one()
    )
    if draft_grn_refs > 0:
        raise ConflictError("Cannot delete supplier with draft goods receipts.")

    supplier.deleted_at = datetime.now(UTC)
    supplier.version += 1
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.supplier.deleted",
        resource_type="proc_supplier",
        resource_id=str(supplier.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"id": str(supplier.id), "code": supplier.code},
    )


async def export_suppliers_csv(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    is_active: bool | None = None,
    currency: str | None = None,
    q: str | None = None,
    request: Request | None = None,
) -> str:
    """Export tenant suppliers as formula-neutralized CSV (5,000-row cap, Redis rate limit)."""
    require_permission_code(principal, "procurement:suppliers:export")
    tenant_id = principal.active_organization_id
    await _enforce_redis_window_limit(
        key=f"ratelimit:proc_suppliers_export:{tenant_id}:{principal.user_id}",
        max_attempts=10,
        window_sec=300,
        message="Too many supplier export requests. Please try again later.",
    )
    filters = _supplier_filtered_query(
        tenant_id=tenant_id,
        is_active=is_active,
        currency=currency,
        q=q,
    )
    rows = list(
        (
            await session.execute(
                select(ProcSupplier)
                .where(*filters)
                .order_by(ProcSupplier.code.asc(), ProcSupplier.id.asc())
                .limit(EXPORT_MAX_ROWS + 1)
            )
        )
        .scalars()
        .all()
    )
    if len(rows) > EXPORT_MAX_ROWS:
        raise BadRequestError(f"Export exceeds the {EXPORT_MAX_ROWS}-row limit. Narrow filters.")

    csv_text = render_csv_rows(
        [
            "code",
            "name",
            "legal_name",
            "contact_name",
            "email",
            "phone",
            "payment_terms_days",
            "currency",
            "tax_id",
            "country_code",
            "is_active",
        ],
        [
            [
                row.code,
                row.name,
                row.legal_name or "",
                row.contact_name or "",
                row.email or "",
                row.phone or "",
                row.payment_terms_days,
                row.currency,
                row.tax_id or "",
                row.country_code or "",
                row.is_active,
            ]
            for row in rows
        ],
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="procurement.supplier.exported",
        resource_type="proc_supplier",
        resource_id=str(tenant_id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"exported_count": len(rows)},
    )
    return csv_text
