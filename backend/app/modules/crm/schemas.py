"""Pydantic v2 request and response schemas for Sub-Phase 2A CRM."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

from app.common.schemas import BaseSchema
from app.modules.crm.models import (
    AccountStatus,
    ActivityType,
    CrmEntityType,
    LeadStatus,
    TaskPriority,
    TaskStatus,
)

MAX_ACTIVE_STAGES_PER_PIPELINE = 50
Money = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2)]
PipelineOrStageName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)
]
Color = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=24)]
DealTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]

_ISO_4217_CURRENCIES = frozenset(
    {
        "AED", "AUD", "CAD", "CHF", "CNY", "EUR", "GBP", "HKD",
        "INR", "JPY", "MXN", "NOK", "NZD", "SAR", "SEK", "SGD",
        "USD", "ZAR",
    }
)


def _reject_explicit_null(value: Any) -> Any:
    """Reject JSON null on non-nullable PATCH fields while still permitting omission."""
    if value is None:
        raise PydanticCustomError("null_not_allowed", "Field cannot be null.")
    return value


def validate_iso_currency(value: str | None) -> str | None:
    """Validate and normalize ISO 4217 3-letter currency code."""
    if value is None:
        return None
    normalized = value.strip().upper()
    if normalized not in _ISO_4217_CURRENCIES:
        raise ValueError(f"Unsupported or invalid ISO 4217 currency code: {value!r}.")
    return normalized


class LeadSourceCreate(BaseSchema):
    name: str = Field(min_length=2, max_length=80)
    code: str = Field(min_length=2, max_length=40, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    is_active: bool = True


class LeadSourceUpdate(BaseSchema):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    is_active: bool | None = None


class LeadSourceRead(BaseSchema):
    id: UUID
    tenant_id: UUID
    name: str
    code: str
    is_active: bool
    created_at: datetime
    updated_at: datetime


class AccountCreate(BaseSchema):
    name: str = Field(min_length=2, max_length=160)
    industry: str | None = Field(default=None, max_length=80)
    website: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=40)
    billing_address: dict[str, Any] = Field(default_factory=dict)
    annual_revenue: Money | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    branch_id: UUID | None = None
    owner_membership_id: UUID | None = None
    tax_id: str | None = Field(default=None, max_length=64)
    tax_registration_type: (
        Literal["registered", "unregistered", "composition", "sez", "overseas"] | None
    ) = None
    country_code: str | None = Field(default=None, min_length=2, max_length=2)
    state_code: str | None = Field(default=None, max_length=16)

    @field_validator("currency")
    @classmethod
    def _check_currency(cls, v: str | None) -> str | None:
        return validate_iso_currency(v)


class AccountUpdate(BaseSchema):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    industry: str | None = Field(default=None, max_length=80)
    website: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=40)
    billing_address: dict[str, Any] | None = None
    annual_revenue: Money | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    status: AccountStatus | None = None
    branch_id: UUID | None = None
    tax_id: str | None = Field(default=None, max_length=64)
    tax_registration_type: (
        Literal["registered", "unregistered", "composition", "sez", "overseas"] | None
    ) = None
    country_code: str | None = Field(default=None, min_length=2, max_length=2)
    state_code: str | None = Field(default=None, max_length=16)

    @field_validator("name", "billing_address", "currency", "status", mode="before")
    @classmethod
    def _non_null_required(cls, v: Any) -> Any:
        return _reject_explicit_null(v)

    @field_validator("currency")
    @classmethod
    def _check_currency(cls, v: str | None) -> str | None:
        return validate_iso_currency(v)


class AccountRead(BaseSchema):
    id: UUID
    tenant_id: UUID
    owner_membership_id: UUID | None
    branch_id: UUID | None
    name: str
    industry: str | None
    website: str | None
    phone: str | None
    billing_address: dict[str, Any]
    annual_revenue: Decimal | None
    currency: str
    status: str
    tax_id: str | None
    tax_registration_type: str | None
    country_code: str | None
    state_code: str | None
    created_at: datetime
    updated_at: datetime


class ContactCreate(BaseSchema):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    job_title: str | None = Field(default=None, max_length=120)
    account_id: UUID | None = None
    is_primary: bool = False
    owner_membership_id: UUID | None = None


class ContactUpdate(BaseSchema):
    first_name: str | None = Field(default=None, min_length=1, max_length=80)
    last_name: str | None = Field(default=None, min_length=1, max_length=80)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    job_title: str | None = Field(default=None, max_length=120)
    account_id: UUID | None = None
    is_primary: bool | None = None

    @field_validator("first_name", "last_name", "is_primary", mode="before")
    @classmethod
    def _non_null_required(cls, v: Any) -> Any:
        return _reject_explicit_null(v)


class ContactRead(BaseSchema):
    id: UUID
    tenant_id: UUID
    account_id: UUID | None
    owner_membership_id: UUID | None
    first_name: str
    last_name: str
    email: str | None
    phone: str | None
    job_title: str | None
    is_primary: bool
    created_at: datetime
    updated_at: datetime


class DuplicateWarningRead(BaseSchema):
    entity_type: Literal["lead", "contact", "account"]
    entity_id: UUID
    match_field: Literal["email", "phone", "company_name"]
    display_name: str


class LeadCreate(BaseSchema):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    company_name: str | None = Field(default=None, max_length=160)
    job_title: str | None = Field(default=None, max_length=120)
    source_id: UUID | None = None
    branch_id: UUID | None = None
    owner_membership_id: UUID | None = None
    estimated_value: Money | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    allow_duplicate: bool = False

    @field_validator("currency")
    @classmethod
    def _check_currency(cls, v: str | None) -> str | None:
        return validate_iso_currency(v)


class LeadUpdate(BaseSchema):
    first_name: str | None = Field(default=None, min_length=1, max_length=80)
    last_name: str | None = Field(default=None, min_length=1, max_length=80)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    company_name: str | None = Field(default=None, max_length=160)
    job_title: str | None = Field(default=None, max_length=120)
    source_id: UUID | None = None
    branch_id: UUID | None = None
    status: LeadStatus | None = None
    estimated_value: Money | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    disqualification_reason: str | None = Field(default=None, max_length=255)

    @field_validator("first_name", "last_name", "status", "currency", mode="before")
    @classmethod
    def _non_null_required(cls, v: Any) -> Any:
        return _reject_explicit_null(v)

    @field_validator("currency")
    @classmethod
    def _check_currency(cls, v: str | None) -> str | None:
        return validate_iso_currency(v)


class LeadRead(BaseSchema):
    id: UUID
    tenant_id: UUID
    source_id: UUID | None
    owner_membership_id: UUID | None
    branch_id: UUID | None
    first_name: str
    last_name: str
    email: str | None
    phone: str | None
    company_name: str | None
    job_title: str | None
    status: str
    estimated_value: Decimal | None
    currency: str
    disqualification_reason: str | None
    converted_at: datetime | None
    converted_by_membership_id: UUID | None
    converted_account_id: UUID | None
    converted_contact_id: UUID | None
    converted_deal_id: UUID | None = None
    created_at: datetime
    updated_at: datetime
    duplicate_warnings: list[DuplicateWarningRead] = Field(default_factory=list)


class Crm2BRequest(BaseSchema):
    model_config = ConfigDict(extra="forbid")


class LeadConvertDealInput(Crm2BRequest):
    title: DealTitle | None = None
    pipeline_id: UUID | None = None
    stage_id: UUID | None = None
    amount: Money | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    expected_close_date: date | None = None

    @field_validator("currency")
    @classmethod
    def _check_currency(cls, v: str | None) -> str | None:
        return validate_iso_currency(v)


class LeadConvertRequest(Crm2BRequest):
    existing_account_id: UUID | None = None
    account_name: str | None = Field(default=None, min_length=2, max_length=160)
    existing_contact_id: UUID | None = None
    contact_is_primary: bool = True
    create_deal: bool = False
    deal: LeadConvertDealInput | None = None


class PipelineStageCreate(Crm2BRequest):
    name: PipelineOrStageName
    slug: str = Field(min_length=2, max_length=40, pattern=r"^[a-z0-9][a-z0-9_]*$")
    position: int = Field(default=0, ge=0, le=1000)
    probability_pct: int = Field(default=0, ge=0, le=100)
    is_closed: bool = False
    is_won: bool = False
    color: Color = "slate"

    @field_validator("is_won")
    @classmethod
    def _won_requires_closed(cls, v: bool, info: ValidationInfo) -> bool:
        if v and not info.data.get("is_closed", False):
            raise ValueError("A won stage must also set is_closed=true.")
        return v


class PipelineStageUpdate(Crm2BRequest):
    name: PipelineOrStageName | None = None
    position: int | None = Field(default=None, ge=0, le=1000)
    probability_pct: int | None = Field(default=None, ge=0, le=100)
    is_closed: bool | None = None
    is_won: bool | None = None
    color: Color | None = None

    @field_validator(
        "name", "position", "probability_pct", "is_closed", "is_won", "color", mode="before"
    )
    @classmethod
    def _non_null_required(cls, v: Any) -> Any:
        return _reject_explicit_null(v)


class PipelineStageRead(BaseSchema):
    id: UUID
    tenant_id: UUID
    pipeline_id: UUID
    name: str
    slug: str
    position: int
    probability_pct: int
    is_closed: bool
    is_won: bool
    color: str
    created_at: datetime
    updated_at: datetime


class PipelineStageReorderRequest(Crm2BRequest):
    stage_ids: list[UUID] = Field(max_length=500)


class PipelineCreate(Crm2BRequest):
    name: PipelineOrStageName
    description: str | None = Field(default=None, max_length=255)
    is_default: bool = False
    is_active: bool = True
    stages: list[PipelineStageCreate] | None = Field(
        default=None, max_length=MAX_ACTIVE_STAGES_PER_PIPELINE
    )


class PipelineUpdate(Crm2BRequest):
    name: PipelineOrStageName | None = None
    description: str | None = Field(default=None, max_length=255)
    is_default: bool | None = None
    is_active: bool | None = None

    @field_validator("name", "is_default", "is_active", mode="before")
    @classmethod
    def _non_null_required(cls, v: Any) -> Any:
        return _reject_explicit_null(v)


class PipelineRead(BaseSchema):
    id: UUID
    tenant_id: UUID
    name: str
    description: str | None
    is_default: bool
    is_active: bool
    stages: list[PipelineStageRead] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class DealCreate(Crm2BRequest):
    pipeline_id: UUID | None = None
    stage_id: UUID | None = None
    account_id: UUID | None = None
    primary_contact_id: UUID | None = None
    owner_membership_id: UUID | None = None
    branch_id: UUID | None = None
    title: DealTitle
    amount: Money = Decimal("0.00")
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    expected_close_date: date | None = None

    @field_validator("currency")
    @classmethod
    def _check_currency(cls, v: str | None) -> str | None:
        return validate_iso_currency(v)


class DealUpdate(Crm2BRequest):
    owner_membership_id: UUID | None = None
    title: DealTitle | None = None
    amount: Money | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    account_id: UUID | None = None
    primary_contact_id: UUID | None = None
    branch_id: UUID | None = None
    expected_close_date: date | None = None
    pipeline_id: UUID | None = None
    stage_id: UUID | None = None
    expected_version: int | None = Field(default=None, ge=1)

    @field_validator("title", "amount", "currency", "pipeline_id", "stage_id", "expected_version",
        mode="before")
    @classmethod
    def _non_null_required(cls, v: Any) -> Any:
        return _reject_explicit_null(v)

    @field_validator("currency")
    @classmethod
    def _check_currency(cls, v: str | None) -> str | None:
        return validate_iso_currency(v)


class DealMoveStageRequest(Crm2BRequest):
    target_stage_id: UUID
    expected_version: int = Field(ge=1)
    after_deal_id: UUID | None = None
    before_deal_id: UUID | None = None


class DealCloseRequest(Crm2BRequest):
    target_stage_id: UUID
    expected_version: int = Field(ge=1)
    win_loss_reason: str = Field(min_length=3, max_length=255)

    @field_validator("win_loss_reason")
    @classmethod
    def _non_blank_reason(cls, v: str) -> str:
        trimmed = v.strip()
        if len(trimmed) < 3:
            raise ValueError("win_loss_reason must be at least 3 non-whitespace characters.")
        return trimmed


class DealReopenRequest(Crm2BRequest):
    target_stage_id: UUID
    expected_version: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=255)


class DealRead(BaseSchema):
    id: UUID
    tenant_id: UUID
    pipeline_id: UUID
    stage_id: UUID
    account_id: UUID | None
    primary_contact_id: UUID | None
    owner_membership_id: UUID | None
    branch_id: UUID | None
    title: str
    amount: Decimal
    currency: str
    expected_close_date: date | None
    closed_at: datetime | None
    win_loss_reason: str | None
    kanban_rank: Decimal
    version: int
    created_at: datetime
    updated_at: datetime


class CurrencyTotalRead(BaseSchema):
    currency: str
    total_amount: Decimal
    deal_count: int


class KanbanColumnRead(BaseSchema):
    stage: PipelineStageRead
    deals: list[DealRead]
    total_count: int
    has_more: bool
    totals_by_currency: list[CurrencyTotalRead]


class KanbanBoardRead(BaseSchema):
    pipeline: PipelineRead
    columns: list[KanbanColumnRead]


class LeadConvertResponse(BaseSchema):
    lead: LeadRead
    account: AccountRead
    contact: ContactRead
    deal: DealRead | None = None
    created_account: bool
    created_contact: bool
    created_deal: bool = False


class TagCreate(Crm2BRequest):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=48)]
    color: Color = "slate"


class TagRead(BaseSchema):
    id: UUID
    tenant_id: UUID
    name: str
    color: str
    created_at: datetime


class TagAttachRequest(Crm2BRequest):
    entity_type: Literal["lead", "account", "contact", "deal"]
    entity_id: UUID
    tag_id: UUID


class BulkOwnershipReassignRequest(Crm2BRequest):
    entity_type: Literal["lead", "account", "contact", "deal", "task"]
    entity_ids: list[UUID] = Field(min_length=1, max_length=200)
    target_owner_membership_id: UUID


class BulkOwnershipReassignResponse(BaseSchema):
    entity_type: str
    updated_count: int
    target_owner_membership_id: UUID


class CrmOwnerRead(BaseSchema):
    """Minimal active member reference for CRM owner filters and assignment."""

    id: UUID
    display_name: str


def validate_tz_aware_datetime(value: datetime) -> datetime:
    """Require timezone-aware datetime values and normalize to UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Datetime must include timezone information.")
    return value


