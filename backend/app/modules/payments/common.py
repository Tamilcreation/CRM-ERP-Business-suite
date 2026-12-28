"""Shared helpers, numbering, validation, and dated settlement queries for Payments 3D-3a."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, ConflictError
from app.modules.ap.models import (
    ApBill,
    ApBillStatus,
    ApCreditDebitNote,
    ApNoteStatus,
    ApNoteType,
)
from app.modules.ar.common import ASSET_TYPES, LIABILITY_TYPES, resolve_system_account
from app.modules.ar.models import ArCreditDebitNote, ArInvoice, InvoiceStatus, NoteType
from app.modules.ar.money import ZERO, round2
from app.modules.finance.models import FinAccount
from app.modules.organizations.models import OrganizationSetting
from app.modules.payments.models import (
    AllocationKind,
    FinDocumentSettlementVersion,
    FinPayment,
    FinPaymentAllocation,
    FinPaymentEvent,
    FinPaymentNumberSequence,
    PaymentDirection,
    PaymentEventKind,
    PaymentMethod,
    PaymentStatus,
)


def fmt2(value: Decimal) -> str:
    """Format a Decimal rounded to 2 decimal places as an exact string."""
    return f"{round2(value):.2f}"


_WS_RE = re.compile(r"\s+")
BANK_METHODS = frozenset(
    {
        PaymentMethod.BANK_TRANSFER.value,
        PaymentMethod.UPI.value,
        PaymentMethod.CARD.value,
        PaymentMethod.CHEQUE.value,
    }
)


def normalize_reference(raw: str | None) -> str | None:
    """Normalize free-text reference for advisory duplicate-warning lookup."""
    if raw is None:
        return None
    cleaned = _WS_RE.sub(" ", raw.strip()).upper()
    return cleaned or None


def canonicalize_transaction_id(raw: str | None) -> str | None:
    """Preserve meaningful case and leading zeros while trimming outer whitespace (Section 4.1)."""
    if raw is None:
        return None
    cleaned = raw.strip()
    return cleaned or None


def canonical_digest(payload: dict[str, object]) -> str:
    """Deterministic SHA-256 digest of a normalized command payload."""
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


def fy_code_for_date(doc_date: date, fy_start_month: int) -> str:
    """Return FY code string such as `FY2026-27` matching organization FY start month."""
    if fy_start_month == 1:
        return f"FY{doc_date.year}"
    if doc_date.month >= fy_start_month:
        start_yr = doc_date.year
    else:
        start_yr = doc_date.year - 1
    return f"FY{start_yr}-{str(start_yr + 1)[-2:]}"


async def lock_org_settings_for_share(
    session: AsyncSession, *, tenant_id: UUID
) -> OrganizationSetting:
    """Lock `organization_settings` FOR SHARE per global lock order (Section 9.2)."""
    stmt = select(OrganizationSetting).where(OrganizationSetting.tenant_id == tenant_id)
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise AppError("Organization settings not found.", code="not_found", status_code=404)
    return row


def require_receipts_enabled(settings_row: OrganizationSetting) -> str:
    """Verify GL initialized and independent `receipts_enabled` gate is active."""
    if settings_row.gl_initialized_at is None or not settings_row.gl_functional_currency:
        raise ConflictError(
            "Finance GL must be initialized before recording customer receipts.",
        )
    if not settings_row.receipts_enabled:
        raise AppError(
            "Customer receipts are not enabled for this organization.",
            code="receipts_not_enabled",
            status_code=409,
        )
    return settings_row.gl_functional_currency


def require_supplier_payments_enabled(settings_row: OrganizationSetting) -> str:
    """Verify GL initialized and independent `supplier_payments_enabled` gate is active."""
    if settings_row.gl_initialized_at is None or not settings_row.gl_functional_currency:
        raise ConflictError(
            "Finance GL must be initialized before recording supplier payments.",
        )
    if not settings_row.supplier_payments_enabled:
        raise AppError(
            "Supplier payments are not enabled for this organization.",
            code="supplier_payments_not_enabled",
            status_code=409,
        )
    return settings_row.gl_functional_currency


async def resolve_supplier_advance_account(
    session: AsyncSession, *, tenant_id: UUID, settings_row: OrganizationSetting
) -> FinAccount:
    """Resolve active postable asset leaf for `1410 supplier_advances`."""
    if settings_row.supplier_payments_default_advance_account_id is not None:
        acct = await session.scalar(
            select(FinAccount).where(
                FinAccount.tenant_id == tenant_id,
                FinAccount.id == settings_row.supplier_payments_default_advance_account_id,
                FinAccount.deleted_at.is_(None),
            )
        )
        if (
            acct is None
            or not acct.is_active
            or acct.is_group
            or acct.is_contra
            or acct.account_type != "asset"
        ):
            raise AppError(
                "Configured supplier advance account is missing, inactive, "
                "or not an asset leaf.",
                code="invalid_account_mapping",
                status_code=409,
            )
        return acct
    return await resolve_system_account(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        subtype="supplier_advances",
        expected_types=ASSET_TYPES,
        require_contra=False,
    )


async def resolve_ap_control_account(
    session: AsyncSession, *, tenant_id: UUID, settings_row: OrganizationSetting
) -> FinAccount:
    return await resolve_system_account(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        subtype="accounts_payable",
        expected_types=LIABILITY_TYPES,
        require_contra=False,
    )


async def resolve_customer_advance_account(
    session: AsyncSession, *, tenant_id: UUID, settings_row: OrganizationSetting
) -> FinAccount:
    """Resolve active postable liability leaf for `2410 customer_advances`."""
    if settings_row.receipts_default_advance_account_id is not None:
        acct = await session.scalar(
            select(FinAccount).where(
                FinAccount.tenant_id == tenant_id,
                FinAccount.id == settings_row.receipts_default_advance_account_id,
                FinAccount.deleted_at.is_(None),
            )
        )
        if acct is None or not acct.is_active or acct.is_group or acct.account_type != "liability":
            raise AppError(
                "Configured customer advance account is missing, inactive, "
                "or not a liability leaf.",
                code="invalid_account_mapping",
                status_code=409,
            )
        return acct
    return await resolve_system_account(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        subtype="customer_advances",
        expected_types=LIABILITY_TYPES,
        require_contra=False,
    )


async def resolve_ar_control_account(
    session: AsyncSession, *, tenant_id: UUID, settings_row: OrganizationSetting
) -> FinAccount:
    return await resolve_system_account(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        subtype="accounts_receivable",
        expected_types=ASSET_TYPES,
        require_contra=False,
    )


async def allocate_payment_number(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    direction: str,
    fy_code: str,
) -> str:
    """Atomically allocate `RCPT-FY2026-27-000001` (or `PAY-`) inside the caller's tx."""
    import uuid as _uuid

    prefix = "RCPT" if direction == PaymentDirection.RECEIPT.value else "PAY"
    if session.get_bind().dialect.name == "postgresql":
        stmt = (
            pg_insert(FinPaymentNumberSequence)
            .values(
                id=_uuid.uuid4(),
                tenant_id=tenant_id,
                direction=direction,
                fy_code=fy_code,
                last_number=1,
            )
            .on_conflict_do_update(
                constraint="uq_fin_payment_seq_tenant_dir_fy",
                set_={"last_number": FinPaymentNumberSequence.last_number + 1},
            )
            .returning(FinPaymentNumberSequence.last_number)
        )
        seq_no = int((await session.execute(stmt)).scalar_one())
    else:
        existing = await session.scalar(
            select(FinPaymentNumberSequence).where(
                FinPaymentNumberSequence.tenant_id == tenant_id,
                FinPaymentNumberSequence.direction == direction,
                FinPaymentNumberSequence.fy_code == fy_code,
            )
        )
        if existing is None:
            existing = FinPaymentNumberSequence(
                tenant_id=tenant_id,
                direction=direction,
                fy_code=fy_code,
                last_number=1,
            )
            session.add(existing)
            await session.flush()
            seq_no = 1
        else:
            existing.last_number += 1
            await session.flush()
            seq_no = existing.last_number
    return f"{prefix}-{fy_code}-{seq_no:06d}"


