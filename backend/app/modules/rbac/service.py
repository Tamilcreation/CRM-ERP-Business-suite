"""RBAC service for permission catalog, tenant roles, and membership assignments."""

import uuid
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session_factory, set_tenant_context
from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ServiceUnavailableError,
)
from app.modules.organizations.models import Organization
from app.modules.rbac.catalog import (
    AGING_3D3C_PERMISSION_CODES,
    ALL_PERMISSIONS,
    AP_3D2B_PERMISSION_CODES,
    AR_3D1_PERMISSION_CODES,
    CRM_2D_PERMISSION_CODES,
    FINANCE_3C_PERMISSION_CODES,
    INVENTORY_3A_PERMISSION_CODES,
    INVENTORY_GL_3D2A_PERMISSION_CODES,
    ORG_ADMIN_PERMISSION_CODES,
    ORG_MEMBER_PERMISSION_CODES,
    PROCUREMENT_3B_PERMISSION_CODES,
    READ_ONLY_PERMISSION_CODES,
    RECEIPTS_3D3A_PERMISSION_CODES,
    SALES_2E_PERMISSION_CODES,
    SALES_MANAGER_PERMISSION_CODES,
    SALES_REP_PERMISSION_CODES,
    SUPPLIER_PAYMENTS_3D3B_PERMISSION_CODES,
)
from app.modules.rbac.models import (
    MembershipRoleAssignment,
    Permission,
    Role,
    RolePermission,
)
from app.modules.rbac.schemas import RoleCreate, RoleRead, RoleUpdate
from app.modules.users.models import MembershipStatus, OrganizationMembership


async def report_permissions_present(session: AsyncSession) -> bool:
    codes = await session.scalars(
        select(Permission.code).where(Permission.code.in_(CRM_2D_PERMISSION_CODES))
    )
    return CRM_2D_PERMISSION_CODES.issubset(codes)


async def sales_permissions_present(session: AsyncSession) -> bool:
    codes = await session.scalars(
        select(Permission.code).where(Permission.code.in_(SALES_2E_PERMISSION_CODES))
    )
    return SALES_2E_PERMISSION_CODES.issubset(codes)


async def inventory_permissions_present(session: AsyncSession) -> bool:
    codes = await session.scalars(
        select(Permission.code).where(Permission.code.in_(INVENTORY_3A_PERMISSION_CODES))
    )
    return INVENTORY_3A_PERMISSION_CODES.issubset(codes)


async def procurement_permissions_present(session: AsyncSession) -> bool:
    codes = await session.scalars(
        select(Permission.code).where(Permission.code.in_(PROCUREMENT_3B_PERMISSION_CODES))
    )
    return PROCUREMENT_3B_PERMISSION_CODES.issubset(codes)


async def finance_permissions_present(session: AsyncSession) -> bool:
    codes = await session.scalars(
        select(Permission.code).where(Permission.code.in_(FINANCE_3C_PERMISSION_CODES))
    )
    return FINANCE_3C_PERMISSION_CODES.issubset(codes)


async def ar_permissions_present(session: AsyncSession) -> bool:
    codes = await session.scalars(
        select(Permission.code).where(Permission.code.in_(AR_3D1_PERMISSION_CODES))
    )
    return AR_3D1_PERMISSION_CODES.issubset(codes)


async def inventory_gl_permissions_present(session: AsyncSession) -> bool:
    codes = await session.scalars(
        select(Permission.code).where(Permission.code.in_(INVENTORY_GL_3D2A_PERMISSION_CODES))
    )
    return INVENTORY_GL_3D2A_PERMISSION_CODES.issubset(codes)


async def ap_permissions_present(session: AsyncSession) -> bool:
    codes = await session.scalars(
        select(Permission.code).where(Permission.code.in_(AP_3D2B_PERMISSION_CODES))
    )
    return AP_3D2B_PERMISSION_CODES.issubset(codes)


async def receipts_permissions_present(session: AsyncSession) -> bool:
    codes = await session.scalars(
        select(Permission.code).where(Permission.code.in_(RECEIPTS_3D3A_PERMISSION_CODES))
    )
    return RECEIPTS_3D3A_PERMISSION_CODES.issubset(codes)


