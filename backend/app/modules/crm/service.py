"""Service layer for Sub-Phase 2A CRM: lead sources, leads, accounts, contacts, and tags."""

import re
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, cast
from uuid import UUID

from fastapi import Request
from sqlalchemy import Select, delete, func, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.authentication.rate_limit import _enforce_redis_window_limit
from app.modules.crm.common import (
    EXPORT_MAX_ROWS,
    apply_patch_fields,
    default_org_currency,
    render_csv_rows,
    validate_active_membership,
    validate_branch,
)
from app.modules.crm.common import escape_csv_cell as escape_csv_cell
from app.modules.crm.models import (
    AccountStatus,
    CrmAccount,
    CrmAccountTag,
    CrmContact,
    CrmContactTag,
    CrmDeal,
    CrmDealTag,
    CrmEntityType,
    CrmLead,
    CrmLeadSource,
    CrmLeadTag,
    CrmTag,
    CrmTask,
    LeadStatus,
    TaskStatus,
)
from app.modules.crm.schemas import (
    AccountCreate,
    AccountRead,
    AccountUpdate,
    BulkOwnershipReassignRequest,
    BulkOwnershipReassignResponse,
    ContactCreate,
    ContactRead,
    ContactUpdate,
    CrmOwnerRead,
    DealRead,
    DuplicateWarningRead,
    LeadConvertRequest,
    LeadConvertResponse,
    LeadCreate,
    LeadRead,
    LeadSourceCreate,
    LeadSourceUpdate,
    LeadUpdate,
    TagAttachRequest,
    TagCreate,
)
from app.modules.crm.task_service import auto_cancel_open_tasks_for_parent
from app.modules.crm.visibility import (
    _PARENT_SPEC,
    apply_crm_visibility_filter,
    extract_parent_ref,
    parent_read_all_permission,
    resolve_visible_parent,
    task_visible_expr,
)
from app.modules.rbac.service import get_membership_effective_permissions
from app.modules.users.models import (
    MembershipStatus,
    OrganizationMembership,
    User,
    UserProfile,
    UserStatus,
)

DEFAULT_LEAD_SOURCES: tuple[tuple[str, str], ...] = (
    ("Website", "website"),
    ("Referral", "referral"),
    ("Outbound", "outbound"),
    ("Event", "event"),
)

ALLOWED_LEAD_TRANSITIONS: dict[LeadStatus, frozenset[LeadStatus]] = {
    LeadStatus.NEW: frozenset(
        {LeadStatus.CONTACTED, LeadStatus.QUALIFIED, LeadStatus.UNQUALIFIED, LeadStatus.CONVERTED}
    ),
    LeadStatus.CONTACTED: frozenset(
        {LeadStatus.QUALIFIED, LeadStatus.UNQUALIFIED, LeadStatus.CONVERTED}
    ),
    LeadStatus.QUALIFIED: frozenset({LeadStatus.UNQUALIFIED, LeadStatus.CONVERTED}),
    LeadStatus.UNQUALIFIED: frozenset({LeadStatus.CONTACTED, LeadStatus.QUALIFIED}),
    LeadStatus.CONVERTED: frozenset(),
}


def _normalize_email(email: str | None) -> str | None:
    if email is None:
        return None
    cleaned = email.strip().lower()
    return cleaned or None


def _normalize_phone(phone: str | None) -> str | None:
    if phone is None:
        return None
    digits = re.sub(r"\D+", "", phone)
    return digits or None


_apply_patch_fields = apply_patch_fields
_default_org_currency = default_org_currency
_validate_active_membership = validate_active_membership
_validate_branch = validate_branch
_EXPORT_MAX_ROWS = EXPORT_MAX_ROWS


