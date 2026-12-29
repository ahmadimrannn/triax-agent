"""Customer-scoped, allowlisted data and conservative order selection."""
import re
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field

from connectors.orders import Order


class ToolFact(BaseModel):
    source_id: str
    customer_id: str
    connector: str
    fetched_at: datetime
    fields: dict[str, Any] = Field(default_factory=dict)


def select_order(orders: list[Order], ticket_text: str) -> Order | None:
    """Select a named order or the single provably open order."""
    numbers = set(re.findall(r"(?:#|\border\s*#?\s*)([a-z-]*\d[a-z0-9-]*)", ticket_text or "", re.I))
    if numbers:
        matches = [o for o in orders if o.order_id.lstrip("#").lower() in {n.lower() for n in numbers}]
        return matches[0] if len(matches) == 1 else None
    open_orders = [o for o in orders if o.fulfilment_status in {"unfulfilled", "partial"}
                   or any(s.status.lower() in {"in_transit", "in transit", "out_for_delivery", "out for delivery", "shipped"} for s in o.shipments)]
    return open_orders[0] if len(open_orders) == 1 else None


def order_fact(order: Order, customer_id: str, fetched_at: datetime | None = None) -> ToolFact:
    fields = order.model_dump(exclude={"source", "masked_shipping_address"})
    return ToolFact(source_id=f"order:{order.order_id.lstrip('#')}", customer_id=str(customer_id),
                    connector=order.source.get("order_id", "unknown"),
                    fetched_at=fetched_at or datetime.now(timezone.utc), fields=fields)


def check_order_fact(draft: str, fact: ToolFact, customer_id: str, citations: list[str]) -> list[str]:
    from connectors.commerce_rules import draft_facts_supported
    if fact.customer_id != str(customer_id) or fact.source_id not in citations:
        return ["unverified_fact:source"]
    try:
        order = Order.model_validate(fact.fields)
        return [] if draft_facts_supported(draft, order) else ["unverified_fact:order"]
    except Exception:
        return ["unverified_fact:order"]
