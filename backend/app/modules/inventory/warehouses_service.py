"""Service layer for Inventory 3A warehouses."""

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
from app.modules.crm.common import escape_like_pattern
from app.modules.inventory.models import (
    InvStockBalance,
    InvStockReservation,
    InvStockTransfer,
    InvWarehouse,
    ReservationStatus,
    TransferStatus,
)
from app.modules.inventory.schemas import WarehouseCreate, WarehouseRead, WarehouseUpdate
from app.modules.organizations.models import Branch
from app.modules.procurement.models import (
    GoodsReceiptStatus,
    ProcGoodsReceipt,
    ProcPurchaseOrder,
    ProcRequisition,
    PurchaseOrderStatus,
    RequisitionStatus,
)


async def _validate_branch_if_set(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    branch_id: UUID | None,
) -> None:
    if branch_id is None:
        return
    stmt = select(Branch.id).where(
        Branch.tenant_id == tenant_id,
        Branch.id == branch_id,
        Branch.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    if (await session.execute(stmt)).scalar_one_or_none() is None:
        raise NotFoundError("Branch not found.")


async def list_warehouses(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    limit: int = 50,
    offset: int = 0,
    is_active: bool | None = None,
    branch_id: UUID | None = None,
    q: str | None = None,
) -> tuple[list[WarehouseRead], int]:
    """List tenant warehouses with optional active, branch, and search filters."""
    filters = [InvWarehouse.tenant_id == tenant_id, InvWarehouse.deleted_at.is_(None)]
    if is_active is not None:
        filters.append(InvWarehouse.is_active.is_(is_active))
    if branch_id is not None:
        filters.append(InvWarehouse.branch_id == branch_id)
    if q and q.strip():
        pattern = f"%{escape_like_pattern(q.strip())}%"
        filters.append(
            or_(
                InvWarehouse.code.ilike(pattern, escape="\\"),
                InvWarehouse.name.ilike(pattern, escape="\\"),
            )
        )

    total = int(
        (await session.execute(select(func.count()).select_from(InvWarehouse).where(*filters)))
        .scalar_one()
    )
    rows = list(
        (
            await session.execute(
                select(InvWarehouse)
                .where(*filters)
                .order_by(
                    InvWarehouse.is_default.desc(),
                    InvWarehouse.code.asc(),
                    InvWarehouse.id.asc(),
                )
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return [WarehouseRead.model_validate(row) for row in rows], total


async def get_warehouse(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    warehouse_id: UUID,
    for_update: bool = False,
    for_share: bool = False,
) -> InvWarehouse:
    """Return an active non-deleted warehouse or raise 404."""
    stmt = select(InvWarehouse).where(
        InvWarehouse.tenant_id == tenant_id,
        InvWarehouse.id == warehouse_id,
        InvWarehouse.deleted_at.is_(None),
    )
    if for_update:
        stmt = stmt.with_for_update()
    elif for_share and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    wh = (await session.execute(stmt)).scalar_one_or_none()
    if wh is None:
        raise NotFoundError("Warehouse not found.")
    return wh


async def create_warehouse(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: WarehouseCreate,
    idempotency_key: str | None = None,
    request: Request | None = None,
) -> WarehouseRead:
    """Create a warehouse with optional Idempotency-Key and atomic default swap."""
    tenant_id = principal.active_organization_id
    idem_id = None
    if idempotency_key and idempotency_key.strip():
        idem_id, replay = await begin_idempotency(
            session,
            tenant_id=tenant_id,
            actor_user_id=principal.user_id,
            scope="inventory.warehouses.create",
            raw_key=idempotency_key,
            payload=payload.model_dump(mode="json"),
        )
        if replay is not None:
            return WarehouseRead.model_validate(replay.body)

    if payload.is_default and not payload.is_active:
        raise ConflictError("The default warehouse must remain active.")

    await _validate_branch_if_set(session, tenant_id=tenant_id, branch_id=payload.branch_id)

    if payload.is_default:
        await session.execute(
            update(InvWarehouse)
            .where(
                InvWarehouse.tenant_id == tenant_id,
                InvWarehouse.is_default.is_(True),
                InvWarehouse.deleted_at.is_(None),
            )
            .values(is_default=False, updated_by=principal.user_id)
        )

    wh = InvWarehouse(
        tenant_id=tenant_id,
        branch_id=payload.branch_id,
        code=payload.code,
        name=payload.name,
        address=payload.address,
        is_default=payload.is_default,
        is_active=payload.is_active,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(wh)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(f"Warehouse code '{payload.code}' already exists.") from exc
    await session.refresh(wh)

    result = WarehouseRead.model_validate(wh)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="inventory.warehouse.created",
        resource_type="inv_warehouse",
        resource_id=str(wh.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"warehouse_code": wh.code, "is_default": wh.is_default},
    )
    if idem_id is not None:
        await complete_idempotency(
            session,
            idempotency_id=idem_id,
            response_status=201,
            response_body=result.model_dump(mode="json"),
        )
    return result


async def update_warehouse(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    warehouse_id: UUID,
    payload: WarehouseUpdate,
    request: Request | None = None,
) -> WarehouseRead:
    """Update a warehouse with optimistic locking and default protection."""
    tenant_id = principal.active_organization_id
    wh = await get_warehouse(
        session, tenant_id=tenant_id, warehouse_id=warehouse_id, for_update=True
    )
    if wh.version != payload.expected_version:
        raise ConflictError("Warehouse was updated concurrently; refresh and retry.")

    fields_set = payload.model_fields_set
    new_is_default = payload.is_default if "is_default" in fields_set else wh.is_default
    new_is_active = payload.is_active if "is_active" in fields_set else wh.is_active

    if wh.is_default and new_is_default is False:
        raise ConflictError(
            "Cannot clear the default warehouse flag directly; assign another default first."
        )
    if new_is_default and not new_is_active:
        raise ConflictError("Cannot deactivate the default warehouse.")

    changed_fields: list[str] = []
    if "branch_id" in fields_set:
        await _validate_branch_if_set(session, tenant_id=tenant_id, branch_id=payload.branch_id)
        wh.branch_id = payload.branch_id
        changed_fields.append("branch_id")
    if "code" in fields_set and payload.code is not None:
        wh.code = payload.code
        changed_fields.append("code")
    if "name" in fields_set and payload.name is not None:
        wh.name = payload.name
        changed_fields.append("name")
    if "address" in fields_set:
        wh.address = payload.address
        changed_fields.append("address")
    if "is_default" in fields_set and payload.is_default is True and not wh.is_default:
        await session.execute(
            update(InvWarehouse)
            .where(
                InvWarehouse.tenant_id == tenant_id,
                InvWarehouse.id != wh.id,
                InvWarehouse.is_default.is_(True),
                InvWarehouse.deleted_at.is_(None),
            )
            .values(is_default=False, updated_by=principal.user_id)
        )
        wh.is_default = True
        changed_fields.append("is_default")
    if "is_active" in fields_set and payload.is_active is not None:
        wh.is_active = payload.is_active
        changed_fields.append("is_active")

    wh.version += 1
    wh.updated_by = principal.user_id
    wh.updated_at = datetime.now(UTC)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(f"Warehouse code '{wh.code}' already exists.") from exc
    await session.refresh(wh)

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="inventory.warehouse.updated",
        resource_type="inv_warehouse",
        resource_id=str(wh.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "warehouse_code": wh.code,
            "changed_fields": changed_fields,
            "is_default": wh.is_default,
            "is_active": wh.is_active,
        },
    )
    return WarehouseRead.model_validate(wh)


async def delete_warehouse(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    warehouse_id: UUID,
    request: Request | None = None,
) -> None:
    """Soft-delete a warehouse if not default and free of stock, reservations, or open transfers."""
    tenant_id = principal.active_organization_id
    wh = await get_warehouse(
        session, tenant_id=tenant_id, warehouse_id=warehouse_id, for_update=True
    )
    if wh.is_default:
        raise ConflictError("Cannot delete the default warehouse.")

    non_zero_bal = int(
        (
            await session.execute(
                select(func.count())
                .select_from(InvStockBalance)
                .where(
                    InvStockBalance.tenant_id == tenant_id,
                    InvStockBalance.warehouse_id == wh.id,
                    or_(
                        InvStockBalance.on_hand_qty != Decimal("0.0000"),
                        InvStockBalance.reserved_qty > Decimal("0.0000"),
                    ),
                )
            )
        ).scalar_one()
    )
    if non_zero_bal > 0:
        raise ConflictError(
            "Cannot delete warehouse while stock balances or reservations remain non-zero."
        )

    active_res = int(
        (
            await session.execute(
                select(func.count())
                .select_from(InvStockReservation)
                .where(
                    InvStockReservation.tenant_id == tenant_id,
                    InvStockReservation.warehouse_id == wh.id,
                    InvStockReservation.status == ReservationStatus.ACTIVE.value,
                    InvStockReservation.deleted_at.is_(None),
                )
            )
        ).scalar_one()
    )
    if active_res > 0:
        raise ConflictError("Cannot delete warehouse with active stock reservations.")

    active_trf = int(
        (
            await session.execute(
                select(func.count())
                .select_from(InvStockTransfer)
                .where(
                    InvStockTransfer.tenant_id == tenant_id,
                    or_(
                        InvStockTransfer.source_warehouse_id == wh.id,
                        InvStockTransfer.destination_warehouse_id == wh.id,
                    ),
                    InvStockTransfer.status.in_(
                        (TransferStatus.DRAFT.value, TransferStatus.IN_TRANSIT.value)
                    ),
                    InvStockTransfer.deleted_at.is_(None),
                )
            )
        ).scalar_one()
    )
    if active_trf > 0:
        raise ConflictError("Cannot delete warehouse with draft or in-transit stock transfers.")

    open_pr = int(
        (
            await session.execute(
                select(func.count())
                .select_from(ProcRequisition)
                .where(
                    ProcRequisition.tenant_id == tenant_id,
                    ProcRequisition.warehouse_id == wh.id,
                    ProcRequisition.status.in_(
                        (
                            RequisitionStatus.DRAFT.value,
                            RequisitionStatus.SUBMITTED.value,
                            RequisitionStatus.APPROVED.value,
                        )
                    ),
                    ProcRequisition.deleted_at.is_(None),
                )
            )
        ).scalar_one()
    )
    if open_pr > 0:
        raise ConflictError("Cannot delete warehouse referenced by open purchase requisitions.")

    open_po = int(
        (
            await session.execute(
                select(func.count())
                .select_from(ProcPurchaseOrder)
                .where(
                    ProcPurchaseOrder.tenant_id == tenant_id,
                    ProcPurchaseOrder.warehouse_id == wh.id,
                    ProcPurchaseOrder.status.in_(
                        (
                            PurchaseOrderStatus.DRAFT.value,
                            PurchaseOrderStatus.APPROVED.value,
                            PurchaseOrderStatus.SENT.value,
                            PurchaseOrderStatus.PARTIALLY_RECEIVED.value,
                        )
                    ),
                    ProcPurchaseOrder.deleted_at.is_(None),
                )
            )
        ).scalar_one()
    )
    if open_po > 0:
        raise ConflictError("Cannot delete warehouse referenced by open purchase orders.")

    draft_grn = int(
        (
            await session.execute(
                select(func.count())
                .select_from(ProcGoodsReceipt)
                .where(
                    ProcGoodsReceipt.tenant_id == tenant_id,
                    ProcGoodsReceipt.warehouse_id == wh.id,
                    ProcGoodsReceipt.status == GoodsReceiptStatus.DRAFT.value,
                    ProcGoodsReceipt.deleted_at.is_(None),
                )
            )
        ).scalar_one()
    )
    if draft_grn > 0:
        raise ConflictError("Cannot delete warehouse referenced by draft goods receipts.")

    wh.deleted_at = datetime.now(UTC)
    wh.is_active = False
    wh.version += 1
    wh.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="inventory.warehouse.deleted",
        resource_type="inv_warehouse",
        resource_id=str(wh.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"warehouse_code": wh.code},
    )
