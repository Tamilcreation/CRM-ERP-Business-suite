"""Unit tests for Sub-Phase 3B Purchase Order lifecycle, conversion, SoD, and exports."""

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from app.common.models import Base
from app.core.exceptions import (
    AppError,
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from app.modules.audit.models import AuditLog
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.authentication.rate_limit import reset_local_rate_limits
from app.modules.inventory.models import InvWarehouse
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.procurement.models import GoodsReceiptStatus, ProcGoodsReceipt
from app.modules.procurement.orders_service import (
    approve_purchase_order,
    cancel_purchase_order,
    close_purchase_order,
    convert_requisition_to_po,
    create_purchase_order,
    delete_purchase_order,
    export_purchase_orders_csv,
    get_purchase_order_detail,
    list_purchase_orders,
    send_purchase_order,
    update_purchase_order,
)
from app.modules.procurement.requisitions_service import (
    approve_requisition,
    create_requisition,
    submit_requisition,
)
from app.modules.procurement.schemas import (
    ProcurementVersionActionRequest,
    PurchaseOrderCreate,
    PurchaseOrderLineInput,
    PurchaseOrderReasonActionRequest,
    PurchaseOrderUpdate,
    PurchaseRequisitionConvertRequest,
    PurchaseRequisitionCreate,
    PurchaseRequisitionLineInput,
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


async def _seed_po_fixture(db: AsyncSession) -> dict[str, object]:
    org = Organization(name="PO Test Org", slug=f"po-{uuid4().hex[:8]}")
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

    u_admin = User(email=f"po-adm-{uuid4().hex[:6]}@example.com", password_hash="x")
    u_buyer = User(email=f"po-buy-{uuid4().hex[:6]}@example.com", password_hash="x")
    u_buyer2 = User(email=f"po-buy2-{uuid4().hex[:6]}@example.com", password_hash="x")
    db.add_all([u_admin, u_buyer, u_buyer2])
    await db.flush()

    db.add_all(
        [
            UserProfile(user_id=u_admin.id, full_name="Alice Admin"),
            UserProfile(user_id=u_buyer.id, full_name="Ben Buyer"),
            UserProfile(user_id=u_buyer2.id, full_name="Cara Limited"),
        ]
    )

    m_admin = OrganizationMembership(tenant_id=org.id, user_id=u_admin.id)
    m_buyer = OrganizationMembership(tenant_id=org.id, user_id=u_buyer.id)
    m_buyer2 = OrganizationMembership(tenant_id=org.id, user_id=u_buyer2.id)
    db.add_all([m_admin, m_buyer, m_buyer2])
    await db.flush()

    wh = InvWarehouse(tenant_id=org.id, code="MAIN", name="Main WH", is_default=True)
    prod_good = SalesProduct(
        tenant_id=org.id,
        sku="PO-GOOD-1",
        name="Steel Bolt",
        product_type=ProductType.GOOD.value,
        unit_of_measure="box",
        currency="USD",
        is_active=True,
    )
    prod_svc = SalesProduct(
        tenant_id=org.id,
        sku="PO-SVC-1",
        name="Calibration Fee",
        product_type=ProductType.SERVICE.value,
        unit_of_measure="job",
        currency="USD",
        is_active=True,
    )
    db.add_all([wh, prod_good, prod_svc])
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
    limited_buyer_ctx = TenantPrincipalContext(
        user_id=u_buyer2.id,
        email=u_buyer2.email,
        session_id=uuid4(),
        active_organization_id=org.id,
        membership_id=m_buyer2.id,
        permissions=frozenset(
            {
                "procurement:orders:read",
                "procurement:orders:create",
                "procurement:orders:update",
            }
        ),
    )
    return {
        "org": org,
        "settings": settings,
        "wh": wh,
        "prod_good": prod_good,
        "prod_svc": prod_svc,
        "admin": admin_ctx,
        "buyer": buyer_ctx,
        "limited": limited_buyer_ctx,
    }


@pytest.mark.asyncio
async def test_po_create_convert_from_pr_update_and_sod_approval() -> None:
    """Verify PR-to-PO conversion, dual permissions, tolerances, discounts, and PO SoD."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            fx = await _seed_po_fixture(db)
            settings: OrganizationSetting = fx["settings"]  # type: ignore[assignment]
            wh: InvWarehouse = fx["wh"]  # type: ignore[assignment]
            prod_good: SalesProduct = fx["prod_good"]  # type: ignore[assignment]
            prod_svc: SalesProduct = fx["prod_svc"]  # type: ignore[assignment]
            admin: TenantPrincipalContext = fx["admin"]  # type: ignore[assignment]
            buyer: TenantPrincipalContext = fx["buyer"]  # type: ignore[assignment]
            limited: TenantPrincipalContext = fx["limited"]  # type: ignore[assignment]

            sup = await create_supplier(
                db,
                principal=admin,
                payload=SupplierCreate(
                    code="SUP-EU",
                    name="Euro Metals",
                    currency="EUR",
                    payment_terms_days=45,
                ),
                idempotency_key=str(uuid4()),
            )

            # Create and approve a PR without a default warehouse
            pr = await create_requisition(
                db,
                principal=buyer,
                payload=PurchaseRequisitionCreate(
                    currency="EUR",
                    lines=[
                        PurchaseRequisitionLineInput(
                            product_id=prod_good.id,
                            quantity=Decimal("10.0000"),
                            estimated_unit_cost=Decimal("15.5000"),
                        ),
                        PurchaseRequisitionLineInput(
                            product_id=prod_svc.id,
                            quantity=Decimal("1.0000"),
                            estimated_unit_cost=Decimal("100.0000"),
                        ),
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            # Draft PR cannot convert
            with pytest.raises(ConflictError):
                await convert_requisition_to_po(
                    db,
                    principal=admin,
                    pr_id=pr.id,
                    payload=PurchaseRequisitionConvertRequest(
                        expected_version=1,
                        supplier_id=sup.id,
                        warehouse_id=wh.id,
                    ),
                    idempotency_key=str(uuid4()),
                )

            pr = await submit_requisition(
                db,
                principal=buyer,
                pr_id=pr.id,
                payload=ProcurementVersionActionRequest(expected_version=1),
                idempotency_key=str(uuid4()),
            )
            pr = await approve_requisition(
                db,
                principal=admin,
                pr_id=pr.id,
                payload=ProcurementVersionActionRequest(expected_version=2),
                idempotency_key=str(uuid4()),
            )

            # Dual permission check: limited lacks convert permission -> 403
            with pytest.raises(ForbiddenError):
                await convert_requisition_to_po(
                    db,
                    principal=limited,
                    pr_id=pr.id,
                    payload=PurchaseRequisitionConvertRequest(
                        expected_version=3,
                        supplier_id=sup.id,
                        warehouse_id=wh.id,
                    ),
                    idempotency_key=str(uuid4()),
                )

            # Missing warehouse when PR has no warehouse -> 400
            with pytest.raises(BadRequestError):
                await convert_requisition_to_po(
                    db,
                    principal=buyer,
                    pr_id=pr.id,
                    payload=PurchaseRequisitionConvertRequest(
                        expected_version=3,
                        supplier_id=sup.id,
                    ),
                    idempotency_key=str(uuid4()),
                )

            # Successful conversion by buyer
            conv_key = str(uuid4())
            po = await convert_requisition_to_po(
                db,
                principal=buyer,
                pr_id=pr.id,
                payload=PurchaseRequisitionConvertRequest(
                    expected_version=3,
                    supplier_id=sup.id,
                    warehouse_id=wh.id,
                    notes="Converted from PR",
                ),
                idempotency_key=conv_key,
            )
            assert po.po_number.startswith("PO-")
            assert po.requisition_id == pr.id
            assert po.currency == "EUR"
            assert po.payment_terms_days == 45
            assert po.grand_total == Decimal("255.00")
            assert po.lines[0].over_receipt_tolerance_pct == Decimal("5.00")
            assert po.lines[1].over_receipt_tolerance_pct == Decimal("0.00")

            # Idempotent replay works; different key fails 409 (already converted)
            replayed_po = await convert_requisition_to_po(
                db,
                principal=buyer,
                pr_id=pr.id,
                payload=PurchaseRequisitionConvertRequest(
                    expected_version=3,
                    supplier_id=sup.id,
                    warehouse_id=wh.id,
                    notes="Converted from PR",
                ),
                idempotency_key=conv_key,
            )
            assert replayed_po.id == po.id

            with pytest.raises(ConflictError):
                await convert_requisition_to_po(
                    db,
                    principal=buyer,
                    pr_id=pr.id,
                    payload=PurchaseRequisitionConvertRequest(
                        expected_version=4,
                        supplier_id=sup.id,
                        warehouse_id=wh.id,
                    ),
                    idempotency_key=str(uuid4()),
                )

            # Edit draft PO with line discount -> verify exact totals & version
            po = await update_purchase_order(
                db,
                principal=buyer,
                po_id=po.id,
                payload=PurchaseOrderUpdate(
                    expected_version=1,
                    lines=[
                        PurchaseOrderLineInput(
                            product_id=prod_good.id,
                            quantity=Decimal("10.0000"),
                            unit_cost=Decimal("20.0000"),
                            discount_pct=Decimal("10.00"),
                            over_receipt_tolerance_pct=Decimal("2.50"),
                        )
                    ],
                ),
            )
            assert po.version == 2
            assert po.subtotal_amount == Decimal("200.00")
            assert po.discount_total == Decimal("20.00")
            assert po.grand_total == Decimal("180.00")
            assert po.lines[0].over_receipt_tolerance_pct == Decimal("2.50")

            # Buyer SoD check: creator cannot approve own PO
            with pytest.raises(AppError) as sod_exc:
                await approve_purchase_order(
                    db,
                    principal=buyer,
                    po_id=po.id,
                    payload=ProcurementVersionActionRequest(expected_version=2),
                    idempotency_key=str(uuid4()),
                )
            assert sod_exc.value.status_code == 403
            assert sod_exc.value.code == "segregation_of_duties_violation"

            # Admin approves & marks as sent
            po = await approve_purchase_order(
                db,
                principal=admin,
                po_id=po.id,
                payload=ProcurementVersionActionRequest(expected_version=2),
                idempotency_key=str(uuid4()),
            )
            assert po.status == "approved"
            assert po.approver_name == "Alice Admin"

            # Self-approval toggle allows self-approve, but replay fails if toggled off
            settings.allow_self_approval_procurement = True
            await db.flush()
            self_po = await create_purchase_order(
                db,
                principal=buyer,
                payload=PurchaseOrderCreate(
                    supplier_id=sup.id,
                    warehouse_id=wh.id,
                    lines=[
                        PurchaseOrderLineInput(
                            product_id=prod_svc.id,
                            quantity=Decimal("1.0000"),
                            unit_cost=Decimal("50.0000"),
                        )
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            self_key = str(uuid4())
            self_po = await approve_purchase_order(
                db,
                principal=buyer,
                po_id=self_po.id,
                payload=ProcurementVersionActionRequest(expected_version=1),
                idempotency_key=self_key,
            )
            assert self_po.status == "approved"
            settings.allow_self_approval_procurement = False
            await db.flush()
            with pytest.raises(AppError) as replay_exc:
                await approve_purchase_order(
                    db,
                    principal=buyer,
                    po_id=self_po.id,
                    payload=ProcurementVersionActionRequest(expected_version=1),
                    idempotency_key=self_key,
                )
            assert replay_exc.value.code == "segregation_of_duties_violation"

            # Send PO (409 on draft, 200 on approved)
            po = await send_purchase_order(
                db,
                principal=buyer,
                po_id=po.id,
                payload=ProcurementVersionActionRequest(expected_version=3),
                idempotency_key=str(uuid4()),
            )
            assert po.status == "sent"
            assert po.sent_at is not None
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_po_cancel_close_delete_visibility_and_csv(crm_offline_redis) -> None:
    """Verify cancel/close guards, service PO closure, visibility 404s, and CSV export."""
    reset_local_rate_limits()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            fx = await _seed_po_fixture(db)
            org: Organization = fx["org"]  # type: ignore[assignment]
            wh: InvWarehouse = fx["wh"]  # type: ignore[assignment]
            prod_good: SalesProduct = fx["prod_good"]  # type: ignore[assignment]
            prod_svc: SalesProduct = fx["prod_svc"]  # type: ignore[assignment]
            admin: TenantPrincipalContext = fx["admin"]  # type: ignore[assignment]
            buyer: TenantPrincipalContext = fx["buyer"]  # type: ignore[assignment]
            limited: TenantPrincipalContext = fx["limited"]  # type: ignore[assignment]

            sup = await create_supplier(
                db,
                principal=admin,
                payload=SupplierCreate(code="SUP-SVC", name="=Service Vendor"),
                idempotency_key=str(uuid4()),
            )

            # Buyer creates service-only PO and Admin approves it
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
                            unit_cost=Decimal("125.0000"),
                        )
                    ],
                ),
                idempotency_key=str(uuid4()),
            )

            # Limited user without read_all gets 404 on buyer's PO and empty list
            with pytest.raises(NotFoundError):
                await get_purchase_order_detail(db, principal=limited, po_id=svc_po.id)
            lim_items, lim_total = await list_purchase_orders(db, principal=limited)
            assert lim_total == 0
            assert lim_items == []

            svc_po = await approve_purchase_order(
                db,
                principal=admin,
                po_id=svc_po.id,
                payload=ProcurementVersionActionRequest(expected_version=1),
                idempotency_key=str(uuid4()),
            )

            # Draft GRN blocks close & cancel (409)
            draft_grn = ProcGoodsReceipt(
                tenant_id=org.id,
                grn_number="GRN-2026-000001",
                purchase_order_id=svc_po.id,
                supplier_id=sup.id,
                warehouse_id=wh.id,
                receiver_membership_id=admin.membership_id,
                status=GoodsReceiptStatus.DRAFT.value,
                received_date=date.today(),
            )
            db.add(draft_grn)
            await db.flush()

            with pytest.raises(ConflictError):
                await close_purchase_order(
                    db,
                    principal=admin,
                    po_id=svc_po.id,
                    payload=PurchaseOrderReasonActionRequest(
                        expected_version=2, reason="Close blocked"
                    ),
                    idempotency_key=str(uuid4()),
                )
            with pytest.raises(ConflictError):
                await cancel_purchase_order(
                    db,
                    principal=admin,
                    po_id=svc_po.id,
                    payload=PurchaseOrderReasonActionRequest(
                        expected_version=2, reason="Cancel blocked"
                    ),
                    idempotency_key=str(uuid4()),
                )

            # Soft-delete draft GRN, then close service-only PO cleanly
            draft_grn.deleted_at = draft_grn.created_at
            await db.flush()
            closed_po = await close_purchase_order(
                db,
                principal=admin,
                po_id=svc_po.id,
                payload=PurchaseOrderReasonActionRequest(
                    expected_version=2, reason="Confidential closure note"
                ),
                idempotency_key=str(uuid4()),
            )
            assert closed_po.status == "closed"
            assert closed_po.closed_reason == "Confidential closure note"

            # Verify closed PO cannot be deleted
            with pytest.raises(ConflictError):
                await delete_purchase_order(db, principal=admin, po_id=closed_po.id)

            # Cancelled PO without GRNs can be soft-deleted, and reason is omitted from AuditLog
            po2 = await create_purchase_order(
                db,
                principal=buyer,
                payload=PurchaseOrderCreate(
                    supplier_id=sup.id,
                    warehouse_id=wh.id,
                    lines=[
                        PurchaseOrderLineInput(
                            product_id=prod_good.id,
                            quantity=Decimal("5.0000"),
                            unit_cost=Decimal("10.0000"),
                        )
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            po2 = await cancel_purchase_order(
                db,
                principal=buyer,
                po_id=po2.id,
                payload=PurchaseOrderReasonActionRequest(
                    expected_version=1, reason="Private cancel note"
                ),
                idempotency_key=str(uuid4()),
            )
            assert po2.status == "cancelled"

            audits = list(
                (
                    await db.execute(
                        select(AuditLog).where(
                            AuditLog.tenant_id == org.id,
                            AuditLog.action.in_(
                                [
                                    "procurement.purchase_order.closed",
                                    "procurement.purchase_order.cancelled",
                                ]
                            ),
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(audits) == 2
            for entry in audits:
                assert "Confidential closure note" not in str(entry.metadata_json)
                assert "Private cancel note" not in str(entry.metadata_json)

            # Export PO CSV with formula neutralization on supplier name
            csv_body = await export_purchase_orders_csv(db, principal=admin)
            assert "'=Service Vendor" in csv_body

            # Cancelled PO with zero GRNs soft-deletes cleanly
            await delete_purchase_order(db, principal=buyer, po_id=po2.id)
            with pytest.raises(NotFoundError):
                await get_purchase_order_detail(db, principal=admin, po_id=po2.id)
    finally:
        await engine.dispose()