async def supplier_payments_permissions_present(session: AsyncSession) -> bool:
    codes = await session.scalars(
        select(Permission.code).where(
            Permission.code.in_(SUPPLIER_PAYMENTS_3D3B_PERMISSION_CODES)
        )
    )
    return SUPPLIER_PAYMENTS_3D3B_PERMISSION_CODES.issubset(codes)


async def aging_permissions_present(session: AsyncSession) -> bool:
    codes = await session.scalars(
        select(Permission.code).where(Permission.code.in_(AGING_3D3C_PERMISSION_CODES))
    )
    return AGING_3D3C_PERMISSION_CODES.issubset(codes)


async def check_report_permission_catalog() -> tuple[bool, str]:
    try:
        async with get_session_factory()() as session:
            if await report_permissions_present(session):
                return True, "ok"
    except SQLAlchemyError:
        return False, "Cannot read the CRM report permission catalog."
    return False, "Required CRM report permissions are missing."


async def check_sales_permission_catalog() -> tuple[bool, str]:
    try:
        async with get_session_factory()() as session:
            if await sales_permissions_present(session):
                return True, "ok"
    except SQLAlchemyError:
        return False, "Cannot read the Sales 2E permission catalog."
    return False, "Required Sales 2E permissions are missing."


async def check_inventory_permission_catalog() -> tuple[bool, str]:
    try:
        async with get_session_factory()() as session:
            if await inventory_permissions_present(session):
                return True, "ok"
    except SQLAlchemyError:
        return False, "Cannot read the Inventory 3A permission catalog."
    return False, "Required Inventory 3A permissions are missing."


async def check_procurement_permission_catalog() -> tuple[bool, str]:
    try:
        async with get_session_factory()() as session:
            if await procurement_permissions_present(session):
                return True, "ok"
    except SQLAlchemyError:
        return False, "Cannot read the Procurement 3B permission catalog."
    return False, "Required Procurement 3B permissions are missing."


async def check_finance_permission_catalog() -> tuple[bool, str]:
    try:
        async with get_session_factory()() as session:
            if await finance_permissions_present(session):
                return True, "ok"
    except SQLAlchemyError:
        return False, "Cannot read the Finance 3C permission catalog."
    return False, "Required Finance 3C permissions are missing."


async def check_ar_permission_catalog() -> tuple[bool, str]:
    try:
        async with get_session_factory()() as session:
            if await ar_permissions_present(session):
                return True, "ok"
    except SQLAlchemyError:
        return False, "Cannot read the AR 3D-1 permission catalog."
    return False, "Required AR 3D-1 permissions are missing."


async def check_ap_permission_catalog() -> tuple[bool, str]:
    try:
        async with get_session_factory()() as session:
            if await ap_permissions_present(session):
                return True, "ok"
    except SQLAlchemyError:
        return False, "Cannot read the AP 3D-2b permission catalog."
    return False, "Required AP 3D-2b permissions are missing."


async def check_receipts_permission_catalog() -> tuple[bool, str]:
    try:
        async with get_session_factory()() as session:
            if await receipts_permissions_present(session):
                return True, "ok"
    except SQLAlchemyError:
        return False, "Cannot read the Receipts 3D-3a permission catalog."
    return False, "Required Receipts 3D-3a permissions are missing."


async def check_supplier_payments_permission_catalog() -> tuple[bool, str]:
    try:
        async with get_session_factory()() as session:
            if await supplier_payments_permissions_present(session):
                return True, "ok"
    except SQLAlchemyError:
        return False, "Cannot read the Supplier Payments 3D-3b permission catalog."
    return False, "Required Supplier Payments 3D-3b permissions are missing."


async def check_aging_permission_catalog() -> tuple[bool, str]:
    try:
        async with get_session_factory()() as session:
            if await aging_permissions_present(session):
                return True, "ok"
    except SQLAlchemyError:
        return False, "Cannot read the Aging 3D-3c permission catalog."
    return False, "Required Aging 3D-3c permissions are missing."


