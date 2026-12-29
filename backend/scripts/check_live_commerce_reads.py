"""Check customer-scoped order and payment reads in configured sandboxes."""
import asyncio
import argparse
from email.utils import parseaddr
import json
from pathlib import Path
import sys

from dotenv import dotenv_values

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from connectors.commerce_clients import ShopifyReadClient, StripeReadClient
from connectors.orders import map_shopify_graphql, map_stripe


def email(value):
    return parseaddr(value or "")[1].strip().lower()


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture-case", type=int, choices=range(1, 11))
    args = parser.parse_args()
    config = dotenv_values(".env")
    required = ("LIVE_SHOPIFY_DEV_SHOP", "LIVE_SHOPIFY_DEV_TOKEN", "LIVE_STRIPE_TEST_RESTRICTED_KEY", "LIVE_SCENARIO_EMAIL")
    if any(not config.get(key) for key in required):
        raise RuntimeError("Sandbox settings missing")
    if not config["LIVE_STRIPE_TEST_RESTRICTED_KEY"].startswith("rk_test_"):
        raise RuntimeError("A restricted Stripe test key is required")
    if args.fixture_case is not None:
        ground_truth = json.loads((Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "commerce" / "ground_truth.json").read_text(encoding="utf-8"))
        address = email(ground_truth[args.fixture_case - 1]["email"])
    else:
        address = email(config["LIVE_SCENARIO_EMAIL"])
    shopify = ShopifyReadClient(config["LIVE_SHOPIFY_DEV_SHOP"], config["LIVE_SHOPIFY_DEV_TOKEN"])
    matches = await shopify.find_customers(address)
    customers = [c for c in ((matches.get("customers") or {}).get("nodes") or [])
                 if email((c.get("defaultEmailAddress") or {}).get("emailAddress")) == address]
    if len(customers) != 1:
        print("Shopify matched customer count:", len(customers))
        return 1
    response = await shopify.orders_for_customer(customers[0]["id"])
    customer = response.get("customer") or {}
    if email((customer.get("defaultEmailAddress") or {}).get("emailAddress")) != address:
        raise RuntimeError("Shopify identity changed")
    orders = [row for row in (customer.get("orders") or {}).get("nodes", []) if email(row.get("email")) == address]
    shipment_count = sum(len(row.get("fulfillments") or []) for row in orders)
    print("Shopify orders:", len(orders))
    print("Shopify fulfillment records:", shipment_count)
    mapped = [map_shopify_graphql(row) for row in orders]
    shipments = [shipment for order in mapped for shipment in order.shipments]
    print("Mapped shipments:", len(shipments))
    print("Shipments with known status:", sum(item.status != "unknown" for item in shipments))
    print("Shipments with carrier estimates:", sum(item.estimated_arrival != "unknown" for item in shipments))
    stripe = StripeReadClient(config["LIVE_STRIPE_TEST_RESTRICTED_KEY"])
    found = await stripe.list_for_customer("customers", email=address)
    stripe_customers = [row for row in found.get("data", []) if email(row.get("email")) == address]
    if len(stripe_customers) != 1 or found.get("has_more"):
        print("Stripe matched customer count:", len(stripe_customers))
        return 1
    charges = await stripe.list_for_customer("charges", customer=stripe_customers[0]["id"])
    matching = [row for row in charges.get("data", []) if email((row.get("billing_details") or {}).get("email") or row.get("receipt_email")) == address]
    print("Stripe matching charges:", len(matching))
    print("Charges with known payment status:", sum(map_stripe(row).payment_status != "unknown" for row in matching))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except Exception as exc:
        print("Sandbox commerce read failed:", type(exc).__name__)
        raise SystemExit(1) from None
