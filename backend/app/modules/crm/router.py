"""API endpoints for Sub-Phase 2A CRM (lead sources, leads, accounts, contacts, tags)."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.schemas import PaginatedMeta, PaginatedResponse
from app.core.database import get_db_session
from app.core.security import require_csrf_protection
from app.modules.authentication.dependencies import (
    TenantPrincipalContext,
    require_active_organization,
    require_any_permission,
    require_permission,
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
    DuplicateWarningRead,
    LeadConvertRequest,
    LeadConvertResponse,
    LeadCreate,
    LeadRead,
    LeadSourceCreate,
    LeadSourceRead,
    LeadSourceUpdate,
    LeadUpdate,
    TagAttachRequest,
    TagCreate,
    TagRead,
)
from app.modules.crm.service import (
    attach_tag_to_entity,
    bulk_reassign_ownership,
    claim_lead,
    convert_lead,
    create_account,
    create_contact,
    create_lead,
    create_lead_source,
    create_tag,
    delete_account,
    delete_contact,
    delete_lead,
    delete_lead_source,
    delete_tag,
    detach_tag_from_entity,
    export_leads_csv,
    find_lead_duplicates,
    get_account,
    get_contact,
    get_lead,
    list_accounts,
    list_contacts,
    list_crm_owners,
    list_entity_tags,
    list_lead_sources,
    list_leads,
    list_tags,
    update_account,
    update_contact,
    update_lead,
    update_lead_source,
)

router = APIRouter(prefix="/crm", tags=["CRM"])


# --- Lead Sources ---


@router.get("/lead-sources", response_model=list[LeadSourceRead])
async def get_lead_sources(
    include_inactive: bool = False,
    principal: TenantPrincipalContext = Depends(
        require_any_permission(
            "crm:leads:read",
            "crm:leads:read_all",
            "crm:leads:create",
            "crm:leads:update",
            "crm:lead_sources:manage",
        )
    ),
    db: AsyncSession = Depends(get_db_session),
) -> list[LeadSourceRead]:
    rows = await list_lead_sources(
        db, tenant_id=principal.active_organization_id, include_inactive=include_inactive
    )
    return [LeadSourceRead.model_validate(r) for r in rows]


@router.post(
    "/lead-sources",
    response_model=LeadSourceRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_lead_source(
    payload: LeadSourceCreate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:lead_sources:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> LeadSourceRead:
    row = await create_lead_source(db, principal=principal, payload=payload, request=request)
    await db.refresh(row)
    result = LeadSourceRead.model_validate(row)
    await db.commit()
    return result


@router.patch(
    "/lead-sources/{source_id}",
    response_model=LeadSourceRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_lead_source(
    source_id: UUID,
    payload: LeadSourceUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:lead_sources:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> LeadSourceRead:
    row = await update_lead_source(
        db, principal=principal, source_id=source_id, payload=payload, request=request
    )
    await db.refresh(row)
    result = LeadSourceRead.model_validate(row)
    await db.commit()
    return result


@router.delete(
    "/lead-sources/{source_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_lead_source(
    source_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:lead_sources:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_lead_source(db, principal=principal, source_id=source_id, request=request)
    await db.commit()


# --- Leads ---


@router.get("/leads", response_model=PaginatedResponse[LeadRead])
async def get_leads(
    status_filter: str | None = Query(default=None, alias="status"),
    source_id: UUID | None = None,
    owner_membership_id: UUID | None = None,
    unassigned: bool | None = None,
    tag_id: UUID | None = None,
    q: str | None = None,
    sort_by: str = "created_at",
    sort_dir: Literal["asc", "desc"] = "desc",
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: TenantPrincipalContext = Depends(require_permission("crm:leads:read")),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[LeadRead]:
    items, total = await list_leads(
        db,
        principal=principal,
        status=status_filter,
        source_id=source_id,
        owner_membership_id=owner_membership_id,
        unassigned=unassigned,
        tag_id=tag_id,
        q=q,
        sort_by=sort_by,
        sort_dir=sort_dir,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=[LeadRead.model_validate(i) for i in items],
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.get("/leads/duplicates", response_model=list[DuplicateWarningRead])
async def get_lead_duplicates(
    email: str | None = None,
    phone: str | None = None,
    company_name: str | None = None,
    principal: TenantPrincipalContext = Depends(require_permission("crm:leads:read")),
    db: AsyncSession = Depends(get_db_session),
) -> list[DuplicateWarningRead]:
    return await find_lead_duplicates(
        db,
        principal=principal,
        email=email,
        phone=phone,
        company_name=company_name,
    )


@router.get("/leads/export")
async def export_leads(
    request: Request,
    status_filter: str | None = Query(default=None, alias="status"),
    source_id: UUID | None = None,
    owner_membership_id: UUID | None = None,
    unassigned: bool | None = None,
    tag_id: UUID | None = None,
    q: str | None = None,
    principal: TenantPrincipalContext = Depends(require_permission("crm:leads:export")),
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    csv_body = await export_leads_csv(
        db,
        principal=principal,
        status=status_filter,
        source_id=source_id,
        owner_membership_id=owner_membership_id,
        unassigned=unassigned,
        tag_id=tag_id,
        q=q,
        request=request,
    )
    await db.commit()
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="crm-leads.csv"'},
    )


@router.post(
    "/leads",
    response_model=LeadRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_lead(
    payload: LeadCreate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:leads:create")),
    db: AsyncSession = Depends(get_db_session),
) -> LeadRead:
    result = await create_lead(db, principal=principal, payload=payload, request=request)
    await db.commit()
    return result


@router.get("/leads/{lead_id}", response_model=LeadRead)
async def get_lead_detail(
    lead_id: UUID,
    principal: TenantPrincipalContext = Depends(require_permission("crm:leads:read")),
    db: AsyncSession = Depends(get_db_session),
) -> LeadRead:
    row = await get_lead(db, principal=principal, lead_id=lead_id)
    return LeadRead.model_validate(row)


@router.patch(
    "/leads/{lead_id}",
    response_model=LeadRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_lead(
    lead_id: UUID,
    payload: LeadUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:leads:update")),
    db: AsyncSession = Depends(get_db_session),
) -> LeadRead:
    row = await update_lead(
        db, principal=principal, lead_id=lead_id, payload=payload, request=request
    )
    await db.refresh(row)
    result = LeadRead.model_validate(row)
    await db.commit()
    return result


@router.delete(
    "/leads/{lead_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_lead(
    lead_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:leads:delete")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_lead(db, principal=principal, lead_id=lead_id, request=request)
    await db.commit()


@router.post(
    "/leads/{lead_id}/claim",
    response_model=LeadRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_claim_lead(
    lead_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:leads:claim")),
    db: AsyncSession = Depends(get_db_session),
) -> LeadRead:
    row = await claim_lead(db, principal=principal, lead_id=lead_id, request=request)
    await db.refresh(row)
    result = LeadRead.model_validate(row)
    await db.commit()
    return result


@router.post(
    "/leads/{lead_id}/convert",
    response_model=LeadConvertResponse,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_convert_lead(
    lead_id: UUID,
    payload: LeadConvertRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("crm:leads:convert")),
    db: AsyncSession = Depends(get_db_session),
) -> LeadConvertResponse:
    result = await convert_lead(
        db,
        principal=principal,
        lead_id=lead_id,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


# --- Accounts ---


@router.get("/accounts", response_model=PaginatedResponse[AccountRead])
async def get_accounts(
    q: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    tag_id: UUID | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: TenantPrincipalContext = Depends(require_permission("crm:accounts:read")),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[AccountRead]:
    items, total = await list_accounts(
        db,
        principal=principal,
        q=q,
        status=status_filter,
        tag_id=tag_id,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=[AccountRead.model_validate(i) for i in items],
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.post(
    "/accounts",
    response_model=AccountRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_account(
    payload: AccountCreate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:accounts:create")),
    db: AsyncSession = Depends(get_db_session),
) -> AccountRead:
    row = await create_account(db, principal=principal, payload=payload, request=request)
    await db.refresh(row)
    result = AccountRead.model_validate(row)
    await db.commit()
    return result


@router.get("/accounts/{account_id}", response_model=AccountRead)
async def get_account_detail(
    account_id: UUID,
    principal: TenantPrincipalContext = Depends(require_permission("crm:accounts:read")),
    db: AsyncSession = Depends(get_db_session),
) -> AccountRead:
    row = await get_account(db, principal=principal, account_id=account_id)
    return AccountRead.model_validate(row)


@router.patch(
    "/accounts/{account_id}",
    response_model=AccountRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_account(
    account_id: UUID,
    payload: AccountUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:accounts:update")),
    db: AsyncSession = Depends(get_db_session),
) -> AccountRead:
    row = await update_account(
        db, principal=principal, account_id=account_id, payload=payload, request=request
    )
    await db.refresh(row)
    result = AccountRead.model_validate(row)
    await db.commit()
    return result


@router.delete(
    "/accounts/{account_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_account(
    account_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:accounts:delete")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_account(db, principal=principal, account_id=account_id, request=request)
    await db.commit()


# --- Contacts ---


@router.get("/contacts", response_model=PaginatedResponse[ContactRead])
async def get_contacts(
    account_id: UUID | None = None,
    q: str | None = None,
    tag_id: UUID | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: TenantPrincipalContext = Depends(require_permission("crm:contacts:read")),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[ContactRead]:
    items, total = await list_contacts(
        db,
        principal=principal,
        account_id=account_id,
        q=q,
        tag_id=tag_id,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=[ContactRead.model_validate(i) for i in items],
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.post(
    "/contacts",
    response_model=ContactRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_contact(
    payload: ContactCreate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:contacts:create")),
    db: AsyncSession = Depends(get_db_session),
) -> ContactRead:
    row = await create_contact(db, principal=principal, payload=payload, request=request)
    await db.refresh(row)
    result = ContactRead.model_validate(row)
    await db.commit()
    return result


@router.get("/contacts/{contact_id}", response_model=ContactRead)
async def get_contact_detail(
    contact_id: UUID,
    principal: TenantPrincipalContext = Depends(require_permission("crm:contacts:read")),
    db: AsyncSession = Depends(get_db_session),
) -> ContactRead:
    row = await get_contact(db, principal=principal, contact_id=contact_id)
    return ContactRead.model_validate(row)


@router.patch(
    "/contacts/{contact_id}",
    response_model=ContactRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_contact(
    contact_id: UUID,
    payload: ContactUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:contacts:update")),
    db: AsyncSession = Depends(get_db_session),
) -> ContactRead:
    row = await update_contact(
        db, principal=principal, contact_id=contact_id, payload=payload, request=request
    )
    await db.refresh(row)
    result = ContactRead.model_validate(row)
    await db.commit()
    return result


@router.delete(
    "/contacts/{contact_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_contact(
    contact_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:contacts:delete")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_contact(db, principal=principal, contact_id=contact_id, request=request)
    await db.commit()


# --- Tags ---


@router.get("/tags", response_model=list[TagRead])
async def get_tags(
    principal: TenantPrincipalContext = Depends(
        require_any_permission(
            "crm:leads:read",
            "crm:leads:read_all",
            "crm:accounts:read",
            "crm:accounts:read_all",
            "crm:contacts:read",
            "crm:contacts:read_all",
            "crm:tags:manage",
        )
    ),
    db: AsyncSession = Depends(get_db_session),
) -> list[TagRead]:
    rows = await list_tags(db, tenant_id=principal.active_organization_id)
    return [TagRead.model_validate(r) for r in rows]


@router.post(
    "/tags",
    response_model=TagRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_tag(
    payload: TagCreate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:tags:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> TagRead:
    row = await create_tag(db, principal=principal, payload=payload, request=request)
    await db.refresh(row)
    result = TagRead.model_validate(row)
    await db.commit()
    return result


@router.delete(
    "/tags/attach",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def delete_detach_tag(
    entity_type: Literal["lead", "account", "contact"],
    entity_id: UUID,
    tag_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_active_organization),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await detach_tag_from_entity(
        db,
        principal=principal,
        entity_type=entity_type,
        entity_id=entity_id,
        tag_id=tag_id,
        request=request,
    )
    await db.commit()


@router.delete(
    "/tags/{tag_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_tag(
    tag_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:tags:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_tag(db, principal=principal, tag_id=tag_id, request=request)
    await db.commit()


@router.post(
    "/tags/attach",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_attach_tag(
    payload: TagAttachRequest,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:tags:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await attach_tag_to_entity(db, principal=principal, payload=payload, request=request)
    await db.commit()


@router.get("/tags/entity", response_model=list[TagRead])
async def get_tags_for_entity(
    entity_type: Literal["lead", "account", "contact"],
    entity_id: UUID,
    principal: TenantPrincipalContext = Depends(
        require_any_permission(
            "crm:leads:read",
            "crm:leads:read_all",
            "crm:accounts:read",
            "crm:accounts:read_all",
            "crm:contacts:read",
            "crm:contacts:read_all",
            "crm:tags:manage",
        )
    ),
    db: AsyncSession = Depends(get_db_session),
) -> list[TagRead]:
    rows = await list_entity_tags(
        db, principal=principal, entity_type=entity_type, entity_id=entity_id
    )
    return [TagRead.model_validate(r) for r in rows]


@router.get("/owners", response_model=list[CrmOwnerRead])
async def get_crm_owners(
    principal: TenantPrincipalContext = Depends(
        require_any_permission("crm:leads:assign", "crm:leads:read")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> list[CrmOwnerRead]:
    return await list_crm_owners(db, tenant_id=principal.active_organization_id)


@router.post(
    "/ownership/reassign",
    response_model=BulkOwnershipReassignResponse,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_bulk_reassign_ownership(
    payload: BulkOwnershipReassignRequest,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_active_organization),
    db: AsyncSession = Depends(get_db_session),
) -> BulkOwnershipReassignResponse:
    result = await bulk_reassign_ownership(
        db, principal=principal, payload=payload, request=request
    )
    await db.commit()
    return result
