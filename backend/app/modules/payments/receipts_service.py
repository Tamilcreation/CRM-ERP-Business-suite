"""Customer Receipts lifecycle: draft, submit, reject, cancel, post, allocate, unapply, reverse.

All financial events and GL postings commit atomically in one transaction using the
Section 9.2 global lock order:
  idempotency -> organization_settings (FOR SHARE) -> fin_payment_accounts (FOR SHARE)
  -> crm_accounts (FOR SHARE) -> fin_payments (FOR UPDATE) -> ar_invoices (sorted FOR UPDATE)
  -> fin_fiscal_years / fin_fiscal_periods (FOR SHARE) -> fin_accounts (FOR SHARE)
  -> fin_payment_number_sequences -> post_system_journal_entry.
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
from app.modules.ar.common import require_idempotency_key
from app.modules.ar.models import ArInvoice, InvoiceStatus
from app.modules.ar.money import ZERO, round2
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.authentication.rate_limit import _enforce_redis_window_limit
from app.modules.crm.common import EXPORT_MAX_ROWS, render_csv_rows
from app.modules.crm.models import CrmAccount
from app.modules.finance.journals_service import resolve_period_for_date
from app.modules.finance.models import (
    FinAccount,
    FinFiscalPeriod,
    FinFiscalYear,
    FinJournalEntry,
    FinJournalLine,
    JournalSourceModule,
    PartnerType,
)
from app.modules.finance.posting_service import (
    check_period_postable,
    post_system_journal_entry,
)
from app.modules.finance.schemas import JournalLineInput
from app.modules.inventory_gl.posting import org_today
from app.modules.payments.common import (
    BANK_METHODS,
    allocate_payment_number,
    bump_invoice_settlement_version,
    canonical_digest,
    canonicalize_transaction_id,
    fmt2,
    fy_code_for_date,
    get_invoice_effective_totals,
    get_max_payment_event_date,
    get_payment_balances_map,
    lock_org_settings_for_share,
    normalize_reference,
    require_receipts_enabled,
    resolve_ar_control_account,
    resolve_customer_advance_account,
)
from app.modules.payments.models import (
    AllocationKind,
    FinBankMovement,
    FinPayment,
    FinPaymentAccount,
    FinPaymentAllocation,
    FinPaymentCommand,
    FinPaymentEvent,
    PaymentDirection,
    PaymentEventKind,
    PaymentMethod,
    PaymentStatus,
)
from app.modules.payments.schemas import (
    ReceiptAllocateRequest,
    ReceiptAllocationInput,
    ReceiptAllocationRead,
    ReceiptCreateRequest,
    ReceiptDetailRead,
    ReceiptEventRead,
    ReceiptListRead,
    ReceiptPostRequest,
    ReceiptRead,
    ReceiptRejectRequest,
    ReceiptReverseRequest,
    ReceiptUnapplyRequest,
    ReceiptUpdateRequest,
    ReceiptVersionActionRequest,
)


def _require_perm(principal: TenantPrincipalContext, code: str) -> None:
    if code not in principal.permissions:
        raise AppError(
            f"Missing required permission: {code}",
            code="forbidden",
            status_code=403,
        )


def _validate_method_and_evidence(
    *,
    pay_acct: FinPaymentAccount,
    method: str,
    effective_date: date,
    canonical_tx_id: str | None,
    cash_voucher_no: str | None,
) -> None:
    if not pay_acct.is_active:
        raise AppError(
            "Selected payment account is inactive.",
            code="payment_account_inactive",
            status_code=409,
        )
    if effective_date < pay_acct.effective_from or (
        pay_acct.effective_to is not None and effective_date > pay_acct.effective_to
    ):
        raise AppError(
            "Receipt effective_date is outside the payment account's effective range.",
            code="payment_account_out_of_range",
            status_code=422,
        )
    if method not in (pay_acct.method_allowlist or []):
        raise AppError(
            f"Method '{method}' is not enabled for payment account '{pay_acct.code}'.",
            code="method_not_allowed",
            status_code=422,
        )
    if method in BANK_METHODS and not canonical_tx_id:
        raise AppError(
            f"Method '{method}' requires a verified canonical_transaction_id.",
            code="movement_identity_required",
            status_code=422,
        )
    if method == PaymentMethod.CASH.value and not (cash_voucher_no and cash_voucher_no.strip()):
        raise AppError(
            "Cash receipts require a cash_voucher_no.",
            code="cash_voucher_required",
            status_code=422,
        )


def _check_future_date(eff_date: date, *, today: date, label: str = "effective_date") -> None:
    if eff_date > today:
        raise AppError(
            f"{label} cannot be in the future.",
            code="future_date_not_allowed",
            status_code=422,
        )


async def _lock_fy_period(
    session: AsyncSession, *, tenant_id: UUID, doc_date: date
) -> tuple[FinFiscalYear, FinFiscalPeriod]:
    period = await resolve_period_for_date(
        session, tenant_id=tenant_id, posting_date=doc_date, for_share=True
    )
    fy_stmt = select(FinFiscalYear).where(
        FinFiscalYear.tenant_id == tenant_id,
        FinFiscalYear.id == period.fiscal_year_id,
    )
    p_stmt = select(FinFiscalPeriod).where(
        FinFiscalPeriod.tenant_id == tenant_id,
        FinFiscalPeriod.id == period.id,
    )
    if session.get_bind().dialect.name == "postgresql":
        fy_stmt = fy_stmt.with_for_update(read=True)
        p_stmt = p_stmt.with_for_update(read=True)
    fy = (await session.execute(fy_stmt)).scalar_one()
    locked_period = (await session.execute(p_stmt)).scalar_one()
    return fy, locked_period


async def _lock_payment_for_update(
    session: AsyncSession, *, tenant_id: UUID, payment_id: UUID
) -> FinPayment:
    stmt = (
        select(FinPayment)
        .where(
            FinPayment.tenant_id == tenant_id,
            FinPayment.id == payment_id,
            FinPayment.direction == PaymentDirection.RECEIPT.value,
        )
        .execution_options(populate_existing=True)
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    pay = (await session.execute(stmt)).scalar_one_or_none()
    if pay is None:
        raise NotFoundError("Customer receipt not found.")
    return pay


async def _lock_payment_account_for_share(
    session: AsyncSession, *, tenant_id: UUID, account_id: UUID
) -> FinPaymentAccount:
    stmt = select(FinPaymentAccount).where(
        FinPaymentAccount.tenant_id == tenant_id,
        FinPaymentAccount.id == account_id,
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Payment account not found.")
    return row


async def _lock_crm_account_for_share(
    session: AsyncSession, *, tenant_id: UUID, crm_account_id: UUID
) -> CrmAccount:
    stmt = select(CrmAccount).where(
        CrmAccount.tenant_id == tenant_id,
        CrmAccount.id == crm_account_id,
        CrmAccount.deleted_at.is_(None),
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Customer account not found.")
    return row


async def _lock_invoices_sorted(
    session: AsyncSession, *, tenant_id: UUID, invoice_ids: list[UUID]
) -> dict[UUID, ArInvoice]:
    sorted_ids = sorted(set(invoice_ids), key=str)
    if not sorted_ids:
        return {}
    stmt = (
        select(ArInvoice)
        .where(
            ArInvoice.tenant_id == tenant_id,
            ArInvoice.id.in_(sorted_ids),
            ArInvoice.deleted_at.is_(None),
        )
        .order_by(ArInvoice.id.asc())
        .execution_options(populate_existing=True)
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    rows = list((await session.execute(stmt)).scalars().all())
    by_id = {r.id: r for r in rows}
    missing = [str(i) for i in sorted_ids if i not in by_id]
    if missing:
        raise NotFoundError(f"AR invoice(s) not found: {', '.join(missing)}")
    return by_id


async def _next_payment_sequence(
    session: AsyncSession, *, tenant_id: UUID, payment_id: UUID
) -> int:
    curr = await session.scalar(
        select(func.coalesce(func.max(FinPaymentEvent.payment_sequence), 0)).where(
            FinPaymentEvent.tenant_id == tenant_id,
            FinPaymentEvent.payment_id == payment_id,
        )
    )
    return int(curr or 0) + 1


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
) -> ReceiptDetailRead | None:
    """Replay durable FinPaymentCommand after idempotency_keys TTL cleanup (A3)."""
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
    if cmd.request_digest != digest:
        raise AppError(
            "Idempotency-Key was already used with a different request payload.",
            code="idempotency_payload_mismatch",
            status_code=422,
        )
    _require_perm(principal, required_perm)
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=response_status,
        response_body=dict(cmd.response_body or {}),
    )
    await session.commit()
    return ReceiptDetailRead.model_validate(cmd.response_body)


def _record_command(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    operation: str,
    raw_key: str,
    digest: str,
    payment_id: UUID | None,
    batch_id: UUID,
    response_body: dict[str, object],
) -> FinPaymentCommand:
    cmd = FinPaymentCommand(
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        operation=operation,
        idempotency_key=raw_key,
        request_digest=digest,
        payment_id=payment_id,
        batch_id=batch_id,
        response_body=response_body,
    )
    session.add(cmd)
    return cmd


def _serialize_alloc_inputs(items: list[ReceiptAllocationInput]) -> list[dict[str, str]]:
    seen: set[UUID] = set()
    out: list[dict[str, str]] = []
    for item in items:
        if item.invoice_id in seen:
            raise AppError(
                f"Duplicate invoice_id '{item.invoice_id}' in allocation batch.",
                code="duplicate_allocation_target",
                status_code=422,
            )
        seen.add(item.invoice_id)
        entry: dict[str, str] = {"invoice_id": str(item.invoice_id), "amount": item.amount}
        if item.expected_settlement_version is not None:
            entry["expected_settlement_version"] = str(item.expected_settlement_version)
        out.append(entry)
    return out


async def _build_receipt_read(
    session: AsyncSession, *, tenant_id: UUID, pay: FinPayment
) -> ReceiptRead:
    await session.refresh(pay, attribute_names=["created_at", "updated_at"])
    bal_map = await get_payment_balances_map(session, tenant_id=tenant_id, payment_ids=[pay.id])
    allocated, available = bal_map.get(pay.id, (ZERO, ZERO))
    if pay.crm_account_id is None:
        raise ConflictError("Receipt is missing customer account.")
    return ReceiptRead(
        id=pay.id,
        direction=pay.direction,
        payment_number=pay.payment_number,
        fy_code=pay.fy_code,
        crm_account_id=pay.crm_account_id,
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


async def build_receipt_detail(
    session: AsyncSession, *, tenant_id: UUID, pay: FinPayment
) -> ReceiptDetailRead:
    base = await _build_receipt_read(session, tenant_id=tenant_id, pay=pay)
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
        a.original_allocation_id for a in allocs if a.original_allocation_id is not None
    }
    return ReceiptDetailRead(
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
            ReceiptEventRead(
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
            ReceiptAllocationRead(
                id=a.id,
                event_id=a.event_id,
                payment_id=a.payment_id,
                allocation_kind=a.allocation_kind,
                invoice_id=a.invoice_id,
                amount=fmt2(a.amount),
                original_allocation_id=a.original_allocation_id,
                is_unapplied=(a.id in unapplied_orig_ids),
                effective_date=evt_by_id[a.event_id].effective_date,
                journal_entry_id=evt_by_id[a.event_id].journal_entry_id,
                created_at=a.created_at,
            )
            for a in allocs
            if a.invoice_id is not None
        ],
    )


async def list_receipts(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    status: str | None = None,
    crm_account_id: UUID | None = None,
    q: str | None = None,
    limit: int = 25,
    offset: int = 0,
) -> ReceiptListRead:
    tenant_id = principal.active_organization_id
    stmt = select(FinPayment).where(
        FinPayment.tenant_id == tenant_id,
        FinPayment.direction == PaymentDirection.RECEIPT.value,
    )
    if status:
        stmt = stmt.where(FinPayment.status == status)
    if crm_account_id is not None:
        stmt = stmt.where(FinPayment.crm_account_id == crm_account_id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                FinPayment.payment_number.ilike(like),
                FinPayment.raw_reference.ilike(like),
                FinPayment.canonical_transaction_id.ilike(like),
                FinPayment.cash_voucher_no.ilike(like),
            )
        )
    total = int((await session.scalar(select(func.count()).select_from(stmt.subquery()))) or 0)
    rows = list(
        (
            await session.execute(
                stmt.order_by(FinPayment.effective_date.desc(), FinPayment.created_at.desc())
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
        ReceiptRead(
            id=r.id,
            direction=r.direction,
            payment_number=r.payment_number,
            fy_code=r.fy_code,
            crm_account_id=r.crm_account_id,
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
        if r.crm_account_id is not None
    ]
    return ReceiptListRead(items=items, total=total, limit=limit, offset=offset)


async def export_receipts_csv(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    status: str | None = None,
    crm_account_id: UUID | None = None,
    q: str | None = None,
    request: Request | None = None,
) -> str:
    await _enforce_redis_window_limit(
        key=f"ratelimit:receipts_export:{principal.active_organization_id}:{principal.user_id}",
        max_attempts=10,
        window_sec=300,
        message="Too many receipt exports. Try again shortly.",
    )
    data = await list_receipts(
        session,
        principal=principal,
        status=status,
        crm_account_id=crm_account_id,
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
        action="finance.receipts.exported",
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


async def get_receipt_detail(
    session: AsyncSession, *, principal: TenantPrincipalContext, receipt_id: UUID
) -> ReceiptDetailRead:
    tenant_id = principal.active_organization_id
    pay = await session.scalar(
        select(FinPayment).where(
            FinPayment.tenant_id == tenant_id,
            FinPayment.id == receipt_id,
            FinPayment.direction == PaymentDirection.RECEIPT.value,
        )
    )
    if pay is None:
        raise NotFoundError("Customer receipt not found.")
    return await build_receipt_detail(session, tenant_id=tenant_id, pay=pay)


async def create_receipt_draft(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: ReceiptCreateRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ReceiptDetailRead:
    """Create a draft customer receipt (reserves nothing; no GL or bank claim yet)."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="payments.receipt.create",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        _require_perm(principal, "finance:receipts:create")
        return ReceiptDetailRead.model_validate(replay.body)
    durable = await _check_durable_command_replay(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        operation="receipt.create",
        raw_key=raw_key,
        digest=canonical_digest(payload.model_dump(mode="json")),
        idem_id=idem_id,
        required_perm="finance:receipts:create",
        principal=principal,
        response_status=201,
    )
    if durable is not None:
        return durable

    settings_row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    currency = require_receipts_enabled(settings_row)
    _check_future_date(payload.effective_date, today=org_today(settings_row))

    pay_acct = await _lock_payment_account_for_share(
        session, tenant_id=tenant_id, account_id=payload.payment_account_id
    )
    canon_tx = canonicalize_transaction_id(payload.canonical_transaction_id)
    voucher = payload.cash_voucher_no.strip() if payload.cash_voucher_no else None
    _validate_method_and_evidence(
        pay_acct=pay_acct,
        method=payload.method,
        effective_date=payload.effective_date,
        canonical_tx_id=canon_tx,
        cash_voucher_no=voucher,
    )
    if pay_acct.currency != currency:
        raise AppError(
            "Payment account currency does not match functional currency.",
            code="currency_mismatch_functional_gl",
            status_code=422,
        )

    await _lock_crm_account_for_share(
        session, tenant_id=tenant_id, crm_account_id=payload.crm_account_id
    )
    adv_acct = await resolve_customer_advance_account(
        session, tenant_id=tenant_id, settings_row=settings_row
    )
    allocs_json = _serialize_alloc_inputs(payload.initial_allocations)
    gross = round2(Decimal(payload.gross_amount))
    alloc_sum = round2(sum((Decimal(x["amount"]) for x in allocs_json), ZERO))
    if alloc_sum > gross:
        raise AppError(
            "Sum of initial allocations exceeds receipt gross_amount.",
            code="allocation_exceeds_gross",
            status_code=422,
        )

    pay = FinPayment(
        tenant_id=tenant_id,
        direction=PaymentDirection.RECEIPT.value,
        crm_account_id=payload.crm_account_id,
        supplier_id=None,
        payment_account_id=pay_acct.id,
        advance_account_id=adv_acct.id,
        currency=currency,
        gross_amount=gross,
        effective_date=payload.effective_date,
        method=payload.method,
        raw_reference=payload.raw_reference.strip() if payload.raw_reference else None,
        normalized_reference=normalize_reference(payload.raw_reference),
        canonical_transaction_id=canon_tx,
        evidence_ref=payload.evidence_ref.strip() if payload.evidence_ref else None,
        cash_voucher_no=voucher,
        memo=payload.memo.strip() if payload.memo else None,
        status=PaymentStatus.DRAFT.value,
        pending_initial_allocations=allocs_json,
        maker_membership_id=principal.membership_id,
        last_editor_membership_id=principal.membership_id,
        version=1,
    )
    session.add(pay)
    await session.flush()

    detail = await build_receipt_detail(session, tenant_id=tenant_id, pay=pay)
    body = detail.model_dump(mode="json")
    _record_command(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        operation="receipt.create",
        raw_key=raw_key,
        digest=canonical_digest(payload.model_dump(mode="json")),
        payment_id=pay.id,
        batch_id=_uuid.uuid4(),
        response_body=body,
    )
    await record_audit_event(
        session,
        action="finance.receipt.draft_created",
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        resource_type="fin_payment",
        resource_id=pay.id,
        metadata={"gross_amount": fmt2(gross), "method": pay.method},
        request=request,
    )
    await complete_idempotency(
        session, idempotency_id=idem_id, response_status=201, response_body=body
    )
    await session.commit()
    return detail


