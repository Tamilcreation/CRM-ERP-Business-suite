"""Unit regressions for the RLS-safe invitation acceptance query sequence.

These assertions run without PostgreSQL and guard the exact defect fixed for live PG:
the initial token lookup must never use `FOR UPDATE` (PostgreSQL evaluates row locking
against the UPDATE policy, which fails closed while `current_app_tenant_id()` is NULL),
while the lock/revalidation query must be tenant-scoped and use `FOR UPDATE`.
"""

from uuid import uuid4

from app.modules.users.service import (
    _invitation_lock_stmt,
    _invitation_token_lookup_stmt,
)
from sqlalchemy.dialects import postgresql


def _postgres_sql(statement: object) -> str:
    return str(statement.compile(dialect=postgresql.dialect()))  # type: ignore[attr-defined]


def test_step_a_token_lookup_is_unlocked_and_reads_only_id_and_tenant() -> None:
    """STEP A must resolve by token hash without locking and without tenant context."""
    sql = _postgres_sql(_invitation_token_lookup_stmt("a" * 64))

    assert "FOR UPDATE" not in sql.upper()
    assert "SELECT organization_invitations.id, organization_invitations.tenant_id" in sql
    assert "organization_invitations.token_hash = " in sql

    # No other invitation columns (status, accepted_at, revoked_at) are read at this stage.
    for forbidden_column in (
        "organization_invitations.status",
        "organization_invitations.accepted_at",
        "organization_invitations.revoked_at",
        "organization_invitations.email",
    ):
        assert forbidden_column not in sql


def test_step_c_lock_is_tenant_scoped_and_uses_for_update() -> None:
    """STEP C must lock the exact row under the derived tenant context."""
    invitation_id = uuid4()
    tenant_id = uuid4()
    sql = _postgres_sql(_invitation_lock_stmt(invitation_id, tenant_id, "b" * 64))

    assert "FOR UPDATE" in sql.upper()
    assert "organization_invitations.id = " in sql
    assert "organization_invitations.tenant_id = " in sql
    assert "organization_invitations.token_hash = " in sql
