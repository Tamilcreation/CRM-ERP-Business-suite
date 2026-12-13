"""API endpoints for Sub-Phase 2A, 2B & 2C CRM."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from pydantic import AfterValidator
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.schemas import PaginatedMeta, PaginatedResponse
from app.core.database import get_db_session
from app.core.exceptions import AppError, ForbiddenError
from app.core.security import require_csrf_protection
from app.modules.authentication.dependencies import (
    TenantPrincipalContext,
    require_active_organization,
    require_any_permission,
    require_permission,
)
from app.modules.crm.activity_service import (
    create_activity,
    create_note,
    delete_activity,
    delete_note,
    get_activity,
    get_note,
    list_activities,
    list_notes,
    update_activity,
    update_note,
)
from app.modules.crm.deals_service import (
    close_deal,
    create_deal,
    create_pipeline,
    create_stage,
    delete_deal,
    delete_pipeline,
    delete_stage,
    export_deals_csv,
    get_deal,
    get_kanban_board,
    get_pipeline_read,
    list_deals,
    list_pipelines,
    move_deal_stage,
    reopen_deal,
    reorder_stages,
    update_deal,
    update_pipeline,
    update_stage,
)
from app.modules.crm.models import ActivityType, CrmEntityType, TaskPriority, TaskStatus
from app.modules.crm.schemas import (
    AccountCreate,
    AccountRead,
    AccountUpdate,
    ActivityCreate,
    ActivityRead,
    ActivityUpdate,
    BulkOwnershipReassignRequest,
    BulkOwnershipReassignResponse,
    ContactCreate,
    ContactRead,
    ContactUpdate,
    CrmOwnerRead,
    DealCloseRequest,
    DealCreate,
    DealMoveStageRequest,
    DealRead,
    DealReopenRequest,
    DealUpdate,
    DuplicateWarningRead,
    KanbanBoardRead,
    LeadConvertRequest,
    LeadConvertResponse,
    LeadCreate,
    LeadRead,
    LeadSourceCreate,
    LeadSourceRead,
    LeadSourceUpdate,
    LeadUpdate,
    NoteCreate,
    NoteRead,
    NoteUpdate,
    PipelineCreate,
    PipelineRead,
    PipelineStageCreate,
    PipelineStageRead,
    PipelineStageReorderRequest,
    PipelineStageUpdate,
    PipelineUpdate,
    TagAttachRequest,
    TagCreate,
    TagRead,
    TaskActionRequest,
    TaskCreate,
    TaskRead,
    TaskUpdate,
    TimelineEntryRead,
    validate_tz_aware_datetime,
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
from app.modules.crm.task_service import (
    complete_task,
    create_task,
    delete_task,
    get_task,
    list_tasks,
    reopen_task,
    update_task,
)
from app.modules.crm.timeline_service import list_timeline
from app.modules.sales.deal_lines_service import (
    add_deal_line,
    delete_deal_line,
    list_deal_lines,
    update_deal_line,
)
from app.modules.sales.schemas import (
    DealLineCreate,
    DealLineMutationRead,
    DealLinesCollectionRead,
    DealLineUpdate,
)

router = APIRouter(prefix="/crm", tags=["CRM"])


async def _require_deal_lines_write(
    principal: TenantPrincipalContext = Depends(require_permission("crm:deals:update")),
) -> TenantPrincipalContext:
    if "sales:products:read" not in principal.permissions:
        raise ForbiddenError("Missing permission: sales:products:read")
    return principal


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
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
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
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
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
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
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
            "crm:deals:read",
            "crm:deals:read_all",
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
    entity_type: Literal["lead", "account", "contact", "deal"],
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
    principal: TenantPrincipalContext = Depends(require_active_organization),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await attach_tag_to_entity(db, principal=principal, payload=payload, request=request)
    await db.commit()


@router.get("/tags/entity", response_model=list[TagRead])
async def get_tags_for_entity(
    entity_type: Literal["lead", "account", "contact", "deal"],
    entity_id: UUID,
    principal: TenantPrincipalContext = Depends(
        require_any_permission(
            "crm:leads:read",
            "crm:leads:read_all",
            "crm:accounts:read",
            "crm:accounts:read_all",
            "crm:contacts:read",
            "crm:contacts:read_all",
            "crm:deals:read",
            "crm:deals:read_all",
            "crm:tags:manage",
        )
    ),
    db: AsyncSession = Depends(get_db_session),
) -> list[TagRead]:
    rows = await list_entity_tags(
        db, principal=principal, entity_type=entity_type, entity_id=entity_id
    )
    return [TagRead.model_validate(r) for r in rows]


# --- Pipelines, Stages & Kanban (2B) ---


require_pipeline_definitions = require_any_permission(
    "crm:deals:read",
    "crm:deals:read_all",
    "crm:deals:create",
    "crm:deals:update",
    "crm:deals:move_stage",
    "crm:leads:convert",
    "crm:pipelines:manage",
)


@router.get("/pipelines", response_model=list[PipelineRead])
async def get_pipelines(
    active_only: bool = False,
    principal: TenantPrincipalContext = Depends(require_pipeline_definitions),
    db: AsyncSession = Depends(get_db_session),
) -> list[PipelineRead]:
    return await list_pipelines(
        db, tenant_id=principal.active_organization_id, active_only=active_only
    )


@router.post(
    "/pipelines",
    response_model=PipelineRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_pipeline(
    payload: PipelineCreate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:pipelines:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> PipelineRead:
    result = await create_pipeline(db, principal=principal, payload=payload, request=request)
    await db.commit()
    return result


@router.get("/pipelines/{pipeline_id}", response_model=PipelineRead)
async def get_single_pipeline(
    pipeline_id: UUID,
    principal: TenantPrincipalContext = Depends(require_pipeline_definitions),
    db: AsyncSession = Depends(get_db_session),
) -> PipelineRead:
    return await get_pipeline_read(
        db, tenant_id=principal.active_organization_id, pipeline_id=pipeline_id
    )


@router.patch(
    "/pipelines/{pipeline_id}",
    response_model=PipelineRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_pipeline(
    pipeline_id: UUID,
    payload: PipelineUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:pipelines:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> PipelineRead:
    result = await update_pipeline(
        db, principal=principal, pipeline_id=pipeline_id, payload=payload, request=request
    )
    await db.commit()
    return result


@router.delete(
    "/pipelines/{pipeline_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_pipeline(
    pipeline_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:pipelines:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_pipeline(db, principal=principal, pipeline_id=pipeline_id, request=request)
    await db.commit()


@router.post(
    "/pipelines/{pipeline_id}/stages",
    response_model=PipelineStageRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_stage(
    pipeline_id: UUID,
    payload: PipelineStageCreate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:pipelines:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> PipelineStageRead:
    stage = await create_stage(
        db, principal=principal, pipeline_id=pipeline_id, payload=payload, request=request
    )
    await db.refresh(stage)
    result = PipelineStageRead.model_validate(stage)
    await db.commit()
    return result


@router.post(
    "/pipelines/{pipeline_id}/stages/reorder",
    response_model=list[PipelineStageRead],
    dependencies=[Depends(require_csrf_protection)],
)
async def post_reorder_stages(
    pipeline_id: UUID,
    payload: PipelineStageReorderRequest,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:pipelines:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> list[PipelineStageRead]:
    result = await reorder_stages(
        db, principal=principal, pipeline_id=pipeline_id, payload=payload, request=request
    )
    await db.commit()
    return result


@router.patch(
    "/pipelines/{pipeline_id}/stages/{stage_id}",
    response_model=PipelineStageRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_stage(
    pipeline_id: UUID,
    stage_id: UUID,
    payload: PipelineStageUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:pipelines:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> PipelineStageRead:
    stage = await update_stage(
        db,
        principal=principal,
        pipeline_id=pipeline_id,
        stage_id=stage_id,
        payload=payload,
        request=request,
    )
    await db.refresh(stage)
    result = PipelineStageRead.model_validate(stage)
    await db.commit()
    return result


@router.delete(
    "/pipelines/{pipeline_id}/stages/{stage_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_stage(
    pipeline_id: UUID,
    stage_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:pipelines:manage")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_stage(
        db, principal=principal, pipeline_id=pipeline_id, stage_id=stage_id, request=request
    )
    await db.commit()


@router.get("/pipelines/{pipeline_id}/kanban", response_model=KanbanBoardRead)
async def get_pipeline_kanban(
    pipeline_id: UUID,
    per_stage_limit: int = Query(default=20, ge=1, le=50),
    owner_membership_id: UUID | None = None,
    unassigned: bool = False,
    tag_id: UUID | None = None,
    q: str | None = None,
    principal: TenantPrincipalContext = Depends(
        require_any_permission("crm:deals:read", "crm:deals:read_all")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> KanbanBoardRead:
    return await get_kanban_board(
        db,
        principal=principal,
        pipeline_id=pipeline_id,
        per_stage_limit=per_stage_limit,
        owner_membership_id=owner_membership_id,
        unassigned=unassigned,
        tag_id=tag_id,
        q=q,
    )


# --- Deals (2B) ---


@router.get("/deals", response_model=PaginatedResponse[DealRead])
async def get_deals(
    pipeline_id: UUID | None = None,
    stage_id: UUID | None = None,
    owner_membership_id: UUID | None = None,
    unassigned: bool = False,
    account_id: UUID | None = None,
    deal_status: Literal["open", "won", "lost"] | None = Query(default=None, alias="status"),
    tag_id: UUID | None = None,
    q: str | None = None,
    sort_by: Literal[
        "created_at", "updated_at", "amount", "expected_close_date", "kanban_rank"
    ] = "created_at",
    sort_dir: Literal["asc", "desc"] = "desc",
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    principal: TenantPrincipalContext = Depends(
        require_any_permission("crm:deals:read", "crm:deals:read_all")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[DealRead]:
    items, total = await list_deals(
        db,
        principal=principal,
        pipeline_id=pipeline_id,
        stage_id=stage_id,
        owner_membership_id=owner_membership_id,
        unassigned=unassigned,
        account_id=account_id,
        status=deal_status,
        tag_id=tag_id,
        q=q,
        sort_by=sort_by,
        sort_dir=sort_dir,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=[DealRead.model_validate(item) for item in items],
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.get("/deals/export")
async def get_deals_export(
    request: Request,
    pipeline_id: UUID | None = None,
    stage_id: UUID | None = None,
    owner_membership_id: UUID | None = None,
    unassigned: bool = False,
    account_id: UUID | None = None,
    deal_status: Literal["open", "won", "lost"] | None = Query(default=None, alias="status"),
    tag_id: UUID | None = None,
    q: str | None = None,
    principal: TenantPrincipalContext = Depends(require_permission("crm:deals:export")),
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    csv_text = await export_deals_csv(
        db,
        principal=principal,
        pipeline_id=pipeline_id,
        stage_id=stage_id,
        owner_membership_id=owner_membership_id,
        unassigned=unassigned,
        account_id=account_id,
        status=deal_status,
        tag_id=tag_id,
        q=q,
        request=request,
    )
    await db.commit()
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="crm_deals.csv"'},
    )


@router.post(
    "/deals",
    response_model=DealRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_deal(
    payload: DealCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("crm:deals:create")),
    db: AsyncSession = Depends(get_db_session),
) -> DealRead:
    result = await create_deal(
        db,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.get("/deals/{deal_id}", response_model=DealRead)
async def get_single_deal(
    deal_id: UUID,
    principal: TenantPrincipalContext = Depends(
        require_any_permission("crm:deals:read", "crm:deals:read_all")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> DealRead:
    row = await get_deal(db, principal=principal, deal_id=deal_id)
    return DealRead.model_validate(row)


@router.patch(
    "/deals/{deal_id}",
    response_model=DealRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_deal(
    deal_id: UUID,
    payload: DealUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:deals:update")),
    db: AsyncSession = Depends(get_db_session),
) -> DealRead:
    row = await update_deal(
        db, principal=principal, deal_id=deal_id, payload=payload, request=request
    )
    result = DealRead.model_validate(row)
    await db.commit()
    return result


@router.delete(
    "/deals/{deal_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_deal(
    deal_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:deals:delete")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_deal(db, principal=principal, deal_id=deal_id, request=request)
    await db.commit()


@router.post(
    "/deals/{deal_id}/move-stage",
    response_model=DealRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_move_deal_stage(
    deal_id: UUID,
    payload: DealMoveStageRequest,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:deals:move_stage")),
    db: AsyncSession = Depends(get_db_session),
) -> DealRead:
    row = await move_deal_stage(
        db, principal=principal, deal_id=deal_id, payload=payload, request=request
    )
    result = DealRead.model_validate(row)
    await db.commit()
    return result


@router.post(
    "/deals/{deal_id}/close",
    response_model=DealRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_close_deal(
    deal_id: UUID,
    payload: DealCloseRequest,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:deals:close")),
    db: AsyncSession = Depends(get_db_session),
) -> DealRead:
    row = await close_deal(
        db, principal=principal, deal_id=deal_id, payload=payload, request=request
    )
    result = DealRead.model_validate(row)
    await db.commit()
    return result


@router.post(
    "/deals/{deal_id}/reopen",
    response_model=DealRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_reopen_deal(
    deal_id: UUID,
    payload: DealReopenRequest,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:deals:reopen")),
    db: AsyncSession = Depends(get_db_session),
) -> DealRead:
    row = await reopen_deal(
        db, principal=principal, deal_id=deal_id, payload=payload, request=request
    )
    result = DealRead.model_validate(row)
    await db.commit()
    return result


@router.get("/deals/{deal_id}/lines", response_model=DealLinesCollectionRead)
async def get_deal_lines(
    deal_id: UUID,
    principal: TenantPrincipalContext = Depends(
        require_any_permission("crm:deals:read", "crm:deals:read_all")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> DealLinesCollectionRead:
    return await list_deal_lines(db, principal=principal, deal_id=deal_id)


@router.post(
    "/deals/{deal_id}/lines",
    response_model=DealLineMutationRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_deal_line(
    deal_id: UUID,
    payload: DealLineCreate,
    request: Request,
    principal: TenantPrincipalContext = Depends(_require_deal_lines_write),
    db: AsyncSession = Depends(get_db_session),
) -> DealLineMutationRead:
    result = await add_deal_line(
        db, principal=principal, deal_id=deal_id, payload=payload, request=request
    )
    await db.commit()
    return result


@router.patch(
    "/deals/{deal_id}/lines/{line_id}",
    response_model=DealLineMutationRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_deal_line(
    deal_id: UUID,
    line_id: UUID,
    payload: DealLineUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(_require_deal_lines_write),
    db: AsyncSession = Depends(get_db_session),
) -> DealLineMutationRead:
    result = await update_deal_line(
        db,
        principal=principal,
        deal_id=deal_id,
        line_id=line_id,
        payload=payload,
        request=request,
    )
    await db.commit()
    return result


@router.delete(
    "/deals/{deal_id}/lines/{line_id}",
    response_model=DealLinesCollectionRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_deal_line(
    deal_id: UUID,
    line_id: UUID,
    request: Request,
    deal_expected_version: int = Query(..., ge=1),
    principal: TenantPrincipalContext = Depends(_require_deal_lines_write),
    db: AsyncSession = Depends(get_db_session),
) -> DealLinesCollectionRead:
    result = await delete_deal_line(
        db,
        principal=principal,
        deal_id=deal_id,
        line_id=line_id,
        deal_expected_version=deal_expected_version,
        request=request,
    )
    await db.commit()
    return result


def _validate_parent_query_pair(
    entity_type: CrmEntityType | None, entity_id: UUID | None
) -> None:
    if entity_id is not None and entity_type is None:
        raise AppError(
            "entity_type is required when filtering by entity_id.",
            code="validation_error",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )


# --- Notes ---


@router.get("/notes", response_model=PaginatedResponse[NoteRead])
async def get_notes(
    entity_type: CrmEntityType | None = None,
    entity_id: UUID | None = None,
    author_membership_id: UUID | None = None,
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    principal: TenantPrincipalContext = Depends(require_permission("crm:notes:read")),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[NoteRead]:
    _validate_parent_query_pair(entity_type, entity_id)
    items, total = await list_notes(
        db,
        principal=principal,
        entity_type=entity_type,
        entity_id=entity_id,
        author_membership_id=author_membership_id,
        q=q,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=items,
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.post(
    "/notes",
    response_model=NoteRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_note(
    payload: NoteCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("crm:notes:create")),
    db: AsyncSession = Depends(get_db_session),
) -> NoteRead:
    result = await create_note(
        db,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.get("/notes/{note_id}", response_model=NoteRead)
async def get_single_note(
    note_id: UUID,
    principal: TenantPrincipalContext = Depends(require_permission("crm:notes:read")),
    db: AsyncSession = Depends(get_db_session),
) -> NoteRead:
    return await get_note(db, principal=principal, note_id=note_id)


@router.patch(
    "/notes/{note_id}",
    response_model=NoteRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_note(
    note_id: UUID,
    payload: NoteUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:notes:update")),
    db: AsyncSession = Depends(get_db_session),
) -> NoteRead:
    result = await update_note(
        db, principal=principal, note_id=note_id, payload=payload, request=request
    )
    await db.commit()
    return result


@router.delete(
    "/notes/{note_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_note(
    note_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:notes:delete")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_note(db, principal=principal, note_id=note_id, request=request)
    await db.commit()


# --- Activities ---


@router.get("/activities", response_model=PaginatedResponse[ActivityRead])
async def get_activities(
    entity_type: CrmEntityType | None = None,
    entity_id: UUID | None = None,
    activity_type: ActivityType | None = None,
    actor_membership_id: UUID | None = None,
    date_from: Annotated[datetime, AfterValidator(validate_tz_aware_datetime)] | None = None,
    date_to: Annotated[datetime, AfterValidator(validate_tz_aware_datetime)] | None = None,
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    principal: TenantPrincipalContext = Depends(require_permission("crm:activities:read")),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[ActivityRead]:
    _validate_parent_query_pair(entity_type, entity_id)
    items, total = await list_activities(
        db,
        principal=principal,
        entity_type=entity_type,
        entity_id=entity_id,
        activity_type=activity_type.value if activity_type is not None else None,
        actor_membership_id=actor_membership_id,
        date_from=date_from,
        date_to=date_to,
        q=q,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=items,
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.post(
    "/activities",
    response_model=ActivityRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_activity(
    payload: ActivityCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("crm:activities:create")),
    db: AsyncSession = Depends(get_db_session),
) -> ActivityRead:
    result = await create_activity(
        db,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.get("/activities/{activity_id}", response_model=ActivityRead)
async def get_single_activity(
    activity_id: UUID,
    principal: TenantPrincipalContext = Depends(require_permission("crm:activities:read")),
    db: AsyncSession = Depends(get_db_session),
) -> ActivityRead:
    return await get_activity(db, principal=principal, activity_id=activity_id)


@router.patch(
    "/activities/{activity_id}",
    response_model=ActivityRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_activity(
    activity_id: UUID,
    payload: ActivityUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:activities:update")),
    db: AsyncSession = Depends(get_db_session),
) -> ActivityRead:
    result = await update_activity(
        db,
        principal=principal,
        activity_id=activity_id,
        payload=payload,
        request=request,
    )
    await db.commit()
    return result


@router.delete(
    "/activities/{activity_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_activity(
    activity_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:activities:delete")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_activity(db, principal=principal, activity_id=activity_id, request=request)
    await db.commit()


# --- Tasks ---


@router.get("/tasks", response_model=PaginatedResponse[TaskRead])
async def get_tasks(
    entity_type: CrmEntityType | None = None,
    entity_id: UUID | None = None,
    status_filter: TaskStatus | None = Query(default=None, alias="status"),
    priority: TaskPriority | None = None,
    assigned_to_membership_id: UUID | None = None,
    unassigned: bool | None = None,
    overdue: bool | None = None,
    due_before: Annotated[datetime, AfterValidator(validate_tz_aware_datetime)] | None = None,
    q: str | None = Query(default=None, max_length=200),
    sort_by: Literal["due_at", "created_at", "priority"] = "due_at",
    sort_dir: Literal["asc", "desc"] = "asc",
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    principal: TenantPrincipalContext = Depends(
        require_any_permission("crm:tasks:read", "crm:tasks:read_all")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[TaskRead]:
    _validate_parent_query_pair(entity_type, entity_id)
    items, total = await list_tasks(
        db,
        principal=principal,
        entity_type=entity_type,
        entity_id=entity_id,
        status=status_filter,
        priority=priority,
        assigned_to_membership_id=assigned_to_membership_id,
        unassigned=unassigned,
        overdue=overdue,
        due_before=due_before,
        q=q,
        sort_by=sort_by,
        sort_dir=sort_dir,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=items,
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.post(
    "/tasks",
    response_model=TaskRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_task(
    payload: TaskCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: TenantPrincipalContext = Depends(require_permission("crm:tasks:create")),
    db: AsyncSession = Depends(get_db_session),
) -> TaskRead:
    result = await create_task(
        db,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
        request=request,
    )
    await db.commit()
    return result


@router.get("/tasks/{task_id}", response_model=TaskRead)
async def get_single_task(
    task_id: UUID,
    principal: TenantPrincipalContext = Depends(
        require_any_permission("crm:tasks:read", "crm:tasks:read_all")
    ),
    db: AsyncSession = Depends(get_db_session),
) -> TaskRead:
    return await get_task(db, principal=principal, task_id=task_id)


@router.patch(
    "/tasks/{task_id}",
    response_model=TaskRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def patch_task(
    task_id: UUID,
    payload: TaskUpdate,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:tasks:update")),
    db: AsyncSession = Depends(get_db_session),
) -> TaskRead:
    result = await update_task(
        db, principal=principal, task_id=task_id, payload=payload, request=request
    )
    await db.commit()
    return result


@router.post(
    "/tasks/{task_id}/complete",
    response_model=TaskRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_complete_task(
    task_id: UUID,
    payload: TaskActionRequest,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:tasks:update")),
    db: AsyncSession = Depends(get_db_session),
) -> TaskRead:
    result = await complete_task(
        db, principal=principal, task_id=task_id, payload=payload, request=request
    )
    await db.commit()
    return result


@router.post(
    "/tasks/{task_id}/reopen",
    response_model=TaskRead,
    dependencies=[Depends(require_csrf_protection)],
)
async def post_reopen_task(
    task_id: UUID,
    payload: TaskActionRequest,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:tasks:update")),
    db: AsyncSession = Depends(get_db_session),
) -> TaskRead:
    result = await reopen_task(
        db, principal=principal, task_id=task_id, payload=payload, request=request
    )
    await db.commit()
    return result


@router.delete(
    "/tasks/{task_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_protection)],
)
async def remove_task(
    task_id: UUID,
    request: Request,
    principal: TenantPrincipalContext = Depends(require_permission("crm:tasks:delete")),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    await delete_task(db, principal=principal, task_id=task_id, request=request)
    await db.commit()


# --- Combined Timeline ---


@router.get("/timeline", response_model=PaginatedResponse[TimelineEntryRead])
async def get_timeline(
    entity_type: CrmEntityType,
    entity_id: UUID,
    kinds: str | None = None,
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    principal: TenantPrincipalContext = Depends(
        require_any_permission(
            "crm:activities:read",
            "crm:notes:read",
            "crm:tasks:read",
            "crm:tasks:read_all",
        )
    ),
    db: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[TimelineEntryRead]:
    items, total = await list_timeline(
        db,
        principal=principal,
        entity_type=entity_type,
        entity_id=entity_id,
        kinds=kinds,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=items,
        meta=PaginatedMeta(total=total, limit=limit, offset=offset),
    )


@router.get("/owners", response_model=list[CrmOwnerRead])
async def get_crm_owners(
    principal: TenantPrincipalContext = Depends(
        require_any_permission(
            "crm:leads:assign",
            "crm:leads:read",
            "crm:deals:assign",
            "crm:deals:read",
            "crm:deals:read_all",
            "crm:tasks:read_all",
            "crm:tasks:assign",
        )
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
