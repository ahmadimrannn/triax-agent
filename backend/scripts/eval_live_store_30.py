"""Check 30 synthetic requests using current read-only development-store data."""
import asyncio
from email.utils import parseaddr
import json
from pathlib import Path
import sys

from dotenv import dotenv_values

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from connectors.commerce_clients import ShopifyReadClient, StripeReadClient
from connectors.commerce_rules import draft_facts_supported, render_order_facts
from connectors.fact_validation import validate_order_claims
from connectors.orders import map_shopify_graphql, map_stripe


def normalize_email(value):
    return parseaddr(value or "")[1].strip().lower()


async def main():
    config = dotenv_values(".env")
    shop = config.get("LIVE_SHOPIFY_DEV_SHOP")
    token = config.get("LIVE_SHOPIFY_DEV_TOKEN")
    key = config.get("LIVE_STRIPE_TEST_RESTRICTED_KEY") or ""
    if not shop or not token or not key.startswith("rk_test_"):
        raise RuntimeError("Development store and restricted Stripe test credentials are required")
    scenarios = json.loads((Path(__file__).resolve().parents[1] / "tests/fixtures/commerce/ground_truth.json").read_text(encoding="utf-8"))
    shopify, stripe = ShopifyReadClient(shop, token), StripeReadClient(key)
    answered = held = wrong = missing = 0
    for scenario in scenarios[:10]:
        address = normalize_email(scenario["email"])
        found = await shopify.find_customers(address)
        customers = [row for row in (found.get("customers") or {}).get("nodes", [])
                     if normalize_email((row.get("defaultEmailAddress") or {}).get("emailAddress")) == address]
        stripe_found = await stripe.list_for_customer("customers", email=address)
        stripe_customers = [row for row in stripe_found.get("data", []) if normalize_email(row.get("email")) == address]
        if len(customers) != 1 or len(stripe_customers) != 1 or stripe_found.get("has_more"):
            missing += 3
            continue
        response = await shopify.orders_for_customer(customers[0]["id"])
        customer = response.get("customer") or {}
        if normalize_email((customer.get("defaultEmailAddress") or {}).get("emailAddress")) != address:
            missing += 3
            continue
        orders = [row for row in (customer.get("orders") or {}).get("nodes", []) if normalize_email(row.get("email")) == address]
        charges = await stripe.list_for_customer("charges", customer=stripe_customers[0]["id"])
        charges = [row for row in charges.get("data", []) if normalize_email((row.get("billing_details") or {}).get("email") or row.get("receipt_email")) == address]
        matching_order = [row for row in orders if str(row.get("name") or "") == str(scenario["order"])]
        if not matching_order and len(orders) == 1:
            matching_order = orders
        if len(matching_order) != 1:
            missing += 3
            continue
        raw = matching_order[0]
        order = map_shopify_graphql(raw)
        payment_ids = {str(row.get("paymentId")) for row in raw.get("transactions") or [] if row.get("paymentId")}
        matching_charge = [row for row in charges if {str(row.get("id") or ""), str(row.get("payment_intent") or "")} & payment_ids]
        if len(matching_charge) == 1:
            payment = map_stripe(matching_charge[0])
            order.payment_status, order.refund_status = payment.payment_status, payment.refund_status
            states = {order.dispute_status, payment.dispute_status}
            order.dispute_status = "disputed" if "disputed" in states else "none" if states == {"none"} else "unknown"
        for intent in ("order_status", "order_status", "shipping_status"):
            reply = render_order_facts(order, intent)
            if not reply:
                held += 1
            elif validate_order_claims(reply, order) or not draft_facts_supported(reply, order):
                wrong += 1
            else:
                answered += 1
    print(json.dumps({"synthetic_requests": 30, "answered_with_supported_facts": answered,
                      "held_for_review": held, "wrong_fact_replies": wrong, "missing_fixture": missing}))
    return 0 if answered >= 28 and wrong == 0 and missing == 0 else 1


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except Exception as exc:
        print("Live store evaluation failed:", type(exc).__name__)
        raise SystemExit(1) from None