def validate_occurred_at(value: datetime) -> datetime:
    """Require timezone-aware occurred_at within at most 5 minutes of current UTC time."""
    aware = validate_tz_aware_datetime(value)
    if aware.astimezone(UTC) > datetime.now(UTC) + timedelta(minutes=5):
        raise ValueError("occurred_at cannot be more than 5 minutes in the future.")
    return aware


def _strip_optional_text(value: Any, *, max_length: int) -> Any:
    if value is None:
        return None
    if not isinstance(value, str):
        return value
    trimmed = value.strip()
    if len(trimmed) > max_length:
        raise ValueError(f"Text must be at most {max_length} characters.")
    return trimmed or None


class Crm2CRequest(BaseSchema):
    """Strict input base rejecting unknown/immutable fields in Sub-Phase 2C."""

    model_config = ConfigDict(extra="forbid")


class CrmParentSummaryRead(BaseSchema):
    """Minimal visible parent entity reference embedded on 2C read DTOs."""

    type: CrmEntityType
    id: UUID
    label: str


NoteBody = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10000)]
ActivitySubject = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]


class NoteCreate(Crm2CRequest):
    entity_type: CrmEntityType
    entity_id: UUID
    body: NoteBody


class NoteUpdate(Crm2CRequest):
    body: NoteBody | None = None
    expected_version: int = Field(ge=1)

    @field_validator("body", "expected_version", mode="before")
    @classmethod
    def _non_null_required(cls, v: Any) -> Any:
        return _reject_explicit_null(v)