async def ensure_permissions_seeded(session: AsyncSession) -> dict[str, Permission]:
    """Load canonical permissions, seeding missing entries only in non-Postgres tests."""
    existing = list((await session.execute(select(Permission))).scalars().all())
    by_code = {perm.code: perm for perm in existing}

    if len(by_code) < len(ALL_PERMISSIONS) and session.get_bind().dialect.name == "sqlite":
        for spec in ALL_PERMISSIONS:
            if spec.code not in by_code:
                perm = Permission(
                    id=uuid.uuid5(uuid.NAMESPACE_DNS, f"business-suite.perm.{spec.code}"),
                    code=spec.code,
                    module=spec.module,
                    resource=spec.resource,
                    action=spec.action,
                    description=spec.description,
                )
                session.add(perm)
                by_code[spec.code] = perm
        await session.flush()

    return by_code


async def list_permissions(
    session: AsyncSession,
    *,
    limit: int = 100,
    offset: int = 0,
) -> tuple[list[Permission], int]:
    """List canonical `<module>:<resource>:<action>` permissions."""
    await ensure_permissions_seeded(session)
    total = int(
        (await session.execute(select(func.count()).select_from(Permission))).scalar_one()
    )
    stmt = (
        select(Permission)
        .order_by(Permission.module, Permission.resource, Permission.action)
        .limit(limit)
        .offset(offset)
    )
    items = list((await session.execute(stmt)).scalars().all())
    return items, total


async def bootstrap_organization_roles(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
) -> tuple[Role, Role]:
    """Create initial tenant-scoped Organization Admin and Member roles with explicit perms."""
    perm_map = await ensure_permissions_seeded(session)
    if not CRM_2D_PERMISSION_CODES.issubset(perm_map):
        raise ServiceUnavailableError("CRM report permission catalog is unavailable.")
    if not SALES_2E_PERMISSION_CODES.issubset(perm_map):
        raise ServiceUnavailableError("Sales 2E permission catalog is unavailable.")
    if not INVENTORY_3A_PERMISSION_CODES.issubset(perm_map):
        raise ServiceUnavailableError("Inventory 3A permission catalog is unavailable.")
    if not PROCUREMENT_3B_PERMISSION_CODES.issubset(perm_map):
        raise ServiceUnavailableError("Procurement 3B permission catalog is unavailable.")

    admin_role = Role(
        tenant_id=tenant_id,
        name="Organization Admin",
        slug="organization_admin",
        description="Manages organization settings, members, invitations, roles, and audit logs.",
        is_system=True,
        created_by=actor_user_id,
        updated_by=actor_user_id,
    )
    member_role = Role(
        tenant_id=tenant_id,
        name="Member",
        slug="member",
        description="Standard read access to organization overview, branches, and members.",
        is_system=True,
        created_by=actor_user_id,
        updated_by=actor_user_id,
    )
    sales_manager_role = Role(
        tenant_id=tenant_id,
        name="Sales Manager",
        slug="sales_manager",
        description=(
            "Manages all tenant CRM leads, accounts, contacts, pipelines, deals, and exports."
        ),
        is_system=True,
        created_by=actor_user_id,
        updated_by=actor_user_id,
    )
    sales_rep_role = Role(
        tenant_id=tenant_id,
        name="Sales Rep",
        slug="sales_rep",
        description="Manages own CRM records, closes own deals, and claims unassigned leads.",
        is_system=True,
        created_by=actor_user_id,
        updated_by=actor_user_id,
    )
    read_only_role = Role(
        tenant_id=tenant_id,
        name="Read-Only",
        slug="read_only",
        description="Read-only access across tenant organization and CRM records.",
        is_system=True,
        created_by=actor_user_id,
        updated_by=actor_user_id,
    )
    session.add_all([admin_role, member_role, sales_manager_role, sales_rep_role, read_only_role])
    await session.flush()

    role_grants = (
        (admin_role, ORG_ADMIN_PERMISSION_CODES),
        (member_role, ORG_MEMBER_PERMISSION_CODES),
        (sales_manager_role, SALES_MANAGER_PERMISSION_CODES),
        (sales_rep_role, SALES_REP_PERMISSION_CODES),
        (read_only_role, READ_ONLY_PERMISSION_CODES),
    )
    for role, codes in role_grants:
        for code in codes:
            perm = perm_map.get(code)
            if perm is not None:
                session.add(
                    RolePermission(
                        tenant_id=tenant_id,
                        role_id=role.id,
                        permission_id=perm.id,
                    )
                )
    await session.flush()
    return admin_role, member_role


