"""Service layer for tenant-scoped Tax & GST rate definitions (`fin_tax_rates`)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import Request
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.ar.common import (
    ASSET_TYPES,
    LIABILITY_TYPES,
    conflict,
    count_issued_references_for_tax_rate,
    require_idempotency_key,
    require_permission,
    unprocessable_entity,
    validate_tax_account_if_set,
)
from app.modules.ar.models import FinTaxRate, TaxRegime
from app.modules.ar.schemas import (
    TaxRateCreate,
    TaxRateListRead,
    TaxRateRead,
    TaxRateUpdate,
)
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.common import escape_like_pattern
from app.modules.sales.models import SalesProduct


def _to_read(row: FinTaxRate) -> TaxRateRead:
    return TaxRateRead.model_validate(row)


async def _validate_tax_rate_accounts(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    out_cgst: UUID | None,
    out_sgst: UUID | None,
    out_igst: UUID | None,
    in_cgst: UUID | None,
    in_sgst: UUID | None,
    in_igst: UUID | None,
) -> None:
    await validate_tax_account_if_set(
        session,
        tenant_id=tenant_id,
        account_id=out_cgst,
        expected_types=LIABILITY_TYPES,
        label="output_cgst",
    )
    await validate_tax_account_if_set(
        session,
        tenant_id=tenant_id,
        account_id=out_sgst,
        expected_types=LIABILITY_TYPES,
        label="output_sgst",
    )
    await validate_tax_account_if_set(
        session,
        tenant_id=tenant_id,
        account_id=out_igst,
        expected_types=LIABILITY_TYPES,
        label="output_igst",
    )
    await validate_tax_account_if_set(
        session,
        tenant_id=tenant_id,
        account_id=in_cgst,
        expected_types=ASSET_TYPES,
        label="input_cgst",
    )
    await validate_tax_account_if_set(
        session,
        tenant_id=tenant_id,
        account_id=in_sgst,
        expected_types=ASSET_TYPES,
        label="input_sgst",
    )
    await validate_tax_account_if_set(
        session,
        tenant_id=tenant_id,
        account_id=in_igst,
        expected_types=ASSET_TYPES,
        label="input_igst",
    )


async def list_tax_rates(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    q: str | None = None,
    tax_regime: TaxRegime | None = None,
    is_active: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> TaxRateListRead:
    """List tenant-scoped tax rates with optional filters."""
    tenant_id = principal.active_organization_id
    stmt = select(FinTaxRate).where(
        FinTaxRate.tenant_id == tenant_id,
        FinTaxRate.deleted_at.is_(None),
    )
    if tax_regime is not None:
        stmt = stmt.where(FinTaxRate.tax_regime == tax_regime.value)
    if is_active is not None:
        stmt = stmt.where(FinTaxRate.is_active.is_(is_active))
    if q and q.strip():
        pat = escape_like_pattern(q.strip())
        stmt = stmt.where(
            or_(
                FinTaxRate.code.ilike(pat, escape="\\"),
                FinTaxRate.name.ilike(pat, escape="\\"),
            )
        )
    total = int(
        (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    )
    rows = list(
        (
            await session.execute(
                stmt.order_by(FinTaxRate.code.asc(), FinTaxRate.effective_from.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return TaxRateListRead(
        items=[_to_read(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


async def create_tax_rate(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: TaxRateCreate,
    idempotency_key: str | None,
    request: Request | None = None,
) -> TaxRateRead:
    """Create a tax/GST rate definition (no standard GST rate set auto-seeded — A4)."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="fin.tax.create",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission(principal, "finance:taxes:manage")
        return TaxRateRead.model_validate(replay.body)

    await _validate_tax_rate_accounts(
        session,
        tenant_id=tenant_id,
        out_cgst=payload.output_cgst_account_id,
        out_sgst=payload.output_sgst_account_id,
        out_igst=payload.output_igst_account_id,
        in_cgst=payload.input_cgst_account_id,
        in_sgst=payload.input_sgst_account_id,
        in_igst=payload.input_igst_account_id,
    )

    row = FinTaxRate(
        tenant_id=tenant_id,
        code=payload.code,
        name=payload.name,
        tax_regime=payload.tax_regime.value,
        rate_pct=payload.rate_pct,
        cgst_rate_pct=payload.cgst_rate_pct,
        sgst_rate_pct=payload.sgst_rate_pct,
        igst_rate_pct=payload.igst_rate_pct,
        output_cgst_account_id=payload.output_cgst_account_id,
        output_sgst_account_id=payload.output_sgst_account_id,
        output_igst_account_id=payload.output_igst_account_id,
        input_cgst_account_id=payload.input_cgst_account_id,
        input_sgst_account_id=payload.input_sgst_account_id,
        input_igst_account_id=payload.input_igst_account_id,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
        is_reverse_charge_eligible=payload.is_reverse_charge_eligible,
        is_active=payload.is_active,
        version=1,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(row)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(f"Tax rate code '{payload.code}' already exists.") from exc

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.tax_rate.created",
        resource_type="fin_tax_rate",
        resource_id=row.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "code": row.code,
            "tax_regime": row.tax_regime,
            "rate_pct": str(row.rate_pct),
        },
    )
    dto = _to_read(row)
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=201,
        response_body=dto.model_dump(mode="json"),
    )
    return dto


