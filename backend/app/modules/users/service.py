"""Service layer for global users, profiles, memberships, and tenant invitations."""

import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID

from fastapi import Request
from sqlalchemy import Select, func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import (
    clear_tenant_context,
    set_invitation_token_context,
    set_tenant_context,
)
from app.core.email import send_invitation_email
from app.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.core.security import (
    hash_password,
    hash_token_sha256,
    resolve_client_ip,
    validate_password_strength,
)
from app.modules.audit.service import record_audit_event
from app.modules.authentication.rate_limit import enforce_invitation_accept_rate_limit
from app.modules.organizations.models import Organization, OrganizationStatus
from app.modules.rbac.models import MembershipRoleAssignment, Permission, Role, RolePermission
from app.modules.rbac.service import ensure_other_active_admin_exists
from app.modules.users.models import (
    InvitationStatus,
    MembershipStatus,
    OrganizationInvitation,
    OrganizationMembership,
    User,
    UserProfile,
    UserStatus,
)
from app.modules.users.schemas import (
    InvitationCreate,
    InvitationCreateResponse,
    MembershipMemberRead,
    MembershipUpdate,
    UserProfileRead,
    UserProfileUpdate,
    UserRead,
)


async def create_global_user(
    session: AsyncSession,
    *,
    email: str,
    password: str,
    full_name: str,
) -> tuple[User, UserProfile]:
    """Create a global user account and profile with Argon2id password hashing."""
    normalized_email = email.strip().lower()
    validate_password_strength(password)

    user = User(
        email=normalized_email,
        password_hash=hash_password(password),
        status=UserStatus.ACTIVE.value,
        is_email_verified=False,
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError("An account with this email already exists.") from exc

    profile = UserProfile(
        user_id=user.id,
        full_name=full_name.strip(),
        display_name=full_name.strip(),
    )
    session.add(profile)
    await session.flush()
    return user, profile


async def get_user_with_profile(session: AsyncSession, *, user_id: UUID) -> UserRead:
    """Fetch user and global profile."""
    user = (
        await session.execute(
            select(User).where(User.id == user_id, User.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if user is None:
        raise NotFoundError("User not found.")

    profile = (
        await session.execute(select(UserProfile).where(UserProfile.user_id == user.id))
    ).scalar_one_or_none()

    return UserRead(
        id=user.id,
        email=user.email,
        status=user.status,
        is_email_verified=user.is_email_verified,
        last_login_at=user.last_login_at,
        created_at=user.created_at,
        profile=UserProfileRead.model_validate(profile) if profile else None,
    )


async def update_user_profile(
    session: AsyncSession,
    *,
    user_id: UUID,
    payload: UserProfileUpdate,
) -> UserRead:
    """Update the authenticated user's global profile."""
    profile = (
        await session.execute(select(UserProfile).where(UserProfile.user_id == user_id))
    ).scalar_one_or_none()
    if profile is None:
        raise NotFoundError("User profile not found.")

    if payload.full_name is not None:
        profile.full_name = payload.full_name.strip()
    if payload.display_name is not None:
        profile.display_name = payload.display_name.strip()
    if payload.phone is not None:
        profile.phone = payload.phone.strip()
    if payload.job_title is not None:
        profile.job_title = payload.job_title.strip()
    if payload.preferences is not None:
        profile.preferences = payload.preferences

    await session.flush()
    return await get_user_with_profile(session, user_id=user_id)


async def list_organization_members(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[MembershipMemberRead], int]:
    """List members of the active organization along with assigned roles."""
    total = int(
        (
            await session.execute(
                select(func.count())
                .select_from(OrganizationMembership)
                .where(OrganizationMembership.tenant_id == tenant_id)
            )
        ).scalar_one()
    )

    stmt = (
        select(OrganizationMembership, User, UserProfile)
        .join(User, User.id == OrganizationMembership.user_id)
        .outerjoin(UserProfile, UserProfile.user_id == User.id)
        .where(OrganizationMembership.tenant_id == tenant_id)
        .order_by(OrganizationMembership.created_at.asc())
        .limit(limit)
        .offset(offset)
    )
    rows = (await session.execute(stmt)).all()
    membership_ids = [m.id for m, _, _ in rows]

    roles_by_membership: dict[UUID, list[tuple[UUID, str]]] = {mid: [] for mid in membership_ids}
    if membership_ids:
        role_rows = (
            await session.execute(
                select(MembershipRoleAssignment.membership_id, Role.id, Role.name)
                .join(Role, MembershipRoleAssignment.role_id == Role.id)
                .where(
                    MembershipRoleAssignment.tenant_id == tenant_id,
                    MembershipRoleAssignment.membership_id.in_(membership_ids),
                )
                .order_by(Role.name)
            )
        ).all()
        for mid, rid, rname in role_rows:
            roles_by_membership.setdefault(mid, []).append((rid, rname))

    items = [
        MembershipMemberRead(
            id=membership.id,
            tenant_id=membership.tenant_id,
            user_id=user.id,
            email=user.email,
            full_name=profile.full_name if profile else user.email,
            user_status=user.status,
            status=membership.status,
            is_default=membership.is_default,
            joined_at=membership.joined_at,
            role_ids=[r[0] for r in roles_by_membership.get(membership.id, [])],
            role_names=[r[1] for r in roles_by_membership.get(membership.id, [])],
        )
        for membership, user, profile in rows
    ]
    return items, total


async def update_membership_status(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    membership_id: UUID,
    actor_user_id: UUID,
    actor_membership_id: UUID,
    payload: MembershipUpdate,
    request: Request | None = None,
) -> OrganizationMembership:
    """Update a member's status within the active organization."""
    membership = (
        await session.execute(
            select(OrganizationMembership)
            .where(
                OrganizationMembership.tenant_id == tenant_id,
                OrganizationMembership.id == membership_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if membership is None:
        raise NotFoundError("Organization membership not found.")

    if membership.id == actor_membership_id and payload.status != MembershipStatus.ACTIVE:
        raise BadRequestError("Cannot suspend or revoke your own active membership.")

    if (
        membership.status == MembershipStatus.ACTIVE.value
        and payload.status != MembershipStatus.ACTIVE
    ):
        has_admin_role = (
            await session.execute(
                select(MembershipRoleAssignment.id)
                .join(Role, Role.id == MembershipRoleAssignment.role_id)
                .where(
                    MembershipRoleAssignment.tenant_id == tenant_id,
                    MembershipRoleAssignment.membership_id == membership.id,
                    Role.slug == "organization_admin",
                )
            )
        ).first() is not None
        if has_admin_role:
            await ensure_other_active_admin_exists(
                session,
                tenant_id=tenant_id,
                exclude_membership_id=membership.id,
            )

    previous_status = membership.status
    membership.status = payload.status.value
    membership.updated_by = actor_user_id
    await session.flush()

    if (
        previous_status != membership.status
        and membership.status
        in {MembershipStatus.SUSPENDED.value, MembershipStatus.REVOKED.value}
    ):
        from app.modules.crm.service import unassign_crm_records_for_membership
        from app.modules.sales.ownership_service import unassign_sales_records_for_membership

        await unassign_crm_records_for_membership(
            session,
            tenant_id=tenant_id,
            target_membership_id=membership.id,
            actor_user_id=actor_user_id,
            actor_membership_id=actor_membership_id,
            request=request,
        )
        await unassign_sales_records_for_membership(
            session,
            tenant_id=tenant_id,
            target_membership_id=membership.id,
            actor_user_id=actor_user_id,
            actor_membership_id=actor_membership_id,
            request=request,
        )

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="membership.status.updated",
        resource_type="organization_membership",
        resource_id=membership.id,
        actor_user_id=actor_user_id,
        actor_membership_id=actor_membership_id,
        request=request,
        metadata={"previous_status": previous_status, "new_status": membership.status},
    )
    return membership


async def list_invitations(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[OrganizationInvitation], int]:
    """List invitations belonging to the active tenant."""
    total = int(
        (
            await session.execute(
                select(func.count())
                .select_from(OrganizationInvitation)
                .where(OrganizationInvitation.tenant_id == tenant_id)
            )
        ).scalar_one()
    )
    stmt = (
        select(OrganizationInvitation)
        .where(OrganizationInvitation.tenant_id == tenant_id)
        .order_by(OrganizationInvitation.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    items = list((await session.execute(stmt)).scalars().all())
    return items, total


async def create_invitation(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    actor_membership_id: UUID,
    actor_permissions: frozenset[str],
    payload: InvitationCreate,
    request: Request | None = None,
) -> InvitationCreateResponse:
    """Create a tenant-scoped invitation storing only SHA-256 hash of the token."""
    settings = get_settings()
    normalized_email = str(payload.email).strip().lower()
    now = datetime.now(UTC)

    if payload.role_id is not None:
        if "rbac:assignment:manage" not in actor_permissions:
            raise ForbiddenError(
                "Missing required permission to invite with an explicit role: "
                "rbac:assignment:manage"
            )
        role = (
            await session.execute(
                select(Role).where(Role.tenant_id == tenant_id, Role.id == payload.role_id)
            )
        ).scalar_one_or_none()
        if role is None:
            raise BadRequestError("Invited role does not belong to this organization.")
        role_perm_codes = list(
            (
                await session.execute(
                    select(Permission.code)
                    .join(RolePermission, RolePermission.permission_id == Permission.id)
                    .where(
                        RolePermission.tenant_id == tenant_id,
                        RolePermission.role_id == role.id,
                    )
                )
            )
            .scalars()
            .all()
        )
        missing_perms = sorted(set(role_perm_codes) - actor_permissions)
        if missing_perms:
            raise ForbiddenError(
                "Cannot invite a user with permissions you do not possess.",
                details={"missing_permissions": missing_perms},
            )

    existing_member = (
        await session.execute(
            select(OrganizationMembership)
            .join(User, User.id == OrganizationMembership.user_id)
            .where(
                OrganizationMembership.tenant_id == tenant_id,
                User.email == normalized_email,
                OrganizationMembership.status == MembershipStatus.ACTIVE.value,
            )
        )
    ).scalar_one_or_none()
    if existing_member is not None:
        raise ConflictError("User is already an active member of this organization.")

    pending_invites = list(
        (
            await session.execute(
                select(OrganizationInvitation)
                .where(
                    OrganizationInvitation.tenant_id == tenant_id,
                    OrganizationInvitation.email == normalized_email,
                    OrganizationInvitation.status == InvitationStatus.PENDING.value,
                )
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    for existing_inv in pending_invites:
        inv_exp = existing_inv.expires_at
        if inv_exp.tzinfo is None:
            inv_exp = inv_exp.replace(tzinfo=UTC)
        if inv_exp <= now:
            existing_inv.status = InvitationStatus.EXPIRED.value
        else:
            raise ConflictError("An active pending invitation already exists for this email.")

    await session.flush()

    raw_token = secrets.token_urlsafe(32)
    invitation = OrganizationInvitation(
        tenant_id=tenant_id,
        email=normalized_email,
        role_id=payload.role_id,
        token_hash=hash_token_sha256(raw_token),
        status=InvitationStatus.PENDING.value,
        invited_by=actor_user_id,
        expires_at=now + timedelta(hours=settings.INVITATION_EXPIRE_HOURS),
    )
    session.add(invitation)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError("An active pending invitation already exists for this email.") from exc

    org_name = (
        await session.execute(select(Organization.name).where(Organization.id == tenant_id))
    ).scalar_one_or_none() or "Business Suite Organization"

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="invitation.created",
        resource_type="organization_invitation",
        resource_id=invitation.id,
        actor_user_id=actor_user_id,
        actor_membership_id=actor_membership_id,
        request=request,
        metadata={"email": normalized_email, "role_id": str(payload.role_id)},
    )
    await send_invitation_email(
        to_email=normalized_email,
        organization_name=org_name,
        organization_id=tenant_id,
        invitation_id=invitation.id,
        invite_token=raw_token,
    )
    return InvitationCreateResponse(
        id=invitation.id,
        tenant_id=invitation.tenant_id,
        email=invitation.email,
        role_id=invitation.role_id,
        status=invitation.status,
        expires_at=invitation.expires_at,
        accepted_at=invitation.accepted_at,
        revoked_at=invitation.revoked_at,
        created_at=invitation.created_at,
        delivery_status="sent",
    )


async def revoke_invitation(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    invitation_id: UUID,
    actor_user_id: UUID,
    actor_membership_id: UUID,
    request: Request | None = None,
) -> OrganizationInvitation:
    """Revoke a pending organization invitation."""
    invitation = (
        await session.execute(
            select(OrganizationInvitation).where(
                OrganizationInvitation.tenant_id == tenant_id,
                OrganizationInvitation.id == invitation_id,
            )
        )
    ).scalar_one_or_none()
    if invitation is None:
        raise NotFoundError("Invitation not found.")
    if invitation.status != InvitationStatus.PENDING.value:
        raise BadRequestError("Only pending invitations can be revoked.")

    now = datetime.now(UTC)
    invitation.status = InvitationStatus.REVOKED.value
    invitation.revoked_at = now
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="invitation.revoked",
        resource_type="organization_invitation",
        resource_id=invitation.id,
        actor_user_id=actor_user_id,
        actor_membership_id=actor_membership_id,
        request=request,
        metadata={"email": invitation.email},
    )
    return invitation


def _invitation_token_lookup_stmt(token_hash: str) -> Select[tuple[UUID, UUID]]:
    """Build the unlocked STEP A lookup restricted to invitation id and tenant_id.

    `FOR UPDATE` must not appear here: row locking is evaluated against both the SELECT and
    UPDATE RLS policies, and the UPDATE policy fails closed while `current_app_tenant_id()`
    is NULL.
    """
    return select(OrganizationInvitation.id, OrganizationInvitation.tenant_id).where(
        OrganizationInvitation.token_hash == token_hash
    )


def _invitation_lock_stmt(
    invitation_id: UUID,
    tenant_id: UUID,
    token_hash: str,
) -> Select[tuple[OrganizationInvitation]]:
    """Build the STEP C tenant-scoped lock/revalidation query for the exact invitation row."""
    return (
        select(OrganizationInvitation)
        .where(
            OrganizationInvitation.id == invitation_id,
            OrganizationInvitation.tenant_id == tenant_id,
            OrganizationInvitation.token_hash == token_hash,
        )
        .with_for_update()
    )


async def accept_invitation(
    session: AsyncSession,
    *,
    raw_token: str,
    user_id: UUID,
    user_email: str,
    request: Request | None = None,
) -> OrganizationMembership:
    """Atomically accept an invitation token with rate limits, checks, and role preservation.

    Security sequence (RLS-safe):

    STEP A: Resolve the invitation by token hash under the existing invitation SELECT policy
        with a NULL tenant context. Only the invitation `id` and `tenant_id` are read, and
        `FOR UPDATE` is deliberately not used: PostgreSQL evaluates row locking against both
        the SELECT and UPDATE policies, and the UPDATE policy requires `current_app_tenant_id()`
        to match, which fails closed (0 rows -> 404) before any tenant is known.

    STEP B: Establish a transaction-local tenant context derived exclusively from the matched
        invitation row. Tenant IDs from request headers/body are never trusted.

    STEP C: Lock the exact row with `SELECT ... FOR UPDATE` under the now-valid tenant context
        and revalidate identity, token hash, status, acceptance/revocation timestamps, expiry,
        invitee email, organization state, and role ownership.

    STEP D: Claim the invitation with a conditional UPDATE and mutate membership atomically so
        concurrent duplicate acceptance is rejected safely.
    """
    client_ip = resolve_client_ip(request)
    token_hash = hash_token_sha256(raw_token)
    await enforce_invitation_accept_rate_limit(
        ip_address=client_ip,
        user_id=user_id,
        token_hash=token_hash,
    )

    # STEP A — token-restricted lookup, no FOR UPDATE, no tenant context.
    await clear_tenant_context(session)
    await set_invitation_token_context(session, token_hash)

    token_match = (
        await session.execute(_invitation_token_lookup_stmt(token_hash))
    ).first()
    if token_match is None:
        raise NotFoundError("Invitation is invalid or no longer active.")

    invitation_id: UUID = token_match.id
    token_tenant_id: UUID = token_match.tenant_id

    # STEP B — trusted tenant context derived only from the matched invitation record.
    await set_tenant_context(session, token_tenant_id)

    # STEP C — lock and revalidate the exact invitation row.
    invitation = (
        await session.execute(
            _invitation_lock_stmt(invitation_id, token_tenant_id, token_hash)
        )
    ).scalar_one_or_none()
    if invitation is None:
        raise NotFoundError("Invitation is invalid or no longer active.")

    if (
        invitation.id != invitation_id
        or invitation.tenant_id != token_tenant_id
        or not hmac.compare_digest(invitation.token_hash, token_hash)
    ):
        raise NotFoundError("Invitation is invalid or no longer active.")

    now = datetime.now(UTC)

    if (
        invitation.status == InvitationStatus.REVOKED.value
        or invitation.revoked_at is not None
    ):
        raise NotFoundError("Invitation is invalid or no longer active.")

    if (
        invitation.status == InvitationStatus.ACCEPTED.value
        or invitation.accepted_at is not None
    ):
        raise ConflictError("Invitation has already been accepted or revoked.")

    expires_at = invitation.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if invitation.status == InvitationStatus.EXPIRED.value or expires_at <= now:
        invitation.status = InvitationStatus.EXPIRED.value
        await session.flush()
        raise BadRequestError("Invitation has expired.")

    if invitation.status != InvitationStatus.PENDING.value:
        raise BadRequestError("Invitation is no longer active.")

    if invitation.email.lower() != user_email.strip().lower():
        raise ForbiddenError("Invitation email does not match the authenticated account.")

    tenant_id = invitation.tenant_id
    if tenant_id != token_tenant_id:
        raise NotFoundError("Invitation is invalid or no longer active.")

    org = (
        await session.execute(
            select(Organization).where(
                Organization.id == tenant_id,
                Organization.status == OrganizationStatus.ACTIVE.value,
                Organization.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if org is None:
        raise ForbiddenError("Target organization is inactive or unavailable.")

    # Validate target role existence & tenant ownership prior to claiming the invitation token
    if invitation.role_id is not None:
        invited_role = (
            await session.execute(
                select(Role).where(
                    Role.id == invitation.role_id,
                    Role.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        if invited_role is None:
            raise BadRequestError("Invited role no longer exists in this organization.")
        target_role_id: UUID = invited_role.id
    else:
        member_role = (
            await session.execute(
                select(Role).where(Role.tenant_id == tenant_id, Role.slug == "member")
            )
        ).scalar_one_or_none()
        if member_role is None:
            raise BadRequestError("Default member role is missing for this organization.")
        target_role_id = member_role.id

    # STEP D — conditional claim; exactly one concurrent winner can pass this UPDATE.
    claimed = cast(
        CursorResult[Any],
        await session.execute(
            update(OrganizationInvitation)
            .where(
                OrganizationInvitation.id == invitation_id,
                OrganizationInvitation.tenant_id == tenant_id,
                OrganizationInvitation.token_hash == token_hash,
                OrganizationInvitation.status == InvitationStatus.PENDING.value,
                OrganizationInvitation.accepted_at.is_(None),
                OrganizationInvitation.revoked_at.is_(None),
            )
            .values(status=InvitationStatus.ACCEPTED.value, accepted_at=now)
        ),
    )
    if claimed.rowcount != 1:
        raise ConflictError("Invitation has already been accepted or revoked.")

    membership = (
        await session.execute(
            select(OrganizationMembership)
            .where(
                OrganizationMembership.tenant_id == tenant_id,
                OrganizationMembership.user_id == user_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()

    if membership is None:
        membership = OrganizationMembership(
            tenant_id=tenant_id,
            user_id=user_id,
            status=MembershipStatus.ACTIVE.value,
            is_default=False,
            joined_at=now,
            invited_by=invitation.invited_by,
            created_by=user_id,
            updated_by=user_id,
        )
        session.add(membership)
        await session.flush()
    else:
        membership.status = MembershipStatus.ACTIVE.value
        membership.joined_at = membership.joined_at or now
        membership.updated_by = user_id
        await session.flush()

    # Role merge / preservation policy:
    # - New memberships (no existing roles): assign `target_role_id` (`invitation.role_id` or
    #   default `member`).
    # - Existing memberships: NEVER delete existing roles; preserve all existing valid roles, and
    #   add `invitation.role_id` only if explicitly specified and not already assigned.
    existing_role_ids = set(
        (
            await session.execute(
                select(MembershipRoleAssignment.role_id)
                .join(Role, Role.id == MembershipRoleAssignment.role_id)
                .where(
                    MembershipRoleAssignment.tenant_id == tenant_id,
                    MembershipRoleAssignment.membership_id == membership.id,
                    Role.tenant_id == tenant_id,
                )
            )
        )
        .scalars()
        .all()
    )

    roles_to_add: list[UUID] = []
    if not existing_role_ids:
        roles_to_add.append(target_role_id)
    elif invitation.role_id is not None and target_role_id not in existing_role_ids:
        roles_to_add.append(target_role_id)

    for rid in roles_to_add:
        session.add(
            MembershipRoleAssignment(
                tenant_id=tenant_id,
                membership_id=membership.id,
                role_id=rid,
                assigned_by=user_id,
            )
        )

    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="invitation.accepted",
        resource_type="organization_invitation",
        resource_id=invitation.id,
        actor_user_id=user_id,
        actor_membership_id=membership.id,
        request=request,
        metadata={"email": invitation.email},
    )
    return membership