async def _sync_default_crm_roles(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID | None = None,
    reports_only: bool = False,
    sales_only: bool = False,
    inventory_only: bool = False,
    procurement_only: bool = False,
    finance_only: bool = False,
    ar_only: bool = False,
    inventory_gl_only: bool = False,
    ap_only: bool = False,
    receipts_only: bool = False,
    supplier_payments_only: bool = False,
    aging_only: bool = False,
) -> dict[str, int]:
    """Idempotently ensure default roles have catalog grants for each delivered phase."""
    await set_tenant_context(session, tenant_id)
    perm_map = await ensure_permissions_seeded(session)
    if reports_only and not CRM_2D_PERMISSION_CODES.issubset(perm_map):
        raise ServiceUnavailableError("CRM report permission catalog is unavailable.")
    if sales_only and not SALES_2E_PERMISSION_CODES.issubset(perm_map):
        raise ServiceUnavailableError("Sales 2E permission catalog is unavailable.")
    if inventory_only and not INVENTORY_3A_PERMISSION_CODES.issubset(perm_map):
        raise ServiceUnavailableError("Inventory 3A permission catalog is unavailable.")
    if procurement_only and not PROCUREMENT_3B_PERMISSION_CODES.issubset(perm_map):
        raise ServiceUnavailableError("Procurement 3B permission catalog is unavailable.")
    if finance_only and not FINANCE_3C_PERMISSION_CODES.issubset(perm_map):
        raise ServiceUnavailableError("Finance 3C permission catalog is unavailable.")
    if ar_only and not AR_3D1_PERMISSION_CODES.issubset(perm_map):
        raise ServiceUnavailableError("AR 3D-1 permission catalog is unavailable.")
    if inventory_gl_only and not INVENTORY_GL_3D2A_PERMISSION_CODES.issubset(perm_map):
        raise ServiceUnavailableError("Inventory GL 3D-2a permission catalog is unavailable.")
    if ap_only and not AP_3D2B_PERMISSION_CODES.issubset(perm_map):
        raise ServiceUnavailableError("AP 3D-2b permission catalog is unavailable.")
    if receipts_only and not RECEIPTS_3D3A_PERMISSION_CODES.issubset(perm_map):
        raise ServiceUnavailableError("Receipts 3D-3a permission catalog is unavailable.")
    if supplier_payments_only and not SUPPLIER_PAYMENTS_3D3B_PERMISSION_CODES.issubset(perm_map):
        raise ServiceUnavailableError(
            "Supplier Payments 3D-3b permission catalog is unavailable."
        )
    if aging_only and not AGING_3D3C_PERMISSION_CODES.issubset(perm_map):
        raise ServiceUnavailableError("Aging 3D-3c permission catalog is unavailable.")

    existing_roles = {
        r.slug: r
        for r in (
            await session.execute(select(Role).where(Role.tenant_id == tenant_id))
        )
        .scalars()
        .all()
    }

    default_role_specs = (
        (
            "organization_admin",
            "Organization Admin",
            "Manages organization settings, members, invitations, roles, and audit logs.",
            ORG_ADMIN_PERMISSION_CODES,
        ),
        (
            "sales_manager",
            "Sales Manager",
            "Manages all tenant CRM leads, accounts, contacts, pipelines, deals, and exports.",
            SALES_MANAGER_PERMISSION_CODES,
        ),
        (
            "sales_rep",
            "Sales Rep",
            "Manages own CRM records, closes own deals, and claims unassigned leads.",
            SALES_REP_PERMISSION_CODES,
        ),
        (
            "read_only",
            "Read-Only",
            "Read-only access across tenant organization and CRM records.",
            READ_ONLY_PERMISSION_CODES,
        ),
    )

    roles_created = 0
    grants_added = 0
    scoped_filter: frozenset[str] | None = None
    if reports_only:
        scoped_filter = CRM_2D_PERMISSION_CODES
    elif sales_only:
        scoped_filter = SALES_2E_PERMISSION_CODES
    elif inventory_only:
        scoped_filter = INVENTORY_3A_PERMISSION_CODES
    elif procurement_only:
        scoped_filter = PROCUREMENT_3B_PERMISSION_CODES
    elif finance_only:
        scoped_filter = FINANCE_3C_PERMISSION_CODES
    elif ar_only:
        scoped_filter = AR_3D1_PERMISSION_CODES
    elif inventory_gl_only:
        scoped_filter = INVENTORY_GL_3D2A_PERMISSION_CODES
    elif ap_only:
        scoped_filter = AP_3D2B_PERMISSION_CODES
    elif receipts_only:
        scoped_filter = RECEIPTS_3D3A_PERMISSION_CODES
    elif supplier_payments_only:
        scoped_filter = SUPPLIER_PAYMENTS_3D3B_PERMISSION_CODES
    elif aging_only:
        scoped_filter = AGING_3D3C_PERMISSION_CODES

    for slug, name, description, codes in default_role_specs:
        role = existing_roles.get(slug)
        if scoped_filter is not None:
            scoped_codes = tuple(code for code in codes if code in scoped_filter)
            if not scoped_codes:
                continue
            if role is not None and not role.is_system:
                raise ConflictError(f"Organization {tenant_id} has a custom role with slug {slug}.")
            if role is not None:
                codes = scoped_codes
        else:
            codes = tuple(
                code
                for code in codes
                if code not in CRM_2D_PERMISSION_CODES
                and code not in SALES_2E_PERMISSION_CODES
                and code not in INVENTORY_3A_PERMISSION_CODES
                and code not in PROCUREMENT_3B_PERMISSION_CODES
                and code not in FINANCE_3C_PERMISSION_CODES
                and code not in AR_3D1_PERMISSION_CODES
                and code not in INVENTORY_GL_3D2A_PERMISSION_CODES
                and code not in AP_3D2B_PERMISSION_CODES
                and code not in RECEIPTS_3D3A_PERMISSION_CODES
                and code not in SUPPLIER_PAYMENTS_3D3B_PERMISSION_CODES
                and code not in AGING_3D3C_PERMISSION_CODES
            )
        if role is None:
            role = Role(
                tenant_id=tenant_id,
                name=name,
                slug=slug,
                description=description,
                is_system=True,
                created_by=actor_user_id,
                updated_by=actor_user_id,
            )
            session.add(role)
            await session.flush()
            roles_created += 1

        existing_perm_ids = set(
            (
                await session.execute(
                    select(RolePermission.permission_id).where(
                        RolePermission.tenant_id == tenant_id,
                        RolePermission.role_id == role.id,
                    )
                )
            )
            .scalars()
            .all()
        )
        for code in codes:
            perm = perm_map.get(code)
            if perm is not None and perm.id not in existing_perm_ids:
                session.add(
                    RolePermission(
                        tenant_id=tenant_id,
                        role_id=role.id,
                        permission_id=perm.id,
                    )
                )
                existing_perm_ids.add(perm.id)
                grants_added += 1

    await session.flush()
    return {"roles_created": roles_created, "grants_added": grants_added}


