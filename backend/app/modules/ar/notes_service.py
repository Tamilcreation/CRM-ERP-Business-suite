"""Service layer for AR Credit & Debit Notes with line-level caps (A2, A10, A13, A15, A16, A18)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import Request
from sqlalchemy import delete, func, select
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
from app.modules.ar.gst import is_sec_34_credit_note_time_limit_exceeded
from app.modules.ar.invoices_service import post_reciprocal_je_reversal
from app.modules.ar.models import (
    ArCreditDebitNote,
    ArCreditDebitNoteLine,
    ArInvoice,
    ArInvoiceLine,
    ArSequenceDocType,
    FinTaxRate,
    InvoiceStatus,
    NoteType,
)
from app.modules.ar.money import (
    ZERO,
    ArLineAmounts,
    RoundingMode,
    compute_ar_document_totals,
    compute_ar_line_amounts,
)
from app.modules.ar.numbering import (
    allocate_ar_document_number,
    check_ar_date_not_before_last_issued,
)
from app.modules.ar.schemas import (
    ArIssueRequest,
    ArNoteCreate,
    ArNoteDetailRead,
    ArNoteLineInput,
    ArNoteLineRead,
    ArNoteListRead,
    ArNoteRead,
    ArNoteUpdate,
    ArVoidRequest,
)
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.finance.models import JournalSourceModule, PartnerType
from app.modules.finance.posting_service import check_period_postable, post_system_journal_entry
from app.modules.finance.schemas import JournalLineInput


async def _load_note_lines(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    note_id: UUID,
    for_update: bool = False,
) -> list[ArCreditDebitNoteLine]:
    stmt = (
        select(ArCreditDebitNoteLine)
        .where(
            ArCreditDebitNoteLine.tenant_id == tenant_id,
            ArCreditDebitNoteLine.note_id == note_id,
        )
        .order_by(ArCreditDebitNoteLine.line_number.asc(), ArCreditDebitNoteLine.id.asc())
    )
    if for_update and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    return list((await session.execute(stmt)).scalars().all())


async def _serialize_note_detail(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    note: ArCreditDebitNote,
    lines: Sequence[ArCreditDebitNoteLine] | None = None,
) -> ArNoteDetailRead:
    line_rows = (
        list(lines)
        if lines is not None
        else await _load_note_lines(session, tenant_id=tenant_id, note_id=note.id)
    )
    header = ArNoteRead.model_validate(note)
    return ArNoteDetailRead(
        **header.model_dump(),
        creator_membership_id=note.creator_membership_id,
        issued_by_membership_id=note.issued_by_membership_id,
        voided_by_membership_id=note.voided_by_membership_id,
        closed_period_override_reason=note.closed_period_override_reason,
        notes=note.notes,
        lines=[ArNoteLineRead.model_validate(ln) for ln in line_rows],
    )


async def _get_cumulative_credited_by_orig_line(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    orig_line_ids: Sequence[UUID],
) -> dict[UUID, tuple[Decimal, Decimal, Decimal, Decimal, Decimal]]:
    """Return sum(qty, taxable, cgst, sgst, igst) across issued, non-void credit notes (A15)."""
    unique_ids = list(set(orig_line_ids))
    if not unique_ids:
        return {}
    rows = (
        await session.execute(
            select(
                ArCreditDebitNoteLine.original_invoice_line_id,
                func.coalesce(func.sum(ArCreditDebitNoteLine.quantity), Decimal("0.0000")),
                func.coalesce(func.sum(ArCreditDebitNoteLine.taxable_amount), ZERO),
                func.coalesce(func.sum(ArCreditDebitNoteLine.cgst_amount), ZERO),
                func.coalesce(func.sum(ArCreditDebitNoteLine.sgst_amount), ZERO),
                func.coalesce(func.sum(ArCreditDebitNoteLine.igst_amount), ZERO),
            )
            .join(
                ArCreditDebitNote,
                (ArCreditDebitNote.tenant_id == ArCreditDebitNoteLine.tenant_id)
                & (ArCreditDebitNote.id == ArCreditDebitNoteLine.note_id),
            )
            .where(
                ArCreditDebitNoteLine.tenant_id == tenant_id,
                ArCreditDebitNoteLine.original_invoice_line_id.in_(unique_ids),
                ArCreditDebitNote.note_type == NoteType.CREDIT_NOTE.value,
                ArCreditDebitNote.status == InvoiceStatus.ISSUED.value,
                ArCreditDebitNote.deleted_at.is_(None),
            )
            .group_by(ArCreditDebitNoteLine.original_invoice_line_id)
        )
    ).all()
    return {
        row[0]: (
            Decimal(row[1]),
            Decimal(row[2]),
            Decimal(row[3]),
            Decimal(row[4]),
            Decimal(row[5]),
        )
        for row in rows
    }


def _check_credit_note_caps(
    *,
    orig_line_map: dict[UUID, ArInvoiceLine],
    credited_map: dict[UUID, tuple[Decimal, Decimal, Decimal, Decimal, Decimal]],
    note_lines: Sequence[ArCreditDebitNoteLine],
) -> None:
    """Enforce cumulative credit qty, taxable value, and tax-component caps (no override, A15)."""
    req_totals: dict[UUID, list[Decimal]] = {}
    for ln in note_lines:
        cur = req_totals.setdefault(
            ln.original_invoice_line_id,
            [Decimal("0.0000"), ZERO, ZERO, ZERO, ZERO],
        )
        cur[0] += ln.quantity
        cur[1] += ln.taxable_amount
        cur[2] += ln.cgst_amount
        cur[3] += ln.sgst_amount
        cur[4] += ln.igst_amount

    for orig_id, req in req_totals.items():
        orig_ln = orig_line_map[orig_id]
        prev = credited_map.get(orig_id, (Decimal("0.0000"), ZERO, ZERO, ZERO, ZERO))
        if prev[0] + req[0] > orig_ln.quantity:
            raise conflict(
                f"Credit note quantity cap exceeded on line {orig_ln.line_number}: "
                f"original={orig_ln.quantity}, credited={prev[0]}, requested={req[0]}.",
                code="credit_note_cap_exceeded",
            )
        if prev[1] + req[1] > orig_ln.taxable_amount:
            raise conflict(
                f"Credit note taxable value cap exceeded on line {orig_ln.line_number}: "
                f"original={orig_ln.taxable_amount}, credited={prev[1]}, requested={req[1]}.",
                code="credit_note_cap_exceeded",
            )
        for idx, (label, cap) in enumerate(
            (
                ("CGST", orig_ln.cgst_amount),
                ("SGST", orig_ln.sgst_amount),
                ("IGST", orig_ln.igst_amount),
            ),
            start=2,
        ):
            if prev[idx] + req[idx] > cap:
                raise conflict(
                    f"Credit note {label} cap exceeded on line {orig_ln.line_number}: "
                    f"original={cap}, credited={prev[idx]}, requested={req[idx]}.",
                    code="credit_note_cap_exceeded",
                )


def _build_note_lines_from_original(
    *,
    tenant_id: UUID,
    orig_inv: ArInvoice,
    orig_line_map: dict[UUID, ArInvoiceLine],
    line_inputs: Sequence[ArNoteLineInput],
) -> tuple[list[ArCreditDebitNoteLine], list[ArLineAmounts]]:
    """Inherit tax rate, supply type, and PoS snapshots strictly from original invoice lines."""
    built_lines: list[ArCreditDebitNoteLine] = []
    built_amounts: list[ArLineAmounts] = []
    for idx, req in enumerate(line_inputs, start=1):
        orig_ln = orig_line_map.get(req.original_invoice_line_id)
        if orig_ln is None:
            raise unprocessable_entity(
                "original_invoice_line_id does not belong to the referenced original invoice."
            )
        unit_price = req.unit_price if req.unit_price is not None else orig_ln.unit_price
        try:
            amounts = compute_ar_line_amounts(
                quantity=req.quantity,
                unit_price=unit_price,
                discount_pct=orig_ln.discount_pct,
                price_mode=orig_inv.price_mode,  # type: ignore[arg-type]
                supply_type=orig_inv.supply_type,  # type: ignore[arg-type]
                tax_regime=orig_ln.tax_regime_snapshot,
                rate_pct=orig_ln.tax_rate_pct_snapshot,
                cgst_rate_pct=orig_ln.cgst_rate_pct_snapshot,
                sgst_rate_pct=orig_ln.sgst_rate_pct_snapshot,
                igst_rate_pct=orig_ln.igst_rate_pct_snapshot,
            )
        except ValueError as exc:
            raise unprocessable_entity(str(exc)) from exc
        built_amounts.append(amounts)
        built_lines.append(
            ArCreditDebitNoteLine(
                tenant_id=tenant_id,
                note_id=UUID(int=0),
                line_number=idx,
                original_invoice_line_id=orig_ln.id,
                revenue_account_id=orig_ln.revenue_account_id,
                tax_rate_id=orig_ln.tax_rate_id,
                description=(req.description.strip() if req.description else orig_ln.description),
                hsn_sac_code_snapshot=orig_ln.hsn_sac_code_snapshot,
                quantity=req.quantity,
                unit_price=unit_price,
                taxable_amount=amounts.taxable_amount,
                tax_regime_snapshot=orig_ln.tax_regime_snapshot,
                tax_rate_pct_snapshot=orig_ln.tax_rate_pct_snapshot,
                cgst_rate_pct_snapshot=orig_ln.cgst_rate_pct_snapshot,
                sgst_rate_pct_snapshot=orig_ln.sgst_rate_pct_snapshot,
                igst_rate_pct_snapshot=orig_ln.igst_rate_pct_snapshot,
                cgst_amount=amounts.cgst_amount,
                sgst_amount=amounts.sgst_amount,
                igst_amount=amounts.igst_amount,
                tax_amount=amounts.tax_amount,
                line_total=amounts.line_total,
            )
        )
    return built_lines, built_amounts


async def list_notes(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    note_type: NoteType | None = None,
    status: InvoiceStatus | None = None,
    original_invoice_id: UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> ArNoteListRead:
    """List tenant-scoped AR credit/debit notes."""
    tenant_id = principal.active_organization_id
    stmt = select(ArCreditDebitNote).where(
        ArCreditDebitNote.tenant_id == tenant_id,
        ArCreditDebitNote.deleted_at.is_(None),
    )
    if note_type is not None:
        stmt = stmt.where(ArCreditDebitNote.note_type == note_type.value)
    if status is not None:
        stmt = stmt.where(ArCreditDebitNote.status == status.value)
    if original_invoice_id is not None:
        stmt = stmt.where(ArCreditDebitNote.original_invoice_id == original_invoice_id)

    total = int(
        (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    )
    rows = list(
        (
            await session.execute(
                stmt.order_by(
                    ArCreditDebitNote.note_date.desc(),
                    ArCreditDebitNote.created_at.desc(),
                )
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return ArNoteListRead(
        items=[ArNoteRead.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


async def get_note_detail(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    note_id: UUID,
) -> ArNoteDetailRead:
    """Fetch one AR credit or debit note with all lines."""
    tenant_id = principal.active_organization_id
    note = (
        await session.execute(
            select(ArCreditDebitNote).where(
                ArCreditDebitNote.tenant_id == tenant_id,
                ArCreditDebitNote.id == note_id,
                ArCreditDebitNote.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if note is None:
        raise NotFoundError("AR note not found.")
    return await _serialize_note_detail(session, tenant_id=tenant_id, note=note)


async def create_note(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: ArNoteCreate,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ArNoteDetailRead:
    """Create a draft AR credit or debit note linked to an issued invoice (A15)."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="ar.note.create",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission(principal, "finance:notes:create")
        return ArNoteDetailRead.model_validate(replay.body)

    settings_row = await load_org_settings(session, tenant_id=tenant_id, for_share=True)
    require_gl_ready(settings_row)

    inv_stmt = select(ArInvoice).where(
        ArInvoice.tenant_id == tenant_id,
        ArInvoice.id == payload.original_invoice_id,
        ArInvoice.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        inv_stmt = inv_stmt.with_for_update()
    orig_inv = (await session.execute(inv_stmt)).scalar_one_or_none()
    if orig_inv is None:
        raise NotFoundError("Original AR invoice not found.")
    if orig_inv.status != InvoiceStatus.ISSUED.value or orig_inv.invoice_number is None:
        raise conflict(
            "Credit/debit notes can only reference issued, non-void invoices.",
            code="original_invoice_not_issued",
        )
    if payload.note_date < orig_inv.invoice_date:
        raise unprocessable_entity("note_date must be >= original invoice_date.")

    orig_lines_stmt = (
        select(ArInvoiceLine)
        .where(
            ArInvoiceLine.tenant_id == tenant_id,
            ArInvoiceLine.invoice_id == orig_inv.id,
        )
        .order_by(ArInvoiceLine.id.asc())
    )
    if session.get_bind().dialect.name == "postgresql":
        orig_lines_stmt = orig_lines_stmt.with_for_update()
    orig_line_map = {
        ln.id: ln for ln in (await session.execute(orig_lines_stmt)).scalars().all()
    }

    built_lines, built_amounts = _build_note_lines_from_original(
        tenant_id=tenant_id,
        orig_inv=orig_inv,
        orig_line_map=orig_line_map,
        line_inputs=payload.lines,
    )
    if payload.note_type == NoteType.CREDIT_NOTE:
        credited_map = await _get_cumulative_credited_by_orig_line(
            session,
            tenant_id=tenant_id,
            orig_line_ids=[ln.original_invoice_line_id for ln in built_lines],
        )
        _check_credit_note_caps(
            orig_line_map=orig_line_map,
            credited_map=credited_map,
            note_lines=built_lines,
        )

    rounding_mode: RoundingMode = settings_row.invoice_rounding_mode  # type: ignore[assignment]
    try:
        totals = compute_ar_document_totals(built_amounts, rounding_mode=rounding_mode)
    except ValueError as exc:
        raise unprocessable_entity(str(exc)) from exc

    prefix = payload.series_prefix or (
        "CN" if payload.note_type == NoteType.CREDIT_NOTE else "DN"
    )
    sec34_exceeded = (
        payload.note_type == NoteType.CREDIT_NOTE
        and is_sec_34_credit_note_time_limit_exceeded(
            original_invoice_date=orig_inv.invoice_date,
            note_date=payload.note_date,
            fiscal_year_start_month=settings_row.fiscal_year_start_month,
        )
    )
    note = ArCreditDebitNote(
        tenant_id=tenant_id,
        note_type=payload.note_type.value,
        note_number=None,
        series_prefix=prefix,
        original_invoice_id=orig_inv.id,
        original_invoice_number_snapshot=orig_inv.invoice_number,
        original_invoice_date_snapshot=orig_inv.invoice_date,
        crm_account_id=orig_inv.crm_account_id,
        status=InvoiceStatus.DRAFT.value,
        note_date=payload.note_date,
        currency=orig_inv.currency,
        supply_type=orig_inv.supply_type,
        place_of_supply_rule=orig_inv.place_of_supply_rule,
        place_of_supply_state_code=orig_inv.place_of_supply_state_code,
        reason_code=payload.reason_code.value,
        reason_text=payload.reason_text,
        sec_34_time_limit_exceeded=sec34_exceeded,
        taxable_subtotal=totals.taxable_subtotal,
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
    session.add(note)
    await session.flush()
    for ln in built_lines:
        ln.note_id = note.id
        session.add(ln)
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.note.created",
        resource_type="ar_credit_debit_note",
        resource_id=note.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "note_type": note.note_type,
            "original_invoice_number": orig_inv.invoice_number,
            "grand_total": str(note.grand_total),
            "sec_34_time_limit_exceeded": note.sec_34_time_limit_exceeded,
        },
    )
    dto = await _serialize_note_detail(session, tenant_id=tenant_id, note=note, lines=built_lines)
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=201,
        response_body=dto.model_dump(mode="json"),
    )
    return dto


