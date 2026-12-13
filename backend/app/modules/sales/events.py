"""Lightweight typed domain event hooks for Phase 3 Sales handoffs."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID


@dataclass(frozen=True, slots=True)
class SalesOrderConfirmedEvent:
    """Emitted when a sales order transitions from draft to confirmed."""

    tenant_id: UUID
    order_id: UUID
    order_number: str
    account_id: UUID
    deal_id: UUID | None
    currency: str
    grand_total: Decimal


@dataclass(frozen=True, slots=True)
class SalesOrderCancelledEvent:
    """Emitted when a draft or un-handed-off confirmed order is cancelled."""

    tenant_id: UUID
    order_id: UUID
    order_number: str
    was_confirmed: bool


SalesEventHandler = Callable[[Any], Awaitable[None]]

_LISTENERS: dict[str, list[SalesEventHandler]] = {
    "sales.order.confirmed": [],
    "sales.order.cancelled": [],
}


def subscribe_sales_domain_event(event_name: str, handler: SalesEventHandler) -> None:
    """Register an async listener for a named Sales domain event."""
    if event_name not in _LISTENERS:
        raise ValueError(f"Unsupported Sales domain event: {event_name!r}")
    _LISTENERS[event_name].append(handler)


def unsubscribe_sales_domain_event(event_name: str, handler: SalesEventHandler) -> None:
    """Remove a previously registered async listener."""
    handlers = _LISTENERS.get(event_name)
    if handlers and handler in handlers:
        handlers.remove(handler)


async def emit_sales_domain_event(event_name: str, payload: Any) -> None:
    """Invoke registered listeners synchronously within the caller's unit of work."""
    for handler in list(_LISTENERS.get(event_name, ())):
        await handler(payload)