async def seed_default_lead_sources(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID | None = None,
) -> int:
    """Idempotently seed Website, Referral, Outbound, and Event lead sources for a tenant."""
    existing_codes = set(
        (
            await session.execute(
                select(CrmLeadSource.code).where(
                    CrmLeadSource.tenant_id == tenant_id,
                    CrmLeadSource.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    created = 0
    for name, code in DEFAULT_LEAD_SOURCES:
        if code not in existing_codes:
            session.add(
                CrmLeadSource(
                    tenant_id=tenant_id,
                    name=name,
                    code=code,
                    is_active=True,
                    created_by=actor_user_id,
                    updated_by=actor_user_id,
                )
            )
            created += 1
    if created:
        await session.flush()
    return created


# --- Lead Sources ---


async def list_lead_sources(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    include_inactive: bool = False,
) -> list[CrmLeadSource]:
    stmt = select(CrmLeadSource).where(
        CrmLeadSource.tenant_id == tenant_id,
        CrmLeadSource.deleted_at.is_(None),
    )
    if not include_inactive:
        stmt = stmt.where(CrmLeadSource.is_active.is_(True))
    stmt = stmt.order_by(CrmLeadSource.name.asc())
    return list((await session.execute(stmt)).scalars().all())


async def create_lead_source(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: LeadSourceCreate,
    request: Request | None = None,
) -> CrmLeadSource:
    source = CrmLeadSource(
        tenant_id=principal.active_organization_id,
        name=payload.name.strip(),
        code=payload.code.strip().lower(),
        is_active=payload.is_active,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(source)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(f"Lead source code '{payload.code}' already exists.") from exc

    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        action="crm.lead_source.created",
        resource_type="crm_lead_source",
        resource_id=source.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"code": source.code},
    )
    return source


async def update_lead_source(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    source_id: UUID,
    payload: LeadSourceUpdate,
    request: Request | None = None,
) -> CrmLeadSource:
    source = (
        await session.execute(
            select(CrmLeadSource).where(
                CrmLeadSource.tenant_id == principal.active_organization_id,
                CrmLeadSource.id == source_id,
                CrmLeadSource.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if source is None:
        raise NotFoundError("Lead source not found.")
    if payload.name is not None:
        source.name = payload.name.strip()
    if payload.is_active is not None:
        source.is_active = payload.is_active
    source.updated_by = principal.user_id
    await session.flush()
    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        action="crm.lead_source.updated",
        resource_type="crm_lead_source",
        resource_id=source.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
    )
    return source


async def delete_lead_source(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    source_id: UUID,
    request: Request | None = None,
) -> None:
    source = (
        await session.execute(
            select(CrmLeadSource).where(
                CrmLeadSource.tenant_id == principal.active_organization_id,
                CrmLeadSource.id == source_id,
                CrmLeadSource.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if source is None:
        raise NotFoundError("Lead source not found.")
    source.deleted_at = datetime.now(UTC)
    source.updated_by = principal.user_id
    await session.flush()
    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        action="crm.lead_source.deleted",
        resource_type="crm_lead_source",
        resource_id=source.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
    )


# --- Accounts ---


async def list_accounts(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    q: str | None = None,
    status: str | None = None,
    tag_id: UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[CrmAccount], int]:
    base = select(CrmAccount).where(
        CrmAccount.tenant_id == principal.active_organization_id,
        CrmAccount.deleted_at.is_(None),
    )
    base = apply_crm_visibility_filter(
        base, CrmAccount, principal, read_all_permission="crm:accounts:read_all"
    )
    if status:
        base = base.where(CrmAccount.status == status)
    if q:
        pattern = f"%{q.strip()}%"
        base = base.where(or_(CrmAccount.name.ilike(pattern), CrmAccount.industry.ilike(pattern)))
    if tag_id is not None:
        base = base.join(
            CrmAccountTag,
            (CrmAccountTag.tenant_id == CrmAccount.tenant_id)
            & (CrmAccountTag.account_id == CrmAccount.id)
            & (CrmAccountTag.tag_id == tag_id),
        )

    total = int(
        (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    )
    items = list(
        (
            await session.execute(
                base.order_by(CrmAccount.created_at.desc()).limit(limit).offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return items, total


async def get_account(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    account_id: UUID,
) -> CrmAccount:
    stmt = select(CrmAccount).where(
        CrmAccount.tenant_id == principal.active_organization_id,
        CrmAccount.id == account_id,
        CrmAccount.deleted_at.is_(None),
    )
    stmt = apply_crm_visibility_filter(
        stmt, CrmAccount, principal, read_all_permission="crm:accounts:read_all"
    )
    account = (await session.execute(stmt)).scalar_one_or_none()
    if account is None:
        raise NotFoundError("Account not found.")
    return account


async def create_account(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: AccountCreate,
    request: Request | None = None,
) -> CrmAccount:
    tenant_id = principal.active_organization_id
    owner_id = payload.owner_membership_id or principal.membership_id
    if owner_id != principal.membership_id:
        if "crm:accounts:assign" not in principal.permissions:
            raise ForbiddenError("Missing permission 'crm:accounts:assign'.")
        await _validate_active_membership(session, tenant_id=tenant_id, membership_id=owner_id)
    if payload.branch_id is not None:
        await _validate_branch(session, tenant_id=tenant_id, branch_id=payload.branch_id)

    from app.modules.ar.common import unprocessable_entity
    from app.modules.ar.gst import validate_gstin, validate_indian_state_code

    norm_country = payload.country_code.strip().upper() if payload.country_code else None
    norm_state = payload.state_code.strip() if payload.state_code else None
    norm_tax_id = payload.tax_id.strip().upper() if payload.tax_id else None
    reg_type = payload.tax_registration_type
    if reg_type in ("registered", "composition", "sez") and norm_country in (None, "IN"):
        if norm_state is not None:
            try:
                norm_state = validate_indian_state_code(norm_state, field_name="state_code")
            except ValueError as exc:
                raise unprocessable_entity(str(exc)) from exc
        if norm_tax_id is not None:
            try:
                norm_tax_id = validate_gstin(
                    norm_tax_id, expected_state_code=norm_state, field_name="tax_id"
                )
            except ValueError as exc:
                raise unprocessable_entity(str(exc)) from exc

    currency = payload.currency or await _default_org_currency(session, tenant_id)
    account = CrmAccount(
        tenant_id=tenant_id,
        owner_membership_id=owner_id,
        branch_id=payload.branch_id,
        name=payload.name.strip(),
        industry=payload.industry.strip() if payload.industry else None,
        website=payload.website.strip() if payload.website else None,
        phone=payload.phone.strip() if payload.phone else None,
        billing_address=payload.billing_address,
        annual_revenue=payload.annual_revenue,
        currency=currency,
        status=AccountStatus.ACTIVE.value,
        tax_id=norm_tax_id,
        tax_registration_type=reg_type,
        country_code=norm_country,
        state_code=norm_state,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(account)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(f"An active account named '{payload.name}' already exists.") from exc

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.account.created",
        resource_type="crm_account",
        resource_id=account.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"currency": currency},
    )
    return account


async def update_account(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    account_id: UUID,
    payload: AccountUpdate,
    request: Request | None = None,
) -> CrmAccount:
    account = await get_account(session, principal=principal, account_id=account_id)
    if payload.branch_id is not None:
        await _validate_branch(
            session, tenant_id=principal.active_organization_id, branch_id=payload.branch_id
        )

    changed = _apply_patch_fields(
        account,
        payload,
        (
            "name",
            "industry",
            "website",
            "phone",
            "billing_address",
            "annual_revenue",
            "currency",
            "branch_id",
            "tax_id",
            "tax_registration_type",
            "country_code",
            "state_code",
        ),
    )
    if (
        account.tax_registration_type in ("registered", "composition", "sez")
        and account.country_code in (None, "IN")
    ):
        from app.modules.ar.common import unprocessable_entity
        from app.modules.ar.gst import validate_gstin, validate_indian_state_code

        if account.state_code is not None:
            try:
                account.state_code = validate_indian_state_code(
                    account.state_code, field_name="state_code"
                )
            except ValueError as exc:
                raise unprocessable_entity(str(exc)) from exc
        if account.tax_id is not None:
            try:
                account.tax_id = validate_gstin(
                    account.tax_id,
                    expected_state_code=account.state_code,
                    field_name="tax_id",
                )
            except ValueError as exc:
                raise unprocessable_entity(str(exc)) from exc
    if "status" in payload.model_fields_set and payload.status is not None:
        account.status = payload.status.value
        changed.append("status")

    account.updated_by = principal.user_id
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError("An active account with this name already exists.") from exc

    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        action="crm.account.updated",
        resource_type="crm_account",
        resource_id=account.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"changed_fields": changed},
    )
    return account


async def delete_account(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    account_id: UUID,
    request: Request | None = None,
) -> None:
    account = await get_account(session, principal=principal, account_id=account_id)
    active_contacts = int(
        (
            await session.execute(
                select(func.count())
                .select_from(CrmContact)
                .where(
                    CrmContact.tenant_id == principal.active_organization_id,
                    CrmContact.account_id == account.id,
                    CrmContact.deleted_at.is_(None),
                )
            )
        ).scalar_one()
    )
    open_deals = int(
        (
            await session.execute(
                select(func.count())
                .select_from(CrmDeal)
                .where(
                    CrmDeal.tenant_id == principal.active_organization_id,
                    CrmDeal.account_id == account.id,
                    CrmDeal.deleted_at.is_(None),
                    CrmDeal.closed_at.is_(None),
                )
            )
        ).scalar_one()
    )
    blockers: list[str] = []
    if active_contacts > 0:
        blockers.append(f"{active_contacts} active contact(s)")
    if open_deals > 0:
        blockers.append(f"{open_deals} open deal(s)")
    if blockers:
        raise ConflictError(f"Cannot delete account while it has {' and '.join(blockers)}.")

    account.deleted_at = datetime.now(UTC)
    account.updated_by = principal.user_id
    await session.flush()
    await auto_cancel_open_tasks_for_parent(
        session,
        principal=principal,
        entity_type=CrmEntityType.ACCOUNT,
        entity_id=account.id,
        request=request,
    )
    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        action="crm.account.deleted",
        resource_type="crm_account",
        resource_id=account.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
    )


# --- Contacts ---


async def list_contacts(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    account_id: UUID | None = None,
    q: str | None = None,
    tag_id: UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[CrmContact], int]:
    base = select(CrmContact).where(
        CrmContact.tenant_id == principal.active_organization_id,
        CrmContact.deleted_at.is_(None),
    )
    base = apply_crm_visibility_filter(
        base, CrmContact, principal, read_all_permission="crm:contacts:read_all"
    )
    if account_id is not None:
        base = base.where(CrmContact.account_id == account_id)
    if q:
        pattern = f"%{q.strip()}%"
        base = base.where(
            or_(
                CrmContact.first_name.ilike(pattern),
                CrmContact.last_name.ilike(pattern),
                CrmContact.email.ilike(pattern),
            )
        )
    if tag_id is not None:
        base = base.join(
            CrmContactTag,
            (CrmContactTag.tenant_id == CrmContact.tenant_id)
            & (CrmContactTag.contact_id == CrmContact.id)
            & (CrmContactTag.tag_id == tag_id),
        )

    total = int(
        (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    )
    items = list(
        (
            await session.execute(
                base.order_by(CrmContact.created_at.desc()).limit(limit).offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return items, total


async def get_contact(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    contact_id: UUID,
) -> CrmContact:
    stmt = select(CrmContact).where(
        CrmContact.tenant_id == principal.active_organization_id,
        CrmContact.id == contact_id,
        CrmContact.deleted_at.is_(None),
    )
    stmt = apply_crm_visibility_filter(
        stmt, CrmContact, principal, read_all_permission="crm:contacts:read_all"
    )
    contact = (await session.execute(stmt)).scalar_one_or_none()
    if contact is None:
        raise NotFoundError("Contact not found.")
    return contact


async def create_contact(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: ContactCreate,
    request: Request | None = None,
) -> CrmContact:
    tenant_id = principal.active_organization_id
    if payload.account_id is not None:
        await get_account(session, principal=principal, account_id=payload.account_id)
    owner_id = payload.owner_membership_id or principal.membership_id
    if owner_id != principal.membership_id:
        await _validate_active_membership(session, tenant_id=tenant_id, membership_id=owner_id)

    contact = CrmContact(
        tenant_id=tenant_id,
        account_id=payload.account_id,
        owner_membership_id=owner_id,
        first_name=payload.first_name.strip(),
        last_name=payload.last_name.strip(),
        email=_normalize_email(str(payload.email) if payload.email else None),
        phone=payload.phone.strip() if payload.phone else None,
        job_title=payload.job_title.strip() if payload.job_title else None,
        is_primary=payload.is_primary,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(contact)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(
            "A contact with this email already exists in the organization."
        ) from exc

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.contact.created",
        resource_type="crm_contact",
        resource_id=contact.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"account_id": str(contact.account_id) if contact.account_id else None},
    )
    return contact


async def update_contact(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    contact_id: UUID,
    payload: ContactUpdate,
    request: Request | None = None,
) -> CrmContact:
    contact = await get_contact(session, principal=principal, contact_id=contact_id)
    if "account_id" in payload.model_fields_set:
        if payload.account_id is not None:
            await get_account(session, principal=principal, account_id=payload.account_id)
        if payload.account_id != contact.account_id:
            # Check tenant-wide non-deleted deals without disclosing hidden counts/details
            conflicting_deal = (
                await session.execute(
                    select(CrmDeal.id)
                    .where(
                        CrmDeal.tenant_id == principal.active_organization_id,
                        CrmDeal.primary_contact_id == contact.id,
                        CrmDeal.deleted_at.is_(None),
                        CrmDeal.account_id.is_not(None),
                        CrmDeal.account_id.is_distinct_from(payload.account_id),
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
            if conflicting_deal is not None:
                raise ConflictError(
                    "Cannot change contact company while linked deals reference this contact "
                    "under another company."
                )
    changed = _apply_patch_fields(
        contact,
        payload,
        ("first_name", "last_name", "phone", "job_title", "account_id", "is_primary"),
    )
    if "email" in payload.model_fields_set:
        contact.email = _normalize_email(str(payload.email)) if payload.email is not None else None
        changed.append("email")
    contact.updated_by = principal.user_id
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(
            "A contact with this email already exists in the organization."
        ) from exc

    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        action="crm.contact.updated",
        resource_type="crm_contact",
        resource_id=contact.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"changed_fields": changed},
    )
    return contact


async def delete_contact(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    contact_id: UUID,
    request: Request | None = None,
) -> None:
    contact = await get_contact(session, principal=principal, contact_id=contact_id)
    contact.deleted_at = datetime.now(UTC)
    contact.updated_by = principal.user_id
    await session.flush()
    await auto_cancel_open_tasks_for_parent(
        session,
        principal=principal,
        entity_type=CrmEntityType.CONTACT,
        entity_id=contact.id,
        request=request,
    )
    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        action="crm.contact.deleted",
        resource_type="crm_contact",
        resource_id=contact.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
    )


# --- Leads, Visibility, Duplicates, Claim, Export ---


def _lead_filtered_query(
    *,
    principal: TenantPrincipalContext,
    status: str | None = None,
    source_id: UUID | None = None,
    owner_membership_id: UUID | None = None,
    unassigned: bool | None = None,
    tag_id: UUID | None = None,
    q: str | None = None,
) -> Select[Any]:
    if unassigned is True and owner_membership_id is not None:
        raise BadRequestError(
            "Cannot combine 'unassigned=true' with 'owner_membership_id'."
        )

    base = select(CrmLead).where(
        CrmLead.tenant_id == principal.active_organization_id,
        CrmLead.deleted_at.is_(None),
    )
    base = apply_crm_visibility_filter(
        base,
        CrmLead,
        principal,
        read_all_permission="crm:leads:read_all",
        allow_unassigned=True,
    )
    if status:
        base = base.where(CrmLead.status == status)
    if source_id is not None:
        base = base.where(CrmLead.source_id == source_id)
    if owner_membership_id is not None:
        base = base.where(CrmLead.owner_membership_id == owner_membership_id)
    elif unassigned is True:
        base = base.where(CrmLead.owner_membership_id.is_(None))
    elif unassigned is False:
        base = base.where(CrmLead.owner_membership_id.is_not(None))
    if q:
        pattern = f"%{q.strip()}%"
        base = base.where(
            or_(
                CrmLead.first_name.ilike(pattern),
                CrmLead.last_name.ilike(pattern),
                CrmLead.email.ilike(pattern),
                CrmLead.company_name.ilike(pattern),
            )
        )
    if tag_id is not None:
        base = base.join(
            CrmLeadTag,
            (CrmLeadTag.tenant_id == CrmLead.tenant_id)
            & (CrmLeadTag.lead_id == CrmLead.id)
            & (CrmLeadTag.tag_id == tag_id),
        )
    return base


async def list_leads(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    status: str | None = None,
    source_id: UUID | None = None,
    owner_membership_id: UUID | None = None,
    unassigned: bool | None = None,
    tag_id: UUID | None = None,
    q: str | None = None,
    sort_by: str = "created_at",
    sort_dir: str = "desc",
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[CrmLead], int]:
    base = _lead_filtered_query(
        principal=principal,
        status=status,
        source_id=source_id,
        owner_membership_id=owner_membership_id,
        unassigned=unassigned,
        tag_id=tag_id,
        q=q,
    )
    total = int(
        (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    )

    sort_column = {
        "created_at": CrmLead.created_at,
        "updated_at": CrmLead.updated_at,
        "estimated_value": CrmLead.estimated_value,
    }.get(sort_by, CrmLead.created_at)
    order_expr = sort_column.asc() if sort_dir == "asc" else sort_column.desc()

    items = list(
        (await session.execute(base.order_by(order_expr).limit(limit).offset(offset)))
        .scalars()
        .all()
    )
    return items, total


async def get_lead(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    lead_id: UUID,
) -> CrmLead:
    stmt = select(CrmLead).where(
        CrmLead.tenant_id == principal.active_organization_id,
        CrmLead.id == lead_id,
        CrmLead.deleted_at.is_(None),
    )
    stmt = apply_crm_visibility_filter(
        stmt,
        CrmLead,
        principal,
        read_all_permission="crm:leads:read_all",
        allow_unassigned=True,
    )
    lead = (await session.execute(stmt)).scalar_one_or_none()
    if lead is None:
        raise NotFoundError("Lead not found.")
    return lead


async def find_lead_duplicates(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    email: str | None = None,
    phone: str | None = None,
    company_name: str | None = None,
    exclude_lead_id: UUID | None = None,
) -> list[DuplicateWarningRead]:
    """Find potential duplicates strictly within the caller's visible record scope."""
    tenant_id = principal.active_organization_id
    warnings: list[DuplicateWarningRead] = []
    norm_email = _normalize_email(email)
    norm_phone = _normalize_phone(phone)
    norm_company = company_name.strip().lower() if company_name and company_name.strip() else None

    lead_stmt = select(CrmLead).where(
        CrmLead.tenant_id == tenant_id,
        CrmLead.deleted_at.is_(None),
    )
    lead_stmt = apply_crm_visibility_filter(
        lead_stmt,
        CrmLead,
        principal,
        read_all_permission="crm:leads:read_all",
        allow_unassigned=True,
    )
    if exclude_lead_id is not None:
        lead_stmt = lead_stmt.where(CrmLead.id != exclude_lead_id)

    visible_leads = list((await session.execute(lead_stmt)).scalars().all())
    for row in visible_leads:
        full_name = f"{row.first_name} {row.last_name}".strip()
        if norm_email and row.email and row.email.lower() == norm_email:
            warnings.append(
                DuplicateWarningRead(
                    entity_type="lead",
                    entity_id=row.id,
                    match_field="email",
                    display_name=full_name,
                )
            )
        elif norm_phone and row.phone and _normalize_phone(row.phone) == norm_phone:
            warnings.append(
                DuplicateWarningRead(
                    entity_type="lead",
                    entity_id=row.id,
                    match_field="phone",
                    display_name=full_name,
                )
            )
        elif norm_company and row.company_name and row.company_name.strip().lower() == norm_company:
            warnings.append(
                DuplicateWarningRead(
                    entity_type="lead",
                    entity_id=row.id,
                    match_field="company_name",
                    display_name=full_name,
                )
            )

    if norm_company:
        acct_stmt = select(CrmAccount).where(
            CrmAccount.tenant_id == tenant_id,
            CrmAccount.deleted_at.is_(None),
            func.lower(CrmAccount.name) == norm_company,
        )
        acct_stmt = apply_crm_visibility_filter(
            acct_stmt, CrmAccount, principal, read_all_permission="crm:accounts:read_all"
        )
        for acct in (await session.execute(acct_stmt)).scalars().all():
            warnings.append(
                DuplicateWarningRead(
                    entity_type="account",
                    entity_id=acct.id,
                    match_field="company_name",
                    display_name=acct.name,
                )
            )

    return warnings


async def create_lead(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: LeadCreate,
    request: Request | None = None,
) -> LeadRead:
    tenant_id = principal.active_organization_id
    if payload.source_id is not None:
        src = (
            await session.execute(
                select(CrmLeadSource.id).where(
                    CrmLeadSource.tenant_id == tenant_id,
                    CrmLeadSource.id == payload.source_id,
                    CrmLeadSource.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if src is None:
            raise BadRequestError("Lead source not found in this organization.")

    if payload.branch_id is not None:
        await _validate_branch(session, tenant_id=tenant_id, branch_id=payload.branch_id)

    owner_id = payload.owner_membership_id
    if owner_id is not None and owner_id != principal.membership_id:
        if "crm:leads:assign" not in principal.permissions:
            raise ForbiddenError("Missing permission 'crm:leads:assign'.")
        await _validate_active_membership(session, tenant_id=tenant_id, membership_id=owner_id)
    elif owner_id is None and "crm:leads:assign" not in principal.permissions:
        owner_id = principal.membership_id

    norm_email = _normalize_email(str(payload.email) if payload.email else None)
    duplicates = await find_lead_duplicates(
        session,
        principal=principal,
        email=norm_email,
        phone=payload.phone,
        company_name=payload.company_name,
    )
    email_dups = [d for d in duplicates if d.match_field == "email"]
    if email_dups and not payload.allow_duplicate:
        raise ConflictError(
            "A visible lead with this email already exists. Pass allow_duplicate=true to override."
        )

    currency = payload.currency or await _default_org_currency(session, tenant_id)
    lead = CrmLead(
        tenant_id=tenant_id,
        source_id=payload.source_id,
        owner_membership_id=owner_id,
        branch_id=payload.branch_id,
        first_name=payload.first_name.strip(),
        last_name=payload.last_name.strip(),
        email=norm_email,
        phone=payload.phone.strip() if payload.phone else None,
        company_name=payload.company_name.strip() if payload.company_name else None,
        job_title=payload.job_title.strip() if payload.job_title else None,
        status=LeadStatus.NEW.value,
        estimated_value=payload.estimated_value,
        currency=currency,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(lead)
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.lead.created",
        resource_type="crm_lead",
        resource_id=lead.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "status": lead.status,
            "source_id": str(lead.source_id) if lead.source_id else None,
            "allow_duplicate": payload.allow_duplicate,
        },
    )

    non_blocking = [d for d in duplicates if d.match_field in {"phone", "company_name"}]
    result = LeadRead.model_validate(lead)
    result.duplicate_warnings = non_blocking
    return result


async def update_lead(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    lead_id: UUID,
    payload: LeadUpdate,
    request: Request | None = None,
) -> CrmLead:
    lead = await get_lead(session, principal=principal, lead_id=lead_id)
    if lead.status == LeadStatus.CONVERTED.value:
        raise ConflictError("Converted leads are immutable and cannot be edited.")

    if "source_id" in payload.model_fields_set and payload.source_id is not None:
        src = (
            await session.execute(
                select(CrmLeadSource.id).where(
                    CrmLeadSource.tenant_id == principal.active_organization_id,
                    CrmLeadSource.id == payload.source_id,
                    CrmLeadSource.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if src is None:
            raise BadRequestError("Lead source not found in this organization.")

    if "branch_id" in payload.model_fields_set and payload.branch_id is not None:
        await _validate_branch(
            session, tenant_id=principal.active_organization_id, branch_id=payload.branch_id
        )

    changed: list[str] = []
    if (
        "status" in payload.model_fields_set
        and payload.status is not None
        and payload.status.value != lead.status
    ):
        current_status = LeadStatus(lead.status)
        if payload.status not in ALLOWED_LEAD_TRANSITIONS[current_status]:
            raise BadRequestError(
                f"Cannot transition lead from '{lead.status}' to '{payload.status.value}'."
            )
        if payload.status == LeadStatus.CONVERTED:
            raise BadRequestError("Use POST /api/v1/crm/leads/{id}/convert to convert a lead.")
        lead.status = payload.status.value
        if payload.status != LeadStatus.UNQUALIFIED:
            lead.disqualification_reason = None
        changed.append("status")

    changed.extend(
        _apply_patch_fields(
            lead,
            payload,
            (
                "first_name",
                "last_name",
                "phone",
                "company_name",
                "job_title",
                "source_id",
                "branch_id",
                "estimated_value",
                "currency",
                "disqualification_reason",
            ),
        )
    )
    if "email" in payload.model_fields_set:
        lead.email = _normalize_email(str(payload.email)) if payload.email is not None else None
        changed.append("email")

    lead.updated_by = principal.user_id
    await session.flush()
    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        action="crm.lead.updated",
        resource_type="crm_lead",
        resource_id=lead.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"changed_fields": changed},
    )
    return lead


async def delete_lead(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    lead_id: UUID,
    request: Request | None = None,
) -> None:
    lead = await get_lead(session, principal=principal, lead_id=lead_id)
    if lead.status == LeadStatus.CONVERTED.value:
        raise ConflictError("Converted leads cannot be deleted.")
    lead.deleted_at = datetime.now(UTC)
    lead.updated_by = principal.user_id
    await session.flush()
    await auto_cancel_open_tasks_for_parent(
        session,
        principal=principal,
        entity_type=CrmEntityType.LEAD,
        entity_id=lead.id,
        request=request,
    )
    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        action="crm.lead.deleted",
        resource_type="crm_lead",
        resource_id=lead.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
    )


async def claim_lead(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    lead_id: UUID,
    request: Request | None = None,
) -> CrmLead:
    """Atomically claim an unassigned lead using one conditional UPDATE."""
    tenant_id = principal.active_organization_id
    exists = (
        await session.execute(
            select(CrmLead.id).where(
                CrmLead.tenant_id == tenant_id,
                CrmLead.id == lead_id,
                CrmLead.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if exists is None:
        raise NotFoundError("Lead not found.")

    res = cast(
        CursorResult[Any],
        await session.execute(
            update(CrmLead)
            .where(
                CrmLead.tenant_id == tenant_id,
                CrmLead.id == lead_id,
                CrmLead.owner_membership_id.is_(None),
                CrmLead.deleted_at.is_(None),
                CrmLead.status != LeadStatus.CONVERTED.value,
            )
            .values(
                owner_membership_id=principal.membership_id,
                updated_by=principal.user_id,
            )
        ),
    )
    if res.rowcount != 1:
        raise ConflictError("Lead has already been claimed, assigned, or converted.")

    await session.flush()
    lead = await get_lead(session, principal=principal, lead_id=lead_id)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.lead.claimed",
        resource_type="crm_lead",
        resource_id=lead.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"owner_membership_id": str(principal.membership_id)},
    )
    return lead


async def export_leads_csv(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    status: str | None = None,
    source_id: UUID | None = None,
    owner_membership_id: UUID | None = None,
    unassigned: bool | None = None,
    tag_id: UUID | None = None,
    q: str | None = None,
    request: Request | None = None,
) -> str:
    """Export visible leads to CSV with formula-injection escaping, rate limit, and 5k row cap."""
    tenant_id = principal.active_organization_id
    await _enforce_redis_window_limit(
        key=f"ratelimit:crm_export:{tenant_id}:{principal.user_id}",
        max_attempts=10,
        window_sec=300,
        message="Too many CRM export requests. Please try again later.",
    )

    base = _lead_filtered_query(
        principal=principal,
        status=status,
        source_id=source_id,
        owner_membership_id=owner_membership_id,
        unassigned=unassigned,
        tag_id=tag_id,
        q=q,
    )
    stmt = base.order_by(CrmLead.created_at.desc()).limit(_EXPORT_MAX_ROWS + 1)
    rows = list((await session.scalars(stmt)).all())
    if len(rows) > _EXPORT_MAX_ROWS:
        raise BadRequestError(f"Export exceeds the {_EXPORT_MAX_ROWS}-row limit. Narrow filters.")

    buf_text = render_csv_rows(
        [
            "id",
            "first_name",
            "last_name",
            "email",
            "phone",
            "company_name",
            "status",
            "estimated_value",
            "currency",
            "created_at",
        ],
        [
            [
                row.id,
                row.first_name,
                row.last_name,
                row.email,
                row.phone,
                row.company_name,
                row.status,
                row.estimated_value,
                row.currency,
                row.created_at.isoformat(),
            ]
            for row in rows
        ],
    )

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.lead.exported",
        resource_type="crm_lead",
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"row_count": len(rows), "status_filter": status},
    )
    return buf_text


# --- Tags ---


async def list_tags(session: AsyncSession, *, tenant_id: UUID) -> list[CrmTag]:
    return list(
        (
            await session.execute(
                select(CrmTag)
                .where(CrmTag.tenant_id == tenant_id, CrmTag.deleted_at.is_(None))
                .order_by(CrmTag.name.asc())
            )
        )
        .scalars()
        .all()
    )


async def create_tag(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: TagCreate,
    request: Request | None = None,
) -> CrmTag:
    tag = CrmTag(
        tenant_id=principal.active_organization_id,
        name=payload.name.strip(),
        color=payload.color.strip().lower(),
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(tag)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(f"Tag '{payload.name}' already exists.") from exc

    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        action="crm.tag.created",
        resource_type="crm_tag",
        resource_id=tag.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"name": tag.name},
    )
    return tag


async def delete_tag(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    tag_id: UUID,
    request: Request | None = None,
) -> None:
    tag = (
        await session.execute(
            select(CrmTag).where(
                CrmTag.tenant_id == principal.active_organization_id,
                CrmTag.id == tag_id,
                CrmTag.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if tag is None:
        raise NotFoundError("Tag not found.")
    tag.deleted_at = datetime.now(UTC)
    tag.updated_by = principal.user_id
    await session.flush()
    await record_audit_event(
        session,
        tenant_id=principal.active_organization_id,
        action="crm.tag.deleted",
        resource_type="crm_tag",
        resource_id=tag.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
    )


def _require_tag_update_permission(principal: TenantPrincipalContext, entity_type: str) -> None:
    required = f"crm:{entity_type}s:update"
    if required not in principal.permissions:
        raise ForbiddenError(f"Missing required permission: {required}")


async def attach_tag_to_entity(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: TagAttachRequest,
    request: Request | None = None,
) -> None:
    _require_tag_update_permission(principal, payload.entity_type)
    tenant_id = principal.active_organization_id
    tag = (
        await session.execute(
            select(CrmTag).where(
                CrmTag.tenant_id == tenant_id,
                CrmTag.id == payload.tag_id,
                CrmTag.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if tag is None:
        raise NotFoundError("Tag not found.")

    from app.modules.crm.deals_service import get_deal

    join_row: CrmLeadTag | CrmAccountTag | CrmContactTag | CrmDealTag
    if payload.entity_type == "lead":
        await get_lead(session, principal=principal, lead_id=payload.entity_id)
        join_row = CrmLeadTag(
            tenant_id=tenant_id, lead_id=payload.entity_id, tag_id=tag.id
        )
    elif payload.entity_type == "account":
        await get_account(session, principal=principal, account_id=payload.entity_id)
        join_row = CrmAccountTag(tenant_id=tenant_id, account_id=payload.entity_id, tag_id=tag.id)
    elif payload.entity_type == "contact":
        await get_contact(session, principal=principal, contact_id=payload.entity_id)
        join_row = CrmContactTag(tenant_id=tenant_id, contact_id=payload.entity_id, tag_id=tag.id)
    else:
        await get_deal(session, principal=principal, deal_id=payload.entity_id)
        join_row = CrmDealTag(tenant_id=tenant_id, deal_id=payload.entity_id, tag_id=tag.id)

    session.add(join_row)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        return

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.tag.attached",
        resource_type=f"crm_{payload.entity_type}",
        resource_id=payload.entity_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"tag_id": str(tag.id)},
    )


async def detach_tag_from_entity(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    entity_type: str,
    entity_id: UUID,
    tag_id: UUID,
    request: Request | None = None,
) -> None:
    """Detach a tag from a visible lead/account/contact after verifying update permission."""
    _require_tag_update_permission(principal, entity_type)

    from app.modules.crm.deals_service import get_deal

    tenant_id = principal.active_organization_id
    if entity_type == "lead":
        await get_lead(session, principal=principal, lead_id=entity_id)
        del_stmt = delete(CrmLeadTag).where(
            CrmLeadTag.tenant_id == tenant_id,
            CrmLeadTag.lead_id == entity_id,
            CrmLeadTag.tag_id == tag_id,
        )
    elif entity_type == "account":
        await get_account(session, principal=principal, account_id=entity_id)
        del_stmt = delete(CrmAccountTag).where(
            CrmAccountTag.tenant_id == tenant_id,
            CrmAccountTag.account_id == entity_id,
            CrmAccountTag.tag_id == tag_id,
        )
    elif entity_type == "contact":
        await get_contact(session, principal=principal, contact_id=entity_id)
        del_stmt = delete(CrmContactTag).where(
            CrmContactTag.tenant_id == tenant_id,
            CrmContactTag.contact_id == entity_id,
            CrmContactTag.tag_id == tag_id,
        )
    else:
        await get_deal(session, principal=principal, deal_id=entity_id)
        del_stmt = delete(CrmDealTag).where(
            CrmDealTag.tenant_id == tenant_id,
            CrmDealTag.deal_id == entity_id,
            CrmDealTag.tag_id == tag_id,
        )

    result = cast(CursorResult[Any], await session.execute(del_stmt))
    if result.rowcount != 1:
        raise NotFoundError("Tag attachment not found.")

    await session.flush()
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.tag.detached",
        resource_type=f"crm_{entity_type}",
        resource_id=entity_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"tag_id": str(tag_id)},
    )


async def list_entity_tags(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    entity_type: str,
    entity_id: UUID,
) -> list[CrmTag]:
    from app.modules.crm.deals_service import get_deal

    tenant_id = principal.active_organization_id
    required_by_entity = {
        "lead": ("crm:leads:read", "crm:leads:read_all", "crm:tags:manage"),
        "account": ("crm:accounts:read", "crm:accounts:read_all", "crm:tags:manage"),
        "contact": ("crm:contacts:read", "crm:contacts:read_all", "crm:tags:manage"),
        "deal": ("crm:deals:read", "crm:deals:read_all", "crm:tags:manage"),
    }[entity_type]
    if not any(code in principal.permissions for code in required_by_entity):
        raise ForbiddenError(f"Missing required permission for {entity_type} tags.")

    if entity_type == "lead":
        await get_lead(session, principal=principal, lead_id=entity_id)
        stmt = (
            select(CrmTag)
            .join(CrmLeadTag, CrmLeadTag.tag_id == CrmTag.id)
            .where(
                CrmTag.tenant_id == tenant_id,
                CrmTag.deleted_at.is_(None),
                CrmLeadTag.lead_id == entity_id,
            )
        )
    elif entity_type == "account":
        await get_account(session, principal=principal, account_id=entity_id)
        stmt = (
            select(CrmTag)
            .join(CrmAccountTag, CrmAccountTag.tag_id == CrmTag.id)
            .where(
                CrmTag.tenant_id == tenant_id,
                CrmTag.deleted_at.is_(None),
                CrmAccountTag.account_id == entity_id,
            )
        )
    elif entity_type == "contact":
        await get_contact(session, principal=principal, contact_id=entity_id)
        stmt = (
            select(CrmTag)
            .join(CrmContactTag, CrmContactTag.tag_id == CrmTag.id)
            .where(
                CrmTag.tenant_id == tenant_id,
                CrmTag.deleted_at.is_(None),
                CrmContactTag.contact_id == entity_id,
            )
        )
    else:
        await get_deal(session, principal=principal, deal_id=entity_id)
        stmt = (
            select(CrmTag)
            .join(CrmDealTag, CrmDealTag.tag_id == CrmTag.id)
            .where(
                CrmTag.tenant_id == tenant_id,
                CrmTag.deleted_at.is_(None),
                CrmDealTag.deal_id == entity_id,
            )
        )
    return list((await session.execute(stmt.order_by(CrmTag.name.asc()))).scalars().all())


async def convert_lead(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    lead_id: UUID,
    payload: LeadConvertRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> LeadConvertResponse:
    """Atomically convert a lead into account, contact, and optional deal (Section D)."""
    if not idempotency_key or not idempotency_key.strip():
        raise BadRequestError("Idempotency-Key header is required for lead conversion.")
    if payload.create_deal and "crm:deals:create" not in principal.permissions:
        raise ForbiddenError("Creating a deal during conversion requires crm:deals:create.")

    tenant_id = principal.active_organization_id
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="crm.lead.convert",
        raw_key=idempotency_key,
        payload={"lead_id": str(lead_id), **payload.model_dump(mode="json")},
    )
    if replay is not None:
        return LeadConvertResponse.model_validate(replay.body)

    # Lock order 2: crm_leads (SELECT ... FOR UPDATE) with visibility enforcement
    lead_stmt = select(CrmLead).where(
        CrmLead.tenant_id == tenant_id,
        CrmLead.id == lead_id,
        CrmLead.deleted_at.is_(None),
    )
    lead_stmt = apply_crm_visibility_filter(
        lead_stmt,
        CrmLead,
        principal,
        read_all_permission="crm:leads:read_all",
        allow_unassigned=True,
    )
    lead = (await session.execute(lead_stmt.with_for_update())).scalar_one_or_none()
    if lead is None:
        raise NotFoundError("Lead not found.")
    if lead.status == LeadStatus.CONVERTED.value:
        raise ConflictError("Lead has already been converted.")
    if lead.status == LeadStatus.UNQUALIFIED.value:
        raise BadRequestError("Unqualified leads cannot be converted; reopen the lead first.")

    owner_id = lead.owner_membership_id or principal.membership_id

    # Lock order 3: crm_accounts
    created_account = False
    if payload.existing_account_id is not None:
        acct_stmt = select(CrmAccount).where(
            CrmAccount.tenant_id == tenant_id,
            CrmAccount.id == payload.existing_account_id,
            CrmAccount.deleted_at.is_(None),
        )
        acct_stmt = apply_crm_visibility_filter(
            acct_stmt, CrmAccount, principal, read_all_permission="crm:accounts:read_all"
        )
        account = (await session.execute(acct_stmt.with_for_update())).scalar_one_or_none()
        if account is None:
            raise NotFoundError("Target account not found.")
    else:
        acct_name = (
            payload.account_name.strip()
            if payload.account_name
            else (
                lead.company_name.strip()
                if lead.company_name
                else f"{lead.first_name} {lead.last_name}".strip()
            )
        )
        account = CrmAccount(
            tenant_id=tenant_id,
            owner_membership_id=owner_id,
            branch_id=lead.branch_id,
            name=acct_name,
            phone=lead.phone,
            currency=lead.currency,
            status=AccountStatus.ACTIVE.value,
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(account)
        try:
            await session.flush()
        except IntegrityError as exc:
            raise ConflictError(f"An active account named '{acct_name}' already exists.") from exc
        created_account = True

    # Lock order 4: crm_contacts
    created_contact = False
    if payload.existing_contact_id is not None:
        contact_stmt = select(CrmContact).where(
            CrmContact.tenant_id == tenant_id,
            CrmContact.id == payload.existing_contact_id,
            CrmContact.deleted_at.is_(None),
        )
        contact_stmt = apply_crm_visibility_filter(
            contact_stmt, CrmContact, principal, read_all_permission="crm:contacts:read_all"
        )
        contact = (await session.execute(contact_stmt.with_for_update())).scalar_one_or_none()
        if contact is None:
            raise NotFoundError("Target contact not found.")
    else:
        contact = CrmContact(
            tenant_id=tenant_id,
            account_id=account.id,
            owner_membership_id=owner_id,
            first_name=lead.first_name,
            last_name=lead.last_name,
            email=lead.email,
            phone=lead.phone,
            job_title=lead.job_title,
            is_primary=payload.contact_is_primary,
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(contact)
        try:
            await session.flush()
        except IntegrityError as exc:
            raise ConflictError(
                "A contact with this email already exists in the organization."
            ) from exc
        created_contact = True

    # Lock order 5 (2B): optional deal creation when create_deal=true
    created_deal = False
    deal_obj: CrmDeal | None = None
    if payload.create_deal:
        if contact.account_id is not None and contact.account_id != account.id:
            raise BadRequestError(
                "Target contact belongs to a different account than the converted account."
            )
        from app.modules.crm.deals_service import (
            next_stage_bottom_rank,
            resolve_open_pipeline_and_stage,
        )

        deal_cfg = payload.deal
        pipeline, stage = await resolve_open_pipeline_and_stage(
            session,
            tenant_id=tenant_id,
            pipeline_id=deal_cfg.pipeline_id if deal_cfg else None,
            stage_id=deal_cfg.stage_id if deal_cfg else None,
        )
        default_title = f"{account.name} — {lead.first_name} {lead.last_name}".strip()[:200]
        deal_title = (
            deal_cfg.title.strip() if deal_cfg and deal_cfg.title else default_title
        )
        deal_amount = (
            deal_cfg.amount
            if deal_cfg and deal_cfg.amount is not None
            else (lead.estimated_value if lead.estimated_value is not None else Decimal("0.00"))
        )
        deal_currency = (
            deal_cfg.currency if deal_cfg and deal_cfg.currency else lead.currency
        )
        deal_rank = await next_stage_bottom_rank(
            session, tenant_id=tenant_id, pipeline_id=pipeline.id, stage_id=stage.id
        )
        deal_obj = CrmDeal(
            tenant_id=tenant_id,
            pipeline_id=pipeline.id,
            stage_id=stage.id,
            account_id=account.id,
            primary_contact_id=contact.id,
            owner_membership_id=owner_id,
            branch_id=lead.branch_id,
            title=deal_title,
            amount=deal_amount,
            currency=deal_currency,
            expected_close_date=deal_cfg.expected_close_date if deal_cfg else None,
            kanban_rank=deal_rank,
            version=1,
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(deal_obj)
        await session.flush()
        created_deal = True
        await record_audit_event(
            session,
            tenant_id=tenant_id,
            action="crm.deal.created",
            resource_type="crm_deal",
            resource_id=deal_obj.id,
            actor_user_id=principal.user_id,
            actor_membership_id=principal.membership_id,
            request=request,
            metadata={"source_lead_id": str(lead.id), "pipeline_id": str(pipeline.id)},
        )

    # Finalize lead conversion
    lead.status = LeadStatus.CONVERTED.value
    lead.converted_at = datetime.now(UTC)
    lead.converted_by_membership_id = principal.membership_id
    lead.converted_account_id = account.id
    lead.converted_contact_id = contact.id
    lead.converted_deal_id = deal_obj.id if deal_obj is not None else None
    if lead.owner_membership_id is None:
        lead.owner_membership_id = owner_id
    lead.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.lead.converted",
        resource_type="crm_lead",
        resource_id=lead.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "converted_account_id": str(account.id),
            "converted_contact_id": str(contact.id),
            "converted_deal_id": str(deal_obj.id) if deal_obj is not None else None,
            "created_account": created_account,
            "created_contact": created_contact,
            "created_deal": created_deal,
        },
    )

    await session.refresh(lead)
    await session.refresh(account)
    await session.refresh(contact)
    if deal_obj is not None:
        await session.refresh(deal_obj)

    result = LeadConvertResponse(
        lead=LeadRead.model_validate(lead),
        account=AccountRead.model_validate(account),
        contact=ContactRead.model_validate(contact),
        deal=DealRead.model_validate(deal_obj) if deal_obj is not None else None,
        created_account=created_account,
        created_contact=created_contact,
        created_deal=created_deal,
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=result.model_dump(mode="json"),
    )
    return result


async def unassign_crm_records_for_membership(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    target_membership_id: UUID,
    actor_user_id: UUID | None = None,
    actor_membership_id: UUID | None = None,
    request: Request | None = None,
) -> dict[str, int]:
    """Unassign open CRM records owned by a suspended/revoked member in the same transaction."""
    leads_res = cast(
        CursorResult[Any],
        await session.execute(
            update(CrmLead)
            .where(
                CrmLead.tenant_id == tenant_id,
                CrmLead.owner_membership_id == target_membership_id,
                CrmLead.deleted_at.is_(None),
                CrmLead.status != LeadStatus.CONVERTED.value,
            )
            .values(owner_membership_id=None, updated_by=actor_user_id)
        ),
    )
    accounts_res = cast(
        CursorResult[Any],
        await session.execute(
            update(CrmAccount)
            .where(
                CrmAccount.tenant_id == tenant_id,
                CrmAccount.owner_membership_id == target_membership_id,
                CrmAccount.deleted_at.is_(None),
            )
            .values(owner_membership_id=None, updated_by=actor_user_id)
        ),
    )
    contacts_res = cast(
        CursorResult[Any],
        await session.execute(
            update(CrmContact)
            .where(
                CrmContact.tenant_id == tenant_id,
                CrmContact.owner_membership_id == target_membership_id,
                CrmContact.deleted_at.is_(None),
            )
            .values(owner_membership_id=None, updated_by=actor_user_id)
        ),
    )
    deals_res = cast(
        CursorResult[Any],
        await session.execute(
            update(CrmDeal)
            .where(
                CrmDeal.tenant_id == tenant_id,
                CrmDeal.owner_membership_id == target_membership_id,
                CrmDeal.deleted_at.is_(None),
                CrmDeal.closed_at.is_(None),
            )
            .values(
                owner_membership_id=None,
                updated_by=actor_user_id,
                version=CrmDeal.version + 1,
            )
        ),
    )
    tasks_res = cast(
        CursorResult[Any],
        await session.execute(
            update(CrmTask)
            .where(
                CrmTask.tenant_id == tenant_id,
                CrmTask.assigned_to_membership_id == target_membership_id,
                CrmTask.deleted_at.is_(None),
                CrmTask.status.in_((TaskStatus.OPEN.value, TaskStatus.IN_PROGRESS.value)),
            )
            .values(
                assigned_to_membership_id=None,
                updated_by=actor_user_id,
                version=CrmTask.version + 1,
            )
        ),
    )
    counts = {
        "leads": int(leads_res.rowcount or 0),
        "accounts": int(accounts_res.rowcount or 0),
        "contacts": int(contacts_res.rowcount or 0),
        "deals": int(deals_res.rowcount or 0),
        "tasks": int(tasks_res.rowcount or 0),
    }
    if any(counts.values()):
        await record_audit_event(
            session,
            tenant_id=tenant_id,
            action="crm.ownership.unassigned_on_member_deactivation",
            resource_type="organization_membership",
            resource_id=target_membership_id,
            actor_user_id=actor_user_id,
            actor_membership_id=actor_membership_id,
            request=request,
            metadata={"target_membership_id": str(target_membership_id), "counts": counts},
        )
    return counts


async def bulk_reassign_ownership(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: BulkOwnershipReassignRequest,
    request: Request | None = None,
) -> BulkOwnershipReassignResponse:
    """Reassign ownership of leads, accounts, contacts, deals, or open tasks."""
    required_perm = {
        "lead": "crm:leads:assign",
        "account": "crm:accounts:assign",
        "contact": "crm:accounts:assign",
        "deal": "crm:deals:assign",
        "task": "crm:tasks:assign",
    }[payload.entity_type]
    if required_perm not in principal.permissions:
        raise ForbiddenError(f"Missing required permission: {required_perm}")

    tenant_id = principal.active_organization_id
    unique_ids = sorted(set(payload.entity_ids), key=str)
    if payload.entity_type == "task":
        model = CrmTask
        stmt = select(model).where(task_visible_expr(principal))
    else:
        model, _, _, read_all_permission, allow_unassigned = _PARENT_SPEC[
            CrmEntityType(payload.entity_type)
        ]
        stmt = apply_crm_visibility_filter(
            select(model),
            model,
            principal,
            read_all_permission=read_all_permission,
            allow_unassigned=allow_unassigned,
        )
    stmt = stmt.where(
        model.tenant_id == tenant_id,
        model.id.in_(unique_ids),
        model.deleted_at.is_(None),
    ).order_by(model.id.asc())
    not_found = "One or more CRM records not found."
    if payload.entity_type == "task":
        candidates = (await session.scalars(stmt)).all()
        if len(candidates) != len(unique_ids):
            raise NotFoundError(not_found)
        refs = {ref for task in candidates if (ref := extract_parent_ref(task)) is not None}
        for entity_type, entity_id in sorted(refs):
            try:
                await resolve_visible_parent(
                    session,
                    principal,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    lock_mode="share",
                )
            except NotFoundError:
                raise NotFoundError(not_found) from None

    visible_rows = (
        await session.scalars(stmt.with_for_update().execution_options(populate_existing=True))
    ).all()
    if len(visible_rows) != len(unique_ids):
        raise NotFoundError(not_found)
    await _validate_active_membership(
        session,
        tenant_id=tenant_id,
        membership_id=payload.target_owner_membership_id,
    )

    # Visible terminal records retain their existing skip behavior.
    locked_rows = []
    for row in visible_rows:
        if isinstance(row, CrmLead) and row.status == LeadStatus.CONVERTED.value:
            continue
        if isinstance(row, CrmTask) and row.status not in (
            TaskStatus.OPEN.value,
            TaskStatus.IN_PROGRESS.value,
        ):
            continue
        locked_rows.append(row)

    if payload.entity_type == "task":
        _, target_perms = await get_membership_effective_permissions(
            session, tenant_id=tenant_id, membership_id=payload.target_owner_membership_id
        )
        for row in locked_rows:
            ref = extract_parent_ref(row)
            if ref is None:
                continue
            parent_model = _PARENT_SPEC[ref[0]][0]
            parent_owner = (
                await session.execute(
                    select(parent_model.owner_membership_id).where(
                        parent_model.tenant_id == tenant_id,
                        parent_model.id == ref[1],
                        parent_model.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if (
                parent_owner != payload.target_owner_membership_id
                and parent_read_all_permission(ref[0]) not in target_perms
            ):
                raise BadRequestError(
                    "Target assignee cannot access one or more linked CRM records."
                )
    for row in locked_rows:
        if isinstance(row, CrmTask):
            row.assigned_to_membership_id = payload.target_owner_membership_id
            row.updated_by = principal.user_id
            row.version += 1
        else:
            row.owner_membership_id = payload.target_owner_membership_id
            row.updated_by = principal.user_id
            if isinstance(row, CrmDeal):
                row.version += 1

    await session.flush()
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="crm.ownership.bulk_reassigned",
        resource_type=f"crm_{payload.entity_type}",
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "entity_type": payload.entity_type,
            "updated_count": len(locked_rows),
            "target_owner_membership_id": str(payload.target_owner_membership_id),
        },
    )
    return BulkOwnershipReassignResponse(
        entity_type=payload.entity_type,
        updated_count=len(locked_rows),
        target_owner_membership_id=payload.target_owner_membership_id,
    )


async def list_crm_owners(
    session: AsyncSession,
    *,
    tenant_id: UUID,
) -> list[CrmOwnerRead]:
    """Return active organization membership IDs paired only with non-PII display names."""
    rows = (
        await session.execute(
            select(
                OrganizationMembership.id,
                UserProfile.display_name,
                UserProfile.full_name,
            )
            .join(User, User.id == OrganizationMembership.user_id)
            .outerjoin(UserProfile, UserProfile.user_id == User.id)
            .where(
                OrganizationMembership.tenant_id == tenant_id,
                OrganizationMembership.status == MembershipStatus.ACTIVE.value,
                User.status == UserStatus.ACTIVE.value,
                User.deleted_at.is_(None),
            )
            .order_by(func.coalesce(UserProfile.display_name, UserProfile.full_name, "Member"))
        )
    ).all()
    return [
        CrmOwnerRead(
            id=row.id,
            display_name=(row.display_name or row.full_name or "Member"),
        )
        for row in rows
    ]
