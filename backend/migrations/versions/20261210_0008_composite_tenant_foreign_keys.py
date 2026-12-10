"""Enforce composite (tenant_id, target_id) foreign keys across RBAC and invitations.

Revision ID: 20261210_0008
Revises: 20261210_0007
Create Date: 2026-12-10 15:00:00
"""

from collections.abc import Sequence

from alembic import op
from sqlalchemy import text

revision: str = "20261210_0008"
down_revision: str | Sequence[str] | None = "20261210_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _preflight_check_cross_tenant_refs() -> None:
    """Verify no cross-tenant or orphaned references exist before adding composite FKs.

    Note: All tenant-scoped tables enforce FORCE ROW LEVEL SECURITY, so if this migration
    runs without a tenant context, row-scoped SELECTs return 0 rows while PostgreSQL's own
    `ALTER TABLE ... ADD CONSTRAINT FOREIGN KEY` validates every row natively across all
    tenants. When a tenant context is set, this preflight surfaces clear violation counts.
    """
    bind = op.get_bind()
    checks = {
        "role_permissions.role_id -> roles": """
            SELECT COUNT(*) FROM role_permissions rp
            LEFT JOIN roles r ON r.id = rp.role_id AND r.tenant_id = rp.tenant_id
            WHERE r.id IS NULL
        """,
        "membership_role_assignments.membership_id -> organization_memberships": """
            SELECT COUNT(*) FROM membership_role_assignments mra
            LEFT JOIN organization_memberships om
              ON om.id = mra.membership_id AND om.tenant_id = mra.tenant_id
            WHERE om.id IS NULL
        """,
        "membership_role_assignments.role_id -> roles": """
            SELECT COUNT(*) FROM membership_role_assignments mra
            LEFT JOIN roles r ON r.id = mra.role_id AND r.tenant_id = mra.tenant_id
            WHERE r.id IS NULL
        """,
        "organization_invitations.role_id -> roles": """
            SELECT COUNT(*) FROM organization_invitations oi
            LEFT JOIN roles r ON r.id = oi.role_id AND r.tenant_id = oi.tenant_id
            WHERE oi.role_id IS NOT NULL AND r.id IS NULL
        """,
    }
    for label, query in checks.items():
        violations = int(bind.execute(text(query)).scalar_one())
        if violations > 0:
            raise RuntimeError(
                f"Preflight failed for composite FK {label}: {violations} violating row(s)."
            )


def upgrade() -> None:
    """Add composite (tenant_id, id) keys and tenant-bound composite foreign keys."""
    _preflight_check_cross_tenant_refs()

    # 1. Parent composite unique targets
    op.create_unique_constraint("uq_roles_tenant_id_id", "roles", ["tenant_id", "id"])
    op.create_unique_constraint(
        "uq_org_memberships_tenant_id_id",
        "organization_memberships",
        ["tenant_id", "id"],
    )

    # 2. role_permissions -> roles(tenant_id, id)
    op.drop_constraint(
        op.f("fk_role_permissions_role_id_roles"),
        "role_permissions",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_role_permissions_tenant_role",
        "role_permissions",
        "roles",
        ["tenant_id", "role_id"],
        ["tenant_id", "id"],
        ondelete="CASCADE",
    )

    # 3. membership_role_assignments -> organization_memberships(tenant_id, id) & roles(tenant_id, id)
    op.drop_constraint(
        op.f("fk_membership_role_assignments_membership_id_organization_memberships"),
        "membership_role_assignments",
        type_="foreignkey",
    )
    op.drop_constraint(
        op.f("fk_membership_role_assignments_role_id_roles"),
        "membership_role_assignments",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_membership_role_assignments_tenant_membership",
        "membership_role_assignments",
        "organization_memberships",
        ["tenant_id", "membership_id"],
        ["tenant_id", "id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_membership_role_assignments_tenant_role",
        "membership_role_assignments",
        "roles",
        ["tenant_id", "role_id"],
        ["tenant_id", "id"],
        ondelete="CASCADE",
    )

    # 4. organization_invitations -> roles(tenant_id, id) (nullable role_id via MATCH SIMPLE)
    op.create_foreign_key(
        "fk_organization_invitations_tenant_role",
        "organization_invitations",
        "roles",
        ["tenant_id", "role_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    """Restore single-column foreign keys and drop composite parent unique keys."""
    op.drop_constraint(
        "fk_organization_invitations_tenant_role",
        "organization_invitations",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_membership_role_assignments_tenant_role",
        "membership_role_assignments",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_membership_role_assignments_tenant_membership",
        "membership_role_assignments",
        type_="foreignkey",
    )
    op.create_foreign_key(
        op.f("fk_membership_role_assignments_role_id_roles"),
        "membership_role_assignments",
        "roles",
        ["role_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        op.f("fk_membership_role_assignments_membership_id_organization_memberships"),
        "membership_role_assignments",
        "organization_memberships",
        ["membership_id"],
        ["id"],
        ondelete="CASCADE",
    )

    op.drop_constraint(
        "fk_role_permissions_tenant_role",
        "role_permissions",
        type_="foreignkey",
    )
    op.create_foreign_key(
        op.f("fk_role_permissions_role_id_roles"),
        "role_permissions",
        "roles",
        ["role_id"],
        ["id"],
        ondelete="CASCADE",
    )

    op.drop_constraint(
        "uq_org_memberships_tenant_id_id",
        "organization_memberships",
        type_="unique",
    )
    op.drop_constraint("uq_roles_tenant_id_id", "roles", type_="unique")
