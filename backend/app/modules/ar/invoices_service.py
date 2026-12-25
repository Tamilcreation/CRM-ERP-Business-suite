"""Service layer for AR Invoices: draft CRUD, from-order, issue, and void (A1-A22)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import Request
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.ar.common import (
    ASSET_TYPES,
    EXPENSE_TYPES,
    LIABILITY_TYPES,
    REVENUE_TYPES,
    conflict,
    load_org_settings,
    lock_account_for_share,
    require_gl_ready,
    require_idempotency_key,
    require_permission,
    resolve_fiscal_year_and_period,
    resolve_system_account,
    unprocessable_entity,
    validate_account_for_posting,
)
from app.modules.ar.gst import (
    resolve_place_of_supply,
    validate_gstin,
    validate_hsn_sac_code,
)
from app.modules.ar.models import (
    ArCreditDebitNote,
    ArInvoice,
    ArInvoiceLine,
    ArSequenceDocType,
    EinvoiceApplicability,
    FinTaxRate,
    InvoiceStatus,
    TaxRegistrationType,
)
from app.modules.ar.money import (
    ZERO,
    ArLineAmounts,
    PriceMode,
    RoundingMode,
    compute_ar_document_totals,
    compute_ar_line_amounts,
)
from app.modules.ar.numbering import (
    allocate_ar_document_number,
    check_ar_date_not_before_last_issued,
)
from app.modules.ar.schemas import (
    ArInvoiceCreate,
    ArInvoiceDetailRead,
    ArInvoiceFromOrderRequest,
    ArInvoiceLineInput,
    ArInvoiceLineRead,
    ArInvoiceListRead,
    ArInvoiceRead,
    ArInvoiceUpdate,
    ArIssueRequest,
    ArVoidRequest,
)
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.common import escape_like_pattern
from app.modules.crm.models import CrmAccount, CrmContact
from app.modules.finance.models import (
    FinFiscalPeriod,
    FinJournalEntry,
    FinJournalLine,
    FinSequenceDocType,
    JournalEntryStatus,
    JournalSourceModule,
    PartnerType,
)
from app.modules.finance.numbering import allocate_finance_document_number
from app.modules.finance.posting_service import check_period_postable, post_system_journal_entry
from app.modules.finance.schemas import JournalLineInput
from app.modules.organizations.models import Branch, Organization, OrganizationSetting
from app.modules.sales.models import (
    InvoicingStatus,
    ProductType,
    SalesOrder,
    SalesOrderLine,
    SalesOrderStatus,
    SalesProduct,
)

_ALLOWED_SO_INVOICING_STATUSES = (
    InvoicingStatus.READY_FOR_INVOICING.value,
    InvoicingStatus.HANDED_OFF.value,
    InvoicingStatus.PARTIALLY_INVOICED.value,
)


def _extract_state_from_address(addr: dict[str, object] | None) -> str | None:
    if not addr:
        return None
    raw = addr.get("state_code")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return None


async def _load_invoice_lines(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    invoice_id: UUID,
    for_update: bool = False,
) -> list[ArInvoiceLine]:
    stmt = (
        select(ArInvoiceLine)
        .where(
            ArInvoiceLine.tenant_id == tenant_id,
            ArInvoiceLine.invoice_id == invoice_id,
        )
        .order_by(ArInvoiceLine.line_number.asc(), ArInvoiceLine.id.asc())
    )
    if for_update and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    return list((await session.execute(stmt)).scalars().all())


async def _serialize_detail(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    inv: ArInvoice,
    lines: Sequence[ArInvoiceLine] | None = None,
) -> ArInvoiceDetailRead:
    line_rows = (
        list(lines)
        if lines is not None
        else await _load_invoice_lines(session, tenant_id=tenant_id, invoice_id=inv.id)
    )
    header = ArInvoiceRead.model_validate(inv)
    paid_map = await _get_derived_paid_map(session, tenant_id=tenant_id, invoice_ids=[inv.id])
    derived_paid = paid_map.get(inv.id, ZERO)
    if derived_paid != header.amount_paid:
        header = header.model_copy(update={"amount_paid": derived_paid})
    return ArInvoiceDetailRead(
        **header.model_dump(),
        contact_id=inv.contact_id,
        place_of_supply_override_reason=inv.place_of_supply_override_reason,
        supplier_legal_name_snapshot=inv.supplier_legal_name_snapshot,
        supplier_gstin_snapshot=inv.supplier_gstin_snapshot,
        supplier_state_code_snapshot=inv.supplier_state_code_snapshot,
        supplier_address_snapshot=inv.supplier_address_snapshot,
        customer_gstin_snapshot=inv.customer_gstin_snapshot,
        customer_tax_reg_type_snapshot=inv.customer_tax_reg_type_snapshot,
        customer_state_code_snapshot=inv.customer_state_code_snapshot,
        billing_address_snapshot=inv.billing_address_snapshot,
        shipping_address_snapshot=inv.shipping_address_snapshot,
        einvoice_irn=inv.einvoice_irn,
        einvoice_ack_no=inv.einvoice_ack_no,
        einvoice_ack_at=inv.einvoice_ack_at,
        einvoice_status=inv.einvoice_status,
        eway_bill_number=inv.eway_bill_number,
        creator_membership_id=inv.creator_membership_id,
        issued_by_membership_id=inv.issued_by_membership_id,
        voided_by_membership_id=inv.voided_by_membership_id,
        closed_period_override_reason=inv.closed_period_override_reason,
        notes=inv.notes,
        lines=[ArInvoiceLineRead.model_validate(ln) for ln in line_rows],
    )


async def _get_derived_paid_map(
    session: AsyncSession, *, tenant_id: UUID, invoice_ids: list[UUID]
) -> dict[UUID, Decimal]:
    """Read current net applied receipts (A - U) per invoice without mutating ar_invoices."""
    if not invoice_ids:
        return {}
    from app.modules.payments.common import get_net_applied_by_invoice

    return await get_net_applied_by_invoice(
        session, tenant_id=tenant_id, invoice_ids=invoice_ids, as_of_date=None
    )


async def _get_billed_qty_by_so_line(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    so_line_ids: Sequence[UUID],
) -> dict[UUID, Decimal]:
    """Sum billed qty strictly from issued, non-void invoice lines (A2, A12, A15)."""
    unique_ids = list(set(so_line_ids))
    if not unique_ids:
        return {}
    rows = (
        await session.execute(
            select(
                ArInvoiceLine.sales_order_line_id,
                func.coalesce(func.sum(ArInvoiceLine.quantity), Decimal("0.0000")),
            )
            .join(
                ArInvoice,
                (ArInvoice.tenant_id == ArInvoiceLine.tenant_id)
                & (ArInvoice.id == ArInvoiceLine.invoice_id),
            )
            .where(
                ArInvoiceLine.tenant_id == tenant_id,
                ArInvoiceLine.sales_order_line_id.in_(unique_ids),
                ArInvoice.status == InvoiceStatus.ISSUED.value,
                ArInvoice.deleted_at.is_(None),
            )
            .group_by(ArInvoiceLine.sales_order_line_id)
        )
    ).all()
    return {so_line_id: Decimal(total) for so_line_id, total in rows if so_line_id is not None}


async def recompute_sales_order_invoicing_status(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    sales_order_id: UUID,
    actor_user_id: UUID | None = None,
    latest_invoice_number: str | None = None,
) -> SalesOrder:
    """Single authoritative recompute of `sales_orders.invoicing_status` (A2, A21).

    Called on both AR invoice `/issue` and `/void`. Never affected by credit/debit notes.
    """
    so_stmt = select(SalesOrder).where(
        SalesOrder.tenant_id == tenant_id,
        SalesOrder.id == sales_order_id,
        SalesOrder.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        so_stmt = so_stmt.with_for_update()
    order = (await session.execute(so_stmt)).scalar_one_or_none()
    if order is None:
        raise NotFoundError("Linked sales order not found.")

    so_lines = list(
        (
            await session.execute(
                select(SalesOrderLine)
                .where(
                    SalesOrderLine.tenant_id == tenant_id,
                    SalesOrderLine.order_id == order.id,
                )
                .order_by(SalesOrderLine.id.asc())
            )
        )
        .scalars()
        .all()
    )
    billed_map = await _get_billed_qty_by_so_line(
        session, tenant_id=tenant_id, so_line_ids=[ln.id for ln in so_lines]
    )
    total_billed = sum(billed_map.values(), Decimal("0.0000"))
    all_fully_billed = bool(so_lines) and all(
        billed_map.get(ln.id, Decimal("0.0000")) >= ln.quantity for ln in so_lines
    )

    if total_billed == Decimal("0.0000"):
        new_status = (
            InvoicingStatus.HANDED_OFF.value
            if order.invoicing_handoff_at is not None
            else InvoicingStatus.READY_FOR_INVOICING.value
        )
    elif all_fully_billed:
        new_status = InvoicingStatus.INVOICED.value
        if order.invoicing_handoff_at is None:
            order.invoicing_handoff_at = datetime.now(UTC)
    else:
        new_status = InvoicingStatus.PARTIALLY_INVOICED.value
        if order.invoicing_handoff_at is None:
            order.invoicing_handoff_at = datetime.now(UTC)

    order.invoicing_status = new_status
    if latest_invoice_number is not None:
        order.external_invoice_ref = latest_invoice_number
    order.version += 1
    if actor_user_id is not None:
        order.updated_by = actor_user_id
    await session.flush()
    return order


async def _load_locked_branch_and_party(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    branch_id: UUID | None,
    crm_account_id: UUID,
    contact_id: UUID | None,
) -> tuple[Branch | None, CrmAccount, CrmContact | None]:
    branch: Branch | None = None
    if branch_id is not None:
        b_stmt = select(Branch).where(
            Branch.tenant_id == tenant_id,
            Branch.id == branch_id,
            Branch.deleted_at.is_(None),
        )
        if session.get_bind().dialect.name == "postgresql":
            b_stmt = b_stmt.with_for_update(read=True)
        branch = (await session.execute(b_stmt)).scalar_one_or_none()
        if branch is None:
            raise NotFoundError("Branch not found.")

    a_stmt = select(CrmAccount).where(
        CrmAccount.tenant_id == tenant_id,
        CrmAccount.id == crm_account_id,
        CrmAccount.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        a_stmt = a_stmt.with_for_update(read=True)
    account = (await session.execute(a_stmt)).scalar_one_or_none()
    if account is None:
        raise NotFoundError("Customer account not found.")

    contact: CrmContact | None = None
    if contact_id is not None:
        c_stmt = select(CrmContact).where(
            CrmContact.tenant_id == tenant_id,
            CrmContact.id == contact_id,
            CrmContact.deleted_at.is_(None),
        )
        if session.get_bind().dialect.name == "postgresql":
            c_stmt = c_stmt.with_for_update(read=True)
        contact = (await session.execute(c_stmt)).scalar_one_or_none()
        if contact is None:
            raise NotFoundError("Contact not found.")
    return branch, account, contact


async def _load_tax_rates_map(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    rate_ids: Sequence[UUID | None],
) -> dict[UUID, FinTaxRate]:
    sorted_ids = sorted({rid for rid in rate_ids if rid is not None}, key=str)
    if not sorted_ids:
        return {}
    stmt = (
        select(FinTaxRate)
        .where(
            FinTaxRate.tenant_id == tenant_id,
            FinTaxRate.id.in_(sorted_ids),
            FinTaxRate.deleted_at.is_(None),
        )
        .order_by(FinTaxRate.id.asc())
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    found = {r.id: r for r in (await session.execute(stmt)).scalars().all()}
    missing = [str(rid) for rid in sorted_ids if rid not in found]
    if missing:
        raise NotFoundError(f"Tax rate(s) not found: {', '.join(missing)}.")
    return found


async def _load_products_map(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    product_ids: Sequence[UUID | None],
) -> dict[UUID, SalesProduct]:
    sorted_ids = sorted({pid for pid in product_ids if pid is not None}, key=str)
    if not sorted_ids:
        return {}
    stmt = (
        select(SalesProduct)
        .where(
            SalesProduct.tenant_id == tenant_id,
            SalesProduct.id.in_(sorted_ids),
            SalesProduct.deleted_at.is_(None),
        )
        .order_by(SalesProduct.id.asc())
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    return {p.id: p for p in (await session.execute(stmt)).scalars().all()}


def _resolve_supplier_gst_state(
    settings_row: OrganizationSetting, branch: Branch | None
) -> str | None:
    if branch is not None and branch.state_code:
        return branch.state_code
    return settings_row.gst_state_code


def _resolve_supplier_gstin(settings_row: OrganizationSetting, branch: Branch | None) -> str | None:
    if branch is not None and branch.gstin:
        return branch.gstin
    return settings_row.gstin


async def _build_invoice_lines(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting,
    line_inputs: Sequence[ArInvoiceLineInput],
    supply_type: str,
    price_mode: PriceMode,
    invoice_date: date,
    for_share_accounts: bool = False,
) -> tuple[list[ArInvoiceLine], list[ArLineAmounts]]:
    products = await _load_products_map(
        session, tenant_id=tenant_id, product_ids=[ln.product_id for ln in line_inputs]
    )
    effective_rate_ids: list[UUID | None] = []
    for ln in line_inputs:
        prod = products.get(ln.product_id) if ln.product_id else None
        effective_rate_ids.append(ln.tax_rate_id or (prod.default_tax_rate_id if prod else None))
    tax_rates = await _load_tax_rates_map(session, tenant_id=tenant_id, rate_ids=effective_rate_ids)

    default_sales_rev = None
    default_svc_rev = None
    if any(ln.revenue_account_id is None and ln.product_type == "good" for ln in line_inputs):
        default_sales_rev = await resolve_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="sales_revenue",
            expected_types=REVENUE_TYPES,
            require_contra=False,
            for_share=for_share_accounts,
        )
    if any(ln.revenue_account_id is None and ln.product_type == "service" for ln in line_inputs):
        default_svc_rev = await resolve_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="service_revenue",
            expected_types=REVENUE_TYPES,
            require_contra=False,
            for_share=for_share_accounts,
        )

    built_lines: list[ArInvoiceLine] = []
    built_amounts: list[ArLineAmounts] = []
    for idx, ln in enumerate(line_inputs, start=1):
        prod = products.get(ln.product_id) if ln.product_id else None
        eff_type = prod.product_type if prod is not None else ln.product_type
        rev_acct_id = ln.revenue_account_id
        if rev_acct_id is None:
            fallback = default_svc_rev if eff_type == "service" else default_sales_rev
            if fallback is None:
                fallback = await resolve_system_account(
                    session,
                    tenant_id=tenant_id,
                    settings_row=settings_row,
                    subtype="service_revenue" if eff_type == "service" else "sales_revenue",
                    expected_types=REVENUE_TYPES,
                    require_contra=False,
                    for_share=for_share_accounts,
                )
            rev_acct_id = fallback.id
        else:
            acct = await lock_account_for_share(
                session, tenant_id=tenant_id, account_id=rev_acct_id
            )
            validate_account_for_posting(
                acct,
                expected_types=REVENUE_TYPES,
                label=f"line {idx} revenue_account",
                require_contra=False,
            )

        rate_id = ln.tax_rate_id or (prod.default_tax_rate_id if prod else None)
        tr = tax_rates.get(rate_id) if rate_id is not None else None
        if tr is not None:
            if not tr.is_active:
                raise conflict(f"Tax rate '{tr.code}' is inactive.", code="tax_rate_inactive")
            if tr.effective_from > invoice_date or (
                tr.effective_to is not None and tr.effective_to < invoice_date
            ):
                raise conflict(
                    f"Tax rate '{tr.code}' is not effective on {invoice_date.isoformat()}.",
                    code="tax_rate_not_effective",
                )
            tax_regime = tr.tax_regime
            rate_pct = tr.rate_pct
            cgst_pct = tr.cgst_rate_pct
            sgst_pct = tr.sgst_rate_pct
            igst_pct = tr.igst_rate_pct
        else:
            tax_regime = "non_gst"
            rate_pct = Decimal("0.000")
            cgst_pct = Decimal("0.000")
            sgst_pct = Decimal("0.000")
            igst_pct = Decimal("0.000")

        try:
            amounts = compute_ar_line_amounts(
                quantity=ln.quantity,
                unit_price=ln.unit_price,
                discount_pct=ln.discount_pct,
                price_mode=price_mode,
                supply_type=supply_type,  # type: ignore[arg-type]
                tax_regime=tax_regime,
                rate_pct=rate_pct,
                cgst_rate_pct=cgst_pct,
                sgst_rate_pct=sgst_pct,
                igst_rate_pct=igst_pct,
            )
        except ValueError as exc:
            raise unprocessable_entity(str(exc)) from exc

        built_amounts.append(amounts)
        built_lines.append(
            ArInvoiceLine(
                tenant_id=tenant_id,
                invoice_id=UUID(int=0),
                line_number=idx,
                sales_order_line_id=ln.sales_order_line_id,
                product_id=ln.product_id,
                revenue_account_id=rev_acct_id,
                tax_rate_id=tr.id if tr else None,
                sku_snapshot=prod.sku if prod else None,
                description=ln.description,
                product_type_snapshot=eff_type,
                hsn_sac_code_snapshot=(
                    ln.hsn_sac_code or (prod.hsn_sac_code if prod else None)
                ),
                unit_of_measure=ln.unit_of_measure,
                quantity=ln.quantity,
                unit_price=ln.unit_price,
                discount_pct=ln.discount_pct,
                line_gross=amounts.line_gross,
                discount_amount=amounts.discount_amount,
                taxable_amount=amounts.taxable_amount,
                tax_regime_snapshot=tax_regime,
                tax_rate_pct_snapshot=rate_pct,
                cgst_rate_pct_snapshot=cgst_pct,
                sgst_rate_pct_snapshot=sgst_pct,
                igst_rate_pct_snapshot=igst_pct,
                cgst_amount=amounts.cgst_amount,
                sgst_amount=amounts.sgst_amount,
                igst_amount=amounts.igst_amount,
                tax_amount=amounts.tax_amount,
                line_total=amounts.line_total,
            )
        )
    return built_lines, built_amounts


async def list_invoices(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    q: str | None = None,
    status: InvoiceStatus | None = None,
    crm_account_id: UUID | None = None,
    sales_order_id: UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 50,
    offset: int = 0,
) -> ArInvoiceListRead:
    """List tenant-scoped AR invoices with safe filtering and pagination."""
    tenant_id = principal.active_organization_id
    stmt = select(ArInvoice).where(
        ArInvoice.tenant_id == tenant_id,
        ArInvoice.deleted_at.is_(None),
    )
    if status is not None:
        stmt = stmt.where(ArInvoice.status == status.value)
    if crm_account_id is not None:
        stmt = stmt.where(ArInvoice.crm_account_id == crm_account_id)
    if sales_order_id is not None:
        stmt = stmt.where(ArInvoice.sales_order_id == sales_order_id)
    if date_from is not None:
        stmt = stmt.where(ArInvoice.invoice_date >= date_from)
    if date_to is not None:
        stmt = stmt.where(ArInvoice.invoice_date <= date_to)
    if q and q.strip():
        pat = escape_like_pattern(q.strip())
        stmt = stmt.where(
            or_(
                ArInvoice.invoice_number.ilike(pat, escape="\\"),
                ArInvoice.customer_name_snapshot.ilike(pat, escape="\\"),
            )
        )
    total = int(
        (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    )
    rows = list(
        (
            await session.execute(
                stmt.order_by(ArInvoice.invoice_date.desc(), ArInvoice.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    paid_map = await _get_derived_paid_map(
        session, tenant_id=tenant_id, invoice_ids=[r.id for r in rows]
    )
    items: list[ArInvoiceRead] = []
    for r in rows:
        dto = ArInvoiceRead.model_validate(r)
        derived_paid = paid_map.get(r.id, ZERO)
        if derived_paid != dto.amount_paid:
            dto = dto.model_copy(update={"amount_paid": derived_paid})
        items.append(dto)
    return ArInvoiceListRead(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
    )


async def get_invoice_detail(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    invoice_id: UUID,
) -> ArInvoiceDetailRead:
    """Fetch one AR invoice with all lines and snapshots."""
    tenant_id = principal.active_organization_id
    inv = (
        await session.execute(
            select(ArInvoice).where(
                ArInvoice.tenant_id == tenant_id,
                ArInvoice.id == invoice_id,
                ArInvoice.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if inv is None:
        raise NotFoundError("AR invoice not found.")
    return await _serialize_detail(session, tenant_id=tenant_id, inv=inv)


async def create_invoice(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: ArInvoiceCreate,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ArInvoiceDetailRead:
    """Create a manual draft AR invoice (no serial number until /issue)."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="ar.inv.create",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission(principal, "finance:invoices:create")
        return ArInvoiceDetailRead.model_validate(replay.body)

    settings_row = await load_org_settings(session, tenant_id=tenant_id, for_share=True)
    func_ccy = require_gl_ready(settings_row)
    currency = (payload.currency or func_ccy).upper()
    if currency != func_ccy:
        raise conflict(
            f"Invoice currency '{currency}' does not match GL functional currency '{func_ccy}'.",
            code="currency_mismatch_functional_gl",
        )

    branch, account, contact = await _load_locked_branch_and_party(
        session,
        tenant_id=tenant_id,
        branch_id=payload.branch_id,
        crm_account_id=payload.crm_account_id,
        contact_id=payload.contact_id,
    )

    if payload.place_of_supply_state_code is not None:
        require_permission(principal, "finance:invoices:update")
        if (
            not payload.place_of_supply_override_reason
            or not payload.place_of_supply_override_reason.strip()
        ):
            raise unprocessable_entity(
                "place_of_supply_override_reason is required when overriding place of supply."
            )

    is_b2b = bool(
        account.tax_registration_type == TaxRegistrationType.REGISTERED.value and account.tax_id
    )
    has_goods = any(ln.product_type == "good" for ln in payload.lines)
    sup_state = _resolve_supplier_gst_state(settings_row, branch)
    try:
        pos = resolve_place_of_supply(
            gst_registered=settings_row.gst_registered,
            supplier_state_code=sup_state,
            is_b2b=is_b2b,
            has_goods_line=has_goods,
            shipping_state_code=_extract_state_from_address(payload.shipping_address),
            billing_state_code=_extract_state_from_address(account.billing_address),
            customer_state_code=account.state_code,
            override_state_code=payload.place_of_supply_state_code,
            override_rule_code=payload.place_of_supply_rule,
        )
    except ValueError as exc:
        raise unprocessable_entity(str(exc)) from exc

    price_mode: PriceMode = (
        payload.price_mode.value
        if payload.price_mode is not None
        else ("inclusive" if settings_row.tax_inclusive_pricing_default else "exclusive")
    )
    rounding_mode: RoundingMode = settings_row.invoice_rounding_mode  # type: ignore[assignment]
    prefix = payload.series_prefix or settings_row.default_invoice_series_prefix

    built_lines, built_amounts = await _build_invoice_lines(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        line_inputs=payload.lines,
        supply_type=pos.supply_type,
        price_mode=price_mode,
        invoice_date=payload.invoice_date,
    )
    try:
        totals = compute_ar_document_totals(built_amounts, rounding_mode=rounding_mode)
    except ValueError as exc:
        raise unprocessable_entity(str(exc)) from exc

    inv = ArInvoice(
        tenant_id=tenant_id,
        invoice_number=None,
        series_prefix=prefix,
        sales_order_id=None,
        branch_id=branch.id if branch else None,
        crm_account_id=account.id,
        contact_id=contact.id if contact else None,
        status=InvoiceStatus.DRAFT.value,
        invoice_date=payload.invoice_date,
        due_date=payload.due_date,
        currency=currency,
        supply_type=pos.supply_type,
        price_mode=price_mode,
        is_b2b=is_b2b,
        reverse_charge=payload.reverse_charge,
        place_of_supply_rule=pos.rule_code,
        place_of_supply_state_code=pos.state_code,
        place_of_supply_override_reason=(
            payload.place_of_supply_override_reason.strip()
            if payload.place_of_supply_state_code and payload.place_of_supply_override_reason
            else None
        ),
        customer_name_snapshot=account.name,
        billing_address_snapshot=account.billing_address,
        shipping_address_snapshot=payload.shipping_address,
        taxable_subtotal=totals.taxable_subtotal,
        discount_total=totals.discount_total,
        cgst_total=totals.cgst_total,
        sgst_total=totals.sgst_total,
        igst_total=totals.igst_total,
        tax_total=totals.tax_total,
        round_off_amount=totals.round_off_amount,
        grand_total=totals.grand_total,
        creator_membership_id=principal.membership_id,
        notes=payload.notes.strip() if payload.notes and payload.notes.strip() else None,
        version=1,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(inv)
    await session.flush()
    for ln in built_lines:
        ln.invoice_id = inv.id
        session.add(ln)
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.invoice.created",
        resource_type="ar_invoice",
        resource_id=inv.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "crm_account_id": str(inv.crm_account_id),
            "currency": inv.currency,
            "grand_total": str(inv.grand_total),
            "supply_type": inv.supply_type,
        },
    )
    if payload.place_of_supply_state_code is not None:
        await record_audit_event(
            session,
            tenant_id=tenant_id,
            action="finance.invoice.pos_overridden",
            resource_type="ar_invoice",
            resource_id=inv.id,
            actor_user_id=principal.user_id,
            actor_membership_id=principal.membership_id,
            request=request,
            metadata={
                "place_of_supply_state_code": pos.state_code,
                "place_of_supply_rule": pos.rule_code,
            },
        )
    dto = await _serialize_detail(session, tenant_id=tenant_id, inv=inv, lines=built_lines)
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=201,
        response_body=dto.model_dump(mode="json"),
    )
    return dto


