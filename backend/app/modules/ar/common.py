"""Shared Phase 3D-1 AR guards, system-account resolution (A6, A19), and helpers."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, BadRequestError, ForbiddenError
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.finance.models import AccountType, FinAccount, FinFiscalPeriod, FinFiscalYear
from app.modules.organizations.models import OrganizationSetting

_SYSTEM_ACCT_FIELD_BY_SUBTYPE: dict[str, str] = {
    "accounts_receivable": "ar_control_account_id",
    "sales_revenue": "default_sales_revenue_account_id",
    "service_revenue": "default_service_revenue_account_id",
    "sales_contra": "sales_contra_account_id",
    "round_off_income": "round_off_income_account_id",
    "round_off_expense": "round_off_expense_account_id",
}


def unprocessable_entity(message: str, *, code: str = "validation_error") -> AppError:
    """Return a structured HTTP 422 AppError."""
    return AppError(message, code=code, status_code=422)


def conflict(message: str, *, code: str = "conflict") -> AppError:
    """Return a structured HTTP 409 AppError."""
    return AppError(message, code=code, status_code=409)


def require_permission(principal: TenantPrincipalContext, code: str) -> None:
    """Enforce caller holds `<module>:<resource>:<action>` permission."""
    if code not in principal.permissions:
        raise ForbiddenError(f"Missing required permission '{code}'.")


def require_idempotency_key(raw_key: str | None) -> str:
    """Require a non-blank Idempotency-Key header."""
    if not raw_key or not raw_key.strip():
        raise BadRequestError("Idempotency-Key header is required.")
    return raw_key.strip()


async def load_org_settings(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    for_share: bool = False,
) -> OrganizationSetting:
    """Load tenant OrganizationSetting row (optionally FOR SHARE on PostgreSQL)."""
    stmt = select(OrganizationSetting).where(OrganizationSetting.tenant_id == tenant_id)
    if for_share and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise conflict("Organization settings not found.", code="org_settings_missing")
    return row


def require_gl_ready(settings_row: OrganizationSetting) -> str:
    """Ensure Finance GL is initialized & posting enabled; return functional currency (A19)."""
    if (
        settings_row.gl_initialized_at is None
        or not settings_row.gl_posting_enabled
        or not settings_row.gl_functional_currency
    ):
        raise conflict(
            "Finance GL is not initialized or posting is disabled. "
            "Initialize Finance before issuing AR documents.",
            code="gl_not_initialized",
        )
    return settings_row.gl_functional_currency


def validate_account_for_posting(
    acct: FinAccount | None,
    *,
    expected_types: frozenset[str],
    label: str,
    require_contra: bool | None = None,
) -> FinAccount:
    """Validate mapped GL account is active, non-deleted, non-group, and expected type (A6)."""
    if acct is None or acct.deleted_at is not None:
        raise conflict(
            f"Mapped GL account for '{label}' does not exist or was deleted.",
            code="invalid_account_mapping",
        )
    if not acct.is_active:
        raise conflict(
            f"Mapped GL account '{acct.code}' ({label}) is inactive.",
            code="invalid_account_mapping",
        )
    if acct.is_group:
        raise conflict(
            f"Mapped GL account '{acct.code}' ({label}) is a group account and cannot be posted.",
            code="invalid_account_mapping",
        )
    if acct.account_type not in expected_types:
        allowed = ", ".join(sorted(expected_types))
        raise conflict(
            f"Mapped GL account '{acct.code}' ({label}) has type '{acct.account_type}', "
            f"expected one of: {allowed}.",
            code="invalid_account_mapping",
        )
    if require_contra is not None and acct.is_contra is not require_contra:
        raise conflict(
            f"Mapped GL account '{acct.code}' ({label}) has invalid contra classification.",
            code="invalid_account_mapping",
        )
    return acct


async def resolve_system_account(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting,
    subtype: str,
    expected_types: frozenset[str],
    require_contra: bool | None = None,
    for_share: bool = False,
) -> FinAccount:
    """Resolve a system GL account via settings override first, else unique `account_subtype`.

    Never relies on editable account `code` (A19). Returns clean 409 on missing/invalid mapping.
    """
    explicit_field = _SYSTEM_ACCT_FIELD_BY_SUBTYPE.get(subtype)
    explicit_id: UUID | None = (
        getattr(settings_row, explicit_field, None) if explicit_field else None
    )

    stmt = select(FinAccount).where(
        FinAccount.tenant_id == tenant_id,
        FinAccount.deleted_at.is_(None),
    )
    if explicit_id is not None:
        stmt = stmt.where(FinAccount.id == explicit_id)
    else:
        stmt = stmt.where(FinAccount.account_subtype == subtype)
    if for_share and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)

    rows = list((await session.execute(stmt)).scalars().all())
    if len(rows) == 0:
        raise conflict(
            f"Required GL system account mapping for '{subtype}' is missing. "
            "Configure it in Organization Settings or run backfill.",
            code="invalid_account_mapping",
        )
    if len(rows) > 1:
        raise conflict(
            f"Multiple GL accounts match subtype '{subtype}'. "
            "Select an explicit account mapping in Organization Settings.",
            code="invalid_account_mapping",
        )
    return validate_account_for_posting(
        rows[0],
        expected_types=expected_types,
        label=subtype,
        require_contra=require_contra,
    )


async def resolve_fiscal_year_and_period(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    doc_date: date,
    for_share: bool = False,
) -> tuple[FinFiscalYear, FinFiscalPeriod]:
    """Resolve the fiscal year and monthly period covering `doc_date` (409 if missing)."""
    p_row = (
        await session.execute(
            select(FinFiscalPeriod.id, FinFiscalPeriod.fiscal_year_id).where(
                FinFiscalPeriod.tenant_id == tenant_id,
                FinFiscalPeriod.start_date <= doc_date,
                FinFiscalPeriod.end_date >= doc_date,
            )
        )
    ).first()
    if p_row is None:
        raise conflict(
            f"No fiscal period covers date {doc_date.isoformat()}. Create the fiscal year first.",
            code="fiscal_period_not_found",
        )
    period_id: UUID = p_row[0]
    fy_id: UUID = p_row[1]

    fy_stmt = select(FinFiscalYear).where(
        FinFiscalYear.tenant_id == tenant_id,
        FinFiscalYear.id == fy_id,
    )
    p_stmt = select(FinFiscalPeriod).where(
        FinFiscalPeriod.tenant_id == tenant_id,
        FinFiscalPeriod.id == period_id,
    )
    if for_share and session.get_bind().dialect.name == "postgresql":
        fy_stmt = fy_stmt.with_for_update(read=True)
        p_stmt = p_stmt.with_for_update(read=True)
    fy = (await session.execute(fy_stmt)).scalar_one()
    period = (await session.execute(p_stmt)).scalar_one()
    return fy, period


async def lock_account_for_share(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    account_id: UUID,
) -> FinAccount | None:
    """Lock and return one active non-deleted FinAccount (FOR SHARE on PG)."""
    stmt = select(FinAccount).where(
        FinAccount.tenant_id == tenant_id,
        FinAccount.id == account_id,
        FinAccount.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    return (await session.execute(stmt)).scalar_one_or_none()


async def validate_tax_account_if_set(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    account_id: UUID | None,
    expected_types: frozenset[str],
    label: str,
) -> None:
    """Validate optional tax rate GL mapping when non-null (A6)."""
    if account_id is None:
        return
    acct = await lock_account_for_share(session, tenant_id=tenant_id, account_id=account_id)
    validate_account_for_posting(acct, expected_types=expected_types, label=label)


ASSET_TYPES = frozenset({AccountType.ASSET.value})
LIABILITY_TYPES = frozenset({AccountType.LIABILITY.value})
EQUITY_TYPES = frozenset({AccountType.EQUITY.value})
REVENUE_TYPES = frozenset({AccountType.REVENUE.value})
EXPENSE_TYPES = frozenset({AccountType.EXPENSE.value})


async def count_issued_references_for_tax_rate(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    tax_rate_id: UUID,
) -> int:
    """Count issued/void invoice or note lines referencing `tax_rate_id`."""
    from app.modules.ar.models import (
        ArCreditDebitNote,
        ArCreditDebitNoteLine,
        ArInvoice,
        ArInvoiceLine,
        InvoiceStatus,
    )

    inv_cnt = int(
        (
            await session.scalar(
                select(func.count())
                .select_from(ArInvoiceLine)
                .join(
                    ArInvoice,
                    (ArInvoice.tenant_id == ArInvoiceLine.tenant_id)
                    & (ArInvoice.id == ArInvoiceLine.invoice_id),
                )
                .where(
                    ArInvoiceLine.tenant_id == tenant_id,
                    ArInvoiceLine.tax_rate_id == tax_rate_id,
                    ArInvoice.status.in_((InvoiceStatus.ISSUED.value, InvoiceStatus.VOID.value)),
                )
            )
        )
        or 0
    )
    note_cnt = int(
        (
            await session.scalar(
                select(func.count())
                .select_from(ArCreditDebitNoteLine)
                .join(
                    ArCreditDebitNote,
                    (ArCreditDebitNote.tenant_id == ArCreditDebitNoteLine.tenant_id)
                    & (ArCreditDebitNote.id == ArCreditDebitNoteLine.note_id),
                )
                .where(
                    ArCreditDebitNoteLine.tenant_id == tenant_id,
                    ArCreditDebitNoteLine.tax_rate_id == tax_rate_id,
                    ArCreditDebitNote.status.in_(
                        (InvoiceStatus.ISSUED.value, InvoiceStatus.VOID.value)
                    ),
                )
            )
        )
        or 0
    )
    return inv_cnt + note_cnt


def format_decimal_str(value: Decimal) -> str:
    """Render Decimal consistently for CSV/audit output."""
    return str(value)
