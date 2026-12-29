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
    if not status or status.lower() == "unknown":
        return None
    if estimated_arrival is None or grace_days < 0:
        return None
    return today > estimated_arrival + timedelta(days=grace_days)


def late_parcel_reply(order: Order | None = None) -> str:
    if order:
        shipment = next((s for s in order.shipments if s.late is True), None)
        if shipment:
            parts = []
            if shipment.status in {"shipped", "in_transit", "out_for_delivery", "pending", "failed", "unfulfilled"}:
                parts.append(f"Your parcel status is {shipment.status.replace('_', ' ')}.")
            if shipment.estimate_source in {"ship24", "carrier"}:
                try:
                    estimate = date.fromisoformat(shipment.estimated_arrival[:10]).isoformat()
                    parts.append(f"The carrier's estimate is {estimate}.")
                except (TypeError, ValueError):
                    pass
            parts.append("Your parcel is past its estimated date. A team member will review the next steps.")
            return " ".join(parts)
    return "Your parcel is delayed. A team member will review the next steps."


def no_orders_reply() -> str:
    return "Could you share your order number? You may have used another email address when ordering."


_FACT = re.compile(r"(?<!\w)#?[A-Za-z]*\d[A-Za-z0-9]*(?:[./:-][A-Za-z0-9]+)*(?!\w)")

_STATUS_PATTERNS = {
    "paid": r"\b(?:paid|payment succeeded)\b",
    "pending": r"\b(?:pending|awaiting payment)\b",
    "refunded": r"\brefunded\b",
    "partially_refunded": r"\bpartially[ _-]refunded\b",
    "shipped": r"\bshipped\b",
    "in_transit": r"\bin[ _-]transit\b",
    "out_for_delivery": r"\bout[ _-]for[ _-]delivery\b",
    "delivered": r"\bdelivered\b",
    "cancelled": r"\bcancell?ed\b",
    "failed": r"\bfailed\b",
    "unfulfilled": r"\bunfulfilled\b",
}


def _statuses(text: str) -> set[str]:
    # Remove the longer phrase first so it cannot also match "refunded".
    text = text.lower()
    partial = bool(re.search(_STATUS_PATTERNS["partially_refunded"], text))
    text = re.sub(_STATUS_PATTERNS["partially_refunded"], "", text)
    found = {name for name, pattern in _STATUS_PATTERNS.items()
             if name != "partially_refunded" and re.search(pattern, text)}
    if partial:
        found.add("partially_refunded")
    return found


def draft_facts_supported(draft: str, order: Order) -> bool:
    """Require every numeric token to appear in normalized order data."""
    if re.search(r"\b(?:not|never|isn't|wasn't|hasn't)\s+(?:yet\s+)?(?:paid|pending|refunded|shipped|delivered|cancelled|canceled|failed)\b", draft, re.I):
        return False
    values = order.model_dump(exclude={"source", "payment_ids"})
    def collect(value):
        if isinstance(value, dict):
            return " ".join(collect(item) for item in value.values())
        if isinstance(value, list):
            return " ".join(collect(item) for item in value)
        return str(value)
    facts = set(_FACT.findall(collect(values)))
    if not all(token in facts for token in _FACT.findall(draft)):
        return False
    status_values = [order.payment_status, order.fulfilment_status, order.refund_status]
    status_values.extend(shipment.status for shipment in order.shipments)
    allowed = _statuses(" ".join(status_values))
    if order.payment_status.lower() == "succeeded":
        allowed.add("paid")
    return _statuses(draft) <= allowed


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
        if any(shipment.late is True for shipment in order.shipments):
            reasons.append("parcel_late")
        if any(shipment.status.lower() == "failed" for shipment in order.shipments):
            reasons.append("shipment_exception_requires_review")
        data = order.model_dump()
        if any(data.get(field) in (None, UNKNOWN, [], {}) for field in required_fields):
            reasons.append("connector_field_unknown")
        if order.payment_status.lower() in {"failed", "refunded", "disputed", "partially_refunded"} or order.refund_status.lower() not in {"none"} or order.dispute_status.lower() != "none":
            reasons.append("connector_payment_requires_review")
        if not draft_facts_supported(draft, order):
            reasons.append("connector_facts_unverified")
    return reasons


