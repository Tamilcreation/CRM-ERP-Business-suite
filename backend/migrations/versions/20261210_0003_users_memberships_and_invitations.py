"""Create users, profiles, organization_memberships, and organization_invitations.

Revision ID: 20261210_0003
Revises: 20261210_0002
Create Date: 2026-12-10 00:46:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261210_0003"
down_revision: str | Sequence[str] | None = "20261210_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create global user tables and tenant-scoped membership/invitation tables with RLS."""
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
        sa.Column(
            "is_email_verified",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('active', 'inactive', 'locked', 'pending')",
            name="status_valid",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("email", name=op.f("uq_users_email")),
    )
    op.create_index("ix_users_status", "users", ["status"])

    op.create_table(
        "user_profiles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("full_name", sa.String(length=160), nullable=False),
        sa.Column("display_name", sa.String(length=100), nullable=True),
        sa.Column("phone", sa.String(length=32), nullable=True),
        sa.Column("job_title", sa.String(length=120), nullable=True),
        sa.Column("avatar_url", sa.String(length=512), nullable=True),
        sa.Column(
            "preferences",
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
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_profiles_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_profiles")),
        sa.UniqueConstraint("user_id", name=op.f("uq_user_profiles_user_id")),
    )

    op.create_table(
        "organization_memberships",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("invited_by", sa.Uuid(), nullable=True),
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
        sa.CheckConstraint(
            "status IN ('active', 'invited', 'suspended', 'revoked')",
            name="status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["invited_by"],
            ["users.id"],
            name=op.f("fk_organization_memberships_invited_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_organization_memberships_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_organization_memberships_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organization_memberships")),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_org_memberships_tenant_user"),
    )
    op.create_index(
        op.f("ix_organization_memberships_tenant_id"),
        "organization_memberships",
        ["tenant_id"],
    )
    op.create_index(
        op.f("ix_organization_memberships_user_id"),
        "organization_memberships",
        ["user_id"],
    )
    op.create_index(
        "ix_org_memberships_user_status",
        "organization_memberships",
        ["user_id", "status"],
    )
    op.create_index(
        "ix_org_memberships_tenant_status",
        "organization_memberships",
        ["tenant_id", "status"],
    )

    op.create_table(
        "organization_invitations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("role_id", sa.Uuid(), nullable=True),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("invited_by", sa.Uuid(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint(
            "status IN ('pending', 'accepted', 'revoked', 'expired')",
            name="status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["invited_by"],
            ["users.id"],
            name=op.f("fk_organization_invitations_invited_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_organization_invitations_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organization_invitations")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_organization_invitations_token_hash")),
    )
    op.create_index(
        op.f("ix_organization_invitations_tenant_id"),
        "organization_invitations",
        ["tenant_id"],
    )
    op.create_index(
        "ix_org_invitations_tenant_email",
        "organization_invitations",
        ["tenant_id", "email"],
    )

    op.execute(
        """
        ALTER TABLE organization_memberships ENABLE ROW LEVEL SECURITY;
        ALTER TABLE organization_memberships FORCE ROW LEVEL SECURITY;
        CREATE POLICY org_memberships_select_policy ON organization_memberships
            FOR SELECT
            USING (
                tenant_id = current_app_tenant_id()
                OR (current_app_tenant_id() IS NULL AND user_id = current_app_user_id())
            );
        CREATE POLICY org_memberships_insert_policy ON organization_memberships
            FOR INSERT
            WITH CHECK (tenant_id = current_app_tenant_id());
        CREATE POLICY org_memberships_update_policy ON organization_memberships
            FOR UPDATE
            USING (tenant_id = current_app_tenant_id())
            WITH CHECK (tenant_id = current_app_tenant_id());
        CREATE POLICY org_memberships_delete_policy ON organization_memberships
            FOR DELETE
            USING (tenant_id = current_app_tenant_id());

        ALTER TABLE organization_invitations ENABLE ROW LEVEL SECURITY;
        ALTER TABLE organization_invitations FORCE ROW LEVEL SECURITY;
        CREATE POLICY org_invitations_select_policy ON organization_invitations
            FOR SELECT
            USING (
                tenant_id = current_app_tenant_id()
                OR (
                    current_app_tenant_id() IS NULL
                    AND token_hash = current_app_invitation_token_hash()
                    AND accepted_at IS NULL
                    AND revoked_at IS NULL
                )
            );
        CREATE POLICY org_invitations_insert_policy ON organization_invitations
            FOR INSERT
            WITH CHECK (tenant_id = current_app_tenant_id());
        CREATE POLICY org_invitations_update_policy ON organization_invitations
            FOR UPDATE
            USING (tenant_id = current_app_tenant_id())
            WITH CHECK (tenant_id = current_app_tenant_id());
        CREATE POLICY org_invitations_delete_policy ON organization_invitations
            FOR DELETE
            USING (tenant_id = current_app_tenant_id());

        DROP POLICY IF EXISTS organizations_tenant_isolation ON organizations;
        CREATE POLICY organizations_select_policy ON organizations
            FOR SELECT
            USING (
                id = current_app_tenant_id()
                OR (
                    current_app_tenant_id() IS NULL
                    AND EXISTS (
                        SELECT 1
                        FROM organization_memberships m
                        WHERE m.tenant_id = organizations.id
                          AND m.user_id = current_app_user_id()
                          AND m.status = 'active'
                    )
                )
            );
        CREATE POLICY organizations_insert_policy ON organizations
            FOR INSERT
            WITH CHECK (id = current_app_tenant_id());
        CREATE POLICY organizations_update_policy ON organizations
            FOR UPDATE
            USING (id = current_app_tenant_id())
            WITH CHECK (id = current_app_tenant_id());
        CREATE POLICY organizations_delete_policy ON organizations
            FOR DELETE
            USING (id = current_app_tenant_id());
        """
    )


def downgrade() -> None:
    """Restore organizations policy and drop user/membership/invitation tables."""
    op.execute(
        """
        DROP POLICY IF EXISTS organizations_delete_policy ON organizations;
        DROP POLICY IF EXISTS organizations_update_policy ON organizations;
        DROP POLICY IF EXISTS organizations_insert_policy ON organizations;
        DROP POLICY IF EXISTS organizations_select_policy ON organizations;
        CREATE POLICY organizations_tenant_isolation ON organizations
            USING (id = current_app_tenant_id())
            WITH CHECK (id = current_app_tenant_id());

        DROP POLICY IF EXISTS org_invitations_delete_policy ON organization_invitations;
        DROP POLICY IF EXISTS org_invitations_update_policy ON organization_invitations;
        DROP POLICY IF EXISTS org_invitations_insert_policy ON organization_invitations;
        DROP POLICY IF EXISTS org_invitations_select_policy ON organization_invitations;

        DROP POLICY IF EXISTS org_memberships_delete_policy ON organization_memberships;
        DROP POLICY IF EXISTS org_memberships_update_policy ON organization_memberships;
        DROP POLICY IF EXISTS org_memberships_insert_policy ON organization_memberships;
        DROP POLICY IF EXISTS org_memberships_select_policy ON organization_memberships;
        """
    )
    op.drop_index("ix_org_invitations_tenant_email", table_name="organization_invitations")
    op.drop_index(
        op.f("ix_organization_invitations_tenant_id"),
        table_name="organization_invitations",
    )
    op.drop_table("organization_invitations")
    op.drop_index("ix_org_memberships_tenant_status", table_name="organization_memberships")
    op.drop_index("ix_org_memberships_user_status", table_name="organization_memberships")
    op.drop_index(
        op.f("ix_organization_memberships_user_id"),
        table_name="organization_memberships",
    )
    op.drop_index(
        op.f("ix_organization_memberships_tenant_id"),
        table_name="organization_memberships",
    )
    op.drop_table("organization_memberships")
    op.drop_table("user_profiles")
    op.drop_index("ix_users_status", table_name="users")
    op.drop_table("users")
