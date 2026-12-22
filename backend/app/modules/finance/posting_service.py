"""Journal posting, Segregation of Duties, period-close guards, and reciprocal reversals."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.finance.common import (
    MAX_JOURNAL_TOTAL,
    get_finance_org_settings,
    quantize_money,
    require_idempotency_key,
    require_permission_code,
    unprocessable_entity,
)
from app.modules.finance.journals_service import (
    load_journal_detail,
    lock_and_validate_journal_lines,
    resolve_period_for_date,
)
from app.modules.finance.models import (
    FinAccount,
    FinFiscalPeriod,
    FinFiscalYear,
    FinJournalEntry,
    FinJournalLine,
    FinSequenceDocType,
    FiscalPeriodStatus,
    JournalEntryStatus,
    JournalSourceModule,
)
from app.modules.finance.numbering import allocate_finance_document_number
from app.modules.finance.schemas import (
    JournalEntryDetailRead,
    JournalLineInput,
    JournalPostRequest,
    JournalReverseRequest,
)


def check_period_postable(
    period: FinFiscalPeriod,
    *,
    has_post_closed_permission: bool,
    override_reason: str | None,
) -> str | None:
    """Validate posting eligibility against period status; return sanitized override reason."""
    if period.status == FiscalPeriodStatus.OPEN.value:
        return None
    if period.status == FiscalPeriodStatus.HARD_CLOSED.value:
        raise AppError(
            f"Fiscal period '{period.code}' is hard-closed and cannot accept postings.",
            code="period_closed",
            status_code=409,
        )
    # soft_closed
    if not has_post_closed_permission:
        raise AppError(
            f"Fiscal period '{period.code}' is soft-closed; requires finance:periods:post_closed.",
            code="period_closed",
            status_code=409,
        )
    if not override_reason or not override_reason.strip():
        raise unprocessable_entity(
            f"Posting into soft-closed period '{period.code}' requires "
            "closed_period_override_reason."
        )
    return override_reason.strip()


async def _lock_fy_and_period_for_share(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    period_id: UUID,
) -> tuple[FinFiscalYear, FinFiscalPeriod]:
    fy_id = await session.scalar(
        select(FinFiscalPeriod.fiscal_year_id).where(
            FinFiscalPeriod.tenant_id == tenant_id,
            FinFiscalPeriod.id == period_id,
        )
    )
    if fy_id is None:
        raise NotFoundError("Fiscal period not found.")

    fy_stmt = select(FinFiscalYear).where(
        FinFiscalYear.tenant_id == tenant_id,
        FinFiscalYear.id == fy_id,
    )
    p_stmt = select(FinFiscalPeriod).where(
        FinFiscalPeriod.tenant_id == tenant_id,
        FinFiscalPeriod.id == period_id,
    )
    if session.get_bind().dialect.name == "postgresql":
        fy_stmt = fy_stmt.with_for_update(read=True)
        p_stmt = p_stmt.with_for_update(read=True)
    fy = (await session.execute(fy_stmt)).scalar_one()
    period = (await session.execute(p_stmt)).scalar_one()
    return fy, period


async def _lock_accounts_for_share(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    account_ids: list[UUID],
) -> dict[UUID, FinAccount]:
    sorted_ids = sorted(set(account_ids), key=str)
    if not sorted_ids:
        return {}
    stmt = (
        select(FinAccount)
        .where(
            FinAccount.tenant_id == tenant_id,
            FinAccount.id.in_(sorted_ids),
            FinAccount.deleted_at.is_(None),
        )
        .order_by(FinAccount.id.asc())
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    return {a.id: a for a in (await session.execute(stmt)).scalars().all()}


async def post_journal_entry(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    entry_id: UUID,
    payload: JournalPostRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> JournalEntryDetailRead:
    """Post a balanced draft journal entry enforcing SoD, period controls, and lock order."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"fin.je.post:{entry_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission_code(principal, "finance:journals:post")
        return JournalEntryDetailRead.model_validate(replay.body)

    # Pre-read period ID & account IDs without locking (rechecked under lock below).
    pre_entry = (
        await session.execute(
            select(FinJournalEntry.fiscal_period_id, FinJournalEntry.version).where(
                FinJournalEntry.tenant_id == tenant_id,
                FinJournalEntry.id == entry_id,
                FinJournalEntry.deleted_at.is_(None),
            )
        )
    ).first()
    if pre_entry is None:
        raise NotFoundError("Journal entry not found.")
    pre_period_id: UUID = pre_entry[0]

    pre_account_ids = list(
        (
            await session.execute(
                select(FinJournalLine.account_id).where(
                    FinJournalLine.tenant_id == tenant_id,
                    FinJournalLine.journal_entry_id == entry_id,
                )
            )
        )
        .scalars()
        .all()
    )

    # Global lock order: settings -> fy -> period -> accounts -> entry -> lines
    settings_row = await get_finance_org_settings(session, tenant_id=tenant_id, for_share=True)
    _, period = await _lock_fy_and_period_for_share(
        session, tenant_id=tenant_id, period_id=pre_period_id
    )
    acct_map = await _lock_accounts_for_share(
        session, tenant_id=tenant_id, account_ids=pre_account_ids
    )
    entry = (
        await session.execute(
            select(FinJournalEntry)
            .where(
                FinJournalEntry.tenant_id == tenant_id,
                FinJournalEntry.id == entry_id,
                FinJournalEntry.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if entry is None:
        raise NotFoundError("Journal entry not found.")
    if entry.version != payload.expected_version:
        raise ConflictError("Journal entry was modified concurrently. Reload and retry.")
    if entry.status != JournalEntryStatus.DRAFT.value:
        raise AppError(
            "Only draft journal entries can be posted.",
            code="journal_not_draft",
            status_code=409,
        )
    if entry.fiscal_period_id != pre_period_id:
        raise ConflictError("Journal entry period changed concurrently. Reload and retry.")

    # Segregation of Duties (SoD)
    if (
        not settings_row.allow_self_posting_journal
        and entry.creator_membership_id == principal.membership_id
    ):
        raise AppError(
            "Segregation of Duties: You cannot post a journal entry you created unless "
            "allow_self_posting_journal is enabled.",
            code="segregation_of_duties_violation",
            status_code=403,
        )

    # Period eligibility
    override_reason = check_period_postable(
        period,
        has_post_closed_permission="finance:periods:post_closed" in principal.permissions,
        override_reason=payload.closed_period_override_reason,
    )

    from app.modules.inventory_gl.posting import assert_no_manual_posting_to_controlled_accounts

    await assert_no_manual_posting_to_controlled_accounts(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        account_ids=pre_account_ids,
        source_module=entry.source_module,
    )

    lines = list(
        (
            await session.execute(
                select(FinJournalLine)
                .where(
                    FinJournalLine.tenant_id == tenant_id,
                    FinJournalLine.journal_entry_id == entry.id,
                )
                .order_by(FinJournalLine.id.asc())
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    if len(lines) < 2:
        raise unprocessable_entity("A posted journal entry requires at least 2 lines.")

    total_debit = Decimal("0.00")
    total_credit = Decimal("0.00")
    for ln in lines:
        acct = acct_map.get(ln.account_id)
        if acct is None or acct.deleted_at is not None:
            raise ConflictError("Journal references an account that changed concurrently. Retry.")
        if acct.is_group:
            raise unprocessable_entity(
                f"Cannot post to group account '{acct.code}' ({acct.name})."
            )
        if not acct.is_active:
            raise unprocessable_entity(
                f"Cannot post to inactive account '{acct.code}' ({acct.name})."
            )
        if ln.currency != entry.currency:
            raise unprocessable_entity("All journal lines must match the header currency.")
        if acct.currency is not None and acct.currency != entry.currency:
            raise unprocessable_entity(
                f"Account '{acct.code}' currency '{acct.currency}' does not match "
                f"journal currency '{entry.currency}'."
            )
        total_debit = quantize_money(total_debit + ln.debit_amount)
        total_credit = quantize_money(total_credit + ln.credit_amount)

    if total_debit > MAX_JOURNAL_TOTAL or total_credit > MAX_JOURNAL_TOTAL:
        raise unprocessable_entity(
            f"Journal total exceeds maximum allowed amount {MAX_JOURNAL_TOTAL}."
        )
    if total_debit <= Decimal("0.00") or total_debit != total_credit:
        raise unprocessable_entity(
            f"Journal entry is unbalanced (debit={total_debit}, credit={total_credit})."
        )

    now = datetime.now(UTC)
    entry.total_debit = total_debit
    entry.total_credit = total_credit
    entry.status = JournalEntryStatus.POSTED.value
    entry.posted_at = now
    entry.posted_by_membership_id = principal.membership_id
    entry.closed_period_override_reason = override_reason
    entry.version += 1
    entry.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.journal.posted",
        resource_type="fin_journal_entry",
        resource_id=entry.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "entry_number": entry.entry_number,
            "period_code": period.code,
            "currency": entry.currency,
            "total_debit": str(entry.total_debit),
            "source_module": entry.source_module,
            "status": entry.status,
            "soft_close_override": override_reason is not None,
        },
    )
    dto = await load_journal_detail(
        session, tenant_id=tenant_id, entry=entry, period_code=period.code
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=dto.model_dump(mode="json"),
    )
    return dto


async def reverse_journal_entry(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    entry_id: UUID,
    payload: JournalReverseRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> JournalEntryDetailRead:
    """Reverse a posted journal entry via draft -> swapped lines -> posted + reciprocal link."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope=f"fin.je.rev:{entry_id}",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission_code(principal, "finance:journals:reverse")
        return JournalEntryDetailRead.model_validate(replay.body)

    # Resolve reversal period first, then lock in global order.
    rev_period_pre = await resolve_period_for_date(
        session, tenant_id=tenant_id, posting_date=payload.reversal_date, for_share=False
    )
    pre_account_ids = list(
        (
            await session.execute(
                select(FinJournalLine.account_id).where(
                    FinJournalLine.tenant_id == tenant_id,
                    FinJournalLine.journal_entry_id == entry_id,
                )
            )
        )
        .scalars()
        .all()
    )

    settings_row = await get_finance_org_settings(session, tenant_id=tenant_id, for_share=True)
    _, rev_period = await _lock_fy_and_period_for_share(
        session, tenant_id=tenant_id, period_id=rev_period_pre.id
    )
    await _lock_accounts_for_share(session, tenant_id=tenant_id, account_ids=pre_account_ids)

    orig = (
        await session.execute(
            select(FinJournalEntry)
            .where(
                FinJournalEntry.tenant_id == tenant_id,
                FinJournalEntry.id == entry_id,
                FinJournalEntry.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if orig is None:
        raise NotFoundError("Journal entry not found.")
    if orig.version != payload.expected_version:
        raise ConflictError("Journal entry was modified concurrently. Reload and retry.")
    if orig.status == JournalEntryStatus.REVERSED.value:
        raise AppError(
            "Journal entry has already been reversed.",
            code="already_reversed",
            status_code=409,
        )
    if orig.status != JournalEntryStatus.POSTED.value:
        raise AppError(
            "Only posted journal entries can be reversed.",
            code="journal_not_posted",
            status_code=409,
        )
    if orig.reverses_entry_id is not None:
        raise AppError(
            "A reversal journal entry cannot itself be reversed.",
            code="cannot_reverse_reversal",
            status_code=409,
        )

    from app.modules.inventory_gl.posting import (
        assert_journal_mutable_by_generic_endpoint,
        assert_no_manual_posting_to_controlled_accounts,
    )

    assert_journal_mutable_by_generic_endpoint(orig)
    await assert_no_manual_posting_to_controlled_accounts(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        account_ids=pre_account_ids,
        source_module=orig.source_module,
    )

    override_reason = check_period_postable(
        rev_period,
        has_post_closed_permission="finance:periods:post_closed" in principal.permissions,
        override_reason=payload.closed_period_override_reason,
    )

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

    # Sequence allocated LAST.
    rev_number = await allocate_finance_document_number(
        session,
        tenant_id=tenant_id,
        doc_type=FinSequenceDocType.JOURNAL_ENTRY,
        seq_year=payload.reversal_date.year,
    )
    now = datetime.now(UTC)

    # Trigger-safe sequence: insert as DRAFT -> insert swapped lines -> transition both!
    rev = FinJournalEntry(
        tenant_id=tenant_id,
        entry_number=rev_number,
        fiscal_period_id=rev_period.id,
        posting_date=payload.reversal_date,
        status=JournalEntryStatus.DRAFT.value,
        currency=orig.currency,
        total_debit=orig.total_credit,
        total_credit=orig.total_debit,
        description=f"Reversal of {orig.entry_number}: {payload.reason}"[:500],
        reference=orig.entry_number,
        source_module=orig.source_module,
        source_type=orig.source_type,
        source_id=orig.source_id,
        source_event="reversed" if orig.source_id is not None else None,
        creator_membership_id=principal.membership_id,
        reverses_entry_id=orig.id,
        closed_period_override_reason=override_reason,
        notes=payload.reason,
        version=1,
        created_by=principal.user_id,
        updated_by=principal.user_id,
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
    rev.posted_by_membership_id = principal.membership_id
    rev.version += 1

    orig.status = JournalEntryStatus.REVERSED.value
    orig.reversed_by_entry_id = rev.id
    orig.version += 1
    orig.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.journal.reversed",
        resource_type="fin_journal_entry",
        resource_id=orig.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "entry_number": orig.entry_number,
            "reversal_entry_number": rev.entry_number,
            "reverses_entry_id": str(orig.id),
            "period_code": rev_period.code,
            "currency": rev.currency,
            "total_debit": str(rev.total_debit),
            "status": orig.status,
        },
    )
    dto = await load_journal_detail(
        session, tenant_id=tenant_id, entry=rev, period_code=rev_period.code
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=201,
        response_body=dto.model_dump(mode="json"),
    )
    return dto


_SYSTEM_SOURCE_MODULES = frozenset(
    {
        JournalSourceModule.SALES.value,
        JournalSourceModule.INVENTORY.value,
        JournalSourceModule.PROCUREMENT.value,
        JournalSourceModule.AR.value,
        JournalSourceModule.AP.value,
        JournalSourceModule.PAYMENTS.value,
    }
)


async def post_system_journal_entry(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    source_module: JournalSourceModule,
    source_type: str,
    source_id: UUID,
    source_event: str,
    posting_date: date,
    description: str,
    lines: list[JournalLineInput],
    actor_membership_id: UUID,
    actor_user_id: UUID | None = None,
    reference: str | None = None,
    notes: str | None = None,
    allow_soft_closed: bool = False,
    closed_period_override_reason: str | None = None,
) -> JournalEntryDetailRead:
    """Internal ACID posting contract for future Phase 3D sub-ledger modules (Decision #6).

    Not exposed over HTTP; requires complete durable `(source_module, source_type,
    source_id, source_event)` identity and guarantees duplicate-posting protection.
    """
    if source_module.value not in _SYSTEM_SOURCE_MODULES:
        raise unprocessable_entity(
            f"System posting source_module '{source_module.value}' is not permitted."
        )
    s_type = source_type.strip()
    s_event = source_event.strip()
    if not s_type or len(s_type) > 48:
        raise unprocessable_entity("source_type must be 1..48 non-blank characters.")
    if not s_event or len(s_event) > 48:
        raise unprocessable_entity("source_event must be 1..48 non-blank characters.")
    desc = description.strip()
    if not desc or len(desc) > 500:
        raise unprocessable_entity("description must be 1..500 non-blank characters.")
    if len(lines) < 2:
        raise unprocessable_entity("A system journal entry requires at least 2 lines.")

    settings_row = await get_finance_org_settings(session, tenant_id=tenant_id, for_share=True)
    if (
        settings_row.gl_initialized_at is None
        or not settings_row.gl_posting_enabled
        or not settings_row.gl_functional_currency
    ):
        raise ConflictError("Finance GL is not initialized or posting is disabled.")
    currency = settings_row.gl_functional_currency

    existing = await session.scalar(
        select(FinJournalEntry.id).where(
            FinJournalEntry.tenant_id == tenant_id,
            FinJournalEntry.source_module == source_module.value,
            FinJournalEntry.source_type == s_type,
            FinJournalEntry.source_id == source_id,
            FinJournalEntry.source_event == s_event,
            FinJournalEntry.reverses_entry_id.is_(None),
            FinJournalEntry.status != JournalEntryStatus.DRAFT.value,
            FinJournalEntry.deleted_at.is_(None),
        )
    )
    if existing is not None:
        raise AppError(
            "A journal entry has already been posted for this source event.",
            code="duplicate_source_posting",
            status_code=409,
        )

    period_pre = await resolve_period_for_date(
        session, tenant_id=tenant_id, posting_date=posting_date, for_share=False
    )
    _, period = await _lock_fy_and_period_for_share(
        session, tenant_id=tenant_id, period_id=period_pre.id
    )
    override_reason = check_period_postable(
        period,
        has_post_closed_permission=allow_soft_closed,
        override_reason=closed_period_override_reason,
    )

    _, total_debit, total_credit = await lock_and_validate_journal_lines(
        session,
        tenant_id=tenant_id,
        lines=lines,
        functional_currency=currency,
        for_share=True,
    )
    if total_debit <= Decimal("0.00") or total_debit != total_credit:
        raise unprocessable_entity(
            f"System journal entry is unbalanced (debit={total_debit}, credit={total_credit})."
        )

    entry_number = await allocate_finance_document_number(
        session,
        tenant_id=tenant_id,
        doc_type=FinSequenceDocType.JOURNAL_ENTRY,
        seq_year=posting_date.year,
    )
    entry = FinJournalEntry(
        tenant_id=tenant_id,
        entry_number=entry_number,
        fiscal_period_id=period.id,
        posting_date=posting_date,
        status=JournalEntryStatus.DRAFT.value,
        currency=currency,
        total_debit=total_debit,
        total_credit=total_credit,
        description=desc,
        reference=reference.strip()[:100] if reference else None,
        source_module=source_module.value,
        source_type=s_type,
        source_id=source_id,
        source_event=s_event,
        creator_membership_id=actor_membership_id,
        closed_period_override_reason=override_reason,
        notes=notes,
        version=1,
        created_by=actor_user_id,
        updated_by=actor_user_id,
    )
    session.add(entry)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise AppError(
            "A journal entry has already been posted for this source event.",
            code="duplicate_source_posting",
            status_code=409,
        ) from exc

    for idx, ln in enumerate(lines, start=1):
        session.add(
            FinJournalLine(
                tenant_id=tenant_id,
                journal_entry_id=entry.id,
                line_number=idx,
                account_id=ln.account_id,
                branch_id=ln.branch_id,
                currency=currency,
                debit_amount=quantize_money(ln.debit_amount),
                credit_amount=quantize_money(ln.credit_amount),
                memo=ln.memo,
                partner_type=ln.partner_type.value if ln.partner_type else None,
                partner_id=ln.partner_id,
            )
        )
    await session.flush()

    entry.status = JournalEntryStatus.POSTED.value
    entry.posted_at = datetime.now(UTC)
    entry.posted_by_membership_id = actor_membership_id
    entry.version += 1
    try:
        await session.flush()
    except IntegrityError as exc:
        raise AppError(
            "A journal entry has already been posted for this source event.",
            code="duplicate_source_posting",
            status_code=409,
        ) from exc

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.journal.posted",
        resource_type="fin_journal_entry",
        resource_id=entry.id,
        actor_user_id=actor_user_id,
        actor_membership_id=actor_membership_id,
        request=None,
        metadata={
            "entry_number": entry.entry_number,
            "period_code": period.code,
            "currency": entry.currency,
            "total_debit": str(entry.total_debit),
            "source_module": entry.source_module,
            "status": entry.status,
        },
    )
    return await load_journal_detail(
        session, tenant_id=tenant_id, entry=entry, period_code=period.code
    )