class NoteRead(BaseSchema):
    id: UUID
    tenant_id: UUID
    lead_id: UUID | None
    account_id: UUID | None
    contact_id: UUID | None
    deal_id: UUID | None
    author_membership_id: UUID | None
    body: str
    version: int
    parent: CrmParentSummaryRead | None = None
    created_at: datetime
    updated_at: datetime


class ActivityCreate(Crm2CRequest):
    entity_type: CrmEntityType
    entity_id: UUID
    activity_type: ActivityType
    subject: ActivitySubject
    summary: str | None = Field(default=None, max_length=10000)
    outcome: str | None = Field(default=None, max_length=120)
    occurred_at: datetime | None = None
    duration_minutes: int | None = Field(default=None, ge=0, le=1440)

    @field_validator("summary", mode="before")
    @classmethod
    def _clean_summary(cls, v: Any) -> Any:
        return _strip_optional_text(v, max_length=10000)

    @field_validator("outcome", mode="before")
    @classmethod
    def _clean_outcome(cls, v: Any) -> Any:
        return _strip_optional_text(v, max_length=120)

    @field_validator("occurred_at")
    @classmethod
    def _check_occurred_at(cls, v: datetime | None) -> datetime | None:
        return None if v is None else validate_occurred_at(v)


class ActivityUpdate(Crm2CRequest):
    activity_type: ActivityType | None = None
    subject: ActivitySubject | None = None
    summary: str | None = Field(default=None, max_length=10000)
    outcome: str | None = Field(default=None, max_length=120)
    occurred_at: datetime | None = None
    duration_minutes: int | None = Field(default=None, ge=0, le=1440)
    expected_version: int = Field(ge=1)

    @field_validator("activity_type", "subject", "occurred_at", "expected_version", mode="before")
    @classmethod
    def _non_null_required(cls, v: Any) -> Any:
        return _reject_explicit_null(v)

    @field_validator("summary", mode="before")
    @classmethod
    def _clean_summary(cls, v: Any) -> Any:
        return _strip_optional_text(v, max_length=10000)

    @field_validator("outcome", mode="before")
    @classmethod
    def _clean_outcome(cls, v: Any) -> Any:
        return _strip_optional_text(v, max_length=120)

    @field_validator("occurred_at")
    @classmethod
    def _check_occurred_at(cls, v: datetime | None) -> datetime | None:
        return None if v is None else validate_occurred_at(v)


