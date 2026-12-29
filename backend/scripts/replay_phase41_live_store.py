"""Replay deterministic review drafting against current read-only sandbox data.

This does not execute the full graph or make model calls.
"""
import asyncio
from email.utils import parseaddr
import json
from pathlib import Path
import sys

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def email(value):
    return parseaddr(value or "")[1].strip().lower()


async def main():
    from connectors.commerce_clients import ShopifyReadClient, StripeReadClient
    from connectors.orders import Order, map_shopify_graphql
    from connectors.tool_facts import order_fact, redacted_order_snapshot, redacted_tool_fact, select_order
    from graph.nodes.draft_agent_node import _verified_partial_order
    from graph.nodes.provider_context_node import _complete_shopify_history, _complete_stripe_charges, _merge_order_payments

    env = dotenv_values(ROOT / ".env")
    key = env.get("LIVE_STRIPE_TEST_RESTRICTED_KEY") or ""
    if not key.startswith("rk_test_"):
        raise RuntimeError("A restricted Stripe test key is required")
    shopify = ShopifyReadClient(env["LIVE_SHOPIFY_DEV_SHOP"], env["LIVE_SHOPIFY_DEV_TOKEN"])
    stripe = StripeReadClient(key)
    scope_result = await shopify._query("query { currentAppInstallation { accessScopes { handle } } }", {})
    scopes = {item.get("handle") for item in (scope_result.get("currentAppInstallation") or {}).get("accessScopes") or []}
    full_scope = "read_all_orders" in scopes
    scenarios = json.loads((ROOT / "tests/fixtures/commerce/ground_truth.json").read_text(encoding="utf-8"))[:10]
    if len(scenarios) != 10:
        raise RuntimeError("Expected ten fixture customers")
    counts = {"cases": 0, "details_with_citations": 0, "clarification_required": 0,
              "unmatched_payment_holds": 0, "unavailable": 0, "incomplete_history": 0}
    for index, scenario in enumerate(scenarios, 1):
        address = email(scenario["email"])
        if scenario.get("payment_status") == "failed":
            address = f"triax-seed-{index:02d}@example.com"
        shop = await shopify.find_customers(address)
        matches = [row for row in (shop.get("customers") or {}).get("nodes", [])
                   if email((row.get("defaultEmailAddress") or {}).get("emailAddress")) == address]
        stripe_page = await stripe.list_for_customer("customers", email=address)
        stripe_matches = [row for row in stripe_page.get("data", []) if email(row.get("email")) == address]
        if len(matches) != 1 or len(stripe_matches) != 1 or stripe_page.get("has_more") is not False:
            counts["cases"] += 3
            counts["unavailable"] += 3
            continue
        raw = await shopify.orders_for_customer(matches[0]["id"])
        customer = raw.get("customer") or {}
        if email((customer.get("defaultEmailAddress") or {}).get("emailAddress")) != address:
            raise RuntimeError("Store customer identity changed")
        connection = customer.get("orders") or {}
        all_nodes = connection.get("nodes") or []
        nodes = [node for node in all_nodes if email(node.get("email")) == address]
        current_scopes = {item.get("handle") for item in (raw.get("currentAppInstallation") or {}).get("accessScopes") or []}
        complete = _complete_shopify_history(full_scope, connection, all_nodes, nodes, current_scopes)
        orders = [map_shopify_graphql(node) for node in nodes]
        payment_ids = [{str(transaction["paymentId"]) for transaction in node.get("transactions") or []
                        if transaction.get("paymentId")} for node in nodes]
        charge_page = await stripe.list_for_customer("charges", customer=stripe_matches[0]["id"])
        charges = _complete_stripe_charges(charge_page, address)
        orders, unmatched = _merge_order_payments(orders, payment_ids, charges, has_shopify=True)
        for message in ("Where is my order?", "Please tell me the status of my order.", "Where is my shipment?"):
            counts["cases"] += 1
            counts["unmatched_payment_holds"] += bool(unmatched)
            counts["incomplete_history"] += not complete
            selected = select_order(orders, message, history_complete=complete)
            if not selected:
                counts["clarification_required"] += 1
            if len(orders) != 1:
                counts["unavailable"] += 1
                continue
            order = orders[0]
            snapshot = Order.model_validate(redacted_order_snapshot(order))
            state = {"customer_id": "eval-customer", "tool_facts": [redacted_tool_fact(order_fact(order, "eval-customer"))]}
            candidate, citations = _verified_partial_order(snapshot, state, message, include_review_note=bool(selected))
            if candidate and citations:
                counts["details_with_citations"] += 1
            else:
                counts["unavailable"] += 1
    print(json.dumps({**counts, "read_all_orders": full_scope, "model_calls": 0,
                      "note": "Deterministic sandbox replay; not a full graph run"}))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print("Sandbox replay failed:", type(exc).__name__)
        raise SystemExit(1) from None
