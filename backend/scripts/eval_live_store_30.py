"""Check 30 synthetic requests using current read-only development-store data."""
import argparse
import asyncio
from email.utils import parseaddr
import json
from pathlib import Path
import sys

from dotenv import dotenv_values

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from connectors.commerce_clients import ShopifyReadClient, StripeReadClient
from connectors.commerce_rules import draft_facts_supported, order_auto_send_holds, render_order_facts
from connectors.fact_validation import validate_order_claims
from connectors.orders import map_shopify_graphql, map_stripe


def normalize_email(value):
    return parseaddr(value or "")[1].strip().lower()


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--graph-run", help="Score saved graph drafts against current development-store reads")
    args = parser.parse_args()
    config = dotenv_values(".env")
    shop = config.get("LIVE_SHOPIFY_DEV_SHOP")
    token = config.get("LIVE_SHOPIFY_DEV_TOKEN")
    key = config.get("LIVE_STRIPE_TEST_RESTRICTED_KEY") or ""
    if not shop or not token or not key.startswith("rk_test_"):
        raise RuntimeError("Development store and restricted Stripe test credentials are required")
    scenarios = json.loads((Path(__file__).resolve().parents[1] / "tests/fixtures/commerce/ground_truth.json").read_text(encoding="utf-8"))
    shopify, stripe = ShopifyReadClient(shop, token), StripeReadClient(key)
    answered = held = gate_holds = wrong = missing = 0
    details = []
    for index, scenario in enumerate(scenarios[:10], start=1):
        address = normalize_email(scenario["email"])
        if scenario.get("payment_status") == "failed":
            address = f"triax-seed-{index:02d}@example.com"
        found = await shopify.find_customers(address)
        customers = [row for row in (found.get("customers") or {}).get("nodes", [])
                     if normalize_email((row.get("defaultEmailAddress") or {}).get("emailAddress")) == address]
        stripe_found = await stripe.list_for_customer("customers", email=address)
        stripe_customers = [row for row in stripe_found.get("data", []) if normalize_email(row.get("email")) == address]
        if len(customers) != 1 or len(stripe_customers) != 1 or stripe_found.get("has_more"):
            missing += 3
            details.append({"fixture": index, "reason": "customer_match_missing_or_ambiguous"})
            continue
        response = await shopify.orders_for_customer(customers[0]["id"])
        customer = response.get("customer") or {}
        if normalize_email((customer.get("defaultEmailAddress") or {}).get("emailAddress")) != address:
            missing += 3
            details.append({"fixture": index, "reason": "shopify_identity_changed"})
            continue
        orders = [row for row in (customer.get("orders") or {}).get("nodes", []) if normalize_email(row.get("email")) == address]
        charge_page = await stripe.list_for_customer("charges", customer=stripe_customers[0]["id"])
        if charge_page.get("has_more") is not False:
            missing += 3
            details.append({"fixture": index, "reason": "stripe_charge_history_incomplete"})
            continue
        charges = [row for row in charge_page.get("data", []) if normalize_email((row.get("billing_details") or {}).get("email") or row.get("receipt_email")) == address]
        matching_order = [row for row in orders if str(row.get("name") or "") == str(scenario["order"])]
        if not matching_order and len(orders) == 1:
            matching_order = orders
        if len(matching_order) != 1:
            missing += 3
            details.append({"fixture": index, "reason": "order_match_missing_or_ambiguous"})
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
        for variant, intent in enumerate(("order_status", "order_status", "shipping_status"), 1):
            if args.graph_run:
                if args.graph_run not in {"phase41-live-store-graph-20261229", "phase41-live-store-replayed-triage-20261229", "phase41-live-store-replayed-new-token-20261229"}:
                    raise RuntimeError("Unrecognized graph evaluation run")
                case_path = Path(__file__).resolve().parents[1] / "evals/results" / args.graph_run / "cases" / f"phase41_live_{index:02d}_{variant}.json"
                if not case_path.is_file():
                    missing += 1
                    continue
                record = json.loads(case_path.read_text(encoding="utf-8"))
                reply = record.get("assembled_reply") or ""
                if not reply or order.order_id not in reply:
                    held += 1
                    details.append({"fixture": index, "intent": intent, "reason": "draft_did_not_identify_order"})
                    continue
            else:
                reply = render_order_facts(order, intent)
            if not reply:
                held += 1
                reason = "shipment_missing" if intent == "shipping_status" and not order.shipments else "required_field_unknown"
                if intent == "shipping_status" and order.shipments:
                    reason = "shipment_field_unknown" if any(
                        value in ("", "unknown") for shipment in order.shipments
                        for value in (shipment.tracking_number, shipment.carrier, shipment.status)) else reason
                if order.payment_status not in {"paid", "succeeded", "pending"} or order.refund_status != "none" or order.dispute_status != "none":
                    reason = "payment_refund_or_dispute_requires_review"
                details.append({"fixture": index, "intent": intent, "reason": reason})
            elif validate_order_claims(reply, order) or not draft_facts_supported(reply, order):
                wrong += 1
            else:
                answered += 1
                gate_holds += bool(order_auto_send_holds(intent=intent, verified=True, matched=[order],
                                                        healthy=True, required_fields=(), draft=reply))
    result = {"synthetic_requests": 30, "graph_run": args.graph_run, "answered_with_supported_facts": answered,
              "draft_unavailable": held, "missing_fixture": missing,
              "gate_holds_among_answered": gate_holds, "details": details}
    result["wrong_fact_replies_among_answered" if args.graph_run else "wrong_fact_replies"] = wrong
    print(json.dumps(result))
    return 0 if answered >= 28 and wrong == 0 and missing == 0 else 1


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except Exception as exc:
        print("Live store evaluation failed:", type(exc).__name__)
        raise SystemExit(1) from None