async def create_invoice_from_order(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    order_id: UUID,
    payload: ArInvoiceFromOrderRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ArInvoiceDetailRead:
    """Create a draft AR invoice from a confirmed Sales Order (A1, A2, A12, A21)."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"ar.inv.so:{order_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission(principal, "finance:invoices:create")
        return ArInvoiceDetailRead.model_validate(replay.body)

    settings_row = await load_org_settings(session, tenant_id=tenant_id, for_share=True)
    func_ccy = require_gl_ready(settings_row)

    so_stmt = select(SalesOrder).where(
        SalesOrder.tenant_id == tenant_id,
        SalesOrder.id == order_id,
        SalesOrder.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        so_stmt = so_stmt.with_for_update()
    order = (await session.execute(so_stmt)).scalar_one_or_none()
    if order is None:
        raise NotFoundError("Sales order not found.")
    if order.status != SalesOrderStatus.CONFIRMED.value:
        raise conflict(
            "Only confirmed sales orders can be invoiced.", code="order_not_confirmed"
        )
    if order.invoicing_status == InvoicingStatus.INVOICED.value:
        # A1: distinguish legacy external invoicing from fully AR-invoiced orders.
        existing_ar = await session.scalar(
            select(ArInvoice.id)
            .where(
                ArInvoice.tenant_id == tenant_id,
                ArInvoice.sales_order_id == order.id,
                ArInvoice.status == InvoiceStatus.ISSUED.value,
                ArInvoice.deleted_at.is_(None),
            )
            .limit(1)
        )
        if existing_ar is None:
            raise conflict(
                "Sales order was already marked invoiced externally and cannot be re-invoiced.",
                code="order_invoiced_externally",
            )
        raise conflict("Sales order is already fully invoiced.", code="order_already_invoiced")
    if order.invoicing_status not in _ALLOWED_SO_INVOICING_STATUSES:
        raise conflict(
            f"Sales order invoicing status '{order.invoicing_status}' cannot be invoiced.",
            code="order_not_ready_for_invoicing",
        )
    if order.currency != func_ccy:
        raise conflict(
            f"Sales order currency '{order.currency}' does not match GL functional "
            f"currency '{func_ccy}'.",
            code="currency_mismatch_functional_gl",
        )

    so_lines_stmt = (
        select(SalesOrderLine)
        .where(SalesOrderLine.tenant_id == tenant_id, SalesOrderLine.order_id == order.id)
        .order_by(SalesOrderLine.id.asc())
    )
    if session.get_bind().dialect.name == "postgresql":
        so_lines_stmt = so_lines_stmt.with_for_update()
    so_lines = list((await session.execute(so_lines_stmt)).scalars().all())
    so_line_by_id = {ln.id: ln for ln in so_lines}
    billed_map = await _get_billed_qty_by_so_line(
        session, tenant_id=tenant_id, so_line_ids=list(so_line_by_id.keys())
    )

    line_inputs: list[ArInvoiceLineInput] = []
    if payload.lines:
        for req_ln in payload.lines:
            so_ln = so_line_by_id.get(req_ln.sales_order_line_id)
            if so_ln is None:
                raise unprocessable_entity(
                    "Requested sales_order_line_id does not belong to order."
                )
            already_billed = billed_map.get(so_ln.id, Decimal("0.0000"))
            if already_billed + req_ln.quantity > so_ln.quantity:
                raise conflict(
                    f"Over-invoicing blocked for SKU '{so_ln.sku_snapshot}': "
                    f"ordered={so_ln.quantity}, billed={already_billed}, "
                    f"requested={req_ln.quantity}.",
                    code="over_invoicing_blocked",
                )
            line_inputs.append(
                ArInvoiceLineInput(
                    sales_order_line_id=so_ln.id,
                    product_id=so_ln.product_id,
                    revenue_account_id=req_ln.revenue_account_id,
                    tax_rate_id=req_ln.tax_rate_id,
                    description=so_ln.description_snapshot or so_ln.name_snapshot,
                    product_type="good",
                    unit_of_measure=so_ln.unit_of_measure,
                    quantity=req_ln.quantity,
                    unit_price=so_ln.unit_price,
                    discount_pct=so_ln.discount_pct,
                )
            )
    else:
        for so_ln in so_lines:
            rem = so_ln.quantity - billed_map.get(so_ln.id, Decimal("0.0000"))
            if rem > Decimal("0.0000"):
                line_inputs.append(
                    ArInvoiceLineInput(
                        sales_order_line_id=so_ln.id,
                        product_id=so_ln.product_id,
                        description=so_ln.description_snapshot or so_ln.name_snapshot,
                        product_type="good",
                        unit_of_measure=so_ln.unit_of_measure,
                        quantity=rem,
                        unit_price=so_ln.unit_price,
                        discount_pct=so_ln.discount_pct,
                    )
                )
    if not line_inputs:
        raise conflict("No unbilled quantities remain on this sales order.", code="nothing_to_bill")

    branch, account, contact = await _load_locked_branch_and_party(
        session,
        tenant_id=tenant_id,
        branch_id=payload.branch_id,
        crm_account_id=order.account_id,
        contact_id=order.contact_id,
    )
    if payload.place_of_supply_state_code is not None:
        require_permission(principal, "finance:invoices:update")
        if (
            not payload.place_of_supply_override_reason
            or not payload.place_of_supply_override_reason.strip()
        ):
            raise unprocessable_entity(
                "place_of_supply_override_reason is required when overriding place of supply."
            )

    prods = await _load_products_map(
        session, tenant_id=tenant_id, product_ids=[ln.product_id for ln in line_inputs]
    )
    has_goods = any(
        (prods[ln.product_id].product_type if ln.product_id in prods else ln.product_type)
        == ProductType.GOOD.value
        for ln in line_inputs
    )
    is_b2b = bool(
        account.tax_registration_type == TaxRegistrationType.REGISTERED.value and account.tax_id
    )
    try:
        pos = resolve_place_of_supply(
            gst_registered=settings_row.gst_registered,
            supplier_state_code=_resolve_supplier_gst_state(settings_row, branch),
            is_b2b=is_b2b,
            has_goods_line=has_goods,
            shipping_state_code=_extract_state_from_address(payload.shipping_address),
            billing_state_code=_extract_state_from_address(account.billing_address),
            customer_state_code=account.state_code,
            override_state_code=payload.place_of_supply_state_code,
            override_rule_code=payload.place_of_supply_rule,
        )
    except ValueError as exc:
        raise unprocessable_entity(str(exc)) from exc

    price_mode: PriceMode = (
        payload.price_mode.value
        if payload.price_mode is not None
        else ("inclusive" if settings_row.tax_inclusive_pricing_default else "exclusive")
    )
    rounding_mode: RoundingMode = settings_row.invoice_rounding_mode  # type: ignore[assignment]
    prefix = payload.series_prefix or settings_row.default_invoice_series_prefix

    built_lines, built_amounts = await _build_invoice_lines(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        line_inputs=line_inputs,
        supply_type=pos.supply_type,
        price_mode=price_mode,
        invoice_date=payload.invoice_date,
    )
    try:
        totals = compute_ar_document_totals(built_amounts, rounding_mode=rounding_mode)
    except ValueError as exc:
        raise unprocessable_entity(str(exc)) from exc

    inv = ArInvoice(
        tenant_id=tenant_id,
        invoice_number=None,
        series_prefix=prefix,
        sales_order_id=order.id,
        branch_id=branch.id if branch else None,
        crm_account_id=account.id,
        contact_id=contact.id if contact else None,
        status=InvoiceStatus.DRAFT.value,
        invoice_date=payload.invoice_date,
        due_date=payload.due_date,
        currency=order.currency,
        supply_type=pos.supply_type,
        price_mode=price_mode,
        is_b2b=is_b2b,
        reverse_charge=False,
        place_of_supply_rule=pos.rule_code,
        place_of_supply_state_code=pos.state_code,
        place_of_supply_override_reason=(
            payload.place_of_supply_override_reason.strip()
            if payload.place_of_supply_state_code and payload.place_of_supply_override_reason
            else None
        ),
        customer_name_snapshot=account.name,
        billing_address_snapshot=account.billing_address,
        shipping_address_snapshot=payload.shipping_address,
        taxable_subtotal=totals.taxable_subtotal,
        discount_total=totals.discount_total,
        cgst_total=totals.cgst_total,
        sgst_total=totals.sgst_total,
        igst_total=totals.igst_total,
        tax_total=totals.tax_total,
        round_off_amount=totals.round_off_amount,
        grand_total=totals.grand_total,
        creator_membership_id=principal.membership_id,
        notes=payload.notes.strip() if payload.notes and payload.notes.strip() else None,
        version=1,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(inv)
    await session.flush()
    for ln in built_lines:
        ln.invoice_id = inv.id
        session.add(ln)
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.invoice.created",
        resource_type="ar_invoice",
        resource_id=inv.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "sales_order_id": str(order.id),
            "crm_account_id": str(inv.crm_account_id),
            "currency": inv.currency,
            "grand_total": str(inv.grand_total),
        },
    )
    dto = await _serialize_detail(session, tenant_id=tenant_id, inv=inv, lines=built_lines)
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=201,
        response_body=dto.model_dump(mode="json"),
    )
    return dto


async def update_invoice(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    invoice_id: UUID,
    payload: ArInvoiceUpdate,
    request: Request | None = None,
) -> ArInvoiceDetailRead:
    """Update a draft AR invoice; `lines` replaces the full lines array (A13)."""
    tenant_id = principal.active_organization_id
    stmt = select(ArInvoice).where(
        ArInvoice.tenant_id == tenant_id,
        ArInvoice.id == invoice_id,
        ArInvoice.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    inv = (await session.execute(stmt)).scalar_one_or_none()
    if inv is None:
        raise NotFoundError("AR invoice not found.")
    if inv.status != InvoiceStatus.DRAFT.value:
        raise conflict("Issued or voided AR invoices are immutable.", code="invoice_not_draft")
    if inv.version != payload.expected_version:
        raise ConflictError("AR invoice was modified concurrently. Reload and retry.")

    settings_row = await load_org_settings(session, tenant_id=tenant_id, for_share=True)
    fields_set = payload.model_fields_set
    new_branch_id = payload.branch_id if "branch_id" in fields_set else inv.branch_id
    new_contact_id = payload.contact_id if "contact_id" in fields_set else inv.contact_id
    new_inv_date = payload.invoice_date if payload.invoice_date is not None else inv.invoice_date
    new_due_date = payload.due_date if payload.due_date is not None else inv.due_date
    if new_due_date < new_inv_date:
        raise unprocessable_entity("due_date must be >= invoice_date.")

    branch, account, _ = await _load_locked_branch_and_party(
        session,
        tenant_id=tenant_id,
        branch_id=new_branch_id,
        crm_account_id=inv.crm_account_id,
        contact_id=new_contact_id,
    )
    new_shipping = (
        payload.shipping_address
        if "shipping_address" in fields_set
        else inv.shipping_address_snapshot
    )
    new_price_mode: PriceMode = (
        payload.price_mode.value
        if payload.price_mode is not None
        else inv.price_mode  # type: ignore[assignment]
    )
    pos_override = "place_of_supply_state_code" in fields_set and payload.place_of_supply_state_code
    if pos_override and (
        not payload.place_of_supply_override_reason
        or not payload.place_of_supply_override_reason.strip()
    ):
        raise unprocessable_entity(
            "place_of_supply_override_reason is required when overriding place of supply."
        )

    existing_lines = await _load_invoice_lines(
        session, tenant_id=tenant_id, invoice_id=inv.id, for_update=True
    )
    if payload.lines is not None:
        line_inputs = payload.lines
    else:
        line_inputs = [
            ArInvoiceLineInput(
                sales_order_line_id=ln.sales_order_line_id,
                product_id=ln.product_id,
                revenue_account_id=ln.revenue_account_id,
                tax_rate_id=ln.tax_rate_id,
                description=ln.description,
                product_type=ln.product_type_snapshot,
                hsn_sac_code=ln.hsn_sac_code_snapshot,
                unit_of_measure=ln.unit_of_measure,
                quantity=ln.quantity,
                unit_price=ln.unit_price,
                discount_pct=ln.discount_pct,
            )
            for ln in existing_lines
        ]

    has_goods = any(ln.product_type == "good" for ln in line_inputs)
    is_b2b = bool(
        account.tax_registration_type == TaxRegistrationType.REGISTERED.value and account.tax_id
    )
    try:
        pos = resolve_place_of_supply(
            gst_registered=settings_row.gst_registered,
            supplier_state_code=_resolve_supplier_gst_state(settings_row, branch),
            is_b2b=is_b2b,
            has_goods_line=has_goods,
            shipping_state_code=_extract_state_from_address(new_shipping),
            billing_state_code=_extract_state_from_address(account.billing_address),
            customer_state_code=account.state_code,
            override_state_code=(
                payload.place_of_supply_state_code if pos_override else None
            ),
            override_rule_code=payload.place_of_supply_rule if pos_override else None,
        )
    except ValueError as exc:
        raise unprocessable_entity(str(exc)) from exc

    built_lines, built_amounts = await _build_invoice_lines(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        line_inputs=line_inputs,
        supply_type=pos.supply_type,
        price_mode=new_price_mode,
        invoice_date=new_inv_date,
    )
    rounding_mode: RoundingMode = settings_row.invoice_rounding_mode  # type: ignore[assignment]
    try:
        totals = compute_ar_document_totals(built_amounts, rounding_mode=rounding_mode)
    except ValueError as exc:
        raise unprocessable_entity(str(exc)) from exc

    await session.execute(
        delete(ArInvoiceLine).where(
            ArInvoiceLine.tenant_id == tenant_id,
            ArInvoiceLine.invoice_id == inv.id,
        )
    )
    for ln in built_lines:
        ln.invoice_id = inv.id
        session.add(ln)

    inv.branch_id = new_branch_id
    inv.contact_id = new_contact_id
    inv.invoice_date = new_inv_date
    inv.due_date = new_due_date
    inv.price_mode = new_price_mode
    inv.supply_type = pos.supply_type
    inv.is_b2b = is_b2b
    inv.place_of_supply_rule = pos.rule_code
    inv.place_of_supply_state_code = pos.state_code
    if pos_override:
        inv.place_of_supply_override_reason = (
            payload.place_of_supply_override_reason.strip()
            if payload.place_of_supply_override_reason
            else None
        )
    if payload.series_prefix is not None:
        inv.series_prefix = payload.series_prefix
    if payload.reverse_charge is not None:
        inv.reverse_charge = payload.reverse_charge
    inv.shipping_address_snapshot = new_shipping
    if "notes" in fields_set:
        inv.notes = payload.notes.strip() if payload.notes and payload.notes.strip() else None
    inv.taxable_subtotal = totals.taxable_subtotal
    inv.discount_total = totals.discount_total
    inv.cgst_total = totals.cgst_total
    inv.sgst_total = totals.sgst_total
    inv.igst_total = totals.igst_total
    inv.tax_total = totals.tax_total
    inv.round_off_amount = totals.round_off_amount
    inv.grand_total = totals.grand_total
    inv.version += 1
    inv.updated_by = principal.user_id
    await session.flush()
    await session.refresh(inv, attribute_names=["updated_at"])

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.invoice.updated",
        resource_type="ar_invoice",
        resource_id=inv.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"grand_total": str(inv.grand_total), "version": inv.version},
    )
    if pos_override:
        await record_audit_event(
            session,
            tenant_id=tenant_id,
            action="finance.invoice.pos_overridden",
            resource_type="ar_invoice",
            resource_id=inv.id,
            actor_user_id=principal.user_id,
            actor_membership_id=principal.membership_id,
            request=request,
            metadata={
                "place_of_supply_state_code": pos.state_code,
                "place_of_supply_rule": pos.rule_code,
            },
        )
    return await _serialize_detail(session, tenant_id=tenant_id, inv=inv, lines=built_lines)


async def delete_invoice(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    invoice_id: UUID,
    expected_version: int,
    request: Request | None = None,
) -> None:
    """Soft-delete a draft AR invoice (never allocates or wastes a serial number)."""
    tenant_id = principal.active_organization_id
    stmt = select(ArInvoice).where(
        ArInvoice.tenant_id == tenant_id,
        ArInvoice.id == invoice_id,
        ArInvoice.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    inv = (await session.execute(stmt)).scalar_one_or_none()
    if inv is None:
        raise NotFoundError("AR invoice not found.")
    if inv.status != InvoiceStatus.DRAFT.value:
        raise conflict("Issued or voided AR invoices cannot be deleted.", code="invoice_not_draft")
    if inv.version != expected_version:
        raise ConflictError("AR invoice was modified concurrently. Reload and retry.")

    inv.deleted_at = datetime.now(UTC)
    inv.version += 1
    inv.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.invoice.deleted",
        resource_type="ar_invoice",
        resource_id=inv.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"status": inv.status},
    )


async def issue_invoice(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    invoice_id: UUID,
    payload: ArIssueRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ArInvoiceDetailRead:
    """Atomically issue a draft AR invoice: post GL, allocate serial LAST, recompute SO (A4-A21)."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"ar.inv.issue:{invoice_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission(principal, "finance:invoices:issue")
        return ArInvoiceDetailRead.model_validate(replay.body)

    # Lock order: settings -> branch/party -> SO -> inv -> lines -> fy/p -> accts -> JE -> seq
    settings_row = await load_org_settings(session, tenant_id=tenant_id, for_share=True)
    func_ccy = require_gl_ready(settings_row)

    pre_inv = (
        await session.execute(
            select(
                ArInvoice.branch_id,
                ArInvoice.crm_account_id,
                ArInvoice.sales_order_id,
            ).where(
                ArInvoice.tenant_id == tenant_id,
                ArInvoice.id == invoice_id,
                ArInvoice.deleted_at.is_(None),
            )
        )
    ).first()
    if pre_inv is None:
        raise NotFoundError("AR invoice not found.")
    pre_branch_id, pre_account_id, pre_so_id = pre_inv

    org = (
        await session.execute(
            select(Organization).where(Organization.id == tenant_id)
        )
    ).scalar_one()
    branch, account, _ = await _load_locked_branch_and_party(
        session,
        tenant_id=tenant_id,
        branch_id=pre_branch_id,
        crm_account_id=pre_account_id,
        contact_id=None,
    )

    linked_so: SalesOrder | None = None
    if pre_so_id is not None:
        so_stmt = select(SalesOrder).where(
            SalesOrder.tenant_id == tenant_id,
            SalesOrder.id == pre_so_id,
            SalesOrder.deleted_at.is_(None),
        )
        if session.get_bind().dialect.name == "postgresql":
            so_stmt = so_stmt.with_for_update()
        linked_so = (await session.execute(so_stmt)).scalar_one_or_none()
        if linked_so is None or linked_so.status != SalesOrderStatus.CONFIRMED.value:
            raise conflict("Linked sales order is not confirmed.", code="order_not_confirmed")
        if linked_so.invoicing_status not in _ALLOWED_SO_INVOICING_STATUSES:
            raise conflict(
                f"Linked sales order status '{linked_so.invoicing_status}' cannot be invoiced.",
                code="order_not_ready_for_invoicing",
            )
        so_lines_stmt = (
            select(SalesOrderLine)
            .where(
                SalesOrderLine.tenant_id == tenant_id,
                SalesOrderLine.order_id == linked_so.id,
            )
            .order_by(SalesOrderLine.id.asc())
        )
        if session.get_bind().dialect.name == "postgresql":
            so_lines_stmt = so_lines_stmt.with_for_update()
        so_line_map = {
            sl.id: sl for sl in (await session.execute(so_lines_stmt)).scalars().all()
        }
    else:
        so_line_map = {}

    inv_stmt = select(ArInvoice).where(
        ArInvoice.tenant_id == tenant_id,
        ArInvoice.id == invoice_id,
        ArInvoice.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        inv_stmt = inv_stmt.with_for_update()
    inv = (await session.execute(inv_stmt)).scalar_one_or_none()
    if inv is None:
        raise NotFoundError("AR invoice not found.")
    if inv.status != InvoiceStatus.DRAFT.value:
        raise conflict("Only draft AR invoices can be issued.", code="invoice_not_draft")
    if inv.version != payload.expected_version:
        raise ConflictError("AR invoice was modified concurrently. Reload and retry.")
    if inv.currency != func_ccy:
        raise conflict(
            f"Invoice currency '{inv.currency}' does not match functional currency '{func_ccy}'.",
            code="currency_mismatch_functional_gl",
        )
    if inv.grand_total <= ZERO:
        raise unprocessable_entity("grand_total must be > 0 to issue an invoice.")

    # SoD check (A14)
    if (
        not settings_row.allow_self_issue_invoice
        and inv.creator_membership_id == principal.membership_id
    ):
        raise AppError(
            "Segregation of Duties: You cannot issue an invoice you created unless "
            "allow_self_issue_invoice is enabled.",
            code="segregation_of_duties_violation",
            status_code=403,
        )

    # A4: Unsupported supplies rejected at issue
    if inv.reverse_charge:
        raise conflict(
            "Reverse charge outward invoices are not supported in Phase 3D-1.",
            code="reverse_charge_not_supported",
        )
    if settings_row.is_composition_scheme:
        raise conflict(
            "Composition-scheme tax invoices (Bill of Supply) are not supported in Phase 3D-1.",
            code="composition_scheme_not_supported",
        )
    if account.tax_registration_type in (
        TaxRegistrationType.SEZ.value,
        TaxRegistrationType.OVERSEAS.value,
    ):
        raise conflict(
            f"Customer tax registration type '{account.tax_registration_type}' is not "
            "supported in Phase 3D-1.",
            code="unsupported_supply_type",
        )

    # A4 / A5 / A20: GSTIN, HSN, and e-invoicing attestation checks
    sup_gstin = _resolve_supplier_gstin(settings_row, branch)
    sup_state = _resolve_supplier_gst_state(settings_row, branch)
    cust_reg = account.tax_registration_type
    cust_gstin = account.tax_id if cust_reg == TaxRegistrationType.REGISTERED.value else None
    is_b2b = bool(cust_gstin)

    if settings_row.gst_registered:
        if not sup_gstin or not sup_state:
            raise conflict(
                "Supplier GSTIN and state code are required to issue GST invoices.",
                code="supplier_gst_config_incomplete",
            )
        try:
            sup_gstin = validate_gstin(
                sup_gstin, expected_state_code=sup_state, field_name="supplier_gstin"
            )
            if cust_gstin:
                cust_gstin = validate_gstin(
                    cust_gstin,
                    expected_state_code=account.state_code,
                    field_name="customer_gstin",
                )
        except ValueError as exc:
            raise unprocessable_entity(str(exc)) from exc

        # A5 / A20: unknown or applicable e-invoicing MUST block GST B2B issuance!
        if is_b2b:
            if settings_row.einvoice_applicability == EinvoiceApplicability.APPLICABLE.value:
                raise conflict(
                    "E-invoicing (IRP IRN/QR) is required for B2B invoices above the threshold "
                    "and is not yet supported in Phase 3D-1.",
                    code="einvoice_required_not_supported",
                )
            if settings_row.einvoice_applicability == EinvoiceApplicability.UNKNOWN.value:
                raise conflict(
                    "Organization e-invoicing applicability is 'unknown'. "
                    "Confirm applicability in Settings before issuing B2B GST invoices.",
                    code="einvoice_applicability_unknown",
                )

    lines = await _load_invoice_lines(
        session, tenant_id=tenant_id, invoice_id=inv.id, for_update=True
    )
    if not lines:
        raise unprocessable_entity("Cannot issue an AR invoice without lines.")

    if settings_row.gst_registered:
        for ln in lines:
            try:
                validate_hsn_sac_code(
                    ln.hsn_sac_code_snapshot,
                    gst_registered=True,
                    annual_turnover_over_5cr=settings_row.annual_turnover_over_5cr,
                    is_b2b=is_b2b,
                    line_label=f"line {ln.line_number}",
                )
            except ValueError as exc:
                raise unprocessable_entity(str(exc)) from exc

    # A2 / A12: Over-invoicing guard inside SO line locks
    if linked_so is not None:
        so_ids = [ln.sales_order_line_id for ln in lines if ln.sales_order_line_id is not None]
        billed_map = await _get_billed_qty_by_so_line(
            session, tenant_id=tenant_id, so_line_ids=so_ids
        )
        req_by_so_line: dict[UUID, Decimal] = {}
        for ln in lines:
            if ln.sales_order_line_id is not None:
                req_by_so_line[ln.sales_order_line_id] = (
                    req_by_so_line.get(ln.sales_order_line_id, Decimal("0.0000")) + ln.quantity
                )
        for sol_id, req_qty in req_by_so_line.items():
            so_ln = so_line_map.get(sol_id)
            if so_ln is None:
                raise conflict("Invoice line references invalid sales order line.")
            already = billed_map.get(sol_id, Decimal("0.0000"))
            if already + req_qty > so_ln.quantity:
                raise conflict(
                    f"Over-invoicing blocked for SKU '{so_ln.sku_snapshot}': "
                    f"ordered={so_ln.quantity}, billed={already}, requested={req_qty}.",
                    code="over_invoicing_blocked",
                )

    # Resolve fiscal year & period (locked FOR SHARE)
    fy, period = await resolve_fiscal_year_and_period(
        session, tenant_id=tenant_id, doc_date=inv.invoice_date, for_share=True
    )
    override_reason = check_period_postable(
        period,
        has_post_closed_permission="finance:periods:post_closed" in principal.permissions,
        override_reason=payload.closed_period_override_reason,
    )

    # Resolve & validate ALL mapped GL accounts (A6, A19)
    ar_ctrl = await resolve_system_account(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        subtype="accounts_receivable",
        expected_types=ASSET_TYPES,
        require_contra=False,
        for_share=True,
    )

    tax_rate_map = await _load_tax_rates_map(
        session, tenant_id=tenant_id, rate_ids=[ln.tax_rate_id for ln in lines]
    )
    out_cgst_default = (
        await resolve_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="output_cgst",
            expected_types=LIABILITY_TYPES,
            require_contra=False,
            for_share=True,
        )
        if inv.cgst_total > ZERO
        else None
    )
    out_sgst_default = (
        await resolve_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="output_sgst",
            expected_types=LIABILITY_TYPES,
            require_contra=False,
            for_share=True,
        )
        if inv.sgst_total > ZERO
        else None
    )
    out_igst_default = (
        await resolve_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="output_igst",
            expected_types=LIABILITY_TYPES,
            require_contra=False,
            for_share=True,
        )
        if inv.igst_total > ZERO
        else None
    )

    rev_credits: dict[UUID, Decimal] = {}
    tax_credits: dict[UUID, Decimal] = {}
    for ln in lines:
        rev_acct = await lock_account_for_share(
            session, tenant_id=tenant_id, account_id=ln.revenue_account_id
        )
        validate_account_for_posting(
            rev_acct, expected_types=REVENUE_TYPES, label="revenue", require_contra=False
        )
        rev_credits[ln.revenue_account_id] = (
            rev_credits.get(ln.revenue_account_id, ZERO) + ln.taxable_amount
        )
        tr = tax_rate_map.get(ln.tax_rate_id) if ln.tax_rate_id else None
        if ln.cgst_amount > ZERO:
            acct_id = (
                tr.output_cgst_account_id
                if (tr and tr.output_cgst_account_id)
                else (out_cgst_default.id if out_cgst_default else None)
            )
            if acct_id is None:
                raise conflict(
                    "Output CGST account mapping is missing.",
                    code="invalid_account_mapping",
                )
            mapped = await lock_account_for_share(session, tenant_id=tenant_id, account_id=acct_id)
            validate_account_for_posting(
                mapped, expected_types=LIABILITY_TYPES, label="output_cgst", require_contra=False
            )
            tax_credits[acct_id] = tax_credits.get(acct_id, ZERO) + ln.cgst_amount
        if ln.sgst_amount > ZERO:
            acct_id = (
                tr.output_sgst_account_id
                if (tr and tr.output_sgst_account_id)
                else (out_sgst_default.id if out_sgst_default else None)
            )
            if acct_id is None:
                raise conflict(
                    "Output SGST account mapping is missing.",
                    code="invalid_account_mapping",
                )
            mapped = await lock_account_for_share(session, tenant_id=tenant_id, account_id=acct_id)
            validate_account_for_posting(
                mapped, expected_types=LIABILITY_TYPES, label="output_sgst", require_contra=False
            )
            tax_credits[acct_id] = tax_credits.get(acct_id, ZERO) + ln.sgst_amount
        if ln.igst_amount > ZERO:
            acct_id = (
                tr.output_igst_account_id
                if (tr and tr.output_igst_account_id)
                else (out_igst_default.id if out_igst_default else None)
            )
            if acct_id is None:
                raise conflict(
                    "Output IGST account mapping is missing.",
                    code="invalid_account_mapping",
                )
            mapped = await lock_account_for_share(session, tenant_id=tenant_id, account_id=acct_id)
            validate_account_for_posting(
                mapped, expected_types=LIABILITY_TYPES, label="output_igst", require_contra=False
            )
            tax_credits[acct_id] = tax_credits.get(acct_id, ZERO) + ln.igst_amount

    je_lines: list[JournalLineInput] = [
        JournalLineInput(
            account_id=ar_ctrl.id,
            branch_id=inv.branch_id,
            debit_amount=inv.grand_total,
            credit_amount=ZERO,
            memo=f"AR Invoice {inv.series_prefix}",
            partner_type=PartnerType.CRM_ACCOUNT,
            partner_id=inv.crm_account_id,
        )
    ]
    for acct_id, amt in rev_credits.items():
        if amt > ZERO:
            je_lines.append(
                JournalLineInput(
                    account_id=acct_id,
                    branch_id=inv.branch_id,
                    debit_amount=ZERO,
                    credit_amount=amt,
                    memo="AR Revenue",
                )
            )
    for acct_id, amt in tax_credits.items():
        if amt > ZERO:
            je_lines.append(
                JournalLineInput(
                    account_id=acct_id,
                    branch_id=inv.branch_id,
                    debit_amount=ZERO,
                    credit_amount=amt,
                    memo="AR Output GST",
                )
            )
    if inv.round_off_amount > ZERO:
        ro_inc = await resolve_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="round_off_income",
            expected_types=REVENUE_TYPES,
            require_contra=False,
            for_share=True,
        )
        je_lines.append(
            JournalLineInput(
                account_id=ro_inc.id,
                branch_id=inv.branch_id,
                debit_amount=ZERO,
                credit_amount=inv.round_off_amount,
                memo="CGST Sec 170 Round-Off Income",
            )
        )
    elif inv.round_off_amount < ZERO:
        ro_exp = await resolve_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="round_off_expense",
            expected_types=EXPENSE_TYPES,
            require_contra=False,
            for_share=True,
        )
        je_lines.append(
            JournalLineInput(
                account_id=ro_exp.id,
                branch_id=inv.branch_id,
                debit_amount=abs(inv.round_off_amount),
                credit_amount=ZERO,
                memo="CGST Sec 170 Round-Off Expense",
            )
        )

    # 0. Fast date monotonicity pre-check before GL posting (A18; re-checked under lock LAST)
    await check_ar_date_not_before_last_issued(
        session,
        tenant_id=tenant_id,
        doc_type=ArSequenceDocType.INVOICE,
        series_prefix=inv.series_prefix,
        fiscal_year=fy,
        doc_date=inv.invoice_date,
    )

    # 1. Post GL journal FIRST (A8, A18)
    je = await post_system_journal_entry(
        session,
        tenant_id=tenant_id,
        source_module=JournalSourceModule.AR,
        source_type="ar_invoice",
        source_id=inv.id,
        source_event="issued",
        posting_date=inv.invoice_date,
        description=f"AR Invoice for {account.name}",
        lines=je_lines,
        actor_membership_id=principal.membership_id,
        actor_user_id=principal.user_id,
        reference=f"AR-INV:{str(inv.id)[:24]}",
        allow_soft_closed="finance:periods:post_closed" in principal.permissions,
        closed_period_override_reason=override_reason,
    )

    # 2. Allocate Rule 46(b) invoice number LAST after GL posting (A18)
    inv_number = await allocate_ar_document_number(
        session,
        tenant_id=tenant_id,
        doc_type=ArSequenceDocType.INVOICE,
        series_prefix=inv.series_prefix,
        fiscal_year=fy,
        doc_date=inv.invoice_date,
    )

    now = datetime.now(UTC)
    inv.invoice_number = inv_number
    inv.fiscal_year_id = fy.id
    inv.fiscal_period_id = period.id
    inv.journal_entry_id = je.id
    inv.status = InvoiceStatus.ISSUED.value
    inv.is_b2b = is_b2b
    inv.supplier_legal_name_snapshot = org.name
    inv.supplier_gstin_snapshot = sup_gstin
    inv.supplier_state_code_snapshot = sup_state
    inv.supplier_address_snapshot = branch.billing_address if branch else None
    inv.customer_name_snapshot = account.name
    inv.customer_gstin_snapshot = cust_gstin or account.tax_id
    inv.customer_tax_reg_type_snapshot = cust_reg
    inv.customer_state_code_snapshot = account.state_code
    inv.billing_address_snapshot = account.billing_address
    inv.issued_at = now
    inv.issued_by_membership_id = principal.membership_id
    inv.closed_period_override_reason = override_reason
    inv.version += 1
    inv.updated_by = principal.user_id
    await session.flush()
    await session.refresh(inv, attribute_names=["updated_at"])

    # 3. Single authoritative SO invoicing status recompute (A2)
    if linked_so is not None:
        await recompute_sales_order_invoicing_status(
            session,
            tenant_id=tenant_id,
            sales_order_id=linked_so.id,
            actor_user_id=principal.user_id,
            latest_invoice_number=inv_number,
        )

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.invoice.issued",
        resource_type="ar_invoice",
        resource_id=inv.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "invoice_number": inv_number,
            "journal_entry_number": je.entry_number,
            "currency": inv.currency,
            "grand_total": str(inv.grand_total),
            "supply_type": inv.supply_type,
            "soft_close_override": override_reason is not None,
        },
    )
    dto = await _serialize_detail(session, tenant_id=tenant_id, inv=inv, lines=lines)
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=dto.model_dump(mode="json"),
    )
    return dto


