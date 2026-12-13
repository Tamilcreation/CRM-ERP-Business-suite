"""Unit tests for Sales 2E money arithmetic, numeric bounds, price resolution, and numbering."""

import uuid
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from app.common.models import Base
from app.core.exceptions import AppError, ConflictError, ForbiddenError, NotFoundError
from app.modules.authentication.dependencies import TenantPrincipalContext
from app.modules.crm.models import CrmAccount
from app.modules.organizations.models import Organization
from app.modules.sales.common import (
    MAX_LINES_PER_DOCUMENT,
    MAX_MONEY_TOTAL,
    compute_document_totals,
    compute_line_amounts,
)
from app.modules.sales.models import (
    SalesPriceBook,
    SalesPriceBookEntry,
    SalesProduct,
    SequenceDocType,
)
from app.modules.sales.numbering import allocate_document_number
from app.modules.sales.pricing import resolve_product_price, validate_and_price_line
from app.modules.sales.schemas import PriceResolveQuery
from app.modules.users.models import MembershipStatus, OrganizationMembership, User
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


def test_exact_money_arithmetic_and_overflow_bounds() -> None:
    """Verify exact ROUND_HALF_UP arithmetic, identity invariant, and aligned 422 bounds."""
    line1 = compute_line_amounts(
        quantity=Decimal("3.3333"),
        unit_price=Decimal("19.9950"),
        discount_pct=Decimal("12.50"),
    )
    # 3.3333 * 19.9950 = 66.6493335 -> 66.65; 66.65 * 0.125 = 8.33125 -> 8.33
    assert line1.gross == Decimal("66.65")
    assert line1.line_discount == Decimal("8.33")
    assert line1.line_total == Decimal("58.32")

    line2 = compute_line_amounts(
        quantity=Decimal("2.0000"),
        unit_price=Decimal("10.0050"),
        discount_pct=Decimal("5.00"),
    )
    # 2 * 10.0050 = 20.01; 20.01 * 0.05 = 1.0005 -> 1.00
    totals = compute_document_totals([line1, line2])
    assert totals.subtotal_amount == Decimal("86.66")
    assert totals.discount_total == Decimal("9.33")
    assert totals.grand_total == Decimal("77.33")
    assert totals.grand_total == totals.subtotal_amount - totals.discount_total

    # 200 max-value lines fit safely within NUMERIC(18, 2) without overflow
    max_line = compute_line_amounts(
        quantity=Decimal("1000000.0000"),
        unit_price=Decimal("9999999.9999"),
        discount_pct=Decimal("0.00"),
    )
    assert max_line.gross == Decimal("9999999999900.00")
    max_totals = compute_document_totals([max_line] * MAX_LINES_PER_DOCUMENT)
    assert max_totals.grand_total == Decimal("1999999999980000.00")
    assert max_totals.grand_total <= MAX_MONEY_TOTAL

    # Service-level bounds raise 422 (never 500)
    for kwargs in (
        {"quantity": Decimal("0"), "unit_price": Decimal("10")},
        {"quantity": Decimal("1000000.0001"), "unit_price": Decimal("10")},
        {"quantity": Decimal("1"), "unit_price": Decimal("10000000.0000")},
        {"quantity": Decimal("1"), "unit_price": Decimal("10"), "discount_pct": Decimal("100.01")},
    ):
        with pytest.raises(AppError) as exc:
            compute_line_amounts(**kwargs)  # type: ignore[arg-type]
        assert exc.value.status_code == 422

    with pytest.raises(AppError) as too_many_lines:
        compute_document_totals([line1] * (MAX_LINES_PER_DOCUMENT + 1))
    assert too_many_lines.value.status_code == 422

    # Pydantic schema matches quantity/currency bounds
    with pytest.raises(ValidationError):
        PriceResolveQuery(product_id=uuid.uuid4(), currency="USD", quantity=Decimal("1000000.0001"))


