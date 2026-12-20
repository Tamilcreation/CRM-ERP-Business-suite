"""SQLAlchemy 2.x models for Sub-Phase 2A CRM entities."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import (
    AuditUserMixin,
    Base,
    JSONBType,
    SoftDeleteMixin,
    TenantScopedMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class LeadStatus(StrEnum):
    """Lifecycle states for a CRM lead."""

    NEW = "new"
    CONTACTED = "contacted"
    QUALIFIED = "qualified"
    UNQUALIFIED = "unqualified"
    CONVERTED = "converted"


class AccountStatus(StrEnum):
    """Lifecycle states for a CRM account."""

    ACTIVE = "active"
    INACTIVE = "inactive"


class CrmEntityType(StrEnum):
    """Supported CRM parent record types for activities, tasks, and notes."""

    LEAD = "lead"
    ACCOUNT = "account"
    CONTACT = "contact"
    DEAL = "deal"


class ActivityType(StrEnum):
    """Supported CRM activity log channels."""

    CALL = "call"
    EMAIL = "email"
    MEETING = "meeting"
    DEMO = "demo"
    LOG = "log"


class TaskStatus(StrEnum):
    """Lifecycle states for a CRM task."""

    OPEN = "open"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class TaskPriority(StrEnum):
    """Priority levels for a CRM task."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


class CrmLeadSource(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Tenant-scoped acquisition channel for leads."""

    __tablename__ = "crm_lead_sources"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_crm_lead_sources_tenant_id_id"),
        Index(
            "uq_crm_lead_sources_tenant_code",
            "tenant_id",
            "code",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class CrmAccount(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Tenant-scoped B2B/B2C company or organization account."""

    __tablename__ = "crm_accounts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_crm_accounts_tenant_id_id"),
        CheckConstraint("status IN ('active', 'inactive')", name="status_valid"),
        CheckConstraint(
            "annual_revenue IS NULL OR annual_revenue >= 0",
            name="annual_revenue_non_negative",
        ),
        CheckConstraint(
            "tax_registration_type IS NULL OR tax_registration_type IN "
            "('registered', 'unregistered', 'composition', 'sez', 'overseas')",
            name="tax_registration_type_valid",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "owner_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_crm_accounts_tenant_owner_membership",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "branch_id"],
            ["branches.tenant_id", "branches.id"],
            name="fk_crm_accounts_tenant_branch",
            ondelete="RESTRICT",
        ),
        Index("ix_crm_accounts_tenant_owner", "tenant_id", "owner_membership_id"),
        Index(
            "uq_crm_accounts_tenant_lower_name",
            "tenant_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    owner_membership_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    branch_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    industry: Mapped[str | None] = mapped_column(String(80), nullable=True)
    website: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    billing_address: Mapped[dict[str, Any]] = mapped_column(JSONBType, nullable=False, default=dict)
    annual_revenue: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=AccountStatus.ACTIVE.value
    )
    tax_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tax_registration_type: Mapped[str | None] = mapped_column(String(24), nullable=True)
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    state_code: Mapped[str | None] = mapped_column(String(16), nullable=True)


