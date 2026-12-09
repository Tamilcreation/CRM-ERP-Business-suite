"""Organizations, settings, and branches API endpoints."""

import hashlib
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.schemas import PaginatedMeta, PaginatedResponse
from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.redis import get_redis_client
from app.core.security import create_access_token, require_csrf_protection
from app.modules.authentication.dependencies import (
    PrincipalContext,
    TenantPrincipalContext,
    get_current_principal,
    require_permission,
)
from app.modules.authentication.models import AuthSession
from app.modules.organizations.schemas import (
    BranchCreate,
    BranchRead,
    BranchUpdate,
    OrganizationCreate,
    OrganizationRead,
    OrganizationSettingRead,
    OrganizationSettingUpdate,
    OrganizationSummary,
    OrganizationUpdate,
)
from app.modules.organizations.service import (
    create_branch,
    create_organization_for_user,
    get_current_organization,
    get_organization_settings,
    list_branches,
    list_user_organizations,
    update_branch,
    update_current_organization,
    update_organization_settings,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/organizations", tags=["Organizations"])


@router.get(
    "",
    response_model=PaginatedResponse[OrganizationSummary],
    summary="List organizations where the authenticated user holds an active membership",
)
async def get_my_organizations(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: PrincipalContext = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[OrganizationSummary]:
    """List organizations accessible to the current user."""
    items, total = await list_user_organizations(
        db,
        user_id=principal.user_id,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=items,
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.post(
    "",
    response_model=OrganizationRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
    summary="Create a new tenant organization and activate creator membership",
)
async def create_organization(
    payload: OrganizationCreate,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: PrincipalContext = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db_session),
) -> OrganizationRead:
    """Create a tenant organization, settings, HQ branch, and RBAC roles."""
    cache_key: str | None = None
    if idempotency_key:
        digest = hashlib.sha256(f"{principal.user_id}:{idempotency_key}".encode()).hexdigest()
        cache_key = f"idempotency:org_create:{digest}"
        try:
            cached = await get_redis_client().get(cache_key)
            if cached:
                return OrganizationRead.model_validate_json(cached)
        except Exception as exc:
            logger.debug("Idempotency read skipped: %s", exc.__class__.__name__)

    org, _membership = await create_organization_for_user(
        db,
        user_id=principal.user_id,
        payload=payload,
        request=request,
    )

    await db.refresh(org)
    result = OrganizationRead.model_validate(org)

    auth_session = (
        await db.execute(select(AuthSession).where(AuthSession.id == principal.session_id))
    ).scalar_one_or_none()
    if auth_session is not None:
        auth_session.active_organization_id = org.id

    await db.commit()

    settings = get_settings()
    new_access_token, _ = create_access_token(
        user_id=principal.user_id,
        session_id=principal.session_id,
        organization_id=org.id,
    )
    response.set_cookie(
        key=settings.ACCESS_COOKIE_NAME,
        value=new_access_token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
        domain=settings.COOKIE_DOMAIN,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/",
    )

    if cache_key:
        try:
            await get_redis_client().set(cache_key, result.model_dump_json(), ex=3600)
        except Exception as exc:
            logger.debug("Idempotency write skipped: %s", exc.__class__.__name__)
    return result


@router.get(
    "/current",
    response_model=OrganizationRead,
    summary="Get active organization details",
)
async def read_current_organization(
    principal: TenantPrincipalContext = Depends(
        require_permission("organizations:organization:read")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> OrganizationRead:
    """Return active tenant organization."""
    org = await get_current_organization(db, tenant_id=principal.active_organization_id)
    return OrganizationRead.model_validate(org)


@router.patch(
    "/current",
    response_model=OrganizationRead,
    dependencies=[Depends(require_csrf_protection)],
    summary="Update active organization metadata or status",
)
async def patch_current_organization(
    payload: OrganizationUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(
        require_permission("organizations:organization:update")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> OrganizationRead:
    """Update active organization name, industry, or lifecycle status."""
    org = await update_current_organization(
        db,
        tenant_id=principal.active_organization_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        payload=payload,
        request=request,
    )
    await db.refresh(org)
    result = OrganizationRead.model_validate(org)
    await db.commit()
    return result


@router.get(
    "/current/settings",
    response_model=OrganizationSettingRead,
    summary="Get active organization settings",
)
async def read_current_settings(
    principal: TenantPrincipalContext = Depends(
        require_permission("organizations:settings:read")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> OrganizationSettingRead:
    """Return localization, feature flags, and security settings for active org."""
    row = await get_organization_settings(db, tenant_id=principal.active_organization_id)
    return OrganizationSettingRead.model_validate(row)


@router.patch(
    "/current/settings",
    response_model=OrganizationSettingRead,
    dependencies=[Depends(require_csrf_protection)],
    summary="Update active organization settings",
)
async def patch_current_settings(
    payload: OrganizationSettingUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(
        require_permission("organizations:settings:update")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> OrganizationSettingRead:
    """Update tenant configuration settings."""
    row = await update_organization_settings(
        db,
        tenant_id=principal.active_organization_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        payload=payload,
        request=request,
    )
    await db.refresh(row)
    result = OrganizationSettingRead.model_validate(row)
    await db.commit()
    return result


@router.get(
    "/current/branches",
    response_model=PaginatedResponse[BranchRead],
    summary="List branches in the active organization",
)
async def get_branches(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: TenantPrincipalContext = Depends(
        require_permission("organizations:branches:read")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[BranchRead]:
    """List branches scoped to the active tenant."""
    items, total = await list_branches(
        db,
        tenant_id=principal.active_organization_id,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=[BranchRead.model_validate(b) for b in items],
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.post(
    "/current/branches",
    response_model=BranchRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
    summary="Create a branch in the active organization",
)
async def post_branch(
    payload: BranchCreate,
    request: Request,
    principal: TenantPrincipalContext = Depends(
        require_permission("organizations:branches:manage")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> BranchRead:
    """Create a branch under the active organization."""
    branch = await create_branch(
        db,
        tenant_id=principal.active_organization_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        payload=payload,
        request=request,
    )
    await db.refresh(branch)
    result = BranchRead.model_validate(branch)
    await db.commit()
    return result


@router.patch(
    "/current/branches/{branch_id}",
    response_model=BranchRead,
    dependencies=[Depends(require_csrf_protection)],
    summary="Update a branch in the active organization",
)
async def patch_branch(
    branch_id: UUID,
    payload: BranchUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(
        require_permission("organizations:branches:manage")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> BranchRead:
    """Update a branch in the active organization."""
    branch = await update_branch(
        db,
        tenant_id=principal.active_organization_id,
        branch_id=branch_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        payload=payload,
        request=request,
    )
    await db.refresh(branch)
    result = BranchRead.model_validate(branch)
    await db.commit()
    return result