_PROTECTED_RATE_FIELDS = (
    "tax_regime",
    "rate_pct",
    "cgst_rate_pct",
    "sgst_rate_pct",
    "igst_rate_pct",
    "effective_from",
)


async def update_tax_rate(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    rate_id: UUID,
    payload: TaxRateUpdate,
    request: Request | None = None,
) -> TaxRateRead:
    """Update a tax rate; rate/regime fields lock once referenced by issued docs."""
    tenant_id = principal.active_organization_id
    stmt = select(FinTaxRate).where(
        FinTaxRate.tenant_id == tenant_id,
        FinTaxRate.id == rate_id,
        FinTaxRate.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Tax rate not found.")
    if row.version != payload.expected_version:
        raise ConflictError("Tax rate was modified concurrently. Reload and retry.")

    fields_set = payload.model_fields_set
    if any(f in fields_set for f in _PROTECTED_RATE_FIELDS):
        issued_refs = await count_issued_references_for_tax_rate(
            session, tenant_id=tenant_id, tax_rate_id=row.id
        )
        if issued_refs > 0:
            raise conflict(
                "Tax rate classification/percentage cannot change after issued documents use it. "
                "Create a new tax rate with a new effective_from date instead.",
                code="tax_rate_locked_in_use",
            )

    new_regime = payload.tax_regime.value if payload.tax_regime is not None else row.tax_regime
    new_rate = payload.rate_pct if payload.rate_pct is not None else row.rate_pct
    new_cgst = payload.cgst_rate_pct if payload.cgst_rate_pct is not None else row.cgst_rate_pct
    new_sgst = payload.sgst_rate_pct if payload.sgst_rate_pct is not None else row.sgst_rate_pct
    new_igst = payload.igst_rate_pct if payload.igst_rate_pct is not None else row.igst_rate_pct
    new_eff_from = (
        payload.effective_from if payload.effective_from is not None else row.effective_from
    )
    new_eff_to = payload.effective_to if "effective_to" in fields_set else row.effective_to

    if new_eff_to is not None and new_eff_to < new_eff_from:
        raise unprocessable_entity("effective_to must be >= effective_from.")
    if new_regime == TaxRegime.GST.value:
        if new_cgst + new_sgst != new_rate or new_igst != new_rate:
            raise unprocessable_entity(
                "For GST rates, cgst + sgst must equal rate_pct and igst must equal rate_pct."
            )
    elif any(v != Decimal("0") for v in (new_rate, new_cgst, new_sgst, new_igst)):
        raise unprocessable_entity(f"tax_regime '{new_regime}' must have 0% rate in Phase 3D-1.")

    out_cgst = (
        payload.output_cgst_account_id
        if "output_cgst_account_id" in fields_set
        else row.output_cgst_account_id
    )
    out_sgst = (
        payload.output_sgst_account_id
        if "output_sgst_account_id" in fields_set
        else row.output_sgst_account_id
    )
    out_igst = (
        payload.output_igst_account_id
        if "output_igst_account_id" in fields_set
        else row.output_igst_account_id
    )
    in_cgst = (
        payload.input_cgst_account_id
        if "input_cgst_account_id" in fields_set
        else row.input_cgst_account_id
    )
    in_sgst = (
        payload.input_sgst_account_id
        if "input_sgst_account_id" in fields_set
        else row.input_sgst_account_id
    )
    in_igst = (
        payload.input_igst_account_id
        if "input_igst_account_id" in fields_set
        else row.input_igst_account_id
    )
    await _validate_tax_rate_accounts(
        session,
        tenant_id=tenant_id,
        out_cgst=out_cgst,
        out_sgst=out_sgst,
        out_igst=out_igst,
        in_cgst=in_cgst,
        in_sgst=in_sgst,
        in_igst=in_igst,
    )

    was_active = row.is_active
    if payload.name is not None:
        cleaned_name = payload.name.strip()
        if not cleaned_name:
            raise unprocessable_entity("name cannot be blank.")
        row.name = cleaned_name
    row.tax_regime = new_regime
    row.rate_pct = new_rate
    row.cgst_rate_pct = new_cgst
    row.sgst_rate_pct = new_sgst
    row.igst_rate_pct = new_igst
    row.effective_from = new_eff_from
    row.effective_to = new_eff_to
    row.output_cgst_account_id = out_cgst
    row.output_sgst_account_id = out_sgst
    row.output_igst_account_id = out_igst
    row.input_cgst_account_id = in_cgst
    row.input_sgst_account_id = in_sgst
    row.input_igst_account_id = in_igst
    if payload.is_reverse_charge_eligible is not None:
        row.is_reverse_charge_eligible = payload.is_reverse_charge_eligible
    if payload.is_active is not None:
        row.is_active = payload.is_active
    row.version += 1
    row.updated_by = principal.user_id
    await session.flush()
    await session.refresh(row, attribute_names=["updated_at"])

    action = (
        "finance.tax_rate.deactivated"
        if (was_active and not row.is_active)
        else "finance.tax_rate.updated"
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action=action,
        resource_type="fin_tax_rate",
        resource_id=row.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"code": row.code, "is_active": row.is_active, "rate_pct": str(row.rate_pct)},
    )
    return _to_read(row)


