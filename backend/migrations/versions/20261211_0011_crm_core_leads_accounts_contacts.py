"""Create Sub-Phase 2A CRM tables with FORCE RLS, composite FKs, and partial uniqueness.

Tables: crm_lead_sources, crm_accounts, crm_contacts, crm_leads, crm_tags,
crm_lead_tags, crm_account_tags, crm_contact_tags.
Also adds composite (tenant_id, id) unique target on branches and seeds the global
CRM_2A_PERMISSIONS catalog rows into `permissions` (no tenant data is inserted).

Revision ID: 20261211_0011
Revises: 20261211_0010
Create Date: 2026-12-10 16:30:00
"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.modules.rbac.catalog import CRM_2A_PERMISSIONS
from sqlalchemy.dialects import postgresql

revision: str = "20261211_0011"
down_revision: str | Sequence[str] | None = "20261211_0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CRM_2A_TABLES: tuple[str, ...] = (
    "crm_lead_sources",
    "crm_accounts",
    "crm_contacts",
    "crm_leads",
    "crm_tags",
    "crm_lead_tags",
    "crm_account_tags",
    "crm_contact_tags",
)


def upgrade() -> None:
    """Create 2A CRM schema, composite FKs, partial unique indexes, and FORCE RLS."""
    conn = op.get_bind()

    # Preflight: ensure branches has no duplicate (tenant_id, id) pairs (guaranteed by PK, explicit check)
    dup_branches = int(
        conn.execute(
            sa.text(
                """
                SELECT COUNT(*) FROM (
                    SELECT tenant_id, id FROM branches GROUP BY tenant_id, id HAVING COUNT(*) > 1
                ) dup
                """
            )
        ).scalar_one()
    )
    if dup_branches > 0:
        raise RuntimeError(f"Preflight failed: {dup_branches} duplicate branches(tenant_id, id).")

    # Seed global immutable permission catalog entries for 2A (app_runtime cannot INSERT permissions)
    for spec in CRM_2A_PERMISSIONS:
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

    # Parent composite unique target on branches for composite FKs from crm_accounts / crm_leads
    op.create_unique_constraint("uq_branches_tenant_id_id", "branches", ["tenant_id", "id"])

    # 1. crm_lead_sources
    op.create_table(
        "crm_lead_sources",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("code", sa.String(length=40), nullable=False),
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
            name=op.f("fk_crm_lead_sources_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_crm_lead_sources")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_crm_lead_sources_tenant_id_id"),
    )
    op.create_index(op.f("ix_crm_lead_sources_tenant_id"), "crm_lead_sources", ["tenant_id"])
    op.create_index(
        "uq_crm_lead_sources_tenant_code",
        "crm_lead_sources",
        ["tenant_id", "code"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 2. crm_accounts
    op.create_table(
        "crm_accounts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("owner_membership_id", sa.Uuid(), nullable=True),
        sa.Column("branch_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("industry", sa.String(length=80), nullable=True),
        sa.Column("website", sa.String(length=255), nullable=True),
        sa.Column("phone", sa.String(length=40), nullable=True),
        sa.Column(
            "billing_address",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("annual_revenue", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="USD"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('active', 'inactive')", name="status_valid"),
        sa.CheckConstraint(
            "annual_revenue IS NULL OR annual_revenue >= 0",
            name="annual_revenue_non_negative",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_crm_accounts_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "owner_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_crm_accounts_tenant_owner_membership",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "branch_id"],
            ["branches.tenant_id", "branches.id"],
            name="fk_crm_accounts_tenant_branch",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_crm_accounts")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_crm_accounts_tenant_id_id"),
    )
    op.create_index(op.f("ix_crm_accounts_tenant_id"), "crm_accounts", ["tenant_id"])
    op.create_index(
        "ix_crm_accounts_tenant_owner",
        "crm_accounts",
        ["tenant_id", "owner_membership_id"],
    )
    op.create_index(
        "uq_crm_accounts_tenant_lower_name",
        "crm_accounts",
        ["tenant_id", sa.text("lower(name)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 3. crm_contacts
    op.create_table(
        "crm_contacts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=True),
        sa.Column("owner_membership_id", sa.Uuid(), nullable=True),
        sa.Column("first_name", sa.String(length=80), nullable=False),
        sa.Column("last_name", sa.String(length=80), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("phone", sa.String(length=40), nullable=True),
        sa.Column("job_title", sa.String(length=120), nullable=True),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.text("false")),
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
            name=op.f("fk_crm_contacts_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_crm_contacts_tenant_account",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "owner_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_crm_contacts_tenant_owner_membership",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_crm_contacts")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_crm_contacts_tenant_id_id"),
    )
    op.create_index(op.f("ix_crm_contacts_tenant_id"), "crm_contacts", ["tenant_id"])
    op.create_index(
        "ix_crm_contacts_tenant_account",
        "crm_contacts",
        ["tenant_id", "account_id"],
    )
    op.create_index(
        "ix_crm_contacts_tenant_owner",
        "crm_contacts",
        ["tenant_id", "owner_membership_id"],
    )
    op.create_index(
        "uq_crm_contacts_tenant_lower_email",
        "crm_contacts",
        ["tenant_id", sa.text("lower(email)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL AND email IS NOT NULL"),
    )

    # 4. crm_leads (converted_deal_id intentionally deferred to 2B migration 0012)
    op.create_table(
        "crm_leads",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("owner_membership_id", sa.Uuid(), nullable=True),
        sa.Column("branch_id", sa.Uuid(), nullable=True),
        sa.Column("first_name", sa.String(length=80), nullable=False),
        sa.Column("last_name", sa.String(length=80), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("phone", sa.String(length=40), nullable=True),
        sa.Column("company_name", sa.String(length=160), nullable=True),
        sa.Column("job_title", sa.String(length=120), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="new"),
        sa.Column("estimated_value", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="USD"),
        sa.Column("disqualification_reason", sa.String(length=255), nullable=True),
        sa.Column("converted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("converted_by_membership_id", sa.Uuid(), nullable=True),
        sa.Column("converted_account_id", sa.Uuid(), nullable=True),
        sa.Column("converted_contact_id", sa.Uuid(), nullable=True),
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
            "status IN ('new', 'contacted', 'qualified', 'unqualified', 'converted')",
            name="status_valid",
        ),
        sa.CheckConstraint(
            "estimated_value IS NULL OR estimated_value >= 0",
            name="estimated_value_non_negative",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_crm_leads_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id"],
            ["crm_lead_sources.tenant_id", "crm_lead_sources.id"],
            name="fk_crm_leads_tenant_source",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "owner_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_crm_leads_tenant_owner_membership",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "branch_id"],
            ["branches.tenant_id", "branches.id"],
            name="fk_crm_leads_tenant_branch",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "converted_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_crm_leads_tenant_converted_by_membership",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "converted_account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_crm_leads_tenant_converted_account",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "converted_contact_id"],
            ["crm_contacts.tenant_id", "crm_contacts.id"],
            name="fk_crm_leads_tenant_converted_contact",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_crm_leads")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_crm_leads_tenant_id_id"),
    )
    op.create_index(op.f("ix_crm_leads_tenant_id"), "crm_leads", ["tenant_id"])
    op.create_index("ix_crm_leads_tenant_status", "crm_leads", ["tenant_id", "status"])
    op.create_index("ix_crm_leads_tenant_owner", "crm_leads", ["tenant_id", "owner_membership_id"])
    op.create_index(
        "ix_crm_leads_tenant_lower_email",
        "crm_leads",
        ["tenant_id", sa.text("lower(email)")],
    )

    # 5. crm_tags & tag join tables
    op.create_table(
        "crm_tags",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=48), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_crm_tags_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_crm_tags")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_crm_tags_tenant_id_id"),
    )
    op.create_index(op.f("ix_crm_tags_tenant_id"), "crm_tags", ["tenant_id"])
    op.create_index(
        "uq_crm_tags_tenant_lower_name",
        "crm_tags",
        ["tenant_id", sa.text("lower(name)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    for join_table, parent_col, parent_table in (
        ("crm_lead_tags", "lead_id", "crm_leads"),
        ("crm_account_tags", "account_id", "crm_accounts"),
        ("crm_contact_tags", "contact_id", "crm_contacts"),
    ):
        op.create_table(
            join_table,
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("tenant_id", sa.Uuid(), nullable=False),
            sa.Column(parent_col, sa.Uuid(), nullable=False),
            sa.Column("tag_id", sa.Uuid(), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(
                ["tenant_id"],
                ["organizations.id"],
                name=f"fk_{join_table}_tenant_id_organizations",
                ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(
                ["tenant_id", parent_col],
                [f"{parent_table}.tenant_id", f"{parent_table}.id"],
                name=f"fk_{join_table}_tenant_{parent_col}",
                ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(
                ["tenant_id", "tag_id"],
                ["crm_tags.tenant_id", "crm_tags.id"],
                name=f"fk_{join_table}_tenant_tag",
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("id", name=f"pk_{join_table}"),
            sa.UniqueConstraint(
                "tenant_id",
                parent_col,
                "tag_id",
                name=f"uq_{join_table}_tenant_{parent_col}_tag",
            ),
        )
        op.create_index(op.f(f"ix_{join_table}_tenant_id"), join_table, ["tenant_id"])

    # Enable & FORCE RLS + app_runtime privileges on all 8 new CRM tables
    for tbl in _CRM_2A_TABLES:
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
    """Drop 2A CRM RLS policies, tables, branches composite key, and 2A permissions."""
    for tbl in reversed(_CRM_2A_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")

    for join_table in ("crm_contact_tags", "crm_account_tags", "crm_lead_tags"):
        op.drop_index(op.f(f"ix_{join_table}_tenant_id"), table_name=join_table)
        op.drop_table(join_table)

    op.drop_index("uq_crm_tags_tenant_lower_name", table_name="crm_tags")
    op.drop_index(op.f("ix_crm_tags_tenant_id"), table_name="crm_tags")
    op.drop_table("crm_tags")

    op.drop_index("ix_crm_leads_tenant_lower_email", table_name="crm_leads")
    op.drop_index("ix_crm_leads_tenant_owner", table_name="crm_leads")
    op.drop_index("ix_crm_leads_tenant_status", table_name="crm_leads")
    op.drop_index(op.f("ix_crm_leads_tenant_id"), table_name="crm_leads")
    op.drop_table("crm_leads")

    op.drop_index("uq_crm_contacts_tenant_lower_email", table_name="crm_contacts")
    op.drop_index("ix_crm_contacts_tenant_owner", table_name="crm_contacts")
    op.drop_index("ix_crm_contacts_tenant_account", table_name="crm_contacts")
    op.drop_index(op.f("ix_crm_contacts_tenant_id"), table_name="crm_contacts")
    op.drop_table("crm_contacts")

    op.drop_index("uq_crm_accounts_tenant_lower_name", table_name="crm_accounts")
    op.drop_index("ix_crm_accounts_tenant_owner", table_name="crm_accounts")
    op.drop_index(op.f("ix_crm_accounts_tenant_id"), table_name="crm_accounts")
    op.drop_table("crm_accounts")

    op.drop_index("uq_crm_lead_sources_tenant_code", table_name="crm_lead_sources")
    op.drop_index(op.f("ix_crm_lead_sources_tenant_id"), table_name="crm_lead_sources")
    op.drop_table("crm_lead_sources")

    op.drop_constraint("uq_branches_tenant_id_id", "branches", type_="unique")
