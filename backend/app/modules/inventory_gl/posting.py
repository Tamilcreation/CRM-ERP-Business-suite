"""Shared Inventory-to-GL account resolution, delta math, and atomic posting helpers (A1-A7)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, ConflictError
from app.modules.finance.models import (
    AccountType,
    FinAccount,
    FinJournalEntry,
    JournalSourceModule,
    PartnerType,
)
from app.modules.finance.posting_service import post_system_journal_entry
from app.modules.finance.schemas import JournalLineInput
from app.modules.inventory.models import StockMovementType
from app.modules.organizations.models import OrganizationSetting

ZERO = Decimal("0.00")
MONEY_QUANT = Decimal("0.01")

CONTROLLED_INVENTORY_SUBTYPES: tuple[str, ...] = (
    "inventory",
    "inventory_in_transit",
    "grni",
)

STOCK_SYSTEM_SOURCE_TYPES: frozenset[str] = frozenset(
    {
        "stock_adjustment",
        "stock_transfer",
        "goods_receipt",
        "grn_reversal",
        "inventory_gl_cutover",
    }
)

_OVERRIDE_FIELDS: dict[str, str] = {
    "inventory": "inventory_account_id",
    "inventory_in_transit": "inventory_in_transit_account_id",
    "inventory_adjustment": "inventory_adjustment_account_id",
    "grni": "grni_account_id",
    "purchase_price_variance": "ppv_account_id",
    "opening_balance_equity": "opening_balance_equity_account_id",
    "round_off_income": "round_off_income_account_id",
    "round_off_expense": "round_off_expense_account_id",
}


def round2(value: Decimal) -> Decimal:
    """Round a Decimal to 2 places using ROUND_HALF_UP."""
    return Decimal(value).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def compute_value_delta(
    *,
    qty_before: Decimal,
    wac_before: Decimal | None,
    qty_after: Decimal,
    wac_after: Decimal | None,
) -> Decimal:
    """Exact A5 delta: round2(qty_after * wac_after) - round2(qty_before * wac_before)."""
    val_before = (
        round2(qty_before * wac_before)
        if qty_before > Decimal("0") and wac_before is not None
        else ZERO
    )
    val_after = (
        round2(qty_after * wac_after)
        if qty_after > Decimal("0") and wac_after is not None
        else ZERO
    )
    return round2(val_after - val_before)


def org_today(settings_row: OrganizationSetting, now_utc: datetime | None = None) -> date:
    """Return current date in organization's configured IANA timezone (A3; defaults to UTC)."""
    ts = now_utc or datetime.now(UTC)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    tz_name = (settings_row.timezone or "UTC").strip() or "UTC"
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo("UTC")
    return ts.astimezone(tz).date()


def _validate_acct(
    acct: FinAccount | None,
    *,
    subtype: str,
    expected_type: str,
) -> FinAccount:
    if acct is None or acct.deleted_at is not None:
        raise AppError(
            f"Required GL system account '{subtype}' is missing. Run backfill or set override.",
            code="invalid_account_mapping",
            status_code=409,
        )
    if not acct.is_active:
        raise AppError(
            f"Mapped GL account '{acct.code}' ({subtype}) is inactive.",
            code="invalid_account_mapping",
            status_code=409,
        )
    if acct.is_group:
        raise AppError(
            f"Mapped GL account '{acct.code}' ({subtype}) is a group account.",
            code="invalid_account_mapping",
            status_code=409,
        )
    if acct.account_type != expected_type:
        raise AppError(
            f"Mapped GL account '{acct.code}' ({subtype}) has type '{acct.account_type}', "
            f"expected '{expected_type}'.",
            code="invalid_account_mapping",
            status_code=409,
        )
    return acct


async def resolve_inv_gl_account(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting,
    subtype: str,
    expected_type: str,
    for_share: bool = True,
) -> FinAccount:
    """Resolve system account by org override UUID first, else unique `account_subtype`."""
    override_field = _OVERRIDE_FIELDS.get(subtype)
    override_id: UUID | None = (
        getattr(settings_row, override_field, None) if override_field else None
    )
    stmt = select(FinAccount).where(
        FinAccount.tenant_id == tenant_id,
        FinAccount.deleted_at.is_(None),
    )
    if override_id is not None:
        stmt = stmt.where(FinAccount.id == override_id)
    else:
        stmt = stmt.where(FinAccount.account_subtype == subtype)
    if for_share and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(read=True)
    rows = list((await session.execute(stmt)).scalars().all())
    if len(rows) > 1:
        raise AppError(
            f"Multiple GL accounts match subtype '{subtype}'. Configure an explicit override.",
            code="invalid_account_mapping",
            status_code=409,
        )
    return _validate_acct(rows[0] if rows else None, subtype=subtype, expected_type=expected_type)


