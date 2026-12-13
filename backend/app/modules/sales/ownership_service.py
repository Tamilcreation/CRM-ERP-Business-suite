"""Ownership lifecycle services for Sales 2E (member deactivation and bulk reassignment)."""

from typing import Any, cast
from uuid import UUID

from fastapi import Request
from sqlalchemy import CursorResult, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ForbiddenError, NotFoundError
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.common import validate_active_membership
from app.modules.rbac.service import get_membership_effective_permissions
from app.modules.sales.common import (
    apply_sales_document_visibility_filter,
    can_member_view_sales_parents,
)
from app.modules.sales.models import (
    QuotationStatus,
    SalesOrder,
    SalesOrderStatus,
    SalesQuotation,
)
from app.modules.sales.schemas import (
    SalesOwnershipReassignRequest,
    SalesOwnershipReassignResponse,
)

_MUTABLE_QUOTATION_STATUSES = (QuotationStatus.DRAFT.value, QuotationStatus.SENT.value)


async def unassign_sales_records_for_membership(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    target_membership_id: UUID,
    actor_user_id: UUID | None = None,
    actor_membership_id: UUID | None = None,
    request: Request | None = None,
) -> dict[str, int]:
    """Unassign mutable draft/sent quotes and draft orders owned by a suspended/revoked member."""
    quotes_res = cast(
        CursorResult[Any],
        await session.execute(
            update(SalesQuotation)
            .where(
                SalesQuotation.tenant_id == tenant_id,
                SalesQuotation.owner_membership_id == target_membership_id,
                SalesQuotation.deleted_at.is_(None),
                SalesQuotation.status.in_(_MUTABLE_QUOTATION_STATUSES),
            )
            .values(
                owner_membership_id=None,
                updated_by=actor_user_id,
                version=SalesQuotation.version + 1,
            )
        ),
    )
    orders_res = cast(
        CursorResult[Any],
        await session.execute(
            update(SalesOrder)
            .where(
                SalesOrder.tenant_id == tenant_id,
                SalesOrder.owner_membership_id == target_membership_id,
                SalesOrder.deleted_at.is_(None),
                SalesOrder.status == SalesOrderStatus.DRAFT.value,
            )
            .values(
                owner_membership_id=None,
                updated_by=actor_user_id,
                version=SalesOrder.version + 1,
            )
        ),
    )
    counts = {
        "quotations": int(quotes_res.rowcount or 0),
        "orders": int(orders_res.rowcount or 0),
    }
    if any(counts.values()):
        await record_audit_event(
            session,
            tenant_id=tenant_id,
            action="sales.ownership.unassigned_on_member_deactivation",
            resource_type="organization_membership",
            resource_id=str(target_membership_id),
            actor_user_id=actor_user_id,
            actor_membership_id=actor_membership_id,
            request=request,
            metadata={"target_membership_id": str(target_membership_id), "counts": counts},
        )
    return counts


async def bulk_reassign_sales_ownership(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: SalesOwnershipReassignRequest,
    request: Request | None = None,
) -> SalesOwnershipReassignResponse:
    """Bulk reassign mutable quotations or sales orders after checking parent CRM visibility."""
    required_perm = (
        "sales:quotations:assign" if payload.entity_type == "quotation" else "sales:orders:assign"
    )
    if required_perm not in principal.permissions:
        raise ForbiddenError(f"Missing required permission: {required_perm}")

    tenant_id = principal.active_organization_id
    unique_ids = sorted(set(payload.entity_ids), key=str)

    if payload.entity_type == "quotation":
        model: type[SalesQuotation] | type[SalesOrder] = SalesQuotation
        read_all_perm = "sales:quotations:read_all"
        mutable_statuses: tuple[str, ...] = _MUTABLE_QUOTATION_STATUSES
    else:
        model = SalesOrder
        read_all_perm = "sales:orders:read_all"
        mutable_statuses = (SalesOrderStatus.DRAFT.value,)

    stmt = (
        apply_sales_document_visibility_filter(
            select(model),
            model,
            principal,
            read_all_permission=read_all_perm,
        )
        .where(
            model.tenant_id == tenant_id,
            model.id.in_(unique_ids),
            model.deleted_at.is_(None),
        )
        .order_by(model.id.asc())
    )

    visible_rows = (
        await session.scalars(stmt.with_for_update().execution_options(populate_existing=True))
    ).all()
    if len(visible_rows) != len(unique_ids):
        raise NotFoundError("One or more Sales records not found.")

    await validate_active_membership(
        session,
        tenant_id=tenant_id,
        membership_id=payload.target_owner_membership_id,
    )

    mutable_rows = [row for row in visible_rows if row.status in mutable_statuses]
    if mutable_rows:
        _, target_perms = await get_membership_effective_permissions(
            session,
            tenant_id=tenant_id,
            membership_id=payload.target_owner_membership_id,
        )
        target_perm_set = frozenset(target_perms)
        for row in mutable_rows:
            if not await can_member_view_sales_parents(
                session,
                tenant_id=tenant_id,
                target_membership_id=payload.target_owner_membership_id,
                target_permissions=target_perm_set,
                account_id=row.account_id,
                deal_id=row.deal_id,
                contact_id=row.contact_id,
            ):
                raise BadRequestError(
                    "Target assignee cannot access one or more linked CRM records."
                )

    for row in mutable_rows:
        row.owner_membership_id = payload.target_owner_membership_id
        row.version += 1
        row.updated_by = principal.user_id

    await session.flush()
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="sales.ownership.bulk_reassigned",
        resource_type=f"sales_{payload.entity_type}",
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "entity_type": payload.entity_type,
            "updated_count": len(mutable_rows),
            "target_owner_membership_id": str(payload.target_owner_membership_id),
        },
    )
    return SalesOwnershipReassignResponse(
        entity_type=payload.entity_type,
        updated_count=len(mutable_rows),
        target_owner_membership_id=payload.target_owner_membership_id,
    )