async def post_reciprocal_je_reversal(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    original_je_id: UUID,
    reversal_date: date,
    reason: str,
    actor_user_id: UUID,
    actor_membership_id: UUID,
    period: FinFiscalPeriod,
    override_reason: str | None,
) -> FinJournalEntry:
    """Create a trigger-safe reciprocal reversal JE for an AR invoice/note void."""
    orig = (
        await session.execute(
            select(FinJournalEntry)
            .where(
                FinJournalEntry.tenant_id == tenant_id,
                FinJournalEntry.id == original_je_id,
                FinJournalEntry.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one()
    if orig.status != JournalEntryStatus.POSTED.value:
        raise conflict("Original GL journal entry is not in posted state.")

    orig_lines = list(
        (
            await session.execute(
                select(FinJournalLine)
                .where(
                    FinJournalLine.tenant_id == tenant_id,
                    FinJournalLine.journal_entry_id == orig.id,
                )
                .order_by(FinJournalLine.line_number.asc(), FinJournalLine.id.asc())
            )
        )
        .scalars()
        .all()
    )
    rev_number = await allocate_finance_document_number(
        session,
        tenant_id=tenant_id,
        doc_type=FinSequenceDocType.JOURNAL_ENTRY,
        seq_year=reversal_date.year,
    )
    now = datetime.now(UTC)
    rev = FinJournalEntry(
        tenant_id=tenant_id,
        entry_number=rev_number,
        fiscal_period_id=period.id,
        posting_date=reversal_date,
        status=JournalEntryStatus.DRAFT.value,
        currency=orig.currency,
        total_debit=orig.total_credit,
        total_credit=orig.total_debit,
        description=f"Void reversal of {orig.entry_number}: {reason}"[:500],
        reference=orig.entry_number,
        source_module=orig.source_module,
        source_type=orig.source_type,
        source_id=orig.source_id,
        source_event="voided",
        creator_membership_id=actor_membership_id,
        reverses_entry_id=orig.id,
        closed_period_override_reason=override_reason,
        notes=reason,
        version=1,
        created_by=actor_user_id,
        updated_by=actor_user_id,
    )
    session.add(rev)
    await session.flush()
    for idx, ln in enumerate(orig_lines, start=1):
        session.add(
            FinJournalLine(
                tenant_id=tenant_id,
                journal_entry_id=rev.id,
                line_number=idx,
                account_id=ln.account_id,
                branch_id=ln.branch_id,
                currency=ln.currency,
                debit_amount=ln.credit_amount,
                credit_amount=ln.debit_amount,
                memo=ln.memo,
                partner_type=ln.partner_type,
                partner_id=ln.partner_id,
            )
        )
    await session.flush()
    rev.status = JournalEntryStatus.POSTED.value
    rev.posted_at = now
    rev.posted_by_membership_id = actor_membership_id
    rev.version += 1
    orig.status = JournalEntryStatus.REVERSED.value
    orig.reversed_by_entry_id = rev.id
    orig.version += 1
    orig.updated_by = actor_user_id
    await session.flush()
    return rev


async def void_invoice(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    invoice_id: UUID,
    payload: ArVoidRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ArInvoiceDetailRead:
    """Void an issued AR invoice strictly within its original fiscal period (A2, A13, A16)."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"ar.inv.void:{invoice_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission(principal, "finance:invoices:void")
        return ArInvoiceDetailRead.model_validate(replay.body)

    pre_so_id = await session.scalar(
        select(ArInvoice.sales_order_id).where(
            ArInvoice.tenant_id == tenant_id,
            ArInvoice.id == invoice_id,
            ArInvoice.deleted_at.is_(None),
        )
    )
    if pre_so_id is not None:
        so_lock = select(SalesOrder.id).where(
            SalesOrder.tenant_id == tenant_id,
            SalesOrder.id == pre_so_id,
        )
        if session.get_bind().dialect.name == "postgresql":
            so_lock = so_lock.with_for_update()
        await session.execute(so_lock)

    inv_stmt = select(ArInvoice).where(
        ArInvoice.tenant_id == tenant_id,
        ArInvoice.id == invoice_id,
        ArInvoice.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        inv_stmt = inv_stmt.with_for_update()
    inv = (await session.execute(inv_stmt)).scalar_one_or_none()
    if inv is None:
        raise NotFoundError("AR invoice not found.")
    if inv.status != InvoiceStatus.ISSUED.value:
        raise conflict("Only issued AR invoices can be voided.", code="invoice_not_issued")
    if inv.version != payload.expected_version:
        raise ConflictError("AR invoice was modified concurrently. Reload and retry.")
    from app.modules.payments.common import get_max_invoice_settlement_date

    paid_map = await _get_derived_paid_map(session, tenant_id=tenant_id, invoice_ids=[inv.id])
    net_applied = paid_map.get(inv.id, ZERO)
    if inv.amount_paid > ZERO or net_applied > ZERO:
        raise conflict(
            "Cannot void an invoice with recorded payments.", code="invoice_has_payments"
        )
    max_settlement_date = await get_max_invoice_settlement_date(
        session, tenant_id=tenant_id, invoice_id=inv.id
    )
    if max_settlement_date is not None and payload.void_date < max_settlement_date:
        raise conflict(
            "Cannot void an invoice before its latest payment settlement event date.",
            code="void_before_settlement_event",
        )
    if payload.void_date < inv.invoice_date:
        raise unprocessable_entity("void_date must be >= invoice_date.")

    active_note = await session.scalar(
        select(ArCreditDebitNote.id)
        .where(
            ArCreditDebitNote.tenant_id == tenant_id,
            ArCreditDebitNote.original_invoice_id == inv.id,
            ArCreditDebitNote.status != InvoiceStatus.VOID.value,
            ArCreditDebitNote.deleted_at.is_(None),
        )
        .limit(1)
    )
    if active_note is not None:
        raise conflict(
            "Cannot void an invoice that has non-void credit or debit notes.",
            code="invoice_has_active_notes",
        )

    # A16: Void MUST be inside the invoice's original fiscal period!
    _, void_period = await resolve_fiscal_year_and_period(
        session, tenant_id=tenant_id, doc_date=payload.void_date, for_share=True
    )
    if void_period.id != inv.fiscal_period_id:
        raise conflict(
            "Invoices can only be voided within their original fiscal period. "
            "Issue a credit note instead.",
            code="void_outside_original_period",
        )
    override_reason = check_period_postable(
        void_period,
        has_post_closed_permission="finance:periods:post_closed" in principal.permissions,
        override_reason=payload.closed_period_override_reason,
    )
    if inv.journal_entry_id is None:
        raise conflict("Invoice lacks linked journal entry.", code="invalid_invoice_state")
    rev_je = await post_reciprocal_je_reversal(
        session,
        tenant_id=tenant_id,
        original_je_id=inv.journal_entry_id,
        reversal_date=payload.void_date,
        reason=payload.reason,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        period=void_period,
        override_reason=override_reason,
    )

    inv.status = InvoiceStatus.VOID.value
    inv.void_date = payload.void_date
    inv.voided_at = datetime.now(UTC)
    inv.voided_by_membership_id = principal.membership_id
    inv.void_reason = payload.reason
    inv.reversal_journal_entry_id = rev_je.id
    inv.version += 1
    inv.updated_by = principal.user_id
    await session.flush()
    await session.refresh(inv, attribute_names=["updated_at"])

    if inv.sales_order_id is not None:
        await recompute_sales_order_invoicing_status(
            session,
            tenant_id=tenant_id,
            sales_order_id=inv.sales_order_id,
            actor_user_id=principal.user_id,
        )

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.invoice.voided",
        resource_type="ar_invoice",
        resource_id=inv.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "invoice_number": inv.invoice_number,
            "reversal_journal_entry_number": rev_je.entry_number,
            "void_date": payload.void_date.isoformat(),
            "internal_reversal_only": True,
        },
    )
    dto = await _serialize_detail(session, tenant_id=tenant_id, inv=inv)
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=dto.model_dump(mode="json"),
    )
    return dto