async def backfill_organization_rbac_2a(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID | None = None,
) -> dict[str, int]:
    """Idempotently grant 2A CRM permissions to existing org admin and CRM roles."""
    return await _sync_default_crm_roles(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
    )


async def backfill_organization_rbac_2b(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID | None = None,
) -> dict[str, int]:
    """Idempotently grant 2B CRM permissions to existing org admin and CRM roles."""
    return await _sync_default_crm_roles(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
    )


async def backfill_organization_rbac_2c(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID | None = None,
) -> dict[str, int]:
    """Idempotently grant 2C CRM permissions to existing org admin and CRM roles."""
    return await _sync_default_crm_roles(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
    )


async def backfill_organization_rbac_2d(
    session: AsyncSession, *, tenant_id: UUID
) -> dict[str, int]:
    """Grant 2D defaults on canonical system roles and provision missing roles."""
    return await _sync_default_crm_roles(session, tenant_id=tenant_id, reports_only=True)


async def backfill_organization_rbac_2e(
    session: AsyncSession, *, tenant_id: UUID
) -> dict[str, int]:
    """Grant 2E Sales defaults on canonical system roles and provision missing roles."""
    return await _sync_default_crm_roles(session, tenant_id=tenant_id, sales_only=True)


async def backfill_organization_rbac_3a(
    session: AsyncSession, *, tenant_id: UUID
) -> dict[str, int]:
    """Grant 3A Inventory defaults on canonical system roles and provision missing roles."""
    return await _sync_default_crm_roles(session, tenant_id=tenant_id, inventory_only=True)


