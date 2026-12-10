"""Authentication, session rotation, reuse detection, and org-switching services."""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID

from fastapi import Request
from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import clear_tenant_context, set_tenant_context, set_user_context
from app.core.exceptions import ForbiddenError, NotFoundError, UnauthorizedError
from app.core.redis import get_redis_client
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_jwt_token,
    generate_csrf_token,
    hash_password,
    hash_token_sha256,
    resolve_client_ip,
    verify_password,
)
from app.modules.audit.service import record_audit_event
from app.modules.authentication.models import AuthSession
from app.modules.authentication.rate_limit import enforce_login_rate_limit
from app.modules.authentication.schemas import AuthContextResponse, LoginRequest
from app.modules.organizations.models import Organization, OrganizationStatus
from app.modules.organizations.schemas import OrganizationSummary
from app.modules.organizations.service import list_user_organizations
from app.modules.rbac.service import get_membership_effective_permissions
from app.modules.users.models import MembershipStatus, OrganizationMembership, User, UserStatus
from app.modules.users.service import get_user_with_profile

_INVALID_CREDENTIALS_MSG = "Invalid email or password."
_DUMMY_PASSWORD_HASH = hash_password("Dummy#TimingEqualization2026!")
logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class IssuedSessionTokens:
    """Tokens generated for cookie issuance after login, refresh, or org switch."""

    access_token: str
    refresh_token: str
    csrf_token: str
    session_expires_at: datetime


async def _mark_session_revoked_in_redis(session_id: UUID, ttl_seconds: int) -> None:
    try:
        client = get_redis_client()
        await client.set(f"auth:revoked_session:{session_id}", "1", ex=max(ttl_seconds, 60))
    except Exception as exc:
        logger.debug("Redis revocation cache unavailable: %s", exc.__class__.__name__)


async def is_session_revoked_in_redis(session_id: UUID) -> bool:
    """Check optional Redis revocation marker for fast access-token rejection."""
    try:
        client = get_redis_client()
        return bool(await client.exists(f"auth:revoked_session:{session_id}"))
    except Exception:
        return False


async def build_auth_context(
    session: AsyncSession,
    *,
    user_id: UUID,
    session_id: UUID,
    active_organization_id: UUID | None,
) -> AuthContextResponse:
    """Build full authenticated context including user, organizations, and active permissions."""
    user_read = await get_user_with_profile(session, user_id=user_id)
    organizations, _total = await list_user_organizations(session, user_id=user_id, limit=100)

    active_org_summary: OrganizationSummary | None = None
    permissions: list[str] = []
    if active_organization_id is not None:
        active_org_summary = next(
            (org for org in organizations if org.id == active_organization_id),
            None,
        )
        if active_org_summary is not None and active_org_summary.status == "active":
            await set_tenant_context(session, active_organization_id)
            _roles, permissions = await get_membership_effective_permissions(
                session,
                tenant_id=active_organization_id,
                membership_id=active_org_summary.membership_id,
            )

    return AuthContextResponse(
        user=user_read,
        session_id=session_id,
        active_organization=active_org_summary,
        organizations=organizations,
        permissions=permissions,
    )


