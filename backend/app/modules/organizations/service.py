"""Service layer for multi-tenant organizations, settings, and branches."""

import logging
import uuid
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import clear_tenant_context, set_tenant_context, set_user_context
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.modules.audit.service import record_audit_event
from app.modules.organizations.models import (
    Branch,
    Organization,
    OrganizationSetting,
    OrganizationStatus,
)
from app.modules.organizations.schemas import (
    BranchCreate,
    BranchUpdate,
    OrganizationCreate,
    OrganizationSettingUpdate,
    OrganizationSummary,
    OrganizationUpdate,
)
from app.modules.rbac.models import MembershipRoleAssignment
from app.modules.rbac.service import bootstrap_organization_roles
from app.modules.users.models import MembershipStatus, OrganizationMembership

logger = logging.getLogger(__name__)


def _is_org_slug_unique_violation(exc: IntegrityError) -> bool:
    """Return True only when IntegrityError specifically violates organizations.slug uniqueness."""
    orig = exc.orig
    if orig is None:
        return False
    sqlstate = getattr(orig, "sqlstate", None)
    diag = getattr(orig, "diag", None)
    constraint_name = getattr(diag, "constraint_name", None) if diag is not None else None
    if sqlstate == "23505" and constraint_name == "uq_organizations_slug":
        return True
    # SQLite fallback for in-memory unit/API tests
    return "UNIQUE constraint failed: organizations.slug" in str(orig)


async def list_user_organizations(
    session: AsyncSession,
    *,
    user_id: UUID,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[OrganizationSummary], int]:
    """List organizations where the authenticated user holds an active membership."""
    await clear_tenant_context(session)
    await set_user_context(session, user_id)

    base_filter = (
        OrganizationMembership.user_id == user_id,
        OrganizationMembership.status == MembershipStatus.ACTIVE.value,
        Organization.deleted_at.is_(None),
    )
    total = int(
        (
            await session.execute(
                select(func.count())
                .select_from(Organization)
                .join(OrganizationMembership, OrganizationMembership.tenant_id == Organization.id)
                .where(*base_filter)
            )
        ).scalar_one()
    )

    stmt = (
        select(Organization, OrganizationMembership)
        .join(OrganizationMembership, OrganizationMembership.tenant_id == Organization.id)
        .where(*base_filter)
        .order_by(OrganizationMembership.is_default.desc(), Organization.name)
        .limit(limit)
        .offset(offset)
    )
    rows = (await session.execute(stmt)).all()
    items = [
        OrganizationSummary(
            id=org.id,
            name=org.name,
            slug=org.slug,
            status=org.status,
            industry=org.industry,
            membership_id=membership.id,
            membership_status=membership.status,
            is_default=membership.is_default,
        )
        for org, membership in rows
    ]
    return items, total


