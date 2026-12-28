"""Conservative commerce matching, grounding and shipment rules."""
import re
from datetime import date, timedelta
from email.utils import parseaddr
from connectors.orders import Order, UNKNOWN


def _email(value: str) -> str:
    address = parseaddr(value or "")[1].strip().lower()
    return address if address.count("@") == 1 and not any(c.isspace() for c in address) else ""


def filter_customer_orders(identity_email: str, requested_email: str | None, records: list[dict]) -> list[dict]:
    """Only return records whose provider email matches the resolved identity."""
    identity = _email(identity_email)
    if not identity or (requested_email and _email(requested_email) != identity):
        return []
    return [record for record in records if _email(record.get("email", "")) == identity]


def is_late(status: str, estimated_arrival: date | None, today: date, grace_days: int = 2) -> bool | None:
    if status.lower() == "delivered":
        return False
    if estimated_arrival is None or grace_days < 0:
        return None
    return today > estimated_arrival + timedelta(days=grace_days)


_FACT = re.compile(r"(?<!\w)[#]?[A-Za-z]*\d[A-Za-z0-9#./:-]*(?!\w)")


def draft_facts_supported(draft: str, order: Order) -> bool:
    """Require every numeric token to appear in normalized order data."""
    values = order.model_dump(exclude={"source"})
    def collect(value):
        if isinstance(value, dict):
            return " ".join(collect(item) for item in value.values())
        if isinstance(value, list):
            return " ".join(collect(item) for item in value)
        return str(value)
    facts = set(_FACT.findall(collect(values)))
    return all(token in facts for token in _FACT.findall(draft))


def order_auto_send_holds(*, intent: str, verified: bool, matched: list[Order], healthy: bool,
                          required_fields: tuple[str, ...], draft: str) -> list[str]:
    reasons = []
    if intent not in {"order_status", "shipping_status"}:
        reasons.append("connector_intent_requires_review")
    if not verified:
        reasons.append("connector_identity_unverified")
    if len(matched) != 1:
        reasons.append("connector_order_match_requires_review")
    if not healthy:
        reasons.append("connector_unhealthy")
    if len(matched) == 1:
        order = matched[0]
        data = order.model_dump()
        if any(data.get(field) in (None, UNKNOWN, [], {}) for field in required_fields):
            reasons.append("connector_field_unknown")
        if order.payment_status.lower() in {"failed", "refunded", "disputed", "partially_refunded"} or order.refund_status.lower() not in {"none"}:
            reasons.append("connector_payment_requires_review")
        if not draft_facts_supported(draft, order):
            reasons.append("connector_facts_unverified")
    return reasons
