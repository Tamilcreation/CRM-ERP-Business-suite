"""Service layer for Finance initialization, settings snapshot, and Chart of Accounts."""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import Request
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.schemas import PaginatedMeta, PaginatedResponse
from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.common import escape_like_pattern
from app.modules.finance.coa_template import GENERIC_SMB_COA_TEMPLATE
from app.modules.finance.common import (
    acquire_coa_advisory_lock,
    compute_normal_balance,
    get_finance_org_settings,
    normalize_gl_currency_or_422,
    require_idempotency_key,
    require_permission_code,
    unprocessable_entity,
)
from app.modules.finance.models import (
    AccountType,
    FinAccount,
    FinFiscalYear,
    FinJournalEntry,
    FinJournalLine,
    JournalEntryStatus,
)
from app.modules.finance.periods_service import generate_fiscal_year_with_periods
from app.modules.finance.schemas import (
    AccountCreate,
    AccountRead,
    AccountUpdate,
    FinanceInitializeRequest,
    FinanceInitializeResponse,
    FinanceSettingsRead,
)

_POSTED_STATUSES = (JournalEntryStatus.POSTED.value, JournalEntryStatus.REVERSED.value)


async def _has_posted_journals(session: AsyncSession, *, tenant_id: UUID) -> bool:
    found = await session.scalar(
        select(FinJournalEntry.id)
        .where(
            FinJournalEntry.tenant_id == tenant_id,
            FinJournalEntry.status.in_(_POSTED_STATUSES),
        )
        .limit(1)
    )
    return found is not None


async def _has_fiscal_years(session: AsyncSession, *, tenant_id: UUID) -> bool:
    found = await session.scalar(
        select(FinFiscalYear.id).where(FinFiscalYear.tenant_id == tenant_id).limit(1)
    )
    return found is not None


async def get_finance_settings(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
) -> FinanceSettingsRead:
    """Return the active organization's finance & GL policy state."""
    tenant_id = principal.active_organization_id
    row = await get_finance_org_settings(session, tenant_id=tenant_id)
    return FinanceSettingsRead(
        gl_functional_currency=row.gl_functional_currency,
        gl_initialized_at=row.gl_initialized_at,
        gl_posting_enabled=row.gl_posting_enabled,
        allow_self_posting_journal=row.allow_self_posting_journal,
        fiscal_year_start_month=row.fiscal_year_start_month,
        accounting_basis=row.accounting_basis,
        has_fiscal_years=await _has_fiscal_years(session, tenant_id=tenant_id),
        has_posted_journals=await _has_posted_journals(session, tenant_id=tenant_id),
    )


