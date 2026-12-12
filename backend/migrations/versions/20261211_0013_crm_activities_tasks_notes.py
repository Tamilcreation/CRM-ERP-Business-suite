"""Create Sub-Phase 2C CRM tables: crm_activities, crm_tasks, crm_notes.

Also seeds global CRM_2C_PERMISSIONS into `permissions` (no tenant data
is inserted inside this migration).

Revision ID: 20261211_0013
Revises: 20261211_0012
Create Date: 2026-12-12 21:20:00
"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.modules.rbac.catalog import CRM_2C_PERMISSIONS

revision: str = "20261211_0013"
down_revision: str | Sequence[str] | None = "20261211_0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CRM_2C_TABLES: tuple[str, ...] = (
    "crm_activities",
    "crm_tasks",
    "crm_notes",
)


def upgrade() -> None:
    """Create 2C activities, tasks, and notes tables with composite FKs and FORCE RLS."""
    conn = op.get_bind()

    # Preflight 1: verify parent (tenant_id, id) uniqueness across all referenced tables
    for tbl in (
        "organization_memberships",
        "crm_leads",
        "crm_accounts",
        "crm_contacts",
        "crm_deals",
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

    # Preflight 2: confirm 2C tables do not already exist
    for tbl in _CRM_2C_TABLES:
        exists = conn.execute(
            sa.text(
                """
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema = 'public'
                  AND table_name = :table_name
                """
            ),
            {"table_name": tbl},
        ).first()
        if exists is not None:
            raise RuntimeError(f"Preflight failed: table {tbl} already exists.")

    # Seed global immutable 2C permission catalog (app_runtime cannot INSERT permissions)
    for spec in CRM_2C_PERMISSIONS:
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

    # 1. crm_activities
    op.create_table(
        "crm_activities",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("lead_id", sa.Uuid(), nullable=True),
        sa.Column("account_id", sa.Uuid(), nullable=True),
        sa.Column("contact_id", sa.Uuid(), nullable=True),
        sa.Column("deal_id", sa.Uuid(), nullable=True),
        sa.Column("actor_membership_id", sa.Uuid(), nullable=True),
        sa.Column("activity_type", sa.String(length=24), nullable=False),
        sa.Column("subject", sa.String(length=200), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("outcome", sa.String(length=120), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("duration_minutes", sa.Integer(), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(CASE WHEN lead_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN account_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN contact_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN deal_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
            name="single_parent",
        ),
        sa.CheckConstraint(
            "activity_type IN ('call', 'email', 'meeting', 'demo', 'log')",
            name="type_valid",
        ),
        sa.CheckConstraint(
            "duration_minutes IS NULL OR (duration_minutes >= 0 AND duration_minutes <= 1440)",
            name="duration_range",
        ),
        sa.CheckConstraint(
            "summary IS NULL OR char_length(summary) <= 10000",
            name="summary_len",
        ),
        sa.CheckConstraint("version >= 1", name="version_positive"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_crm_activities_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "lead_id"],
            ["crm_leads.tenant_id", "crm_leads.id"],
            name="fk_crm_activities_tenant_lead",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_crm_activities_tenant_account",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "contact_id"],
            ["crm_contacts.tenant_id", "crm_contacts.id"],
            name="fk_crm_activities_tenant_contact",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "deal_id"],
            ["crm_deals.tenant_id", "crm_deals.id"],
            name="fk_crm_activities_tenant_deal",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "actor_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_crm_activities_tenant_actor_membership",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_crm_activities")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_crm_activities_tenant_id_id"),
    )
    op.create_index(op.f("ix_crm_activities_tenant_id"), "crm_activities", ["tenant_id"])
    op.create_index(
        "ix_crm_activities_tenant_occurred",
        "crm_activities",
        ["tenant_id", "occurred_at", "created_at", "id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_crm_activities_tenant_lead",
        "crm_activities",
        ["tenant_id", "lead_id", "occurred_at"],
        postgresql_where=sa.text("deleted_at IS NULL AND lead_id IS NOT NULL"),
    )
    op.create_index(
        "ix_crm_activities_tenant_account",
        "crm_activities",
        ["tenant_id", "account_id", "occurred_at"],
        postgresql_where=sa.text("deleted_at IS NULL AND account_id IS NOT NULL"),
    )
    op.create_index(
        "ix_crm_activities_tenant_contact",
        "crm_activities",
        ["tenant_id", "contact_id", "occurred_at"],
        postgresql_where=sa.text("deleted_at IS NULL AND contact_id IS NOT NULL"),
    )
    op.create_index(
        "ix_crm_activities_tenant_deal",
        "crm_activities",
        ["tenant_id", "deal_id", "occurred_at"],
        postgresql_where=sa.text("deleted_at IS NULL AND deal_id IS NOT NULL"),
    )
    op.create_index(
        "ix_crm_activities_tenant_actor",
        "crm_activities",
        ["tenant_id", "actor_membership_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 2. crm_tasks
    op.create_table(
        "crm_tasks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("lead_id", sa.Uuid(), nullable=True),
        sa.Column("account_id", sa.Uuid(), nullable=True),
        sa.Column("contact_id", sa.Uuid(), nullable=True),
        sa.Column("deal_id", sa.Uuid(), nullable=True),
        sa.Column("assigned_to_membership_id", sa.Uuid(), nullable=True),
        sa.Column("created_by_membership_id", sa.Uuid(), nullable=True),
        sa.Column("completed_by_membership_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=24), server_default="open", nullable=False),
        sa.Column("priority", sa.String(length=16), server_default="medium", nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(CASE WHEN lead_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN account_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN contact_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN deal_id IS NOT NULL THEN 1 ELSE 0 END) <= 1",
            name="max_one_parent",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'in_progress', 'completed', 'cancelled')",
            name="status_valid",
        ),
        sa.CheckConstraint(
            "priority IN ('low', 'medium', 'high', 'urgent')",
            name="priority_valid",
        ),
        sa.CheckConstraint(
            "(status = 'completed' AND completed_at IS NOT NULL) "
            "OR (status <> 'completed' AND completed_at IS NULL)",
            name="completed_consistency",
        ),
        sa.CheckConstraint(
            "description IS NULL OR char_length(description) <= 10000",
            name="description_len",
        ),
        sa.CheckConstraint("version >= 1", name="version_positive"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_crm_tasks_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "lead_id"],
            ["crm_leads.tenant_id", "crm_leads.id"],
            name="fk_crm_tasks_tenant_lead",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_crm_tasks_tenant_account",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "contact_id"],
            ["crm_contacts.tenant_id", "crm_contacts.id"],
            name="fk_crm_tasks_tenant_contact",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "deal_id"],
            ["crm_deals.tenant_id", "crm_deals.id"],
            name="fk_crm_tasks_tenant_deal",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "assigned_to_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_crm_tasks_tenant_assignee",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "created_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_crm_tasks_tenant_creator",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "completed_by_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_crm_tasks_tenant_completer",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_crm_tasks")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_crm_tasks_tenant_id_id"),
    )
    op.create_index(op.f("ix_crm_tasks_tenant_id"), "crm_tasks", ["tenant_id"])
    op.create_index(
        "ix_crm_tasks_tenant_assignee_status_due",
        "crm_tasks",
        ["tenant_id", "assigned_to_membership_id", "status", "due_at"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_crm_tasks_tenant_status_due",
        "crm_tasks",
        ["tenant_id", "status", "due_at"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_crm_tasks_tenant_lead",
        "crm_tasks",
        ["tenant_id", "lead_id", "created_at"],
        postgresql_where=sa.text("deleted_at IS NULL AND lead_id IS NOT NULL"),
    )
    op.create_index(
        "ix_crm_tasks_tenant_account",
        "crm_tasks",
        ["tenant_id", "account_id", "created_at"],
        postgresql_where=sa.text("deleted_at IS NULL AND account_id IS NOT NULL"),
    )
    op.create_index(
        "ix_crm_tasks_tenant_contact",
        "crm_tasks",
        ["tenant_id", "contact_id", "created_at"],
        postgresql_where=sa.text("deleted_at IS NULL AND contact_id IS NOT NULL"),
    )
    op.create_index(
        "ix_crm_tasks_tenant_deal",
        "crm_tasks",
        ["tenant_id", "deal_id", "created_at"],
        postgresql_where=sa.text("deleted_at IS NULL AND deal_id IS NOT NULL"),
    )

    # 3. crm_notes
    op.create_table(
        "crm_notes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("lead_id", sa.Uuid(), nullable=True),
        sa.Column("account_id", sa.Uuid(), nullable=True),
        sa.Column("contact_id", sa.Uuid(), nullable=True),
        sa.Column("deal_id", sa.Uuid(), nullable=True),
        sa.Column("author_membership_id", sa.Uuid(), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(CASE WHEN lead_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN account_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN contact_id IS NOT NULL THEN 1 ELSE 0 END "
            "+ CASE WHEN deal_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
            name="single_parent",
        ),
        sa.CheckConstraint(
            "char_length(body) >= 1 AND char_length(body) <= 10000",
            name="body_len",
        ),
        sa.CheckConstraint("version >= 1", name="version_positive"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_crm_notes_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "lead_id"],
            ["crm_leads.tenant_id", "crm_leads.id"],
            name="fk_crm_notes_tenant_lead",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["crm_accounts.tenant_id", "crm_accounts.id"],
            name="fk_crm_notes_tenant_account",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "contact_id"],
            ["crm_contacts.tenant_id", "crm_contacts.id"],
            name="fk_crm_notes_tenant_contact",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "deal_id"],
            ["crm_deals.tenant_id", "crm_deals.id"],
            name="fk_crm_notes_tenant_deal",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "author_membership_id"],
            ["organization_memberships.tenant_id", "organization_memberships.id"],
            name="fk_crm_notes_tenant_author",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_crm_notes")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_crm_notes_tenant_id_id"),
    )
    op.create_index(op.f("ix_crm_notes_tenant_id"), "crm_notes", ["tenant_id"])
    op.create_index(
        "ix_crm_notes_tenant_lead",
        "crm_notes",
        ["tenant_id", "lead_id", "created_at"],
        postgresql_where=sa.text("deleted_at IS NULL AND lead_id IS NOT NULL"),
    )
    op.create_index(
        "ix_crm_notes_tenant_account",
        "crm_notes",
        ["tenant_id", "account_id", "created_at"],
        postgresql_where=sa.text("deleted_at IS NULL AND account_id IS NOT NULL"),
    )
    op.create_index(
        "ix_crm_notes_tenant_contact",
        "crm_notes",
        ["tenant_id", "contact_id", "created_at"],
        postgresql_where=sa.text("deleted_at IS NULL AND contact_id IS NOT NULL"),
    )
    op.create_index(
        "ix_crm_notes_tenant_deal",
        "crm_notes",
        ["tenant_id", "deal_id", "created_at"],
        postgresql_where=sa.text("deleted_at IS NULL AND deal_id IS NOT NULL"),
    )
    op.create_index(
        "ix_crm_notes_tenant_author",
        "crm_notes",
        ["tenant_id", "author_membership_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    for tbl in _CRM_2C_TABLES:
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
    """Drop 2C CRM tables, indexes, and RLS policies cleanly."""
    for tbl in reversed(_CRM_2C_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")

    op.drop_index("ix_crm_notes_tenant_author", table_name="crm_notes")
    op.drop_index("ix_crm_notes_tenant_deal", table_name="crm_notes")
    op.drop_index("ix_crm_notes_tenant_contact", table_name="crm_notes")
    op.drop_index("ix_crm_notes_tenant_account", table_name="crm_notes")
    op.drop_index("ix_crm_notes_tenant_lead", table_name="crm_notes")
    op.drop_index(op.f("ix_crm_notes_tenant_id"), table_name="crm_notes")
    op.drop_table("crm_notes")

    op.drop_index("ix_crm_tasks_tenant_deal", table_name="crm_tasks")
    op.drop_index("ix_crm_tasks_tenant_contact", table_name="crm_tasks")
    op.drop_index("ix_crm_tasks_tenant_account", table_name="crm_tasks")
    op.drop_index("ix_crm_tasks_tenant_lead", table_name="crm_tasks")
    op.drop_index("ix_crm_tasks_tenant_status_due", table_name="crm_tasks")
    op.drop_index("ix_crm_tasks_tenant_assignee_status_due", table_name="crm_tasks")
    op.drop_index(op.f("ix_crm_tasks_tenant_id"), table_name="crm_tasks")
    op.drop_table("crm_tasks")

    op.drop_index("ix_crm_activities_tenant_actor", table_name="crm_activities")
    op.drop_index("ix_crm_activities_tenant_deal", table_name="crm_activities")
    op.drop_index("ix_crm_activities_tenant_contact", table_name="crm_activities")
    op.drop_index("ix_crm_activities_tenant_account", table_name="crm_activities")
    op.drop_index("ix_crm_activities_tenant_lead", table_name="crm_activities")
    op.drop_index("ix_crm_activities_tenant_occurred", table_name="crm_activities")
    op.drop_index(op.f("ix_crm_activities_tenant_id"), table_name="crm_activities")
    op.drop_table("crm_activities")