class CrmContact(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Tenant-scoped individual contact optionally linked to a CRM account."""

    __tablename__ = "crm_contacts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_crm_contacts_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_crm_contacts_tenant_account",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "owner_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_crm_contacts_tenant_owner_membership",
            ondelete="RESTRICT",
        ),
        Index("ix_crm_contacts_tenant_account", "tenant_id", "account_id"),
        Index("ix_crm_contacts_tenant_owner", "tenant_id", "owner_membership_id"),
        Index(
            "uq_crm_contacts_tenant_lower_email",
            "tenant_id",
            text("lower(email)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL AND email IS NOT NULL"),
            sqlite_where=text("deleted_at IS NULL AND email IS NOT NULL"),
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    account_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    owner_membership_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    first_name: Mapped[str] = mapped_column(String(80), nullable=False)
    last_name: Mapped[str] = mapped_column(String(80), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    job_title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class CrmLead(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Tenant-scoped inbound or outbound sales prospect."""

    __tablename__ = "crm_leads"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_crm_leads_tenant_id_id"),
        CheckConstraint(
            "status IN ('new', 'contacted', 'qualified', 'unqualified', 'converted')",
            name="status_valid",
        ),
        CheckConstraint(
            "estimated_value IS NULL OR estimated_value >= 0",
            name="estimated_value_non_negative",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "source_id"],
            ["crm_lead_sources.tenant_id", "crm_lead_sources.id"],
            name="fk_crm_leads_tenant_source",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "owner_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_crm_leads_tenant_owner_membership",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "branch_id"],
            ["branches.tenant_id", "branches.id"],
            name="fk_crm_leads_tenant_branch",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "converted_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_crm_leads_tenant_converted_by_membership",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "converted_account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_crm_leads_tenant_converted_account",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "converted_contact_id"],
            ["crm_contacts.tenant_id", "crm_contacts.id"],
            name="fk_crm_leads_tenant_converted_contact",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "converted_deal_id"],
            ["crm_deals.tenant_id", "crm_deals.id"],
            name="fk_crm_leads_tenant_converted_deal",
            ondelete="RESTRICT",
        ),
        Index("ix_crm_leads_tenant_status", "tenant_id", "status"),
        Index("ix_crm_leads_tenant_owner", "tenant_id", "owner_membership_id"),
        Index("ix_crm_leads_tenant_lower_email", "tenant_id", text("lower(email)")),
        Index(
            "ix_crm_leads_tenant_converted_deal",
            "tenant_id",
            "converted_deal_id",
            postgresql_where=text("converted_deal_id IS NOT NULL"),
            sqlite_where=text("converted_deal_id IS NOT NULL"),
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    owner_membership_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    branch_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    first_name: Mapped[str] = mapped_column(String(80), nullable=False)
    last_name: Mapped[str] = mapped_column(String(80), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    company_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    job_title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default=LeadStatus.NEW.value)
    estimated_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    disqualification_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    converted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    converted_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    converted_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    converted_contact_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    converted_deal_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )


