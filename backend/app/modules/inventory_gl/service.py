"""Service layer for Phase 3D-2a Inventory-to-GL cutover preview, activation, and tie-out."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, BadRequestError, ForbiddenError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.finance.models import (
    AccountType,
    FinAccount,
    FinJournalEntry,
    FinJournalLine,
    JournalEntryStatus,
    JournalSourceModule,
)
from app.modules.finance.posting_service import post_system_journal_entry
from app.modules.finance.schemas import JournalLineInput
from app.modules.inventory.models import (
    InvStockBalance,
    InvStockLedger,
    InvStockTransfer,
    InvStockTransferLine,
    StockMovementType,
    TransferStatus,
    WacStatus,
)
from app.modules.inventory_gl.models import (
    InvGlInTransitSnapshot,
    InvGlOpeningGrnLine,
    InvGlOpeningSnapshot,
    OpeningGrnLineStatus,
)
from app.modules.inventory_gl.posting import (
    ZERO,
    org_today,
    resolve_inv_gl_account,
    round2,
)
from app.modules.inventory_gl.schemas import (
    AccountBalanceDeltaRead,
    CutoverBlockerRead,
    IncompleteBalanceItemRead,
    InventoryControlReconciliationRead,
    InventoryGlActivateRequest,
    InventoryGlActivateResultRead,
    InventoryGlCutoverPreviewRead,
    OpeningGrnLineInput,
    PreCutoverGrnLineRead,
)
from app.modules.organizations.models import OrganizationSetting
from app.modules.procurement.models import (
    GoodsReceiptStatus,
    ProcGoodsReceipt,
    ProcGoodsReceiptLine,
    ProcPurchaseOrder,
)


def _require_perm(principal: TenantPrincipalContext, code: str) -> None:
    if code not in principal.permissions:
        raise ForbiddenError(f"Missing required permission '{code}'.")


def _require_idem_key(raw: str | None) -> str:
    if not raw or not raw.strip():
        raise BadRequestError("Idempotency-Key header is required.")
    return raw.strip()


async def _load_org_settings(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    for_update: bool = False,
) -> OrganizationSetting:
    stmt = select(OrganizationSetting).where(OrganizationSetting.tenant_id == tenant_id)
    if for_update and session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise AppError(
            "Organization settings not found.", code="org_settings_missing", status_code=409
        )
    return row


async def _gl_net_balance(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    account_id: UUID,
    as_of_date: date,
    credit_normal: bool = False,
) -> tuple[Decimal, Decimal, Decimal]:
    """Return `(total_balance, system_posted, manual_or_other)` on posted/reversed JEs."""
    expr = (
        (FinJournalLine.credit_amount - FinJournalLine.debit_amount)
        if credit_normal
        else (FinJournalLine.debit_amount - FinJournalLine.credit_amount)
    )
    rows = (
        await session.execute(
            select(FinJournalEntry.source_module, func.coalesce(func.sum(expr), ZERO))
            .join(
                FinJournalEntry,
                (FinJournalEntry.tenant_id == FinJournalLine.tenant_id)
                & (FinJournalEntry.id == FinJournalLine.journal_entry_id),
            )
            .where(
                FinJournalLine.tenant_id == tenant_id,
                FinJournalLine.account_id == account_id,
                FinJournalEntry.deleted_at.is_(None),
                FinJournalEntry.status.in_(
                    (JournalEntryStatus.POSTED.value, JournalEntryStatus.REVERSED.value)
                ),
                FinJournalEntry.posting_date <= as_of_date,
            )
            .group_by(FinJournalEntry.source_module)
        )
    ).all()
    sys_total = ZERO
    other_total = ZERO
    for src_mod, amt in rows:
        d_amt = Decimal(amt or ZERO)
        if src_mod in (
            JournalSourceModule.INVENTORY.value,
            JournalSourceModule.PROCUREMENT.value,
        ):
            sys_total += d_amt
        else:
            other_total += d_amt
    sys_total = round2(sys_total)
    other_total = round2(other_total)
    return round2(sys_total + other_total), sys_total, other_total


async def _build_cutover_state(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    settings_row: OrganizationSetting,
    cutover_date: date,
    selected_grn_lines: dict[UUID, OpeningGrnLineInput] | None = None,
) -> tuple[
    InventoryGlCutoverPreviewRead,
    list[InvStockBalance],
    list[tuple[InvStockTransfer, InvStockTransferLine]],
    list[tuple[ProcGoodsReceipt, ProcGoodsReceiptLine, str]],
    dict[str, FinAccount],
]:
    """Compute live cutover preview, blockers, and snapshot source rows (never cached)."""
    blockers: list[CutoverBlockerRead] = []
    func_curr = settings_row.gl_functional_currency
    if (
        settings_row.gl_initialized_at is None
        or not settings_row.gl_posting_enabled
        or not func_curr
    ):
        blockers.append(
            CutoverBlockerRead(
                code="gl_not_initialized",
                message="Finance GL must be initialized and enabled before inventory cutover.",
            )
        )

    if settings_row.allow_negative_stock:
        blockers.append(
            CutoverBlockerRead(
                code="negative_stock_enabled",
                message="Disable allow_negative_stock before activating inventory GL posting.",
            )
        )

    # Resolve required system accounts (never editable code)
    resolved_accts: dict[str, FinAccount] = {}
    if func_curr is not None:
        for subtype, exp_type in (
            ("inventory", AccountType.ASSET.value),
            ("inventory_in_transit", AccountType.ASSET.value),
            ("inventory_adjustment", AccountType.EXPENSE.value),
            ("grni", AccountType.LIABILITY.value),
            ("purchase_price_variance", AccountType.EXPENSE.value),
            ("opening_balance_equity", AccountType.EQUITY.value),
        ):
            try:
                resolved_accts[subtype] = await resolve_inv_gl_account(
                    session,
                    tenant_id=tenant_id,
                    settings_row=settings_row,
                    subtype=subtype,
                    expected_type=exp_type,
                )
            except AppError as exc:
                blockers.append(
                    CutoverBlockerRead(code="invalid_account_mapping", message=exc.message)
                )

    # Load all stock balances
    all_balances = list(
        (
            await session.execute(
                select(InvStockBalance)
                .where(InvStockBalance.tenant_id == tenant_id)
                .order_by(InvStockBalance.warehouse_id.asc(), InvStockBalance.product_id.asc())
            )
        )
        .scalars()
        .all()
    )
    positive_valid: list[InvStockBalance] = []
    target_1300 = ZERO
    for bal in all_balances:
        if bal.on_hand_qty < Decimal("0.0000"):
            blockers.append(
                CutoverBlockerRead(
                    code="negative_balance_exists",
                    message=f"Negative on-hand quantity ({bal.on_hand_qty}) exists.",
                    details={
                        "warehouse_id": str(bal.warehouse_id),
                        "product_id": str(bal.product_id),
                    },
                )
            )
        elif bal.on_hand_qty > Decimal("0.0000"):
            if bal.wac_status != WacStatus.VALID.value or bal.wac_unit_cost is None:
                blockers.append(
                    CutoverBlockerRead(
                        code="incomplete_wac_exists",
                        message=f"Positive balance has '{bal.wac_status}' WAC status.",
                        details={
                            "warehouse_id": str(bal.warehouse_id),
                            "product_id": str(bal.product_id),
                            "on_hand_qty": str(bal.on_hand_qty),
                            "wac_status": bal.wac_status,
                        },
                    )
                )
            elif func_curr is not None and bal.cost_currency != func_curr:
                blockers.append(
                    CutoverBlockerRead(
                        code="currency_mismatch_functional_gl",
                        message=f"Stock currency '{bal.cost_currency}' != '{func_curr}'.",
                        details={
                            "warehouse_id": str(bal.warehouse_id),
                            "product_id": str(bal.product_id),
                        },
                    )
                )
            else:
                positive_valid.append(bal)
                target_1300 = round2(target_1300 + round2(bal.on_hand_qty * bal.wac_unit_cost))

    # Load all in-transit transfer lines
    in_transit_rows = list(
        (
            await session.execute(
                select(InvStockTransfer, InvStockTransferLine)
                .join(
                    InvStockTransferLine,
                    (InvStockTransferLine.tenant_id == InvStockTransfer.tenant_id)
                    & (InvStockTransferLine.transfer_id == InvStockTransfer.id),
                )
                .where(
                    InvStockTransfer.tenant_id == tenant_id,
                    InvStockTransfer.deleted_at.is_(None),
                    InvStockTransfer.status == TransferStatus.IN_TRANSIT.value,
                )
                .order_by(InvStockTransfer.id.asc(), InvStockTransferLine.line_number.asc())
            )
        ).all()
    )
    target_1310 = ZERO
    valid_in_transit: list[tuple[InvStockTransfer, InvStockTransferLine]] = []
    for trf, ln in in_transit_rows:
        if ln.unit_cost is None or ln.currency is None:
            blockers.append(
                CutoverBlockerRead(
                    code="in_transit_missing_cost",
                    message=f"In-transit transfer {trf.transfer_number} has line without cost.",
                    details={"transfer_id": str(trf.id), "transfer_line_id": str(ln.id)},
                )
            )
        elif func_curr is not None and ln.currency != func_curr:
            blockers.append(
                CutoverBlockerRead(
                    code="currency_mismatch_functional_gl",
                    message=(
                        f"In-transit transfer {trf.transfer_number} currency "
                        f"'{ln.currency}' != '{func_curr}'."
                    ),
                    details={"transfer_id": str(trf.id)},
                )
            )
        else:
            valid_in_transit.append((trf, ln))
            target_1310 = round2(target_1310 + round2(ln.quantity * ln.unit_cost))

    # Load all posted pre-cutover GRN lines with net_received_qty > 0
    grn_rows = list(
        (
            await session.execute(
                select(ProcGoodsReceipt, ProcGoodsReceiptLine, ProcPurchaseOrder.po_number)
                .join(
                    ProcGoodsReceiptLine,
                    (ProcGoodsReceiptLine.tenant_id == ProcGoodsReceipt.tenant_id)
                    & (ProcGoodsReceiptLine.goods_receipt_id == ProcGoodsReceipt.id),
                )
                .join(
                    ProcPurchaseOrder,
                    (ProcPurchaseOrder.tenant_id == ProcGoodsReceipt.tenant_id)
                    & (ProcPurchaseOrder.id == ProcGoodsReceipt.purchase_order_id),
                )
                .where(
                    ProcGoodsReceipt.tenant_id == tenant_id,
                    ProcGoodsReceipt.deleted_at.is_(None),
                    ProcGoodsReceipt.status == GoodsReceiptStatus.POSTED.value,
                    ProcGoodsReceiptLine.quantity_received > ProcGoodsReceiptLine.returned_qty,
                )
                .order_by(ProcGoodsReceipt.id.asc(), ProcGoodsReceiptLine.line_number.asc())
            )
        ).all()
    )
    grn_line_reads: list[PreCutoverGrnLineRead] = []
    target_2150 = ZERO
    for grn, gl, po_number in grn_rows:
        net_qty = gl.quantity_received - gl.returned_qty
        if func_curr is not None and gl.currency != func_curr:
            blockers.append(
                CutoverBlockerRead(
                    code="currency_mismatch_functional_gl",
                    message=f"Open GRN {grn.grn_number} currency '{gl.currency}' != '{func_curr}'.",
                    details={"grn_id": str(grn.id), "grn_line_id": str(gl.id)},
                )
            )
        line_val = round2(net_qty * gl.unit_cost)
        grn_line_reads.append(
            PreCutoverGrnLineRead(
                grn_id=grn.id,
                grn_number=grn.grn_number,
                grn_line_id=gl.id,
                po_number=str(po_number),
                sku=gl.sku_snapshot,
                net_received_qty=net_qty,
                unit_cost=gl.unit_cost,
                currency=gl.currency,
                line_value=line_val,
            )
        )
        if selected_grn_lines is not None and gl.id in selected_grn_lines:
            sel = selected_grn_lines[gl.id]
            target_2150 = round2(target_2150 + round2(sel.quantity * sel.unit_cost))

    # Current GL balances & future-dated journal check (1300, 1310, 2150)
    accounts_out: dict[str, AccountBalanceDeltaRead] = {}
    future_ids: list[UUID] = []
    ctrl_ids: list[UUID] = []
    if all(k in resolved_accts for k in ("inventory", "inventory_in_transit", "grni")):
        inv_a = resolved_accts["inventory"]
        tr_a = resolved_accts["inventory_in_transit"]
        grni_a = resolved_accts["grni"]
        ctrl_ids = [inv_a.id, tr_a.id, grni_a.id]

        cur_1300, _, _ = await _gl_net_balance(
            session, tenant_id=tenant_id, account_id=inv_a.id, as_of_date=cutover_date
        )
        cur_1310, _, _ = await _gl_net_balance(
            session, tenant_id=tenant_id, account_id=tr_a.id, as_of_date=cutover_date
        )
        cur_2150, _, _ = await _gl_net_balance(
            session,
            tenant_id=tenant_id,
            account_id=grni_a.id,
            as_of_date=cutover_date,
            credit_normal=True,
        )
        accounts_out["inventory"] = AccountBalanceDeltaRead(
            account_id=inv_a.id,
            account_code=inv_a.code,
            account_name=inv_a.name,
            current_gl_balance=cur_1300,
            target_value=target_1300,
            delta_amount=round2(target_1300 - cur_1300),
        )
        accounts_out["inventory_in_transit"] = AccountBalanceDeltaRead(
            account_id=tr_a.id,
            account_code=tr_a.code,
            account_name=tr_a.name,
            current_gl_balance=cur_1310,
            target_value=target_1310,
            delta_amount=round2(target_1310 - cur_1310),
        )
        accounts_out["grni"] = AccountBalanceDeltaRead(
            account_id=grni_a.id,
            account_code=grni_a.code,
            account_name=grni_a.name,
            current_gl_balance=cur_2150,
            target_value=target_2150,
            delta_amount=round2(target_2150 - cur_2150),
        )

        future_ids = list(
            (
                await session.execute(
                    select(FinJournalEntry.id)
                    .join(
                        FinJournalLine,
                        (FinJournalLine.tenant_id == FinJournalEntry.tenant_id)
                        & (FinJournalLine.journal_entry_id == FinJournalEntry.id),
                    )
                    .where(
                        FinJournalEntry.tenant_id == tenant_id,
                        FinJournalEntry.deleted_at.is_(None),
                        FinJournalEntry.status.in_(
                            (JournalEntryStatus.POSTED.value, JournalEntryStatus.REVERSED.value)
                        ),
                        FinJournalEntry.posting_date > cutover_date,
                        FinJournalLine.account_id.in_(ctrl_ids),
                    )
                    .distinct()
                )
            )
            .scalars()
            .all()
        )
        if future_ids:
            blockers.append(
                CutoverBlockerRead(
                    code="future_dated_inventory_journals_exist",
                    message=(
                        f"Found {len(future_ids)} posted/reversed journal(s) dated after "
                        f"cutover date {cutover_date.isoformat()} touching controlled accounts."
                    ),
                    details={"journal_entry_ids": [str(jid) for jid in future_ids]},
                )
            )

    obe_delta = ZERO
    if accounts_out:
        obe_delta = round2(
            accounts_out["inventory"].delta_amount
            + accounts_out["inventory_in_transit"].delta_amount
            - accounts_out["grni"].delta_amount
        )

    preview = InventoryGlCutoverPreviewRead(
        inventory_gl_enabled=bool(settings_row.inventory_gl_enabled),
        inventory_gl_cutover_date=settings_row.inventory_gl_cutover_date,
        inventory_gl_cutover_at=settings_row.inventory_gl_cutover_at,
        org_timezone=settings_row.timezone or "UTC",
        expected_cutover_date=cutover_date,
        functional_currency=func_curr,
        can_activate=(not settings_row.inventory_gl_enabled) and len(blockers) == 0,
        blockers=blockers,
        accounts=accounts_out,
        opening_balance_equity_delta=obe_delta,
        positive_balance_count=len(positive_valid),
        in_transit_line_count=len(valid_in_transit),
        future_dated_journal_count=len(future_ids),
        future_dated_journal_ids=future_ids,
        pre_cutover_grn_lines=grn_line_reads,
    )
    grn_tuples: list[tuple[ProcGoodsReceipt, ProcGoodsReceiptLine, str]] = [
        (g, gl, str(pn)) for g, gl, pn in grn_rows
    ]
    return preview, positive_valid, valid_in_transit, grn_tuples, resolved_accts


async def get_cutover_preview(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
) -> InventoryGlCutoverPreviewRead:
    """Return live Inventory-to-GL cutover readiness, blockers, and current/target/delta."""
    _require_perm(principal, "finance:inventory_gl:read")
    tenant_id = principal.active_organization_id
    settings_row = await _load_org_settings(session, tenant_id=tenant_id)
    expected_date = org_today(settings_row)
    preview, _, _, _, _ = await _build_cutover_state(
        session, tenant_id=tenant_id, settings_row=settings_row, cutover_date=expected_date
    )
    return preview


async def activate_inventory_gl(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: InventoryGlActivateRequest,
    idempotency_key: str | None,
    request: Request | None = None,
) -> InventoryGlActivateResultRead:
    """One-way atomic Inventory-to-GL activation with Idempotency-Key replay (A1-A9)."""
    _require_perm(principal, "finance:inventory_gl:manage")
    raw_key = _require_idem_key(idempotency_key)
    tenant_id = principal.active_organization_id

    # A9: Check idempotency BEFORE inventory_gl_enabled so replays succeed post-activation.
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="finance.inventory_gl.activate",
        raw_key=raw_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        _require_perm(principal, "finance:inventory_gl:manage")
        return InventoryGlActivateResultRead.model_validate(replay.body)

    # A2: Lock organization_settings FOR UPDATE before recalculating preview.
    settings_row = await _load_org_settings(session, tenant_id=tenant_id, for_update=True)
    if settings_row.inventory_gl_enabled:
        raise AppError(
            "Inventory GL posting is already enabled and cannot be re-activated.",
            code="inventory_gl_already_enabled",
            status_code=409,
        )

    now_utc = datetime.now(UTC)
    expected_date = org_today(settings_row, now_utc)
    if payload.cutover_date != expected_date:
        raise AppError(
            f"cutover_date must equal today's date in organization timezone "
            f"'{settings_row.timezone}' ({expected_date.isoformat()}).",
            code="invalid_cutover_date",
            status_code=422,
        )

    # Validate opening_grn_lines selection uniqueness (A6).
    selected_map: dict[UUID, OpeningGrnLineInput] = {}
    for item in payload.opening_grn_lines:
        if item.grn_line_id in selected_map:
            raise AppError(
                f"Duplicate grn_line_id '{item.grn_line_id}' in opening_grn_lines.",
                code="validation_error",
                status_code=422,
            )
        selected_map[item.grn_line_id] = item

    preview, positive_valid, valid_in_transit, grn_rows, resolved_accts = (
        await _build_cutover_state(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            cutover_date=expected_date,
            selected_grn_lines=selected_map,
        )
    )
    if not preview.can_activate:
        first_code = preview.blockers[0].code if preview.blockers else "cutover_blocked"
        raise AppError(
            preview.blockers[0].message if preview.blockers else "Cutover activation blocked.",
            code=first_code,
            status_code=409,
            details={"blockers": [b.model_dump(mode="json") for b in preview.blockers]},
        )

    # Verify every selected grn_line_id belongs to a valid posted pre-cutover GRN line.
    grn_line_lookup = {gl.id: (grn, gl) for grn, gl, _ in grn_rows}
    for gid, sel in selected_map.items():
        pair = grn_line_lookup.get(gid)
        if pair is None:
            raise AppError(
                f"GRN line '{gid}' is not an eligible posted pre-cutover GRN line.",
                code="validation_error",
                status_code=422,
            )
        _, gl = pair
        net_qty = gl.quantity_received - gl.returned_qty
        if sel.quantity > net_qty:
            raise AppError(
                f"Selected opening GRN qty ({sel.quantity}) exceeds net received ({net_qty}).",
                code="validation_error",
                status_code=422,
            )

    # A1: Post delta JE (target - current) for 1300, 1310, 2150 offset to 3300. Skip if all zero.
    d1300 = preview.accounts["inventory"].delta_amount
    d1310 = preview.accounts["inventory_in_transit"].delta_amount
    d2150 = preview.accounts["grni"].delta_amount
    d_obe = preview.opening_balance_equity_delta

    je_lines: list[JournalLineInput] = []
    inv_a = resolved_accts["inventory"]
    tr_a = resolved_accts["inventory_in_transit"]
    grni_a = resolved_accts["grni"]
    obe_a = resolved_accts["opening_balance_equity"]

    if d1300 > ZERO:
        je_lines.append(
            JournalLineInput(account_id=inv_a.id, debit_amount=d1300, credit_amount=ZERO)
        )
    elif d1300 < ZERO:
        je_lines.append(
            JournalLineInput(account_id=inv_a.id, debit_amount=ZERO, credit_amount=-d1300)
        )

    if d1310 > ZERO:
        je_lines.append(
            JournalLineInput(account_id=tr_a.id, debit_amount=d1310, credit_amount=ZERO)
        )
    elif d1310 < ZERO:
        je_lines.append(
            JournalLineInput(account_id=tr_a.id, debit_amount=ZERO, credit_amount=-d1310)
        )

    # Liability 2150: positive delta means increase credit.
    if d2150 > ZERO:
        je_lines.append(
            JournalLineInput(account_id=grni_a.id, debit_amount=ZERO, credit_amount=d2150)
        )
    elif d2150 < ZERO:
        je_lines.append(
            JournalLineInput(account_id=grni_a.id, debit_amount=-d2150, credit_amount=ZERO)
        )

    # Equity 3300: positive d_obe means credit 3300.
    if d_obe > ZERO:
        je_lines.append(
            JournalLineInput(account_id=obe_a.id, debit_amount=ZERO, credit_amount=d_obe)
        )
    elif d_obe < ZERO:
        je_lines.append(
            JournalLineInput(account_id=obe_a.id, debit_amount=-d_obe, credit_amount=ZERO)
        )

    je_id: UUID | None = None
    je_number: str | None = None
    if len(je_lines) >= 2:
        je = await post_system_journal_entry(
            session,
            tenant_id=tenant_id,
            source_module=JournalSourceModule.INVENTORY,
            source_type="inventory_gl_cutover",
            source_id=settings_row.id,
            source_event="activated",
            posting_date=expected_date,
            description=f"Inventory-to-GL cutover opening delta ({expected_date.isoformat()})",
            reference=f"CUTOVER-{expected_date.isoformat()}",
            lines=je_lines,
            actor_membership_id=principal.membership_id,
            actor_user_id=principal.user_id,
            notes=payload.notes,
        )
        je_id = je.id
        je_number = je.entry_number

    # Freeze opening snapshots (on-hand, in-transit, pre-cutover GRN lines).
    for bal in positive_valid:
        if bal.wac_unit_cost is None or bal.cost_currency is None:
            raise AppError(
                "Positive balance missing valid WAC during snapshot write.",
                code="incomplete_wac_exists",
                status_code=409,
            )
        session.add(
            InvGlOpeningSnapshot(
                tenant_id=tenant_id,
                warehouse_id=bal.warehouse_id,
                product_id=bal.product_id,
                cutover_date=expected_date,
                on_hand_qty=bal.on_hand_qty,
                wac_unit_cost=bal.wac_unit_cost,
                value_amount=round2(bal.on_hand_qty * bal.wac_unit_cost),
                cost_currency=bal.cost_currency,
                journal_entry_id=je_id,
                created_at=now_utc,
                created_by=principal.user_id,
            )
        )

    for trf, ln in valid_in_transit:
        if ln.unit_cost is None or ln.currency is None:
            raise AppError(
                "In-transit line missing cost during snapshot write.",
                code="in_transit_missing_cost",
                status_code=409,
            )
        session.add(
            InvGlInTransitSnapshot(
                tenant_id=tenant_id,
                transfer_id=trf.id,
                transfer_line_id=ln.id,
                product_id=ln.product_id,
                cutover_date=expected_date,
                quantity=ln.quantity,
                unit_cost=ln.unit_cost,
                value_amount=round2(ln.quantity * ln.unit_cost),
                cost_currency=ln.currency,
                journal_entry_id=je_id,
                created_at=now_utc,
                created_by=principal.user_id,
            )
        )

    seeded_count = 0
    legacy_count = 0
    grn_has_seeded: dict[UUID, bool] = {}
    grn_objs: dict[UUID, ProcGoodsReceipt] = {}
    for grn, gl, _ in grn_rows:
        grn_objs[grn.id] = grn
        if gl.id in selected_map:
            sel = selected_map[gl.id]
            session.add(
                InvGlOpeningGrnLine(
                    tenant_id=tenant_id,
                    goods_receipt_id=grn.id,
                    grn_line_id=gl.id,
                    status=OpeningGrnLineStatus.OPENING_SEEDED.value,
                    cutover_date=expected_date,
                    seeded_qty=sel.quantity,
                    seeded_unit_cost=sel.unit_cost,
                    seeded_amount=round2(sel.quantity * sel.unit_cost),
                    currency=gl.currency,
                    journal_entry_id=je_id,
                    created_at=now_utc,
                    created_by=principal.user_id,
                )
            )
            seeded_count += 1
            grn_has_seeded[grn.id] = True
        else:
            session.add(
                InvGlOpeningGrnLine(
                    tenant_id=tenant_id,
                    goods_receipt_id=grn.id,
                    grn_line_id=gl.id,
                    status=OpeningGrnLineStatus.LEGACY_UNPOSTED.value,
                    cutover_date=expected_date,
                    seeded_qty=Decimal("0.0000"),
                    seeded_unit_cost=None,
                    seeded_amount=ZERO,
                    currency=gl.currency,
                    journal_entry_id=je_id,
                    created_at=now_utc,
                    created_by=principal.user_id,
                )
            )
            legacy_count += 1
            grn_has_seeded.setdefault(grn.id, False)

    for grn_id, grn_obj in grn_objs.items():
        grn_obj.pre_cutover_gl_status = (
            OpeningGrnLineStatus.OPENING_SEEDED.value
            if grn_has_seeded.get(grn_id, False)
            else OpeningGrnLineStatus.LEGACY_UNPOSTED.value
        )

    settings_row.inventory_gl_enabled = True
    settings_row.inventory_gl_cutover_date = expected_date
    settings_row.inventory_gl_cutover_at = now_utc
    settings_row.updated_by = principal.user_id
    await session.flush()

    if preview.functional_currency is None:
        raise AppError(
            "Functional currency missing after activation.",
            code="gl_not_initialized",
            status_code=409,
        )
    result = InventoryGlActivateResultRead(
        inventory_gl_enabled=True,
        cutover_date=expected_date,
        cutover_at=now_utc,
        functional_currency=preview.functional_currency,
        journal_entry_id=je_id,
        journal_entry_number=je_number,
        opening_snapshot_count=len(positive_valid),
        in_transit_snapshot_count=len(valid_in_transit),
        opening_grn_seeded_count=seeded_count,
        legacy_unposted_grn_count=legacy_count,
        accounts=preview.accounts,
        opening_balance_equity_delta=d_obe,
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="finance.inventory_gl.activated",
        resource_type="organization_settings",
        resource_id=settings_row.id,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "cutover_date": expected_date.isoformat(),
            "journal_entry_number": je_number,
            "opening_snapshot_count": len(positive_valid),
            "in_transit_snapshot_count": len(valid_in_transit),
            "opening_grn_seeded_count": seeded_count,
            "legacy_unposted_grn_count": legacy_count,
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=200,
        response_body=result.model_dump(mode="json"),
    )
    return result


async def get_inventory_control_reconciliation(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    as_of_date: date,
) -> InventoryControlReconciliationRead:
    """Reconcile stored opening snapshots + post-cutover ledger deltas vs GL 1300/1310 (A5)."""
    _require_perm(principal, "finance:inventory_gl:read")
    tenant_id = principal.active_organization_id
    settings_row = await _load_org_settings(session, tenant_id=tenant_id)
    if (
        not settings_row.inventory_gl_enabled
        or settings_row.inventory_gl_cutover_date is None
        or not settings_row.gl_functional_currency
    ):
        raise AppError(
            "Inventory GL posting is not enabled for this organization.",
            code="inventory_gl_not_enabled",
            status_code=409,
        )
    cutover_date = settings_row.inventory_gl_cutover_date
    if as_of_date < cutover_date:
        raise AppError(
            f"as_of_date {as_of_date.isoformat()} precedes inventory GL cutover date "
            f"{cutover_date.isoformat()}.",
            code="date_before_inventory_cutover",
            status_code=409,
        )

    inv_a = await resolve_inv_gl_account(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        subtype="inventory",
        expected_type=AccountType.ASSET.value,
        for_share=False,
    )
    tr_a = await resolve_inv_gl_account(
        session,
        tenant_id=tenant_id,
        settings_row=settings_row,
        subtype="inventory_in_transit",
        expected_type=AccountType.ASSET.value,
        for_share=False,
    )

    opening_1300 = round2(
        Decimal(
            (
                await session.scalar(
                    select(func.coalesce(func.sum(InvGlOpeningSnapshot.value_amount), ZERO)).where(
                        InvGlOpeningSnapshot.tenant_id == tenant_id
                    )
                )
            )
            or ZERO
        )
    )
    post_delta_1300 = round2(
        Decimal(
            (
                await session.scalar(
                    select(func.coalesce(func.sum(InvStockLedger.value_delta), ZERO)).where(
                        InvStockLedger.tenant_id == tenant_id,
                        InvStockLedger.is_post_cutover.is_(True),
                        InvStockLedger.gl_posting_date <= as_of_date,
                    )
                )
            )
            or ZERO
        )
    )
    sub_1300 = round2(opening_1300 + post_delta_1300)

    # In-transit sub-ledger: opening snapshot + post-cutover dispatched - received/cancelled
    opening_1310 = round2(
        Decimal(
            (
                await session.scalar(
                    select(
                        func.coalesce(func.sum(InvGlInTransitSnapshot.value_amount), ZERO)
                    ).where(InvGlInTransitSnapshot.tenant_id == tenant_id)
                )
            )
            or ZERO
        )
    )
    tr_rows = list(
        (
            await session.execute(
                select(
                    InvStockLedger.movement_type,
                    InvStockLedger.quantity_delta,
                    InvStockLedger.unit_cost,
                ).where(
                    InvStockLedger.tenant_id == tenant_id,
                    InvStockLedger.is_post_cutover.is_(True),
                    InvStockLedger.gl_posting_date <= as_of_date,
                    InvStockLedger.movement_type.in_(
                        (
                            StockMovementType.TRANSFER_OUT.value,
                            StockMovementType.TRANSFER_IN.value,
                            StockMovementType.TRANSFER_CANCEL_IN.value,
                        )
                    ),
                )
            )
        ).all()
    )
    post_delta_1310 = ZERO
    for m_type, qty_d, u_cost in tr_rows:
        if u_cost is None:
            continue
        amt = round2(abs(Decimal(qty_d)) * Decimal(u_cost))
        if m_type == StockMovementType.TRANSFER_OUT.value:
            post_delta_1310 = round2(post_delta_1310 + amt)
        else:
            post_delta_1310 = round2(post_delta_1310 - amt)
    sub_1310 = round2(opening_1310 + post_delta_1310)

    gl_1300, gl_1300_sys, gl_1300_other = await _gl_net_balance(
        session, tenant_id=tenant_id, account_id=inv_a.id, as_of_date=as_of_date
    )
    gl_1310, gl_1310_sys, gl_1310_other = await _gl_net_balance(
        session, tenant_id=tenant_id, account_id=tr_a.id, as_of_date=as_of_date
    )
    var_1300 = round2(sub_1300 - gl_1300)
    var_1310 = round2(sub_1310 - gl_1310)

    inc_rows = list(
        (
            await session.execute(
                select(InvStockBalance).where(
                    InvStockBalance.tenant_id == tenant_id,
                    InvStockBalance.on_hand_qty > Decimal("0.0000"),
                    InvStockBalance.wac_status != WacStatus.VALID.value,
                )
            )
        )
        .scalars()
        .all()
    )
    incomplete_items = [
        IncompleteBalanceItemRead(
            warehouse_id=b.warehouse_id,
            product_id=b.product_id,
            on_hand_qty=b.on_hand_qty,
            wac_status=b.wac_status,
        )
        for b in inc_rows
    ]

    return InventoryControlReconciliationRead(
        as_of_date=as_of_date,
        cutover_date=cutover_date,
        currency=settings_row.gl_functional_currency,
        inventory_account_id=inv_a.id,
        inventory_account_code=inv_a.code,
        in_transit_account_id=tr_a.id,
        in_transit_account_code=tr_a.code,
        opening_on_hand_value=opening_1300,
        post_cutover_on_hand_delta=post_delta_1300,
        subledger_on_hand_value=sub_1300,
        gl_on_hand_balance=gl_1300,
        gl_on_hand_system_posted=gl_1300_sys,
        gl_on_hand_manual_or_other=gl_1300_other,
        variance_on_hand=var_1300,
        opening_in_transit_value=opening_1310,
        post_cutover_in_transit_delta=post_delta_1310,
        subledger_in_transit_value=sub_1310,
        gl_in_transit_balance=gl_1310,
        gl_in_transit_system_posted=gl_1310_sys,
        gl_in_transit_manual_or_other=gl_1310_other,
        variance_in_transit=var_1310,
        is_reconciled=(var_1300 == ZERO and var_1310 == ZERO and len(incomplete_items) == 0),
        valuation_complete=len(incomplete_items) == 0,
        incomplete_balances=incomplete_items,
    )