async def backfill_organization_rbac_3b(
    session: AsyncSession, *, tenant_id: UUID
) -> dict[str, int]:
    """Grant 3B Procurement defaults on canonical system roles and provision missing roles."""
    return await _sync_default_crm_roles(session, tenant_id=tenant_id, procurement_only=True)


async def backfill_organization_rbac_3c(
    session: AsyncSession, *, tenant_id: UUID
) -> dict[str, int]:
    """Grant 3C Finance defaults on canonical system roles (Org Admin only)."""
    return await _sync_default_crm_roles(session, tenant_id=tenant_id, finance_only=True)


async def backfill_organization_rbac_3d1(
    session: AsyncSession, *, tenant_id: UUID
) -> dict[str, int]:
    """Grant 3D-1 AR/GST defaults on canonical system roles (Org Admin only)."""
    return await _sync_default_crm_roles(session, tenant_id=tenant_id, ar_only=True)


async def backfill_organization_rbac_3d2a(
    session: AsyncSession, *, tenant_id: UUID
) -> dict[str, int]:
    """Grant 3D-2a Inventory-to-GL defaults on canonical system roles (Org Admin only)."""
    return await _sync_default_crm_roles(session, tenant_id=tenant_id, inventory_gl_only=True)


async def backfill_organization_rbac_3d2b(
    session: AsyncSession, *, tenant_id: UUID
) -> dict[str, int]:
    """Grant 3D-2b AP defaults on canonical system roles (Org Admin only)."""
    return await _sync_default_crm_roles(session, tenant_id=tenant_id, ap_only=True)


async def backfill_organization_rbac_3d3a(
    session: AsyncSession, *, tenant_id: UUID
) -> dict[str, int]:
    """Grant 3D-3a Receipts defaults on canonical system roles (Org Admin only)."""
    return await _sync_default_crm_roles(session, tenant_id=tenant_id, receipts_only=True)


async def backfill_organization_rbac_3d3b(
    session: AsyncSession, *, tenant_id: UUID
) -> dict[str, int]:
    """Grant 3D-3b Supplier Payments defaults on canonical system roles (Org Admin only)."""
    return await _sync_default_crm_roles(
        session, tenant_id=tenant_id, supplier_payments_only=True
    )


async def backfill_organization_rbac_3d3c(
    session: AsyncSession, *, tenant_id: UUID
) -> dict[str, int]:
    """Grant 3D-3c AR/AP Aging defaults on canonical system roles (Org Admin only)."""
    return await _sync_default_crm_roles(session, tenant_id=tenant_id, aging_only=True)


async def get_membership_effective_permissions(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    membership_id: UUID,
) -> tuple[list[Role], list[str]]:
    """Resolve assigned roles and effective `<module>:<resource>:<action>` codes for membership."""
    roles_stmt = (
        select(Role)
        .join(MembershipRoleAssignment, MembershipRoleAssignment.role_id == Role.id)
        .where(
            MembershipRoleAssignment.tenant_id == tenant_id,
            MembershipRoleAssignment.membership_id == membership_id,
            Role.tenant_id == tenant_id,
        )
        .order_by(Role.name)
    )
    roles = list((await session.execute(roles_stmt)).scalars().all())
    if not roles:
        return [], []

    role_ids = [r.id for r in roles]
    perms_stmt = (
        select(Permission.code)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .where(
            RolePermission.tenant_id == tenant_id,
            RolePermission.role_id.in_(role_ids),
        )
        .distinct()
        .order_by(Permission.code)
    )
    codes = list((await session.execute(perms_stmt)).scalars().all())
    return roles, codes


async def _load_role_permission_codes(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    role_ids: list[UUID],
) -> dict[UUID, list[str]]:
    if not role_ids:
        return {}
    stmt = (
        select(RolePermission.role_id, Permission.code)
        .join(Permission, RolePermission.permission_id == Permission.id)
        .where(
            RolePermission.tenant_id == tenant_id,
            RolePermission.role_id.in_(role_ids),
        )
        .order_by(Permission.code)
    )
    grouped: dict[UUID, list[str]] = {rid: [] for rid in role_ids}
    for rid, code in (await session.execute(stmt)).all():
        grouped.setdefault(rid, []).append(code)
    return grouped