async def create_organization_for_user(
    session: AsyncSession,
    *,
    user_id: UUID,
    payload: OrganizationCreate,
    request: Request | None = None,
) -> tuple[Organization, OrganizationMembership]:
    """Create a new tenant organization, settings, HQ branch, roles, and creator membership."""
    await clear_tenant_context(session)
    await set_user_context(session, user_id)
    has_existing = (
        await session.execute(
            select(OrganizationMembership.id).where(
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.status == MembershipStatus.ACTIVE.value,
            )
        )
    ).first() is not None

    new_org_id = uuid.uuid4()
    await set_tenant_context(session, new_org_id)

    org = Organization(
        id=new_org_id,
        name=payload.name.strip(),
        slug=payload.slug.strip().lower(),
        status=OrganizationStatus.ACTIVE.value,
        industry=payload.industry,
        created_by=user_id,
        updated_by=user_id,
    )
    settings_row = OrganizationSetting(
        tenant_id=new_org_id,
        default_currency=payload.default_currency.upper(),
        timezone=payload.timezone,
        allow_negative_stock=False,
        allow_self_approval_procurement=False,
        gl_posting_enabled=False,
        allow_self_posting_journal=False,
        fiscal_year_start_month=1,
        accounting_basis="accrual",
        default_over_receipt_tolerance_pct=Decimal("0.00"),
        created_by=user_id,
        updated_by=user_id,
    )
    hq_branch = Branch(
        tenant_id=new_org_id,
        code="HQ",
        name="Headquarters",
        is_headquarters=True,
        is_active=True,
        created_by=user_id,
        updated_by=user_id,
    )
    session.add(org)
    try:
        await session.flush()
    except IntegrityError as exc:
        if _is_org_slug_unique_violation(exc):
            raise ConflictError(f"Organization slug '{payload.slug}' is already in use.") from exc
        orig = exc.orig
        diag = getattr(orig, "diag", None)
        logger.error(
            "Unexpected integrity error creating organization",
            extra={
                "extra_fields": {
                    "sqlstate": getattr(orig, "sqlstate", None),
                    "constraint_name": getattr(diag, "constraint_name", None) if diag else None,
                    "table_name": getattr(diag, "table_name", None) if diag else None,
                }
            },
        )
        raise

    session.add_all([settings_row, hq_branch])
    await session.flush()

    admin_role, _member_role = await bootstrap_organization_roles(
        session,
        tenant_id=new_org_id,
        actor_user_id=user_id,
    )
    from app.modules.crm.deals_service import seed_default_pipeline
    from app.modules.crm.service import seed_default_lead_sources
    from app.modules.inventory.seeding import seed_default_warehouse

    await seed_default_lead_sources(
        session,
        tenant_id=new_org_id,
        actor_user_id=user_id,
    )
    await seed_default_pipeline(
        session,
        tenant_id=new_org_id,
        actor_user_id=user_id,
    )
    await seed_default_warehouse(
        session,
        tenant_id=new_org_id,
        actor_user_id=user_id,
    )

    membership = OrganizationMembership(
        tenant_id=new_org_id,
        user_id=user_id,
        status=MembershipStatus.ACTIVE.value,
        is_default=not has_existing,
        joined_at=datetime.now(UTC),
        created_by=user_id,
        updated_by=user_id,
    )
    session.add(membership)
    await session.flush()

    session.add(
        MembershipRoleAssignment(
            tenant_id=new_org_id,
            membership_id=membership.id,
            role_id=admin_role.id,
            assigned_by=user_id,
        )
    )
    await record_audit_event(
        session,
        tenant_id=new_org_id,
        action="organization.created",
        resource_type="organization",
        resource_id=new_org_id,
        actor_user_id=user_id,
        actor_membership_id=membership.id,
        request=request,
        metadata={"name": org.name, "slug": org.slug},
    )
    return org, membership