async def get_controlled_inventory_account_ids(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting,
) -> set[UUID]:
    """Return UUIDs of controlled 1300/1310/2150 accounts blocked from manual JEs (A7)."""
    ids: set[UUID] = set()
    for subtype in CONTROLLED_INVENTORY_SUBTYPES:
        override_field = _OVERRIDE_FIELDS[subtype]
        override_id: UUID | None = getattr(settings_row, override_field, None)
        if override_id is not None:
            ids.add(override_id)
        else:
            found = list(
                (
                    await session.execute(
                        select(FinAccount.id).where(
                            FinAccount.tenant_id == tenant_id,
                            FinAccount.account_subtype == subtype,
                            FinAccount.deleted_at.is_(None),
                        )
                    )
                )
                .scalars()
                .all()
            )
            ids.update(found)
    return ids


async def get_controlled_advance_account_ids(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting,
) -> set[UUID]:
    """Return UUIDs of controlled 2410 customer_advances accounts blocked from manual JEs."""
    override_id: UUID | None = settings_row.receipts_default_advance_account_id
    if override_id is not None:
        return {override_id}
    found = list(
        (
            await session.execute(
                select(FinAccount.id).where(
                    FinAccount.tenant_id == tenant_id,
                    FinAccount.account_subtype == "customer_advances",
                    FinAccount.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    return set(found)


async def get_controlled_supplier_advance_account_ids(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting,
) -> set[UUID]:
    """Return UUIDs of controlled 1410 supplier_advances accounts blocked from manual JEs."""
    override_id: UUID | None = settings_row.supplier_payments_default_advance_account_id
    if override_id is not None:
        return {override_id}
    found = list(
        (
            await session.execute(
                select(FinAccount.id).where(
                    FinAccount.tenant_id == tenant_id,
                    FinAccount.account_subtype == "supplier_advances",
                    FinAccount.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    return set(found)


async def assert_no_manual_posting_to_controlled_accounts(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting,
    account_ids: list[UUID],
    source_module: str,
) -> None:
    """Reject generic manual/opening_balance JE lines targeting controlled accounts."""
    if (
        not settings_row.inventory_gl_enabled
        and not settings_row.receipts_enabled
        and not settings_row.supplier_payments_enabled
    ):
        return
    if source_module not in (
        JournalSourceModule.MANUAL.value,
        JournalSourceModule.OPENING_BALANCE.value,
    ):
        return
    controlled: set[UUID] = set()
    if settings_row.inventory_gl_enabled:
        controlled.update(
            await get_controlled_inventory_account_ids(
                session, tenant_id=tenant_id, settings_row=settings_row
            )
        )
    if settings_row.receipts_enabled:
        controlled.update(
            await get_controlled_advance_account_ids(
                session, tenant_id=tenant_id, settings_row=settings_row
            )
        )
    if settings_row.supplier_payments_enabled:
        controlled.update(
            await get_controlled_supplier_advance_account_ids(
                session, tenant_id=tenant_id, settings_row=settings_row
            )
        )
    hit = controlled.intersection(account_ids)
    if hit:
        raise AppError(
            "Manual journal entries cannot post to controlled inventory, in-transit, GRNI, "
            "or customer/supplier advance accounts while the corresponding subledger posting "
            "is active.",
            code="controlled_account_manual_posting_blocked",
            status_code=409,
        )


def assert_journal_mutable_by_generic_endpoint(entry: FinJournalEntry) -> None:
    """Block generic edit/delete/reversal of system stock/GRN/cutover/AP journals (A7, B8)."""
    if (
        entry.source_module
        in (JournalSourceModule.INVENTORY.value, JournalSourceModule.PROCUREMENT.value)
        and entry.source_type in STOCK_SYSTEM_SOURCE_TYPES
    ):
        raise AppError(
            "System journal entries created by stock or procurement operations cannot be edited, "
            "deleted, or reversed through generic journal endpoints. Use the source operation.",
            code="system_journal_immutable",
            status_code=409,
        )
    if (
        entry.source_module == JournalSourceModule.AP.value
        and entry.source_type in ("ap_bill", "ap_debit_note", "ap_credit_note")
    ):
        raise AppError(
            "System journal entries created by AP bills or notes cannot be edited, deleted, or "
            "reversed through generic journal endpoints. Use AP void or debit/credit notes.",
            code="system_journal_immutable",
            status_code=409,
        )
    if entry.source_module == JournalSourceModule.PAYMENTS.value:
        raise AppError(
            "System journal entries created by payment or receipt operations cannot be edited, "
            "deleted, or reversed through generic journal endpoints. Use unapply or reverse.",
            code="system_journal_immutable",
            status_code=409,
        )


def require_inv_gl_preconditions(
    *,
    settings_row: OrganizationSetting,
    posting_date: date,
    currency: str | None,
) -> str:
    """Validate GL initialized, currency matches functional currency, date >= cutover."""
    if (
        settings_row.gl_initialized_at is None
        or not settings_row.gl_posting_enabled
        or not settings_row.gl_functional_currency
    ):
        raise ConflictError("Finance GL is not initialized or posting is disabled.")
    func_curr = settings_row.gl_functional_currency
    if currency is not None and currency != func_curr:
        raise AppError(
            f"Currency '{currency}' does not match GL functional currency '{func_curr}'.",
            code="currency_mismatch_functional_gl",
            status_code=409,
        )
    if (
        settings_row.inventory_gl_cutover_date is not None
        and posting_date < settings_row.inventory_gl_cutover_date
    ):
        raise AppError(
            f"Posting date {posting_date.isoformat()} is before inventory GL cutover date "
            f"{settings_row.inventory_gl_cutover_date.isoformat()}.",
            code="date_before_inventory_cutover",
            status_code=409,
        )
    return func_curr


def _append_rounding_line(
    lines: list[JournalLineInput],
    *,
    residual: Decimal,
    round_inc_id: UUID,
    round_exp_id: UUID,
    memo: str,
) -> None:
    """Balance rounding residual: >0 means Dr > Cr (needs Cr 4950); <0 needs Dr 5950."""
    if residual > ZERO:
        lines.append(
            JournalLineInput(
                account_id=round_inc_id,
                debit_amount=ZERO,
                credit_amount=residual,
                memo=memo,
            )
        )
    elif residual < ZERO:
        lines.append(
            JournalLineInput(
                account_id=round_exp_id,
                debit_amount=-residual,
                credit_amount=ZERO,
                memo=memo,
            )
        )


def _consolidate_account_lines(lines: list[JournalLineInput]) -> list[JournalLineInput]:
    """Ensure every line has a single positive side; drop zero lines."""
    out: list[JournalLineInput] = []
    for ln in lines:
        d = round2(ln.debit_amount)
        c = round2(ln.credit_amount)
        if d > ZERO and c == ZERO:
            out.append(ln.model_copy(update={"debit_amount": d, "credit_amount": ZERO}))
        elif c > ZERO and d == ZERO:
            out.append(ln.model_copy(update={"debit_amount": ZERO, "credit_amount": c}))
    return out


async def post_stock_adjustment_gl(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting,
    ledger_id: UUID,
    reference_number: str,
    movement_type: StockMovementType,
    value_delta: Decimal,
    posting_date: date,
    actor_membership_id: UUID,
    actor_user_id: UUID | None,
    description: str,
) -> UUID | None:
    """Post GL JE for opening_balance / adjustment_in / adjustment_out (skips zero delta)."""
    delta = round2(value_delta)
    if delta == ZERO:
        return None
    inv_acct = await resolve_inv_gl_account(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        subtype="inventory",
        expected_type=AccountType.ASSET.value,
    )
    if movement_type == StockMovementType.OPENING_BALANCE:
        offset_acct = await resolve_inv_gl_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="opening_balance_equity",
            expected_type=AccountType.EQUITY.value,
        )
    else:
        offset_acct = await resolve_inv_gl_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="inventory_adjustment",
            expected_type=AccountType.EXPENSE.value,
        )

    amt = abs(delta)
    if delta > ZERO:
        lines = [
            JournalLineInput(account_id=inv_acct.id, debit_amount=amt, credit_amount=ZERO),
            JournalLineInput(account_id=offset_acct.id, debit_amount=ZERO, credit_amount=amt),
        ]
    else:
        lines = [
            JournalLineInput(account_id=offset_acct.id, debit_amount=amt, credit_amount=ZERO),
            JournalLineInput(account_id=inv_acct.id, debit_amount=ZERO, credit_amount=amt),
        ]
    je = await post_system_journal_entry(
        session,
        tenant_id=tenant_id,
        source_module=JournalSourceModule.INVENTORY,
        source_type="stock_adjustment",
        source_id=ledger_id,
        source_event=movement_type.value,
        posting_date=posting_date,
        description=description[:500],
        reference=reference_number,
        lines=lines,
        actor_membership_id=actor_membership_id,
        actor_user_id=actor_user_id,
    )
    return je.id


async def post_transfer_gl(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting,
    transfer_id: UUID,
    transfer_number: str,
    source_event: str,
    inv_value_delta: Decimal,
    transit_value_amount: Decimal,
    posting_date: date,
    actor_membership_id: UUID,
    actor_user_id: UUID | None,
    description: str,
) -> UUID | None:
    """Post GL JE for transfer dispatch (`out`), receive (`in`), or cancel (`cancel_in`).

    `inv_value_delta` is the signed change to `1300 Inventory` (negative on dispatch,
    positive on receive/cancel). `transit_value_amount` is the positive snapshot amount
    moved into/out of `1310 Inventory in Transit`. Residual rounding goes to `4950`/`5950`.
    """
    inv_delta = round2(inv_value_delta)
    transit_amt = round2(transit_value_amount)
    if inv_delta == ZERO and transit_amt == ZERO:
        return None

    inv_acct = await resolve_inv_gl_account(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        subtype="inventory",
        expected_type=AccountType.ASSET.value,
    )
    tr_acct = await resolve_inv_gl_account(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        subtype="inventory_in_transit",
        expected_type=AccountType.ASSET.value,
    )

    lines: list[JournalLineInput] = []
    if inv_delta < ZERO:
        # Dispatch: Dr 1310 (transit_amt), Cr 1300 (abs(inv_delta))
        lines.append(
            JournalLineInput(account_id=tr_acct.id, debit_amount=transit_amt, credit_amount=ZERO)
        )
        lines.append(
            JournalLineInput(
                account_id=inv_acct.id, debit_amount=ZERO, credit_amount=abs(inv_delta)
            )
        )
        residual = round2(transit_amt - abs(inv_delta))
    else:
        # Receive / cancel: Dr 1300 (inv_delta), Cr 1310 (transit_amt)
        lines.append(
            JournalLineInput(account_id=inv_acct.id, debit_amount=inv_delta, credit_amount=ZERO)
        )
        lines.append(
            JournalLineInput(account_id=tr_acct.id, debit_amount=ZERO, credit_amount=transit_amt)
        )
        residual = round2(inv_delta - transit_amt)

    if residual != ZERO:
        r_inc = await resolve_inv_gl_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="round_off_income",
            expected_type=AccountType.REVENUE.value,
        )
        r_exp = await resolve_inv_gl_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="round_off_expense",
            expected_type=AccountType.EXPENSE.value,
        )
        _append_rounding_line(
            lines,
            residual=residual,
            round_inc_id=r_inc.id,
            round_exp_id=r_exp.id,
            memo="Transfer valuation rounding",
        )

    lines = _consolidate_account_lines(lines)
    if len(lines) < 2:
        return None
    je = await post_system_journal_entry(
        session,
        tenant_id=tenant_id,
        source_module=JournalSourceModule.INVENTORY,
        source_type="stock_transfer",
        source_id=transfer_id,
        source_event=source_event,
        posting_date=posting_date,
        description=description[:500],
        reference=transfer_number,
        lines=lines,
        actor_membership_id=actor_membership_id,
        actor_user_id=actor_user_id,
    )
    return je.id


async def post_grn_receipt_gl(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting,
    grn_id: UUID,
    grn_number: str,
    supplier_id: UUID,
    inv_value_delta: Decimal,
    grni_amount: Decimal,
    posting_date: date,
    actor_membership_id: UUID,
    actor_user_id: UUID | None,
    description: str,
) -> UUID | None:
    """Post GRN receipt JE: Dr 1300 (inv_value_delta), Cr 2150 GRNI (grni_amount), ± 4950/5950."""
    inv_amt = round2(inv_value_delta)
    grni_amt = round2(grni_amount)
    if inv_amt == ZERO and grni_amt == ZERO:
        return None

    inv_acct = await resolve_inv_gl_account(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        subtype="inventory",
        expected_type=AccountType.ASSET.value,
    )
    grni_acct = await resolve_inv_gl_account(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        subtype="grni",
        expected_type=AccountType.LIABILITY.value,
    )

    lines: list[JournalLineInput] = []
    if inv_amt > ZERO:
        lines.append(
            JournalLineInput(account_id=inv_acct.id, debit_amount=inv_amt, credit_amount=ZERO)
        )
    if grni_amt > ZERO:
        lines.append(
            JournalLineInput(
                account_id=grni_acct.id,
                debit_amount=ZERO,
                credit_amount=grni_amt,
                partner_type=PartnerType.SUPPLIER,
                partner_id=supplier_id,
            )
        )
    residual = round2(inv_amt - grni_amt)
    if residual != ZERO:
        r_inc = await resolve_inv_gl_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="round_off_income",
            expected_type=AccountType.REVENUE.value,
        )
        r_exp = await resolve_inv_gl_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="round_off_expense",
            expected_type=AccountType.EXPENSE.value,
        )
        _append_rounding_line(
            lines,
            residual=residual,
            round_inc_id=r_inc.id,
            round_exp_id=r_exp.id,
            memo="GRN valuation rounding",
        )

    lines = _consolidate_account_lines(lines)
    if len(lines) < 2:
        return None
    je = await post_system_journal_entry(
        session,
        tenant_id=tenant_id,
        source_module=JournalSourceModule.PROCUREMENT,
        source_type="goods_receipt",
        source_id=grn_id,
        source_event="posted",
        posting_date=posting_date,
        description=description[:500],
        reference=grn_number,
        lines=lines,
        actor_membership_id=actor_membership_id,
        actor_user_id=actor_user_id,
    )
    return je.id


async def post_grn_rts_gl(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting,
    reversal_id: UUID,
    reversal_number: str,
    supplier_id: UUID,
    inv_credit_amount: Decimal,
    grni_debit_amount: Decimal,
    legacy_adj_debit_amount: Decimal,
    posting_date: date,
    actor_membership_id: UUID,
    actor_user_id: UUID | None,
    description: str,
) -> UUID | None:
    """Post RTS JE: Dr 2150 GRNI (commercial) / Dr 5600 (legacy unposted) ± 5150 PPV / Cr 1300.

    - Post-cutover & `opening_seeded` pre-cutover lines debit `2150 GRNI` at commercial cost.
    - `legacy_unposted` pre-cutover lines debit `5600 Inventory Adjustment` so `2150` is never
      debited without an opening balance.
    - Commercial vs valuation difference posts to `5150 Purchase Price Variance` (A5).
    """
    inv_cr = round2(inv_credit_amount)
    grni_dr = round2(grni_debit_amount)
    adj_dr = round2(legacy_adj_debit_amount)
    if inv_cr == ZERO and grni_dr == ZERO and adj_dr == ZERO:
        return None

    inv_acct = await resolve_inv_gl_account(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        subtype="inventory",
        expected_type=AccountType.ASSET.value,
    )
    lines: list[JournalLineInput] = []
    if grni_dr > ZERO:
        grni_acct = await resolve_inv_gl_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="grni",
            expected_type=AccountType.LIABILITY.value,
        )
        lines.append(
            JournalLineInput(
                account_id=grni_acct.id,
                debit_amount=grni_dr,
                credit_amount=ZERO,
                partner_type=PartnerType.SUPPLIER,
                partner_id=supplier_id,
            )
        )
    if adj_dr > ZERO:
        adj_acct = await resolve_inv_gl_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="inventory_adjustment",
            expected_type=AccountType.EXPENSE.value,
        )
        lines.append(
            JournalLineInput(
                account_id=adj_acct.id,
                debit_amount=adj_dr,
                credit_amount=ZERO,
                memo="RTS of legacy unposted pre-cutover GRN line",
            )
        )
    if inv_cr > ZERO:
        lines.append(
            JournalLineInput(account_id=inv_acct.id, debit_amount=ZERO, credit_amount=inv_cr)
        )

    # Difference goes to 5150 PPV: total_dr - total_cr
    diff = round2((grni_dr + adj_dr) - inv_cr)
    if diff != ZERO:
        ppv_acct = await resolve_inv_gl_account(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            subtype="purchase_price_variance",
            expected_type=AccountType.EXPENSE.value,
        )
        if diff > ZERO:
            # Dr > Cr => credit 5150 PPV (favorable)
            lines.append(
                JournalLineInput(
                    account_id=ppv_acct.id,
                    debit_amount=ZERO,
                    credit_amount=diff,
                    memo="RTS commercial vs WAC valuation variance",
                )
            )
        else:
            # Cr > Dr => debit 5150 PPV (unfavorable)
            lines.append(
                JournalLineInput(
                    account_id=ppv_acct.id,
                    debit_amount=-diff,
                    credit_amount=ZERO,
                    memo="RTS commercial vs WAC valuation variance",
                )
            )

    lines = _consolidate_account_lines(lines)
    if len(lines) < 2:
        return None
    je = await post_system_journal_entry(
        session,
        tenant_id=tenant_id,
        source_module=JournalSourceModule.PROCUREMENT,
        source_type="grn_reversal",
        source_id=reversal_id,
        source_event="posted",
        posting_date=posting_date,
        description=description[:500],
        reference=reversal_number,
        lines=lines,
        actor_membership_id=actor_membership_id,
        actor_user_id=actor_user_id,
    )
    return je.id