def _to_role_read(role: Role, perms: list[str]) -> RoleRead:
    return RoleRead(
        id=role.id,
        tenant_id=role.tenant_id,
        name=role.name,
        slug=role.slug,
        description=role.description,
        is_system=role.is_system,
        permissions=perms,
        created_at=role.created_at,
        updated_at=role.updated_at,
    )


async def list_tenant_roles(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[RoleRead], int]:
    """List roles in the active organization with their permission codes."""
    total = int(
        (
            await session.execute(
                select(func.count()).select_from(Role).where(Role.tenant_id == tenant_id)
            )
        ).scalar_one()
    )
    stmt = (
        select(Role)
        .where(Role.tenant_id == tenant_id)
        .order_by(Role.is_system.desc(), Role.name)
        .limit(limit)
        .offset(offset)
    )
    roles = list((await session.execute(stmt)).scalars().all())
    perm_map = await _load_role_permission_codes(
        session,
        tenant_id=tenant_id,
        role_ids=[r.id for r in roles],
    )
    return [_to_role_read(r, perm_map.get(r.id, [])) for r in roles], total


async def ensure_other_active_admin_exists(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    exclude_membership_id: UUID,
) -> None:
    """Lock the tenant row and verify at least one other active Organization Admin remains."""
    await session.execute(
        select(Organization.id).where(Organization.id == tenant_id).with_for_update()
    )
    admin_role_id = (
        await session.execute(
            select(Role.id).where(Role.tenant_id == tenant_id, Role.slug == "organization_admin")
        )
    ).scalar_one_or_none()
    if admin_role_id is None:
        return

    other_admin_count = int(
        (
            await session.execute(
                select(func.count())
                .select_from(MembershipRoleAssignment)
                .join(
                    OrganizationMembership,
                    OrganizationMembership.id == MembershipRoleAssignment.membership_id,
                )
                .where(
                    MembershipRoleAssignment.tenant_id == tenant_id,
                    MembershipRoleAssignment.role_id == admin_role_id,
                    MembershipRoleAssignment.membership_id != exclude_membership_id,
                    OrganizationMembership.tenant_id == tenant_id,
                    OrganizationMembership.status == MembershipStatus.ACTIVE.value,
                )
            )
        ).scalar_one()
    )
    if other_admin_count < 1:
        raise BadRequestError("Cannot remove or suspend the last active Organization Admin.")


