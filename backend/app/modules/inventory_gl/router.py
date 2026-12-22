"""API router for Sub-Phase 3D-2a Inventory-to-GL cutover & reconciliation."""

from datetime import date

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.core.security import require_csrf_protection
from app.modules.authentication.dependencies import (
    TenantPrincipalContext,
    require_active_organization,
    require_permission,
)
from app.modules.inventory_gl.schemas import (
    InventoryControlReconciliationRead,
    InventoryGlActivateRequest,
    InventoryGlActivateResultRead,
    InventoryGlCutoverPreviewRead,
)
from app.modules.inventory_gl.service import (
    activate_inventory_gl,
    get_cutover_preview,
    get_inventory_control_reconciliation,
)

router = APIRouter(prefix="/finance", tags=["Inventory-to-GL"])


@router.get(
    "/inventory-gl/cutover-preview",
    response_model=InventoryGlCutoverPreviewRead,
    dependencies=[Depends(require_permission("finance:inventory_gl:read"))],
)
async def preview_inventory_gl_cutover_endpoint(
    principal: TenantPrincipalContext = Depends(require_active_organization),
    session: AsyncSession = Depends(get_db_session),
) -> InventoryGlCutoverPreviewRead:
    """Return live cutover readiness, blockers, and current/target/delta balances."""
    return await get_cutover_preview(session, principal=principal)


@router.post(
    "/inventory-gl/activate",
    response_model=InventoryGlActivateResultRead,
    dependencies=[
        Depends(require_csrf_protection),
        Depends(require_permission("finance:inventory_gl:manage")),
    ],
)
async def activate_inventory_gl_endpoint(
    payload: InventoryGlActivateRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_active_organization),
    session: AsyncSession = Depends(get_db_session),
) -> InventoryGlActivateResultRead:
    """Activate one-way Inventory-to-GL cutover and persist opening snapshots."""
    result = await activate_inventory_gl(
        session,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await session.commit()
    return result


@router.get(
    "/reconciliation/inventory-control",
    response_model=InventoryControlReconciliationRead,
    dependencies=[Depends(require_permission("finance:inventory_gl:read"))],
)
async def reconcile_inventory_control_endpoint(
    as_of_date: date = Query(...),
    principal: TenantPrincipalContext = Depends(require_active_organization),
    session: AsyncSession = Depends(get_db_session),
) -> InventoryControlReconciliationRead:
    """Reconcile stored opening snapshots + post-cutover ledger deltas against GL 1300/1310."""
    return await get_inventory_control_reconciliation(
        session, principal=principal, as_of_date=as_of_date
    )