async def login_with_password(
    session: AsyncSession,
    *,
    payload: LoginRequest,
    request: Request,
) -> tuple[AuthContextResponse, IssuedSessionTokens]:
    """Authenticate user with Argon2id, create session, and issue rotated cookie tokens."""
    client_ip = resolve_client_ip(request)
    normalized_email = str(payload.email).strip().lower()
    await enforce_login_rate_limit(client_ip, normalized_email)

    user = (
        await session.execute(
            select(User).where(User.email == normalized_email, User.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if user is None:
        # AUTH-01: Equalize Argon2id work factor on missing accounts
        verify_password(payload.password, _DUMMY_PASSWORD_HASH)
        raise UnauthorizedError(_INVALID_CREDENTIALS_MSG)

    if not verify_password(payload.password, user.password_hash):
        raise UnauthorizedError(_INVALID_CREDENTIALS_MSG)

    if user.status != UserStatus.ACTIVE.value:
        raise UnauthorizedError(_INVALID_CREDENTIALS_MSG)

    await set_user_context(session, user.id)
    organizations, _ = await list_user_organizations(session, user_id=user.id, limit=100)
    active_orgs = [o for o in organizations if o.status == OrganizationStatus.ACTIVE.value]

    selected_org: OrganizationSummary | None = None
    if payload.organization_id is not None:
        selected_org = next((o for o in active_orgs if o.id == payload.organization_id), None)
        if selected_org is None:
            raise ForbiddenError("You do not have an active membership in this organization.")
    elif active_orgs:
        selected_org = next((o for o in active_orgs if o.is_default), active_orgs[0])

    now = datetime.now(UTC)
    settings = get_settings()
    session_id = uuid.uuid4()
    family_id = uuid.uuid4()
    active_org_id = selected_org.id if selected_org else None
    session_expires_at = now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)

    refresh_token, refresh_jti = create_refresh_token(
        user_id=user.id,
        session_id=session_id,
        family_id=family_id,
        max_expires_at=session_expires_at,
    )
    access_token, _access_jti = create_access_token(
        user_id=user.id,
        session_id=session_id,
        organization_id=active_org_id,
        max_expires_at=session_expires_at,
    )
    csrf_token = generate_csrf_token(session_id=session_id)

    user_agent = request.headers.get("User-Agent")
    auth_session = AuthSession(
        id=session_id,
        user_id=user.id,
        active_organization_id=active_org_id,
        token_family_id=family_id,
        current_refresh_jti=refresh_jti,
        refresh_token_hash=hash_token_sha256(refresh_token),
        ip_address=client_ip,
        user_agent=user_agent[:512] if user_agent else None,
        expires_at=session_expires_at,
    )
    user.last_login_at = now
    session.add(auth_session)
    await session.flush()

    if selected_org is not None:
        await set_tenant_context(session, selected_org.id)
        await record_audit_event(
            session,
            tenant_id=selected_org.id,
            action="auth.login.succeeded",
            resource_type="auth_session",
            resource_id=session_id,
            actor_user_id=user.id,
            actor_membership_id=selected_org.membership_id,
            request=request,
            metadata={"email": user.email},
        )

    context = await build_auth_context(
        session,
        user_id=user.id,
        session_id=session_id,
        active_organization_id=active_org_id,
    )
    return context, IssuedSessionTokens(
        access_token=access_token,
        refresh_token=refresh_token,
        csrf_token=csrf_token,
        session_expires_at=session_expires_at,
    )


async def rotate_refresh_session(
    session: AsyncSession,
    *,
    raw_refresh_token: str,
    request: Request,
) -> tuple[AuthContextResponse, IssuedSessionTokens]:
    """Validate and rotate refresh token; revoke entire family on token reuse."""
    payload = decode_jwt_token(raw_refresh_token, expected_type="refresh")
    user_id = UUID(str(payload["sub"]))
    session_id = UUID(str(payload["sid"]))
    presented_jti = str(payload["jti"])

    auth_session = (
        await session.execute(
            select(AuthSession).where(AuthSession.id == session_id).with_for_update()
        )
    ).scalar_one_or_none()
    if auth_session is None or auth_session.user_id != user_id:
        raise UnauthorizedError("Invalid authentication session.")

    now = datetime.now(UTC)
    expires_at = auth_session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)

    # Detect reuse or revoked session -> revoke entire token family immediately
    presented_hash = hash_token_sha256(raw_refresh_token)
    if (
        auth_session.revoked_at is not None
        or auth_session.current_refresh_jti != presented_jti
        or auth_session.refresh_token_hash != presented_hash
    ):
        await session.execute(
            update(AuthSession)
            .where(
                AuthSession.token_family_id == auth_session.token_family_id,
                AuthSession.revoked_at.is_(None),
            )
            .values(revoked_at=now, revoke_reason="refresh_token_reuse_detected")
        )
        await _mark_session_revoked_in_redis(
            auth_session.id,
            get_settings().ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        )
        await session.commit()
        raise UnauthorizedError("Refresh token reuse detected; session revoked.")

    if expires_at <= now:
        auth_session.revoked_at = now
        auth_session.revoke_reason = "expired"
        await session.commit()
        raise UnauthorizedError("Session has expired.")

    user = (
        await session.execute(
            select(User).where(
                User.id == user_id,
                User.status == UserStatus.ACTIVE.value,
                User.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if user is None:
        raise UnauthorizedError("Account is inactive.")

    await set_user_context(session, user.id)

    # Re-verify active organization membership if an org is bound
    active_org_id = auth_session.active_organization_id
    if active_org_id is not None:
        await set_tenant_context(session, active_org_id)
        membership = (
            await session.execute(
                select(OrganizationMembership)
                .join(Organization, Organization.id == OrganizationMembership.tenant_id)
                .where(
                    OrganizationMembership.tenant_id == active_org_id,
                    OrganizationMembership.user_id == user.id,
                    OrganizationMembership.status == MembershipStatus.ACTIVE.value,
                    Organization.status == OrganizationStatus.ACTIVE.value,
                    Organization.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if membership is None:
            active_org_id = None
            auth_session.active_organization_id = None

    new_refresh, new_jti = create_refresh_token(
        user_id=user.id,
        session_id=auth_session.id,
        family_id=auth_session.token_family_id,
        max_expires_at=expires_at,
    )
    new_access, _ = create_access_token(
        user_id=user.id,
        session_id=auth_session.id,
        organization_id=active_org_id,
        max_expires_at=expires_at,
    )
    new_csrf = generate_csrf_token(session_id=auth_session.id)

    new_refresh_hash = hash_token_sha256(new_refresh)
    rotated = cast(
        CursorResult[Any],
        await session.execute(
            update(AuthSession)
            .where(
                AuthSession.id == auth_session.id,
                AuthSession.revoked_at.is_(None),
                AuthSession.current_refresh_jti == presented_jti,
                AuthSession.refresh_token_hash == presented_hash,
            )
            .values(
                active_organization_id=active_org_id,
                previous_refresh_jti=presented_jti,
                current_refresh_jti=new_jti,
                refresh_token_hash=new_refresh_hash,
                last_refreshed_at=now,
            )
        ),
    )
    if rotated.rowcount != 1:
        await session.execute(
            update(AuthSession)
            .where(
                AuthSession.token_family_id == auth_session.token_family_id,
                AuthSession.revoked_at.is_(None),
            )
            .values(revoked_at=now, revoke_reason="refresh_token_reuse_detected")
        )
        await _mark_session_revoked_in_redis(
            auth_session.id,
            get_settings().ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        )
        await session.commit()
        raise UnauthorizedError("Refresh token reuse detected; session revoked.")
    await session.flush()

    if active_org_id is not None:
        await set_tenant_context(session, active_org_id)
        await record_audit_event(
            session,
            tenant_id=active_org_id,
            action="auth.session.refreshed",
            resource_type="auth_session",
            resource_id=auth_session.id,
            actor_user_id=user.id,
            request=request,
        )

    context = await build_auth_context(
        session,
        user_id=user.id,
        session_id=auth_session.id,
        active_organization_id=active_org_id,
    )
    return context, IssuedSessionTokens(
        access_token=new_access,
        refresh_token=new_refresh,
        csrf_token=new_csrf,
        session_expires_at=expires_at,
    )


async def revoke_auth_session(
    session: AsyncSession,
    *,
    session_id: UUID,
    user_id: UUID,
    reason: str = "user_revoked",
    request: Request | None = None,
) -> AuthSession:
    """Revoke an auth session owned by `user_id`."""
    auth_session = (
        await session.execute(
            select(AuthSession).where(AuthSession.id == session_id, AuthSession.user_id == user_id)
        )
    ).scalar_one_or_none()
    if auth_session is None:
        raise NotFoundError("Session not found.")

    if auth_session.revoked_at is None:
        auth_session.revoked_at = datetime.now(UTC)
        auth_session.revoke_reason = reason
        await session.flush()

    await _mark_session_revoked_in_redis(
        auth_session.id,
        get_settings().ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )

    if auth_session.active_organization_id is not None:
        await set_tenant_context(session, auth_session.active_organization_id)
        org_active = (
            await session.execute(
                select(OrganizationMembership.id).where(
                    OrganizationMembership.tenant_id == auth_session.active_organization_id,
                    OrganizationMembership.user_id == user_id,
                    OrganizationMembership.status == MembershipStatus.ACTIVE.value,
                )
            )
        ).scalar_one_or_none()
        if org_active is not None:
            await record_audit_event(
                session,
                tenant_id=auth_session.active_organization_id,
                action="auth.session.revoked",
                resource_type="auth_session",
                resource_id=auth_session.id,
                actor_user_id=user_id,
                actor_membership_id=org_active,
                request=request,
                metadata={"reason": reason},
            )

    return auth_session


async def switch_session_organization(
    session: AsyncSession,
    *,
    user_id: UUID,
    session_id: UUID,
    target_organization_id: UUID,
    request: Request,
) -> tuple[AuthContextResponse, str, datetime]:
    """Validate target membership and switch the session's active organization."""
    await clear_tenant_context(session)
    await set_user_context(session, user_id)

    row = (
        await session.execute(
            select(Organization, OrganizationMembership)
            .join(OrganizationMembership, OrganizationMembership.tenant_id == Organization.id)
            .where(
                Organization.id == target_organization_id,
                Organization.status == OrganizationStatus.ACTIVE.value,
                Organization.deleted_at.is_(None),
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.status == MembershipStatus.ACTIVE.value,
            )
        )
    ).one_or_none()
    if row is None:
        raise ForbiddenError("Target organization is unavailable or membership is inactive.")

    _org, membership = row
    auth_session = (
        await session.execute(
            select(AuthSession).where(
                AuthSession.id == session_id,
                AuthSession.user_id == user_id,
                AuthSession.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if auth_session is None:
        raise UnauthorizedError("Session is no longer active.")

    now = datetime.now(UTC)
    expires_at = auth_session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= now:
        auth_session.revoked_at = now
        auth_session.revoke_reason = "expired"
        await session.commit()
        raise UnauthorizedError("Session has expired.")

    auth_session.active_organization_id = target_organization_id
    await set_tenant_context(session, target_organization_id)
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=target_organization_id,
        action="auth.organization.switched",
        resource_type="organization",
        resource_id=target_organization_id,
        actor_user_id=user_id,
        actor_membership_id=membership.id,
        request=request,
    )

    access_token, _ = create_access_token(
        user_id=user_id,
        session_id=session_id,
        organization_id=target_organization_id,
        max_expires_at=expires_at,
    )
    context = await build_auth_context(
        session,
        user_id=user_id,
        session_id=session_id,
        active_organization_id=target_organization_id,
    )
    return context, access_token, expires_at


async def list_user_sessions(
    session: AsyncSession,
    *,
    user_id: UUID,
    limit: int = 50,
    offset: int = 0,
) -> list[AuthSession]:
    """List sessions belonging to the authenticated user."""
    stmt = (
        select(AuthSession)
        .where(AuthSession.user_id == user_id)
        .order_by(AuthSession.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return list((await session.execute(stmt)).scalars().all())