async def initialize_finance(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: FinanceInitializeRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> FinanceInitializeResponse:
    """Explicitly opt in an organization to GL accounting (Decisions #3, #4, #7)."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)
    currency = normalize_gl_currency_or_422(payload.functional_currency)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="fin.org.init",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission_code(principal, "finance:accounts:manage")
        require_permission_code(principal, "finance:periods:manage")
        return FinanceInitializeResponse.model_validate(replay.body)

    settings_row = await get_finance_org_settings(session, tenant_id=tenant_id, for_update=True)
    if settings_row.gl_initialized_at is not None:
        raise ConflictError("Finance GL is already initialized for this organization.")

    if await _has_fiscal_years(session, tenant_id=tenant_id):
        raise ConflictError("Fiscal years already exist; initialize cannot overwrite them.")

    settings_row.gl_functional_currency = currency
    settings_row.fiscal_year_start_month = payload.fiscal_year_start_month
    settings_row.accounting_basis = "accrual"
    settings_row.gl_posting_enabled = True
    settings_row.gl_initialized_at = datetime.now(UTC)
    settings_row.updated_by = principal.user_id
    await session.flush()

    accounts_created = 0
    if payload.seed_coa_template:
        await acquire_coa_advisory_lock(session, tenant_id=tenant_id)
        existing_codes = set(
            (
                await session.execute(
                    select(func.lower(FinAccount.code)).where(
                        FinAccount.tenant_id == tenant_id,
                        FinAccount.deleted_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        by_code: dict[str, FinAccount] = {}
        if existing_codes:
            for existing in (
                await session.execute(
                    select(FinAccount).where(
                        FinAccount.tenant_id == tenant_id,
                        FinAccount.deleted_at.is_(None),
                    )
                )
            ).scalars():
                by_code[existing.code.lower()] = existing

        for spec in GENERIC_SMB_COA_TEMPLATE:
            if spec.code.lower() in by_code:
                continue
            parent_id = by_code[spec.parent_code.lower()].id if spec.parent_code else None
            normal_bal = compute_normal_balance(spec.account_type, is_contra=spec.is_contra)
            acct = FinAccount(
                tenant_id=tenant_id,
                parent_account_id=parent_id,
                code=spec.code,
                name=spec.name,
                account_type=spec.account_type.value,
                account_subtype=spec.account_subtype,
                normal_balance=normal_bal.value,
                is_contra=spec.is_contra,
                is_group=spec.is_group,
                is_system=spec.is_system,
                currency=None if spec.is_group else currency,
                description=spec.description,
                is_active=True,
                version=1,
                created_by=principal.user_id,
                updated_by=principal.user_id,
            )
            session.add(acct)
            await session.flush()
            by_code[spec.code.lower()] = acct
            accounts_created += 1

    fy, periods = await generate_fiscal_year_with_periods(
        session,
        tenant_id=tenant_id,
        start_year=payload.initial_fiscal_year_start_year,
        start_month=payload.fiscal_year_start_month,
        actor_user_id=principal.user_id,
    )

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.initialized",
        resource_type="organization_settings",
        resource_id=settings_row.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "currency": currency,
            "fiscal_year_start_month": payload.fiscal_year_start_month,
            "accounts_created": accounts_created,
            "fiscal_year_code": fy.code,
        },
    )

    result = FinanceInitializeResponse(
        settings=FinanceSettingsRead(
            gl_functional_currency=settings_row.gl_functional_currency,
            gl_initialized_at=settings_row.gl_initialized_at,
            gl_posting_enabled=settings_row.gl_posting_enabled,
            allow_self_posting_journal=settings_row.allow_self_posting_journal,
            fiscal_year_start_month=settings_row.fiscal_year_start_month,
            accounting_basis=settings_row.accounting_basis,
            has_fiscal_years=True,
            has_posted_journals=False,
        ),
        accounts_created=accounts_created,
        fiscal_year_id=fy.id,
        fiscal_year_code=fy.code,
        periods_created=len(periods),
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=result.model_dump(mode="json"),
    )
    return result


async def _account_or_descendants_have_postings(
    session: AsyncSession, *, tenant_id: UUID, account_id: UUID
) -> bool:
    """Return True if account or any non-deleted descendant has posted/reversed journal lines."""
    target_ids: set[UUID] = {account_id}
    frontier: set[UUID] = {account_id}
    while frontier:
        children = list(
            (
                await session.execute(
                    select(FinAccount.id).where(
                        FinAccount.tenant_id == tenant_id,
                        FinAccount.parent_account_id.in_(frontier),
                    )
                )
            )
            .scalars()
            .all()
        )
        new_ids = set(children) - target_ids
        target_ids.update(new_ids)
        frontier = new_ids

    found = await session.scalar(
        select(FinJournalLine.id)
        .join(
            FinJournalEntry,
            (FinJournalEntry.tenant_id == FinJournalLine.tenant_id)
            & (FinJournalEntry.id == FinJournalLine.journal_entry_id),
        )
        .where(
            FinJournalLine.tenant_id == tenant_id,
            FinJournalLine.account_id.in_(target_ids),
            FinJournalEntry.status.in_(_POSTED_STATUSES),
        )
        .limit(1)
    )
    return found is not None


async def _validate_parent_and_no_cycle(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    account_id: UUID | None,
    parent_id: UUID,
    account_type: AccountType,
) -> FinAccount:
    if account_id is not None and parent_id == account_id:
        raise unprocessable_entity("An account cannot be its own parent.")

    parent = (
        await session.execute(
            select(FinAccount).where(
                FinAccount.tenant_id == tenant_id,
                FinAccount.id == parent_id,
                FinAccount.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if parent is None:
        raise NotFoundError("Parent account not found.")
    if not parent.is_group:
        raise unprocessable_entity("Parent account must be a group account.")
    if parent.account_type != account_type.value:
        raise unprocessable_entity(
            f"Parent account type '{parent.account_type}' must match child type "
            f"'{account_type.value}'."
        )

    # Walk ancestor chain to guarantee cycle-free hierarchy.
    visited: set[UUID] = {account_id} if account_id is not None else set()
    cursor: UUID | None = parent.id
    while cursor is not None:
        if cursor in visited:
            raise ConflictError("Account reparenting would create a hierarchy cycle.")
        visited.add(cursor)
        cursor = await session.scalar(
            select(FinAccount.parent_account_id).where(
                FinAccount.tenant_id == tenant_id,
                FinAccount.id == cursor,
            )
        )
    return parent


async def _to_account_read(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    account: FinAccount,
    parent_map: dict[UUID, tuple[str, str]] | None = None,
    posted_ids: set[UUID] | None = None,
) -> AccountRead:
    await session.refresh(account, attribute_names=["updated_at"])
    p_code: str | None = None
    p_name: str | None = None
    if account.parent_account_id is not None:
        if parent_map is not None and account.parent_account_id in parent_map:
            p_code, p_name = parent_map[account.parent_account_id]
        else:
            p_row = (
                await session.execute(
                    select(FinAccount.code, FinAccount.name).where(
                        FinAccount.tenant_id == tenant_id,
                        FinAccount.id == account.parent_account_id,
                    )
                )
            ).first()
            if p_row is not None:
                p_code, p_name = str(p_row[0]), str(p_row[1])

    has_postings = (
        (account.id in posted_ids)
        if posted_ids is not None
        else await _account_or_descendants_have_postings(
            session, tenant_id=tenant_id, account_id=account.id
        )
    )
    return AccountRead(
        id=account.id,
        code=account.code,
        name=account.name,
        account_type=AccountType(account.account_type),
        account_subtype=account.account_subtype,
        normal_balance=compute_normal_balance(
            AccountType(account.account_type), is_contra=account.is_contra
        ),
        is_contra=account.is_contra,
        is_group=account.is_group,
        is_system=account.is_system,
        parent_account_id=account.parent_account_id,
        parent_account_code=p_code,
        parent_account_name=p_name,
        currency=account.currency,
        description=account.description,
        is_active=account.is_active,
        has_postings=has_postings,
        version=account.version,
        created_at=account.created_at,
        updated_at=account.updated_at,
    )


async def list_accounts(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    account_type: AccountType | None = None,
    is_active: bool | None = None,
    is_group: bool | None = None,
    currency: str | None = None,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> PaginatedResponse[AccountRead]:
    """List tenant Chart of Accounts rows ordered by account code."""
    tenant_id = principal.active_organization_id
    filters = [FinAccount.tenant_id == tenant_id, FinAccount.deleted_at.is_(None)]
    if account_type is not None:
        filters.append(FinAccount.account_type == account_type.value)
    if is_active is not None:
        filters.append(FinAccount.is_active.is_(is_active))
    if is_group is not None:
        filters.append(FinAccount.is_group.is_(is_group))
    if currency is not None:
        filters.append(FinAccount.currency == currency.strip().upper())
    if q and q.strip():
        pattern = f"%{escape_like_pattern(q.strip()[:200])}%"
        filters.append(
            or_(
                FinAccount.code.ilike(pattern, escape="\\"),
                FinAccount.name.ilike(pattern, escape="\\"),
            )
        )

    total = int(
        (await session.execute(select(func.count(FinAccount.id)).where(*filters))).scalar_one()
    )
    rows = list(
        (
            await session.execute(
                select(FinAccount)
                .where(*filters)
                .order_by(FinAccount.code.asc(), FinAccount.id.asc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )

    parent_ids = {r.parent_account_id for r in rows if r.parent_account_id is not None}
    parent_map: dict[UUID, tuple[str, str]] = {}
    if parent_ids:
        for pid, pcode, pname in (
            await session.execute(
                select(FinAccount.id, FinAccount.code, FinAccount.name).where(
                    FinAccount.tenant_id == tenant_id,
                    FinAccount.id.in_(parent_ids),
                )
            )
        ).all():
            parent_map[pid] = (str(pcode), str(pname))

    posted_ids: set[UUID] = set()
    if rows:
        posted_ids = set(
            (
                await session.execute(
                    select(FinJournalLine.account_id)
                    .join(
                        FinJournalEntry,
                        (FinJournalEntry.tenant_id == FinJournalLine.tenant_id)
                        & (FinJournalEntry.id == FinJournalLine.journal_entry_id),
                    )
                    .where(
                        FinJournalLine.tenant_id == tenant_id,
                        FinJournalLine.account_id.in_([r.id for r in rows]),
                        FinJournalEntry.status.in_(_POSTED_STATUSES),
                    )
                    .distinct()
                )
            )
            .scalars()
            .all()
        )

    items = [
        await _to_account_read(
            session, tenant_id=tenant_id, account=row, parent_map=parent_map, posted_ids=posted_ids
        )
        for row in rows
    ]
    return PaginatedResponse[AccountRead](
        items=items, meta=PaginatedMeta(total=total, limit=limit, offset=offset)
    )


async def get_account(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    account_id: UUID,
) -> AccountRead:
    """Return a single active Chart of Accounts record."""
    tenant_id = principal.active_organization_id
    account = (
        await session.execute(
            select(FinAccount).where(
                FinAccount.tenant_id == tenant_id,
                FinAccount.id == account_id,
                FinAccount.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if account is None:
        raise NotFoundError("Account not found.")
    return await _to_account_read(session, tenant_id=tenant_id, account=account)


async def create_account(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: AccountCreate,
    idempotency_key: str | None,
    request: Request | None = None,
) -> AccountRead:
    """Create a new Chart of Accounts entry validating currency and hierarchy rules."""
    tenant_id = principal.active_organization_id
    raw_key = require_idempotency_key(idempotency_key)

    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="fin.acct.create",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        require_permission_code(principal, "finance:accounts:manage")
        return AccountRead.model_validate(replay.body)

    settings_row = await get_finance_org_settings(session, tenant_id=tenant_id, for_share=True)
    account_currency: str | None = None
    if payload.currency is not None:
        account_currency = normalize_gl_currency_or_422(payload.currency)
        if (
            settings_row.gl_functional_currency is not None
            and account_currency != settings_row.gl_functional_currency
        ):
            raise unprocessable_entity(
                f"Account currency '{account_currency}' must match organization functional "
                f"currency '{settings_row.gl_functional_currency}'."
            )
    elif not payload.is_group and settings_row.gl_functional_currency is not None:
        account_currency = settings_row.gl_functional_currency

    await acquire_coa_advisory_lock(session, tenant_id=tenant_id)
    if payload.parent_account_id is not None:
        await _validate_parent_and_no_cycle(
            session,
            tenant_id=tenant_id,
            account_id=None,
            parent_id=payload.parent_account_id,
            account_type=payload.account_type,
        )

    dup = await session.scalar(
        select(FinAccount.id).where(
            FinAccount.tenant_id == tenant_id,
            func.lower(FinAccount.code) == payload.code.lower(),
            FinAccount.deleted_at.is_(None),
        )
    )
    if dup is not None:
        raise ConflictError(f"Account code '{payload.code}' already exists.")

    normal_bal = compute_normal_balance(payload.account_type, is_contra=payload.is_contra)
    account = FinAccount(
        tenant_id=tenant_id,
        parent_account_id=payload.parent_account_id,
        code=payload.code,
        name=payload.name,
        account_type=payload.account_type.value,
        account_subtype=payload.account_subtype,
        normal_balance=normal_bal.value,
        is_contra=payload.is_contra,
        is_group=payload.is_group,
        is_system=False,
        currency=account_currency,
        description=payload.description,
        is_active=payload.is_active,
        version=1,
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(account)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(f"Account code '{payload.code}' already exists.") from exc

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.account.created",
        resource_type="fin_account",
        resource_id=account.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "account_code": account.code,
            "account_type": account.account_type,
            "is_group": account.is_group,
        },
    )
    dto = await _to_account_read(session, tenant_id=tenant_id, account=account, posted_ids=set())
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=201,
        response_body=dto.model_dump(mode="json"),
    )
    return dto


async def update_account(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    account_id: UUID,
    payload: AccountUpdate,
    request: Request | None = None,
) -> AccountRead:
    """Update a GL account while protecting hierarchy invariants and posted classifications."""
    tenant_id = principal.active_organization_id
    settings_row = await get_finance_org_settings(session, tenant_id=tenant_id, for_share=True)
    await acquire_coa_advisory_lock(session, tenant_id=tenant_id)

    account = (
        await session.execute(
            select(FinAccount)
            .where(
                FinAccount.tenant_id == tenant_id,
                FinAccount.id == account_id,
                FinAccount.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if account is None:
        raise NotFoundError("Account not found.")
    if account.version != payload.expected_version:
        raise ConflictError("Account was modified concurrently. Reload and retry.")

    fields_set = payload.model_fields_set
    has_postings = await _account_or_descendants_have_postings(
        session, tenant_id=tenant_id, account_id=account.id
    )

    new_type = AccountType(account.account_type)
    new_is_contra = account.is_contra
    new_is_group = account.is_group
    new_currency = account.currency
    new_parent_id = account.parent_account_id

    classification_changed = False
    if "account_type" in fields_set and payload.account_type is not None:
        if payload.account_type.value != account.account_type:
            classification_changed = True
            new_type = payload.account_type
    if "is_contra" in fields_set and payload.is_contra is not None:
        if payload.is_contra != account.is_contra:
            classification_changed = True
            new_is_contra = payload.is_contra
    if "is_group" in fields_set and payload.is_group is not None:
        if payload.is_group != account.is_group:
            classification_changed = True
            new_is_group = payload.is_group
    if "currency" in fields_set:
        resolved_curr = (
            normalize_gl_currency_or_422(payload.currency) if payload.currency else None
        )
        if resolved_curr != account.currency:
            if (
                resolved_curr is not None
                and settings_row.gl_functional_currency is not None
                and resolved_curr != settings_row.gl_functional_currency
            ):
                raise unprocessable_entity(
                    f"Account currency '{resolved_curr}' must match organization functional "
                    f"currency '{settings_row.gl_functional_currency}'."
                )
            classification_changed = True
            new_currency = resolved_curr

    if classification_changed and has_postings:
        raise AppError(
            "Account classification cannot be modified after posted journals exist.",
            code="account_has_postings",
            status_code=409,
        )
    if classification_changed and account.is_system:
        raise ConflictError("System account classification cannot be modified.")

    # Cannot change account_type of a group that has children with different type
    if new_type.value != account.account_type:
        child_exists = await session.scalar(
            select(FinAccount.id)
            .where(
                FinAccount.tenant_id == tenant_id,
                FinAccount.parent_account_id == account.id,
                FinAccount.deleted_at.is_(None),
            )
            .limit(1)
        )
        if child_exists is not None:
            raise ConflictError("Cannot change account_type of a group account with children.")

    # Cannot turn group with children into leaf
    if not new_is_group and account.is_group:
        child_exists = await session.scalar(
            select(FinAccount.id)
            .where(
                FinAccount.tenant_id == tenant_id,
                FinAccount.parent_account_id == account.id,
                FinAccount.deleted_at.is_(None),
            )
            .limit(1)
        )
        if child_exists is not None:
            raise ConflictError("Cannot convert a group account with child accounts into a leaf.")

    if "parent_account_id" in fields_set:
        new_parent_id = payload.parent_account_id

    if new_parent_id is not None:
        await _validate_parent_and_no_cycle(
            session,
            tenant_id=tenant_id,
            account_id=account.id,
            parent_id=new_parent_id,
            account_type=new_type,
        )

    changed_fields: list[str] = []
    if "name" in fields_set and payload.name is not None:
        account.name = payload.name
        changed_fields.append("name")
    if "description" in fields_set:
        account.description = payload.description
        changed_fields.append("description")
    if "account_subtype" in fields_set:
        account.account_subtype = payload.account_subtype
        changed_fields.append("account_subtype")
    if "is_active" in fields_set and payload.is_active is not None:
        if not payload.is_active and account.is_system:
            raise ConflictError("System control accounts cannot be deactivated.")
        account.is_active = payload.is_active
        changed_fields.append("is_active")
    if new_parent_id != account.parent_account_id:
        account.parent_account_id = new_parent_id
        changed_fields.append("parent_account_id")
    if classification_changed:
        account.account_type = new_type.value
        account.is_contra = new_is_contra
        account.is_group = new_is_group
        account.normal_balance = compute_normal_balance(new_type, is_contra=new_is_contra).value
        account.currency = new_currency
        changed_fields.append("classification")

    account.version += 1
    account.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.account.updated",
        resource_type="fin_account",
        resource_id=account.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"account_code": account.code, "changed_fields": changed_fields},
    )
    return await _to_account_read(session, tenant_id=tenant_id, account=account)


async def delete_account(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    account_id: UUID,
    expected_version: int,
    request: Request | None = None,
) -> None:
    """Soft-delete an unused, non-system, childless Chart of Accounts record."""
    tenant_id = principal.active_organization_id
    await acquire_coa_advisory_lock(session, tenant_id=tenant_id)

    account = (
        await session.execute(
            select(FinAccount)
            .where(
                FinAccount.tenant_id == tenant_id,
                FinAccount.id == account_id,
                FinAccount.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if account is None:
        raise NotFoundError("Account not found.")
    if account.version != expected_version:
        raise ConflictError("Account was modified concurrently. Reload and retry.")
    if account.is_system:
        raise ConflictError("System accounts cannot be deleted.")

    child_exists = await session.scalar(
        select(FinAccount.id)
        .where(
            FinAccount.tenant_id == tenant_id,
            FinAccount.parent_account_id == account.id,
            FinAccount.deleted_at.is_(None),
        )
        .limit(1)
    )
    if child_exists is not None:
        raise ConflictError("Cannot delete a group account with active child accounts.")

    line_exists = await session.scalar(
        select(FinJournalLine.id)
        .join(
            FinJournalEntry,
            (FinJournalEntry.tenant_id == FinJournalLine.tenant_id)
            & (FinJournalEntry.id == FinJournalLine.journal_entry_id),
        )
        .where(
            FinJournalLine.tenant_id == tenant_id,
            FinJournalLine.account_id == account.id,
            FinJournalEntry.deleted_at.is_(None),
        )
        .limit(1)
    )
    if line_exists is not None:
        raise AppError(
            "Cannot delete an account referenced by journal entries.",
            code="account_in_use",
            status_code=409,
        )

    account.deleted_at = datetime.now(UTC)
    account.is_active = False
    account.version += 1
    account.updated_by = principal.user_id
    await session.flush()

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.account.deleted",
        resource_type="fin_account",
        resource_id=account.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"account_code": account.code},
    )
