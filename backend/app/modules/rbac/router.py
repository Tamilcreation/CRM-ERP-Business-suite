"""RBAC permissions, roles, and membership role assignment API endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.schemas import PaginatedMeta, PaginatedResponse
from app.core.database import get_db_session
from app.core.exceptions import NotFoundError
from app.core.security import require_csrf_protection
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import (
    PrincipalContext,
    TenantPrincipalContext,
    get_current_principal,
    require_permission,
)
from app.modules.rbac.schemas import (
    MembershipRolesRead,
    MembershipRolesUpdate,
    PermissionRead,
    RoleCreate,
    RoleRead,
    RoleUpdate,
)
from app.modules.rbac.service import (
    assign_roles_to_membership,
    create_tenant_role,
    list_permissions,
    list_tenant_roles,
    update_tenant_role,
)
from app.modules.users.models import OrganizationMembership

permissions_router = APIRouter(prefix="/permissions", tags=["RBAC"])
roles_router = APIRouter(prefix="/roles", tags=["RBAC"])
role_assignments_router = APIRouter(prefix="/memberships", tags=["RBAC"])


@permissions_router.get(
    "",
    response_model=PaginatedResponse[PermissionRead],
    summary="List canonical RBAC permissions",
)
async def get_permissions(
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _principal: PrincipalContext = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[PermissionRead]:
    """List `<module>:<resource>:<action>` permissions in the system catalog."""
    items, total = await list_permissions(db, limit=limit, offset=offset)
    return PaginatedResponse(
        items=[PermissionRead.model_validate(p) for p in items],
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@roles_router.get(
    "",
    response_model=PaginatedResponse[RoleRead],
    summary="List roles in the active organization",
)
async def get_roles(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: TenantPrincipalContext = Depends(require_permission("rbac:role:read")),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[RoleRead]:
    """List tenant-scoped roles and their permission codes."""
    items, total = await list_tenant_roles(
        db,
        tenant_id=principal.active_organization_id,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=items,
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@roles_router.post(
    "",
    response_model=RoleRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
    summary="Create a custom role in the active organization",
)
async def post_role(
    payload: RoleCreate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("rbac:role:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> RoleRead:
    """Create a tenant-scoped RBAC role with explicit permission codes."""
    role = await create_tenant_role(
        db,
        tenant_id=principal.active_organization_id,
        actor_user_id=principal.user_id,
        actor_permissions=principal.permissions,
        payload=payload,
    )
    await record_audit_event(
        db,
        tenant_id=principal.active_organization_id,
        action="rbac.role.created",
        resource_type="role",
        resource_id=role.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"slug": role.slug, "permissions": role.permissions},
    )
    await db.commit()
    return role


@roles_router.patch(
    "/{role_id}",
    response_model=RoleRead,
    dependencies=[Depends(require_csrf_protection)],
    summary="Update a role in the active organization",
)
async def patch_role(
    role_id: UUID,
    payload: RoleUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("rbac:role:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> RoleRead:
    """Update a tenant-scoped RBAC role and its permission assignments."""
    role = await update_tenant_role(
        db,
        tenant_id=principal.active_organization_id,
        role_id=role_id,
        actor_user_id=principal.user_id,
        actor_permissions=principal.permissions,
        payload=payload,
    )
    await record_audit_event(
        db,
        tenant_id=principal.active_organization_id,
        action="rbac.role.updated",
        resource_type="role",
        resource_id=role.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"slug": role.slug, "permissions": role.permissions},
    )
    await db.commit()
    return role


@role_assignments_router.put(
    "/{membership_id}/roles",
    response_model=MembershipRolesRead,
    dependencies=[Depends(require_csrf_protection)],
    summary="Assign roles to an organization membership",
)
async def put_membership_roles(
    membership_id: UUID,
    payload: MembershipRolesUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("rbac:assignment:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> MembershipRolesRead:
    """Replace assigned roles for a member in the active organization."""
    membership = (
        await db.execute(
            select(OrganizationMembership).where(
                OrganizationMembership.tenant_id == principal.active_organization_id,
                OrganizationMembership.id == membership_id,
            )
        )
    ).scalar_one_or_none()
    if membership is None:
        raise NotFoundError("Organization membership not found.")

    roles, effective_perms = await assign_roles_to_membership(
        db,
        tenant_id=principal.active_organization_id,
        membership_id=membership_id,
        role_ids=payload.role_ids,
        actor_user_id=principal.user_id,
        actor_permissions=principal.permissions,
    )
    await record_audit_event(
        db,
        tenant_id=principal.active_organization_id,
        action="rbac.membership_roles.updated",
        resource_type="organization_membership",
        resource_id=membership_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"role_slugs": [r.slug for r in roles]},
    )
    await db.commit()
    return MembershipRolesRead(
        membership_id=membership_id,
        tenant_id=principal.active_organization_id,
        role_ids=[r.id for r in roles],
        role_slugs=[r.slug for r in roles],
        effective_permissions=effective_perms,
    )