def classify_order_status_request(text: str) -> str | None:
    """Recognize only simple status questions; everything else requires review."""
    clean = re.sub(r"[?!.,]", "", (text or "").strip().lower())
    clean = re.sub(r"\s+#([a-z-]*\d[a-z0-9-]*)$", "", clean)
    if re.fullmatch(r"please tell me the status of (?:my |the )?(?:order|purchase)", clean):
        return "order_status"
    if re.fullmatch(r"(?:where is|where's|what is the status of|what's the status of|status of) (?:my |the )?(?:order|purchase)", clean):
        return "order_status"
    if re.fullmatch(r"(?:where is|where's|what is the status of|what's the status of|status of) (?:my |the )?(?:parcel|package|shipment|delivery)", clean):
        return "shipping_status"
    return None


def render_order_facts(order: Order, intent: str) -> str | None:
    """Render a reply only when all facts that it would use are known."""
    required = (order.order_id, order.placed_at, order.totals, order.currency,
                order.payment_status, order.fulfilment_status, order.refund_status, order.dispute_status)
    if any(v in (None, "", UNKNOWN) for v in required) or not isinstance(order.items, list) or not order.items:
        return None
    if order.payment_status.lower() not in {"paid", "succeeded", "pending", "failed", "refunded", "partially_refunded"} or order.refund_status.lower() not in {"none", "refunded", "partially_refunded"} or order.dispute_status.lower() != "none":
        return None
    if any(item.name == UNKNOWN or item.quantity == UNKNOWN or item.unit_price == UNKNOWN for item in order.items):
        return None
    # Remove line breaks from merchant-controlled names before rendering.
    items = "; ".join(f"{' '.join(item.name.split())[:120]} (quantity {item.quantity}, {order.currency} {item.unit_price} each)" for item in order.items[:50])
    facts = (f"Order {order.order_id}\nPlaced: {order.placed_at}.\nItems: {items}.\n"
             f"Total: {order.currency} {order.totals}.\nPayment: {order.payment_status}.\n"
             f"Fulfilment: {order.fulfilment_status}.")
    if order.refund_status.lower() != "none":
        facts += f" Refund: {order.refund_status}."
    if intent == "shipping_status":
        if not order.shipments:
            facts += " No carrier delivery date has been given yet."
        for shipment in order.shipments:
            known = []
            if shipment.carrier not in ("", UNKNOWN):
                known.append(shipment.carrier)
            if shipment.tracking_number not in ("", UNKNOWN):
                known.append(f"tracking {shipment.tracking_number}")
            if shipment.status not in ("", UNKNOWN):
                known.append(f"status {shipment.status}")
            facts += f" Shipment: {', '.join(known)}." if known else " Shipment status is not available yet."
            if shipment.estimate_source in {"ship24", "carrier"} and shipment.estimated_arrival not in ("", UNKNOWN):
                facts += f" The carrier's estimate is {shipment.estimated_arrival}."
            else:
                facts += " No carrier delivery date has been given yet."
            if shipment.tracking_stale:
                if shipment.tracking_age_seconds == UNKNOWN:
                    return None
                facts += f" Tracking information is {shipment.tracking_age_seconds} seconds old."
    elif intent != "order_status":
        return None
    return facts