@pytest.mark.asyncio
async def test_price_resolution_fall_through_multi_currency_and_overrides() -> None:
    """Test explicit -> customer -> default -> product default fall-through & override checks."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            org = Organization(name="Pricing Org", slug="pricing-org")
            user_rep = User(email="rep-price@example.com", password_hash="$argon2id$stub")
            user_other = User(email="other-price@example.com", password_hash="$argon2id$stub")
            db.add_all([org, user_rep, user_other])
            await db.flush()

            rep_mem = OrganizationMembership(
                tenant_id=org.id, user_id=user_rep.id, status=MembershipStatus.ACTIVE.value
            )
            other_mem = OrganizationMembership(
                tenant_id=org.id, user_id=user_other.id, status=MembershipStatus.ACTIVE.value
            )
            db.add_all([rep_mem, other_mem])
            await db.flush()

            acc_rep = CrmAccount(
                tenant_id=org.id, name="Rep Account", owner_membership_id=rep_mem.id
            )
            acc_other = CrmAccount(
                tenant_id=org.id, name="Hidden Account", owner_membership_id=other_mem.id
            )
            db.add_all([acc_rep, acc_other])
            await db.flush()

            p_a = SalesProduct(
                tenant_id=org.id,
                sku="PROD-A",
                name="Explicitly Priced",
                currency="USD",
                default_unit_price=Decimal("100.0000"),
            )
            p_b = SalesProduct(
                tenant_id=org.id,
                sku="PROD-B",
                name="Customer Tiered",
                currency="USD",
                default_unit_price=Decimal("80.0000"),
            )
            p_c = SalesProduct(
                tenant_id=org.id,
                sku="PROD-C",
                name="Default Book Only",
                currency="USD",
                default_unit_price=Decimal("50.0000"),
            )
            p_d = SalesProduct(
                tenant_id=org.id,
                sku="PROD-D",
                name="Fallback USD Only",
                currency="USD",
                default_unit_price=Decimal("40.0000"),
            )
            p_inactive = SalesProduct(
                tenant_id=org.id,
                sku="PROD-OFF",
                name="Inactive Product",
                currency="USD",
                default_unit_price=Decimal("10.0000"),
                is_active=False,
            )
            db.add_all([p_a, p_b, p_c, p_d, p_inactive])
            await db.flush()

            today = datetime.now(UTC).date()
            explicit_book = SalesPriceBook(
                tenant_id=org.id,
                name="Promo Book",
                code="promo_usd",
                currency="USD",
                valid_from=today - timedelta(days=1),
                valid_to=today + timedelta(days=10),
            )
            customer_book = SalesPriceBook(
                tenant_id=org.id,
                name="Rep Account Pricing",
                code="rep_acc_usd",
                account_id=acc_rep.id,
                currency="USD",
            )
            hidden_customer_book = SalesPriceBook(
                tenant_id=org.id,
                name="Other Account Pricing",
                code="other_acc_usd",
                account_id=acc_other.id,
                currency="USD",
            )
            default_book = SalesPriceBook(
                tenant_id=org.id,
                name="Default USD",
                code="def_usd",
                currency="USD",
                is_default=True,
            )
            eur_book = SalesPriceBook(
                tenant_id=org.id,
                name="Default EUR",
                code="def_eur",
                currency="EUR",
                is_default=True,
            )
            expired_book = SalesPriceBook(
                tenant_id=org.id,
                name="Expired Book",
                code="expired_usd",
                currency="USD",
                valid_to=today - timedelta(days=1),
            )
            db.add_all(
                [
                    explicit_book,
                    customer_book,
                    hidden_customer_book,
                    default_book,
                    eur_book,
                    expired_book,
                ]
            )
            await db.flush()

            db.add_all(
                [
                    SalesPriceBookEntry(
                        tenant_id=org.id,
                        price_book_id=explicit_book.id,
                        product_id=p_a.id,
                        min_quantity=Decimal("1"),
                        unit_price=Decimal("88.0000"),
                        max_discount_pct=Decimal("5.00"),
                    ),
                    SalesPriceBookEntry(
                        tenant_id=org.id,
                        price_book_id=customer_book.id,
                        product_id=p_b.id,
                        min_quantity=Decimal("1"),
                        unit_price=Decimal("70.0000"),
                        max_discount_pct=Decimal("10.00"),
                    ),
                    SalesPriceBookEntry(
                        tenant_id=org.id,
                        price_book_id=customer_book.id,
                        product_id=p_b.id,
                        min_quantity=Decimal("10"),
                        unit_price=Decimal("60.0000"),
                        max_discount_pct=None,
                    ),
                    SalesPriceBookEntry(
                        tenant_id=org.id,
                        price_book_id=default_book.id,
                        product_id=p_c.id,
                        min_quantity=Decimal("1"),
                        unit_price=Decimal("45.0000"),
                        max_discount_pct=Decimal("15.00"),
                    ),
                    # Amendment G: EUR book prices a USD-catalog product cleanly
                    SalesPriceBookEntry(
                        tenant_id=org.id,
                        price_book_id=eur_book.id,
                        product_id=p_c.id,
                        min_quantity=Decimal("1"),
                        unit_price=Decimal("41.0000"),
                        max_discount_pct=Decimal("5.00"),
                    ),
                ]
            )
            await db.commit()

            rep_principal = TenantPrincipalContext(
                user_id=user_rep.id,
                email=user_rep.email,
                session_id=uuid.uuid4(),
                active_organization_id=org.id,
                membership_id=rep_mem.id,
                permissions=frozenset(
                    {"crm:accounts:read", "sales:products:read", "sales:price_books:read"}
                ),
            )
            manager_principal = TenantPrincipalContext(
                user_id=user_rep.id,
                email=user_rep.email,
                session_id=uuid.uuid4(),
                active_organization_id=org.id,
                membership_id=rep_mem.id,
                permissions=frozenset(
                    {
                        "crm:accounts:read",
                        "crm:accounts:read_all",
                        "sales:products:read",
                        "sales:price_books:read",
                        "sales:quotations:override_price",
                    }
                ),
            )

            # Per-product fall-through with explicit_book + account_id both supplied:
            r_a = await resolve_product_price(
                db,
                tenant_id=org.id,
                principal=rep_principal,
                product_id=p_a.id,
                currency="USD",
                account_id=acc_rep.id,
                price_book_id=explicit_book.id,
                as_of_date=today,
            )
            assert (r_a.source, r_a.resolved_unit_price) == ("explicit_book", Decimal("88.0000"))

            r_b = await resolve_product_price(
                db,
                tenant_id=org.id,
                principal=rep_principal,
                product_id=p_b.id,
                currency="USD",
                quantity=Decimal("12"),
                account_id=acc_rep.id,
                price_book_id=explicit_book.id,
                as_of_date=today,
            )
            assert (r_b.source, r_b.resolved_unit_price, r_b.max_discount_pct) == (
                "customer_book",
                Decimal("60.0000"),
                None,
            )

            r_c = await resolve_product_price(
                db,
                tenant_id=org.id,
                principal=rep_principal,
                product_id=p_c.id,
                currency="USD",
                account_id=acc_rep.id,
                price_book_id=explicit_book.id,
                as_of_date=today,
            )
            assert (r_c.source, r_c.resolved_unit_price) == ("default_book", Decimal("45.0000"))

            r_d = await resolve_product_price(
                db,
                tenant_id=org.id,
                principal=rep_principal,
                product_id=p_d.id,
                currency="USD",
                account_id=acc_rep.id,
                price_book_id=explicit_book.id,
                as_of_date=today,
            )
            assert (r_d.source, r_d.resolved_unit_price, r_d.max_discount_pct) == (
                "product_default",
                Decimal("40.0000"),
                None,
            )

            # Amendment G: EUR book works for USD product, while p_d fallback in EUR returns 422
            r_eur = await resolve_product_price(
                db,
                tenant_id=org.id,
                principal=rep_principal,
                product_id=p_c.id,
                currency="EUR",
                as_of_date=today,
            )
            assert (r_eur.source, r_eur.resolved_unit_price) == ("default_book", Decimal("41.0000"))
            with pytest.raises(AppError) as no_eur:
                await resolve_product_price(
                    db,
                    tenant_id=org.id,
                    principal=rep_principal,
                    product_id=p_d.id,
                    currency="EUR",
                    as_of_date=today,
                )
            assert no_eur.value.status_code == 422

            # Expired explicit book returns 422; hidden customer book or account returns 404;
            # inactive product returns 409
            with pytest.raises(AppError) as expired_exc:
                await resolve_product_price(
                    db,
                    tenant_id=org.id,
                    principal=rep_principal,
                    product_id=p_a.id,
                    currency="USD",
                    price_book_id=expired_book.id,
                    as_of_date=today,
                )
            assert expired_exc.value.status_code == 422

            with pytest.raises(NotFoundError):
                await resolve_product_price(
                    db,
                    tenant_id=org.id,
                    principal=rep_principal,
                    product_id=p_a.id,
                    currency="USD",
                    price_book_id=hidden_customer_book.id,
                    as_of_date=today,
                )
            with pytest.raises(ConflictError):
                await resolve_product_price(
                    db,
                    tenant_id=org.id,
                    principal=rep_principal,
                    product_id=p_inactive.id,
                    currency="USD",
                    as_of_date=today,
                )

            # Override enforcement: NULL max_discount_pct blocks > 0% discount without override
            with pytest.raises(ForbiddenError):
                await validate_and_price_line(
                    db,
                    tenant_id=org.id,
                    principal=rep_principal,
                    product_id=p_b.id,
                    currency="USD",
                    quantity=Decimal("10"),
                    discount_pct=Decimal("1.00"),
                    account_id=acc_rep.id,
                    as_of_date=today,
                )
            # Zero discount works on NULL max_discount_pct tier without override
            priced_ok = await validate_and_price_line(
                db,
                tenant_id=org.id,
                principal=rep_principal,
                product_id=p_b.id,
                currency="USD",
                quantity=Decimal("10"),
                discount_pct=Decimal("0.00"),
                account_id=acc_rep.id,
                as_of_date=today,
            )
            assert priced_ok.amounts.line_total == Decimal("600.00")

            # Custom unit_price blocked without override, allowed with override_price
            with pytest.raises(ForbiddenError):
                await validate_and_price_line(
                    db,
                    tenant_id=org.id,
                    principal=rep_principal,
                    product_id=p_a.id,
                    currency="USD",
                    quantity=Decimal("2"),
                    unit_price=Decimal("75.0000"),
                    price_book_id=explicit_book.id,
                    as_of_date=today,
                )
            overridden = await validate_and_price_line(
                db,
                tenant_id=org.id,
                principal=manager_principal,
                product_id=p_b.id,
                currency="USD",
                quantity=Decimal("10"),
                unit_price=Decimal("55.0000"),
                discount_pct=Decimal("20.00"),
                account_id=acc_rep.id,
                as_of_date=today,
            )
            assert overridden.amounts.line_total == Decimal("440.00")
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_document_numbering_starts_at_one_and_rolls_over_at_utc_new_year() -> None:
    """Confirm first allocation is 000001 and sequence resets per UTC calendar year."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    try:
        async with factory() as db:
            org = Organization(name="Num Org", slug="num-org")
            db.add(org)
            await db.flush()

            # 2026-12-31T23:30Z
            q1 = await allocate_document_number(
                db,
                tenant_id=org.id,
                doc_type=SequenceDocType.QUOTATION,
                now_utc=datetime(2026, 12, 31, 23, 30, tzinfo=UTC),
            )
            q2 = await allocate_document_number(
                db,
                tenant_id=org.id,
                doc_type=SequenceDocType.QUOTATION,
                now_utc=datetime(2026, 12, 31, 23, 59, tzinfo=UTC),
            )
            # Non-UTC timestamp 2026-12-31T20:00:00-05:00 == 2027-01-01T01:00:00Z -> rolls over!
            est = timezone(timedelta(hours=-5))
            q3 = await allocate_document_number(
                db,
                tenant_id=org.id,
                doc_type=SequenceDocType.QUOTATION,
                now_utc=datetime(2026, 12, 31, 20, 0, tzinfo=est),
            )
            o1 = await allocate_document_number(
                db,
                tenant_id=org.id,
                doc_type=SequenceDocType.SALES_ORDER,
                now_utc=datetime(2027, 1, 1, 0, 5, tzinfo=UTC),
            )
            assert q1 == "QT-2026-000001"
            assert q2 == "QT-2026-000002"
            assert q3 == "QT-2027-000001"
            assert o1 == "SO-2027-000001"
    finally:
        await engine.dispose()
