"""Centralized record-level visibility filter for all CRM read paths."""

from typing import Any

from sqlalchemy import Select, or_

from app.modules.authentication.dependencies import TenantPrincipalContext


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
