"""Unit tests for Sub-Phase 3B GRN posting, WAC integration, RTS reversals, and guards."""

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from app.common.models import Base
from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.modules.audit.models import AuditLog
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.authentication.rate_limit import reset_local_rate_limits
from app.modules.inventory.models import (
    InvStockBalance,
    InvStockLedger,
    InvStockReservation,
    InvWarehouse,
    StockMovementType,
    StockReferenceType,
    WacStatus,
)
from app.modules.inventory.stock_service import apply_stock_movement, ensure_and_lock_stock_balances
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.procurement.orders_service import (
    approve_purchase_order,
    close_purchase_order,
    create_purchase_order,
    get_purchase_order_detail,
)
from app.modules.procurement.receipts_service import (
    create_goods_receipt,
    delete_goods_receipt,
    export_goods_receipts_csv,
    get_goods_receipt_detail,
    list_goods_receipts,
    post_goods_receipt,
    reverse_goods_receipt,
    update_goods_receipt,
)
from app.modules.procurement.schemas import (
    GoodsReceiptCreate,
    GoodsReceiptLineInput,
    GoodsReceiptReversalLineInput,
    GoodsReceiptReverseRequest,
    GoodsReceiptUpdate,
    ProcurementVersionActionRequest,
    PurchaseOrderCreate,
    PurchaseOrderLineInput,
    PurchaseOrderReasonActionRequest,
    SupplierCreate,
)
from app.modules.procurement.suppliers_service import create_supplier
from app.modules.rbac.catalog import (
    ORG_ADMIN_PERMISSION_CODES,
    PROCUREMENT_3B_PERMISSION_CODES,
)
from app.modules.sales.models import ProductType, SalesProduct
from app.modules.users.models import OrganizationMembership, User, UserProfile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


async def _seed_grn_fixture(db: AsyncSession) -> dict[str, object]:
    org = Organization(name="GRN Test Org", slug=f"grn-{uuid4().hex[:8]}")
    db.add(org)
    await db.flush()

    settings = OrganizationSetting(
        tenant_id=org.id,
        default_currency="USD",
        allow_negative_stock=False,
        allow_self_approval_procurement=False,
        default_over_receipt_tolerance_pct=Decimal("5.00"),
    )
    db.add(settings)

    u_admin = User(email=f"grn-adm-{uuid4().hex[:6]}@example.com", password_hash="x")
    u_buyer = User(email=f"grn-buy-{uuid4().hex[:6]}@example.com", password_hash="x")
    u_lim = User(email=f"grn-lim-{uuid4().hex[:6]}@example.com", password_hash="x")
    db.add_all([u_admin, u_buyer, u_lim])
    await db.flush()

    db.add_all(
        [
            UserProfile(user_id=u_admin.id, full_name="Alice Admin"),
            UserProfile(user_id=u_buyer.id, full_name="Ben Buyer"),
            UserProfile(user_id=u_lim.id, full_name="Cara Limited"),
        ]
    )

    m_admin = OrganizationMembership(tenant_id=org.id, user_id=u_admin.id)
    m_buyer = OrganizationMembership(tenant_id=org.id, user_id=u_buyer.id)
    m_lim = OrganizationMembership(tenant_id=org.id, user_id=u_lim.id)
    db.add_all([m_admin, m_buyer, m_lim])
    await db.flush()

    wh = InvWarehouse(tenant_id=org.id, code="MAIN", name="Main Warehouse", is_default=True)
    prod_a = SalesProduct(
        tenant_id=org.id,
        sku="WIDGET-A",
        name="Widget A",
        product_type=ProductType.GOOD.value,
        unit_of_measure="pcs",
        currency="USD",
        is_active=True,
    )
    prod_b = SalesProduct(
        tenant_id=org.id,
        sku="WIDGET-B",
        name="Widget B",
        product_type=ProductType.GOOD.value,
        unit_of_measure="pcs",
        currency="USD",
        is_active=True,
    )
    prod_svc = SalesProduct(
        tenant_id=org.id,
        sku="SVC-1",
        name="Consulting",
        product_type=ProductType.SERVICE.value,
        unit_of_measure="hrs",
        currency="USD",
        is_active=True,
    )
    db.add_all([wh, prod_a, prod_b, prod_svc])
    await db.flush()

    admin_ctx = TenantPrincipalContext(
        user_id=u_admin.id,
        email=u_admin.email,
        session_id=uuid4(),
        active_organization_id=org.id,
        membership_id=m_admin.id,
        permissions=frozenset(ORG_ADMIN_PERMISSION_CODES),
    )
    buyer_ctx = TenantPrincipalContext(
        user_id=u_buyer.id,
        email=u_buyer.email,
        session_id=uuid4(),
        active_organization_id=org.id,
        membership_id=m_buyer.id,
        permissions=frozenset(PROCUREMENT_3B_PERMISSION_CODES),
    )
    lim_ctx = TenantPrincipalContext(
        user_id=u_lim.id,
        email=u_lim.email,
        session_id=uuid4(),
        active_organization_id=org.id,
        membership_id=m_lim.id,
        permissions=frozenset(
            {
                "procurement:orders:read",
                "procurement:receipts:read",
                "procurement:receipts:create",
                "procurement:receipts:post",
                "procurement:receipts:reverse",
                "procurement:receipts:export",
            }
        ),
    )
    return {
        "org": org,
        "settings": settings,
        "wh": wh,
        "prod_a": prod_a,
        "prod_b": prod_b,
        "prod_svc": prod_svc,
        "admin": admin_ctx,
        "buyer": buyer_ctx,
        "lim": lim_ctx,
    }