def render_order_fulfilment_facts(order: Order, intent: str, *, include_review_note: bool = True) -> str | None:
    """Show independently sourced order and shipping details while payment needs review."""
    if (intent not in {"order_status", "shipping_status"} or order.source.get("order_id") != "shopify" or
            order.order_id in ("", UNKNOWN) or order.placed_at in ("", UNKNOWN) or
            order.fulfilment_status not in {"unfulfilled", "partial", "fulfilled"} or
            not isinstance(order.items, list) or not order.items or
            any(item.name in ("", UNKNOWN) or item.quantity in (None, UNKNOWN) for item in order.items)):
        return None
    items = "; ".join(f"{' '.join(item.name.split())[:120]} (quantity {item.quantity})" for item in order.items[:50])
    reply = (f"Order {order.order_id}\nPlaced: {order.placed_at}.\nItems: {items}.\n"
             f"Fulfilment: {order.fulfilment_status}.")
    if intent == "shipping_status":
        for shipment in order.shipments:
            known = []
            if shipment.carrier not in ("", UNKNOWN):
                known.append(shipment.carrier)
            if shipment.tracking_number not in ("", UNKNOWN):
                known.append(f"tracking {shipment.tracking_number}")
            if shipment.status not in ("", UNKNOWN):
                known.append(f"status {shipment.status}")
            if known:
                reply += "\nShipment: " + ", ".join(known) + "."
            if shipment.estimate_source in {"ship24", "carrier"} and shipment.estimated_arrival not in ("", UNKNOWN):
                reply += f"\nThe carrier's estimate is {shipment.estimated_arrival}."
    if include_review_note:
        reply += "\nA team member will review this information before following up."
    return reply


async def validate_commerce_claim(cur, tenant_id, ticket_id, final_text, commerce):
    """Recheck identity, current snapshot and connector health at send claim."""
    from email.utils import parseaddr
    try:
        await cur.execute("SELECT config FROM tenants WHERE id = %s FOR SHARE", (tenant_id,))
        tenant = await cur.fetchone()
        settings = (tenant or {}).get("config") or {}
        if (settings.get("category_autonomy") or {}).get("order_status", "shadow") != "auto":
            return "autonomy_requires_review"
        connector_ids = commerce["connector_ids"]
        if not connector_ids or len(set(connector_ids)) != len(connector_ids):
            return "connector_unavailable"
        await cur.execute("""SELECT identity_level, identity_source, customer_id, sender, source, order_snapshot FROM tickets
            WHERE tenant_id = %s AND id = %s""", (tenant_id, ticket_id))
        row = await cur.fetchone()
        if not row or row["identity_level"] != "verified" or row["source"] != "gmail" or row.get("identity_source") not in {"gmail_dmarc_pass", "gmail_spf_dkim_pass"} or not row["customer_id"]:
            return "connector_identity_unverified"
        address = parseaddr(row["sender"] or "")[1].strip().lower()
        await cur.execute("SELECT value FROM customer_identifiers WHERE tenant_id = %s AND customer_id = %s AND type = 'email'", (tenant_id, row["customer_id"]))
        identifiers = {str(item["value"]).strip().lower() for item in await cur.fetchall()}
        if not address or identifiers != {address}:
            return "order_recipient_mismatch"
        snapshot = row["order_snapshot"] or []
        if len(snapshot) != 1:
            return "connector_order_changed"
        order = Order.model_validate(snapshot[0])
        from datetime import datetime, timezone
        for shipment in order.shipments:
            try:
                estimate = date.fromisoformat(shipment.estimated_arrival[:10]) if shipment.estimate_source in {"ship24", "carrier"} else None
            except (TypeError, ValueError):
                estimate = None
            if shipment.late is True or is_late(shipment.status, estimate, datetime.now(timezone.utc).date(), int(settings.get("late_after_days", 3))) is True:
                return "parcel_late"
        expected = render_order_facts(order, commerce["intent"])
        if not expected or expected not in final_text or not draft_facts_supported(final_text, order):
            return "connector_facts_unverified"
        await cur.execute("""SELECT id, health_generation FROM connector_configs WHERE tenant_id = %s AND id = ANY(%s::uuid[])
            AND enabled AND health = 'healthy' FOR SHARE""", (tenant_id, connector_ids))
        health_rows = await cur.fetchall()
        expected_generations = commerce.get("connector_generations") or {}
        if len(health_rows) != len(connector_ids) or any(expected_generations.get(str(row["id"])) != row["health_generation"] for row in health_rows):
            return "connector_unhealthy"
        return None
    except Exception:
        return "connector_validation_unavailable"
