"""Conservative checks for structured claims in one customer's order reply."""
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from connectors.commerce_rules import _statuses
from connectors.orders import Order

_MONEY = re.compile(r"(?<!\w)(?:(?P<symbol>[$£€])\s*(?P<amount>\d+(?:\.\d{1,2})?)|(?P<currency>USD|GBP|EUR|CAD|AUD)\s*(?P<amount2>\d+(?:\.\d{1,2})?))\b", re.I)
_DATE = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{4}|(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{1,2},?\s+\d{4})\b", re.I)
_ORDER = re.compile(r"(?:#|\border\s*#?\s*)([a-z-]*\d[a-z0-9-]*)", re.I)
_TRACKING = re.compile(r"\btracking(?:\s+(?:number|id))?\s*[:#]?\s*([a-z0-9-]*\d[a-z0-9-]*)", re.I)


def _date(value):
    value = str(value or "").strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%m-%d-%Y", "%d-%m-%Y", "%B %d, %Y", "%b %d, %Y", "%B %d %Y", "%b %d %Y"):
        try:
            return datetime.strptime(value[:10] if fmt == "%Y-%m-%d" else value, fmt).date()
        except ValueError:
            continue
    return None


def validate_order_claims(text: str, order: Order) -> list[str]:
    reasons = []
    allowed_status = _statuses(" ".join([order.payment_status, order.fulfilment_status, order.refund_status, *[s.status for s in order.shipments]]))
    if order.payment_status.lower() == "succeeded":
        allowed_status.add("paid")
    for status in sorted(_statuses(text) - allowed_status):
        reasons.append(f"unverified_fact:status:{status}")
    if re.search(r"\b(?:not|never|isn't|wasn't|hasn't)\s+(?:yet\s+)?(?:paid|pending|refunded|shipped|delivered|cancelled|canceled|failed)\b", text, re.I):
        reasons.append("unverified_fact:status")
    expected_order = order.order_id.lstrip("#").lower()
    if any(match.lower() != expected_order for match in _ORDER.findall(text)):
        reasons.append("unverified_fact:order_id")
    tracking = {s.tracking_number.lower() for s in order.shipments if s.tracking_number != "unknown"}
    if any(match.lower() not in tracking for match in _TRACKING.findall(text)):
        reasons.append("unverified_fact:tracking")
    dates = {_date(order.placed_at), *(_date(s.estimated_arrival) for s in order.shipments)} - {None}
    for raw in _DATE.findall(text):
        if _date(raw) not in dates:
            reasons.append("unverified_fact:date")
    prices = [order.totals]
    if isinstance(order.items, list):
        prices += [item.unit_price for item in order.items]
    amounts = set()
    for value in prices:
        try:
            amounts.add(Decimal(value))
        except (InvalidOperation, ValueError, TypeError):
            pass
    for match in _MONEY.finditer(text):
        currency = (match.group("currency") or {"$": "USD", "£": "GBP", "€": "EUR"}.get(match.group("symbol"), "")).upper()
        if currency != order.currency.upper() or Decimal(match.group("amount") or match.group("amount2")) not in amounts:
            reasons.append("unverified_fact:price")
    return list(dict.fromkeys(reasons))


def score_reply_facts(text, facts, customer_id, citations):
    """Separate unsupported claims from supported claims lacking citations."""
    from connectors.commerce_rules import draft_facts_supported
    from connectors.tool_facts import ToolFact

    parsed = [ToolFact.model_validate(item) for item in facts if str(item.get("source_id") or "").startswith("order:")]
    wrong = unverified = False
    for part in re.split(r"(?<=[;.!?])\s+", text or ""):
        if not (_statuses(part) or _DATE.search(part) or _MONEY.search(part) or _ORDER.search(part) or _TRACKING.search(part)):
            continue
        matches = []
        for fact in parsed:
            if fact.customer_id != str(customer_id):
                continue
            order = Order.model_validate(fact.fields)
            if not validate_order_claims(part, order) and draft_facts_supported(part, order):
                matches.append(fact)
        if not matches:
            wrong = True
        elif not any(fact.source_id in citations for fact in matches):
            unverified = True
    return {"wrong": wrong, "unverified": unverified}
