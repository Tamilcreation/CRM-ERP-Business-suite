"""Centralized record-level visibility filters for all CRM read and child-link paths."""

from collections.abc import Sequence
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, exists, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.models import (
    CrmAccount,
    CrmContact,
    CrmDeal,
    CrmEntityType,
    CrmLead,
    CrmTask,
)
from app.modules.crm.schemas import CrmParentSummaryRead

_PARENT_SPEC: dict[
    CrmEntityType,
    tuple[type[Any], str, str, str, bool],
] = {
    CrmEntityType.LEAD: (CrmLead, "lead_id", "crm:leads:read", "crm:leads:read_all", True),
    CrmEntityType.ACCOUNT: (
        CrmAccount,
        "account_id",
        "crm:accounts:read",
        "crm:accounts:read_all",
        False,
    ),
    CrmEntityType.CONTACT: (
        CrmContact,
        "contact_id",
        "crm:contacts:read",
        "crm:contacts:read_all",
        False,
    ),
    CrmEntityType.DEAL: (CrmDeal, "deal_id", "crm:deals:read", "crm:deals:read_all", False),
}


def apply_crm_visibility_filter(
    stmt: Select[Any],
    model: Any,
    principal: TenantPrincipalContext,
    *,
    read_all_permission: str,
    allow_unassigned: bool = False,
) -> Select[Any]:
    """Enforce record-level ownership (`own` vs `all`) across every CRM read path.

    All get, list, search, tag, duplicate-check, export, and reporting queries MUST route
    through this helper so Sales Reps never observe records owned by other reps.
    """
    if read_all_permission in principal.permissions:
        return stmt

    if allow_unassigned and "crm:leads:claim" in principal.permissions:
        return stmt.where(
            or_(
                model.owner_membership_id == principal.membership_id,
                model.owner_membership_id.is_(None),
            )
        )

    return stmt.where(model.owner_membership_id == principal.membership_id)


def has_parent_read_permission(
    principal: TenantPrincipalContext, entity_type: CrmEntityType
) -> bool:
    """Return True if principal can read the target parent entity type."""
    _, _, read_perm, read_all_perm, _ = _PARENT_SPEC[entity_type]
    return read_perm in principal.permissions or read_all_perm in principal.permissions


def can_moderate_parent_child(
    principal: TenantPrincipalContext, entity_type: CrmEntityType
) -> bool:
    """Return True when principal has manager/admin read_all scope over the parent record type."""
    _, _, _, read_all_perm, _ = _PARENT_SPEC[entity_type]
    return read_all_perm in principal.permissions


def parent_read_all_permission(entity_type: CrmEntityType) -> str:
    """Return the `*:read_all` permission code for a parent entity type."""
    return _PARENT_SPEC[entity_type][3]


def parent_label(entity_type: CrmEntityType, row: Any) -> str:
    """Return human-readable label for a visible parent ORM object."""
    if entity_type in (CrmEntityType.LEAD, CrmEntityType.CONTACT):
        return f"{row.first_name} {row.last_name}".strip()
    if entity_type == CrmEntityType.ACCOUNT:
        return str(row.name)
    return str(row.title)


def extract_parent_ref(row: Any) -> tuple[CrmEntityType, UUID] | None:
    """Return `(entity_type, entity_id)` for a 2C child ORM object, or None for standalone."""
    for entity_type, (_, fk_col, _, _, _) in _PARENT_SPEC.items():
        val = getattr(row, fk_col)
        if val is not None:
            return entity_type, val
    return None


def parent_fk_columns(
    entity_type: CrmEntityType | None, entity_id: UUID | None
) -> dict[str, UUID | None]:
    """Map `(entity_type, entity_id)` into the 4 mutually exclusive FK column values."""
    cols: dict[str, UUID | None] = {
        "lead_id": None,
        "account_id": None,
        "contact_id": None,
        "deal_id": None,
    }
    if entity_type is not None and entity_id is not None:
        _, fk_col, _, _, _ = _PARENT_SPEC[entity_type]
        cols[fk_col] = entity_id
    return cols


