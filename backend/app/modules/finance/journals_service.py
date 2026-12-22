"""Service layer for Finance GL draft journal entry CRUD, numbering, and detail DTOs."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import Request
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.schemas import PaginatedMeta, PaginatedResponse
from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.common import escape_like_pattern
from app.modules.finance.common import (
    MAX_JOURNAL_TOTAL,
    MAX_LINES_PER_JOURNAL,
    get_finance_org_settings,
    quantize_money,
    require_idempotency_key,
    require_permission_code,
    unprocessable_entity,
)
from app.modules.finance.models import (
    AccountType,
    FinAccount,
    FinFiscalPeriod,
    FinJournalEntry,
    FinJournalLine,
    FinSequenceDocType,
    JournalEntryStatus,
    PartnerType,
)
from app.modules.finance.numbering import allocate_finance_document_number
from app.modules.finance.schemas import (
    JournalEntryCreate,
    JournalEntryDetailRead,
    JournalEntryRead,
    JournalEntryUpdate,
    JournalLineInput,
    JournalLineRead,
)
from app.modules.organizations.models import Branch


async def resolve_period_for_date(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    posting_date: date,
    for_share: bool = False,
) -> FinFiscalPeriod:
    """Find the monthly fiscal period containing posting_date or fail closed with 409."""
    stmt = select(FinFiscalPeriod).where(
        FinFiscalPeriod.tenant_id == tenant_id,
        FinFiscalPeriod.start_date <= posting_date,
        FinFiscalPeriod.end_date >= posting_date,
    )
    if for_share and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    period = (await session.execute(stmt)).scalar_one_or_none()
    if period is None:
        raise AppError(
            f"No fiscal period covers posting date {posting_date.isoformat()}.",
            code="fiscal_period_missing",
            status_code=409,
        )
    return period


async def lock_and_validate_journal_lines(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    lines: list[JournalLineInput],
    functional_currency: str,
    for_share: bool = True,
) -> tuple[dict[UUID, FinAccount], Decimal, Decimal]:
    """Lock referenced accounts in ascending ID order, verify leaf/currency/branch, sum totals."""
    if len(lines) > MAX_LINES_PER_JOURNAL:
        raise unprocessable_entity(f"Journal entry cannot exceed {MAX_LINES_PER_JOURNAL} lines.")

    account_ids = sorted({ln.account_id for ln in lines}, key=str)
    stmt = (
        select(FinAccount)
        .where(
            FinAccount.tenant_id == tenant_id,
            FinAccount.id.in_(account_ids),
            FinAccount.deleted_at.is_(None),
        )
        .order_by(FinAccount.id.asc())
    )
    if for_share and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    acct_map = {a.id: a for a in (await session.execute(stmt)).scalars().all()}

    for aid in account_ids:
        acct = acct_map.get(aid)
        if acct is None:
            raise NotFoundError(f"GL account '{aid}' not found.")
        if acct.is_group:
            raise unprocessable_entity(
                f"Cannot post to group account '{acct.code}' ({acct.name}); select a leaf account."
            )
        if not acct.is_active:
            raise unprocessable_entity(
                f"GL account '{acct.code}' ({acct.name}) is inactive."
            )
        if acct.currency is not None and acct.currency != functional_currency:
            raise unprocessable_entity(
                f"GL account '{acct.code}' currency '{acct.currency}' does not match "
                f"functional currency '{functional_currency}'."
            )

    branch_ids = sorted({ln.branch_id for ln in lines if ln.branch_id is not None}, key=str)
    if branch_ids:
        found_branches = set(
            (
                await session.execute(
                    select(Branch.id).where(
                        Branch.tenant_id == tenant_id,
                        Branch.id.in_(branch_ids),
                    )
                )
            )
            .scalars()
            .all()
        )
        for bid in branch_ids:
            if bid not in found_branches:
                raise NotFoundError(f"Branch '{bid}' not found.")

    total_debit = Decimal("0.00")
    total_credit = Decimal("0.00")
    for ln in lines:
        d = quantize_money(ln.debit_amount)
        c = quantize_money(ln.credit_amount)
        if (d > Decimal("0.00")) == (c > Decimal("0.00")):
            raise unprocessable_entity(
                "Each journal line must have exactly one positive debit or credit."
            )
        total_debit = quantize_money(total_debit + d)
        total_credit = quantize_money(total_credit + c)
        if total_debit > MAX_JOURNAL_TOTAL or total_credit > MAX_JOURNAL_TOTAL:
            raise unprocessable_entity(
                f"Journal total exceeds maximum allowed amount {MAX_JOURNAL_TOTAL}."
            )
    return acct_map, total_debit, total_credit


def compute_is_balanced(line_count: int, total_debit: Decimal, total_credit: Decimal) -> bool:
    """Return True only when a journal entry satisfies double-entry posting balance rules."""
    return line_count >= 2 and total_debit > Decimal("0.00") and total_debit == total_credit


async def load_journal_detail(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    entry: FinJournalEntry,
    period_code: str | None = None,
) -> JournalEntryDetailRead:
    """Build a full JournalEntryDetailRead DTO including ordered lines and account labels."""
    await session.refresh(entry, attribute_names=["updated_at"])
    if period_code is None:
        period_code = await session.scalar(
            select(FinFiscalPeriod.code).where(
                FinFiscalPeriod.tenant_id == tenant_id,
                FinFiscalPeriod.id == entry.fiscal_period_id,
            )
        )

    rows = list(
        (
            await session.execute(
                select(
                    FinJournalLine,
                    FinAccount.code,
                    FinAccount.name,
                    FinAccount.account_type,
                )
                .join(
                    FinAccount,
                    (FinAccount.tenant_id == FinJournalLine.tenant_id)
                    & (FinAccount.id == FinJournalLine.account_id),
                )
                .where(
                    FinJournalLine.tenant_id == tenant_id,
                    FinJournalLine.journal_entry_id == entry.id,
                )
                .order_by(FinJournalLine.line_number.asc(), FinJournalLine.id.asc())
            )
        ).all()
    )
    line_dtos = [
        JournalLineRead(
            id=ln.id,
            line_number=ln.line_number,
            account_id=ln.account_id,
            account_code=str(acode),
            account_name=str(aname),
            account_type=AccountType(str(atype)),
            branch_id=ln.branch_id,
            currency=ln.currency,
            debit_amount=ln.debit_amount,
            credit_amount=ln.credit_amount,
            memo=ln.memo,
            partner_type=PartnerType(ln.partner_type) if ln.partner_type else None,
            partner_id=ln.partner_id,
        )
        for ln, acode, aname, atype in rows
    ]
    return JournalEntryDetailRead(
        id=entry.id,
        entry_number=entry.entry_number,
        fiscal_period_id=entry.fiscal_period_id,
        fiscal_period_code=str(period_code) if period_code is not None else None,
        posting_date=entry.posting_date,
        status=JournalEntryStatus(entry.status),
        currency=entry.currency,
        total_debit=entry.total_debit,
        total_credit=entry.total_credit,
        is_balanced=compute_is_balanced(len(line_dtos), entry.total_debit, entry.total_credit),
        line_count=len(line_dtos),
        description=entry.description,
        reference=entry.reference,
        source_module=entry.source_module,
        source_type=entry.source_type,
        source_id=entry.source_id,
        source_event=entry.source_event,
        creator_membership_id=entry.creator_membership_id,
        posted_at=entry.posted_at,
        posted_by_membership_id=entry.posted_by_membership_id,
        reverses_entry_id=entry.reverses_entry_id,
        reversed_by_entry_id=entry.reversed_by_entry_id,
        closed_period_override_reason=entry.closed_period_override_reason,
        notes=entry.notes,
        version=entry.version,
        created_at=entry.created_at,
        updated_at=entry.updated_at,
        lines=line_dtos,
    )


async def list_journal_entries(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    status: JournalEntryStatus | None = None,
    fiscal_period_id: UUID | None = None,
    source_module: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> PaginatedResponse[JournalEntryRead]:
    """List tenant journal entries with pagination and filtering."""
    tenant_id = principal.active_organization_id
    filters = [FinJournalEntry.tenant_id == tenant_id, FinJournalEntry.deleted_at.is_(None)]
    if status is not None:
        filters.append(FinJournalEntry.status == status.value)
    if fiscal_period_id is not None:
        filters.append(FinJournalEntry.fiscal_period_id == fiscal_period_id)
    if source_module is not None:
        filters.append(FinJournalEntry.source_module == source_module)
    if from_date is not None:
        filters.append(FinJournalEntry.posting_date >= from_date)
    if to_date is not None:
        filters.append(FinJournalEntry.posting_date <= to_date)
    if q and q.strip():
        pattern = f"%{escape_like_pattern(q.strip()[:200])}%"
        filters.append(
            or_(
                FinJournalEntry.entry_number.ilike(pattern, escape="\\"),
                FinJournalEntry.description.ilike(pattern, escape="\\"),
                FinJournalEntry.reference.ilike(pattern, escape="\\"),
            )
        )

    total = int(
        (await session.execute(select(func.count(FinJournalEntry.id)).where(*filters))).scalar_one()
    )
    rows = list(
        (
            await session.execute(
                select(FinJournalEntry, FinFiscalPeriod.code)
                .join(
                    FinFiscalPeriod,
                    (FinFiscalPeriod.tenant_id == FinJournalEntry.tenant_id)
                    & (FinFiscalPeriod.id == FinJournalEntry.fiscal_period_id),
                )
                .where(*filters)
                .order_by(
                    FinJournalEntry.posting_date.desc(),
                    FinJournalEntry.created_at.desc(),
                    FinJournalEntry.id.desc(),
                )
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )

    line_counts: dict[UUID, int] = {}
    if rows:
        entry_ids = [entry.id for entry, _ in rows]
        for eid, cnt in (
            await session.execute(
                select(FinJournalLine.journal_entry_id, func.count(FinJournalLine.id))
                .where(
                    FinJournalLine.tenant_id == tenant_id,
                    FinJournalLine.journal_entry_id.in_(entry_ids),
                )
                .group_by(FinJournalLine.journal_entry_id)
            )
        ).all():
            line_counts[eid] = int(cnt)

    items = [
        JournalEntryRead(
            id=entry.id,
            entry_number=entry.entry_number,
            fiscal_period_id=entry.fiscal_period_id,
            fiscal_period_code=str(pcode),
            posting_date=entry.posting_date,
            status=JournalEntryStatus(entry.status),
            currency=entry.currency,
            total_debit=entry.total_debit,
            total_credit=entry.total_credit,
            is_balanced=compute_is_balanced(
                line_counts.get(entry.id, 0), entry.total_debit, entry.total_credit
            ),
            line_count=line_counts.get(entry.id, 0),
            description=entry.description,
            reference=entry.reference,
            source_module=entry.source_module,
            source_type=entry.source_type,
            source_id=entry.source_id,
            source_event=entry.source_event,
            creator_membership_id=entry.creator_membership_id,
            posted_at=entry.posted_at,
            posted_by_membership_id=entry.posted_by_membership_id,
            reverses_entry_id=entry.reverses_entry_id,
            reversed_by_entry_id=entry.reversed_by_entry_id,
            closed_period_override_reason=entry.closed_period_override_reason,
            notes=entry.notes,
            version=entry.version,
            created_at=entry.created_at,
            updated_at=entry.updated_at,
        )
        for entry, pcode in rows
    ]
    return PaginatedResponse[JournalEntryRead](
        items=items, meta=PaginatedMeta(total=total, limit=limit, offset=offset)
    )


async def get_journal_entry(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    entry_id: UUID,
) -> JournalEntryDetailRead:
    """Return a single journal entry and all ordered lines."""
    tenant_id = principal.active_organization_id
    entry = (
        await session.execute(
            select(FinJournalEntry).where(
                FinJournalEntry.tenant_id == tenant_id,
                FinJournalEntry.id == entry_id,
                FinJournalEntry.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if entry is None:
        raise NotFoundError("Journal entry not found.")
    return await load_journal_detail(session, tenant_id=tenant_id, entry=entry)


async def create_journal_entry(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: JournalEntryCreate,
    idempotency_key: str | None,
    request: Request | None = None,
) -> JournalEntryDetailRead:
    """Create a manual or opening-balance draft journal entry (unbalanced drafts allowed)."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="fin.je.create",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission_code(principal, "finance:journals:create")
        return JournalEntryDetailRead.model_validate(replay.body)

    settings_row = await get_finance_org_settings(session, tenant_id=tenant_id, for_share=True)
    if settings_row.gl_initialized_at is None or not settings_row.gl_functional_currency:
        raise ConflictError("Finance GL must be initialized before creating journal entries.")
    currency = settings_row.gl_functional_currency

    period = await resolve_period_for_date(
        session, tenant_id=tenant_id, posting_date=payload.posting_date, for_share=True
    )
    _, total_debit, total_credit = await lock_and_validate_journal_lines(
        session,
        tenant_id=tenant_id,
        lines=payload.lines,
        functional_currency=currency,
        for_share=True,
    )
    from app.modules.inventory_gl.posting import assert_no_manual_posting_to_controlled_accounts

    await assert_no_manual_posting_to_controlled_accounts(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        account_ids=[ln.account_id for ln in payload.lines],
        source_module=payload.entry_kind,
    )

    entry_number = await allocate_finance_document_number(
        session,
        tenant_id=tenant_id,
        doc_type=FinSequenceDocType.JOURNAL_ENTRY,
        seq_year=payload.posting_date.year,
    )
    entry = FinJournalEntry(
        tenant_id=tenant_id,
        entry_number=entry_number,
        fiscal_period_id=period.id,
        posting_date=payload.posting_date,
        status=JournalEntryStatus.DRAFT.value,
        currency=currency,
        total_debit=total_debit,
        total_credit=total_credit,
        description=payload.description,
        reference=payload.reference,
        source_module=payload.entry_kind,  # Strictly 'manual' or 'opening_balance'
        source_type=None,
        source_id=None,
        source_event=None,
        creator_membership_id=principal.membership_id,
        notes=payload.notes,
        version=1,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(entry)
    await session.flush()

    for idx, ln in enumerate(payload.lines, start=1):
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

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.journal.created",
        resource_type="fin_journal_entry",
        resource_id=entry.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "entry_number": entry.entry_number,
            "period_code": period.code,
            "currency": currency,
            "total_debit": str(total_debit),
            "source_module": entry.source_module,
            "status": entry.status,
        },
    )
    dto = await load_journal_detail(
        session, tenant_id=tenant_id, entry=entry, period_code=period.code
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=201,
        response_body=dto.model_dump(mode="json"),
    )
    return dto


