"""Customer-scoped, allowlisted data and conservative order selection."""
import re
import hashlib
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


def select_order(orders: list[Order], ticket_text: str, *, history_complete: bool | None = None) -> Order | None:
    """Select a named order or the single provably open order."""
    numbers = set(re.findall(r"(?:#|\border\s*#?\s*)([a-z-]*\d[a-z0-9-]*)", ticket_text or "", re.I))
    if numbers:
        matches = [o for o in orders if o.order_id.lstrip("#").lower() in {n.lower() for n in numbers}]
        return matches[0] if len(matches) == 1 else None
    if history_complete is False:
        return None
    open_orders = [o for o in orders if o.payment_status.lower() not in {"cancelled", "canceled", "refunded"}
                   and (o.fulfilment_status in {"unfulfilled", "partial"}
                        or any(s.status.lower() in {"in_transit", "in transit", "out_for_delivery", "out for delivery", "shipped"} for s in o.shipments))]
    if len(open_orders) == 1:
        return open_orders[0]
    return orders[0] if history_complete is True and len(orders) == 1 else None


def order_fact(order: Order, customer_id: str, fetched_at: datetime | None = None) -> ToolFact:
    fields = order.model_dump(exclude={"source", "masked_shipping_address", "payment_ids"})
    return ToolFact(source_id=f"order:{order.order_id.lstrip('#')}", customer_id=str(customer_id),
                    connector=order.source.get("order_id", "unknown"),
                    fetched_at=fetched_at or datetime.now(timezone.utc), fields=fields)


def facts_for_order(order: Order, customer_id: str, fetched_at: datetime | None = None) -> list[ToolFact]:
    fetched_at = fetched_at or datetime.now(timezone.utc)
    result = [order_fact(order, customer_id, fetched_at)]
    for shipment in order.shipments:
        if shipment.tracking_number == "unknown":
            continue
        opaque = hashlib.sha256(shipment.tracking_number.encode()).hexdigest()[:16]
        result.append(ToolFact(source_id=f"shipment:{opaque}", customer_id=str(customer_id),
            connector=order.source.get("shipments", "unknown"), fetched_at=fetched_at,
            fields=shipment.model_dump(exclude={"items"})))
    for payment_id in order.payment_ids:
        opaque = hashlib.sha256(payment_id.encode()).hexdigest()[:16]
        result.append(ToolFact(source_id=f"payment:{opaque}", customer_id=str(customer_id),
            connector="stripe", fetched_at=fetched_at,
            fields={"payment_status": order.payment_status, "refund_status": order.refund_status}))
    return result


def redacted_tool_fact(fact: ToolFact) -> dict:
    from utils.redaction import redact
    data = fact.model_dump(mode="json")
    data["fields"] = redact(data["fields"])
    data["source_id"] = redact(data["source_id"])
    data["connector"] = redact(data["connector"])
    return data


def redacted_order_snapshot(order: Order) -> dict:
    """Remove payment IDs and mask provider-controlled values before drafting."""
    from utils.redaction import redact
    return redact(order.model_dump(mode="json", exclude={"payment_ids"}))


def check_order_fact(draft: str, fact: ToolFact, customer_id: str, citations: list[str]) -> list[str]:
    from connectors.commerce_rules import draft_facts_supported
    from connectors.fact_validation import validate_order_claims
    if fact.customer_id != str(customer_id) or fact.source_id not in citations:
        return ["unverified_fact:source"]
    try:
        order = Order.model_validate(fact.fields)
        errors = validate_order_claims(draft, order)
        if not draft_facts_supported(draft, order) and not errors:
            errors.append("unverified_fact:order")
        return errors
    except Exception:
        return ["unverified_fact:order"]
