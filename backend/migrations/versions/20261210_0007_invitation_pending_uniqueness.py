"""Enforce partial uniqueness for pending invitations per organization and email.

Revision ID: 20261210_0007
Revises: 20261210_0006
Create Date: 2026-12-10 01:15:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261210_0007"
down_revision: str | Sequence[str] | None = "20261210_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create partial unique index allowing one pending invitation per (tenant_id, email)."""
    op.create_index(
        "uq_org_invitations_tenant_email_pending",
        "organization_invitations",
        ["tenant_id", "email"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )


def downgrade() -> None:
    """Drop partial unique index on pending organization invitations."""
    op.drop_index(
        "uq_org_invitations_tenant_email_pending",
        table_name="organization_invitations",
    )
