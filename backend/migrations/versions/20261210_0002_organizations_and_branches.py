"""Create organizations, organization_settings, branches, and tenant RLS helpers.

Revision ID: 20261210_0002
Revises: 20261209_0001
Create Date: 2026-12-10 00:45:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261210_0002"
down_revision: str | Sequence[str] | None = "20261209_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create multi-tenant organization tables and enable strict PostgreSQL RLS."""
    op.execute(
        """
        CREATE OR REPLACE FUNCTION current_app_user_id()
        RETURNS uuid
        LANGUAGE sql
        STABLE
        AS $$
            SELECT NULLIF(current_setting('app.current_user_id', true), '')::uuid;
        $$;

        CREATE OR REPLACE FUNCTION current_app_invitation_token_hash()
        RETURNS text
        LANGUAGE sql
        STABLE
        AS $$
            SELECT NULLIF(current_setting('app.invitation_token_hash', true), '');
        $$;

        GRANT EXECUTE ON FUNCTION current_app_user_id() TO db_migrator, app_runtime;
        GRANT EXECUTE ON FUNCTION current_app_invitation_token_hash() TO db_migrator, app_runtime;
        """
    )

    op.create_table(
        "organizations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
        sa.Column("industry", sa.String(length=80), nullable=True),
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
        sa.CheckConstraint("status IN ('active', 'suspended', 'archived')", name="status_valid"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organizations")),
        sa.UniqueConstraint("slug", name=op.f("uq_organizations_slug")),
    )
    op.create_index("ix_organizations_status", "organizations", ["status"])

    op.create_table(
        "organization_settings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("default_currency", sa.String(length=3), nullable=False, server_default="USD"),
        sa.Column("timezone", sa.String(length=64), nullable=False, server_default="UTC"),
        sa.Column("locale", sa.String(length=16), nullable=False, server_default="en-US"),
        sa.Column(
            "date_format",
            sa.String(length=32),
            nullable=False,
            server_default="YYYY-MM-DD",
        ),
        sa.Column(
            "feature_flags",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "security_settings",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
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
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_organization_settings_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organization_settings")),
        sa.UniqueConstraint("tenant_id", name="uq_organization_settings_tenant_id"),
    )
    op.create_index(
        op.f("ix_organization_settings_tenant_id"),
        "organization_settings",
        ["tenant_id"],
    )

    op.create_table(
        "branches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column(
            "is_headquarters",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "address",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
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
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_branches_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_branches")),
        sa.UniqueConstraint("tenant_id", "code", name="uq_branches_tenant_code"),
    )
    op.create_index(op.f("ix_branches_tenant_id"), "branches", ["tenant_id"])
    op.create_index("ix_branches_tenant_active", "branches", ["tenant_id", "is_active"])

    op.execute(
        """
        ALTER TABLE organizations ENABLE ROW LEVEL SECURITY;
        ALTER TABLE organizations FORCE ROW LEVEL SECURITY;
        CREATE POLICY organizations_tenant_isolation ON organizations
            USING (id = current_app_tenant_id())
            WITH CHECK (id = current_app_tenant_id());

        ALTER TABLE organization_settings ENABLE ROW LEVEL SECURITY;
        ALTER TABLE organization_settings FORCE ROW LEVEL SECURITY;
        CREATE POLICY organization_settings_tenant_isolation ON organization_settings
            USING (tenant_id = current_app_tenant_id())
            WITH CHECK (tenant_id = current_app_tenant_id());

        ALTER TABLE branches ENABLE ROW LEVEL SECURITY;
        ALTER TABLE branches FORCE ROW LEVEL SECURITY;
        CREATE POLICY branches_tenant_isolation ON branches
            USING (tenant_id = current_app_tenant_id())
            WITH CHECK (tenant_id = current_app_tenant_id());
        """
    )


def downgrade() -> None:
    """Drop multi-tenant organization tables and RLS policies."""
    op.execute(
        """
        DROP POLICY IF EXISTS branches_tenant_isolation ON branches;
        DROP POLICY IF EXISTS organization_settings_tenant_isolation ON organization_settings;
        DROP POLICY IF EXISTS organizations_tenant_isolation ON organizations;
        """
    )
    op.drop_index("ix_branches_tenant_active", table_name="branches")
    op.drop_index(op.f("ix_branches_tenant_id"), table_name="branches")
    op.drop_table("branches")
    op.drop_index(op.f("ix_organization_settings_tenant_id"), table_name="organization_settings")
    op.drop_table("organization_settings")
    op.drop_index("ix_organizations_status", table_name="organizations")
    op.drop_table("organizations")
    op.execute(
        """
        DROP FUNCTION IF EXISTS current_app_invitation_token_hash();
        DROP FUNCTION IF EXISTS current_app_user_id();
        """
    )