class ActivityRead(BaseSchema):
    id: UUID
    tenant_id: UUID
    lead_id: UUID | None
    account_id: UUID | None
    contact_id: UUID | None
    deal_id: UUID | None
    actor_membership_id: UUID | None
    activity_type: str
    subject: str
    summary: str | None
    outcome: str | None
    occurred_at: datetime
    duration_minutes: int | None
    version: int
    parent: CrmParentSummaryRead | None = None
    created_at: datetime
    updated_at: datetime


TaskTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class TaskCreate(Crm2CRequest):
    entity_type: CrmEntityType | None = None
    entity_id: UUID | None = None
    title: TaskTitle
    description: str | None = Field(default=None, max_length=10000)
    status: Literal[TaskStatus.OPEN, TaskStatus.IN_PROGRESS] = TaskStatus.OPEN
    priority: TaskPriority = TaskPriority.MEDIUM
    due_at: datetime | None = None
    assigned_to_membership_id: UUID | None = None

    @field_validator("description", mode="before")
    @classmethod
    def _clean_description(cls, v: Any) -> Any:
        return _strip_optional_text(v, max_length=10000)

    @field_validator("due_at")
    @classmethod
    def _check_due_at(cls, v: datetime | None) -> datetime | None:
        return None if v is None else validate_tz_aware_datetime(v)

    @model_validator(mode="after")
    def _validate_parent_pair(self) -> "TaskCreate":
        if (self.entity_type is None) != (self.entity_id is None):
            raise ValueError(
                "entity_type and entity_id must either both be provided or both be omitted."
            )
        return self