async def bump_invoice_settlement_version(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    invoice_id: UUID,
    expected_version: int | None = None,
) -> int:
    """Verify optional expected settlement version and increment atomically."""
    stmt = select(FinDocumentSettlementVersion).where(
        FinDocumentSettlementVersion.tenant_id == tenant_id,
        FinDocumentSettlementVersion.invoice_id == invoice_id,
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    row = (await session.execute(stmt)).scalar_one_or_none()
    current = row.settlement_version if row is not None else 0
    if expected_version is not None and current != expected_version:
        raise ConflictError(
            f"Invoice settlement state changed (expected version {expected_version}, "
            f"found {current}). Reload and retry."
        )
    if row is None:
        row = FinDocumentSettlementVersion(
            tenant_id=tenant_id,
            target_kind="invoice",
            invoice_id=invoice_id,
            settlement_version=1,
        )
        session.add(row)
        await session.flush()
        return 1
    row.settlement_version = current + 1
    await session.flush()
    return row.settlement_version


async def get_invoice_settlement_versions_map(
    session: AsyncSession, *, tenant_id: UUID, invoice_ids: list[UUID]
) -> dict[UUID, int]:
    if not invoice_ids:
        return {}
    rows = (
        await session.execute(
            select(
                FinDocumentSettlementVersion.invoice_id,
                FinDocumentSettlementVersion.settlement_version,
            ).where(
                FinDocumentSettlementVersion.tenant_id == tenant_id,
                FinDocumentSettlementVersion.invoice_id.in_(invoice_ids),
            )
        )
    ).all()
    return {inv_id: int(ver) for inv_id, ver in rows if inv_id is not None}


async def get_net_applied_by_invoice(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    invoice_ids: list[UUID] | None = None,
    as_of_date: date | None = None,
) -> dict[UUID, Decimal]:
    """Return dated net applied receipt amounts (`A - U`) per invoice."""
    if invoice_ids is not None and not invoice_ids:
        return {}
    signed = case(
        (
            FinPaymentAllocation.allocation_kind == AllocationKind.APPLY.value,
            FinPaymentAllocation.amount,
        ),
        else_=-FinPaymentAllocation.amount,
    )
    stmt = (
        select(
            FinPaymentAllocation.invoice_id,
            func.coalesce(func.sum(signed), ZERO),
        )
        .join(
            FinPaymentEvent,
            and_(
                FinPaymentEvent.tenant_id == FinPaymentAllocation.tenant_id,
                FinPaymentEvent.id == FinPaymentAllocation.event_id,
            ),
        )
        .where(
            FinPaymentAllocation.tenant_id == tenant_id,
            FinPaymentAllocation.invoice_id.is_not(None),
        )
        .group_by(FinPaymentAllocation.invoice_id)
    )
    if invoice_ids is not None:
        stmt = stmt.where(FinPaymentAllocation.invoice_id.in_(invoice_ids))
    if as_of_date is not None:
        stmt = stmt.where(FinPaymentEvent.effective_date <= as_of_date)
    rows = (await session.execute(stmt)).all()
    return {inv_id: round2(Decimal(total or ZERO)) for inv_id, total in rows if inv_id is not None}


async def get_invoice_effective_totals(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    invoice_id: UUID,
    as_of_date: date,
) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """Return `(debit_notes, credit_notes, net_applied, open_capacity)` as of `D`."""
    inv = await session.scalar(
        select(ArInvoice).where(
            ArInvoice.tenant_id == tenant_id,
            ArInvoice.id == invoice_id,
            ArInvoice.deleted_at.is_(None),
        )
    )
    if inv is None:
        return ZERO, ZERO, ZERO, ZERO
    note_base = (
        ArCreditDebitNote.tenant_id == tenant_id,
        ArCreditDebitNote.original_invoice_id == invoice_id,
        ArCreditDebitNote.deleted_at.is_(None),
        ArCreditDebitNote.note_date <= as_of_date,
        or_(
            ArCreditDebitNote.status == InvoiceStatus.ISSUED.value,
            and_(
                ArCreditDebitNote.status == InvoiceStatus.VOID.value,
                ArCreditDebitNote.void_date > as_of_date,
            ),
        ),
    )
    dn = round2(
        Decimal(
            (
                await session.scalar(
                    select(func.coalesce(func.sum(ArCreditDebitNote.grand_total), ZERO)).where(
                        *note_base, ArCreditDebitNote.note_type == NoteType.DEBIT_NOTE.value
                    )
                )
            )
            or ZERO
        )
    )
    cn = round2(
        Decimal(
            (
                await session.scalar(
                    select(func.coalesce(func.sum(ArCreditDebitNote.grand_total), ZERO)).where(
                        *note_base, ArCreditDebitNote.note_type == NoteType.CREDIT_NOTE.value
                    )
                )
            )
            or ZERO
        )
    )
    applied_map = await get_net_applied_by_invoice(
        session, tenant_id=tenant_id, invoice_ids=[invoice_id], as_of_date=as_of_date
    )
    net_applied = applied_map.get(invoice_id, ZERO)
    open_bal = round2(Decimal(inv.grand_total) + dn - cn - net_applied)
    return dn, cn, net_applied, open_bal


async def get_payment_balances_map(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    payment_ids: list[UUID],
    as_of_date: date | None = None,
) -> dict[UUID, tuple[Decimal, Decimal]]:
    """Return `{payment_id: (net_allocated, available_advance)}` derived from immutable events."""
    if not payment_ids:
        return {}
    pay_rows = (
        await session.execute(
            select(FinPayment.id, FinPayment.gross_amount, FinPayment.status).where(
                FinPayment.tenant_id == tenant_id,
                FinPayment.id.in_(payment_ids),
            )
        )
    ).all()
    stmt = (
        select(
            FinPaymentEvent.payment_id,
            FinPaymentEvent.event_kind,
            func.coalesce(func.sum(FinPaymentEvent.advance_delta), ZERO),
        )
        .where(
            FinPaymentEvent.tenant_id == tenant_id,
            FinPaymentEvent.payment_id.in_(payment_ids),
        )
        .group_by(FinPaymentEvent.payment_id, FinPaymentEvent.event_kind)
    )
    if as_of_date is not None:
        stmt = stmt.where(FinPaymentEvent.effective_date <= as_of_date)
    evt_rows = (await session.execute(stmt)).all()

    deltas: dict[UUID, dict[str, Decimal]] = {}
    for pid, kind, total in evt_rows:
        deltas.setdefault(pid, {})[kind] = round2(Decimal(total or ZERO))

    result: dict[UUID, tuple[Decimal, Decimal]] = {}
    for pid, _gross, status in pay_rows:
        if status in (
            PaymentStatus.DRAFT.value,
            PaymentStatus.SUBMITTED.value,
            PaymentStatus.CANCELLED.value,
        ):
            result[pid] = (ZERO, ZERO)
            continue
        by_kind = deltas.get(pid, {})
        avail = round2(
            by_kind.get(PaymentEventKind.POST.value, ZERO)
            + by_kind.get(PaymentEventKind.APPLY.value, ZERO)
            + by_kind.get(PaymentEventKind.UNAPPLY.value, ZERO)
            + by_kind.get(PaymentEventKind.REVERSE.value, ZERO)
        )
        net_alloc = round2(
            -(
                by_kind.get(PaymentEventKind.APPLY.value, ZERO)
                + by_kind.get(PaymentEventKind.UNAPPLY.value, ZERO)
            )
        )
        result[pid] = (net_alloc, avail)
    return result


async def get_max_payment_event_date(
    session: AsyncSession, *, tenant_id: UUID, payment_id: UUID
) -> date | None:
    val: date | None = await session.scalar(
        select(func.max(FinPaymentEvent.effective_date)).where(
            FinPaymentEvent.tenant_id == tenant_id,
            FinPaymentEvent.payment_id == payment_id,
        )
    )
    return val


async def get_max_invoice_settlement_date(
    session: AsyncSession, *, tenant_id: UUID, invoice_id: UUID
) -> date | None:
    val: date | None = await session.scalar(
        select(func.max(FinPaymentEvent.effective_date))
        .join(
            FinPaymentAllocation,
            and_(
                FinPaymentAllocation.tenant_id == FinPaymentEvent.tenant_id,
                FinPaymentAllocation.event_id == FinPaymentEvent.id,
            ),
        )
        .where(
            FinPaymentAllocation.tenant_id == tenant_id,
            FinPaymentAllocation.invoice_id == invoice_id,
        )
    )
    return val


def format_decimal(value: Decimal) -> str:
    return fmt2(value)


async def bump_bill_settlement_version(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    bill_id: UUID,
    expected_version: int | None = None,
) -> int:
    """Verify optional expected settlement version and increment atomically for AP bill."""
    stmt = select(FinDocumentSettlementVersion).where(
        FinDocumentSettlementVersion.tenant_id == tenant_id,
        FinDocumentSettlementVersion.bill_id == bill_id,
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    row = (await session.execute(stmt)).scalar_one_or_none()
    current = row.settlement_version if row is not None else 0
    if expected_version is not None and current != expected_version:
        raise ConflictError(
            f"Bill settlement state changed (expected version {expected_version}, "
            f"found {current}). Reload and retry."
        )
    if row is None:
        row = FinDocumentSettlementVersion(
            tenant_id=tenant_id,
            target_kind="bill",
            bill_id=bill_id,
            settlement_version=1,
        )
        session.add(row)
        await session.flush()
        return 1
    row.settlement_version = current + 1
    await session.flush()
    return row.settlement_version


async def get_bill_settlement_versions_map(
    session: AsyncSession, *, tenant_id: UUID, bill_ids: list[UUID]
) -> dict[UUID, int]:
    if not bill_ids:
        return {}
    rows = (
        await session.execute(
            select(
                FinDocumentSettlementVersion.bill_id,
                FinDocumentSettlementVersion.settlement_version,
            ).where(
                FinDocumentSettlementVersion.tenant_id == tenant_id,
                FinDocumentSettlementVersion.bill_id.in_(bill_ids),
            )
        )
    ).all()
    return {bid: int(ver) for bid, ver in rows if bid is not None}


async def get_net_applied_by_bill(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    bill_ids: list[UUID] | None = None,
    as_of_date: date | None = None,
) -> dict[UUID, Decimal]:
    """Return dated net applied supplier payment amounts (`A - U`) per AP bill."""
    if bill_ids is not None and not bill_ids:
        return {}
    signed = case(
        (
            FinPaymentAllocation.allocation_kind == AllocationKind.APPLY.value,
            FinPaymentAllocation.amount,
        ),
        else_=-FinPaymentAllocation.amount,
    )
    stmt = (
        select(
            FinPaymentAllocation.bill_id,
            func.coalesce(func.sum(signed), ZERO),
        )
        .join(
            FinPaymentEvent,
            and_(
                FinPaymentEvent.tenant_id == FinPaymentAllocation.tenant_id,
                FinPaymentEvent.id == FinPaymentAllocation.event_id,
            ),
        )
        .where(
            FinPaymentAllocation.tenant_id == tenant_id,
            FinPaymentAllocation.bill_id.is_not(None),
        )
        .group_by(FinPaymentAllocation.bill_id)
    )
    if bill_ids is not None:
        stmt = stmt.where(FinPaymentAllocation.bill_id.in_(bill_ids))
    if as_of_date is not None:
        stmt = stmt.where(FinPaymentEvent.effective_date <= as_of_date)
    rows = (await session.execute(stmt)).all()
    return {bid: round2(Decimal(total or ZERO)) for bid, total in rows if bid is not None}


async def get_bill_effective_totals(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    bill_id: UUID,
    as_of_date: date,
) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """Return `(credit_notes, debit_notes, net_applied, open_payable)` as of `D` (buyer B1).

    Buyer perspective: AP Credit Note INCREASES payable; AP Debit Note DECREASES payable.
    """
    bill = await session.scalar(
        select(ApBill).where(
            ApBill.tenant_id == tenant_id,
            ApBill.id == bill_id,
            ApBill.deleted_at.is_(None),
        )
    )
    if bill is None:
        return ZERO, ZERO, ZERO, ZERO
    note_base = (
        ApCreditDebitNote.tenant_id == tenant_id,
        ApCreditDebitNote.original_bill_id == bill_id,
        ApCreditDebitNote.deleted_at.is_(None),
        ApCreditDebitNote.posting_date <= as_of_date,
        or_(
            ApCreditDebitNote.status == ApNoteStatus.POSTED.value,
            and_(
                ApCreditDebitNote.status == ApNoteStatus.VOID.value,
                ApCreditDebitNote.void_date > as_of_date,
            ),
        ),
    )
    cn = round2(
        Decimal(
            (
                await session.scalar(
                    select(func.coalesce(func.sum(ApCreditDebitNote.grand_total), ZERO)).where(
                        *note_base, ApCreditDebitNote.note_type == ApNoteType.CREDIT_NOTE.value
                    )
                )
            )
            or ZERO
        )
    )
    dn = round2(
        Decimal(
            (
                await session.scalar(
                    select(func.coalesce(func.sum(ApCreditDebitNote.grand_total), ZERO)).where(
                        *note_base, ApCreditDebitNote.note_type == ApNoteType.DEBIT_NOTE.value
                    )
                )
            )
            or ZERO
        )
    )
    applied_map = await get_net_applied_by_bill(
        session, tenant_id=tenant_id, bill_ids=[bill_id], as_of_date=as_of_date
    )
    net_applied = applied_map.get(bill_id, ZERO)
    open_bal = round2(Decimal(bill.grand_total) + cn - dn - net_applied)
    if bill.status == ApBillStatus.VOID.value and bill.void_date is not None:
        if bill.void_date <= as_of_date:
            open_bal = ZERO
    return cn, dn, net_applied, open_bal


async def get_max_bill_settlement_date(
    session: AsyncSession, *, tenant_id: UUID, bill_id: UUID
) -> date | None:
    val: date | None = await session.scalar(
        select(func.max(FinPaymentEvent.effective_date))
        .join(
            FinPaymentAllocation,
            and_(
                FinPaymentAllocation.tenant_id == FinPaymentEvent.tenant_id,
                FinPaymentAllocation.event_id == FinPaymentEvent.id,
            ),
        )
        .where(
            FinPaymentAllocation.tenant_id == tenant_id,
            FinPaymentAllocation.bill_id == bill_id,
        )
    )
    return val
