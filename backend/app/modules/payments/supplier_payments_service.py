"""Supplier Payments lifecycle: draft, submit, reject, cancel, post, allocate, unapply, reverse.

All financial events and GL postings commit atomically in one transaction using the
Section 9.2 global lock order:
  idempotency -> organization_settings (FOR SHARE) -> fin_payment_accounts (FOR SHARE)
  -> proc_suppliers (FOR SHARE) -> fin_payments (FOR UPDATE) -> ap_bills (sorted FOR UPDATE)
  -> fin_fiscal_years / fin_fiscal_periods (FOR SHARE) -> fin_accounts (FOR SHARE)
  -> fin_payment_number_sequences -> post_system_journal_entry.

Buyer-perspective accounting (Plan Section 6 & B5):
  Post (P):    Dr 1410 Supplier Advances / Cr Cash or Bank  (advance_delta = +gross)
  Apply (A):   Dr 2100 Accounts Payable  / Cr 1410 Supplier Advances (advance_delta = -amt)
  Unapply (U): Dr 1410 Supplier Advances / Cr 2100 Accounts Payable  (advance_delta = +amt)
  Reverse (R): unwind active allocations (U) newest-first, then
               Dr Cash or Bank / Cr 1410 Supplier Advances  (advance_delta = -gross)
"""

from __future__ import annotations

import uuid as _uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import Request
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, BadRequestError, ConflictError, NotFoundError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.ap.models import ApBill, ApBillStatus
from app.modules.ar.common import require_idempotency_key
from app.modules.ar.money import ZERO, round2
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.authentication.rate_limit import _enforce_redis_window_limit
from app.modules.crm.common import EXPORT_MAX_ROWS, render_csv_rows
from app.modules.finance.models import (
    FinJournalLine,
    JournalSourceModule,
    PartnerType,
)
from app.modules.finance.posting_service import (
    check_period_postable,
    post_system_journal_entry,
)
from app.modules.finance.schemas import JournalEntryDetailRead, JournalLineInput
from app.modules.inventory_gl.posting import org_today
from app.modules.payments.common import (
    BANK_METHODS,
    allocate_payment_number,
    bump_bill_settlement_version,
    canonical_digest,
    canonicalize_transaction_id,
    fmt2,
    fy_code_for_date,
    get_bill_effective_totals,
    get_max_payment_event_date,
    get_payment_balances_map,
    lock_org_settings_for_share,
    normalize_reference,
    require_supplier_payments_enabled,
    resolve_ap_control_account,
    resolve_supplier_advance_account,
)
from app.modules.payments.models import (
    AllocationKind,
    FinBankMovement,
    FinPayment,
    FinPaymentAllocation,
    FinPaymentCommand,
    FinPaymentEvent,
    PaymentDirection,
    PaymentEventKind,
    PaymentMethod,
    PaymentStatus,
)
from app.modules.payments.receipts_service import (
    _check_future_date,
    _lock_fy_period,
    _lock_payment_account_for_share,
    _next_payment_sequence,
    _record_command,
    _require_perm,
    _validate_method_and_evidence,
)
from app.modules.payments.schemas import (
    SupplierPaymentAllocateRequest,
    SupplierPaymentAllocationInput,
    SupplierPaymentAllocationRead,
    SupplierPaymentCreateRequest,
    SupplierPaymentDetailRead,
    SupplierPaymentEventRead,
    SupplierPaymentListRead,
    SupplierPaymentPostRequest,
    SupplierPaymentRead,
    SupplierPaymentRejectRequest,
    SupplierPaymentReverseRequest,
    SupplierPaymentUnapplyRequest,
    SupplierPaymentUpdateRequest,
    SupplierPaymentVersionActionRequest,
)
from app.modules.procurement.models import ProcSupplier