class CrmTag(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Tenant-scoped CRM classification tag."""

    __tablename__ = "crm_tags"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_crm_tags_tenant_id_id"),
        Index(
            "uq_crm_tags_tenant_lower_name",
            "tenant_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(48), nullable=False)
    color: Mapped[str] = mapped_column(String(24), nullable=False, default="slate")


class CrmLeadTag(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Composite-FK join table linking crm_leads and crm_tags."""

    __tablename__ = "crm_lead_tags"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "lead_id", "tag_id", name="uq_crm_lead_tags_tenant_lead_id_tag"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "lead_id"],
            ["crm_leads.tenant_id", "crm_leads.id"],
            name="fk_crm_lead_tags_tenant_lead_id",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "tag_id"],
            ["crm_tags.tenant_id", "crm_tags.id"],
            name="fk_crm_lead_tags_tenant_tag",
            ondelete="CASCADE",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    tag_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CrmAccountTag(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Composite-FK join table linking crm_accounts and crm_tags."""

    __tablename__ = "crm_account_tags"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "account_id", "tag_id", name="uq_crm_account_tags_tenant_account_id_tag"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_crm_account_tags_tenant_account_id",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "tag_id"],
            ["crm_tags.tenant_id", "crm_tags.id"],
            name="fk_crm_account_tags_tenant_tag",
            ondelete="CASCADE",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    account_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    tag_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CrmContactTag(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Composite-FK join table linking crm_contacts and crm_tags."""

    __tablename__ = "crm_contact_tags"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "contact_id", "tag_id", name="uq_crm_contact_tags_tenant_contact_id_tag"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "contact_id"],
            ["crm_contacts.tenant_id", "crm_contacts.id"],
            name="fk_crm_contact_tags_tenant_contact_id",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "tag_id"],
            ["crm_tags.tenant_id", "crm_tags.id"],
            name="fk_crm_contact_tags_tenant_tag",
            ondelete="CASCADE",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    contact_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    tag_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CrmPipeline(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Tenant-scoped sales pipeline containing ordered opportunity stages."""

    __tablename__ = "crm_pipelines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_crm_pipelines_tenant_id_id"),
        Index(
            "uq_crm_pipelines_tenant_lower_name",
            "tenant_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_crm_pipelines_tenant_default",
            "tenant_id",
            unique=True,
            postgresql_where=text("is_default = true AND deleted_at IS NULL"),
            sqlite_where=text("is_default = true AND deleted_at IS NULL"),
        ),
        Index(
            "ix_crm_pipelines_tenant_active",
            "tenant_id",
            "is_active",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class CrmPipelineStage(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Ordered stage within a tenant CRM pipeline."""

    __tablename__ = "crm_pipeline_stages"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_crm_pipeline_stages_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "pipeline_id",
            "id",
            name="uq_crm_pipeline_stages_tenant_pipeline_id",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "pipeline_id"],
            ["crm_pipelines.tenant_id", "crm_pipelines.id"],
            name="fk_crm_pipeline_stages_tenant_pipeline",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "probability_pct >= 0 AND probability_pct <= 100",
            name="probability_range",
        ),
        CheckConstraint("NOT is_won OR is_closed", name="won_implies_closed"),
        CheckConstraint("position >= 0", name="position_non_negative"),
        Index(
            "uq_crm_pipeline_stages_tenant_pipeline_slug",
            "tenant_id",
            "pipeline_id",
            "slug",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_crm_pipeline_stages_tenant_pipeline_lower_name",
            "tenant_id",
            "pipeline_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_crm_pipeline_stages_tenant_pipeline_position",
            "tenant_id",
            "pipeline_id",
            "position",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_crm_pipeline_stages_tenant_pipeline_closed",
            "tenant_id",
            "pipeline_id",
            "is_closed",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    pipeline_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    slug: Mapped[str] = mapped_column(String(40), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    probability_pct: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    is_closed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_won: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    color: Mapped[str] = mapped_column(String(24), nullable=False, default="slate")


class CrmDeal(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Tenant-scoped CRM opportunity / deal tracked inside a pipeline stage."""

    __tablename__ = "crm_deals"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_crm_deals_tenant_id_id"),
        CheckConstraint("amount >= 0", name="amount_non_negative"),
        CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="currency_iso",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("kanban_rank > 0", name="kanban_rank_positive"),
        ForeignKeyConstraint(
            ["tenant_id", "pipeline_id"],
            ["crm_pipelines.tenant_id", "crm_pipelines.id"],
            name="fk_crm_deals_tenant_pipeline",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "pipeline_id", "stage_id"],
            [
                "crm_pipeline_stages.tenant_id",
                "crm_pipeline_stages.pipeline_id",
                "crm_pipeline_stages.id",
            ],
            name="fk_crm_deals_tenant_pipeline_stage",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_crm_deals_tenant_account",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "primary_contact_id"],
            ["crm_contacts.tenant_id", "crm_contacts.id"],
            name="fk_crm_deals_tenant_primary_contact",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "owner_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_crm_deals_tenant_owner_membership",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "branch_id"],
            ["branches.tenant_id", "branches.id"],
            name="fk_crm_deals_tenant_branch",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_crm_deals_tenant_kanban",
            "tenant_id",
            "pipeline_id",
            "stage_id",
            "kanban_rank",
            "id",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_crm_deals_tenant_owner",
            "tenant_id",
            "owner_membership_id",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_crm_deals_tenant_account",
            "tenant_id",
            "account_id",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_crm_deals_tenant_contact",
            "tenant_id",
            "primary_contact_id",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_crm_deals_tenant_closed",
            "tenant_id",
            "closed_at",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_crm_deals_tenant_expected_close",
            "tenant_id",
            "expected_close_date",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    pipeline_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    stage_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    account_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    primary_contact_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    owner_membership_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    branch_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    expected_close_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    win_loss_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    kanban_rank: Mapped[Decimal] = mapped_column(
        Numeric(20, 10), nullable=False, default=Decimal("1000.0")
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class CrmDealTag(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """Composite-FK join table linking crm_deals and crm_tags."""

    __tablename__ = "crm_deal_tags"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "deal_id", "tag_id", name="uq_crm_deal_tags_tenant_deal_id_tag"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "deal_id"],
            ["crm_deals.tenant_id", "crm_deals.id"],
            name="fk_crm_deal_tags_tenant_deal_id",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "tag_id"],
            ["crm_tags.tenant_id", "crm_tags.id"],
            name="fk_crm_deal_tags_tenant_tag",
            ondelete="CASCADE",
        ),
        Index("ix_crm_deal_tags_tenant_tag", "tenant_id", "tag_id"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    deal_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    tag_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CrmActivity(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Tenant-scoped interaction log attached to one visible CRM parent record."""

    __tablename__ = "crm_activities"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_crm_activities_tenant_id_id"),
        CheckConstraint(
            "(CASE WHEN lead_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN account_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN contact_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN deal_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
            name="single_parent",
        ),
        CheckConstraint(
            "activity_type IN ('call', 'email', 'meeting', 'demo', 'log')",
            name="type_valid",
        ),
        CheckConstraint(
            "duration_minutes IS NULL OR (duration_minutes >= 0 AND duration_minutes <= 1440)",
            name="duration_range",
        ),
        CheckConstraint(
            "summary IS NULL OR length(summary) <= 10000",
            name="summary_len",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        ForeignKeyConstraint(
            ["tenant_id", "lead_id"],
            ["crm_leads.tenant_id", "crm_leads.id"],
            name="fk_crm_activities_tenant_lead",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_crm_activities_tenant_account",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "contact_id"],
            ["crm_contacts.tenant_id", "crm_contacts.id"],
            name="fk_crm_activities_tenant_contact",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "deal_id"],
            ["crm_deals.tenant_id", "crm_deals.id"],
            name="fk_crm_activities_tenant_deal",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "actor_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_crm_activities_tenant_actor_membership",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_crm_activities_tenant_occurred",
            "tenant_id",
            "occurred_at",
            "created_at",
            "id",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_crm_activities_tenant_lead",
            "tenant_id",
            "lead_id",
            "occurred_at",
            postgresql_where=text("deleted_at IS NULL AND lead_id IS NOT NULL"),
            sqlite_where=text("deleted_at IS NULL AND lead_id IS NOT NULL"),
        ),
        Index(
            "ix_crm_activities_tenant_account",
            "tenant_id",
            "account_id",
            "occurred_at",
            postgresql_where=text("deleted_at IS NULL AND account_id IS NOT NULL"),
            sqlite_where=text("deleted_at IS NULL AND account_id IS NOT NULL"),
        ),
        Index(
            "ix_crm_activities_tenant_contact",
            "tenant_id",
            "contact_id",
            "occurred_at",
            postgresql_where=text("deleted_at IS NULL AND contact_id IS NOT NULL"),
            sqlite_where=text("deleted_at IS NULL AND contact_id IS NOT NULL"),
        ),
        Index(
            "ix_crm_activities_tenant_deal",
            "tenant_id",
            "deal_id",
            "occurred_at",
            postgresql_where=text("deleted_at IS NULL AND deal_id IS NOT NULL"),
            sqlite_where=text("deleted_at IS NULL AND deal_id IS NOT NULL"),
        ),
        Index(
            "ix_crm_activities_tenant_actor",
            "tenant_id",
            "actor_membership_id",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    lead_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    account_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    contact_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    deal_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    actor_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    activity_type: Mapped[str] = mapped_column(String(24), nullable=False)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(120), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class CrmTask(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Tenant-scoped CRM follow-up task with optional parent link."""

    __tablename__ = "crm_tasks"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_crm_tasks_tenant_id_id"),
        CheckConstraint(
            "(CASE WHEN lead_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN account_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN contact_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN deal_id IS NOT NULL THEN 1 ELSE 0 END) <= 1",
            name="max_one_parent",
        ),
        CheckConstraint(
            "status IN ('open', 'in_progress', 'completed', 'cancelled')",
            name="status_valid",
        ),
        CheckConstraint(
            "priority IN ('low', 'medium', 'high', 'urgent')",
            name="priority_valid",
        ),
        CheckConstraint(
            "(status = 'completed' AND completed_at IS NOT NULL) "
            "OR (status <> 'completed' AND completed_at IS NULL)",
            name="completed_consistency",
        ),
        CheckConstraint(
            "description IS NULL OR length(description) <= 10000",
            name="description_len",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        ForeignKeyConstraint(
            ["tenant_id", "lead_id"],
            ["crm_leads.tenant_id", "crm_leads.id"],
            name="fk_crm_tasks_tenant_lead",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_crm_tasks_tenant_account",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "contact_id"],
            ["crm_contacts.tenant_id", "crm_contacts.id"],
            name="fk_crm_tasks_tenant_contact",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "deal_id"],
            ["crm_deals.tenant_id", "crm_deals.id"],
            name="fk_crm_tasks_tenant_deal",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "assigned_to_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_crm_tasks_tenant_assignee",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "created_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_crm_tasks_tenant_creator",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "completed_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_crm_tasks_tenant_completer",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_crm_tasks_tenant_assignee_status_due",
            "tenant_id",
            "assigned_to_membership_id",
            "status",
            "due_at",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_crm_tasks_tenant_status_due",
            "tenant_id",
            "status",
            "due_at",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_crm_tasks_tenant_lead",
            "tenant_id",
            "lead_id",
            "created_at",
            postgresql_where=text("deleted_at IS NULL AND lead_id IS NOT NULL"),
            sqlite_where=text("deleted_at IS NULL AND lead_id IS NOT NULL"),
        ),
        Index(
            "ix_crm_tasks_tenant_account",
            "tenant_id",
            "account_id",
            "created_at",
            postgresql_where=text("deleted_at IS NULL AND account_id IS NOT NULL"),
            sqlite_where=text("deleted_at IS NULL AND account_id IS NOT NULL"),
        ),
        Index(
            "ix_crm_tasks_tenant_contact",
            "tenant_id",
            "contact_id",
            "created_at",
            postgresql_where=text("deleted_at IS NULL AND contact_id IS NOT NULL"),
            sqlite_where=text("deleted_at IS NULL AND contact_id IS NOT NULL"),
        ),
        Index(
            "ix_crm_tasks_tenant_deal",
            "tenant_id",
            "deal_id",
            "created_at",
            postgresql_where=text("deleted_at IS NULL AND deal_id IS NOT NULL"),
            sqlite_where=text("deleted_at IS NULL AND deal_id IS NOT NULL"),
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    lead_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    account_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    contact_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    deal_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    assigned_to_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    created_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    completed_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=TaskStatus.OPEN.value
    )
    priority: Mapped[str] = mapped_column(
        String(16), nullable=False, default=TaskPriority.MEDIUM.value
    )
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class CrmNote(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin
):
    """Tenant-scoped collaboration note attached to one visible CRM parent record."""

    __tablename__ = "crm_notes"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_crm_notes_tenant_id_id"),
        CheckConstraint(
            "(CASE WHEN lead_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN account_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN contact_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN deal_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
            name="single_parent",
        ),
        CheckConstraint(
            "length(body) >= 1 AND length(body) <= 10000",
            name="body_len",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        ForeignKeyConstraint(
            ["tenant_id", "lead_id"],
            ["crm_leads.tenant_id", "crm_leads.id"],
            name="fk_crm_notes_tenant_lead",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_crm_notes_tenant_account",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "contact_id"],
            ["crm_contacts.tenant_id", "crm_contacts.id"],
            name="fk_crm_notes_tenant_contact",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "deal_id"],
            ["crm_deals.tenant_id", "crm_deals.id"],
            name="fk_crm_notes_tenant_deal",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "author_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_crm_notes_tenant_author",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_crm_notes_tenant_lead",
            "tenant_id",
            "lead_id",
            "created_at",
            postgresql_where=text("deleted_at IS NULL AND lead_id IS NOT NULL"),
            sqlite_where=text("deleted_at IS NULL AND lead_id IS NOT NULL"),
        ),
        Index(
            "ix_crm_notes_tenant_account",
            "tenant_id",
            "account_id",
            "created_at",
            postgresql_where=text("deleted_at IS NULL AND account_id IS NOT NULL"),
            sqlite_where=text("deleted_at IS NULL AND account_id IS NOT NULL"),
        ),
        Index(
            "ix_crm_notes_tenant_contact",
            "tenant_id",
            "contact_id",
            "created_at",
            postgresql_where=text("deleted_at IS NULL AND contact_id IS NOT NULL"),
            sqlite_where=text("deleted_at IS NULL AND contact_id IS NOT NULL"),
        ),
        Index(
            "ix_crm_notes_tenant_deal",
            "tenant_id",
            "deal_id",
            "created_at",
            postgresql_where=text("deleted_at IS NULL AND deal_id IS NOT NULL"),
            sqlite_where=text("deleted_at IS NULL AND deal_id IS NOT NULL"),
        ),
        Index(
            "ix_crm_notes_tenant_author",
            "tenant_id",
            "author_membership_id",
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    lead_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    account_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    contact_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    deal_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    author_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
