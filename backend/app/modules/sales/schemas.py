"""Pydantic v2 shared types and schemas for Sub-Phase 2E Sales."""

from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, field_validator

from app.common.schemas import BaseSchema
from app.modules.crm.schemas import validate_iso_currency

MAX_LINES_PER_DOCUMENT_SCHEMA = 200

QuantityDecimal = Annotated[
    Decimal,
    Field(gt=Decimal("0"), le=Decimal("1000000.0000"), max_digits=18, decimal_places=4),
]
UnitPriceDecimal = Annotated[
    Decimal,
    Field(ge=Decimal("0"), le=Decimal("9999999.9999"), max_digits=18, decimal_places=4),
]
DiscountPctDecimal = Annotated[
    Decimal,
    Field(ge=Decimal("0"), le=Decimal("100.00"), max_digits=5, decimal_places=2),
]
MoneyDecimal = Annotated[
    Decimal,
    Field(ge=Decimal("0"), le=Decimal("9999999999999999.99"), max_digits=18, decimal_places=2),
]


class PriceResolveQuery(BaseSchema):
    """Query contract for resolving effective unit price per product."""

    product_id: UUID
    currency: str
    quantity: QuantityDecimal = Decimal("1.0000")
    account_id: UUID | None = None
    price_book_id: UUID | None = None

    @field_validator("currency")
    @classmethod
    def check_currency(cls, value: str) -> str:
        normalized = validate_iso_currency(value)
        if normalized is None:
            raise ValueError("Currency is required.")
        return normalized


class PriceResolveRead(BaseSchema):
    """Resolved pricing response for UI line editors and preflight checks."""

    product_id: UUID
    sku: str
    name: str
    description: str | None
    unit_of_measure: str
    product_type: str
    price_book_id: UUID | None
    price_book_entry_id: UUID | None
    source: Literal["explicit_book", "customer_book", "default_book", "product_default"]
    currency: str
    unit_price: UnitPriceDecimal
    max_discount_pct: DiscountPctDecimal | None
