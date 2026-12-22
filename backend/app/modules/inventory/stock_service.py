"""Service layer for stock balances, append-only stock ledger, adjustments, and CSV export."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import Request
from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, BadRequestError, ConflictError, NotFoundError
from app.core.idempotency import begin_idempotency, complete_idempotency
from app.modules.audit.service import record_audit_event
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.authentication.rate_limit import _enforce_redis_window_limit
from app.modules.crm.common import escape_like_pattern
from app.modules.inventory.common import (
    EXPORT_MAX_ROWS,
    get_org_settings_for_share,
    normalize_currency_or_422,
    quantize_cost,
    quantize_qty,
    render_csv_rows,
    require_good_products_for_share,
    unprocessable_entity,
)
from app.modules.inventory.models import (
    InvSequenceDocType,
    InvStockBalance,
    InvStockLedger,
    InvWarehouse,
    StockMovementType,
    StockReferenceType,
    WacStatus,
)
from app.modules.inventory.numbering import allocate_inventory_document_number
from app.modules.inventory.schemas import (
    StockAdjustmentCreate,
    StockAdjustmentResult,
    StockBalanceRead,
    StockLedgerRead,
    StockReorderPointUpdate,
)
from app.modules.inventory.warehouses_service import get_warehouse
from app.modules.sales.models import SalesProduct


async def ensure_and_lock_stock_balances(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    pairs: list[tuple[UUID, UUID]],
) -> dict[tuple[UUID, UUID], InvStockBalance]:
    """Ensure `(warehouse_id, product_id)` balance rows exist and lock them in ascending order."""
    sorted_pairs = sorted(set(pairs), key=lambda pair: (str(pair[0]), str(pair[1])))
    if not sorted_pairs:
        return {}

    now = datetime.now(UTC)
    values = [
        {
            "id": uuid.uuid4(),
            "tenant_id": tenant_id,
            "warehouse_id": wh_id,
            "product_id": prod_id,
            "on_hand_qty": Decimal("0.0000"),
            "reserved_qty": Decimal("0.0000"),
            "wac_unit_cost": None,
            "cost_currency": None,
            "wac_status": WacStatus.UNINITIALIZED.value,
            "version": 1,
            "created_at": now,
            "updated_at": now,
        }
        for wh_id, prod_id in sorted_pairs
    ]
    dialect_name = session.get_bind().dialect.name
    if dialect_name == "postgresql":
        await session.execute(
            pg_insert(InvStockBalance)
            .values(values)
            .on_conflict_do_nothing(
                index_elements=["tenant_id", "warehouse_id", "product_id"]
            )
        )
    else:
        await session.execute(
            sqlite_insert(InvStockBalance)
            .values(values)
            .on_conflict_do_nothing(
                index_elements=["tenant_id", "warehouse_id", "product_id"]
            )
        )

    stmt = (
        select(InvStockBalance)
        .where(
            InvStockBalance.tenant_id == tenant_id,
            or_(
                *[
                    and_(
                        InvStockBalance.warehouse_id == wh_id,
                        InvStockBalance.product_id == prod_id,
                    )
                    for wh_id, prod_id in sorted_pairs
                ]
            ),
        )
        .order_by(InvStockBalance.warehouse_id.asc(), InvStockBalance.product_id.asc())
        .with_for_update()
    )
    rows = list((await session.execute(stmt)).scalars().all())
    return {(row.warehouse_id, row.product_id): row for row in rows}


def compute_next_wac_state(
    *,
    old_on_hand: Decimal,
    old_wac: Decimal | None,
    old_currency: str | None,
    old_status: str,
    movement_type: StockMovementType,
    quantity_delta: Decimal,
    unit_cost: Decimal | None,
    currency: str | None,
    warehouse_code: str,
    product_sku: str,
) -> tuple[Decimal | None, str | None, str, Decimal | None, str | None]:
    """Compute next `(wac_unit_cost, cost_currency, wac_status, ledger_unit_cost, ledger_currency)`.

    Single authority for WAC transitions across runtime stock movements and historical replay.
    """
    delta_q = quantize_qty(quantity_delta)
    old_qty_q = quantize_qty(old_on_hand)
    new_on_hand = quantize_qty(old_qty_q + delta_q)

    # Conservative runtime guard: pre-3B positive balances not yet backfilled are incomplete.
    effective_status = old_status
    effective_wac = old_wac
    effective_currency = old_currency
    if old_qty_q > Decimal("0.0000") and effective_status == WacStatus.UNINITIALIZED.value:
        effective_status = WacStatus.INCOMPLETE.value
        effective_wac = None
        effective_currency = None

    if movement_type == StockMovementType.RETURN_TO_SUPPLIER:
        val_cost = effective_wac if effective_status == WacStatus.VALID.value else None
        val_curr = effective_currency if effective_status == WacStatus.VALID.value else None
        if new_on_hand <= Decimal("0.0000"):
            return None, None, WacStatus.UNINITIALIZED.value, val_cost, val_curr
        if effective_status == WacStatus.VALID.value:
            return effective_wac, effective_currency, WacStatus.VALID.value, val_cost, val_curr
        return None, None, WacStatus.INCOMPLETE.value, None, None

    if delta_q < Decimal("0.0000"):
        ledger_cost = quantize_cost(unit_cost) if unit_cost is not None else None
        ledger_curr = currency if ledger_cost is not None else None
        if new_on_hand <= Decimal("0.0000"):
            return None, None, WacStatus.UNINITIALIZED.value, ledger_cost, ledger_curr
        if effective_status == WacStatus.VALID.value:
            return (
                effective_wac,
                effective_currency,
                WacStatus.VALID.value,
                ledger_cost,
                ledger_curr,
            )
        return None, None, WacStatus.INCOMPLETE.value, ledger_cost, ledger_curr

    # Inbound movement (delta_q > 0)
    if unit_cost is not None:
        cost_q = quantize_cost(unit_cost)
        if currency is None:
            raise unprocessable_entity("Currency is required when unit_cost is provided.")
        if old_qty_q <= Decimal("0.0000"):
            if new_on_hand > Decimal("0.0000"):
                return cost_q, currency, WacStatus.VALID.value, cost_q, currency
            return None, None, WacStatus.UNINITIALIZED.value, cost_q, currency

        if (
            effective_status == WacStatus.VALID.value
            and effective_wac is not None
            and effective_currency is not None
        ):
            if currency != effective_currency:
                raise ConflictError(
                    f"Cannot blend {currency} stock cost into existing {effective_currency} "
                    f"valuation for SKU '{product_sku}' in warehouse '{warehouse_code}' "
                    "without FX conversion."
                )
            total_value = (old_qty_q * effective_wac) + (delta_q * cost_q)
            new_wac = quantize_cost(total_value / new_on_hand)
            return new_wac, effective_currency, WacStatus.VALID.value, cost_q, currency

        # Preserve 'incomplete': never assume unknown existing stock cost is zero.
        return None, None, WacStatus.INCOMPLETE.value, cost_q, currency

    # Uncosted inbound movement
    if new_on_hand > Decimal("0.0000"):
        return None, None, WacStatus.INCOMPLETE.value, None, None
    return None, None, WacStatus.UNINITIALIZED.value, None, None


async def apply_stock_movement(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    balance: InvStockBalance,
    warehouse: InvWarehouse,
    product: SalesProduct,
    movement_type: StockMovementType,
    quantity_delta: Decimal,
    allow_negative_stock: bool,
    unit_cost: Decimal | None = None,
    currency: str | None = None,
    reference_type: StockReferenceType,
    reference_id: UUID | None = None,
    reference_number: str | None = None,
    reason: str | None = None,
    actor_user_id: UUID | None = None,
    actor_membership_id: UUID | None = None,
    occurred_at: datetime | None = None,
    ledger_id: UUID | None = None,
    is_post_cutover: bool = False,
    gl_posting_date: date | None = None,
    value_delta: Decimal | None = None,
    journal_entry_id: UUID | None = None,
) -> InvStockLedger:
    """Update a locked balance row, compute WAC, and append one immutable stock ledger row."""
    delta_q = quantize_qty(quantity_delta)
    if delta_q == Decimal("0.0000"):
        raise unprocessable_entity("Movement quantity_delta cannot be zero.")

    new_on_hand = quantize_qty(balance.on_hand_qty + delta_q)
    if delta_q < Decimal("0.0000") and not allow_negative_stock:
        if new_on_hand < balance.reserved_qty:
            available = quantize_qty(balance.on_hand_qty - balance.reserved_qty)
            requested = quantize_qty(-delta_q)
            raise ConflictError(
                f"Insufficient available stock for SKU '{product.sku}' in warehouse "
                f"'{warehouse.code}': available {available}, requested {requested}."
            )

    next_wac, next_curr, next_status, ledger_cost, ledger_curr = compute_next_wac_state(
        old_on_hand=balance.on_hand_qty,
        old_wac=balance.wac_unit_cost,
        old_currency=balance.cost_currency,
        old_status=balance.wac_status,
        movement_type=movement_type,
        quantity_delta=delta_q,
        unit_cost=unit_cost,
        currency=currency,
        warehouse_code=warehouse.code,
        product_sku=product.sku,
    )

    ts = occurred_at or datetime.now(UTC)
    balance.on_hand_qty = new_on_hand
    balance.wac_unit_cost = next_wac
    balance.cost_currency = next_curr
    balance.wac_status = next_status
    balance.last_movement_at = ts
    balance.updated_at = ts
    balance.version += 1

    ledger = InvStockLedger(
        id=ledger_id or uuid.uuid4(),
        tenant_id=tenant_id,
        warehouse_id=warehouse.id,
        product_id=product.id,
        movement_type=movement_type.value,
        quantity_delta=delta_q,
        balance_after=new_on_hand,
        unit_cost=ledger_cost,
        currency=ledger_curr,
        reference_type=reference_type.value,
        reference_id=reference_id,
        reference_number=reference_number,
        reason=reason,
        actor_membership_id=actor_membership_id,
        occurred_at=ts,
        created_at=ts,
        created_by=actor_user_id,
        is_post_cutover=is_post_cutover,
        gl_posting_date=gl_posting_date,
        value_delta=value_delta,
        journal_entry_id=journal_entry_id,
    )
    session.add(ledger)
    await session.flush()
    await session.refresh(balance, attribute_names=["updated_at"])
    return ledger


def _to_balance_read(
    bal: InvStockBalance, wh: InvWarehouse, prod: SalesProduct
) -> StockBalanceRead:
    available = quantize_qty(bal.on_hand_qty - bal.reserved_qty)
    is_low = bal.reorder_point is not None and available <= bal.reorder_point
    return StockBalanceRead(
        id=bal.id,
        warehouse_id=wh.id,
        warehouse_code=wh.code,
        warehouse_name=wh.name,
        product_id=prod.id,
        sku=prod.sku,
        product_name=prod.name,
        unit_of_measure=prod.unit_of_measure,
        on_hand_qty=bal.on_hand_qty,
        reserved_qty=bal.reserved_qty,
        available_qty=available,
        reorder_point=bal.reorder_point,
        is_low_stock=is_low,
        wac_unit_cost=bal.wac_unit_cost,
        cost_currency=bal.cost_currency,
        wac_status=bal.wac_status,
        last_movement_at=bal.last_movement_at,
        version=bal.version,
        updated_at=bal.updated_at,
    )


def _to_ledger_read(
    entry: InvStockLedger, wh: InvWarehouse, prod: SalesProduct
) -> StockLedgerRead:
    return StockLedgerRead(
        id=entry.id,
        warehouse_id=wh.id,
        warehouse_code=wh.code,
        product_id=prod.id,
        sku=prod.sku,
        product_name=prod.name,
        movement_type=entry.movement_type,
        quantity_delta=entry.quantity_delta,
        balance_after=entry.balance_after,
        unit_cost=entry.unit_cost,
        currency=entry.currency,
        reference_type=entry.reference_type,
        reference_id=entry.reference_id,
        reference_number=entry.reference_number,
        reason=entry.reason,
        actor_membership_id=entry.actor_membership_id,
        occurred_at=entry.occurred_at,
        created_at=entry.created_at,
    )


def _stock_balance_filtered_query(
    *,
    tenant_id: UUID,
    warehouse_id: UUID | None = None,
    product_id: UUID | None = None,
    low_stock_only: bool = False,
    q: str | None = None,
) -> Select[tuple[InvStockBalance, InvWarehouse, SalesProduct]]:
    stmt = (
        select(InvStockBalance, InvWarehouse, SalesProduct)
        .join(
            InvWarehouse,
            and_(
                InvWarehouse.tenant_id == InvStockBalance.tenant_id,
                InvWarehouse.id == InvStockBalance.warehouse_id,
                InvWarehouse.deleted_at.is_(None),
            ),
        )
        .join(
            SalesProduct,
            and_(
                SalesProduct.tenant_id == InvStockBalance.tenant_id,
                SalesProduct.id == InvStockBalance.product_id,
                SalesProduct.deleted_at.is_(None),
            ),
        )
        .where(InvStockBalance.tenant_id == tenant_id)
    )
    if warehouse_id is not None:
        stmt = stmt.where(InvStockBalance.warehouse_id == warehouse_id)
    if product_id is not None:
        stmt = stmt.where(InvStockBalance.product_id == product_id)
    if low_stock_only:
        stmt = stmt.where(
            InvStockBalance.reorder_point.is_not(None),
            (InvStockBalance.on_hand_qty - InvStockBalance.reserved_qty)
            <= InvStockBalance.reorder_point,
        )
    if q and q.strip():
        pattern = f"%{escape_like_pattern(q.strip())}%"
        stmt = stmt.where(
            or_(
                SalesProduct.sku.ilike(pattern, escape="\\"),
                SalesProduct.name.ilike(pattern, escape="\\"),
                InvWarehouse.code.ilike(pattern, escape="\\"),
            )
        )
    return stmt


async def list_stock_balances(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    limit: int = 50,
    offset: int = 0,
    warehouse_id: UUID | None = None,
    product_id: UUID | None = None,
    low_stock_only: bool = False,
    q: str | None = None,
) -> tuple[list[StockBalanceRead], int]:
    """List paginated stock balances with derived availability and low-stock flags."""
    base = _stock_balance_filtered_query(
        tenant_id=tenant_id,
        warehouse_id=warehouse_id,
        product_id=product_id,
        low_stock_only=low_stock_only,
        q=q,
    )
    total = int(
        (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    )
    rows = (
        await session.execute(
            base.order_by(InvWarehouse.code.asc(), SalesProduct.sku.asc(), InvStockBalance.id.asc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return [_to_balance_read(bal, wh, prod) for bal, wh, prod in rows], total


async def update_reorder_point(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    balance_id: UUID,
    payload: StockReorderPointUpdate,
    request: Request | None = None,
) -> StockBalanceRead:
    """Update or clear low-stock reorder threshold with optimistic locking."""
    tenant_id = principal.active_organization_id
    bal = (
        await session.execute(
            select(InvStockBalance)
            .where(InvStockBalance.tenant_id == tenant_id, InvStockBalance.id == balance_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if bal is None:
        raise NotFoundError("Stock balance record not found.")
    if bal.version != payload.expected_version:
        raise ConflictError("Stock balance was updated concurrently; refresh and retry.")

    wh = await get_warehouse(session, tenant_id=tenant_id, warehouse_id=bal.warehouse_id)
    prod = (await require_good_products_for_share(
        session, tenant_id=tenant_id, product_ids=[bal.product_id], require_active=False
    ))[bal.product_id]

    bal.reorder_point = (
        quantize_qty(payload.reorder_point) if payload.reorder_point is not None else None
    )
    bal.updated_at = datetime.now(UTC)
    bal.version += 1
    await session.flush()
    await session.refresh(bal)

    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="inventory.stock.reorder_point_updated",
        resource_type="inv_stock_balance",
        resource_id=str(bal.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "warehouse_code": wh.code,
            "sku": prod.sku,
            "reorder_point": str(bal.reorder_point) if bal.reorder_point is not None else None,
        },
    )
    return _to_balance_read(bal, wh, prod)


async def create_stock_adjustment(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    payload: StockAdjustmentCreate,
    idempotency_key: str | None,
    request: Request | None = None,
) -> StockAdjustmentResult:
    """Post an atomic opening balance or adjustment and append an immutable ledger entry."""
    if not idempotency_key or not idempotency_key.strip():
        raise BadRequestError("Idempotency-Key header is required.")

    tenant_id = principal.active_organization_id
    idem_id, replay = await begin_idempotency(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        scope="inventory.adjustments.create",
        raw_key=idempotency_key,
        payload=payload.model_dump(mode="json"),
    )
    if replay is not None:
        return StockAdjustmentResult.model_validate(replay.body)

    settings_row = await get_org_settings_for_share(session, tenant_id=tenant_id, for_share=True)
    inv_gl_enabled = bool(settings_row.inventory_gl_enabled) if settings_row is not None else False
    allow_negative = (
        False
        if inv_gl_enabled
        else (bool(settings_row.allow_negative_stock) if settings_row is not None else False)
    )
    default_currency = settings_row.default_currency if settings_row is not None else "USD"
    wh = await get_warehouse(
        session, tenant_id=tenant_id, warehouse_id=payload.warehouse_id, for_share=True
    )
    if not wh.is_active:
        raise ConflictError(f"Warehouse '{wh.code}' is inactive.")

    products = await require_good_products_for_share(
        session, tenant_id=tenant_id, product_ids=[payload.product_id], require_active=True
    )
    prod = products[payload.product_id]

    currency: str | None = None
    if payload.unit_cost is not None:
        currency = normalize_currency_or_422(payload.currency or default_currency)
    elif payload.currency is not None:
        currency = normalize_currency_or_422(payload.currency)

    balances = await ensure_and_lock_stock_balances(
        session, tenant_id=tenant_id, pairs=[(wh.id, prod.id)]
    )
    balance = balances[(wh.id, prod.id)]

    movement = StockMovementType(payload.movement_type)
    qty_q = quantize_qty(payload.quantity)
    delta = -qty_q if movement == StockMovementType.ADJUSTMENT_OUT else qty_q
    ref_type = (
        StockReferenceType.OPENING
        if movement == StockMovementType.OPENING_BALANCE
        else StockReferenceType.ADJUSTMENT
    )

    eff_unit_cost = payload.unit_cost
    eff_currency = currency
    gl_je_id: UUID | None = None
    gl_posting_date: date | None = None
    gl_value_delta: Decimal | None = None
    pre_ledger_id = uuid.uuid4()

    if inv_gl_enabled and settings_row is not None:
        from app.modules.inventory_gl.posting import (
            compute_value_delta,
            org_today,
            post_stock_adjustment_gl,
            require_inv_gl_preconditions,
        )

        gl_posting_date = org_today(settings_row)
        # Validate outbound/inbound WAC before allowing post-cutover stock mutation
        if balance.on_hand_qty > Decimal("0.0000") and balance.wac_status != WacStatus.VALID.value:
            raise AppError(
                f"Cannot adjust SKU '{prod.sku}' in warehouse '{wh.code}' while WAC is "
                f"'{balance.wac_status}' and inventory GL posting is active.",
                code="incomplete_wac_blocked",
                status_code=409,
            )
        if delta < Decimal("0.0000") and eff_unit_cost is None:
            eff_unit_cost = balance.wac_unit_cost
            eff_currency = balance.cost_currency
        elif delta > Decimal("0.0000") and eff_unit_cost is None:
            if movement == StockMovementType.OPENING_BALANCE:
                raise AppError(
                    "Opening balance requires unit_cost while inventory GL posting is active.",
                    code="incomplete_wac_blocked",
                    status_code=409,
                )
            if balance.wac_status == WacStatus.VALID.value and balance.wac_unit_cost is not None:
                eff_unit_cost = balance.wac_unit_cost
                eff_currency = balance.cost_currency
            else:
                raise AppError(
                    f"Inbound adjustment for SKU '{prod.sku}' requires unit_cost while "
                    "inventory GL posting is active.",
                    code="incomplete_wac_blocked",
                    status_code=409,
                )

        func_curr = require_inv_gl_preconditions(
            settings_row=settings_row, posting_date=gl_posting_date, currency=eff_currency
        )
        eff_currency = func_curr

        if delta < Decimal("0.0000") and not allow_negative:
            new_on_hand_check = quantize_qty(balance.on_hand_qty + delta)
            if new_on_hand_check < balance.reserved_qty:
                available = quantize_qty(balance.on_hand_qty - balance.reserved_qty)
                requested = quantize_qty(-delta)
                raise ConflictError(
                    f"Insufficient available stock for SKU '{prod.sku}' in warehouse "
                    f"'{wh.code}': available {available}, requested {requested}."
                )

        next_wac, _nc, next_status, _lc, _lcur = compute_next_wac_state(
            old_on_hand=balance.on_hand_qty,
            old_wac=balance.wac_unit_cost,
            old_currency=balance.cost_currency,
            old_status=balance.wac_status,
            movement_type=movement,
            quantity_delta=delta,
            unit_cost=eff_unit_cost,
            currency=eff_currency,
            warehouse_code=wh.code,
            product_sku=prod.sku,
        )
        new_on_hand = quantize_qty(balance.on_hand_qty + delta)
        if new_on_hand > Decimal("0.0000") and next_status != WacStatus.VALID.value:
            raise AppError(
                f"Adjustment would leave SKU '{prod.sku}' with '{next_status}' WAC while "
                "inventory GL posting is active.",
                code="incomplete_wac_blocked",
                status_code=409,
            )
        gl_value_delta = compute_value_delta(
            qty_before=balance.on_hand_qty,
            wac_before=balance.wac_unit_cost,
            qty_after=new_on_hand,
            wac_after=next_wac,
        )

    ref_number = await allocate_inventory_document_number(
        session, tenant_id=tenant_id, doc_type=InvSequenceDocType.ADJUSTMENT
    )

    if (
        inv_gl_enabled
        and settings_row is not None
        and gl_value_delta is not None
        and gl_posting_date is not None
    ):
        from app.modules.inventory_gl.posting import post_stock_adjustment_gl

        gl_je_id = await post_stock_adjustment_gl(
            session,
            tenant_id=tenant_id,
            settings_row=settings_row,
            ledger_id=pre_ledger_id,
            reference_number=ref_number,
            movement_type=movement,
            value_delta=gl_value_delta,
            posting_date=gl_posting_date,
            actor_membership_id=principal.membership_id,
            actor_user_id=principal.user_id,
            description=f"{movement.value} {prod.sku} ({wh.code}): {payload.reason or ref_number}",
        )

    ledger = await apply_stock_movement(
        session,
        tenant_id=tenant_id,
        balance=balance,
        warehouse=wh,
        product=prod,
        movement_type=movement,
        quantity_delta=delta,
        allow_negative_stock=allow_negative,
        unit_cost=eff_unit_cost,
        currency=eff_currency,
        reference_type=ref_type,
        reference_id=None,
        reference_number=ref_number,
        reason=payload.reason,
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        ledger_id=pre_ledger_id,
        is_post_cutover=inv_gl_enabled,
        gl_posting_date=gl_posting_date,
        value_delta=gl_value_delta,
        journal_entry_id=gl_je_id,
    )

    result = StockAdjustmentResult(
        balance=_to_balance_read(balance, wh, prod),
        ledger_entry=_to_ledger_read(ledger, wh, prod),
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="inventory.stock.adjusted",
        resource_type="inv_stock_ledger",
        resource_id=str(ledger.id),
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={
            "reference_number": ref_number,
            "warehouse_code": wh.code,
            "sku": prod.sku,
            "movement_type": movement.value,
            "quantity_delta": str(ledger.quantity_delta),
            "balance_after": str(ledger.balance_after),
        },
    )
    await complete_idempotency(
        session,
        idempotency_id=idem_id,
        response_status=201,
        response_body=result.model_dump(mode="json"),
    )
    return result


def _ledger_filtered_query(
    *,
    tenant_id: UUID,
    warehouse_id: UUID | None = None,
    product_id: UUID | None = None,
    movement_type: str | None = None,
    from_dt: datetime | None = None,
    to_dt: datetime | None = None,
) -> Select[tuple[InvStockLedger, InvWarehouse, SalesProduct]]:
    stmt = (
        select(InvStockLedger, InvWarehouse, SalesProduct)
        .join(
            InvWarehouse,
            and_(
                InvWarehouse.tenant_id == InvStockLedger.tenant_id,
                InvWarehouse.id == InvStockLedger.warehouse_id,
            ),
        )
        .join(
            SalesProduct,
            and_(
                SalesProduct.tenant_id == InvStockLedger.tenant_id,
                SalesProduct.id == InvStockLedger.product_id,
            ),
        )
        .where(InvStockLedger.tenant_id == tenant_id)
    )
    if warehouse_id is not None:
        stmt = stmt.where(InvStockLedger.warehouse_id == warehouse_id)
    if product_id is not None:
        stmt = stmt.where(InvStockLedger.product_id == product_id)
    if movement_type is not None:
        stmt = stmt.where(InvStockLedger.movement_type == movement_type)
    if from_dt is not None:
        stmt = stmt.where(InvStockLedger.occurred_at >= from_dt)
    if to_dt is not None:
        stmt = stmt.where(InvStockLedger.occurred_at <= to_dt)
    return stmt


async def list_stock_ledger(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    limit: int = 50,
    offset: int = 0,
    warehouse_id: UUID | None = None,
    product_id: UUID | None = None,
    movement_type: str | None = None,
    from_dt: datetime | None = None,
    to_dt: datetime | None = None,
) -> tuple[list[StockLedgerRead], int]:
    """List paginated immutable stock ledger entries."""
    base = _ledger_filtered_query(
        tenant_id=tenant_id,
        warehouse_id=warehouse_id,
        product_id=product_id,
        movement_type=movement_type,
        from_dt=from_dt,
        to_dt=to_dt,
    )
    total = int(
        (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    )
    rows = (
        await session.execute(
            base.order_by(InvStockLedger.occurred_at.desc(), InvStockLedger.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return [_to_ledger_read(entry, wh, prod) for entry, wh, prod in rows], total


async def export_stock_balances_csv(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    warehouse_id: UUID | None = None,
    product_id: UUID | None = None,
    low_stock_only: bool = False,
    q: str | None = None,
    request: Request | None = None,
) -> str:
    """Export stock balances as formula-neutralized CSV with 5,000-row cap and rate limit."""
    tenant_id = principal.active_organization_id
    await _enforce_redis_window_limit(
        key=f"ratelimit:inv_stock_export:{tenant_id}:{principal.user_id}",
        max_attempts=10,
        window_sec=300,
        message="Too many inventory stock export requests. Please try again later.",
    )
    base = _stock_balance_filtered_query(
        tenant_id=tenant_id,
        warehouse_id=warehouse_id,
        product_id=product_id,
        low_stock_only=low_stock_only,
        q=q,
    )
    rows = (
        await session.execute(
            base.order_by(InvWarehouse.code.asc(), SalesProduct.sku.asc(), InvStockBalance.id.asc())
            .limit(EXPORT_MAX_ROWS + 1)
        )
    ).all()
    if len(rows) > EXPORT_MAX_ROWS:
        raise BadRequestError(f"Export exceeds the {EXPORT_MAX_ROWS}-row limit. Narrow filters.")

    items = [_to_balance_read(bal, wh, prod) for bal, wh, prod in rows]
    csv_text = render_csv_rows(
        [
            "warehouse_code",
            "warehouse_name",
            "sku",
            "product_name",
            "unit_of_measure",
            "on_hand_qty",
            "reserved_qty",
            "available_qty",
            "reorder_point",
            "is_low_stock",
            "last_movement_at",
        ],
        [
            [
                item.warehouse_code,
                item.warehouse_name,
                item.sku,
                item.product_name,
                item.unit_of_measure,
                item.on_hand_qty,
                item.reserved_qty,
                item.available_qty,
                item.reorder_point if item.reorder_point is not None else "",
                item.is_low_stock,
                item.last_movement_at.isoformat() if item.last_movement_at else "",
            ]
            for item in items
        ],
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="inventory.stock.exported",
        resource_type="inv_stock_balance",
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"row_count": len(items), "low_stock_only": low_stock_only},
    )
    return csv_text


async def export_stock_ledger_csv(
    session: AsyncSession,
    *,
    principal: TenantPrincipalContext,
    warehouse_id: UUID | None = None,
    product_id: UUID | None = None,
    movement_type: str | None = None,
    from_dt: datetime | None = None,
    to_dt: datetime | None = None,
    request: Request | None = None,
) -> str:
    """Export immutable stock ledger entries as formula-neutralized CSV."""
    tenant_id = principal.active_organization_id
    await _enforce_redis_window_limit(
        key=f"ratelimit:inv_ledger_export:{tenant_id}:{principal.user_id}",
        max_attempts=10,
        window_sec=300,
        message="Too many inventory ledger export requests. Please try again later.",
    )
    base = _ledger_filtered_query(
        tenant_id=tenant_id,
        warehouse_id=warehouse_id,
        product_id=product_id,
        movement_type=movement_type,
        from_dt=from_dt,
        to_dt=to_dt,
    )
    rows = (
        await session.execute(
            base.order_by(InvStockLedger.occurred_at.desc(), InvStockLedger.id.desc())
            .limit(EXPORT_MAX_ROWS + 1)
        )
    ).all()
    if len(rows) > EXPORT_MAX_ROWS:
        raise BadRequestError(f"Export exceeds the {EXPORT_MAX_ROWS}-row limit. Narrow filters.")

    items = [_to_ledger_read(entry, wh, prod) for entry, wh, prod in rows]
    csv_text = render_csv_rows(
        [
            "occurred_at",
            "warehouse_code",
            "sku",
            "product_name",
            "movement_type",
            "quantity_delta",
            "balance_after",
            "unit_cost",
            "currency",
            "reference_type",
            "reference_number",
            "reason",
        ],
        [
            [
                item.occurred_at.isoformat(),
                item.warehouse_code,
                item.sku,
                item.product_name,
                item.movement_type,
                item.quantity_delta,
                item.balance_after,
                item.unit_cost if item.unit_cost is not None else "",
                item.currency or "",
                item.reference_type,
                item.reference_number or "",
                item.reason or "",
            ]
            for item in items
        ],
    )
    await record_audit_event(
        session,
        tenant_id=tenant_id,
        action="inventory.ledger.exported",
        resource_type="inv_stock_ledger",
        actor_user_id=principal.user_id,
        actor_membership_id=principal.membership_id,
        request=request,
        metadata={"row_count": len(items), "movement_type": movement_type},
    )
    return csv_text