async def update_note(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    note_id: UUID,
    payload: ArNoteUpdate,
    request: Request | None = None,
) -> ArNoteDetailRead:
    """Update a draft AR credit/debit note; `lines` replaces the full array."""
    tenant_id = principal.active_organization_id
    stmt = select(ArCreditDebitNote).where(
        ArCreditDebitNote.tenant_id == tenant_id,
        ArCreditDebitNote.id == note_id,
        ArCreditDebitNote.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    note = (await session.execute(stmt)).scalar_one_or_none()
    if note is None:
        raise NotFoundError("AR note not found.")
    if note.status != InvoiceStatus.DRAFT.value:
        raise conflict("Issued or voided AR notes are immutable.", code="note_not_draft")
    if note.version != payload.expected_version:
        raise ConflictError("AR note was modified concurrently. Reload and retry.")

    settings_row = await load_org_settings(session, tenant_id=tenant_id, for_share=True)
    orig_inv = (
        await session.execute(
            select(ArInvoice).where(
                ArInvoice.tenant_id == tenant_id,
                ArInvoice.id == note.original_invoice_id,
            )
        )
    ).scalar_one()
    new_date = payload.note_date if payload.note_date is not None else note.note_date
    if new_date < orig_inv.invoice_date:
        raise unprocessable_entity("note_date must be >= original invoice_date.")

    existing_lines = await _load_note_lines(
        session, tenant_id=tenant_id, note_id=note.id, for_update=True
    )
    orig_line_map = {
        ln.id: ln
        for ln in (
            await session.execute(
                select(ArInvoiceLine).where(
                    ArInvoiceLine.tenant_id == tenant_id,
                    ArInvoiceLine.invoice_id == orig_inv.id,
                )
            )
        )
        .scalars()
        .all()
    }
    line_inputs = (
        payload.lines
        if payload.lines is not None
        else [
            ArNoteLineInput(
                original_invoice_line_id=ln.original_invoice_line_id,
                quantity=ln.quantity,
                unit_price=ln.unit_price,
                description=ln.description,
            )
            for ln in existing_lines
        ]
    )
    built_lines, built_amounts = _build_note_lines_from_original(
        tenant_id=tenant_id,
        orig_inv=orig_inv,
        orig_line_map=orig_line_map,
        line_inputs=line_inputs,
    )
    if note.note_type == NoteType.CREDIT_NOTE.value:
        credited_map = await _get_cumulative_credited_by_orig_line(
            session,
            tenant_id=tenant_id,
            orig_line_ids=[ln.original_invoice_line_id for ln in built_lines],
        )
        _check_credit_note_caps(
            orig_line_map=orig_line_map,
            credited_map=credited_map,
            note_lines=built_lines,
        )
    rounding_mode: RoundingMode = settings_row.invoice_rounding_mode  # type: ignore[assignment]
    totals = compute_ar_document_totals(built_amounts, rounding_mode=rounding_mode)

    await session.execute(
        delete(ArCreditDebitNoteLine).where(
            ArCreditDebitNoteLine.tenant_id == tenant_id,
            ArCreditDebitNoteLine.note_id == note.id,
        )
    )
    for ln in built_lines:
        ln.note_id = note.id
        session.add(ln)

    note.note_date = new_date
    if payload.series_prefix is not None:
        note.series_prefix = payload.series_prefix
    if payload.reason_code is not None:
        note.reason_code = payload.reason_code.value
    if payload.reason_text is not None:
        note.reason_text = payload.reason_text.strip()
    if "notes" in payload.model_fields_set:
        note.notes = payload.notes.strip() if payload.notes and payload.notes.strip() else None
    note.sec_34_time_limit_exceeded = (
        note.note_type == NoteType.CREDIT_NOTE.value
        and is_sec_34_credit_note_time_limit_exceeded(
            original_invoice_date=orig_inv.invoice_date,
            note_date=new_date,
            fiscal_year_start_month=settings_row.fiscal_year_start_month,
        )
    )
    note.taxable_subtotal = totals.taxable_subtotal
    note.cgst_total = totals.cgst_total
    note.sgst_total = totals.sgst_total
    note.igst_total = totals.igst_total
    note.tax_total = totals.tax_total
    note.round_off_amount = totals.round_off_amount
    note.grand_total = totals.grand_total
    note.version += 1
    note.updated_by = principal.user_id
    await session.flush()
    await session.refresh(note, attribute_names=["updated_at"])

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.note.updated",
        resource_type="ar_credit_debit_note",
        resource_id=note.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"grand_total": str(note.grand_total), "version": note.version},
    )
    return await _serialize_note_detail(session, tenant_id=tenant_id, note=note, lines=built_lines)


