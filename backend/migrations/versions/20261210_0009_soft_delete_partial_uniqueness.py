"""Replace full-table unique constraints with partial unique indexes on deleted_at IS NULL.

Applies to `organizations.slug` and `branches (tenant_id, code)` ONLY (`users.email`
remains globally unique).

Revision ID: 20261210_0009
Revises: 20261210_0008
Create Date: 2026-12-10 15:10:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261210_0009"
down_revision: str | Sequence[str] | None = "20261210_0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _preflight_check_active_duplicates() -> None:
    """Verify no active (deleted_at IS NULL) duplicates violate partial uniqueness."""
    bind = op.get_bind()
    org_dups = int(
        bind.execute(
            sa.text(
                """
                SELECT COUNT(*) FROM (
                    SELECT slug FROM organizations
                    WHERE deleted_at IS NULL
                    GROUP BY slug HAVING COUNT(*) > 1
                ) dup
                """
            )
        ).scalar_one()
    )
    if org_dups > 0:
        raise RuntimeError(
            f"Preflight failed: {org_dups} duplicate active organizations.slug value(s)."
        )

    branch_dups = int(
        bind.execute(
            sa.text(
                """
                SELECT COUNT(*) FROM (
                    SELECT tenant_id, code FROM branches
                    WHERE deleted_at IS NULL
                    GROUP BY tenant_id, code HAVING COUNT(*) > 1
                ) dup
                """
            )
        ).scalar_one()
    )
    if branch_dups > 0:
        raise RuntimeError(
            f"Preflight failed: {branch_dups} duplicate active branches (tenant_id, code) pair(s)."
        )


def _preflight_check_all_duplicates_for_downgrade() -> None:
    """Verify no full-table duplicates exist before restoring non-partial unique constraints."""
    bind = op.get_bind()
    org_dups = int(
        bind.execute(
            sa.text(
                """
                SELECT COUNT(*) FROM (
                    SELECT slug FROM organizations GROUP BY slug HAVING COUNT(*) > 1
                ) dup
                """
            )
        ).scalar_one()
    )
    if org_dups > 0:
        raise RuntimeError(
            f"Downgrade blocked: {org_dups} duplicate organizations.slug rows (including soft-deleted)."
        )

    branch_dups = int(
        bind.execute(
            sa.text(
                """
                SELECT COUNT(*) FROM (
                    SELECT tenant_id, code FROM branches GROUP BY tenant_id, code HAVING COUNT(*) > 1
                ) dup
                """
            )
        ).scalar_one()
    )
    if branch_dups > 0:
        raise RuntimeError(
            f"Downgrade blocked: {branch_dups} duplicate branches (tenant_id, code) rows."
        )


def upgrade() -> None:
    """Convert organizations.slug and branches (tenant_id, code) to partial unique indexes."""
    _preflight_check_active_duplicates()

    op.drop_constraint(op.f("uq_organizations_slug"), "organizations", type_="unique")
    op.create_index(
        "uq_organizations_slug",
        "organizations",
        ["slug"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    op.drop_constraint("uq_branches_tenant_code", "branches", type_="unique")
    op.create_index(
        "uq_branches_tenant_code",
        "branches",
        ["tenant_id", "code"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )


def downgrade() -> None:
    """Restore full-table unique constraints on organizations.slug and branches."""
    _preflight_check_all_duplicates_for_downgrade()

    op.drop_index("uq_branches_tenant_code", table_name="branches")
    op.create_unique_constraint("uq_branches_tenant_code", "branches", ["tenant_id", "code"])

    op.drop_index("uq_organizations_slug", table_name="organizations")
    op.create_unique_constraint(op.f("uq_organizations_slug"), "organizations", ["slug"])
