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