async def delete_tax_rate(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    rate_id: UUID,
    expected_version: int,
    request: Request | None = None,
) -> None:
    """Soft-delete an unused tax rate under `expected_version`."""
    tenant_id = principal.active_organization_id
    stmt = select(FinTaxRate).where(
        FinTaxRate.tenant_id == tenant_id,
        FinTaxRate.id == rate_id,
        FinTaxRate.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Tax rate not found.")
    if row.version != expected_version:
        raise ConflictError("Tax rate was modified concurrently. Reload and retry.")

    issued_refs = await count_issued_references_for_tax_rate(
        session, tenant_id=tenant_id, tax_rate_id=row.id
    )
    prod_ref = await session.scalar(
        select(SalesProduct.id)
        .where(
            SalesProduct.tenant_id == tenant_id,
            SalesProduct.default_tax_rate_id == row.id,
            SalesProduct.deleted_at.is_(None),
        )
        .limit(1)
    )
    if issued_refs > 0 or prod_ref is not None:
        raise conflict(
            "Tax rate is referenced by products or documents and cannot be deleted. "
            "Deactivate it instead.",
            code="tax_rate_in_use",
        )

    row.deleted_at = datetime.now(UTC)
    row.is_active = False
    row.version += 1
    row.updated_by = principal.user_id
    await session.flush()
    await session.refresh(row, attribute_names=["updated_at"])

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.tax_rate.deactivated",
        resource_type="fin_tax_rate",
        resource_id=row.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"code": row.code, "deleted": True},
    )