async def create_tenant_role(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    actor_permissions: frozenset[str],
    payload: RoleCreate,
) -> RoleRead:
    """Create a custom role scoped to the active tenant."""
    existing = (
        await session.execute(
            select(Role).where(Role.tenant_id == tenant_id, Role.slug == payload.slug)
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(f"Role slug '{payload.slug}' already exists in this organization.")

    perm_map = await ensure_permissions_seeded(session)
    unique_codes = sorted(set(payload.permission_codes))
    unknown = [c for c in unique_codes if c not in perm_map]
    if unknown:
        raise BadRequestError("Unknown permission code(s).", details={"unknown": unknown})

    escalated = [c for c in unique_codes if c not in actor_permissions]
    if escalated:
        raise ForbiddenError(
            "Cannot grant permissions you do not possess.",
            details={"missing_permissions": escalated},
        )

    role = Role(
        tenant_id=tenant_id,
        name=payload.name.strip(),
        slug=payload.slug,
        description=payload.description,
        is_system=False,
        created_by=actor_user_id,
        updated_by=actor_user_id,
    )
    session.add(role)
    await session.flush()

    for code in unique_codes:
        session.add(
            RolePermission(
                tenant_id=tenant_id,
                role_id=role.id,
                permission_id=perm_map[code].id,
            )
        )
    await session.flush()
    return _to_role_read(role, unique_codes)


async def update_tenant_role(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    role_id: UUID,
    actor_user_id: UUID,
    actor_permissions: frozenset[str],
    payload: RoleUpdate,
) -> RoleRead:
    """Update a non-system tenant role's metadata and/or explicit permission set."""
    role = (
        await session.execute(
            select(Role).where(Role.tenant_id == tenant_id, Role.id == role_id).with_for_update()
        )
    ).scalar_one_or_none()
    if role is None:
        raise NotFoundError("Role not found.")
    if role.is_system:
        raise ForbiddenError("System roles cannot be modified.")

    current_perm_map = await _load_role_permission_codes(
        session,
        tenant_id=tenant_id,
        role_ids=[role.id],
    )
    current_codes = set(current_perm_map.get(role.id, []))
    unheld_existing = sorted(current_codes - actor_permissions)
    if unheld_existing:
        raise ForbiddenError(
            "Cannot modify a role holding permissions you do not possess.",
            details={"missing_permissions": unheld_existing},
        )

    if payload.name is not None:
        role.name = payload.name.strip()
    if payload.description is not None:
        role.description = payload.description
    role.updated_by = actor_user_id

    if payload.permission_codes is not None:
        perm_map = await ensure_permissions_seeded(session)
        unique_codes = sorted(set(payload.permission_codes))
        unknown = [c for c in unique_codes if c not in perm_map]
        if unknown:
            raise BadRequestError("Unknown permission code(s).", details={"unknown": unknown})
        escalated = [c for c in unique_codes if c not in actor_permissions]
        if escalated:
            raise ForbiddenError(
                "Cannot grant permissions you do not possess.",
                details={"missing_permissions": escalated},
            )
        await session.execute(
            delete(RolePermission).where(
                RolePermission.tenant_id == tenant_id,
                RolePermission.role_id == role.id,
            )
        )
        for code in unique_codes:
            session.add(
                RolePermission(
                    tenant_id=tenant_id,
                    role_id=role.id,
                    permission_id=perm_map[code].id,
                )
            )

    await session.flush()
    role_perms = await _load_role_permission_codes(
        session,
        tenant_id=tenant_id,
        role_ids=[role.id],
    )
    return _to_role_read(role, role_perms.get(role.id, []))


async def assign_roles_to_membership(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    membership_id: UUID,
    role_ids: list[UUID],
    actor_user_id: UUID,
    actor_permissions: frozenset[str] | None = None,
) -> tuple[list[Role], list[str]]:
    """Replace assigned roles for a membership with escalation and last-admin checks."""
    unique_role_ids = list(dict.fromkeys(role_ids))
    found_roles: list[Role] = []
    if unique_role_ids:
        found_roles = list(
            (
                await session.execute(
                    select(Role).where(Role.tenant_id == tenant_id, Role.id.in_(unique_role_ids))
                )
            )
            .scalars()
            .all()
        )
        if len(found_roles) != len(unique_role_ids):
            raise BadRequestError("One or more roles do not belong to the active organization.")

    existing_roles, existing_codes = await get_membership_effective_permissions(
        session,
        tenant_id=tenant_id,
        membership_id=membership_id,
    )

    if actor_permissions is not None:
        unheld_target = sorted(set(existing_codes) - actor_permissions)
        if unheld_target:
            raise ForbiddenError(
                "Cannot alter roles of a member whose permissions exceed your own.",
                details={"missing_permissions": unheld_target},
            )
        target_perm_map = await _load_role_permission_codes(
            session,
            tenant_id=tenant_id,
            role_ids=unique_role_ids,
        )
        requested_codes = {code for codes in target_perm_map.values() for code in codes}
        escalated = sorted(requested_codes - actor_permissions)
        if escalated:
            raise ForbiddenError(
                "Cannot assign roles containing permissions you do not possess.",
                details={"missing_permissions": escalated},
            )

    had_admin_role = any(r.slug == "organization_admin" for r in existing_roles)
    keeps_admin_role = any(r.slug == "organization_admin" for r in found_roles)
    if had_admin_role and not keeps_admin_role:
        await ensure_other_active_admin_exists(
            session,
            tenant_id=tenant_id,
            exclude_membership_id=membership_id,
        )

    await session.execute(
        delete(MembershipRoleAssignment).where(
            MembershipRoleAssignment.tenant_id == tenant_id,
            MembershipRoleAssignment.membership_id == membership_id,
        )
    )
    for rid in unique_role_ids:
        session.add(
            MembershipRoleAssignment(
                tenant_id=tenant_id,
                membership_id=membership_id,
                role_id=rid,
                assigned_by=actor_user_id,
            )
        )
    await session.flush()
    return await get_membership_effective_permissions(
        session,
        tenant_id=tenant_id,
        membership_id=membership_id,
    )