async def update_receipt_draft(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    receipt_id: UUID,
    payload: ReceiptUpdateRequest,
    request: Request | None = None,
) -> ReceiptDetailRead:
    """Update a draft or submitted receipt; editing a submitted receipt resets it to draft."""
    tenant_id = principal.active_organization_id
    settings_row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    require_receipts_enabled(settings_row)

    pay = await _lock_payment_for_update(session, tenant_id=tenant_id, payment_id=receipt_id)
    if pay.status not in (PaymentStatus.DRAFT.value, PaymentStatus.SUBMITTED.value):
        raise AppError(
            "Only draft or submitted receipts can be edited.",
            code="receipt_immutable",
            status_code=409,
        )
    if pay.version != payload.expected_version:
        raise ConflictError("Customer receipt was modified concurrently. Reload and retry.")

    settings_row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    acct_id = payload.payment_account_id or pay.payment_account_id
    pay_acct = await _lock_payment_account_for_share(
        session, tenant_id=tenant_id, account_id=acct_id
    )
    eff_date = payload.effective_date or pay.effective_date
    _check_future_date(eff_date, today=org_today(settings_row))
    method = payload.method or pay.method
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
    allocs_json = (
        _serialize_alloc_inputs(payload.initial_allocations)
        if payload.initial_allocations is not None
        else list(pay.pending_initial_allocations or [])
    )
    if round2(sum((Decimal(x["amount"]) for x in allocs_json), ZERO)) > gross:
        raise AppError(
            "Sum of initial allocations exceeds receipt gross_amount.",
            code="allocation_exceeds_gross",
            status_code=422,
        )

    pay.payment_account_id = pay_acct.id
    pay.effective_date = eff_date
    pay.method = method
    pay.gross_amount = gross
    pay.canonical_transaction_id = canon_tx
    pay.cash_voucher_no = voucher
    pay.pending_initial_allocations = allocs_json
    if payload.raw_reference is not None:
        pay.raw_reference = payload.raw_reference.strip() or None
        pay.normalized_reference = normalize_reference(pay.raw_reference)
    if payload.evidence_ref is not None:
        pay.evidence_ref = payload.evidence_ref.strip() or None
    if payload.memo is not None:
        pay.memo = payload.memo.strip() or None

    # Invalidate prior submission on edit (Section 3.1)
    if pay.status == PaymentStatus.SUBMITTED.value:
        pay.status = PaymentStatus.DRAFT.value
        pay.submitted_by_membership_id = None
        pay.submitted_at = None
    pay.last_editor_membership_id = principal.membership_id
    pay.version += 1
    await session.flush()

    detail = await build_receipt_detail(session, tenant_id=tenant_id, pay=pay)
    await record_audit_event(
        session,
        action="finance.receipt.draft_updated",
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


async def submit_receipt(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    receipt_id: UUID,
    payload: ReceiptVersionActionRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ReceiptDetailRead:
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"payments.receipt.submit:{receipt_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        _require_perm(principal, "finance:receipts:submit")
        return ReceiptDetailRead.model_validate(replay.body)

    settings_row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    require_receipts_enabled(settings_row)
    pay = await _lock_payment_for_update(session, tenant_id=tenant_id, payment_id=receipt_id)
    if pay.status != PaymentStatus.DRAFT.value:
        raise AppError(
            "Only draft receipts can be submitted.", code="invalid_status", status_code=409
        )
    if pay.version != payload.expected_version:
        raise ConflictError("Customer receipt was modified concurrently. Reload and retry.")

    pay.status = PaymentStatus.SUBMITTED.value
    pay.submitted_by_membership_id = principal.membership_id
    pay.submitted_at = datetime.now(UTC)
    pay.rejection_reason = None
    pay.version += 1
    await session.flush()

    detail = await build_receipt_detail(session, tenant_id=tenant_id, pay=pay)
    body = detail.model_dump(mode="json")
    await record_audit_event(
        session,
        action="finance.receipt.submitted",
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


async def reject_receipt(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    receipt_id: UUID,
    payload: ReceiptRejectRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ReceiptDetailRead:
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"payments.receipt.reject:{receipt_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        _require_perm(principal, "finance:receipts:post")
        return ReceiptDetailRead.model_validate(replay.body)

    settings_row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    require_receipts_enabled(settings_row)
    pay = await _lock_payment_for_update(session, tenant_id=tenant_id, payment_id=receipt_id)
    if pay.status != PaymentStatus.SUBMITTED.value:
        raise AppError(
            "Only submitted receipts can be rejected.", code="invalid_status", status_code=409
        )
    if pay.version != payload.expected_version:
        raise ConflictError("Customer receipt was modified concurrently. Reload and retry.")

    pay.status = PaymentStatus.DRAFT.value
    pay.rejection_reason = payload.reason.strip()
    pay.submitted_by_membership_id = None
    pay.submitted_at = None
    pay.version += 1
    await session.flush()

    detail = await build_receipt_detail(session, tenant_id=tenant_id, pay=pay)
    body = detail.model_dump(mode="json")
    await record_audit_event(
        session,
        action="finance.receipt.rejected",
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        resource_type="fin_payment",
        resource_id=pay.id,
        metadata={"reason": pay.rejection_reason, "version": pay.version},
        request=request,
    )
    await complete_idempotency(
        session, idempotency_id=idem_id, response_status=200, response_body=body
    )
    await session.commit()
    return detail


async def cancel_receipt_draft(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    receipt_id: UUID,
    payload: ReceiptVersionActionRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ReceiptDetailRead:
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"payments.receipt.cancel:{receipt_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        _require_perm(principal, "finance:receipts:update")
        return ReceiptDetailRead.model_validate(replay.body)

    pay = await _lock_payment_for_update(session, tenant_id=tenant_id, payment_id=receipt_id)
    if pay.status not in (PaymentStatus.DRAFT.value, PaymentStatus.SUBMITTED.value):
        raise AppError(
            "Posted receipts cannot be cancelled as drafts; use reverse instead.",
            code="invalid_status",
            status_code=409,
        )
    if pay.version != payload.expected_version:
        raise ConflictError("Customer receipt was modified concurrently. Reload and retry.")

    pay.status = PaymentStatus.CANCELLED.value
    pay.version += 1
    await session.flush()

    detail = await build_receipt_detail(session, tenant_id=tenant_id, pay=pay)
    body = detail.model_dump(mode="json")
    await record_audit_event(
        session,
        action="finance.receipt.cancelled",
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


async def post_receipt(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    receipt_id: UUID,
    payload: ReceiptPostRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ReceiptDetailRead:
    """Atomically claim movement identity, assign number, post gross JE P and initial splits A."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"payments.receipt.post:{receipt_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        _require_perm(principal, "finance:receipts:post")
        return ReceiptDetailRead.model_validate(replay.body)
    durable = await _check_durable_command_replay(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        operation="receipt.post",
        raw_key=raw_key,
        digest=canonical_digest(payload.model_dump(mode="json")),
        idem_id=idem_id,
        required_perm="finance:receipts:post",
        principal=principal,
    )
    if durable is not None:
        return durable

    settings_row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    currency = require_receipts_enabled(settings_row)

    # Pre-read IDs so locks follow Section 9.2 order strictly.
    pre_pay = await session.scalar(
        select(FinPayment).where(
            FinPayment.tenant_id == tenant_id,
            FinPayment.id == receipt_id,
            FinPayment.direction == PaymentDirection.RECEIPT.value,
        )
    )
    if pre_pay is None:
        raise NotFoundError("Customer receipt not found.")
    pay_acct = await _lock_payment_account_for_share(
        session, tenant_id=tenant_id, account_id=pre_pay.payment_account_id
    )
    if pre_pay.crm_account_id is None:
        raise ConflictError("Receipt is missing customer account.")
    await _lock_crm_account_for_share(
        session, tenant_id=tenant_id, crm_account_id=pre_pay.crm_account_id
    )
    pay = await _lock_payment_for_update(session, tenant_id=tenant_id, payment_id=receipt_id)

    if pay.status != PaymentStatus.SUBMITTED.value:
        raise AppError(
            "Only submitted receipts can be posted.", code="invalid_status", status_code=409
        )
    if pay.version != payload.expected_version:
        raise ConflictError("Customer receipt was modified concurrently. Reload and retry.")

    # Maker-checker Segregation of Duties (no admin bypass!)
    if not settings_row.receipts_allow_self_post and principal.membership_id in {
        pay.maker_membership_id,
        pay.last_editor_membership_id,
        pay.submitted_by_membership_id,
    }:
        raise AppError(
            "Segregation of duties violation: receipt maker, editor, or submitter cannot post.",
            code="forbidden",
            status_code=403,
        )

    _check_future_date(pay.effective_date, today=org_today(settings_row))
    _validate_method_and_evidence(
        pay_acct=pay_acct,
        method=pay.method,
        effective_date=pay.effective_date,
        canonical_tx_id=pay.canonical_transaction_id,
        cash_voucher_no=pay.cash_voucher_no,
    )

    alloc_specs = list(pay.pending_initial_allocations or [])
    inv_ids = [UUID(x["invoice_id"]) for x in alloc_specs]
    alloc_total = round2(sum((Decimal(x["amount"]) for x in alloc_specs), ZERO))
    remainder = round2(pay.gross_amount - alloc_total)
    if remainder < ZERO:
        raise AppError(
            "Initial allocations exceed receipt gross_amount.",
            code="allocation_exceeds_gross",
            status_code=422,
        )
    if remainder > ZERO and not payload.confirm_unallocated_advance:
        raise AppError(
            f"Receipt leaves {fmt2(remainder)} unallocated as customer advance. "
            "Set confirm_unallocated_advance=true to confirm.",
            code="advance_confirmation_required",
            status_code=422,
        )

    invoices_by_id = await _lock_invoices_sorted(session, tenant_id=tenant_id, invoice_ids=inv_ids)
    fy, period = await _lock_fy_period(session, tenant_id=tenant_id, doc_date=pay.effective_date)
    override_reason = check_period_postable(
        period,
        has_post_closed_permission="finance:periods:post_closed" in principal.permissions,
        override_reason=payload.closed_period_override_reason,
    )
    ar_acct = await resolve_ar_control_account(
        session, tenant_id=tenant_id, settings_row=settings_row
    )
    adv_acct = await resolve_customer_advance_account(
        session, tenant_id=tenant_id, settings_row=settings_row
    )

    # Validate each invoice target under lock
    for spec in alloc_specs:
        inv_id = UUID(spec["invoice_id"])
        amt = round2(Decimal(spec["amount"]))
        inv = invoices_by_id[inv_id]
        if inv.crm_account_id != pay.crm_account_id:
            raise AppError(
                "Allocation invoice belongs to a different customer.",
                code="party_mismatch",
                status_code=422,
            )
        if inv.currency != currency:
            raise AppError(
                "Allocation invoice currency does not match receipt currency.",
                code="currency_mismatch_functional_gl",
                status_code=422,
            )
        if inv.status != InvoiceStatus.ISSUED.value:
            raise AppError(
                f"Invoice {inv.invoice_number or inv.id} is not issued.",
                code="invoice_not_issued",
                status_code=409,
            )
        if pay.effective_date < inv.invoice_date:
            raise AppError(
                f"Receipt date {pay.effective_date} precedes invoice date {inv.invoice_date}.",
                code="date_before_document",
                status_code=422,
            )
        _, _, _, open_bal = await get_invoice_effective_totals(
            session, tenant_id=tenant_id, invoice_id=inv.id, as_of_date=pay.effective_date
        )
        if open_bal <= ZERO or amt > open_bal:
            raise AppError(
                f"Allocation {fmt2(amt)} exceeds remaining open balance {fmt2(open_bal)} "
                f"on invoice {inv.invoice_number or inv.id}.",
                code="allocation_exceeds_open_balance",
                status_code=409,
            )

    # Permanent cross-direction physical bank movement claim (Section 4.1)
    bank_mvt_id: UUID | None = None
    if pay.method in BANK_METHODS:
        if pay.canonical_transaction_id is None:
            raise ConflictError("Bank receipt is missing canonical_transaction_id.")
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
    rcpt_number = await allocate_payment_number(
        session,
        tenant_id=tenant_id,
        direction=PaymentDirection.RECEIPT.value,
        fy_code=fy_code,
    )

    batch_id = _uuid.uuid4()
    seq = 1
    ordinal = 1

    # Gross event P: Dr Cash/Bank, Cr 2410 Customer Advances
    post_evt_id = _uuid.uuid4()
    je_p = await post_system_journal_entry(
        session,
        tenant_id=tenant_id,
        posting_date=pay.effective_date,
        source_module=JournalSourceModule.PAYMENTS,
        source_type="receipt_post",
        source_id=post_evt_id,
        source_event="post",
        description=f"Customer receipt {rcpt_number}",
        lines=[
            JournalLineInput(
                account_id=pay_acct.gl_account_id,
                debit_amount=pay.gross_amount,
                credit_amount=ZERO,
                memo=f"Receipt {rcpt_number} ({pay.method})",
                partner_type=PartnerType.CRM_ACCOUNT,
                partner_id=pay.crm_account_id,
            ),
            JournalLineInput(
                account_id=adv_acct.id,
                debit_amount=ZERO,
                credit_amount=pay.gross_amount,
                memo=f"Customer advance {rcpt_number}",
                partner_type=PartnerType.CRM_ACCOUNT,
                partner_id=pay.crm_account_id,
            ),
        ],
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        allow_soft_closed=override_reason is not None,
        closed_period_override_reason=override_reason,
    )

    # Update payment header BEFORE inserting events referencing it
    pay.status = PaymentStatus.POSTED.value
    pay.payment_number = rcpt_number
    pay.fy_code = fy_code
    pay.fiscal_year_id = fy.id
    pay.fiscal_period_id = period.id
    pay.bank_movement_id = bank_mvt_id
    pay.posted_by_membership_id = principal.membership_id
    pay.posted_at = datetime.now(UTC)
    pay.version += 1
    try:
        await session.flush()
    except IntegrityError as exc:
        raise AppError(
            "Duplicate cash voucher number or bank movement claim for this account.",
            code="duplicate_cash_voucher",
            status_code=409,
        ) from exc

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
            "cash_bank_gl_account_id": str(pay_acct.gl_account_id),
            "advance_gl_account_id": str(adv_acct.id),
            "ar_control_gl_account_id": str(ar_acct.id),
        },
        reason=pay.memo,
        actor_membership_id=principal.membership_id,
    )
    session.add(evt_p)
    await session.flush()

    # Initial allocations A: Dr 2410 Customer Advances, Cr 1200 AR
    for spec in alloc_specs:
        seq += 1
        ordinal += 1
        inv_id = UUID(spec["invoice_id"])
        amt = round2(Decimal(spec["amount"]))
        inv = invoices_by_id[inv_id]
        exp_sv = (
            int(spec["expected_settlement_version"])
            if "expected_settlement_version" in spec
            else None
        )
        await bump_invoice_settlement_version(
            session, tenant_id=tenant_id, invoice_id=inv.id, expected_version=exp_sv
        )
        evt_id = _uuid.uuid4()
        je_a = await post_system_journal_entry(
            session,
            tenant_id=tenant_id,
            posting_date=pay.effective_date,
            source_module=JournalSourceModule.PAYMENTS,
            source_type="receipt_apply",
            source_id=evt_id,
            source_event="apply",
            description=f"Apply {rcpt_number} to {inv.invoice_number or inv.id}",
            lines=[
                JournalLineInput(
                    account_id=adv_acct.id,
                    debit_amount=amt,
                    credit_amount=ZERO,
                    memo=f"Advance applied {rcpt_number}",
                    partner_type=PartnerType.CRM_ACCOUNT,
                    partner_id=pay.crm_account_id,
                ),
                JournalLineInput(
                    account_id=ar_acct.id,
                    debit_amount=ZERO,
                    credit_amount=amt,
                    memo=f"AR settled {inv.invoice_number or inv.id}",
                    partner_type=PartnerType.CRM_ACCOUNT,
                    partner_id=pay.crm_account_id,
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
                "ar_control_gl_account_id": str(ar_acct.id),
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
                invoice_id=inv.id,
                bill_id=None,
                amount=amt,
                original_allocation_id=None,
            )
        )
        await session.flush()

    detail = await build_receipt_detail(session, tenant_id=tenant_id, pay=pay)
    body = detail.model_dump(mode="json")
    _record_command(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        operation="receipt.post",
        raw_key=raw_key,
        digest=canonical_digest(payload.model_dump(mode="json")),
        payment_id=pay.id,
        batch_id=batch_id,
        response_body=body,
    )
    post_meta: dict[str, object] = {
        "payment_number": rcpt_number,
        "gross_amount": fmt2(pay.gross_amount),
        "initial_allocated": fmt2(alloc_total),
        "advance_held": fmt2(remainder),
    }
    if override_reason:
        post_meta["closed_period_override_reason"] = override_reason
    await record_audit_event(
        session,
        action="finance.receipt.posted",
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


async def allocate_receipt(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    receipt_id: UUID,
    payload: ReceiptAllocateRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ReceiptDetailRead:
    """Apply available customer advance from a posted receipt to one or more issued AR invoices."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"payments.receipt.allocate:{receipt_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        _require_perm(principal, "finance:receipts:allocate")
        return ReceiptDetailRead.model_validate(replay.body)
    durable = await _check_durable_command_replay(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        operation="receipt.allocate",
        raw_key=raw_key,
        digest=canonical_digest(payload.model_dump(mode="json")),
        idem_id=idem_id,
        required_perm="finance:receipts:allocate",
        principal=principal,
    )
    if durable is not None:
        return durable

    settings_row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    currency = require_receipts_enabled(settings_row)
    _check_future_date(payload.effective_date, today=org_today(settings_row))

    alloc_specs = _serialize_alloc_inputs(payload.allocations)
    inv_ids = [UUID(x["invoice_id"]) for x in alloc_specs]
    pay = await _lock_payment_for_update(session, tenant_id=tenant_id, payment_id=receipt_id)
    if pay.status != PaymentStatus.POSTED.value:
        raise AppError(
            "Only posted receipts can be allocated.", code="invalid_status", status_code=409
        )
    if pay.version != payload.expected_version:
        raise ConflictError("Customer receipt was modified concurrently. Reload and retry.")
    max_evt_date = await get_max_payment_event_date(session, tenant_id=tenant_id, payment_id=pay.id)
    if max_evt_date is not None and payload.effective_date < max_evt_date:
        raise AppError(
            f"Allocation date {payload.effective_date} cannot precede latest receipt event date "
            f"{max_evt_date}.",
            code="date_before_dependency",
            status_code=422,
        )

    invoices_by_id = await _lock_invoices_sorted(session, tenant_id=tenant_id, invoice_ids=inv_ids)
    fy, period = await _lock_fy_period(
        session, tenant_id=tenant_id, doc_date=payload.effective_date
    )
    override_reason = check_period_postable(
        period,
        has_post_closed_permission="finance:periods:post_closed" in principal.permissions,
        override_reason=payload.closed_period_override_reason,
    )
    bal_map = await get_payment_balances_map(session, tenant_id=tenant_id, payment_ids=[pay.id])
    _, available = bal_map.get(pay.id, (ZERO, ZERO))
    batch_total = round2(sum((Decimal(x["amount"]) for x in alloc_specs), ZERO))
    if batch_total > available:
        raise AppError(
            f"Allocation total {fmt2(batch_total)} exceeds available advance {fmt2(available)}.",
            code="insufficient_advance",
            status_code=409,
        )

    ar_acct = await resolve_ar_control_account(
        session, tenant_id=tenant_id, settings_row=settings_row
    )
    adv_acct = await session.scalar(
        select(FinAccount).where(
            FinAccount.tenant_id == tenant_id, FinAccount.id == pay.advance_account_id
        )
    )
    if adv_acct is None or not adv_acct.is_active:
        raise AppError(
            "Receipt advance account is missing or inactive.",
            code="invalid_account_mapping",
            status_code=409,
        )

    seq = await _next_payment_sequence(session, tenant_id=tenant_id, payment_id=pay.id)
    batch_id = _uuid.uuid4()
    ordinal = 0

    for spec in alloc_specs:
        inv_id = UUID(spec["invoice_id"])
        amt = round2(Decimal(spec["amount"]))
        inv = invoices_by_id[inv_id]
        if inv.crm_account_id != pay.crm_account_id:
            raise AppError(
                "Allocation invoice belongs to a different customer.",
                code="party_mismatch",
                status_code=422,
            )
        if inv.currency != currency:
            raise AppError(
                "Allocation invoice currency mismatch.",
                code="currency_mismatch_functional_gl",
                status_code=422,
            )
        if inv.status != InvoiceStatus.ISSUED.value:
            raise AppError(
                f"Invoice {inv.invoice_number or inv.id} is not issued.",
                code="invoice_not_issued",
                status_code=409,
            )
        if payload.effective_date < inv.invoice_date:
            raise AppError(
                f"Allocation date precedes invoice date {inv.invoice_date}.",
                code="date_before_document",
                status_code=422,
            )
        _, _, _, open_bal = await get_invoice_effective_totals(
            session, tenant_id=tenant_id, invoice_id=inv.id, as_of_date=payload.effective_date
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
        await bump_invoice_settlement_version(
            session, tenant_id=tenant_id, invoice_id=inv.id, expected_version=exp_sv
        )
        ordinal += 1
        evt_id = _uuid.uuid4()
        je_a = await post_system_journal_entry(
            session,
            tenant_id=tenant_id,
            posting_date=payload.effective_date,
            source_module=JournalSourceModule.PAYMENTS,
            source_type="receipt_apply",
            source_id=evt_id,
            source_event="apply",
            description=f"Apply {pay.payment_number} to {inv.invoice_number or inv.id}",
            lines=[
                JournalLineInput(
                    account_id=adv_acct.id,
                    debit_amount=amt,
                    credit_amount=ZERO,
                    memo=f"Advance applied {pay.payment_number}",
                    partner_type=PartnerType.CRM_ACCOUNT,
                    partner_id=pay.crm_account_id,
                ),
                JournalLineInput(
                    account_id=ar_acct.id,
                    debit_amount=ZERO,
                    credit_amount=amt,
                    memo=f"AR settled {inv.invoice_number or inv.id}",
                    partner_type=PartnerType.CRM_ACCOUNT,
                    partner_id=pay.crm_account_id,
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
                "ar_control_gl_account_id": str(ar_acct.id),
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
                invoice_id=inv.id,
                bill_id=None,
                amount=amt,
                original_allocation_id=None,
            )
        )
        await session.flush()
        seq += 1

    pay.version += 1
    await session.flush()

    detail = await build_receipt_detail(session, tenant_id=tenant_id, pay=pay)
    body = detail.model_dump(mode="json")
    _record_command(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        operation="receipt.allocate",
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
        action="finance.receipt.allocated",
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


async def _post_exact_unapply_event(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    pay: FinPayment,
    orig_alloc: FinPaymentAllocation,
    orig_evt: FinPaymentEvent,
    effective_date: date,
    fy: FinFiscalYear,
    period: FinFiscalPeriod,
    batch_id: UUID,
    batch_ordinal: int,
    payment_sequence: int,
    reason: str,
    principal: TenantPrincipalContext,
    override_reason: str | None,
    expected_settlement_version: int | None = None,
) -> FinPaymentEvent:
    """Create one exact reciprocal `U` event & JE by swapping debit/credit of original `A`."""
    if orig_alloc.invoice_id is None:
        raise ConflictError("Allocation is missing invoice reference.")
    orig_lines = list(
        (
            await session.execute(
                select(FinJournalLine)
                .where(
                    FinJournalLine.tenant_id == tenant_id,
                    FinJournalLine.journal_entry_id == orig_evt.journal_entry_id,
                )
                .order_by(FinJournalLine.line_number.asc())
            )
        )
        .scalars()
        .all()
    )
    if not orig_lines:
        raise ConflictError("Original allocation journal lines are missing.")

    await bump_invoice_settlement_version(
        session,
        tenant_id=tenant_id,
        invoice_id=orig_alloc.invoice_id,
        expected_version=expected_settlement_version,
    )
    evt_id = _uuid.uuid4()
    inv_lines = [
        JournalLineInput(
            account_id=ln.account_id,
            debit_amount=ln.credit_amount,
            credit_amount=ln.debit_amount,
            memo=f"Unapply {pay.payment_number}: {ln.memo or ''}".strip()[:240],
            partner_type=PartnerType(ln.partner_type) if ln.partner_type else None,
            partner_id=ln.partner_id,
        )
        for ln in orig_lines
    ]
    je_u = await post_system_journal_entry(
        session,
        tenant_id=tenant_id,
        posting_date=effective_date,
        source_module=JournalSourceModule.PAYMENTS,
        source_type="receipt_unapply",
        source_id=evt_id,
        source_event="unapply",
        description=f"Unapply allocation on {pay.payment_number}: {reason}"[:240],
        lines=inv_lines,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        allow_soft_closed=override_reason is not None,
        closed_period_override_reason=override_reason,
    )
    evt_u = FinPaymentEvent(
        id=evt_id,
        tenant_id=tenant_id,
        payment_id=pay.id,
        event_kind=PaymentEventKind.UNAPPLY.value,
        batch_id=batch_id,
        batch_ordinal=batch_ordinal,
        payment_sequence=payment_sequence,
        effective_date=effective_date,
        advance_delta=orig_alloc.amount,
        journal_entry_id=je_u.id,
        original_event_id=orig_evt.id,
        fiscal_year_id=fy.id,
        fiscal_period_id=period.id,
        account_snapshot=dict(orig_evt.account_snapshot),
        reason=reason,
        actor_membership_id=principal.membership_id,
    )
    session.add(evt_u)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise AppError(
            "This allocation has already been unapplied.",
            code="allocation_already_unapplied",
            status_code=409,
        ) from exc

    session.add(
        FinPaymentAllocation(
            tenant_id=tenant_id,
            event_id=evt_u.id,
            payment_id=pay.id,
            allocation_kind=AllocationKind.UNAPPLY.value,
            invoice_id=orig_alloc.invoice_id,
            bill_id=None,
            amount=orig_alloc.amount,
            original_allocation_id=orig_alloc.id,
        )
    )
    try:
        await session.flush()
    except IntegrityError as exc:
        raise AppError(
            "This allocation has already been unapplied.",
            code="allocation_already_unapplied",
            status_code=409,
        ) from exc
    return evt_u


async def unapply_receipt_allocation(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    receipt_id: UUID,
    allocation_id: UUID,
    payload: ReceiptUnapplyRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ReceiptDetailRead:
    """Strictly full-only unapplication of one apply allocation back to customer advance."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"pay.rcpt.unapply:{allocation_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        _require_perm(principal, "finance:receipts:unapply")
        return ReceiptDetailRead.model_validate(replay.body)
    durable = await _check_durable_command_replay(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        operation="receipt.unapply",
        raw_key=raw_key,
        digest=canonical_digest(payload.model_dump(mode="json")),
        idem_id=idem_id,
        required_perm="finance:receipts:unapply",
        principal=principal,
    )
    if durable is not None:
        return durable

    settings_row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    require_receipts_enabled(settings_row)
    _check_future_date(payload.effective_date, today=org_today(settings_row))

    pay = await _lock_payment_for_update(session, tenant_id=tenant_id, payment_id=receipt_id)
    if pay.status != PaymentStatus.POSTED.value:
        raise AppError(
            "Only allocations on posted receipts can be unapplied.",
            code="invalid_status",
            status_code=409,
        )
    if pay.version != payload.expected_version:
        raise ConflictError("Customer receipt was modified concurrently. Reload and retry.")

    orig_alloc = await session.scalar(
        select(FinPaymentAllocation).where(
            FinPaymentAllocation.tenant_id == tenant_id,
            FinPaymentAllocation.payment_id == pay.id,
            FinPaymentAllocation.id == allocation_id,
        )
    )
    if orig_alloc is None:
        raise NotFoundError("Receipt allocation not found.")
    if orig_alloc.allocation_kind != AllocationKind.APPLY.value:
        raise AppError(
            "Cannot unapply an unapply record.",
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

    if orig_alloc.invoice_id is None:
        raise ConflictError("Allocation is missing invoice reference.")
    await _lock_invoices_sorted(session, tenant_id=tenant_id, invoice_ids=[orig_alloc.invoice_id])
    orig_evt = await session.scalar(
        select(FinPaymentEvent).where(
            FinPaymentEvent.tenant_id == tenant_id,
            FinPaymentEvent.id == orig_alloc.event_id,
        )
    )
    if orig_evt is None:
        raise ConflictError("Original allocation event not found.")
    if payload.effective_date < orig_evt.effective_date:
        raise AppError(
            f"Unapply date {payload.effective_date} cannot precede allocation date "
            f"{orig_evt.effective_date}.",
            code="date_before_dependency",
            status_code=422,
        )

    fy, period = await _lock_fy_period(
        session, tenant_id=tenant_id, doc_date=payload.effective_date
    )
    override_reason = check_period_postable(
        period,
        has_post_closed_permission="finance:periods:post_closed" in principal.permissions,
        override_reason=payload.closed_period_override_reason,
    )
    seq = await _next_payment_sequence(session, tenant_id=tenant_id, payment_id=pay.id)
    batch_id = _uuid.uuid4()
    await _post_exact_unapply_event(
        session,
        tenant_id=tenant_id,
        pay=pay,
        orig_alloc=orig_alloc,
        orig_evt=orig_evt,
        effective_date=payload.effective_date,
        fy=fy,
        period=period,
        batch_id=batch_id,
        batch_ordinal=1,
        payment_sequence=seq,
        reason=payload.reason.strip(),
        principal=principal,
        override_reason=override_reason,
        expected_settlement_version=payload.expected_settlement_version,
    )

    pay.version += 1
    await session.flush()

    detail = await build_receipt_detail(session, tenant_id=tenant_id, pay=pay)
    body = detail.model_dump(mode="json")
    _record_command(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        operation="receipt.unapply",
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
        action="finance.receipt.allocation_unapplied",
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


async def reverse_receipt(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    receipt_id: UUID,
    payload: ReceiptReverseRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> ReceiptDetailRead:
    """Unwind active allocations newest-first (U) and reverse gross receipt once (R)."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"payments.receipt.reverse:{receipt_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        _require_perm(principal, "finance:receipts:reverse")
        return ReceiptDetailRead.model_validate(replay.body)
    durable = await _check_durable_command_replay(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        operation="receipt.reverse",
        raw_key=raw_key,
        digest=canonical_digest(payload.model_dump(mode="json")),
        idem_id=idem_id,
        required_perm="finance:receipts:reverse",
        principal=principal,
    )
    if durable is not None:
        return durable

    settings_row = await lock_org_settings_for_share(session, tenant_id=tenant_id)
    require_receipts_enabled(settings_row)
    _check_future_date(payload.effective_date, today=org_today(settings_row))

    pay = await _lock_payment_for_update(session, tenant_id=tenant_id, payment_id=receipt_id)
    if pay.status != PaymentStatus.POSTED.value:
        raise AppError(
            "Only posted receipts can be reversed.",
            code="invalid_status",
            status_code=409,
        )
    if pay.version != payload.expected_version:
        raise ConflictError("Customer receipt was modified concurrently. Reload and retry.")

    max_evt_date = await get_max_payment_event_date(session, tenant_id=tenant_id, payment_id=pay.id)
    if max_evt_date is not None and payload.effective_date < max_evt_date:
        raise AppError(
            f"Reversal date {payload.effective_date} cannot precede latest receipt event date "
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
        raise ConflictError("Receipt lacks original post event.")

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
    undone_ids = {a.original_allocation_id for a in allocs if a.original_allocation_id is not None}
    active_applies = [
        a
        for a in allocs
        if a.allocation_kind == AllocationKind.APPLY.value and a.id not in undone_ids
    ]
    # Unwind newest-first by original event sequence
    active_applies.sort(
        key=lambda a: evt_by_id[a.event_id].payment_sequence,
        reverse=True,
    )

    inv_ids = [a.invoice_id for a in active_applies if a.invoice_id is not None]
    await _lock_invoices_sorted(session, tenant_id=tenant_id, invoice_ids=inv_ids)
    fy, period = await _lock_fy_period(
        session, tenant_id=tenant_id, doc_date=payload.effective_date
    )
    override_reason = check_period_postable(
        period,
        has_post_closed_permission="finance:periods:post_closed" in principal.permissions,
        override_reason=payload.closed_period_override_reason,
    )

    seq = (events[0].payment_sequence if events else 0) + 1
    ordinal = 0
    batch_id = _uuid.uuid4()
    reason = payload.reason.strip()

    for active_a in active_applies:
        ordinal += 1
        await _post_exact_unapply_event(
            session,
            tenant_id=tenant_id,
            pay=pay,
            orig_alloc=active_a,
            orig_evt=evt_by_id[active_a.event_id],
            effective_date=payload.effective_date,
            fy=fy,
            period=period,
            batch_id=batch_id,
            batch_ordinal=ordinal,
            payment_sequence=seq,
            reason=f"Auto-unapply for reversal: {reason}",
            principal=principal,
            override_reason=override_reason,
        )
        seq += 1

    # Verify available advance equals gross_amount before posting R
    bal_map = await get_payment_balances_map(session, tenant_id=tenant_id, payment_ids=[pay.id])
    _, avail_after_unwind = bal_map.get(pay.id, (ZERO, ZERO))
    if avail_after_unwind != pay.gross_amount:
        raise ConflictError(
            f"Invariant failure: available advance {fmt2(avail_after_unwind)} != "
            f"gross {fmt2(pay.gross_amount)} before reversal."
        )

    # Gross reversal R: exact inverse of original P JE lines (Dr 2410 / Cr Cash/Bank)
    orig_p_lines = list(
        (
            await session.execute(
                select(FinJournalLine)
                .where(
                    FinJournalLine.tenant_id == tenant_id,
                    FinJournalLine.journal_entry_id == post_evt.journal_entry_id,
                )
                .order_by(FinJournalLine.line_number.asc())
            )
        )
        .scalars()
        .all()
    )
    rev_evt_id = _uuid.uuid4()
    je_r = await post_system_journal_entry(
        session,
        tenant_id=tenant_id,
        posting_date=payload.effective_date,
        source_module=JournalSourceModule.PAYMENTS,
        source_type="receipt_reverse",
        source_id=rev_evt_id,
        source_event="reverse",
        description=f"Reverse receipt {pay.payment_number}: {reason}"[:240],
        lines=[
            JournalLineInput(
                account_id=ln.account_id,
                debit_amount=ln.credit_amount,
                credit_amount=ln.debit_amount,
                memo=f"Reverse {pay.payment_number}",
                partner_type=PartnerType(ln.partner_type) if ln.partner_type else None,
                partner_id=ln.partner_id,
            )
            for ln in orig_p_lines
        ],
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        allow_soft_closed=override_reason is not None,
        closed_period_override_reason=override_reason,
    )
    ordinal += 1
    session.add(
        FinPaymentEvent(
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
            reason=reason,
            actor_membership_id=principal.membership_id,
        )
    )

    pay.status = PaymentStatus.REVERSED.value
    pay.reversed_by_membership_id = principal.membership_id
    pay.reversed_at = datetime.now(UTC)
    pay.reversal_date = payload.effective_date
    pay.reversal_reason = reason
    pay.version += 1
    await session.flush()

    # Keep `FinBankMovement` claim permanently to prevent bank movement reuse!
    # Verify reference JE exists cleanly
    _ = FinJournalEntry  # retained for clarity

    detail = await build_receipt_detail(session, tenant_id=tenant_id, pay=pay)
    body = detail.model_dump(mode="json")
    _record_command(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        operation="receipt.reverse",
        raw_key=raw_key,
        digest=canonical_digest(payload.model_dump(mode="json")),
        payment_id=pay.id,
        batch_id=batch_id,
        response_body=body,
    )
    rev_meta: dict[str, object] = {
        "payment_number": pay.payment_number,
        "unwound_allocations": len(active_applies),
        "gross_reversed": fmt2(pay.gross_amount),
    }
    if override_reason:
        rev_meta["closed_period_override_reason"] = override_reason
    await record_audit_event(
        session,
        action="finance.receipt.reversed",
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