class TaskUpdate(Crm2CRequest):
    title: TaskTitle | None = None
    description: str | None = Field(default=None, max_length=10000)
    status: Literal[TaskStatus.OPEN, TaskStatus.IN_PROGRESS, TaskStatus.CANCELLED] | None = None
    priority: TaskPriority | None = None
    due_at: datetime | None = None
    assigned_to_membership_id: UUID | None = None
    expected_version: int = Field(ge=1)

    @field_validator("title", "status", "priority", "expected_version", mode="before")
    @classmethod
    def _non_null_required(cls, v: Any) -> Any:
        return _reject_explicit_null(v)

    @field_validator("description", mode="before")
    @classmethod
    def _clean_description(cls, v: Any) -> Any:
        return _strip_optional_text(v, max_length=10000)

    @field_validator("due_at")
    @classmethod
    def _check_due_at(cls, v: datetime | None) -> datetime | None:
        return None if v is None else validate_tz_aware_datetime(v)


class TaskActionRequest(Crm2CRequest):
    expected_version: int = Field(ge=1)


class TaskRead(BaseSchema):
    id: UUID
    tenant_id: UUID
    lead_id: UUID | None
    account_id: UUID | None
    contact_id: UUID | None
    deal_id: UUID | None
    assigned_to_membership_id: UUID | None
    created_by_membership_id: UUID | None
    completed_by_membership_id: UUID | None
    title: str
    description: str | None
    status: str
    priority: str
    due_at: datetime | None
    completed_at: datetime | None
    is_overdue: bool = False
    version: int
    parent: CrmParentSummaryRead | None = None
    created_at: datetime
    updated_at: datetime


class TimelineEntryRead(BaseSchema):
    kind: Literal["activity", "note", "task"]
    event_at: datetime
    activity: ActivityRead | None = None
    note: NoteRead | None = None
    task: TaskRead | None = None
