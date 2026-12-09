"""Users, organization memberships, and invitations API endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.schemas import BaseSchema, PaginatedMeta, PaginatedResponse
from app.core.database import get_db_session
from app.core.security import require_csrf_protection
from app.modules.authentication.dependencies import (
    PrincipalContext,
    TenantPrincipalContext,
    get_current_principal,
    require_permission,
)
from app.modules.users.schemas import (
    InvitationAcceptRequest,
    InvitationCreate,
    InvitationCreateResponse,
    InvitationRead,
    MembershipMemberRead,
    MembershipUpdate,
    UserProfileUpdate,
    UserRead,
)
from app.modules.users.service import (
    accept_invitation,
    create_invitation,
    get_user_with_profile,
    list_invitations,
    list_organization_members,
    revoke_invitation,
    update_membership_status,
    update_user_profile,
)

users_router = APIRouter(prefix="/users", tags=["Users"])
memberships_router = APIRouter(prefix="/memberships", tags=["Memberships"])
invitations_router = APIRouter(prefix="/invitations", tags=["Invitations"])


class AcceptedMembershipResponse(BaseSchema):
    """Response returned when accepting an organization invitation."""

    membership_id: UUID
    tenant_id: UUID
    status: str


@users_router.get("/me", response_model=UserRead, summary="Get current user profile")
async def read_my_profile(
    principal: PrincipalContext = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db_session),
) -> UserRead:
    """Return authenticated user identity and global profile."""
    return await get_user_with_profile(db, user_id=principal.user_id)


@users_router.patch(
    "/me",
    response_model=UserRead,
    dependencies=[Depends(require_csrf_protection)],
    summary="Update current user profile",
)
async def patch_my_profile(
    payload: UserProfileUpdate,
    principal: PrincipalContext = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db_session),
) -> UserRead:
    """Update authenticated user's global profile metadata."""
    updated = await update_user_profile(db, user_id=principal.user_id, payload=payload)
    await db.commit()
    return updated


@memberships_router.get(
    "",
    response_model=PaginatedResponse[MembershipMemberRead],
    summary="List members of the active organization",
)
async def get_memberships(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: TenantPrincipalContext = Depends(require_permission("users:membership:read")),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[MembershipMemberRead]:
    """List tenant-scoped organization memberships."""
    items, total = await list_organization_members(
        db,
        tenant_id=principal.active_organization_id,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=items,
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@memberships_router.patch(
    "/{membership_id}",
    response_model=AcceptedMembershipResponse,
    dependencies=[Depends(require_csrf_protection)],
    summary="Update organization membership status",
)
async def patch_membership_status(
    membership_id: UUID,
    payload: MembershipUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("users:membership:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> AcceptedMembershipResponse:
    """Activate, suspend, or revoke a membership in the active organization."""
    membership = await update_membership_status(
        db,
        tenant_id=principal.active_organization_id,
        membership_id=membership_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        payload=payload,
        request=request,
    )
    await db.commit()
    return AcceptedMembershipResponse(
        membership_id=membership.id,
        tenant_id=membership.tenant_id,
        status=membership.status,
    )


@invitations_router.get(
    "",
    response_model=PaginatedResponse[InvitationRead],
    summary="List invitations in the active organization",
)
async def get_invitations(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: TenantPrincipalContext = Depends(require_permission("users:invitation:read")),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[InvitationRead]:
    """List invitations scoped to the active tenant."""
    items, total = await list_invitations(
        db,
        tenant_id=principal.active_organization_id,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=[InvitationRead.model_validate(inv) for inv in items],
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@invitations_router.post(
    "",
    response_model=InvitationCreateResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
    summary="Create an organization invitation",
)
async def post_invitation(
    payload: InvitationCreate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("users:invitation:create")),
    db: AsyncSession = Depends(get_db_session),
) -> InvitationCreateResponse:
    """Invite an email address to join the active organization."""
    created = await create_invitation(
        db,
        tenant_id=principal.active_organization_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        actor_permissions=principal.permissions,
        payload=payload,
        request=request,
    )
    await db.commit()
    return created


@invitations_router.post(
    "/{invitation_id}/revoke",
    response_model=InvitationRead,
    dependencies=[Depends(require_csrf_protection)],
    summary="Revoke a pending organization invitation",
)
async def post_revoke_invitation(
    invitation_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("users:invitation:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> InvitationRead:
    """Revoke a pending invitation in the active organization."""
    inv = await revoke_invitation(
        db,
        tenant_id=principal.active_organization_id,
        invitation_id=invitation_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
    )
    await db.refresh(inv)
    result = InvitationRead.model_validate(inv)
    await db.commit()
    return result


@invitations_router.post(
    "/accept",
    response_model=AcceptedMembershipResponse,
    dependencies=[Depends(require_csrf_protection)],
    summary="Accept an organization invitation token",
)
async def post_accept_invitation(
    payload: InvitationAcceptRequest,
    request: Request,
    principal: PrincipalContext = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db_session),
) -> AcceptedMembershipResponse:
    """Accept an invitation token matching the authenticated user's email."""
    membership = await accept_invitation(
        db,
        raw_token=payload.token,
        user_id=principal.user_id,
        user_email=principal.email,
        request=request,
    )
    await db.commit()
    return AcceptedMembershipResponse(
        membership_id=membership.id,
        tenant_id=membership.tenant_id,
        status=membership.status,
    )
