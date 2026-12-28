"""SQLAlchemy 2.x models for organizations, settings, and branches."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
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
        CheckConstraint(
            "gstin IS NULL OR length(gstin) = 15",
            name="org_settings_gstin_len",
        ),
        CheckConstraint(
            "gst_state_code IS NULL OR length(gst_state_code) = 2",
            name="org_settings_gst_state_len",
        ),
        CheckConstraint(
            "einvoice_applicability IN ('unknown', 'applicable', 'not_applicable')",
            name="org_settings_einvoice_applicability_valid",
        ),
        CheckConstraint(
            "invoice_rounding_mode IN ('none', 'rupee_nearest')",
            name="org_settings_invoice_rounding_mode_valid",
        ),
        CheckConstraint(
            "length(default_invoice_series_prefix) BETWEEN 1 AND 4",
            name="org_settings_default_inv_prefix_len",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "ar_control_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_org_settings_tenant_ar_ctrl_acct",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "default_sales_revenue_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_org_settings_tenant_sales_rev_acct",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "default_service_revenue_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_org_settings_tenant_svc_rev_acct",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "sales_contra_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_org_settings_tenant_sales_contra_acct",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "round_off_income_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_org_settings_tenant_round_inc_acct",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "round_off_expense_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_org_settings_tenant_round_exp_acct",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "(inventory_gl_enabled = false) OR "
            "(inventory_gl_cutover_date IS NOT NULL AND inventory_gl_cutover_at IS NOT NULL)",
            name="org_settings_inv_gl_cutover_consistent",
        ),
        CheckConstraint(
            "(inventory_gl_enabled = false) OR (allow_negative_stock = false)",
            name="org_settings_inv_gl_no_negative_stock",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "inventory_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_org_settings_tenant_inv_acct",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "inventory_in_transit_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_org_settings_tenant_inv_transit_acct",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "inventory_adjustment_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_org_settings_tenant_inv_adj_acct",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "grni_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_org_settings_tenant_grni_acct",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "ppv_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_org_settings_tenant_ppv_acct",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "ap_price_variance_tolerance_pct >= 0 AND ap_price_variance_tolerance_pct <= 100",
            name="org_settings_ap_price_var_tol_range",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "opening_balance_equity_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_org_settings_tenant_obe_acct",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "ap_control_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_org_settings_tenant_ap_ctrl_acct",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "blocked_itc_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_org_settings_tenant_blocked_itc_acct",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "rcm_output_cgst_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_org_settings_tenant_rcm_cgst_acct",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "rcm_output_sgst_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_org_settings_tenant_rcm_sgst_acct",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "rcm_output_igst_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_org_settings_tenant_rcm_igst_acct",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "supplier_payments_default_advance_account_id"],
            ["fin_accounts.tenant_id", "fin_accounts.id"],
            name="fk_org_settings_tenant_sup_pay_adv_acct",
            ondelete="RESTRICT",
        ),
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
    gst_registered: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_composition_scheme: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    gst_state_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    annual_turnover_over_5cr: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    einvoice_applicability: Mapped[str] = mapped_column(
        String(24), nullable=False, default="unknown"
    )
    tax_inclusive_pricing_default: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    invoice_rounding_mode: Mapped[str] = mapped_column(String(24), nullable=False, default="none")
    allow_self_issue_invoice: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    default_invoice_series_prefix: Mapped[str] = mapped_column(
        String(4), nullable=False, default="INV"
    )
    ar_control_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    default_sales_revenue_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    default_service_revenue_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    sales_contra_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    round_off_income_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    round_off_expense_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    # Phase 3D-2a Inventory-to-GL cutover & account overrides (A8: 2a-only)
    inventory_gl_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    inventory_gl_cutover_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    inventory_gl_cutover_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    inventory_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    inventory_in_transit_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    inventory_adjustment_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    grni_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    ppv_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    opening_balance_equity_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    # Phase 3D-2b AP & Purchase GST settings (deferred from 0019 per A8)
    ap_allow_self_issue_bill: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ap_price_variance_tolerance_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00")
    )
    ap_control_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    blocked_itc_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    rcm_output_cgst_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    rcm_output_sgst_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    rcm_output_igst_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    # Phase 3D-3a Customer Receipts settings (independent release gate; default OFF)
    receipts_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    receipts_activated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    receipts_default_advance_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    receipts_allow_self_post: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Phase 3D-3b Supplier Payments settings (independent release gate; default OFF)
    supplier_payments_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    supplier_payments_activated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    supplier_payments_default_advance_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    supplier_payments_allow_self_post: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )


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
    gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    state_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    billing_address: Mapped[dict[str, object] | None] = mapped_column(JSONBType, nullable=True)