async def update_journal_entry(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    entry_id: UUID,
    payload: JournalEntryUpdate,
    request: Request | None = None,
) -> JournalEntryDetailRead:
    """Update a draft journal entry header and/or replace lines (entry_number stays fixed)."""
    tenant_id = principal.active_organization_id
    settings_row = await get_finance_org_settings(session, tenant_id=tenant_id, for_share=True)
    if not settings_row.gl_functional_currency:
        raise ConflictError("Finance GL is not initialized.")
    currency = settings_row.gl_functional_currency

    fields_set = payload.model_fields_set
    new_period: FinFiscalPeriod | None = None
    if "posting_date" in fields_set and payload.posting_date is not None:
        new_period = await resolve_period_for_date(
            session, tenant_id=tenant_id, posting_date=payload.posting_date, for_share=True
        )

    if "lines" in fields_set and payload.lines is not None:
        _, new_debit, new_credit = await lock_and_validate_journal_lines(
            session,
            tenant_id=tenant_id,
            lines=payload.lines,
            functional_currency=currency,
            for_share=True,
        )
    else:
        new_debit = Decimal("0.00")
        new_credit = Decimal("0.00")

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
    if entry.status != JournalEntryStatus.DRAFT.value:
        raise AppError(
            "Only draft journal entries can be modified.",
            code="journal_not_draft",
            status_code=409,
        )
    from app.modules.inventory_gl.posting import assert_journal_mutable_by_generic_endpoint

    assert_journal_mutable_by_generic_endpoint(entry)
    if "lines" in fields_set and payload.lines is not None:
        from app.modules.inventory_gl.posting import assert_no_manual_posting_to_controlled_accounts

        await assert_no_manual_posting_to_controlled_accounts(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            account_ids=[ln.account_id for ln in payload.lines],
            source_module=entry.source_module,
        )
    if entry.version != payload.expected_version:
        raise ConflictError("Journal entry was modified concurrently. Reload and retry.")

    changed_fields: list[str] = []
    if new_period is not None and payload.posting_date is not None:
        entry.posting_date = payload.posting_date
        entry.fiscal_period_id = new_period.id
        changed_fields.append("posting_date")
    if "description" in fields_set and payload.description is not None:
        entry.description = payload.description
        changed_fields.append("description")
    if "reference" in fields_set:
        entry.reference = payload.reference
        changed_fields.append("reference")
    if "notes" in fields_set:
        entry.notes = payload.notes
        changed_fields.append("notes")

    if "lines" in fields_set and payload.lines is not None:
        existing_lines = list(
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
        for old_ln in existing_lines:
            await session.delete(old_ln)
        await session.flush()

        for idx, ln in enumerate(payload.lines, start=1):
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
        entry.total_debit = new_debit
        entry.total_credit = new_credit
        changed_fields.append("lines")

    entry.version += 1
    entry.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.journal.updated",
        resource_type="fin_journal_entry",
        resource_id=entry.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"entry_number": entry.entry_number, "changed_fields": changed_fields},
    )
    return await load_journal_detail(
        session,
        tenant_id=tenant_id,
        entry=entry,
        period_code=new_period.code if new_period is not None else None,
    )


async def delete_journal_entry(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    entry_id: UUID,
    expected_version: int,
    request: Request | None = None,
) -> None:
    """Soft-delete a draft journal entry."""
    tenant_id = principal.active_organization_id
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
    if entry.status != JournalEntryStatus.DRAFT.value:
        raise AppError(
            "Posted or reversed journal entries cannot be deleted.",
            code="journal_not_draft",
            status_code=409,
        )
    from app.modules.inventory_gl.posting import assert_journal_mutable_by_generic_endpoint

    assert_journal_mutable_by_generic_endpoint(entry)
    if entry.version != expected_version:
        raise ConflictError("Journal entry was modified concurrently. Reload and retry.")

    entry.deleted_at = datetime.now(UTC)
    entry.version += 1
    entry.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.journal.deleted",
        resource_type="fin_journal_entry",
        resource_id=entry.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"entry_number": entry.entry_number},
    )
