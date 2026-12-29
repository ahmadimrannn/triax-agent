"""Normalized order records and pure provider response mappers."""
from typing import Literal
from decimal import Decimal
from datetime import datetime, timezone
from pydantic import BaseModel, Field

UNKNOWN = "unknown"

STATUS_MAP = {
    "paid": "paid", "succeeded": "paid", "success": "paid", "pending": "pending",
    "processing": "pending", "refunded": "refunded", "partially_refunded": "partially_refunded",
    "shipped": "shipped", "in_transit": "in_transit", "out_for_delivery": "out_for_delivery",
    "delivered": "delivered", "cancelled": "cancelled", "canceled": "cancelled",
    "failed": "failed", "failure": "failed", "failed_attempt": "failed",
    "info_received": "pending", "unfulfilled": "unfulfilled",
}


def canonical_status(raw):
    key = str(raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    return STATUS_MAP.get(key, UNKNOWN)

class OrderItem(BaseModel):
    name: str = UNKNOWN
    quantity: int | Literal["unknown"] = UNKNOWN
    unit_price: str = UNKNOWN

class Shipment(BaseModel):
    items: list[OrderItem] = Field(default_factory=list)
    tracking_number: str = UNKNOWN
    carrier: str = UNKNOWN
    status: str = UNKNOWN
    estimated_arrival: str = UNKNOWN
    estimate_source: str = UNKNOWN
    tracking_age_seconds: int | Literal["unknown"] = UNKNOWN
    tracking_stale: bool = False
    late: bool | Literal["unknown"] = UNKNOWN

class Order(BaseModel):
    order_id: str = UNKNOWN
    placed_at: str = UNKNOWN
    items: list[OrderItem] | Literal["unknown"] = UNKNOWN
    totals: str = UNKNOWN
    currency: str = UNKNOWN
    discounts: str = UNKNOWN
    payment_status: str = UNKNOWN
    fulfilment_status: Literal["unfulfilled", "partial", "fulfilled", "unknown"] = UNKNOWN
    shipments: list[Shipment] = Field(default_factory=list)
    payment_ids: list[str] = Field(default_factory=list)
    masked_shipping_address: str = UNKNOWN
    refund_status: str = UNKNOWN
    dispute_status: str = UNKNOWN
    source: dict[str, str] = Field(default_factory=dict)


def _text(value, maximum=200):
    return str(value)[:maximum] if value is not None and value != "" else UNKNOWN


def _item(item):
    quantity = item.get("quantity")
    return OrderItem(name=_text(item.get("name") or item.get("title")),
                     quantity=quantity if isinstance(quantity, int) and not isinstance(quantity, bool) and quantity >= 0 else UNKNOWN,
                     unit_price=_text(item.get("price")))


def map_shopify(raw: dict) -> Order:
    """Map a Shopify order without retaining raw customer data."""
    fulfilment = ({None: "unfulfilled", "unfulfilled": "unfulfilled", "partial": "partial", "fulfilled": "fulfilled"}.get(raw.get("fulfillment_status"), UNKNOWN) if "fulfillment_status" in raw else UNKNOWN)
    address = raw.get("shipping_address") or {}
    masked = ", ".join(_text(address.get(k)) for k in ("city", "province", "country") if address.get(k)) or UNKNOWN
    shipments = []
    for f in raw.get("fulfillments") or []:
        if not isinstance(f, dict):
            continue
        numbers = f.get("tracking_numbers") or ([f.get("tracking_number")] if f.get("tracking_number") else [])
        for number in numbers or [None]:
            shipments.append(Shipment(items=[_item(i) for i in f.get("line_items", []) if isinstance(i, dict)],
                tracking_number=_text(number), carrier=_text(f.get("tracking_company")), status=canonical_status(f.get("shipment_status")),
                estimated_arrival=_text(f.get("estimated_delivery_at")),
                estimate_source="shopify" if f.get("estimated_delivery_at") else UNKNOWN))
    financial = canonical_status(raw.get("financial_status"))
    values = dict(order_id=_text(raw.get("name") or raw.get("id")), placed_at=_text(raw.get("created_at")),
        items=[_item(i) for i in raw.get("line_items", []) if isinstance(i, dict)] if isinstance(raw.get("line_items"), list) else UNKNOWN, totals=_text(raw.get("total_price")),
        currency=_text(raw.get("currency")), discounts=_text(raw.get("total_discounts")), payment_status=financial,
        fulfilment_status=fulfilment, shipments=shipments, masked_shipping_address=masked,
        refund_status=financial if financial in {"refunded", "partially_refunded"} else ("none" if financial != UNKNOWN else UNKNOWN),
        dispute_status="disputed" if raw.get("disputes") else "none" if "disputes" in raw else UNKNOWN)
    values["source"] = {key: ("shopify" if key in values and values[key] != UNKNOWN else UNKNOWN) for key in Order.model_fields if key != "source"}
    if "fulfillments" not in raw:
        values["source"]["shipments"] = UNKNOWN
    return Order(**values)


def map_stripe(raw: dict) -> Order:
    """Map a Stripe payment or invoice; Stripe cannot establish fulfilment."""
    amount = raw.get("amount_total", raw.get("amount"))
    currency = str(raw.get("currency") or "").lower()
    # Stripe amounts use the smallest currency unit; unsupported currencies stay unknown.
    exponent = 0 if currency in {"bif", "clp", "djf", "gnf", "jpy", "kmf", "krw", "mga", "pyg", "rwf", "ugx", "vnd", "vuv", "xaf", "xof", "xpf"} else (2 if currency in {"usd", "eur", "gbp", "cad", "aud", "nzd", "chf"} else None)
    total = str(Decimal(amount).scaleb(-exponent)) if isinstance(amount, int) and not isinstance(amount, bool) and exponent is not None else UNKNOWN
    created = raw.get("created")
    try:
        placed = datetime.fromtimestamp(created, tz=timezone.utc).isoformat() if isinstance(created, int) else UNKNOWN
    except (OverflowError, OSError, ValueError):
        placed = UNKNOWN
    refunded_amount = raw.get("amount_refunded")
    refund = "refunded" if raw.get("refunded") is True else ("partially_refunded" if isinstance(refunded_amount, int) and refunded_amount > 0 else ("none" if raw.get("refunded") is False and refunded_amount == 0 else UNKNOWN))
    values = dict(order_id=_text(raw.get("id")), payment_ids=[str(raw["id"])] if raw.get("id") else [], placed_at=placed, totals=total,
        currency=_text(raw.get("currency")), payment_status="disputed" if raw.get("disputed") is True else canonical_status(raw.get("status")),
        refund_status=refund, dispute_status="disputed" if raw.get("disputed") is True else "none" if raw.get("disputed") is False else UNKNOWN)
    values["source"] = {key: ("stripe" if key in values and values[key] != UNKNOWN else UNKNOWN) for key in Order.model_fields if key != "source"}
    return Order(**values)


def map_shopify_graphql(raw: dict) -> Order:
    """Adapt one GraphQL order node into the common order shape."""
    fulfilment = {"UNFULFILLED": "unfulfilled", "PARTIALLY_FULFILLED": "partial", "FULFILLED": "fulfilled"}.get(raw.get("displayFulfillmentStatus"), UNKNOWN)
    money = lambda name: ((raw.get(name) or {}).get("shopMoney") or {}).get("amount")
    items = []
    for item in (raw.get("lineItems") or {}).get("nodes", []):
        price = ((item.get("originalUnitPriceSet") or {}).get("shopMoney") or {}).get("amount")
        items.append(_item({"name": item.get("name"), "quantity": item.get("quantity"), "price": price}))
    shipments = []
    for f in raw.get("fulfillments") or []:
        shipment_items = []
        for entry in (f.get("fulfillmentLineItems") or {}).get("nodes", []):
            line = entry.get("lineItem") or {}
            price = ((line.get("originalUnitPriceSet") or {}).get("shopMoney") or {}).get("amount")
            shipment_items.append(_item({"name": line.get("name"), "quantity": entry.get("quantity"), "price": price}))
        for tracking in f.get("trackingInfo") or [{}]:
            shipments.append(Shipment(items=shipment_items, tracking_number=_text(tracking.get("number")),
                                      carrier=_text(tracking.get("company")), status=canonical_status(f.get("displayStatus")),
                                      estimated_arrival=_text(f.get("estimatedDeliveryAt")),
                                      estimate_source="shopify" if f.get("estimatedDeliveryAt") else UNKNOWN))
    financial = canonical_status(raw.get("displayFinancialStatus"))
    address = raw.get("shippingAddress") or {}
    masked = ", ".join(_text(address.get(k)) for k in ("city", "province", "country") if address.get(k)) or UNKNOWN
    values = dict(order_id=_text(raw.get("name")), placed_at=_text(raw.get("createdAt")), items=items if isinstance(raw.get("lineItems"), dict) else UNKNOWN,
                  totals=_text(money("totalPriceSet")), currency=_text(raw.get("currencyCode")),
                  discounts=_text(money("totalDiscountsSet")), payment_status=financial,
                  fulfilment_status=fulfilment, shipments=shipments, masked_shipping_address=masked,
                  refund_status=financial if financial in {"refunded", "partially_refunded"} else ("none" if financial != UNKNOWN else UNKNOWN),
        dispute_status="disputed" if raw.get("disputes") else "none" if "disputes" in raw else UNKNOWN)
    values["source"] = {key: ("shopify" if key in values and values[key] != UNKNOWN else UNKNOWN) for key in Order.model_fields if key != "source"}
    if "fulfillments" not in raw:
        values["source"]["shipments"] = UNKNOWN
    return Order(**values)
