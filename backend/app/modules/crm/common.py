"""Shared internal CRM helpers reused across leads, accounts, contacts, and deals."""

import csv
import io
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError
from app.modules.organizations.models import Branch, OrganizationSetting
from app.modules.users.models import MembershipStatus, OrganizationMembership

CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
EXPORT_MAX_ROWS = 5000


def escape_like_pattern(query: str) -> str:
    """Escape SQL LIKE/ILIKE wildcards (\\, %, _) before substring matching."""
    cleaned = query.strip()
    escaped = cleaned.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def escape_csv_cell(value: object) -> str:
    """Neutralize spreadsheet formula injection prefixes (=, +, -, @, tab, CR)."""
    if value is None:
        return ""
    text = str(value)
    if text.startswith(CSV_FORMULA_PREFIXES):
        return f"'{text}"
    return text


def render_csv_rows(headers: list[str], rows: list[list[object]]) -> str:
    """Render formula-safe CSV text from headers and row values."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([escape_csv_cell(cell) for cell in row])
    return buf.getvalue()


def apply_patch_fields(
    target: Any,
    payload: Any,
    fields: tuple[str, ...],
) -> list[str]:
    """Apply explicitly supplied PATCH fields using Pydantic model_fields_set."""
    changed: list[str] = []
    for field in fields:
        if field not in payload.model_fields_set:
            continue
        val = getattr(payload, field)
        if isinstance(val, str):
            val = val.strip()
        setattr(target, field, val)
        changed.append(field)
    return changed


async def default_org_currency(session: AsyncSession, tenant_id: UUID) -> str:
    """Return tenant default ISO 4217 currency code from organization_settings."""
    row = (
        await session.execute(
            select(OrganizationSetting.default_currency).where(
                OrganizationSetting.tenant_id == tenant_id
            )
        )
    ).scalar_one_or_none()
    return (row or "USD").upper()


async def validate_active_membership(
    session: AsyncSession, *, tenant_id: UUID, membership_id: UUID
) -> None:
    """Verify membership exists and is active in the tenant organization."""
    exists = (
        await session.execute(
            select(OrganizationMembership.id).where(
                OrganizationMembership.tenant_id == tenant_id,
                OrganizationMembership.id == membership_id,
                OrganizationMembership.status == MembershipStatus.ACTIVE.value,
            )
        )
    ).scalar_one_or_none()
    if exists is None:
        raise BadRequestError(
            "Target owner membership is invalid or inactive in this organization."
        )


async def validate_branch(session: AsyncSession, *, tenant_id: UUID, branch_id: UUID) -> None:
    """Verify branch exists and is not soft-deleted in the tenant organization."""
    exists = (
        await session.execute(
            select(Branch.id).where(
                Branch.tenant_id == tenant_id,
                Branch.id == branch_id,
                Branch.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if exists is None:
        raise BadRequestError("Branch not found in this organization.")