async def _lock_supplier_payment_for_update(
    session: AsyncSession, *, tenant_id: UUID, payment_id: UUID
) -> FinPayment:
    stmt = select(FinPayment).where(
        FinPayment.tenant_id == tenant_id,
        FinPayment.id == payment_id,
        FinPayment.direction == PaymentDirection.SUPPLIER_PAYMENT.value,
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    pay = (await session.execute(stmt)).scalar_one_or_none()
    if pay is None:
        raise NotFoundError("Supplier payment not found.")
    return pay


async def _lock_supplier_for_share(
    session: AsyncSession, *, tenant_id: UUID, supplier_id: UUID
) -> ProcSupplier:
    stmt = select(ProcSupplier).where(
        ProcSupplier.tenant_id == tenant_id,
        ProcSupplier.id == supplier_id,
        ProcSupplier.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Supplier not found.")
    if not row.is_active:
        raise AppError(
            "Selected supplier is inactive.",
            code="supplier_inactive",
            status_code=422,
        )
    return row


async def _lock_bills_sorted(
    session: AsyncSession, *, tenant_id: UUID, bill_ids: list[UUID]
) -> dict[UUID, ApBill]:
    sorted_ids = sorted(set(bill_ids), key=str)
    if not sorted_ids:
        return {}
    stmt = (
        select(ApBill)
        .where(
            ApBill.tenant_id == tenant_id,
            ApBill.id.in_(sorted_ids),
            ApBill.deleted_at.is_(None),
        )
        .order_by(ApBill.id.asc())
        .execution_options(populate_existing=True)
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    rows = list((await session.execute(stmt)).scalars().all())
    by_id = {r.id: r for r in rows}
    missing = [str(i) for i in sorted_ids if i not in by_id]
    if missing:
        raise NotFoundError(f"AP bill(s) not found: {', '.join(missing)}")
    return by_id


async def _check_durable_command_replay(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    operation: str,
    raw_key: str,
    digest: str,
    idem_id: UUID,
    required_perm: str,
    principal: TenantPrincipalContext,
    response_status: int = 200,
) -> SupplierPaymentDetailRead | None:
    """Replay durable FinPaymentCommand after idempotency_keys TTL cleanup."""
    cmd = await session.scalar(
        select(FinPaymentCommand).where(
            FinPaymentCommand.tenant_id == tenant_id,
            FinPaymentCommand.actor_user_id == actor_user_id,
            FinPaymentCommand.operation == operation,
            FinPaymentCommand.idempotency_key == raw_key,
        )
    )
    if cmd is None:
        return None
    _require_perm(principal, required_perm)
    if cmd.request_digest != digest:
        raise AppError(
            "Idempotency-Key was already used with a different request payload.",
            code="idempotency_payload_mismatch",
            status_code=422,
        )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=response_status,
        response_body=cmd.response_body,
    )
    await session.commit()
    return SupplierPaymentDetailRead.model_validate(cmd.response_body)


def _serialize_alloc_inputs(items: list[SupplierPaymentAllocationInput]) -> list[dict[str, str]]:
    seen: set[UUID] = set()
    out: list[dict[str, str]] = []
    for item in items:
        if item.bill_id in seen:
            raise AppError(
                f"Duplicate bill_id '{item.bill_id}' in allocation batch.",
                code="duplicate_allocation_target",
                status_code=422,
            )
        seen.add(item.bill_id)
        entry: dict[str, str] = {"bill_id": str(item.bill_id), "amount": item.amount}
        if item.expected_settlement_version is not None:
            entry["expected_settlement_version"] = str(item.expected_settlement_version)
        out.append(entry)
    return out


async def _build_supplier_payment_read(
    session: AsyncSession, *, tenant_id: UUID, pay: FinPayment
) -> SupplierPaymentRead:
    await session.refresh(pay, attribute_names=["created_at", "updated_at"])
    bal_map = await get_payment_balances_map(session, tenant_id=tenant_id, payment_ids=[pay.id])
    allocated, available = bal_map.get(pay.id, (ZERO, ZERO))
    if pay.supplier_id is None:
        raise ConflictError("Supplier payment is missing supplier_id.")
    return SupplierPaymentRead(
        id=pay.id,
        direction=pay.direction,
        payment_number=pay.payment_number,
        fy_code=pay.fy_code,
        supplier_id=pay.supplier_id,
        payment_account_id=pay.payment_account_id,
        advance_account_id=pay.advance_account_id,
        currency=pay.currency,
        gross_amount=fmt2(pay.gross_amount),
        allocated_amount=fmt2(allocated),
        available_advance=fmt2(available),
        effective_date=pay.effective_date,
        method=pay.method,
        raw_reference=pay.raw_reference,
        canonical_transaction_id=pay.canonical_transaction_id,
        cash_voucher_no=pay.cash_voucher_no,
        evidence_ref=pay.evidence_ref,
        memo=pay.memo,
        status=pay.status,
        version=pay.version,
        posted_at=pay.posted_at,
        reversed_at=pay.reversed_at,
        created_at=pay.created_at,
        updated_at=pay.updated_at,
    )


async def build_supplier_payment_detail(
    session: AsyncSession, *, tenant_id: UUID, pay: FinPayment
) -> SupplierPaymentDetailRead:
    base = await _build_supplier_payment_read(session, tenant_id=tenant_id, pay=pay)
    events = list(
        (
            await session.execute(
                select(FinPaymentEvent)
                .where(
                    FinPaymentEvent.tenant_id == tenant_id,
                    FinPaymentEvent.payment_id == pay.id,
                )
                .order_by(FinPaymentEvent.payment_sequence.asc())
            )
        )
        .scalars()
        .all()
    )
    evt_by_id = {e.id: e for e in events}
    allocs = list(
        (
            await session.execute(
                select(FinPaymentAllocation)
                .where(
                    FinPaymentAllocation.tenant_id == tenant_id,
                    FinPaymentAllocation.payment_id == pay.id,
                )
                .order_by(FinPaymentAllocation.created_at.asc(), FinPaymentAllocation.id.asc())
            )
        )
        .scalars()
        .all()
    )
    unapplied_orig_ids = {
        a.original_allocation_id
        for a in allocs
        if a.allocation_kind == AllocationKind.UNAPPLY.value
        and a.original_allocation_id is not None
    }
    return SupplierPaymentDetailRead(
        **base.model_dump(),
        maker_membership_id=pay.maker_membership_id,
        last_editor_membership_id=pay.last_editor_membership_id,
        submitted_by_membership_id=pay.submitted_by_membership_id,
        submitted_at=pay.submitted_at,
        rejection_reason=pay.rejection_reason,
        posted_by_membership_id=pay.posted_by_membership_id,
        reversed_by_membership_id=pay.reversed_by_membership_id,
        reversal_date=pay.reversal_date,
        reversal_reason=pay.reversal_reason,
        bank_movement_id=pay.bank_movement_id,
        pending_initial_allocations=list(pay.pending_initial_allocations or []),
        events=[
            SupplierPaymentEventRead(
                id=e.id,
                event_kind=e.event_kind,
                batch_id=e.batch_id,
                batch_ordinal=e.batch_ordinal,
                payment_sequence=e.payment_sequence,
                effective_date=e.effective_date,
                advance_delta=fmt2(e.advance_delta),
                journal_entry_id=e.journal_entry_id,
                original_event_id=e.original_event_id,
                reason=e.reason,
                actor_membership_id=e.actor_membership_id,
                created_at=e.created_at,
            )
            for e in events
        ],
        allocations=[
            SupplierPaymentAllocationRead(
                id=a.id,
                event_id=a.event_id,
                payment_id=a.payment_id,
                allocation_kind=a.allocation_kind,
                bill_id=a.bill_id,
                amount=fmt2(a.amount),
                original_allocation_id=a.original_allocation_id,
                is_unapplied=(a.id in unapplied_orig_ids),
                effective_date=evt_by_id[a.event_id].effective_date,
                journal_entry_id=evt_by_id[a.event_id].journal_entry_id,
                created_at=a.created_at,
            )
            for a in allocs
            if a.bill_id is not None and a.event_id in evt_by_id
        ],
    )


async def list_supplier_payments(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    status: str | None = None,
    supplier_id: UUID | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> SupplierPaymentListRead:
    tenant_id = principal.active_organization_id
    conds = [
        FinPayment.tenant_id == tenant_id,
        FinPayment.direction == PaymentDirection.SUPPLIER_PAYMENT.value,
    ]
    if status:
        conds.append(FinPayment.status == status)
    if supplier_id is not None:
        conds.append(FinPayment.supplier_id == supplier_id)
    if q and q.strip():
        pat = f"%{q.strip()}%"
        conds.append(
            or_(
                FinPayment.payment_number.ilike(pat),
                FinPayment.raw_reference.ilike(pat),
                FinPayment.canonical_transaction_id.ilike(pat),
                FinPayment.cash_voucher_no.ilike(pat),
            )
        )
    total = int(
        (await session.scalar(select(func.count(FinPayment.id)).where(*conds))) or 0
    )
    rows = list(
        (
            await session.execute(
                select(FinPayment)
                .where(*conds)
                .order_by(FinPayment.effective_date.desc(), FinPayment.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    bal_map = await get_payment_balances_map(
        session, tenant_id=tenant_id, payment_ids=[r.id for r in rows]
    )
    items = [
        SupplierPaymentRead(
            id=r.id,
            direction=r.direction,
            payment_number=r.payment_number,
            fy_code=r.fy_code,
            supplier_id=r.supplier_id,
            payment_account_id=r.payment_account_id,
            advance_account_id=r.advance_account_id,
            currency=r.currency,
            gross_amount=fmt2(r.gross_amount),
            allocated_amount=fmt2(bal_map.get(r.id, (ZERO, ZERO))[0]),
            available_advance=fmt2(bal_map.get(r.id, (ZERO, ZERO))[1]),
            effective_date=r.effective_date,
            method=r.method,
            raw_reference=r.raw_reference,
            canonical_transaction_id=r.canonical_transaction_id,
            cash_voucher_no=r.cash_voucher_no,
            evidence_ref=r.evidence_ref,
            memo=r.memo,
            status=r.status,
            version=r.version,
            posted_at=r.posted_at,
            reversed_at=r.reversed_at,
            created_at=r.created_at,
            updated_at=r.updated_at,
        )
        for r in rows
        if r.supplier_id is not None
    ]
    return SupplierPaymentListRead(items=items, total=total, limit=limit, offset=offset)


async def export_supplier_payments_csv(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    status: str | None = None,
    supplier_id: UUID | None = None,
    q: str | None = None,
    request: Request | None = None,
) -> str:
    await _enforce_redis_window_limit(
        key=(
            f"ratelimit:supplier_payments_export:"
            f"{principal.active_organization_id}:{principal.user_id}"
        ),
        max_attempts=10,
        window_sec=300,
        message="Too many supplier payment exports. Try again shortly.",
    )
    data = await list_supplier_payments(
        session,
        principal=principal,
        status=status,
        supplier_id=supplier_id,
        q=q,
        limit=EXPORT_MAX_ROWS,
        offset=0,
    )
    if data.total > EXPORT_MAX_ROWS:
        raise BadRequestError(
            f"Export exceeds the {EXPORT_MAX_ROWS}-row limit. Narrow filters."
        )
    headers = [
        "payment_number",
        "fy_code",
        "status",
        "effective_date",
        "method",
        "currency",
        "gross_amount",
        "allocated_amount",
        "available_advance",
        "reference",
        "cash_voucher_no",
    ]
    rows: list[list[object]] = [
        [
            r.payment_number or "",
            r.fy_code or "",
            r.status,
            r.effective_date.isoformat(),
            r.method,
            r.currency,
            r.gross_amount,
            r.allocated_amount,
            r.available_advance,
            r.raw_reference or r.canonical_transaction_id or "",
            r.cash_voucher_no or "",
        ]
        for r in data.items
    ]
    await record_audit_event(
        session,
        action="finance.supplier_payments.exported",
        tenant_id=principal.active_organization_id,
        actor_user_id=principal.user_id,
        resource_type="fin_payment",
        resource_id=principal.active_organization_id,
        actor_membership_id=principal.membership_id,
        metadata={"row_count": len(rows), "status": status, "q": q},
        request=request,
    )
    await session.commit()
    return render_csv_rows(headers, rows)


async def get_supplier_payment_detail(
    session: AsyncSession, *, principal: TenantPrincipalContext, payment_id: UUID
) -> SupplierPaymentDetailRead:
    tenant_id = principal.active_organization_id
    pay = await session.scalar(
        select(FinPayment).where(
            FinPayment.tenant_id == tenant_id,
            FinPayment.id == payment_id,
            FinPayment.direction == PaymentDirection.SUPPLIER_PAYMENT.value,
        )
    )
    if pay is None:
        raise NotFoundError("Supplier payment not found.")
    return await build_supplier_payment_detail(session, tenant_id=tenant_id, pay=pay)


async def create_supplier_payment_draft(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: SupplierPaymentCreateRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> SupplierPaymentDetailRead:
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="pay.sup.create",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        _require_perm(principal, "finance:supplier_payments:create")
        return SupplierPaymentDetailRead.model_validate(replay.body)
    durable = await _check_durable_command_replay(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        operation="supplier_payment.create",
        raw_key=raw_key,
        digest=canonical_digest(payload.model_dump(mode="json")),
        idem_id=idem_id,
        required_perm="finance:supplier_payments:create",
        principal=principal,
        response_status=201,
    )
    if durable is not None:
        return durable

    settings_row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    currency = require_supplier_payments_enabled(settings_row)
    _check_future_date(payload.effective_date, today=org_today(settings_row))

    pay_acct = await _lock_payment_account_for_share(
        session, tenant_id=tenant_id, account_id=payload.payment_account_id
    )
    if pay_acct.currency != currency:
        raise AppError(
            "Payment account currency must match functional currency.",
            code="currency_mismatch_functional_gl",
            status_code=422,
        )
    canon_tx = canonicalize_transaction_id(payload.canonical_transaction_id)
    _validate_method_and_evidence(
        pay_acct=pay_acct,
        method=payload.method,
        effective_date=payload.effective_date,
        canonical_tx_id=canon_tx,
        cash_voucher_no=payload.cash_voucher_no,
    )
    sup = await _lock_supplier_for_share(
        session, tenant_id=tenant_id, supplier_id=payload.supplier_id
    )
    adv_acct = await resolve_supplier_advance_account(
        session, tenant_id=tenant_id, settings_row=settings_row
    )
    gross = round2(Decimal(payload.gross_amount))
    alloc_specs = _serialize_alloc_inputs(payload.initial_allocations)
    alloc_sum = round2(sum((Decimal(s["amount"]) for s in alloc_specs), ZERO))
    if alloc_sum > gross:
        raise AppError(
            "Total initial allocations exceed gross supplier payment amount.",
            code="allocation_exceeds_payment",
            status_code=422,
        )

    pay = FinPayment(
        tenant_id=tenant_id,
        direction=PaymentDirection.SUPPLIER_PAYMENT.value,
        crm_account_id=None,
        supplier_id=sup.id,
        payment_account_id=pay_acct.id,
        advance_account_id=adv_acct.id,
        currency=currency,
        gross_amount=gross,
        effective_date=payload.effective_date,
        method=payload.method,
        raw_reference=payload.raw_reference.strip() if payload.raw_reference else None,
        normalized_reference=normalize_reference(payload.raw_reference),
        canonical_transaction_id=canon_tx,
        cash_voucher_no=payload.cash_voucher_no.strip() if payload.cash_voucher_no else None,
        evidence_ref=payload.evidence_ref.strip() if payload.evidence_ref else None,
        memo=payload.memo.strip() if payload.memo else None,
        status=PaymentStatus.DRAFT.value,
        pending_initial_allocations=alloc_specs,
        maker_membership_id=principal.membership_id,
        last_editor_membership_id=principal.membership_id,
        version=1,
    )
    session.add(pay)
    await session.flush()

    detail = await build_supplier_payment_detail(session, tenant_id=tenant_id, pay=pay)
    body = detail.model_dump(mode="json")
    _record_command(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        operation="supplier_payment.create",
        raw_key=raw_key,
        digest=canonical_digest(payload.model_dump(mode="json")),
        payment_id=pay.id,
        batch_id=_uuid.uuid4(),
        response_body=body,
    )
    await record_audit_event(
        session,
        action="finance.supplier_payment.created",
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        resource_type="fin_payment",
        resource_id=pay.id,
        metadata={"supplier_id": str(sup.id), "gross_amount": fmt2(gross)},
        request=request,
    )
    await complete_idempotency(
        session, idempotency_id=idem_id, response_status=201, response_body=body
    )
    await session.commit()
    return detail


async def update_supplier_payment_draft(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payment_id: UUID,
    payload: SupplierPaymentUpdateRequest,
    request: Request | None = None,
) -> SupplierPaymentDetailRead:
    tenant_id = principal.active_organization_id
    settings_row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    currency = require_supplier_payments_enabled(settings_row)

    pay = await _lock_supplier_payment_for_update(
        session, tenant_id=tenant_id, payment_id=payment_id
    )
    if pay.status != PaymentStatus.DRAFT.value:
        raise AppError(
            "Only draft supplier payments can be edited.",
            code="payment_immutable",
            status_code=409,
        )
    if pay.version != payload.expected_version:
        raise ConflictError("Supplier payment was modified concurrently. Reload and retry.")

    eff_date = payload.effective_date if payload.effective_date is not None else pay.effective_date
    _check_future_date(eff_date, today=org_today(settings_row))
    pay_acct_id = (
        payload.payment_account_id
        if payload.payment_account_id is not None
        else pay.payment_account_id
    )
    pay_acct = await _lock_payment_account_for_share(
        session, tenant_id=tenant_id, account_id=pay_acct_id
    )
    if pay_acct.currency != currency:
        raise AppError(
            "Payment account currency must match functional currency.",
            code="currency_mismatch_functional_gl",
            status_code=422,
        )
    method = payload.method if payload.method is not None else pay.method
    canon_tx = (
        canonicalize_transaction_id(payload.canonical_transaction_id)
        if payload.canonical_transaction_id is not None
        else pay.canonical_transaction_id
    )
    voucher = (
        (payload.cash_voucher_no.strip() or None)
        if payload.cash_voucher_no is not None
        else pay.cash_voucher_no
    )
    _validate_method_and_evidence(
        pay_acct=pay_acct,
        method=method,
        effective_date=eff_date,
        canonical_tx_id=canon_tx,
        cash_voucher_no=voucher,
    )
    gross = (
        round2(Decimal(payload.gross_amount))
        if payload.gross_amount is not None
        else pay.gross_amount
    )
    alloc_specs = (
        _serialize_alloc_inputs(payload.initial_allocations)
        if payload.initial_allocations is not None
        else list(pay.pending_initial_allocations or [])
    )
    alloc_sum = round2(sum((Decimal(s["amount"]) for s in alloc_specs), ZERO))
    if alloc_sum > gross:
        raise AppError(
            "Total initial allocations exceed gross supplier payment amount.",
            code="allocation_exceeds_payment",
            status_code=422,
        )

    pay.payment_account_id = pay_acct.id
    pay.effective_date = eff_date
    pay.method = method
    pay.gross_amount = gross
    if payload.raw_reference is not None:
        pay.raw_reference = payload.raw_reference.strip() or None
        pay.normalized_reference = normalize_reference(payload.raw_reference)
    pay.canonical_transaction_id = canon_tx
    pay.cash_voucher_no = voucher
    if payload.evidence_ref is not None:
        pay.evidence_ref = payload.evidence_ref.strip() or None
    if payload.memo is not None:
        pay.memo = payload.memo.strip() or None
    pay.pending_initial_allocations = alloc_specs
    pay.last_editor_membership_id = principal.membership_id
    pay.version += 1
    await session.flush()

    detail = await build_supplier_payment_detail(session, tenant_id=tenant_id, pay=pay)
    await record_audit_event(
        session,
        action="finance.supplier_payment.updated",
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        resource_type="fin_payment",
        resource_id=pay.id,
        metadata={"version": pay.version, "gross_amount": fmt2(gross)},
        request=request,
    )
    await session.commit()
    return detail


async def submit_supplier_payment(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payment_id: UUID,
    payload: SupplierPaymentVersionActionRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> SupplierPaymentDetailRead:
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"pay.sup.submit:{payment_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        _require_perm(principal, "finance:supplier_payments:submit")
        return SupplierPaymentDetailRead.model_validate(replay.body)

    settings_row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    require_supplier_payments_enabled(settings_row)
    pay = await _lock_supplier_payment_for_update(
        session, tenant_id=tenant_id, payment_id=payment_id
    )
    if pay.status != PaymentStatus.DRAFT.value:
        raise AppError(
            "Only draft supplier payments can be submitted.",
            code="invalid_status",
            status_code=409,
        )
    if pay.version != payload.expected_version:
        raise ConflictError("Supplier payment was modified concurrently. Reload and retry.")

    pay.status = PaymentStatus.SUBMITTED.value
    pay.submitted_by_membership_id = principal.membership_id
    pay.submitted_at = datetime.now(UTC)
    pay.rejection_reason = None
    pay.version += 1
    await session.flush()

    detail = await build_supplier_payment_detail(session, tenant_id=tenant_id, pay=pay)
    body = detail.model_dump(mode="json")
    await record_audit_event(
        session,
        action="finance.supplier_payment.submitted",
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        resource_type="fin_payment",
        resource_id=pay.id,
        metadata={"version": pay.version},
        request=request,
    )
    await complete_idempotency(
        session, idempotency_id=idem_id, response_status=200, response_body=body
    )
    await session.commit()
    return detail


async def reject_supplier_payment(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payment_id: UUID,
    payload: SupplierPaymentRejectRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> SupplierPaymentDetailRead:
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"pay.sup.reject:{payment_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        _require_perm(principal, "finance:supplier_payments:post")
        return SupplierPaymentDetailRead.model_validate(replay.body)

    settings_row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    require_supplier_payments_enabled(settings_row)
    pay = await _lock_supplier_payment_for_update(
        session, tenant_id=tenant_id, payment_id=payment_id
    )
    if pay.status != PaymentStatus.SUBMITTED.value:
        raise AppError(
            "Only submitted supplier payments can be rejected.",
            code="invalid_status",
            status_code=409,
        )
    if pay.version != payload.expected_version:
        raise ConflictError("Supplier payment was modified concurrently. Reload and retry.")

    pay.status = PaymentStatus.DRAFT.value
    pay.rejection_reason = payload.reason.strip()
    pay.version += 1
    await session.flush()

    detail = await build_supplier_payment_detail(session, tenant_id=tenant_id, pay=pay)
    body = detail.model_dump(mode="json")
    await record_audit_event(
        session,
        action="finance.supplier_payment.rejected",
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        resource_type="fin_payment",
        resource_id=pay.id,
        metadata={"reason": pay.rejection_reason},
        request=request,
    )
    await complete_idempotency(
        session, idempotency_id=idem_id, response_status=200, response_body=body
    )
    await session.commit()
    return detail


async def cancel_supplier_payment(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payment_id: UUID,
    payload: SupplierPaymentVersionActionRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> SupplierPaymentDetailRead:
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"pay.sup.cancel:{payment_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        _require_perm(principal, "finance:supplier_payments:update")
        return SupplierPaymentDetailRead.model_validate(replay.body)

    settings_row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    require_supplier_payments_enabled(settings_row)
    pay = await _lock_supplier_payment_for_update(
        session, tenant_id=tenant_id, payment_id=payment_id
    )
    if pay.status not in (PaymentStatus.DRAFT.value, PaymentStatus.SUBMITTED.value):
        raise AppError(
            "Only unposted draft/submitted supplier payments can be cancelled.",
            code="invalid_status",
            status_code=409,
        )
    if pay.version != payload.expected_version:
        raise ConflictError("Supplier payment was modified concurrently. Reload and retry.")

    pay.status = PaymentStatus.CANCELLED.value
    pay.version += 1
    await session.flush()

    detail = await build_supplier_payment_detail(session, tenant_id=tenant_id, pay=pay)
    body = detail.model_dump(mode="json")
    await record_audit_event(
        session,
        action="finance.supplier_payment.cancelled",
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        resource_type="fin_payment",
        resource_id=pay.id,
        metadata={"version": pay.version},
        request=request,
    )
    await complete_idempotency(
        session, idempotency_id=idem_id, response_status=200, response_body=body
    )
    await session.commit()
    return detail


async def post_supplier_payment(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payment_id: UUID,
    payload: SupplierPaymentPostRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> SupplierPaymentDetailRead:
    """Atomically post gross supplier payment (P) + zero or more initial allocations (A)."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"pay.sup.post:{payment_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        _require_perm(principal, "finance:supplier_payments:post")
        return SupplierPaymentDetailRead.model_validate(replay.body)
    durable = await _check_durable_command_replay(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        operation="supplier_payment.post",
        raw_key=raw_key,
        digest=canonical_digest(payload.model_dump(mode="json")),
        idem_id=idem_id,
        required_perm="finance:supplier_payments:post",
        principal=principal,
    )
    if durable is not None:
        return durable

    settings_row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    currency = require_supplier_payments_enabled(settings_row)
    today = org_today(settings_row)

    pay = await _lock_supplier_payment_for_update(
        session, tenant_id=tenant_id, payment_id=payment_id
    )
    if pay.status != PaymentStatus.SUBMITTED.value:
        raise AppError(
            "Only submitted supplier payments can be posted.",
            code="invalid_status",
            status_code=409,
        )
    if pay.version != payload.expected_version:
        raise ConflictError("Supplier payment was modified concurrently. Reload and retry.")
    if pay.supplier_id is None:
        raise ConflictError("Supplier payment is missing supplier_id.")

    # Maker-checker segregation of duties
    if not settings_row.supplier_payments_allow_self_post:
        if principal.membership_id in (
            pay.maker_membership_id,
            pay.last_editor_membership_id,
            pay.submitted_by_membership_id,
        ):
            raise AppError(
                "Segregation of duties violation: supplier payment creator, editor, or submitter "
                "cannot post this payment.",
                code="forbidden",
                status_code=403,
            )

    _check_future_date(pay.effective_date, today=today)
    pay_acct = await _lock_payment_account_for_share(
        session, tenant_id=tenant_id, account_id=pay.payment_account_id
    )
    if pay_acct.currency != currency:
        raise AppError(
            "Payment account currency must match functional currency.",
            code="currency_mismatch_functional_gl",
            status_code=422,
        )
    _validate_method_and_evidence(
        pay_acct=pay_acct,
        method=pay.method,
        effective_date=pay.effective_date,
        canonical_tx_id=pay.canonical_transaction_id,
        cash_voucher_no=pay.cash_voucher_no,
    )
    if pay.method == PaymentMethod.CASH.value and pay.cash_voucher_no:
        dup_voucher = await session.scalar(
            select(FinPayment.id).where(
                FinPayment.tenant_id == tenant_id,
                FinPayment.payment_account_id == pay_acct.id,
                FinPayment.cash_voucher_no == pay.cash_voucher_no,
                FinPayment.status.in_(
                    [PaymentStatus.POSTED.value, PaymentStatus.REVERSED.value]
                ),
            )
        )
        if dup_voucher is not None:
            raise AppError(
                "Cash voucher number has already been used for this cash account.",
                code="duplicate_cash_voucher",
                status_code=409,
            )

    await _lock_supplier_for_share(session, tenant_id=tenant_id, supplier_id=pay.supplier_id)
    alloc_specs = list(pay.pending_initial_allocations or [])
    alloc_total = round2(sum((Decimal(s["amount"]) for s in alloc_specs), ZERO))
    if alloc_total > pay.gross_amount:
        raise AppError(
            "Total initial allocations exceed gross supplier payment amount.",
            code="allocation_exceeds_payment",
            status_code=422,
        )
    remainder = round2(pay.gross_amount - alloc_total)
    if remainder > ZERO and not payload.confirm_unallocated_advance:
        raise AppError(
            f"Unallocated supplier advance of {fmt2(remainder)} requires explicit confirmation "
            "(confirm_unallocated_advance=true).",
            code="advance_confirmation_required",
            status_code=422,
        )

    # Lock all AP bill targets in sorted order before fiscal/GL locks (Section 9.2)
    bills_by_id = await _lock_bills_sorted(
        session,
        tenant_id=tenant_id,
        bill_ids=[UUID(s["bill_id"]) for s in alloc_specs],
    )
    fy, period = await _lock_fy_period(
        session, tenant_id=tenant_id, doc_date=pay.effective_date
    )
    override_reason = check_period_postable(
        period,
        has_post_closed_permission="finance:periods:post_closed" in principal.permissions,
        override_reason=payload.closed_period_override_reason,
    )
    ap_acct = await resolve_ap_control_account(
        session, tenant_id=tenant_id, settings_row=settings_row
    )
    adv_acct = await resolve_supplier_advance_account(
        session, tenant_id=tenant_id, settings_row=settings_row
    )

    for spec in alloc_specs:
        bid = UUID(spec["bill_id"])
        amt = round2(Decimal(spec["amount"]))
        bill = bills_by_id[bid]
        if bill.supplier_id != pay.supplier_id:
            raise AppError(
                "Allocation bill belongs to a different supplier.",
                code="party_mismatch",
                status_code=422,
            )
        if bill.currency != currency:
            raise AppError(
                "Allocation bill currency does not match payment currency.",
                code="currency_mismatch_functional_gl",
                status_code=422,
            )
        if bill.status != ApBillStatus.POSTED.value:
            raise AppError(
                f"Supplier bill {bill.bill_number or bill.id} is not posted.",
                code="bill_not_posted",
                status_code=409,
            )
        if pay.effective_date < bill.posting_date:
            raise AppError(
                f"Payment date {pay.effective_date} precedes bill posting date "
                f"{bill.posting_date}.",
                code="date_before_document",
                status_code=422,
            )
        _, _, _, open_bal = await get_bill_effective_totals(
            session, tenant_id=tenant_id, bill_id=bill.id, as_of_date=pay.effective_date
        )
        if open_bal <= ZERO or amt > open_bal:
            raise AppError(
                f"Allocation {fmt2(amt)} exceeds remaining open balance {fmt2(open_bal)} "
                f"on bill {bill.bill_number or bill.id}.",
                code="allocation_exceeds_open_balance",
                status_code=409,
            )

    # Permanent cross-direction physical bank movement claim (shared with 3D-3a!)
    bank_mvt_id: UUID | None = None
    if pay.method in BANK_METHODS:
        if pay.canonical_transaction_id is None:
            raise ConflictError("Bank supplier payment is missing canonical_transaction_id.")
        mvt = FinBankMovement(
            tenant_id=tenant_id,
            physical_bank_account_id=pay_acct.id,
            canonical_transaction_id=pay.canonical_transaction_id,
            raw_transaction_id=pay.canonical_transaction_id,
            created_by_membership_id=principal.membership_id,
        )
        session.add(mvt)
        try:
            await session.flush()
        except IntegrityError as exc:
            raise AppError(
                "This physical bank movement transaction ID has already been claimed.",
                code="duplicate_bank_movement",
                status_code=409,
            ) from exc
        bank_mvt_id = mvt.id

    fy_code = fy_code_for_date(pay.effective_date, settings_row.fiscal_year_start_month)
    pay_number = await allocate_payment_number(
        session,
        tenant_id=tenant_id,
        direction=PaymentDirection.SUPPLIER_PAYMENT.value,
        fy_code=fy_code,
    )

    batch_id = _uuid.uuid4()
    seq = 1
    ordinal = 1

    # Gross event P: Dr 1410 Supplier Advances / Cr Cash or Bank
    post_evt_id = _uuid.uuid4()
    je_p = await post_system_journal_entry(
        session,
        tenant_id=tenant_id,
        posting_date=pay.effective_date,
        source_module=JournalSourceModule.PAYMENTS,
        source_type="supplier_payment_post",
        source_id=post_evt_id,
        source_event="post",
        description=f"Supplier payment {pay_number}",
        lines=[
            JournalLineInput(
                account_id=adv_acct.id,
                debit_amount=pay.gross_amount,
                credit_amount=ZERO,
                memo=f"Supplier advance {pay_number}",
                partner_type=PartnerType.SUPPLIER,
                partner_id=pay.supplier_id,
            ),
            JournalLineInput(
                account_id=pay_acct.gl_account_id,
                debit_amount=ZERO,
                credit_amount=pay.gross_amount,
                memo=f"Supplier payment {pay_number} ({pay.method})",
                partner_type=PartnerType.SUPPLIER,
                partner_id=pay.supplier_id,
            ),
        ],
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        allow_soft_closed=override_reason is not None,
        closed_period_override_reason=override_reason,
    )

    pay.status = PaymentStatus.POSTED.value
    pay.payment_number = pay_number
    pay.fy_code = fy_code
    pay.fiscal_year_id = fy.id
    pay.fiscal_period_id = period.id
    pay.bank_movement_id = bank_mvt_id
    pay.posted_by_membership_id = principal.membership_id
    pay.posted_at = datetime.now(UTC)
    pay.version += 1
    pay.pending_initial_allocations = []
    await session.flush()

    evt_p = FinPaymentEvent(
        id=post_evt_id,
        tenant_id=tenant_id,
        payment_id=pay.id,
        event_kind=PaymentEventKind.POST.value,
        batch_id=batch_id,
        batch_ordinal=ordinal,
        payment_sequence=seq,
        effective_date=pay.effective_date,
        advance_delta=pay.gross_amount,
        journal_entry_id=je_p.id,
        original_event_id=None,
        fiscal_year_id=fy.id,
        fiscal_period_id=period.id,
        account_snapshot={
            "payment_gl_account_id": str(pay_acct.gl_account_id),
            "advance_gl_account_id": str(adv_acct.id),
        },
        reason=pay.memo,
        actor_membership_id=principal.membership_id,
    )
    session.add(evt_p)
    await session.flush()
    seq += 1

    # Initial allocations A: Dr 2100 Accounts Payable / Cr 1410 Supplier Advances
    for spec in alloc_specs:
        bid = UUID(spec["bill_id"])
        amt = round2(Decimal(spec["amount"]))
        bill = bills_by_id[bid]
        exp_sv = (
            int(spec["expected_settlement_version"])
            if "expected_settlement_version" in spec
            else None
        )
        await bump_bill_settlement_version(
            session, tenant_id=tenant_id, bill_id=bill.id, expected_version=exp_sv
        )
        ordinal += 1
        evt_id = _uuid.uuid4()
        je_a = await post_system_journal_entry(
            session,
            tenant_id=tenant_id,
            posting_date=pay.effective_date,
            source_module=JournalSourceModule.PAYMENTS,
            source_type="supplier_payment_apply",
            source_id=evt_id,
            source_event="apply",
            description=f"Apply {pay_number} to {bill.bill_number or bill.id}",
            lines=[
                JournalLineInput(
                    account_id=ap_acct.id,
                    debit_amount=amt,
                    credit_amount=ZERO,
                    memo=f"AP settled {bill.bill_number or bill.id}",
                    partner_type=PartnerType.SUPPLIER,
                    partner_id=pay.supplier_id,
                ),
                JournalLineInput(
                    account_id=adv_acct.id,
                    debit_amount=ZERO,
                    credit_amount=amt,
                    memo=f"Supplier advance applied {pay_number}",
                    partner_type=PartnerType.SUPPLIER,
                    partner_id=pay.supplier_id,
                ),
            ],
            actor_user_id=principal.user_id,
            actor_membership_id=principal.membership_id,
            allow_soft_closed=override_reason is not None,
            closed_period_override_reason=override_reason,
        )
        evt_a = FinPaymentEvent(
            id=evt_id,
            tenant_id=tenant_id,
            payment_id=pay.id,
            event_kind=PaymentEventKind.APPLY.value,
            batch_id=batch_id,
            batch_ordinal=ordinal,
            payment_sequence=seq,
            effective_date=pay.effective_date,
            advance_delta=-amt,
            journal_entry_id=je_a.id,
            original_event_id=None,
            fiscal_year_id=fy.id,
            fiscal_period_id=period.id,
            account_snapshot={
                "advance_gl_account_id": str(adv_acct.id),
                "ap_control_gl_account_id": str(ap_acct.id),
            },
            reason=pay.memo,
            actor_membership_id=principal.membership_id,
        )
        session.add(evt_a)
        await session.flush()
        session.add(
            FinPaymentAllocation(
                tenant_id=tenant_id,
                event_id=evt_a.id,
                payment_id=pay.id,
                allocation_kind=AllocationKind.APPLY.value,
                invoice_id=None,
                bill_id=bill.id,
                amount=amt,
                original_allocation_id=None,
            )
        )
        await session.flush()
        seq += 1

    detail = await build_supplier_payment_detail(session, tenant_id=tenant_id, pay=pay)
    body = detail.model_dump(mode="json")
    _record_command(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        operation="supplier_payment.post",
        raw_key=raw_key,
        digest=canonical_digest(payload.model_dump(mode="json")),
        payment_id=pay.id,
        batch_id=batch_id,
        response_body=body,
    )
    post_meta: dict[str, object] = {
        "payment_number": pay_number,
        "gross_amount": fmt2(pay.gross_amount),
        "allocated_total": fmt2(alloc_total),
        "available_advance": fmt2(remainder),
    }
    if override_reason:
        post_meta["closed_period_override_reason"] = override_reason
    await record_audit_event(
        session,
        action="finance.supplier_payment.posted",
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        resource_type="fin_payment",
        resource_id=pay.id,
        metadata=post_meta,
        request=request,
    )
    await complete_idempotency(
        session, idempotency_id=idem_id, response_status=200, response_body=body
    )
    await session.commit()
    return detail


async def allocate_supplier_payment(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payment_id: UUID,
    payload: SupplierPaymentAllocateRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> SupplierPaymentDetailRead:
    """Apply available supplier advance (1410) to one or more posted AP bills."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"pay.sup.allocate:{payment_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        _require_perm(principal, "finance:supplier_payments:allocate")
        return SupplierPaymentDetailRead.model_validate(replay.body)
    durable = await _check_durable_command_replay(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        operation="supplier_payment.allocate",
        raw_key=raw_key,
        digest=canonical_digest(payload.model_dump(mode="json")),
        idem_id=idem_id,
        required_perm="finance:supplier_payments:allocate",
        principal=principal,
    )
    if durable is not None:
        return durable

    settings_row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    currency = require_supplier_payments_enabled(settings_row)
    _check_future_date(payload.effective_date, today=org_today(settings_row))

    pay = await _lock_supplier_payment_for_update(
        session, tenant_id=tenant_id, payment_id=payment_id
    )
    if pay.status != PaymentStatus.POSTED.value:
        raise AppError(
            "Only posted supplier payments can be allocated.",
            code="invalid_status",
            status_code=409,
        )
    if pay.version != payload.expected_version:
        raise ConflictError("Supplier payment was modified concurrently. Reload and retry.")
    if payload.effective_date < pay.effective_date:
        raise AppError(
            "Allocation date cannot precede payment effective date.",
            code="date_before_dependency",
            status_code=422,
        )
    alloc_specs = _serialize_alloc_inputs(payload.allocations)
    batch_total = round2(sum((Decimal(s["amount"]) for s in alloc_specs), ZERO))
    bal_map = await get_payment_balances_map(session, tenant_id=tenant_id, payment_ids=[pay.id])
    _, avail = bal_map.get(pay.id, (ZERO, ZERO))
    if batch_total > avail:
        raise AppError(
            f"Allocation total {fmt2(batch_total)} exceeds available supplier advance "
            f"{fmt2(avail)}.",
            code="allocation_exceeds_available_advance",
            status_code=409,
        )

    bills_by_id = await _lock_bills_sorted(
        session,
        tenant_id=tenant_id,
        bill_ids=[UUID(s["bill_id"]) for s in alloc_specs],
    )
    fy, period = await _lock_fy_period(
        session, tenant_id=tenant_id, doc_date=payload.effective_date
    )
    override_reason = check_period_postable(
        period,
        has_post_closed_permission="finance:periods:post_closed" in principal.permissions,
        override_reason=payload.closed_period_override_reason,
    )
    ap_acct = await resolve_ap_control_account(
        session, tenant_id=tenant_id, settings_row=settings_row
    )
    adv_acct = await resolve_supplier_advance_account(
        session, tenant_id=tenant_id, settings_row=settings_row
    )

    batch_id = _uuid.uuid4()
    seq = await _next_payment_sequence(session, tenant_id=tenant_id, payment_id=pay.id)
    ordinal = 0

    for spec in alloc_specs:
        bid = UUID(spec["bill_id"])
        amt = round2(Decimal(spec["amount"]))
        bill = bills_by_id[bid]
        if bill.supplier_id != pay.supplier_id:
            raise AppError(
                "Allocation bill belongs to a different supplier.",
                code="party_mismatch",
                status_code=422,
            )
        if bill.currency != currency:
            raise AppError(
                "Allocation bill currency does not match payment currency.",
                code="currency_mismatch_functional_gl",
                status_code=422,
            )
        if bill.status != ApBillStatus.POSTED.value:
            raise AppError(
                f"Supplier bill {bill.bill_number or bill.id} is not posted.",
                code="bill_not_posted",
                status_code=409,
            )
        if payload.effective_date < bill.posting_date:
            raise AppError(
                f"Allocation date {payload.effective_date} precedes bill posting date "
                f"{bill.posting_date}.",
                code="date_before_document",
                status_code=422,
            )
        _, _, _, open_bal = await get_bill_effective_totals(
            session, tenant_id=tenant_id, bill_id=bill.id, as_of_date=payload.effective_date
        )
        if open_bal <= ZERO or amt > open_bal:
            raise AppError(
                f"Allocation {fmt2(amt)} exceeds remaining open balance {fmt2(open_bal)}.",
                code="allocation_exceeds_open_balance",
                status_code=409,
            )
        exp_sv = (
            int(spec["expected_settlement_version"])
            if "expected_settlement_version" in spec
            else None
        )
        await bump_bill_settlement_version(
            session, tenant_id=tenant_id, bill_id=bill.id, expected_version=exp_sv
        )
        ordinal += 1
        evt_id = _uuid.uuid4()
        je_a = await post_system_journal_entry(
            session,
            tenant_id=tenant_id,
            posting_date=payload.effective_date,
            source_module=JournalSourceModule.PAYMENTS,
            source_type="supplier_payment_apply",
            source_id=evt_id,
            source_event="apply",
            description=f"Apply {pay.payment_number} to {bill.bill_number or bill.id}",
            lines=[
                JournalLineInput(
                    account_id=ap_acct.id,
                    debit_amount=amt,
                    credit_amount=ZERO,
                    memo=f"AP settled {bill.bill_number or bill.id}",
                    partner_type=PartnerType.SUPPLIER,
                    partner_id=pay.supplier_id,
                ),
                JournalLineInput(
                    account_id=adv_acct.id,
                    debit_amount=ZERO,
                    credit_amount=amt,
                    memo=f"Supplier advance applied {pay.payment_number}",
                    partner_type=PartnerType.SUPPLIER,
                    partner_id=pay.supplier_id,
                ),
            ],
            actor_user_id=principal.user_id,
            actor_membership_id=principal.membership_id,
            allow_soft_closed=override_reason is not None,
            closed_period_override_reason=override_reason,
        )
        evt_a = FinPaymentEvent(
            id=evt_id,
            tenant_id=tenant_id,
            payment_id=pay.id,
            event_kind=PaymentEventKind.APPLY.value,
            batch_id=batch_id,
            batch_ordinal=ordinal,
            payment_sequence=seq,
            effective_date=payload.effective_date,
            advance_delta=-amt,
            journal_entry_id=je_a.id,
            original_event_id=None,
            fiscal_year_id=fy.id,
            fiscal_period_id=period.id,
            account_snapshot={
                "advance_gl_account_id": str(adv_acct.id),
                "ap_control_gl_account_id": str(ap_acct.id),
            },
            reason=payload.reason,
            actor_membership_id=principal.membership_id,
        )
        session.add(evt_a)
        await session.flush()
        session.add(
            FinPaymentAllocation(
                tenant_id=tenant_id,
                event_id=evt_a.id,
                payment_id=pay.id,
                allocation_kind=AllocationKind.APPLY.value,
                invoice_id=None,
                bill_id=bill.id,
                amount=amt,
                original_allocation_id=None,
            )
        )
        await session.flush()
        seq += 1

    pay.version += 1
    await session.flush()

    detail = await build_supplier_payment_detail(session, tenant_id=tenant_id, pay=pay)
    body = detail.model_dump(mode="json")
    _record_command(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        operation="supplier_payment.allocate",
        raw_key=raw_key,
        digest=canonical_digest(payload.model_dump(mode="json")),
        payment_id=pay.id,
        batch_id=batch_id,
        response_body=body,
    )
    alloc_meta: dict[str, object] = {"batch_total": fmt2(batch_total), "count": len(alloc_specs)}
    if override_reason:
        alloc_meta["closed_period_override_reason"] = override_reason
    await record_audit_event(
        session,
        action="finance.supplier_payment.allocated",
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        resource_type="fin_payment",
        resource_id=pay.id,
        metadata=alloc_meta,
        request=request,
    )
    await complete_idempotency(
        session, idempotency_id=idem_id, response_status=200, response_body=body
    )
    await session.commit()
    return detail


async def _post_exact_inverse_je(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    original_je_id: UUID,
    posting_date: date,
    source_type: str,
    source_id: UUID,
    description: str,
    actor_user_id: UUID,
    actor_membership_id: UUID,
    override_reason: str | None,
) -> JournalEntryDetailRead:
    orig_lines = list(
        (
            await session.execute(
                select(FinJournalLine)
                .where(
                    FinJournalLine.tenant_id == tenant_id,
                    FinJournalLine.journal_entry_id == original_je_id,
                )
                .order_by(FinJournalLine.line_number.asc())
            )
        )
        .scalars()
        .all()
    )
    if not orig_lines:
        raise ConflictError("Original journal entry lacks lines for reciprocal reversal.")
    inv_lines = [
        JournalLineInput(
            account_id=ln.account_id,
            debit_amount=ln.credit_amount,
            credit_amount=ln.debit_amount,
            memo=f"Reversal: {ln.memo}" if ln.memo else "Reciprocal reversal",
            partner_type=PartnerType(ln.partner_type) if ln.partner_type else None,
            partner_id=ln.partner_id,
        )
        for ln in orig_lines
    ]
    return await post_system_journal_entry(
        session,
        tenant_id=tenant_id,
        posting_date=posting_date,
        source_module=JournalSourceModule.PAYMENTS,
        source_type=source_type,
        source_id=source_id,
        source_event="reverse",
        description=description,
        lines=inv_lines,
        actor_user_id=actor_user_id,
        actor_membership_id=actor_membership_id,
        allow_soft_closed=override_reason is not None,
        closed_period_override_reason=override_reason,
    )


async def unapply_supplier_payment_allocation(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payment_id: UUID,
    allocation_id: UUID,
    payload: SupplierPaymentUnapplyRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> SupplierPaymentDetailRead:
    """Strictly full exact undo of one active supplier payment allocation (U)."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"pay.sup.unapply:{allocation_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        _require_perm(principal, "finance:supplier_payments:unapply")
        return SupplierPaymentDetailRead.model_validate(replay.body)
    durable = await _check_durable_command_replay(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        operation="supplier_payment.unapply",
        raw_key=raw_key,
        digest=canonical_digest(payload.model_dump(mode="json")),
        idem_id=idem_id,
        required_perm="finance:supplier_payments:unapply",
        principal=principal,
    )
    if durable is not None:
        return durable

    settings_row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    require_supplier_payments_enabled(settings_row)
    _check_future_date(payload.effective_date, today=org_today(settings_row))

    pay = await _lock_supplier_payment_for_update(
        session, tenant_id=tenant_id, payment_id=payment_id
    )
    if pay.status != PaymentStatus.POSTED.value:
        raise AppError(
            "Only posted supplier payments can have allocations unapplied.",
            code="invalid_status",
            status_code=409,
        )
    if pay.version != payload.expected_version:
        raise ConflictError("Supplier payment was modified concurrently. Reload and retry.")

    orig_alloc = await session.scalar(
        select(FinPaymentAllocation).where(
            FinPaymentAllocation.tenant_id == tenant_id,
            FinPaymentAllocation.payment_id == pay.id,
            FinPaymentAllocation.id == allocation_id,
        )
    )
    if orig_alloc is None or orig_alloc.bill_id is None:
        raise NotFoundError("Supplier payment allocation not found.")
    if orig_alloc.allocation_kind != AllocationKind.APPLY.value:
        raise AppError(
            "Cannot unapply an unapply allocation.",
            code="invalid_allocation_kind",
            status_code=422,
        )
    already_undone = await session.scalar(
        select(FinPaymentAllocation.id).where(
            FinPaymentAllocation.tenant_id == tenant_id,
            FinPaymentAllocation.original_allocation_id == orig_alloc.id,
        )
    )
    if already_undone is not None:
        raise AppError(
            "This allocation has already been unapplied.",
            code="allocation_already_unapplied",
            status_code=409,
        )
    orig_evt = await session.scalar(
        select(FinPaymentEvent).where(
            FinPaymentEvent.tenant_id == tenant_id,
            FinPaymentEvent.id == orig_alloc.event_id,
        )
    )
    if orig_evt is None:
        raise ConflictError("Original allocation event missing.")
    if payload.effective_date < orig_evt.effective_date:
        raise AppError(
            f"Unapply date {payload.effective_date} cannot precede original apply date "
            f"{orig_evt.effective_date}.",
            code="date_before_dependency",
            status_code=422,
        )

    await _lock_bills_sorted(session, tenant_id=tenant_id, bill_ids=[orig_alloc.bill_id])
    fy, period = await _lock_fy_period(
        session, tenant_id=tenant_id, doc_date=payload.effective_date
    )
    override_reason = check_period_postable(
        period,
        has_post_closed_permission="finance:periods:post_closed" in principal.permissions,
        override_reason=payload.closed_period_override_reason,
    )
    await bump_bill_settlement_version(
        session,
        tenant_id=tenant_id,
        bill_id=orig_alloc.bill_id,
        expected_version=payload.expected_settlement_version,
    )

    batch_id = _uuid.uuid4()
    seq = await _next_payment_sequence(session, tenant_id=tenant_id, payment_id=pay.id)
    evt_id = _uuid.uuid4()
    je_u = await _post_exact_inverse_je(
        session,
        tenant_id=tenant_id,
        original_je_id=orig_evt.journal_entry_id,
        posting_date=payload.effective_date,
        source_type="supplier_payment_unapply",
        source_id=evt_id,
        description=f"Unapply {pay.payment_number}: {payload.reason}",
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        override_reason=override_reason,
    )
    evt_u = FinPaymentEvent(
        id=evt_id,
        tenant_id=tenant_id,
        payment_id=pay.id,
        event_kind=PaymentEventKind.UNAPPLY.value,
        batch_id=batch_id,
        batch_ordinal=1,
        payment_sequence=seq,
        effective_date=payload.effective_date,
        advance_delta=orig_alloc.amount,
        journal_entry_id=je_u.id,
        original_event_id=orig_evt.id,
        fiscal_year_id=fy.id,
        fiscal_period_id=period.id,
        account_snapshot=dict(orig_evt.account_snapshot),
        reason=payload.reason.strip(),
        actor_membership_id=principal.membership_id,
    )
    session.add(evt_u)
    await session.flush()
    session.add(
        FinPaymentAllocation(
            tenant_id=tenant_id,
            event_id=evt_u.id,
            payment_id=pay.id,
            allocation_kind=AllocationKind.UNAPPLY.value,
            invoice_id=None,
            bill_id=orig_alloc.bill_id,
            amount=orig_alloc.amount,
            original_allocation_id=orig_alloc.id,
        )
    )
    await session.flush()
    pay.version += 1
    await session.flush()

    detail = await build_supplier_payment_detail(session, tenant_id=tenant_id, pay=pay)
    body = detail.model_dump(mode="json")
    _record_command(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        operation="supplier_payment.unapply",
        raw_key=raw_key,
        digest=canonical_digest(payload.model_dump(mode="json")),
        payment_id=pay.id,
        batch_id=batch_id,
        response_body=body,
    )
    unapply_meta: dict[str, object] = {
        "allocation_id": str(allocation_id),
        "amount": fmt2(orig_alloc.amount),
    }
    if override_reason:
        unapply_meta["closed_period_override_reason"] = override_reason
    await record_audit_event(
        session,
        action="finance.supplier_payment.allocation_unapplied",
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        resource_type="fin_payment",
        resource_id=pay.id,
        metadata=unapply_meta,
        request=request,
    )
    await complete_idempotency(
        session, idempotency_id=idem_id, response_status=200, response_body=body
    )
    await session.commit()
    return detail


async def reverse_supplier_payment(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payment_id: UUID,
    payload: SupplierPaymentReverseRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> SupplierPaymentDetailRead:
    """Unwind active allocations newest-first (U) and reverse gross supplier payment once (R)."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"pay.sup.reverse:{payment_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        _require_perm(principal, "finance:supplier_payments:reverse")
        return SupplierPaymentDetailRead.model_validate(replay.body)
    durable = await _check_durable_command_replay(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        operation="supplier_payment.reverse",
        raw_key=raw_key,
        digest=canonical_digest(payload.model_dump(mode="json")),
        idem_id=idem_id,
        required_perm="finance:supplier_payments:reverse",
        principal=principal,
    )
    if durable is not None:
        return durable

    settings_row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    require_supplier_payments_enabled(settings_row)
    _check_future_date(payload.effective_date, today=org_today(settings_row))

    pay = await _lock_supplier_payment_for_update(
        session, tenant_id=tenant_id, payment_id=payment_id
    )
    if pay.status != PaymentStatus.POSTED.value:
        raise AppError(
            "Only posted supplier payments can be reversed.",
            code="invalid_status",
            status_code=409,
        )
    if pay.version != payload.expected_version:
        raise ConflictError("Supplier payment was modified concurrently. Reload and retry.")

    max_evt_date = await get_max_payment_event_date(session, tenant_id=tenant_id, payment_id=pay.id)
    if max_evt_date is not None and payload.effective_date < max_evt_date:
        raise AppError(
            f"Reversal date {payload.effective_date} cannot precede latest payment event date "
            f"{max_evt_date}.",
            code="date_before_dependency",
            status_code=422,
        )

    events = list(
        (
            await session.execute(
                select(FinPaymentEvent)
                .where(
                    FinPaymentEvent.tenant_id == tenant_id,
                    FinPaymentEvent.payment_id == pay.id,
                )
                .order_by(FinPaymentEvent.payment_sequence.desc())
            )
        )
        .scalars()
        .all()
    )
    evt_by_id = {e.id: e for e in events}
    post_evt = next((e for e in events if e.event_kind == PaymentEventKind.POST.value), None)
    if post_evt is None:
        raise ConflictError("Supplier payment lacks original post event.")

    allocs = list(
        (
            await session.execute(
                select(FinPaymentAllocation).where(
                    FinPaymentAllocation.tenant_id == tenant_id,
                    FinPaymentAllocation.payment_id == pay.id,
                )
            )
        )
        .scalars()
        .all()
    )
    undone_orig_ids = {
        a.original_allocation_id
        for a in allocs
        if a.allocation_kind == AllocationKind.UNAPPLY.value
        and a.original_allocation_id is not None
    }
    active_applies = [
        a
        for a in allocs
        if a.allocation_kind == AllocationKind.APPLY.value and a.id not in undone_orig_ids
    ]
    active_applies.sort(
        key=lambda a: evt_by_id[a.event_id].payment_sequence, reverse=True
    )

    bill_ids = [a.bill_id for a in active_applies if a.bill_id is not None]
    await _lock_bills_sorted(session, tenant_id=tenant_id, bill_ids=bill_ids)
    fy, period = await _lock_fy_period(
        session, tenant_id=tenant_id, doc_date=payload.effective_date
    )
    override_reason = check_period_postable(
        period,
        has_post_closed_permission="finance:periods:post_closed" in principal.permissions,
        override_reason=payload.closed_period_override_reason,
    )

    batch_id = _uuid.uuid4()
    seq = await _next_payment_sequence(session, tenant_id=tenant_id, payment_id=pay.id)
    ordinal = 0

    for orig_alloc in active_applies:
        if orig_alloc.bill_id is None:
            continue
        orig_evt = evt_by_id[orig_alloc.event_id]
        await bump_bill_settlement_version(
            session, tenant_id=tenant_id, bill_id=orig_alloc.bill_id
        )
        ordinal += 1
        evt_id = _uuid.uuid4()
        je_u = await _post_exact_inverse_je(
            session,
            tenant_id=tenant_id,
            original_je_id=orig_evt.journal_entry_id,
            posting_date=payload.effective_date,
            source_type="supplier_payment_unapply",
            source_id=evt_id,
            description=f"Auto-unapply on reversal {pay.payment_number}",
            actor_user_id=principal.user_id,
            actor_membership_id=principal.membership_id,
            override_reason=override_reason,
        )
        evt_u = FinPaymentEvent(
            id=evt_id,
            tenant_id=tenant_id,
            payment_id=pay.id,
            event_kind=PaymentEventKind.UNAPPLY.value,
            batch_id=batch_id,
            batch_ordinal=ordinal,
            payment_sequence=seq,
            effective_date=payload.effective_date,
            advance_delta=orig_alloc.amount,
            journal_entry_id=je_u.id,
            original_event_id=orig_evt.id,
            fiscal_year_id=fy.id,
            fiscal_period_id=period.id,
            account_snapshot=dict(orig_evt.account_snapshot),
            reason=payload.reason.strip(),
            actor_membership_id=principal.membership_id,
        )
        session.add(evt_u)
        await session.flush()
        session.add(
            FinPaymentAllocation(
                tenant_id=tenant_id,
                event_id=evt_u.id,
                payment_id=pay.id,
                allocation_kind=AllocationKind.UNAPPLY.value,
                invoice_id=None,
                bill_id=orig_alloc.bill_id,
                amount=orig_alloc.amount,
                original_allocation_id=orig_alloc.id,
            )
        )
        await session.flush()
        seq += 1

    # Terminal gross reversal R: Dr Cash/Bank / Cr 1410 Supplier Advances
    ordinal += 1
    rev_evt_id = _uuid.uuid4()
    je_r = await _post_exact_inverse_je(
        session,
        tenant_id=tenant_id,
        original_je_id=post_evt.journal_entry_id,
        posting_date=payload.effective_date,
        source_type="supplier_payment_reverse",
        source_id=rev_evt_id,
        description=f"Reverse supplier payment {pay.payment_number}: {payload.reason}",
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        override_reason=override_reason,
    )
    evt_r = FinPaymentEvent(
        id=rev_evt_id,
        tenant_id=tenant_id,
        payment_id=pay.id,
        event_kind=PaymentEventKind.REVERSE.value,
        batch_id=batch_id,
        batch_ordinal=ordinal,
        payment_sequence=seq,
        effective_date=payload.effective_date,
        advance_delta=-pay.gross_amount,
        journal_entry_id=je_r.id,
        original_event_id=None,
        fiscal_year_id=fy.id,
        fiscal_period_id=period.id,
        account_snapshot=dict(post_evt.account_snapshot),
        reason=payload.reason.strip(),
        actor_membership_id=principal.membership_id,
    )
    session.add(evt_r)
    await session.flush()

    pay.status = PaymentStatus.REVERSED.value
    pay.reversed_by_membership_id = principal.membership_id
    pay.reversed_at = datetime.now(UTC)
    pay.reversal_date = payload.effective_date
    pay.reversal_reason = payload.reason.strip()
    pay.version += 1
    await session.flush()

    detail = await build_supplier_payment_detail(session, tenant_id=tenant_id, pay=pay)
    body = detail.model_dump(mode="json")
    _record_command(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        operation="supplier_payment.reverse",
        raw_key=raw_key,
        digest=canonical_digest(payload.model_dump(mode="json")),
        payment_id=pay.id,
        batch_id=batch_id,
        response_body=body,
    )
    rev_meta: dict[str, object] = {
        "payment_number": pay.payment_number,
        "unwound_allocations": len(active_applies),
        "reason": pay.reversal_reason,
    }
    if override_reason:
        rev_meta["closed_period_override_reason"] = override_reason
    await record_audit_event(
        session,
        action="finance.supplier_payment.reversed",
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        resource_type="fin_payment",
        resource_id=pay.id,
        metadata=rev_meta,
        request=request,
    )
    await complete_idempotency(
        session, idempotency_id=idem_id, response_status=200, response_body=body
    )
    await session.commit()
    return detail
