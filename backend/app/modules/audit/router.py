"""Tenant-scoped immutable audit log query API endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.schemas import PaginatedMeta, PaginatedResponse
from app.core.database import get_db_session
from app.modules.audit.schemas import AuditLogRead
from app.modules.audit.service import list_audit_logs
from app.modules.authentication.dependencies import (
    TenantPrincipalContext,
    require_permission,
)

router = APIRouter(prefix="/audit-logs", tags=["Audit Logs"])


@router.get(
    "",
    response_model=PaginatedResponse[AuditLogRead],
    summary="List immutable audit logs for the active organization",
)
async def get_audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    action: str | None = Query(default=None),
    resource_type: str | None = Query(default=None),
    actor_user_id: UUID | None = Query(default=None),
    principal: TenantPrincipalContext = Depends(require_permission("audit:log:read")),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[AuditLogRead]:
    """Query tenant-scoped audit logs (strictly read-only)."""
    items, total = await list_audit_logs(
        db,
        tenant_id=principal.active_organization_id,
        limit=limit,
        offset=offset,
        action=action,
        resource_type=resource_type,
        actor_user_id=actor_user_id,
    )
    return PaginatedResponse(
        items=[AuditLogRead.model_validate(item) for item in items],
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )
