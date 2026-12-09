"""Initial Phase 0 Alembic baseline revision.

Revision ID: 20261209_0001
Revises:
Create Date: 2026-12-09 23:10:00
"""

from collections.abc import Sequence

revision: str = "20261209_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Establish baseline Alembic revision before Phase 1 core tenant tables."""


def downgrade() -> None:
    """Revert baseline Alembic revision."""
