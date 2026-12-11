"""FastAPI authentication, tenant isolation, and RBAC authorization dependencies."""

from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import (
    clear_tenant_context,
    get_db_session,
    set_tenant_context,
    set_user_context,
)
from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.core.logging import tenant_id_ctx
from app.core.security import decode_jwt_token
from app.modules.authentication.models import AuthSession
from app.modules.authentication.service import is_session_revoked_in_redis
from app.modules.organizations.models import Organization, OrganizationStatus
from app.modules.rbac.service import get_membership_effective_permissions
from app.modules.users.models import MembershipStatus, OrganizationMembership, User, UserStatus


@dataclass(frozen=True, slots=True)
class PrincipalContext:
    """Verified authenticated user, session, active tenant, and RBAC permissions."""

    user_id: UUID
    email: str
    session_id: UUID
    active_organization_id: UUID | None
    membership_id: UUID | None
    permissions: frozenset[str]


@dataclass(frozen=True, slots=True)
class TenantPrincipalContext:
    """Authenticated principal guaranteed to have an active verified organization."""

    user_id: UUID
    email: str
    session_id: UUID
    active_organization_id: UUID
    membership_id: UUID
    permissions: frozenset[str]


async def get_current_principal(
    request: Request,
    db: AsyncSession = Depends(get_db_session),
) -> AsyncGenerator[PrincipalContext, None]:
    """Resolve and verify the authenticated principal from HttpOnly cookies and DB state."""
    settings = get_settings()
    raw_access = request.cookies.get(settings.ACCESS_COOKIE_NAME)
    if not raw_access:
        raise UnauthorizedError("Authentication required.")

    payload = decode_jwt_token(raw_access, expected_type="access")
    user_id = UUID(str(payload["sub"]))
    session_id = UUID(str(payload["sid"]))

    if await is_session_revoked_in_redis(session_id):
        raise UnauthorizedError("Session has been revoked.")

    auth_session = (
        await db.execute(select(AuthSession).where(AuthSession.id == session_id))
    ).scalar_one_or_none()
    if (
        auth_session is None
        or auth_session.user_id != user_id
        or auth_session.revoked_at is not None
    ):
        raise UnauthorizedError("Session is invalid or revoked.")

    now = datetime.now(UTC)
    expires_at = auth_session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= now:
        raise UnauthorizedError("Session has expired.")

    user = (
        await db.execute(
            select(User).where(
                User.id == user_id,
                User.status == UserStatus.ACTIVE.value,
                User.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if user is None:
        raise UnauthorizedError("Account is inactive.")

    await clear_tenant_context(db)
    await set_user_context(db, user.id)

    # Never allow a raw X-Tenant-ID header to override or establish tenant context.
    header_tenant = request.headers.get("X-Tenant-ID")
    if header_tenant:
        try:
            header_uuid = UUID(header_tenant)
        except ValueError as exc:
            raise ForbiddenError("Invalid X-Tenant-ID header.") from exc
        if auth_session.active_organization_id != header_uuid:
            raise ForbiddenError(
                "X-Tenant-ID header does not match authenticated organization context."
            )

    active_org_id = auth_session.active_organization_id
    membership_id: UUID | None = None
    perm_codes: list[str] = []

    if active_org_id is not None:
        await set_tenant_context(db, active_org_id)
        row = (
            await db.execute(
                select(Organization, OrganizationMembership)
                .join(OrganizationMembership, OrganizationMembership.tenant_id == Organization.id)
                .where(
                    Organization.id == active_org_id,
                    Organization.status == OrganizationStatus.ACTIVE.value,
                    Organization.deleted_at.is_(None),
                    OrganizationMembership.user_id == user.id,
                    OrganizationMembership.status == MembershipStatus.ACTIVE.value,
                )
            )
        ).one_or_none()
        if row is None:
            # SESS-04: Degrade gracefully to org-less principal so /auth/me, /organizations,
            # and /auth/switch-organization remain usable while tenant-scoped routes return 403.
            await clear_tenant_context(db)
            active_org_id = None
            membership_id = None
            perm_codes = []
        else:
            _org, membership = row
            membership_id = membership.id
            _roles, perm_codes = await get_membership_effective_permissions(
                db,
                tenant_id=active_org_id,
                membership_id=membership.id,
            )

    tenant_token = tenant_id_ctx.set(str(active_org_id) if active_org_id else None)
    try:
        yield PrincipalContext(
            user_id=user.id,
            email=user.email,
            session_id=auth_session.id,
            active_organization_id=active_org_id,
            membership_id=membership_id,
            permissions=frozenset(perm_codes),
        )
    finally:
        tenant_id_ctx.reset(tenant_token)


async def require_active_organization(
    principal: PrincipalContext = Depends(get_current_principal),
) -> TenantPrincipalContext:
    """Require an authenticated user with an active verified organization membership."""
    if principal.active_organization_id is None or principal.membership_id is None:
        raise ForbiddenError("Active organization context is required.")
    return TenantPrincipalContext(
        user_id=principal.user_id,
        email=principal.email,
        session_id=principal.session_id,
        active_organization_id=principal.active_organization_id,
        membership_id=principal.membership_id,
        permissions=principal.permissions,
    )


def require_permission(
    permission_code: str,
) -> Callable[[TenantPrincipalContext], Awaitable[TenantPrincipalContext]]:
    """Build a FastAPI dependency enforcing `<module>:<resource>:<action>` RBAC."""

    async def _dependency(
        principal: TenantPrincipalContext = Depends(require_active_organization),
    ) -> TenantPrincipalContext:
        if permission_code not in principal.permissions:
            raise ForbiddenError(f"Missing required permission: {permission_code}")
        return principal

    return _dependency


def require_any_permission(
    *permission_codes: str,
) -> Callable[[TenantPrincipalContext], Awaitable[TenantPrincipalContext]]:
    """Build a FastAPI dependency requiring at least one listed permission."""

    async def _dependency(
        principal: TenantPrincipalContext = Depends(require_active_organization),
    ) -> TenantPrincipalContext:
        if not any(code in principal.permissions for code in permission_codes):
            joined = ", ".join(permission_codes)
            raise ForbiddenError(f"Missing any required permission: {joined}")
        return principal

    return _dependency