async def delete_note(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    note_id: UUID,
    expected_version: int,
    request: Request | None = None,
) -> None:
    """Soft-delete a draft AR credit/debit note."""
    tenant_id = principal.active_organization_id
    stmt = select(ArCreditDebitNote).where(
        ArCreditDebitNote.tenant_id == tenant_id,
        ArCreditDebitNote.id == note_id,
        ArCreditDebitNote.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    note = (await session.execute(stmt)).scalar_one_or_none()
    if note is None:
        raise NotFoundError("AR note not found.")
    if note.status != InvoiceStatus.DRAFT.value:
        raise conflict("Issued or voided AR notes cannot be deleted.", code="note_not_draft")
    if note.version != expected_version:
        raise ConflictError("AR note was modified concurrently. Reload and retry.")

    note.deleted_at = datetime.now(UTC)
    note.version += 1
    note.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.note.deleted",
        resource_type="ar_credit_debit_note",
        resource_id=note.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"note_type": note.note_type},
    )


async def issue_note(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    note_id: UUID,
    payload: ArIssueRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ArNoteDetailRead:
    """Atomically issue a Credit/Debit Note, enforcing caps under row locks and serial LAST."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"ar.note.issue:{note_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission(principal, "finance:notes:issue")
        return ArNoteDetailRead.model_validate(replay.body)

    settings_row = await load_org_settings(session, tenant_id=tenant_id, for_share=True)
    func_ccy = require_gl_ready(settings_row)

    pre_orig_inv_id = await session.scalar(
        select(ArCreditDebitNote.original_invoice_id).where(
            ArCreditDebitNote.tenant_id == tenant_id,
            ArCreditDebitNote.id == note_id,
            ArCreditDebitNote.deleted_at.is_(None),
        )
    )
    if pre_orig_inv_id is None:
        raise NotFoundError("AR note not found.")

    orig_stmt = select(ArInvoice).where(
        ArInvoice.tenant_id == tenant_id,
        ArInvoice.id == pre_orig_inv_id,
    )
    if session.get_bind().dialect.name == "postgresql":
        orig_stmt = orig_stmt.with_for_update()
    orig_inv = (await session.execute(orig_stmt)).scalar_one()
    if orig_inv.status != InvoiceStatus.ISSUED.value:
        raise conflict(
            "Original invoice is no longer issued; cannot issue adjustment note.",
            code="original_invoice_not_issued",
        )

    orig_lines_stmt = (
        select(ArInvoiceLine)
        .where(
            ArInvoiceLine.tenant_id == tenant_id,
            ArInvoiceLine.invoice_id == orig_inv.id,
        )
        .order_by(ArInvoiceLine.id.asc())
    )
    if session.get_bind().dialect.name == "postgresql":
        orig_lines_stmt = orig_lines_stmt.with_for_update()
    orig_line_map = {
        ln.id: ln for ln in (await session.execute(orig_lines_stmt)).scalars().all()
    }

    note_stmt = select(ArCreditDebitNote).where(
        ArCreditDebitNote.tenant_id == tenant_id,
        ArCreditDebitNote.id == note_id,
        ArCreditDebitNote.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        note_stmt = note_stmt.with_for_update()
    note = (await session.execute(note_stmt)).scalar_one_or_none()
    if note is None:
        raise NotFoundError("AR note not found.")
    if note.status != InvoiceStatus.DRAFT.value:
        raise conflict("Only draft AR notes can be issued.", code="note_not_draft")
    if note.version != payload.expected_version:
        raise ConflictError("AR note was modified concurrently. Reload and retry.")
    if note.currency != func_ccy:
        raise conflict(
            f"Note currency '{note.currency}' does not match GL functional currency '{func_ccy}'.",
            code="currency_mismatch_functional_gl",
        )
    if note.grand_total <= ZERO:
        raise unprocessable_entity("grand_total must be > 0 to issue a note.")

    if (
        not settings_row.allow_self_issue_invoice
        and note.creator_membership_id == principal.membership_id
    ):
        raise AppError(
            "Segregation of Duties: You cannot issue a note you created unless "
            "allow_self_issue_invoice is enabled.",
            code="segregation_of_duties_violation",
            status_code=403,
        )

    lines = await _load_note_lines(
        session, tenant_id=tenant_id, note_id=note.id, for_update=True
    )
    if not lines:
        raise unprocessable_entity("Cannot issue a note without lines.")

    if note.note_type == NoteType.CREDIT_NOTE.value:
        credited_map = await _get_cumulative_credited_by_orig_line(
            session,
            tenant_id=tenant_id,
            orig_line_ids=[ln.original_invoice_line_id for ln in lines],
        )
        _check_credit_note_caps(
            orig_line_map=orig_line_map,
            credited_map=credited_map,
            note_lines=lines,
        )
        from app.modules.payments.common import get_invoice_effective_totals

        _, _, net_applied_at_date, open_at_date = await get_invoice_effective_totals(
            session, tenant_id=tenant_id, invoice_id=orig_inv.id, as_of_date=note.note_date
        )
        _, _, net_applied_all, open_all = await get_invoice_effective_totals(
            session, tenant_id=tenant_id, invoice_id=orig_inv.id, as_of_date=date(9999, 12, 31)
        )
        if (net_applied_at_date > ZERO and open_at_date - note.grand_total < ZERO) or (
            net_applied_all > ZERO and open_all - note.grand_total < ZERO
        ):
            raise conflict(
                "Credit note exceeds remaining unpaid invoice balance. Unapply receipts first.",
                code="credit_exceeds_unpaid_balance",
            )

    fy, period = await resolve_fiscal_year_and_period(
        session, tenant_id=tenant_id, doc_date=note.note_date, for_share=True
    )
    override_reason = check_period_postable(
        period,
        has_post_closed_permission="finance:periods:post_closed" in principal.permissions,
        override_reason=payload.closed_period_override_reason,
    )

    ar_ctrl = await resolve_system_account(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        subtype="accounts_receivable",
        expected_types=ASSET_TYPES,
        require_contra=False,
        for_share=True,
    )
    sales_contra = (
        await resolve_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="sales_contra",
            expected_types=REVENUE_TYPES,
            require_contra=True,
            for_share=True,
        )
        if note.note_type == NoteType.CREDIT_NOTE.value
        else None
    )

    tax_rate_ids = sorted({ln.tax_rate_id for ln in lines if ln.tax_rate_id is not None}, key=str)
    tr_map: dict[UUID, FinTaxRate] = {}
    if tax_rate_ids:
        tr_map = {
            r.id: r
            for r in (
                await session.execute(
                    select(FinTaxRate).where(
                        FinTaxRate.tenant_id == tenant_id,
                        FinTaxRate.id.in_(tax_rate_ids),
                    )
                )
            )
            .scalars()
            .all()
        }
    out_cgst_def = (
        await resolve_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="output_cgst",
            expected_types=LIABILITY_TYPES,
            require_contra=False,
            for_share=True,
        )
        if note.cgst_total > ZERO
        else None
    )
    out_sgst_def = (
        await resolve_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="output_sgst",
            expected_types=LIABILITY_TYPES,
            require_contra=False,
            for_share=True,
        )
        if note.sgst_total > ZERO
        else None
    )
    out_igst_def = (
        await resolve_system_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="output_igst",
            expected_types=LIABILITY_TYPES,
            require_contra=False,
            for_share=True,
        )
        if note.igst_total > ZERO
        else None
    )

    tax_totals_by_acct: dict[UUID, Decimal] = {}
    rev_totals_by_acct: dict[UUID, Decimal] = {}
    for ln in lines:
        if sales_contra is not None:
            rev_totals_by_acct[sales_contra.id] = (
                rev_totals_by_acct.get(sales_contra.id, ZERO) + ln.taxable_amount
            )
        else:
            rev_acct = await lock_account_for_share(
                session, tenant_id=tenant_id, account_id=ln.revenue_account_id
            )
            validate_account_for_posting(
                rev_acct, expected_types=REVENUE_TYPES, label="revenue", require_contra=False
            )
            rev_totals_by_acct[ln.revenue_account_id] = (
                rev_totals_by_acct.get(ln.revenue_account_id, ZERO) + ln.taxable_amount
            )
        tr = tr_map.get(ln.tax_rate_id) if ln.tax_rate_id else None
        if ln.cgst_amount > ZERO:
            aid = (
                tr.output_cgst_account_id
                if (tr and tr.output_cgst_account_id)
                else (out_cgst_def.id if out_cgst_def else None)
            )
            if aid is None:
                raise conflict(
                    "Output CGST account mapping is missing.",
                    code="invalid_account_mapping",
                )
            mapped = await lock_account_for_share(session, tenant_id=tenant_id, account_id=aid)
            validate_account_for_posting(
                mapped, expected_types=LIABILITY_TYPES, label="output_cgst", require_contra=False
            )
            tax_totals_by_acct[aid] = tax_totals_by_acct.get(aid, ZERO) + ln.cgst_amount
        if ln.sgst_amount > ZERO:
            aid = (
                tr.output_sgst_account_id
                if (tr and tr.output_sgst_account_id)
                else (out_sgst_def.id if out_sgst_def else None)
            )
            if aid is None:
                raise conflict(
                    "Output SGST account mapping is missing.",
                    code="invalid_account_mapping",
                )
            mapped = await lock_account_for_share(session, tenant_id=tenant_id, account_id=aid)
            validate_account_for_posting(
                mapped, expected_types=LIABILITY_TYPES, label="output_sgst", require_contra=False
            )
            tax_totals_by_acct[aid] = tax_totals_by_acct.get(aid, ZERO) + ln.sgst_amount
        if ln.igst_amount > ZERO:
            aid = (
                tr.output_igst_account_id
                if (tr and tr.output_igst_account_id)
                else (out_igst_def.id if out_igst_def else None)
            )
            if aid is None:
                raise conflict(
                    "Output IGST account mapping is missing.",
                    code="invalid_account_mapping",
                )
            mapped = await lock_account_for_share(session, tenant_id=tenant_id, account_id=aid)
            validate_account_for_posting(
                mapped, expected_types=LIABILITY_TYPES, label="output_igst", require_contra=False
            )
            tax_totals_by_acct[aid] = tax_totals_by_acct.get(aid, ZERO) + ln.igst_amount

    is_credit = note.note_type == NoteType.CREDIT_NOTE.value
    je_lines: list[JournalLineInput] = []
    if is_credit:
        # Credit Note: Dr 4300 Sales Contra, Dr Output GST, Cr 1200 AR
        for aid, amt in rev_totals_by_acct.items():
            if amt > ZERO:
                je_lines.append(
                    JournalLineInput(account_id=aid, debit_amount=amt, credit_amount=ZERO)
                )
        for aid, amt in tax_totals_by_acct.items():
            if amt > ZERO:
                je_lines.append(
                    JournalLineInput(account_id=aid, debit_amount=amt, credit_amount=ZERO)
                )
        je_lines.append(
            JournalLineInput(
                account_id=ar_ctrl.id,
                debit_amount=ZERO,
                credit_amount=note.grand_total,
                partner_type=PartnerType.CRM_ACCOUNT,
                partner_id=note.crm_account_id,
            )
        )
        if note.round_off_amount > ZERO:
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
                    debit_amount=note.round_off_amount,
                    credit_amount=ZERO,
                )
            )
        elif note.round_off_amount < ZERO:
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
                    debit_amount=ZERO,
                    credit_amount=abs(note.round_off_amount),
                )
            )
    else:
        # Debit Note: Dr 1200 AR, Cr Revenue, Cr Output GST
        je_lines.append(
            JournalLineInput(
                account_id=ar_ctrl.id,
                debit_amount=note.grand_total,
                credit_amount=ZERO,
                partner_type=PartnerType.CRM_ACCOUNT,
                partner_id=note.crm_account_id,
            )
        )
        for aid, amt in rev_totals_by_acct.items():
            if amt > ZERO:
                je_lines.append(
                    JournalLineInput(account_id=aid, debit_amount=ZERO, credit_amount=amt)
                )
        for aid, amt in tax_totals_by_acct.items():
            if amt > ZERO:
                je_lines.append(
                    JournalLineInput(account_id=aid, debit_amount=ZERO, credit_amount=amt)
                )
        if note.round_off_amount > ZERO:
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
                    debit_amount=ZERO,
                    credit_amount=note.round_off_amount,
                )
            )
        elif note.round_off_amount < ZERO:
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
                    debit_amount=abs(note.round_off_amount),
                    credit_amount=ZERO,
                )
            )

    doc_type = ArSequenceDocType.CREDIT_NOTE if is_credit else ArSequenceDocType.DEBIT_NOTE
    await check_ar_date_not_before_last_issued(
        session,
        tenant_id=tenant_id,
        doc_type=doc_type,
        series_prefix=note.series_prefix,
        fiscal_year=fy,
        doc_date=note.note_date,
    )

    source_type = "ar_credit_note" if is_credit else "ar_debit_note"
    je = await post_system_journal_entry(
        session,
        tenant_id=tenant_id,
        source_module=JournalSourceModule.AR,
        source_type=source_type,
        source_id=note.id,
        source_event="issued",
        posting_date=note.note_date,
        description=f"AR {'Credit' if is_credit else 'Debit'} Note vs {orig_inv.invoice_number}",
        lines=je_lines,
        actor_membership_id=principal.membership_id,
        actor_user_id=principal.user_id,
        reference=f"AR-NOTE:{str(note.id)[:22]}",
        allow_soft_closed="finance:periods:post_closed" in principal.permissions,
        closed_period_override_reason=override_reason,
    )

    note_number = await allocate_ar_document_number(
        session,
        tenant_id=tenant_id,
        doc_type=doc_type,
        series_prefix=note.series_prefix,
        fiscal_year=fy,
        doc_date=note.note_date,
    )

    note.note_number = note_number
    note.fiscal_year_id = fy.id
    note.fiscal_period_id = period.id
    note.journal_entry_id = je.id
    note.status = InvoiceStatus.ISSUED.value
    note.issued_at = datetime.now(UTC)
    note.issued_by_membership_id = principal.membership_id
    note.closed_period_override_reason = override_reason
    note.version += 1
    note.updated_by = principal.user_id
    await session.flush()
    from app.modules.payments.common import bump_invoice_settlement_version

    await bump_invoice_settlement_version(
        session, tenant_id=tenant_id, invoice_id=orig_inv.id
    )
    await session.refresh(note, attribute_names=["updated_at"])

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.note.issued",
        resource_type="ar_credit_debit_note",
        resource_id=note.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "note_number": note_number,
            "note_type": note.note_type,
            "original_invoice_number": note.original_invoice_number_snapshot,
            "grand_total": str(note.grand_total),
            "sec_34_time_limit_exceeded": note.sec_34_time_limit_exceeded,
        },
    )
    dto = await _serialize_note_detail(session, tenant_id=tenant_id, note=note, lines=lines)
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=dto.model_dump(mode="json"),
    )
    return dto


async def void_note(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    note_id: UUID,
    payload: ArVoidRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ArNoteDetailRead:
    """Void an issued AR credit/debit note within its original fiscal period (A16)."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"ar.note.void:{note_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission(principal, "finance:notes:void")
        return ArNoteDetailRead.model_validate(replay.body)

    # Section 9.1 lock order: lock parent ArInvoice FOR UPDATE BEFORE locking the note
    pre_orig_inv_id = await session.scalar(
        select(ArCreditDebitNote.original_invoice_id).where(
            ArCreditDebitNote.tenant_id == tenant_id,
            ArCreditDebitNote.id == note_id,
            ArCreditDebitNote.deleted_at.is_(None),
        )
    )
    if pre_orig_inv_id is None:
        raise NotFoundError("AR note not found.")

    orig_stmt = select(ArInvoice).where(
        ArInvoice.tenant_id == tenant_id,
        ArInvoice.id == pre_orig_inv_id,
    )
    if session.get_bind().dialect.name == "postgresql":
        orig_stmt = orig_stmt.with_for_update()
    await session.execute(orig_stmt)

    note_stmt = select(ArCreditDebitNote).where(
        ArCreditDebitNote.tenant_id == tenant_id,
        ArCreditDebitNote.id == note_id,
        ArCreditDebitNote.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        note_stmt = note_stmt.with_for_update()
    note = (await session.execute(note_stmt)).scalar_one_or_none()
    if note is None:
        raise NotFoundError("AR note not found.")
    if note.status != InvoiceStatus.ISSUED.value:
        raise conflict("Only issued AR notes can be voided.", code="note_not_issued")
    if note.version != payload.expected_version:
        raise ConflictError("AR note was modified concurrently. Reload and retry.")
    if payload.void_date < note.note_date:
        raise unprocessable_entity("void_date must be >= note_date.")

    if note.note_type == NoteType.DEBIT_NOTE.value:
        from app.modules.payments.common import get_invoice_effective_totals

        _, _, net_applied_at_date, open_at_date = await get_invoice_effective_totals(
            session, tenant_id=tenant_id, invoice_id=pre_orig_inv_id, as_of_date=payload.void_date
        )
        _, _, net_applied_all, open_all = await get_invoice_effective_totals(
            session,
            tenant_id=tenant_id,
            invoice_id=pre_orig_inv_id,
            as_of_date=date(9999, 12, 31),
        )
        if (net_applied_at_date > ZERO and open_at_date - note.grand_total < ZERO) or (
            net_applied_all > ZERO and open_all - note.grand_total < ZERO
        ):
            raise conflict(
                "Cannot void debit note because applied receipts depend on it. "
                "Unapply receipts first.",
                code="note_void_exceeds_unpaid_balance",
            )

    _, void_period = await resolve_fiscal_year_and_period(
        session, tenant_id=tenant_id, doc_date=payload.void_date, for_share=True
    )
    if void_period.id != note.fiscal_period_id:
        raise conflict(
            "Notes can only be voided within their original fiscal period.",
            code="void_outside_original_period",
        )
    override_reason = check_period_postable(
        void_period,
        has_post_closed_permission="finance:periods:post_closed" in principal.permissions,
        override_reason=payload.closed_period_override_reason,
    )
    if note.journal_entry_id is None:
        raise conflict("Note lacks linked journal entry.", code="invalid_note_state")
    rev_je = await post_reciprocal_je_reversal(
        session,
        tenant_id=tenant_id,
        original_je_id=note.journal_entry_id,
        reversal_date=payload.void_date,
        reason=payload.reason,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        period=void_period,
        override_reason=override_reason,
    )

    note.status = InvoiceStatus.VOID.value
    note.void_date = payload.void_date
    note.voided_at = datetime.now(UTC)
    note.voided_by_membership_id = principal.membership_id
    note.void_reason = payload.reason
    note.reversal_journal_entry_id = rev_je.id
    note.version += 1
    note.updated_by = principal.user_id
    await session.flush()
    from app.modules.payments.common import bump_invoice_settlement_version

    await bump_invoice_settlement_version(
        session, tenant_id=tenant_id, invoice_id=pre_orig_inv_id
    )
    await session.refresh(note, attribute_names=["updated_at"])

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.note.voided",
        resource_type="ar_credit_debit_note",
        resource_id=note.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "note_number": note.note_number,
            "reversal_journal_entry_number": rev_je.entry_number,
            "void_date": payload.void_date.isoformat(),
        },
    )
    dto = await _serialize_note_detail(session, tenant_id=tenant_id, note=note)
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=dto.model_dump(mode="json"),
    )
    return dto