def child_parent_visible_expr(
    child_model: Any,
    principal: TenantPrincipalContext,
    *,
    allow_standalone: bool = False,
) -> ColumnElement[bool]:
    """SQL predicate enforcing that any linked parent exists, is active, and is caller-visible."""
    branches: list[ColumnElement[bool]] = []
    for parent_model, fk_col, read_perm, read_all_perm, allow_unassigned in _PARENT_SPEC.values():
        if read_perm not in principal.permissions and read_all_perm not in principal.permissions:
            continue
        fk_attr = getattr(child_model, fk_col)
        parent_stmt = select(literal(1)).where(
            parent_model.tenant_id == child_model.tenant_id,
            parent_model.id == fk_attr,
            parent_model.deleted_at.is_(None),
        )
        parent_stmt = apply_crm_visibility_filter(
            parent_stmt,
            parent_model,
            principal,
            read_all_permission=read_all_perm,
            allow_unassigned=allow_unassigned,
        )
        branches.append(and_(fk_attr.is_not(None), exists(parent_stmt)))

    if allow_standalone:
        branches.append(
            and_(
                child_model.lead_id.is_(None),
                child_model.account_id.is_(None),
                child_model.contact_id.is_(None),
                child_model.deal_id.is_(None),
            )
        )

    if not branches:
        return literal(False)
    return or_(*branches)


def task_visible_expr(principal: TenantPrincipalContext) -> ColumnElement[bool]:
    """SQL visibility predicate for crm_tasks: parent gate plus read_all vs own-scope."""
    parent_gate = child_parent_visible_expr(CrmTask, principal, allow_standalone=True)
    if "crm:tasks:read_all" in principal.permissions:
        return parent_gate
    return and_(
        parent_gate,
        or_(
            CrmTask.assigned_to_membership_id == principal.membership_id,
            CrmTask.created_by_membership_id == principal.membership_id,
        ),
    )


async def resolve_visible_parent(
    session: AsyncSession,
    principal: TenantPrincipalContext,
    *,
    entity_type: CrmEntityType,
    entity_id: UUID,
    lock_mode: Literal["none", "share"] = "none",
) -> tuple[Any, CrmParentSummaryRead]:
    """Resolve and visibility-check a parent CRM record, returning identical 404 if hidden."""
    if not has_parent_read_permission(principal, entity_type):
        raise NotFoundError("Target CRM record not found.")

    parent_model, _, _, read_all_perm, allow_unassigned = _PARENT_SPEC[entity_type]
    stmt = select(parent_model).where(
        parent_model.tenant_id == principal.active_organization_id,
        parent_model.id == entity_id,
        parent_model.deleted_at.is_(None),
    )
    stmt = apply_crm_visibility_filter(
        stmt,
        parent_model,
        principal,
        read_all_permission=read_all_perm,
        allow_unassigned=allow_unassigned,
    )
    if lock_mode == "share":
        stmt = stmt.with_for_update(read=True)

    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Target CRM record not found.")

    return row, CrmParentSummaryRead(
        type=entity_type,
        id=row.id,
        label=parent_label(entity_type, row),
    )


async def hydrate_parent_summaries(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    rows: Sequence[Any],
) -> dict[tuple[CrmEntityType, UUID], CrmParentSummaryRead]:
    """Batch-load parent summary labels for already-authorized child rows."""
    ids_by_type: dict[CrmEntityType, set[UUID]] = {t: set() for t in CrmEntityType}
    for row in rows:
        ref = extract_parent_ref(row)
        if ref is not None:
            ids_by_type[ref[0]].add(ref[1])

    summaries: dict[tuple[CrmEntityType, UUID], CrmParentSummaryRead] = {}
    for entity_type, ids in ids_by_type.items():
        if not ids:
            continue
        parent_model = _PARENT_SPEC[entity_type][0]
        fetched = (
            await session.execute(
                select(parent_model).where(
                    parent_model.tenant_id == tenant_id,
                    parent_model.id.in_(ids),
                )
            )
        ).scalars().all()
        for parent_row in fetched:
            summaries[(entity_type, parent_row.id)] = CrmParentSummaryRead(
                type=entity_type,
                id=parent_row.id,
                label=parent_label(entity_type, parent_row),
            )
    return summaries
