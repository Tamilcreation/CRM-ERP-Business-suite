"""Unit tests for Sub-Phase 3B Suppliers, Purchase Requisitions, and 3A/2E delete guards."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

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
from app.modules.inventory.warehouses_service import delete_warehouse
from app.modules.organizations.models import Organization, OrganizationSetting
from app.modules.procurement.models import (
    GoodsReceiptStatus,
    ProcGoodsReceipt,
    ProcPurchaseOrder,
    PurchaseOrderStatus,
)
from app.modules.procurement.requisitions_service import (
    approve_requisition,
    create_requisition,
    delete_requisition,
    get_requisition_detail,
    list_requisitions,
    reject_requisition,
    submit_requisition,
    update_requisition,
)
from app.modules.procurement.schemas import (
    ProcurementVersionActionRequest,
    PurchaseRequisitionCreate,
    PurchaseRequisitionLineInput,
    PurchaseRequisitionRejectRequest,
    PurchaseRequisitionUpdate,
    SupplierCreate,
    SupplierUpdate,
)
from app.modules.procurement.suppliers_service import (
    create_supplier,
    delete_supplier,
    export_suppliers_csv,
    get_supplier,
    list_suppliers,
    update_supplier,
)
from app.modules.rbac.catalog import (
    ORG_ADMIN_PERMISSION_CODES,
    PROCUREMENT_3B_PERMISSION_CODES,
    SALES_REP_PERMISSION_CODES,
)
from app.modules.sales.catalog_service import delete_product
from app.modules.sales.models import ProductType, SalesProduct
from app.modules.users.models import OrganizationMembership, User, UserProfile
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


async def _seed_procurement_fixture(db: AsyncSession) -> dict[str, object]:
    org = Organization(name="Proc Test Org", slug=f"proc-{uuid4().hex[:8]}")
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

    u_admin = User(email=f"admin-{uuid4().hex[:6]}@example.com", password_hash="x")
    u_mgr = User(email=f"mgr-{uuid4().hex[:6]}@example.com", password_hash="x")
    u_rep1 = User(email=f"rep1-{uuid4().hex[:6]}@example.com", password_hash="x")
    u_rep2 = User(email=f"rep2-{uuid4().hex[:6]}@example.com", password_hash="x")
    db.add_all([u_admin, u_mgr, u_rep1, u_rep2])
    await db.flush()

    db.add_all(
        [
            UserProfile(user_id=u_admin.id, full_name="Alice Admin"),
            UserProfile(user_id=u_mgr.id, full_name="Bob Manager"),
            UserProfile(user_id=u_rep1.id, full_name="Rita Rep1"),
            UserProfile(user_id=u_rep2.id, full_name="Sam Rep2"),
        ]
    )

    m_admin = OrganizationMembership(tenant_id=org.id, user_id=u_admin.id)
    m_mgr = OrganizationMembership(tenant_id=org.id, user_id=u_mgr.id)
    m_rep1 = OrganizationMembership(tenant_id=org.id, user_id=u_rep1.id)
    m_rep2 = OrganizationMembership(tenant_id=org.id, user_id=u_rep2.id)
    db.add_all([m_admin, m_mgr, m_rep1, m_rep2])
    await db.flush()

    wh_main = InvWarehouse(tenant_id=org.id, code="MAIN", name="Main Warehouse", is_default=True)
    wh_east = InvWarehouse(tenant_id=org.id, code="EAST", name="East Depot", is_default=False)
    prod_good = SalesProduct(
        tenant_id=org.id,
        sku="SKU-GOOD-1",
        name="Widget A",
        product_type=ProductType.GOOD.value,
        unit_of_measure="pcs",
        currency="USD",
        is_active=True,
    )
    prod_svc = SalesProduct(
        tenant_id=org.id,
        sku="SKU-SVC-1",
        name="Install Service",
        product_type=ProductType.SERVICE.value,
        unit_of_measure="hrs",
        currency="USD",
        is_active=True,
    )
    db.add_all([wh_main, wh_east, prod_good, prod_svc])
    await db.flush()

    admin_ctx = TenantPrincipalContext(
        user_id=u_admin.id,
        email=u_admin.email,
        session_id=uuid4(),
        active_organization_id=org.id,
        membership_id=m_admin.id,
        permissions=frozenset(ORG_ADMIN_PERMISSION_CODES),
    )
    mgr_ctx = TenantPrincipalContext(
        user_id=u_mgr.id,
        email=u_mgr.email,
        session_id=uuid4(),
        active_organization_id=org.id,
        membership_id=m_mgr.id,
        permissions=frozenset(PROCUREMENT_3B_PERMISSION_CODES),
    )
    rep1_ctx = TenantPrincipalContext(
        user_id=u_rep1.id,
        email=u_rep1.email,
        session_id=uuid4(),
        active_organization_id=org.id,
        membership_id=m_rep1.id,
        permissions=frozenset(SALES_REP_PERMISSION_CODES),
    )
    rep2_ctx = TenantPrincipalContext(
        user_id=u_rep2.id,
        email=u_rep2.email,
        session_id=uuid4(),
        active_organization_id=org.id,
        membership_id=m_rep2.id,
        permissions=frozenset(SALES_REP_PERMISSION_CODES),
    )
    return {
        "org": org,
        "settings": settings,
        "wh_main": wh_main,
        "wh_east": wh_east,
        "prod_good": prod_good,
        "prod_svc": prod_svc,
        "admin": admin_ctx,
        "mgr": mgr_ctx,
        "rep1": rep1_ctx,
        "rep2": rep2_ctx,
    }


@pytest.mark.asyncio
async def test_supplier_crud_idempotency_replay_guards_and_csv(crm_offline_redis) -> None:
    """Verify supplier idempotency, replay reauth, version lock, delete guards, and CSV export."""
    reset_local_rate_limits()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            fx = await _seed_procurement_fixture(db)
            org: Organization = fx["org"]  # type: ignore[assignment]
            admin: TenantPrincipalContext = fx["admin"]  # type: ignore[assignment]
            rep1: TenantPrincipalContext = fx["rep1"]  # type: ignore[assignment]
            wh_east: InvWarehouse = fx["wh_east"]  # type: ignore[assignment]
            prod_good: SalesProduct = fx["prod_good"]  # type: ignore[assignment]

            # Missing Idempotency-Key -> 400
            with pytest.raises(BadRequestError):
                await create_supplier(
                    db,
                    principal=admin,
                    payload=SupplierCreate(code="sup-01", name="Acme Supply"),
                    idempotency_key=None,
                )

            # Create with mandatory Idempotency-Key & org currency fallback
            idem_key = f"sup-create-{uuid4()}"
            created = await create_supplier(
                db,
                principal=admin,
                payload=SupplierCreate(code="sup-01", name="=CMD|'/C calc'!A0"),
                idempotency_key=idem_key,
            )
            assert created.code == "SUP-01"
            assert created.currency == "USD"
            assert created.version == 1

            # Replay returns exact stored payload
            replayed = await create_supplier(
                db,
                principal=admin,
                payload=SupplierCreate(code="sup-01", name="=CMD|'/C calc'!A0"),
                idempotency_key=idem_key,
            )
            assert replayed.id == created.id

            # Replay with revoked permission -> 403
            with pytest.raises(ForbiddenError):
                await create_supplier(
                    db,
                    principal=rep1,
                    payload=SupplierCreate(code="sup-01", name="=CMD|'/C calc'!A0"),
                    idempotency_key=idem_key,
                )

            # Case-insensitive duplicate -> 409
            with pytest.raises(ConflictError):
                await create_supplier(
                    db,
                    principal=admin,
                    payload=SupplierCreate(code="SUP-01", name="Duplicate Supplier"),
                    idempotency_key=str(uuid4()),
                )

            # Explicit null on non-nullable PATCH field rejected by schema
            with pytest.raises(ValidationError):
                SupplierUpdate(expected_version=1, name=None)

            # Update with stale version -> 409; valid update succeeds
            with pytest.raises(ConflictError):
                await update_supplier(
                    db,
                    principal=admin,
                    supplier_id=created.id,
                    payload=SupplierUpdate(expected_version=99, legal_name="Acme LLC"),
                )

            updated = await update_supplier(
                db,
                principal=admin,
                supplier_id=created.id,
                payload=SupplierUpdate(
                    expected_version=1,
                    legal_name="Acme Corp",
                    currency="EUR",
                ),
            )
            assert updated.version == 2
            assert updated.legal_name == "Acme Corp"
            assert updated.currency == "EUR"

            # Search & CSV export formula neutralization
            items, total = await list_suppliers(db, tenant_id=org.id, currency="eur", q="SUP-01")
            assert total == 1
            assert items[0].id == created.id
            fetched = await get_supplier(db, tenant_id=org.id, supplier_id=created.id)
            assert fetched.legal_name == "Acme Corp"

            csv_body = await export_suppliers_csv(db, principal=admin, q="SUP-01")
            assert "'=CMD|'/C calc'!A0" in csv_body

            # Delete guard: open PO blocks deletion (409)
            po = ProcPurchaseOrder(
                tenant_id=org.id,
                po_number="PO-2026-000001",
                supplier_id=created.id,
                warehouse_id=wh_east.id,
                creator_membership_id=admin.membership_id,
                status=PurchaseOrderStatus.DRAFT.value,
                currency="EUR",
            )
            db.add(po)
            await db.flush()
            with pytest.raises(ConflictError):
                await delete_supplier(db, principal=admin, supplier_id=created.id)

            # Cancelled PO clears PO guard, but draft GRN still blocks
            po.status = PurchaseOrderStatus.CANCELLED.value
            grn = ProcGoodsReceipt(
                tenant_id=org.id,
                grn_number="GRN-2026-000001",
                purchase_order_id=po.id,
                supplier_id=created.id,
                warehouse_id=wh_east.id,
                receiver_membership_id=admin.membership_id,
                status=GoodsReceiptStatus.DRAFT.value,
                received_date=date.today(),
            )
            db.add(grn)
            await db.flush()
            with pytest.raises(ConflictError):
                await delete_supplier(db, principal=admin, supplier_id=created.id)

            # Once GRN posted, supplier soft-delete succeeds; PR suggested supplier guard also works
            grn.status = GoodsReceiptStatus.POSTED.value
            grn.posted_at = datetime.now(UTC)
            grn.posted_by_membership_id = admin.membership_id
            await db.flush()
            pr = await create_requisition(
                db,
                principal=admin,
                payload=PurchaseRequisitionCreate(
                    warehouse_id=wh_east.id,
                    lines=[
                        PurchaseRequisitionLineInput(
                            product_id=prod_good.id,
                            suggested_supplier_id=created.id,
                            quantity=Decimal("2.0000"),
                            estimated_unit_cost=Decimal("10.0000"),
                        )
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            with pytest.raises(ConflictError):
                await delete_supplier(db, principal=admin, supplier_id=created.id)

            await delete_requisition(db, principal=admin, pr_id=pr.id)
            await delete_supplier(db, principal=admin, supplier_id=created.id)
            with pytest.raises(NotFoundError):
                await get_supplier(db, tenant_id=org.id, supplier_id=created.id)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_requisition_lifecycle_visibility_sod_and_delete_guards() -> None:
    """Verify PR numbering, Rep visibility 404s, SoD rule, replay reauth, and 3A/2E guards."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            fx = await _seed_procurement_fixture(db)
            org: Organization = fx["org"]  # type: ignore[assignment]
            settings: OrganizationSetting = fx["settings"]  # type: ignore[assignment]
            admin: TenantPrincipalContext = fx["admin"]  # type: ignore[assignment]
            mgr: TenantPrincipalContext = fx["mgr"]  # type: ignore[assignment]
            rep1: TenantPrincipalContext = fx["rep1"]  # type: ignore[assignment]
            rep2: TenantPrincipalContext = fx["rep2"]  # type: ignore[assignment]
            wh_east: InvWarehouse = fx["wh_east"]  # type: ignore[assignment]
            prod_good: SalesProduct = fx["prod_good"]  # type: ignore[assignment]
            prod_svc: SalesProduct = fx["prod_svc"]  # type: ignore[assignment]

            sup = await create_supplier(
                db,
                principal=admin,
                payload=SupplierCreate(code="SUP-PR", name="PR Supplier"),
                idempotency_key=str(uuid4()),
            )

            # Rep1 without suppliers:read cannot suggest supplier_id (403)
            with pytest.raises(ForbiddenError):
                await create_requisition(
                    db,
                    principal=rep1,
                    payload=PurchaseRequisitionCreate(
                        warehouse_id=wh_east.id,
                        lines=[
                            PurchaseRequisitionLineInput(
                                product_id=prod_good.id,
                                suggested_supplier_id=sup.id,
                                quantity=Decimal("3.0000"),
                                estimated_unit_cost=Decimal("12.5000"),
                            )
                        ],
                    ),
                    idempotency_key=str(uuid4()),
                )

            # Rep1 creates draft PR (both good and service lines allowed)
            pr1 = await create_requisition(
                db,
                principal=rep1,
                payload=PurchaseRequisitionCreate(
                    warehouse_id=wh_east.id,
                    justification="Need inventory + install",
                    lines=[
                        PurchaseRequisitionLineInput(
                            product_id=prod_good.id,
                            quantity=Decimal("4.0000"),
                            estimated_unit_cost=Decimal("25.0000"),
                        ),
                        PurchaseRequisitionLineInput(
                            product_id=prod_svc.id,
                            quantity=Decimal("2.0000"),
                            estimated_unit_cost=Decimal("50.0000"),
                        ),
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            assert pr1.pr_number.startswith("PR-")
            assert pr1.estimated_total == Decimal("200.00")
            assert pr1.requester_name == "Rita Rep1"
            assert pr1.warehouse_code == "EAST"

            # Rep2 cannot view Rep1's PR -> 404; Manager with read_all sees it
            with pytest.raises(NotFoundError):
                await get_requisition_detail(db, principal=rep2, pr_id=pr1.id)
            rep2_list, rep2_total = await list_requisitions(db, principal=rep2)
            assert rep2_total == 0
            assert rep2_list == []

            mgr_view = await get_requisition_detail(db, principal=mgr, pr_id=pr1.id)
            assert mgr_view.id == pr1.id

            # Warehouse and product deletion blocked while PR is draft/submitted/approved
            with pytest.raises(ConflictError):
                await delete_warehouse(db, principal=admin, warehouse_id=wh_east.id)
            with pytest.raises(ConflictError):
                await delete_product(db, principal=admin, product_id=prod_good.id)

            # Update draft PR lines & verify version bump
            pr1 = await update_requisition(
                db,
                principal=rep1,
                pr_id=pr1.id,
                payload=PurchaseRequisitionUpdate(
                    expected_version=1,
                    lines=[
                        PurchaseRequisitionLineInput(
                            product_id=prod_good.id,
                            quantity=Decimal("5.0000"),
                            estimated_unit_cost=Decimal("20.0000"),
                        )
                    ],
                ),
            )
            assert pr1.version == 2
            assert pr1.estimated_total == Decimal("100.00")

            # Submit PR
            pr1 = await submit_requisition(
                db,
                principal=rep1,
                pr_id=pr1.id,
                payload=ProcurementVersionActionRequest(expected_version=2),
                idempotency_key=str(uuid4()),
            )
            assert pr1.status == "submitted"
            assert pr1.version == 3

            # Draft edit/delete blocked while submitted
            with pytest.raises(ConflictError):
                await update_requisition(
                    db,
                    principal=rep1,
                    pr_id=pr1.id,
                    payload=PurchaseRequisitionUpdate(expected_version=3, justification="Late"),
                )
            with pytest.raises(ConflictError):
                await delete_requisition(db, principal=rep1, pr_id=pr1.id)

            # Reject PR & verify free-text reason is not leaked into AuditLog.metadata_json
            pr1 = await reject_requisition(
                db,
                principal=mgr,
                pr_id=pr1.id,
                payload=PurchaseRequisitionRejectRequest(
                    expected_version=3, rejection_reason="Secret budget reason"
                ),
                idempotency_key=str(uuid4()),
            )
            assert pr1.status == "rejected"
            assert pr1.rejection_reason == "Secret budget reason"
            audits = list(
                (
                    await db.execute(
                        select(AuditLog).where(
                            AuditLog.tenant_id == org.id,
                            AuditLog.action == "procurement.requisition.rejected",
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(audits) == 1
            assert "Secret budget reason" not in str(audits[0].metadata_json)

            # Rejected PR allows soft-delete (clearing product/warehouse guards)
            await delete_requisition(db, principal=rep1, pr_id=pr1.id)

            # Create PR2 by mgr & test SoD rule (self-approval blocked unless enabled)
            pr2 = await create_requisition(
                db,
                principal=mgr,
                payload=PurchaseRequisitionCreate(
                    warehouse_id=wh_east.id,
                    lines=[
                        PurchaseRequisitionLineInput(
                            product_id=prod_svc.id,
                            suggested_supplier_id=sup.id,
                            quantity=Decimal("1.0000"),
                            estimated_unit_cost=Decimal("75.0000"),
                        )
                    ],
                ),
                idempotency_key=str(uuid4()),
            )
            pr2 = await submit_requisition(
                db,
                principal=mgr,
                pr_id=pr2.id,
                payload=ProcurementVersionActionRequest(expected_version=1),
                idempotency_key=str(uuid4()),
            )

            # Requester == Approver & allow_self_approval_procurement=False -> 403 SoD violation
            with pytest.raises(AppError) as exc_info:
                await approve_requisition(
                    db,
                    principal=mgr,
                    pr_id=pr2.id,
                    payload=ProcurementVersionActionRequest(expected_version=2),
                    idempotency_key=str(uuid4()),
                )
            assert exc_info.value.status_code == 403
            assert exc_info.value.code == "segregation_of_duties_violation"

            # Independent admin approves successfully
            approve_key = str(uuid4())
            approved = await approve_requisition(
                db,
                principal=admin,
                pr_id=pr2.id,
                payload=ProcurementVersionActionRequest(expected_version=2),
                idempotency_key=approve_key,
            )
            assert approved.status == "approved"
            assert approved.approver_name == "Alice Admin"

            # Enable allow_self_approval_procurement and self-approve PR3
            settings.allow_self_approval_procurement = True
            await db.flush()
            pr3 = await create_requisition(
                db,
                principal=mgr,
                payload=PurchaseRequisitionCreate(
                    lines=[
                        PurchaseRequisitionLineInput(
                            product_id=prod_svc.id,
                            quantity=Decimal("1.0000"),
                            estimated_unit_cost=Decimal("10.0000"),
                        )
                    ]
                ),
                idempotency_key=str(uuid4()),
            )
            pr3 = await submit_requisition(
                db,
                principal=mgr,
                pr_id=pr3.id,
                payload=ProcurementVersionActionRequest(expected_version=1),
                idempotency_key=str(uuid4()),
            )
            self_approve_key = str(uuid4())
            pr3_approved = await approve_requisition(
                db,
                principal=mgr,
                pr_id=pr3.id,
                payload=ProcurementVersionActionRequest(expected_version=2),
                idempotency_key=self_approve_key,
            )
            assert pr3_approved.status == "approved"

            # If self-approval is toggled back OFF, replaying self_approve_key must fail SoD (403)
            settings.allow_self_approval_procurement = False
            await db.flush()
            with pytest.raises(AppError) as replay_sod:
                await approve_requisition(
                    db,
                    principal=mgr,
                    pr_id=pr3.id,
                    payload=ProcurementVersionActionRequest(expected_version=2),
                    idempotency_key=self_approve_key,
                )
            assert replay_sod.value.code == "segregation_of_duties_violation"

            # Cleanup PR2 & PR3 in approved state to prove delete_warehouse / delete_product
            # pass once open PRs are gone (we can delete only after marking converted/cancelled?
            # Verify delete_warehouse passes once only unused products/warehouses exist:
            # use a fresh WH/Product check on unused wh_main vs wh_east).
            wh_unused = InvWarehouse(
                tenant_id=org.id, code="TEMP", name="Temp WH", is_default=False
            )
            prod_unused = SalesProduct(
                tenant_id=org.id, sku="TEMP-1", name="Temp Product", currency="USD"
            )
            db.add_all([wh_unused, prod_unused])
            await db.flush()
            await delete_warehouse(db, principal=admin, warehouse_id=wh_unused.id)
            await delete_product(db, principal=admin, product_id=prod_unused.id)

            # Confirm UUID type sanity for pr2
            assert isinstance(UUID(str(pr2.id)), UUID)
    finally:
        await engine.dispose()