async def get_current_organization(
    session: AsyncSession,
    *,
    tenant_id: UUID,
) -> Organization:
    """Fetch the active tenant organization."""
    org = (
        await session.execute(
            select(Organization).where(
                Organization.id == tenant_id,
                Organization.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if org is None:
        raise NotFoundError("Organization not found.")
    return org


async def update_current_organization(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    actor_membership_id: UUID,
    payload: OrganizationUpdate,
    request: Request | None = None,
) -> Organization:
    """Update current organization metadata or status."""
    org = await get_current_organization(session, tenant_id=tenant_id)
    changes: dict[str, object] = {}

    if payload.name is not None:
        org.name = payload.name.strip()
        changes["name"] = org.name
    if payload.industry is not None:
        org.industry = payload.industry
        changes["industry"] = org.industry
    if payload.status is not None:
        if payload.status in {OrganizationStatus.SUSPENDED, OrganizationStatus.ARCHIVED}:
            raise ForbiddenError(
                "Self-suspending or archiving the current organization is not permitted."
            )
        org.status = payload.status.value
        changes["status"] = org.status

    org.updated_by = actor_user_id
    await session.flush()
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="organization.updated",
        resource_type="organization",
        resource_id=tenant_id,
        actor_user_id=actor_user_id,
        actor_membership_id=actor_membership_id,
        request=request,
        metadata=changes,
    )
    return org


async def get_organization_settings(
    session: AsyncSession,
    *,
    tenant_id: UUID,
) -> OrganizationSetting:
    """Fetch tenant-scoped settings."""
    row = (
        await session.execute(
            select(OrganizationSetting).where(OrganizationSetting.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Organization settings not found.")
    return row


async def update_organization_settings(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    actor_membership_id: UUID,
    payload: OrganizationSettingUpdate,
    request: Request | None = None,
) -> OrganizationSetting:
    """Update tenant-scoped settings with audit trail."""
    row = await get_organization_settings(session, tenant_id=tenant_id)
    updated_fields: list[str] = []

    if payload.default_currency is not None:
        row.default_currency = payload.default_currency.upper()
        updated_fields.append("default_currency")
    if payload.timezone is not None:
        row.timezone = payload.timezone
        updated_fields.append("timezone")
    if payload.locale is not None:
        row.locale = payload.locale
        updated_fields.append("locale")
    if payload.date_format is not None:
        row.date_format = payload.date_format
        updated_fields.append("date_format")
    if payload.feature_flags is not None:
        row.feature_flags = payload.feature_flags
        updated_fields.append("feature_flags")
    if payload.security_settings is not None:
        row.security_settings = payload.security_settings
        updated_fields.append("security_settings")
    if payload.allow_negative_stock is not None:
        row.allow_negative_stock = payload.allow_negative_stock
        updated_fields.append("allow_negative_stock")
    if payload.allow_self_approval_procurement is not None:
        row.allow_self_approval_procurement = payload.allow_self_approval_procurement
        updated_fields.append("allow_self_approval_procurement")
    if payload.default_over_receipt_tolerance_pct is not None:
        row.default_over_receipt_tolerance_pct = Decimal(
            payload.default_over_receipt_tolerance_pct
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        updated_fields.append("default_over_receipt_tolerance_pct")
    if payload.allow_self_posting_journal is not None:
        row.allow_self_posting_journal = payload.allow_self_posting_journal
        updated_fields.append("allow_self_posting_journal")
    if payload.accounting_basis is not None:
        row.accounting_basis = payload.accounting_basis
        updated_fields.append("accounting_basis")
    if payload.fiscal_year_start_month is not None:
        if payload.fiscal_year_start_month != row.fiscal_year_start_month:
            from app.modules.finance.models import FinFiscalYear

            # Lock settings row before reading fiscal years (global lock order).
            await session.execute(
                select(OrganizationSetting.id)
                .where(OrganizationSetting.id == row.id)
                .with_for_update()
            )
            has_fy = await session.scalar(
                select(FinFiscalYear.id)
                .where(FinFiscalYear.tenant_id == tenant_id)
                .limit(1)
            )
            if has_fy is not None:
                raise ConflictError(
                    "fiscal_year_start_month cannot be changed after fiscal years exist."
                )
            row.fiscal_year_start_month = payload.fiscal_year_start_month
            updated_fields.append("fiscal_year_start_month")

    row.updated_by = actor_user_id
    await session.flush()
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="organization.settings.updated",
        resource_type="organization_settings",
        resource_id=row.id,
        actor_user_id=actor_user_id,
        actor_membership_id=actor_membership_id,
        request=request,
        metadata={"updated_fields": updated_fields},
    )
    return row


async def list_branches(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Branch], int]:
    """List branches belonging to the active tenant."""
    filters = (Branch.tenant_id == tenant_id, Branch.deleted_at.is_(None))
    total = int(
        (
            await session.execute(select(func.count()).select_from(Branch).where(*filters))
        ).scalar_one()
    )
    stmt = (
        select(Branch)
        .where(*filters)
        .order_by(Branch.is_headquarters.desc(), Branch.name)
        .limit(limit)
        .offset(offset)
    )
    items = list((await session.execute(stmt)).scalars().all())
    return items, total


async def create_branch(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    actor_membership_id: UUID,
    payload: BranchCreate,
    request: Request | None = None,
) -> Branch:
    """Create a branch within the active tenant."""
    branch = Branch(
        tenant_id=tenant_id,
        code=payload.code.strip().upper(),
        name=payload.name.strip(),
        is_headquarters=payload.is_headquarters,
        is_active=True,
        address=payload.address,
        created_by=actor_user_id,
        updated_by=actor_user_id,
    )
    session.add(branch)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(f"Branch code '{branch.code}' already exists.") from exc

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="organization.branch.created",
        resource_type="branch",
        resource_id=branch.id,
        actor_user_id=actor_user_id,
        actor_membership_id=actor_membership_id,
        request=request,
        metadata={"code": branch.code, "name": branch.name},
    )
    return branch


async def update_branch(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    branch_id: UUID,
    actor_user_id: UUID,
    actor_membership_id: UUID,
    payload: BranchUpdate,
    request: Request | None = None,
) -> Branch:
    """Update an existing branch within the active tenant."""
    branch = (
        await session.execute(
            select(Branch).where(
                Branch.tenant_id == tenant_id,
                Branch.id == branch_id,
                Branch.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if branch is None:
        raise NotFoundError("Branch not found.")

    if payload.name is not None:
        branch.name = payload.name.strip()
    if payload.is_headquarters is not None:
        branch.is_headquarters = payload.is_headquarters
    if payload.is_active is not None:
        branch.is_active = payload.is_active
    if payload.address is not None:
        branch.address = payload.address
    branch.updated_by = actor_user_id

    await session.flush()
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="organization.branch.updated",
        resource_type="branch",
        resource_id=branch.id,
        actor_user_id=actor_user_id,
        actor_membership_id=actor_membership_id,
        request=request,
        metadata={"code": branch.code, "is_active": branch.is_active},
    )
    return branch
