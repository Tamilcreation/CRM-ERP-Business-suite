"""Create Sub-Phase 2B CRM tables: crm_pipelines, crm_pipeline_stages, crm_deals, crm_deal_tags.

Also adds crm_leads.converted_deal_id + composite FK and seeds global CRM_2B_PERMISSIONS
into `permissions` (no tenant data is inserted inside this migration).

Revision ID: 20261211_0012
Revises: 20261211_0011
Create Date: 2026-12-11 22:30:00
"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.modules.rbac.catalog import CRM_2B_PERMISSIONS

revision: str = "20261211_0012"
down_revision: str | Sequence[str] | None = "20261211_0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CRM_2B_TABLES: tuple[str, ...] = (
    "crm_pipelines",
    "crm_pipeline_stages",
    "crm_deals",
    "crm_deal_tags",
)


def upgrade() -> None:
    """Create 2B pipeline/deal tables, composite FKs, partial uniqueness, and FORCE RLS."""
    conn = op.get_bind()

    # Preflight 1: verify parent (tenant_id, id) uniqueness across all referenced tenant tables
    for tbl in (
        "organization_memberships",
        "branches",
        "crm_accounts",
        "crm_contacts",
        "crm_tags",
    ):
        tbl_ref = sa.table(tbl, sa.column("tenant_id"), sa.column("id"))
        dup_subq = (
            sa.select(tbl_ref.c.tenant_id, tbl_ref.c.id)
            .group_by(tbl_ref.c.tenant_id, tbl_ref.c.id)
            .having(sa.func.count() > 1)
            .subquery()
        )
        dups = int(conn.execute(sa.select(sa.func.count()).select_from(dup_subq)).scalar_one())
        if dups > 0:
            raise RuntimeError(f"Preflight failed: {dups} duplicate (tenant_id, id) in {tbl}.")

    # Preflight 2: confirm crm_leads.converted_deal_id does not already exist
    existing_col = conn.execute(
        sa.text(
            """
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'crm_leads'
              AND column_name = 'converted_deal_id'
            """
        )
    ).first()
    if existing_col is not None:
        raise RuntimeError("Preflight failed: crm_leads.converted_deal_id already exists.")

    # Seed global immutable 2B permission catalog (app_runtime cannot INSERT permissions)
    for spec in CRM_2B_PERMISSIONS:
        conn.execute(
            sa.text(
                """
                INSERT INTO permissions (id, code, module, resource, action, description)
                VALUES (:id, :code, :module, :resource, :action, :description)
                ON CONFLICT (code) DO NOTHING
                """
            ),
            {
                "id": uuid.uuid5(uuid.NAMESPACE_DNS, f"business-suite.perm.{spec.code}"),
                "code": spec.code,
                "module": spec.module,
                "resource": spec.resource,
                "action": spec.action,
                "description": spec.description,
            },
        )

    # 1. crm_pipelines
    op.create_table(
        "crm_pipelines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_crm_pipelines_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_crm_pipelines")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_crm_pipelines_tenant_id_id"),
    )
    op.create_index(op.f("ix_crm_pipelines_tenant_id"), "crm_pipelines", ["tenant_id"])
    op.create_index(
        "uq_crm_pipelines_tenant_lower_name",
        "crm_pipelines",
        ["tenant_id", sa.text("lower(name)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "uq_crm_pipelines_tenant_default",
        "crm_pipelines",
        ["tenant_id"],
        unique=True,
        postgresql_where=sa.text("is_default = true AND deleted_at IS NULL"),
    )
    op.create_index(
        "ix_crm_pipelines_tenant_active",
        "crm_pipelines",
        ["tenant_id", "is_active"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 2. crm_pipeline_stages
    op.create_table(
        "crm_pipeline_stages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("pipeline_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("slug", sa.String(length=40), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("probability_pct", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("is_closed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_won", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("color", sa.String(length=24), nullable=False, server_default="slate"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "probability_pct >= 0 AND probability_pct <= 100",
            name="probability_range",
        ),
        sa.CheckConstraint("NOT is_won OR is_closed", name="won_implies_closed"),
        sa.CheckConstraint("position >= 0", name="position_non_negative"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_crm_pipeline_stages_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "pipeline_id"],
            ["crm_pipelines.tenant_id", "crm_pipelines.id"],
            name="fk_crm_pipeline_stages_tenant_pipeline",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_crm_pipeline_stages")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_crm_pipeline_stages_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "pipeline_id",
            "id",
            name="uq_crm_pipeline_stages_tenant_pipeline_id",
        ),
    )
    op.create_index(
        op.f("ix_crm_pipeline_stages_tenant_id"), "crm_pipeline_stages", ["tenant_id"]
    )
    op.create_index(
        "uq_crm_pipeline_stages_tenant_pipeline_slug",
        "crm_pipeline_stages",
        ["tenant_id", "pipeline_id", "slug"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "uq_crm_pipeline_stages_tenant_pipeline_lower_name",
        "crm_pipeline_stages",
        ["tenant_id", "pipeline_id", sa.text("lower(name)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "uq_crm_pipeline_stages_tenant_pipeline_position",
        "crm_pipeline_stages",
        ["tenant_id", "pipeline_id", "position"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_crm_pipeline_stages_tenant_pipeline_closed",
        "crm_pipeline_stages",
        ["tenant_id", "pipeline_id", "is_closed"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 3. crm_deals
    op.create_table(
        "crm_deals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("pipeline_id", sa.Uuid(), nullable=False),
        sa.Column("stage_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=True),
        sa.Column("primary_contact_id", sa.Uuid(), nullable=True),
        sa.Column("owner_membership_id", sa.Uuid(), nullable=True),
        sa.Column("branch_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column(
            "amount",
            sa.Numeric(precision=18, scale=2),
            nullable=False,
            server_default="0.00",
        ),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="USD"),
        sa.Column("expected_close_date", sa.Date(), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("win_loss_reason", sa.String(length=255), nullable=True),
        sa.Column(
            "kanban_rank",
            sa.Numeric(precision=20, scale=10),
            nullable=False,
            server_default="1000.0",
        ),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("amount >= 0", name="amount_non_negative"),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="currency_iso",
        ),
        sa.CheckConstraint("version >= 1", name="version_positive"),
        sa.CheckConstraint("kanban_rank > 0", name="kanban_rank_positive"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_crm_deals_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "pipeline_id"],
            ["crm_pipelines.tenant_id", "crm_pipelines.id"],
            name="fk_crm_deals_tenant_pipeline",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "pipeline_id", "stage_id"],
            [
                "crm_pipeline_stages.tenant_id",
                "crm_pipeline_stages.pipeline_id",
                "crm_pipeline_stages.id",
            ],
            name="fk_crm_deals_tenant_pipeline_stage",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_crm_deals_tenant_account",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "primary_contact_id"],
            ["crm_contacts.tenant_id", "crm_contacts.id"],
            name="fk_crm_deals_tenant_primary_contact",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "owner_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_crm_deals_tenant_owner_membership",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "branch_id"],
            ["branches.tenant_id", "branches.id"],
            name="fk_crm_deals_tenant_branch",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_crm_deals")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_crm_deals_tenant_id_id"),
    )
    op.create_index(op.f("ix_crm_deals_tenant_id"), "crm_deals", ["tenant_id"])
    op.create_index(
        "ix_crm_deals_tenant_kanban",
        "crm_deals",
        ["tenant_id", "pipeline_id", "stage_id", "kanban_rank", "id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_crm_deals_tenant_owner",
        "crm_deals",
        ["tenant_id", "owner_membership_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_crm_deals_tenant_account",
        "crm_deals",
        ["tenant_id", "account_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_crm_deals_tenant_contact",
        "crm_deals",
        ["tenant_id", "primary_contact_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_crm_deals_tenant_closed",
        "crm_deals",
        ["tenant_id", "closed_at"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_crm_deals_tenant_expected_close",
        "crm_deals",
        ["tenant_id", "expected_close_date"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 4. crm_deal_tags
    op.create_table(
        "crm_deal_tags",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("deal_id", sa.Uuid(), nullable=False),
        sa.Column("tag_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_crm_deal_tags_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "deal_id"],
            ["crm_deals.tenant_id", "crm_deals.id"],
            name="fk_crm_deal_tags_tenant_deal_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "tag_id"],
            ["crm_tags.tenant_id", "crm_tags.id"],
            name="fk_crm_deal_tags_tenant_tag",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_crm_deal_tags")),
        sa.UniqueConstraint(
            "tenant_id",
            "deal_id",
            "tag_id",
            name="uq_crm_deal_tags_tenant_deal_id_tag",
        ),
    )
    op.create_index(op.f("ix_crm_deal_tags_tenant_id"), "crm_deal_tags", ["tenant_id"])
    op.create_index("ix_crm_deal_tags_tenant_tag", "crm_deal_tags", ["tenant_id", "tag_id"])

    # 5. crm_leads.converted_deal_id + composite FK
    op.add_column("crm_leads", sa.Column("converted_deal_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_crm_leads_tenant_converted_deal",
        "crm_leads",
        "crm_deals",
        ["tenant_id", "converted_deal_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_crm_leads_tenant_converted_deal",
        "crm_leads",
        ["tenant_id", "converted_deal_id"],
        postgresql_where=sa.text("converted_deal_id IS NOT NULL"),
    )

    # 6. Enable & FORCE RLS + app_runtime privileges on all new 2B tables ONLY
    for tbl in _CRM_2B_TABLES:
        op.execute(
            f"""
            ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;
            ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;
            CREATE POLICY {tbl}_tenant_isolation ON {tbl}
                USING (tenant_id = current_app_tenant_id())
                WITH CHECK (tenant_id = current_app_tenant_id());
            GRANT SELECT, INSERT, UPDATE, DELETE ON {tbl} TO app_runtime;
            """
        )


def downgrade() -> None:
    """Drop crm_leads.converted_deal_id and 2B CRM tables, indexes, and RLS policies."""
    op.drop_index("ix_crm_leads_tenant_converted_deal", table_name="crm_leads")
    op.drop_constraint("fk_crm_leads_tenant_converted_deal", "crm_leads", type_="foreignkey")
    op.drop_column("crm_leads", "converted_deal_id")

    for tbl in reversed(_CRM_2B_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")

    op.drop_index("ix_crm_deal_tags_tenant_tag", table_name="crm_deal_tags")
    op.drop_index(op.f("ix_crm_deal_tags_tenant_id"), table_name="crm_deal_tags")
    op.drop_table("crm_deal_tags")

    op.drop_index("ix_crm_deals_tenant_expected_close", table_name="crm_deals")
    op.drop_index("ix_crm_deals_tenant_closed", table_name="crm_deals")
    op.drop_index("ix_crm_deals_tenant_contact", table_name="crm_deals")
    op.drop_index("ix_crm_deals_tenant_account", table_name="crm_deals")
    op.drop_index("ix_crm_deals_tenant_owner", table_name="crm_deals")
    op.drop_index("ix_crm_deals_tenant_kanban", table_name="crm_deals")
    op.drop_index(op.f("ix_crm_deals_tenant_id"), table_name="crm_deals")
    op.drop_table("crm_deals")

    op.drop_index("ix_crm_pipeline_stages_tenant_pipeline_closed", table_name="crm_pipeline_stages")
    op.drop_index(
        "uq_crm_pipeline_stages_tenant_pipeline_position", table_name="crm_pipeline_stages"
    )
    op.drop_index(
        "uq_crm_pipeline_stages_tenant_pipeline_lower_name", table_name="crm_pipeline_stages"
    )
    op.drop_index("uq_crm_pipeline_stages_tenant_pipeline_slug", table_name="crm_pipeline_stages")
    op.drop_index(op.f("ix_crm_pipeline_stages_tenant_id"), table_name="crm_pipeline_stages")
    op.drop_table("crm_pipeline_stages")

    op.drop_index("ix_crm_pipelines_tenant_active", table_name="crm_pipelines")
    op.drop_index("uq_crm_pipelines_tenant_default", table_name="crm_pipelines")
    op.drop_index("uq_crm_pipelines_tenant_lower_name", table_name="crm_pipelines")
    op.drop_index(op.f("ix_crm_pipelines_tenant_id"), table_name="crm_pipelines")
    op.drop_table("crm_pipelines")
