"""Create RBAC permissions, roles, role_permissions, and membership_role_assignments.

Revision ID: 20261210_0005
Revises: 20261210_0004
Create Date: 2026-12-10 00:48:00
"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.modules.rbac.catalog import PHASE1_PERMISSIONS

revision: str = "20261210_0005"
down_revision: str | Sequence[str] | None = "20261210_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create RBAC tables, enable strict RLS, and seed canonical permissions."""
    op.create_table(
        "permissions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=120), nullable=False),
        sa.Column("module", sa.String(length=48), nullable=False),
        sa.Column("resource", sa.String(length=48), nullable=False),
        sa.Column("action", sa.String(length=48), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_permissions")),
        sa.UniqueConstraint("code", name=op.f("uq_permissions_code")),
    )
    op.create_index("ix_permissions_module_resource", "permissions", ["module", "resource"])

    op.create_table(
        "roles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.text("false")),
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
            name=op.f("fk_roles_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_roles")),
        sa.UniqueConstraint("tenant_id", "slug", name="uq_roles_tenant_slug"),
    )
    op.create_index(op.f("ix_roles_tenant_id"), "roles", ["tenant_id"])

    op.create_table(
        "role_permissions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("role_id", sa.Uuid(), nullable=False),
        sa.Column("permission_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["permission_id"],
            ["permissions.id"],
            name=op.f("fk_role_permissions_permission_id_permissions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["roles.id"],
            name=op.f("fk_role_permissions_role_id_roles"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_role_permissions_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_role_permissions")),
        sa.UniqueConstraint("role_id", "permission_id", name="uq_role_permissions_role_perm"),
    )
    op.create_index(op.f("ix_role_permissions_tenant_id"), "role_permissions", ["tenant_id"])
    op.create_index(op.f("ix_role_permissions_role_id"), "role_permissions", ["role_id"])
    op.create_index(
        op.f("ix_role_permissions_permission_id"),
        "role_permissions",
        ["permission_id"],
    )

    op.create_table(
        "membership_role_assignments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("membership_id", sa.Uuid(), nullable=False),
        sa.Column("role_id", sa.Uuid(), nullable=False),
        sa.Column("assigned_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["membership_id"],
            ["organization_memberships.id"],
            name=op.f("fk_membership_role_assignments_membership_id_organization_memberships"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["roles.id"],
            name=op.f("fk_membership_role_assignments_role_id_roles"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_membership_role_assignments_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_membership_role_assignments")),
        sa.UniqueConstraint("membership_id", "role_id", name="uq_membership_role_unique"),
    )
    op.create_index(
        op.f("ix_membership_role_assignments_tenant_id"),
        "membership_role_assignments",
        ["tenant_id"],
    )
    op.create_index(
        op.f("ix_membership_role_assignments_membership_id"),
        "membership_role_assignments",
        ["membership_id"],
    )
    op.create_index(
        op.f("ix_membership_role_assignments_role_id"),
        "membership_role_assignments",
        ["role_id"],
    )

    # Seed canonical permissions catalog (least privilege: app_runtime gets SELECT only)
    conn = op.get_bind()
    for spec in PHASE1_PERMISSIONS:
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

    op.execute(
        """
        REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON permissions FROM app_runtime;

        ALTER TABLE roles ENABLE ROW LEVEL SECURITY;
        ALTER TABLE roles FORCE ROW LEVEL SECURITY;
        CREATE POLICY roles_tenant_isolation ON roles
            USING (tenant_id = current_app_tenant_id())
            WITH CHECK (tenant_id = current_app_tenant_id());

        ALTER TABLE role_permissions ENABLE ROW LEVEL SECURITY;
        ALTER TABLE role_permissions FORCE ROW LEVEL SECURITY;
        CREATE POLICY role_permissions_tenant_isolation ON role_permissions
            USING (tenant_id = current_app_tenant_id())
            WITH CHECK (tenant_id = current_app_tenant_id());

        ALTER TABLE membership_role_assignments ENABLE ROW LEVEL SECURITY;
        ALTER TABLE membership_role_assignments FORCE ROW LEVEL SECURITY;
        CREATE POLICY membership_role_assignments_tenant_isolation ON membership_role_assignments
            USING (tenant_id = current_app_tenant_id())
            WITH CHECK (tenant_id = current_app_tenant_id());
        """
    )


def downgrade() -> None:
    """Drop RBAC tables and policies."""
    op.execute(
        """
        DROP POLICY IF EXISTS membership_role_assignments_tenant_isolation
            ON membership_role_assignments;
        DROP POLICY IF EXISTS role_permissions_tenant_isolation ON role_permissions;
        DROP POLICY IF EXISTS roles_tenant_isolation ON roles;
        """
    )
    op.drop_index(
        op.f("ix_membership_role_assignments_role_id"),
        table_name="membership_role_assignments",
    )
    op.drop_index(
        op.f("ix_membership_role_assignments_membership_id"),
        table_name="membership_role_assignments",
    )
    op.drop_index(
        op.f("ix_membership_role_assignments_tenant_id"),
        table_name="membership_role_assignments",
    )
    op.drop_table("membership_role_assignments")
    op.drop_index(op.f("ix_role_permissions_permission_id"), table_name="role_permissions")
    op.drop_index(op.f("ix_role_permissions_role_id"), table_name="role_permissions")
    op.drop_index(op.f("ix_role_permissions_tenant_id"), table_name="role_permissions")
    op.drop_table("role_permissions")
    op.drop_index(op.f("ix_roles_tenant_id"), table_name="roles")
    op.drop_table("roles")
    op.drop_index("ix_permissions_module_resource", table_name="permissions")
    op.drop_table("permissions")
