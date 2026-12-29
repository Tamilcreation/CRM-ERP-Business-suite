"""Service layer for Phase 3D-3c Historical AR & AP Aging reports and CSV exports."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ConflictError
from app.modules.aging.engine import run_aging_details, run_aging_summary
from app.modules.aging.schemas import (
    AgingBucketLiteral,
    AgingDetailReportRead,
    AgingDomainLiteral,
    AgingSummaryReportRead,
)
from app.modules.ar.common import (
    ASSET_TYPES,
    LIABILITY_TYPES,
    load_org_settings,
    require_gl_ready,
    resolve_system_account,
)
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.authentication.rate_limit import _enforce_redis_window_limit
from app.modules.crm.common import EXPORT_MAX_ROWS, render_csv_rows
from app.modules.finance.models import FinAccount
from app.modules.inventory_gl.posting import org_today
from app.modules.organizations.models import OrganizationSetting


async def _resolve_optional_advance_account(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting,
    domain: AgingDomainLiteral,
) -> FinAccount | None:
    """Resolve advance account if present; return None on pre-3D-3 orgs without failing."""
    override_id = (
        settings_row.receipts_default_advance_account_id
        if domain == "ar"
        else settings_row.supplier_payments_default_advance_account_id
    )
    if override_id is not None:
        acct: FinAccount | None = await session.scalar(
            select(FinAccount).where(
                FinAccount.tenant_id == tenant_id,
                FinAccount.id == override_id,
                FinAccount.deleted_at.is_(None),
            )
        )
        return acct
    subtype = "customer_advances" if domain == "ar" else "supplier_advances"
    try:
        return await resolve_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype=subtype,
            expected_types=LIABILITY_TYPES if domain == "ar" else ASSET_TYPES,
            require_contra=False,
        )
    except ConflictError:
        return None


async def _resolve_context(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    domain: AgingDomainLiteral,
    as_of_date: date | None,
) -> tuple[OrganizationSetting, date, str, str, FinAccount, FinAccount | None]:
    settings_row = await load_org_settings(session, tenant_id=tenant_id)
    currency = require_gl_ready(settings_row)
    effective_date = as_of_date if as_of_date is not None else org_today(settings_row)
    org_tz = (settings_row.timezone or "UTC").strip() or "UTC"
    if domain == "ar":
        ctrl_acct = await resolve_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="accounts_receivable",
            expected_types=ASSET_TYPES,
            require_contra=False,
        )
    else:
        ctrl_acct = await resolve_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="accounts_payable",
            expected_types=LIABILITY_TYPES,
            require_contra=False,
        )
    adv_acct = await _resolve_optional_advance_account(
        session, tenant_id=tenant_id, settings_row=settings_row, domain=domain
    )
    return settings_row, effective_date, org_tz, currency, ctrl_acct, adv_acct


async def get_ar_aging_summary(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    as_of_date: date | None = None,
    customer_id: UUID | None = None,
    bucket: AgingBucketLiteral | None = None,
    overdue_only: bool = False,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> AgingSummaryReportRead:
    tenant_id = principal.active_organization_id
    _, eff_date, org_tz, currency, ctrl_acct, adv_acct = await _resolve_context(
        session, tenant_id=tenant_id, domain="ar", as_of_date=as_of_date
    )
    return await run_aging_summary(
        session,
        domain="ar",
        tenant_id=tenant_id,
        as_of_date=eff_date,
        org_timezone=org_tz,
        currency=currency,
        control_account=ctrl_acct,
        advance_account=adv_acct,
        party_id=customer_id,
        bucket=bucket,
        overdue_only=overdue_only,
        q=q,
        limit=limit,
        offset=offset,
    )


async def get_ar_aging_details(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    as_of_date: date | None = None,
    customer_id: UUID | None = None,
    bucket: AgingBucketLiteral | None = None,
    overdue_only: bool = False,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> AgingDetailReportRead:
    tenant_id = principal.active_organization_id
    _, eff_date, org_tz, currency, _, _ = await _resolve_context(
        session, tenant_id=tenant_id, domain="ar", as_of_date=as_of_date
    )
    return await run_aging_details(
        session,
        domain="ar",
        tenant_id=tenant_id,
        as_of_date=eff_date,
        org_timezone=org_tz,
        currency=currency,
        party_id=customer_id,
        bucket=bucket,
        overdue_only=overdue_only,
        q=q,
        limit=limit,
        offset=offset,
    )


async def get_ap_aging_summary(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    as_of_date: date | None = None,
    supplier_id: UUID | None = None,
    bucket: AgingBucketLiteral | None = None,
    overdue_only: bool = False,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> AgingSummaryReportRead:
    tenant_id = principal.active_organization_id
    _, eff_date, org_tz, currency, ctrl_acct, adv_acct = await _resolve_context(
        session, tenant_id=tenant_id, domain="ap", as_of_date=as_of_date
    )
    return await run_aging_summary(
        session,
        domain="ap",
        tenant_id=tenant_id,
        as_of_date=eff_date,
        org_timezone=org_tz,
        currency=currency,
        control_account=ctrl_acct,
        advance_account=adv_acct,
        party_id=supplier_id,
        bucket=bucket,
        overdue_only=overdue_only,
        q=q,
        limit=limit,
        offset=offset,
    )


async def get_ap_aging_details(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    as_of_date: date | None = None,
    supplier_id: UUID | None = None,
    bucket: AgingBucketLiteral | None = None,
    overdue_only: bool = False,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> AgingDetailReportRead:
    tenant_id = principal.active_organization_id
    _, eff_date, org_tz, currency, _, _ = await _resolve_context(
        session, tenant_id=tenant_id, domain="ap", as_of_date=as_of_date
    )
    return await run_aging_details(
        session,
        domain="ap",
        tenant_id=tenant_id,
        as_of_date=eff_date,
        org_timezone=org_tz,
        currency=currency,
        party_id=supplier_id,
        bucket=bucket,
        overdue_only=overdue_only,
        q=q,
        limit=limit,
        offset=offset,
    )


async def _export_aging_csv(
    session: AsyncSession,
    *,
    domain: AgingDomainLiteral,
    principal: TenantPrincipalContext,
    as_of_date: date | None,
    party_id: UUID | None,
    bucket: AgingBucketLiteral | None,
    overdue_only: bool,
    q: str | None,
    request: Request | None,
) -> str:
    tenant_id = principal.active_organization_id
    await _enforce_redis_window_limit(
        key=f"ratelimit:{domain}_aging_export:{tenant_id}:{principal.user_id}",
        max_attempts=10,
        window_sec=300,
        message=f"Too many {domain.upper()} aging exports. Try again shortly.",
    )
    _, eff_date, org_tz, currency, _, _ = await _resolve_context(
        session, tenant_id=tenant_id, domain=domain, as_of_date=as_of_date
    )
    report = await run_aging_details(
        session,
        domain=domain,
        tenant_id=tenant_id,
        as_of_date=eff_date,
        org_timezone=org_tz,
        currency=currency,
        party_id=party_id,
        bucket=bucket,
        overdue_only=overdue_only,
        q=q,
        limit=EXPORT_MAX_ROWS,
        offset=0,
    )
    if report.total_documents > EXPORT_MAX_ROWS:
        raise BadRequestError(
            f"Export exceeds the {EXPORT_MAX_ROWS}-row limit "
            f"({report.total_documents} rows matched). Narrow filters."
        )
    headers = [
        "as_of_date",
        "domain",
        "document_id",
        "document_number",
        "external_reference",
        "party_id",
        "party_code",
        "party_name",
        "accounting_date",
        "due_date",
        "currency",
        "original_amount",
        "increasing_notes_amount",
        "decreasing_notes_amount",
        "net_note_adjustments",
        "net_applied_amount",
        "outstanding_amount",
        "days_overdue",
        "bucket",
    ]
    rows: list[list[object]] = [
        [
            item.as_of_date.isoformat(),
            domain,
            str(item.document_id),
            item.document_number or "DRAFT",
            item.external_reference or "",
            str(item.party_id),
            item.party_code or "",
            item.party_name,
            item.accounting_date.isoformat(),
            item.due_date.isoformat() if item.due_date else "",
            item.currency,
            item.original_amount,
            item.increasing_notes_amount,
            item.decreasing_notes_amount,
            item.net_note_adjustments,
            item.net_applied_amount,
            item.outstanding_amount,
            "" if item.days_overdue is None else item.days_overdue,
            item.bucket,
        ]
        for item in report.items
    ]
    csv_text = render_csv_rows(headers, rows)
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action=f"finance.{domain}_aging.exported",
        resource_type=f"{domain}_aging_report",
        resource_id=tenant_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "as_of_date": eff_date.isoformat(),
            "row_count": len(rows),
            "bucket": bucket,
            "overdue_only": overdue_only,
            "party_filtered": party_id is not None,
        },
    )
    return csv_text


async def export_ar_aging_csv(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    as_of_date: date | None = None,
    customer_id: UUID | None = None,
    bucket: AgingBucketLiteral | None = None,
    overdue_only: bool = False,
    q: str | None = None,
    request: Request | None = None,
) -> str:
    return await _export_aging_csv(
        session,
        domain="ar",
        principal=principal,
        as_of_date=as_of_date,
        party_id=customer_id,
        bucket=bucket,
        overdue_only=overdue_only,
        q=q,
        request=request,
    )


async def export_ap_aging_csv(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    as_of_date: date | None = None,
    supplier_id: UUID | None = None,
    bucket: AgingBucketLiteral | None = None,
    overdue_only: bool = False,
    q: str | None = None,
    request: Request | None = None,
) -> str:
    return await _export_aging_csv(
        session,
        domain="ap",
        principal=principal,
        as_of_date=as_of_date,
        party_id=supplier_id,
        bucket=bucket,
        overdue_only=overdue_only,
        q=q,
        request=request,
    )