@pytest.mark.asyncio
async def test_grn_partial_tolerance_duplicate_product_lines_service_and_currency(
    crm_offline_redis,
) -> None:
    """Verify partial GRNs, tolerances, duplicate-SKU PO lines, service 422, and FX 409."""
    reset_local_rate_limits()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            fx = await _seed_grn_fixture(db)
            org: Organization = fx["org"]  # type: ignore[assignment]
            wh: InvWarehouse = fx["wh"]  # type: ignore[assignment]
            prod_a: SalesProduct = fx["prod_a"]  # type: ignore[assignment]
            prod_b: SalesProduct = fx["prod_b"]  # type: ignore[assignment]
            prod_svc: SalesProduct = fx["prod_svc"]  # type: ignore[assignment]
            admin: TenantPrincipalContext = fx["admin"]  # type: ignore[assignment]
            buyer: TenantPrincipalContext = fx["buyer"]  # type: ignore[assignment]
            lim: TenantPrincipalContext = fx["lim"]  # type: ignore[assignment]

            sup = await create_supplier(
                db,
                principal=admin,
                payload=SupplierCreate(code="SUP-GRN", name="=ACME Parts"),
                idempotency_key=str(uuid4()),
            )

            # Create service-only PO -> approved -> cannot create GRN (422)
            svc_po = await create_purchase_order(
                db,
                principal=buyer,
                payload=PurchaseOrderCreate(
                    supplier_id=sup.id,
                    warehouse_id=wh.id,
                    lines=[
                        PurchaseOrderLineInput(
                            product_id=prod_svc.id,
                            quantity=Decimal("2.0000"),
                            unit_cost=Decimal("40.0000"),
                        )
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            svc_po = await approve_purchase_order(
                db,
                principal=admin,
                po_id=svc_po.id,
                payload=ProcurementVersionActionRequest(expected_version=1),
                idempotency_key=str(uuid4()),
            )
            with pytest.raises(AppError) as svc_exc:
                await create_goods_receipt(
                    db,
                    principal=buyer,
                    payload=GoodsReceiptCreate(
                        purchase_order_id=svc_po.id,
                        received_date=date.today(),
                        lines=[
                            GoodsReceiptLineInput(
                                po_line_id=svc_po.lines[0].id,
                                quantity_received=Decimal("1.0000"),
                            )
                        ],
                    ),
                    idempotency_key=str(uuid4()),
                )
            assert svc_exc.value.status_code == 422

            # PO with TWO distinct lines referencing prod_a (10% discount on line 1) + service line
            po = await create_purchase_order(
                db,
                principal=buyer,
                payload=PurchaseOrderCreate(
                    supplier_id=sup.id,
                    warehouse_id=wh.id,
                    lines=[
                        PurchaseOrderLineInput(
                            product_id=prod_a.id,
                            quantity=Decimal("10.0000"),
                            unit_cost=Decimal("20.0000"),
                            discount_pct=Decimal("10.00"),  # effective cost = 18.0000
                            over_receipt_tolerance_pct=Decimal("10.00"),  # max 11.0000
                        ),
                        PurchaseOrderLineInput(
                            product_id=prod_a.id,
                            quantity=Decimal("10.0000"),
                            unit_cost=Decimal("22.0000"),
                            over_receipt_tolerance_pct=Decimal("0.00"),
                        ),
                        PurchaseOrderLineInput(
                            product_id=prod_svc.id,
                            quantity=Decimal("1.0000"),
                            unit_cost=Decimal("50.0000"),
                        ),
                    ],
                ),
                idempotency_key=str(uuid4()),
            )

            # Draft PO cannot receive (409)
            with pytest.raises(ConflictError):
                await create_goods_receipt(
                    db,
                    principal=buyer,
                    payload=GoodsReceiptCreate(
                        purchase_order_id=po.id,
                        received_date=date.today(),
                        lines=[
                            GoodsReceiptLineInput(
                                po_line_id=po.lines[0].id,
                                quantity_received=Decimal("2.0000"),
                            )
                        ],
                    ),
                    idempotency_key=str(uuid4()),
                )

            po = await approve_purchase_order(
                db,
                principal=admin,
                po_id=po.id,
                payload=ProcurementVersionActionRequest(expected_version=1),
                idempotency_key=str(uuid4()),
            )
            assert po.version == 2

            # Limited user without orders:read_all gets 404 on buyer's PO / GRNs
            with pytest.raises(NotFoundError):
                await create_goods_receipt(
                    db,
                    principal=lim,
                    payload=GoodsReceiptCreate(
                        purchase_order_id=po.id,
                        received_date=date.today(),
                        lines=[
                            GoodsReceiptLineInput(
                                po_line_id=po.lines[0].id,
                                quantity_received=Decimal("2.0000"),
                            )
                        ],
                    ),
                    idempotency_key=str(uuid4()),
                )

            # Duplicate po_line_id -> 422; service line -> 422; over tolerance -> 409
            with pytest.raises(AppError) as dup_exc:
                await create_goods_receipt(
                    db,
                    principal=buyer,
                    payload=GoodsReceiptCreate(
                        purchase_order_id=po.id,
                        received_date=date.today(),
                        lines=[
                            GoodsReceiptLineInput(
                                po_line_id=po.lines[0].id, quantity_received=Decimal("1.0000")
                            ),
                            GoodsReceiptLineInput(
                                po_line_id=po.lines[0].id, quantity_received=Decimal("1.0000")
                            ),
                        ],
                    ),
                    idempotency_key=str(uuid4()),
                )
            assert dup_exc.value.status_code == 422

            with pytest.raises(AppError) as svc_line_exc:
                await create_goods_receipt(
                    db,
                    principal=buyer,
                    payload=GoodsReceiptCreate(
                        purchase_order_id=po.id,
                        received_date=date.today(),
                        lines=[
                            GoodsReceiptLineInput(
                                po_line_id=po.lines[2].id, quantity_received=Decimal("1.0000")
                            )
                        ],
                    ),
                    idempotency_key=str(uuid4()),
                )
            assert svc_line_exc.value.status_code == 422

            with pytest.raises(ConflictError):
                await create_goods_receipt(
                    db,
                    principal=buyer,
                    payload=GoodsReceiptCreate(
                        purchase_order_id=po.id,
                        received_date=date.today(),
                        lines=[
                            GoodsReceiptLineInput(
                                po_line_id=po.lines[0].id, quantity_received=Decimal("11.0001")
                            )
                        ],
                    ),
                    idempotency_key=str(uuid4()),
                )

            # Create GRN-1 receiving both prod_a PO lines (5 @ 18.0000 + 10 @ 22.0000)
            grn1 = await create_goods_receipt(
                db,
                principal=buyer,
                payload=GoodsReceiptCreate(
                    purchase_order_id=po.id,
                    received_date=date.today(),
                    supplier_delivery_ref="DN-100",
                    lines=[
                        GoodsReceiptLineInput(
                            po_line_id=po.lines[0].id, quantity_received=Decimal("4.0000")
                        ),
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            assert grn1.grn_number.startswith("GRN-")
            grn1 = await update_goods_receipt(
                db,
                principal=buyer,
                grn_id=grn1.id,
                payload=GoodsReceiptUpdate(
                    expected_version=1,
                    lines=[
                        GoodsReceiptLineInput(
                            po_line_id=po.lines[0].id, quantity_received=Decimal("5.0000")
                        ),
                        GoodsReceiptLineInput(
                            po_line_id=po.lines[1].id, quantity_received=Decimal("10.0000")
                        ),
                    ],
                ),
            )
            assert grn1.version == 2

            # Post GRN-1 -> partially_received, po.version bumps, WAC = (5*18 + 10*22)/15 = 20.6667
            post_key = str(uuid4())
            grn1 = await post_goods_receipt(
                db,
                principal=buyer,
                grn_id=grn1.id,
                payload=ProcurementVersionActionRequest(expected_version=2),
                idempotency_key=post_key,
            )
            assert grn1.status == "posted"
            assert grn1.lines[0].ledger_entry_id is not None
            assert grn1.lines[1].ledger_entry_id is not None

            # Idempotent replay on post works cleanly
            replayed_grn1 = await post_goods_receipt(
                db,
                principal=buyer,
                grn_id=grn1.id,
                payload=ProcurementVersionActionRequest(expected_version=2),
                idempotency_key=post_key,
            )
            assert replayed_grn1.id == grn1.id

            # Posted GRN is immutable against edit/delete (409)
            with pytest.raises(ConflictError):
                await update_goods_receipt(
                    db,
                    principal=buyer,
                    grn_id=grn1.id,
                    payload=GoodsReceiptUpdate(expected_version=3, supplier_delivery_ref="TAMPER"),
                )
            with pytest.raises(ConflictError):
                await delete_goods_receipt(db, principal=buyer, grn_id=grn1.id)

            po_after_1 = await get_purchase_order_detail(db, principal=buyer, po_id=po.id)
            assert po_after_1.status == "partially_received"
            assert po_after_1.version == 3

            bal_a = (
                await db.execute(
                    select(InvStockBalance).where(
                        InvStockBalance.tenant_id == org.id,
                        InvStockBalance.warehouse_id == wh.id,
                        InvStockBalance.product_id == prod_a.id,
                    )
                )
            ).scalar_one()
            assert bal_a.on_hand_qty == Decimal("15.0000")
            assert bal_a.wac_status == WacStatus.VALID.value
            assert bal_a.wac_unit_cost == Decimal("20.6667")
            assert bal_a.cost_currency == "USD"

            # Receive remaining 6.0000 on line 0 (5 + 6 = 11.0000 <= max) -> PO received
            grn2 = await create_goods_receipt(
                db,
                principal=buyer,
                payload=GoodsReceiptCreate(
                    purchase_order_id=po.id,
                    received_date=date.today(),
                    lines=[
                        GoodsReceiptLineInput(
                            po_line_id=po.lines[0].id, quantity_received=Decimal("6.0000")
                        )
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            grn2 = await post_goods_receipt(
                db,
                principal=buyer,
                grn_id=grn2.id,
                payload=ProcurementVersionActionRequest(expected_version=1),
                idempotency_key=str(uuid4()),
            )
            po_after_2 = await get_purchase_order_detail(db, principal=buyer, po_id=po.id)
            assert po_after_2.status == "received"
            assert po_after_2.version == 4

            # No new GRNs allowed once PO is received (409)
            with pytest.raises(ConflictError):
                await create_goods_receipt(
                    db,
                    principal=buyer,
                    payload=GoodsReceiptCreate(
                        purchase_order_id=po.id,
                        received_date=date.today(),
                        lines=[
                            GoodsReceiptLineInput(
                                po_line_id=po.lines[0].id, quantity_received=Decimal("0.5000")
                            )
                        ],
                    ),
                    idempotency_key=str(uuid4()),
                )

            # Different currency PO against positive USD stock fails on post with 409
            eur_po = await create_purchase_order(
                db,
                principal=buyer,
                payload=PurchaseOrderCreate(
                    supplier_id=sup.id,
                    warehouse_id=wh.id,
                    currency="EUR",
                    lines=[
                        PurchaseOrderLineInput(
                            product_id=prod_a.id,
                            quantity=Decimal("2.0000"),
                            unit_cost=Decimal("10.0000"),
                        )
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            eur_po = await approve_purchase_order(
                db,
                principal=admin,
                po_id=eur_po.id,
                payload=ProcurementVersionActionRequest(expected_version=1),
                idempotency_key=str(uuid4()),
            )
            eur_grn = await create_goods_receipt(
                db,
                principal=buyer,
                payload=GoodsReceiptCreate(
                    purchase_order_id=eur_po.id,
                    received_date=date.today(),
                    lines=[
                        GoodsReceiptLineInput(
                            po_line_id=eur_po.lines[0].id, quantity_received=Decimal("2.0000")
                        )
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            with pytest.raises(ConflictError):
                await post_goods_receipt(
                    db,
                    principal=buyer,
                    grn_id=eur_grn.id,
                    payload=ProcurementVersionActionRequest(expected_version=1),
                    idempotency_key=str(uuid4()),
                )

            # Limited user gets empty list & 404 on buyer GRN; buyer sees CSV export
            lim_items, lim_total = await list_goods_receipts(db, principal=lim)
            assert lim_total == 0
            assert lim_items == []
            with pytest.raises(NotFoundError):
                await get_goods_receipt_detail(db, principal=lim, grn_id=grn1.id)
            csv_text = await export_goods_receipts_csv(db, principal=buyer)
            assert "'=ACME Parts" in csv_text

            # Delete draft EUR GRN cleans up cleanly
            await delete_goods_receipt(db, principal=buyer, grn_id=eur_grn.id)
            assert prod_b.id is not None
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_grn_rts_reversal_valuation_negative_stock_and_closed_po() -> None:
    """Verify RTS valuation, reserved/negative stock, and PO updates."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            fx = await _seed_grn_fixture(db)
            org: Organization = fx["org"]  # type: ignore[assignment]
            settings: OrganizationSetting = fx["settings"]  # type: ignore[assignment]
            wh: InvWarehouse = fx["wh"]  # type: ignore[assignment]
            prod_a: SalesProduct = fx["prod_a"]  # type: ignore[assignment]
            prod_b: SalesProduct = fx["prod_b"]  # type: ignore[assignment]
            admin: TenantPrincipalContext = fx["admin"]  # type: ignore[assignment]
            buyer: TenantPrincipalContext = fx["buyer"]  # type: ignore[assignment]

            sup = await create_supplier(
                db,
                principal=admin,
                payload=SupplierCreate(code="SUP-RTS", name="RTS Supplier"),
                idempotency_key=str(uuid4()),
            )

            # Layer 1: PO1 10 @ $10.00
            po1 = await create_purchase_order(
                db,
                principal=buyer,
                payload=PurchaseOrderCreate(
                    supplier_id=sup.id,
                    warehouse_id=wh.id,
                    lines=[
                        PurchaseOrderLineInput(
                            product_id=prod_a.id,
                            quantity=Decimal("10.0000"),
                            unit_cost=Decimal("10.0000"),
                        )
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            po1 = await approve_purchase_order(
                db,
                principal=admin,
                po_id=po1.id,
                payload=ProcurementVersionActionRequest(expected_version=1),
                idempotency_key=str(uuid4()),
            )
            grn1 = await create_goods_receipt(
                db,
                principal=buyer,
                payload=GoodsReceiptCreate(
                    purchase_order_id=po1.id,
                    received_date=date.today(),
                    lines=[
                        GoodsReceiptLineInput(
                            po_line_id=po1.lines[0].id, quantity_received=Decimal("10.0000")
                        )
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            grn1 = await post_goods_receipt(
                db,
                principal=buyer,
                grn_id=grn1.id,
                payload=ProcurementVersionActionRequest(expected_version=1),
                idempotency_key=str(uuid4()),
            )

            # Layer 2: PO2 10 @ $20.00 -> WAC = $15.0000
            po2 = await create_purchase_order(
                db,
                principal=buyer,
                payload=PurchaseOrderCreate(
                    supplier_id=sup.id,
                    warehouse_id=wh.id,
                    lines=[
                        PurchaseOrderLineInput(
                            product_id=prod_a.id,
                            quantity=Decimal("10.0000"),
                            unit_cost=Decimal("20.0000"),
                        )
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            po2 = await approve_purchase_order(
                db,
                principal=admin,
                po_id=po2.id,
                payload=ProcurementVersionActionRequest(expected_version=1),
                idempotency_key=str(uuid4()),
            )
            grn2 = await create_goods_receipt(
                db,
                principal=buyer,
                payload=GoodsReceiptCreate(
                    purchase_order_id=po2.id,
                    received_date=date.today(),
                    lines=[
                        GoodsReceiptLineInput(
                            po_line_id=po2.lines[0].id, quantity_received=Decimal("10.0000")
                        )
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            grn2 = await post_goods_receipt(
                db,
                principal=buyer,
                grn_id=grn2.id,
                payload=ProcurementVersionActionRequest(expected_version=1),
                idempotency_key=str(uuid4()),
            )

            # Reverse 4 units on GRN1: commercial=10.0000, valuation=15.0000, on_hand=16, WAC=15
            rev1 = await reverse_goods_receipt(
                db,
                principal=buyer,
                grn_id=grn1.id,
                payload=GoodsReceiptReverseRequest(
                    expected_version=2,
                    reason="Damaged batch",
                    lines=[
                        GoodsReceiptReversalLineInput(
                            grn_line_id=grn1.lines[0].id,
                            quantity_returned=Decimal("4.0000"),
                        )
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            assert rev1.version == 3
            assert rev1.lines[0].returned_qty == Decimal("4.0000")
            assert len(rev1.reversals) == 1
            rts = rev1.reversals[0]
            assert rts.reversal_number.startswith("RTS-")
            assert rts.lines[0].commercial_unit_cost == Decimal("10.0000")
            assert rts.lines[0].valuation_unit_cost == Decimal("15.0000")
            assert rts.lines[0].valuation_currency == "USD"

            bal_a = (
                await db.execute(
                    select(InvStockBalance).where(
                        InvStockBalance.tenant_id == org.id,
                        InvStockBalance.warehouse_id == wh.id,
                        InvStockBalance.product_id == prod_a.id,
                    )
                )
            ).scalar_one()
            assert bal_a.on_hand_qty == Decimal("16.0000")
            assert bal_a.wac_unit_cost == Decimal("15.0000")

            # PO1 stepped back to partially_received and version bumped (3 -> 4)
            po1_after = await get_purchase_order_detail(db, principal=buyer, po_id=po1.id)
            assert po1_after.status == "partially_received"
            assert po1_after.lines[0].received_qty == Decimal("6.0000")
            assert po1_after.version == 4

            # Close PO1, then reverse another 2 units -> PO1 stays 'closed' and version bumps
            await close_purchase_order(
                db,
                principal=admin,
                po_id=po1.id,
                payload=PurchaseOrderReasonActionRequest(
                    expected_version=4, reason="No replacement expected"
                ),
                idempotency_key=str(uuid4()),
            )
            rev1_b = await reverse_goods_receipt(
                db,
                principal=buyer,
                grn_id=grn1.id,
                payload=GoodsReceiptReverseRequest(
                    expected_version=3,
                    reason="Second return after close",
                    lines=[
                        GoodsReceiptReversalLineInput(
                            grn_line_id=grn1.lines[0].id,
                            quantity_returned=Decimal("2.0000"),
                        )
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            assert rev1_b.lines[0].returned_qty == Decimal("6.0000")
            po1_closed = await get_purchase_order_detail(db, principal=buyer, po_id=po1.id)
            assert po1_closed.status == "closed"
            assert po1_closed.lines[0].received_qty == Decimal("4.0000")
            assert po1_closed.version == 6

            # Exceeding remaining returnable quantity (only 4 left on GRN1) -> 409
            with pytest.raises(ConflictError):
                await reverse_goods_receipt(
                    db,
                    principal=buyer,
                    grn_id=grn1.id,
                    payload=GoodsReceiptReverseRequest(
                        expected_version=4,
                        reason="Too many",
                        lines=[
                            GoodsReceiptReversalLineInput(
                                grn_line_id=grn1.lines[0].id,
                                quantity_returned=Decimal("5.0000"),
                            )
                        ],
                    ),
                    idempotency_key=str(uuid4()),
                )

            # Reserved stock blocks return when allow_negative_stock=False (on_hand=14, reserve=12)
            bal_a.reserved_qty = Decimal("12.0000")
            db.add(
                InvStockReservation(
                    tenant_id=org.id,
                    warehouse_id=wh.id,
                    product_id=prod_a.id,
                    order_id=uuid4(),
                    order_line_id=uuid4(),
                    reserved_qty=Decimal("12.0000"),
                )
            )
            await db.flush()
            with pytest.raises(ConflictError):
                await reverse_goods_receipt(
                    db,
                    principal=buyer,
                    grn_id=grn2.id,
                    payload=GoodsReceiptReverseRequest(
                        expected_version=2,
                        reason="Blocked by reservation",
                        lines=[
                            GoodsReceiptReversalLineInput(
                                grn_line_id=grn2.lines[0].id,
                                quantity_returned=Decimal("5.0000"),
                            )
                        ],
                    ),
                    idempotency_key=str(uuid4()),
                )

            # Enable allow_negative_stock & drain full stock negative on RTS
            settings.allow_negative_stock = True
            await db.flush()
            bal_a.on_hand_qty = Decimal("3.0000")
            bal_a.reserved_qty = Decimal("0.0000")
            await db.flush()
            await reverse_goods_receipt(
                db,
                principal=buyer,
                grn_id=grn2.id,
                payload=GoodsReceiptReverseRequest(
                    expected_version=2,
                    reason="Full supplier credit despite sales",
                    lines=[
                        GoodsReceiptReversalLineInput(
                            grn_line_id=grn2.lines[0].id,
                            quantity_returned=Decimal("10.0000"),
                        )
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            await db.refresh(bal_a)
            assert bal_a.on_hand_qty == Decimal("-7.0000")
            assert bal_a.wac_status == WacStatus.UNINITIALIZED.value
            assert bal_a.wac_unit_cost is None

            # Verify incomplete stock balance yields NULL valuation_unit_cost on RTS
            bal_b = (
                await ensure_and_lock_stock_balances(
                    db, tenant_id=org.id, pairs=[(wh.id, prod_b.id)]
                )
            )[(wh.id, prod_b.id)]
            await apply_stock_movement(
                db,
                tenant_id=org.id,
                balance=bal_b,
                warehouse=wh,
                product=prod_b,
                movement_type=StockMovementType.OPENING_BALANCE,
                quantity_delta=Decimal("5.0000"),
                allow_negative_stock=False,
                unit_cost=None,
                currency=None,
                reference_type=StockReferenceType.OPENING,
            )
            po3 = await create_purchase_order(
                db,
                principal=buyer,
                payload=PurchaseOrderCreate(
                    supplier_id=sup.id,
                    warehouse_id=wh.id,
                    lines=[
                        PurchaseOrderLineInput(
                            product_id=prod_b.id,
                            quantity=Decimal("5.0000"),
                            unit_cost=Decimal("30.0000"),
                        )
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            po3 = await approve_purchase_order(
                db,
                principal=admin,
                po_id=po3.id,
                payload=ProcurementVersionActionRequest(expected_version=1),
                idempotency_key=str(uuid4()),
            )
            grn3 = await create_goods_receipt(
                db,
                principal=buyer,
                payload=GoodsReceiptCreate(
                    purchase_order_id=po3.id,
                    received_date=date.today(),
                    lines=[
                        GoodsReceiptLineInput(
                            po_line_id=po3.lines[0].id, quantity_received=Decimal("5.0000")
                        )
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            grn3 = await post_goods_receipt(
                db,
                principal=buyer,
                grn_id=grn3.id,
                payload=ProcurementVersionActionRequest(expected_version=1),
                idempotency_key=str(uuid4()),
            )
            grn3_rev = await reverse_goods_receipt(
                db,
                principal=buyer,
                grn_id=grn3.id,
                payload=GoodsReceiptReverseRequest(
                    expected_version=2,
                    reason="Incomplete valuation audit check",
                    lines=[
                        GoodsReceiptReversalLineInput(
                            grn_line_id=grn3.lines[0].id, quantity_returned=Decimal("2.0000")
                        )
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            assert grn3_rev.reversals[0].lines[0].commercial_unit_cost == Decimal("30.0000")
            assert grn3_rev.reversals[0].lines[0].valuation_unit_cost is None
            assert grn3_rev.reversals[0].lines[0].valuation_currency is None

            # Verify no free-text reversal reason in AuditLog
            rev_audits = list(
                (
                    await db.execute(
                        select(AuditLog).where(
                            AuditLog.tenant_id == org.id,
                            AuditLog.action == "procurement.goods_receipt.reversed",
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(rev_audits) >= 1
            for a in rev_audits:
                assert "Incomplete valuation audit check" not in str(a.metadata_json)

            # Verify ledger has return_to_supplier entries
            rts_ledgers = list(
                (
                    await db.execute(
                        select(InvStockLedger).where(
                            InvStockLedger.tenant_id == org.id,
                            InvStockLedger.movement_type
                            == StockMovementType.RETURN_TO_SUPPLIER.value,
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(rts_ledgers) == 4
    finally:
        await engine.dispose()
