"""SQLAlchemy 2.x models for organizations, settings, and branches."""

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
    Uuid,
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


class OrganizationStatus(StrEnum):
    """Lifecycle states for a tenant organization."""

    ACTIVE = "active"
    SUSPENDED = "suspended"
    ARCHIVED = "archived"


class Organization(Base, UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, SoftDeleteMixin):
    """Top-level tenant organization entity."""

    __tablename__ = "organizations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'suspended', 'archived')",
            name="status_valid",
        ),
        Index("ix_organizations_status", "status"),
        Index(
            "uq_organizations_slug",
            "slug",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
    )

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=OrganizationStatus.ACTIVE.value,
    )
    industry: Mapped[str | None] = mapped_column(String(80), nullable=True)


class OrganizationSetting(
    Base,
    UUIDPrimaryKeyMixin,
    TenantScopedMixin,
    TimestampMixin,
    AuditUserMixin,
):
    """Tenant-scoped localization, feature flags, and security configuration."""

    __tablename__ = "organization_settings"
    __table_args__ = (
        UniqueConstraint("tenant_id", name="uq_organization_settings_tenant_id"),
        CheckConstraint(
            "default_over_receipt_tolerance_pct >= 0 AND default_over_receipt_tolerance_pct <= 100",
            name="default_over_receipt_tolerance_range",
        ),
        CheckConstraint(
            "gl_functional_currency IS NULL OR "
            "(length(gl_functional_currency) = 3 "
            "AND gl_functional_currency = upper(gl_functional_currency))",
            name="gl_functional_currency_iso",
        ),
        CheckConstraint(
            "fiscal_year_start_month >= 1 AND fiscal_year_start_month <= 12",
            name="fiscal_year_start_month_range",
        ),
        CheckConstraint("accounting_basis = 'accrual'", name="accounting_basis_accrual_only"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    default_currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    locale: Mapped[str] = mapped_column(String(16), nullable=False, default="en-US")
    date_format: Mapped[str] = mapped_column(String(32), nullable=False, default="YYYY-MM-DD")
    feature_flags: Mapped[dict[str, object]] = mapped_column(
        JSONBType,
        nullable=False,
        default=dict,
    )
    security_settings: Mapped[dict[str, object]] = mapped_column(
        JSONBType,
        nullable=False,
        default=dict,
    )
    allow_negative_stock: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allow_self_approval_procurement: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    default_over_receipt_tolerance_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00")
    )
    gl_functional_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    gl_initialized_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    gl_posting_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allow_self_posting_journal: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    fiscal_year_start_month: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    accounting_basis: Mapped[str] = mapped_column(String(16), nullable=False, default="accrual")


class Branch(
    Base,
    UUIDPrimaryKeyMixin,
    TenantScopedMixin,
    TimestampMixin,
    AuditUserMixin,
    SoftDeleteMixin,
):
    """Physical or logical branch/location belonging to an organization."""

    __tablename__ = "branches"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_branches_tenant_id_id"),
        Index(
            "uq_branches_tenant_code",
            "tenant_id",
            "code",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index("ix_branches_tenant_active", "tenant_id", "is_active"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    is_headquarters: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    address: Mapped[dict[str, object]] = mapped_column(JSONBType, nullable=False, default=dict)
