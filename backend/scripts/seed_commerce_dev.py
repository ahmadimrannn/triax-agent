"""Seed test-only Shopify and Stripe data. Never run with production credentials.

The provider connectors remain read-only; this explicit developer utility requires
separate write credentials. Run with --execute only against a disposable dev store.
"""
import argparse
import base64
import json
import os
import sys
import time
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from connectors.commerce_clients import validate_shop_domain

SHOP_QUERY = "query { shop { plan { partnerDevelopment } } locations(first: 1) { nodes { id } } }"
SEARCH = "query($q: String!) { orders(first: 2, query: $q) { nodes { id name } } }"
ORDER_GET = "query($id: ID!) { order(id: $id) { id } }"
ORDERS_GET = "query($ids: [ID!]!) { nodes(ids: $ids) { ... on Order { id } } }"
CREATE = """mutation($order: OrderCreateOrderInput!, $options: OrderCreateOptionsInput) {
 orderCreate(order: $order, options: $options) { order { id name } userErrors { field message } } }"""
PARTIAL_QUERY = """query($id: ID!) { order(id: $id) { displayFulfillmentStatus
 fulfillmentOrders(first: 10) { nodes { id lineItems(first: 20) { nodes { id remainingQuantity } } } } } }"""
FULFILL = """mutation($fulfillment: FulfillmentInput!) { fulfillmentCreate(fulfillment: $fulfillment) {
 fulfillment { id } userErrors { field message } } }"""
DRAFT_CREATE = """mutation($input: DraftOrderInput!) { draftOrderCreate(input: $input) {
 draftOrder { id invoiceUrl } userErrors { field message } } }"""
DRAFT_GET = """query($id: ID!) { draftOrder(id: $id) { id invoiceUrl status email
 events(first: 30, reverse: true) { nodes { __typename ... on BasicEvent { action message } } }
 order { id email transactions(first: 20) { kind status gateway test } } } }"""


def failed_checkout(shop, token, seed_id, customer, source, ledger, begin, complete, *, defer=False):
    """Prepare a hosted checkout and require an operator to verify the actual decline.

    Shopify does not expose abandoned-checkout payment timeline events through the
    Admin GraphQL abandonedCheckout object. An abandoned checkout alone is not
    proof of an attempted payment, so completion is explicitly operator-verified.
    """
    record = f"shopify-draft:{shop}:{seed_id}"
    verification = f"shopify-decline-verified:{shop}:{seed_id}"
    if ledger.get(verification, {}).get("state") == "done":
        return True
    prior = ledger.get(record, {})
    if prior.get("state") == "done":
        draft = graphql(shop, token, DRAFT_GET, {"id": prior["id"]})["draftOrder"]
        events = ((draft or {}).get("events") or {}).get("nodes", [])
        if (draft and draft.get("status") == "OPEN" and draft.get("email") == customer
                and any(event.get("__typename") == "BasicEvent" and event.get("action") == "payment_failure"
                        and "bogus" in str(event.get("message", "")).lower() for event in events)):
            complete(verification, draft["id"])
            print(f"{seed_id}: verified a Bogus Gateway failure on the open draft")
            return True
        order = (draft or {}).get("order") or {}
        if (draft and draft.get("status") == "COMPLETED" and order.get("email") == customer
                and any(tx.get("status") == "FAILURE" and tx.get("kind") == "SALE"
                        and str(tx.get("gateway", "")).lower() == "bogus" and tx.get("test") is True
                        for tx in order.get("transactions", []))):
            complete(verification, draft["id"])
            print(f"{seed_id}: verified a test-gateway decline on the completed order")
            return True
        if not draft or draft.get("status") != "OPEN":
            raise RuntimeError("Seed draft is missing or no longer open; inspect the dev store before retrying")
    else:
        line_items = [{"title": item["name"], "quantity": item["quantity"],
                       "originalUnitPriceWithCurrency": {"amount": item["price"], "currencyCode": "USD"}}
                      for item in source["line_items"]]
        begin(record)
        result = graphql(shop, token, DRAFT_CREATE, {"input": {"email": customer,
            "lineItems": line_items, "tags": ["triax_seed_id", seed_id]}})["draftOrderCreate"]
        draft = result.get("draftOrder")
        if result.get("userErrors") or not draft or not draft.get("id"):
            raise RuntimeError("Could not create the seed draft; inspect the dev store before retrying")
        complete(record, draft["id"])
    if not draft.get("invoiceUrl"):
        raise RuntimeError("Seed draft has no checkout URL; inspect the dev store before retrying")
    print(f"\n{seed_id}: open this private checkout URL: {draft['invoiceUrl']}")
    print("Confirm Shopify's Test payment gateway (formerly Bogus Gateway) is active. "
          "At checkout use card number 2, name Test payment gateway, any future expiry, and CVV 111.")
    print("Submit the payment, then inspect Orders > Abandoned checkouts for this email "
          "and confirm its timeline shows a declined payment. Do not share the checkout URL.")
    if defer:
        print("Checkout verification deferred; the seed will report an incomplete result.")
        return False
    try:
        answer = input("Type DECLINED only after verifying the gateway and payment event: ")
    except EOFError:
        raise RuntimeError("Hosted checkout requires interactive operator verification; rerun to resume") from None
    if answer.strip() != "DECLINED":
        raise RuntimeError("Decline not verified; rerun to resume the existing draft")
    complete(verification, draft["id"])
    return True


def request(url, *, headers=None, data=None, method="GET"):
    req = Request(url, data=data, headers=headers or {}, method=method)
    with urlopen(req, timeout=30) as response:
        return json.load(response)


def graphql(shop, token, query, variables=None):
    body = json.dumps({"query": query, "variables": variables or {}}).encode()
    result = request(f"https://{shop}/admin/api/2026-10/graphql.json", method="POST", data=body,
                     headers={"Content-Type": "application/json", "X-Shopify-Access-Token": token})
    if result.get("errors"):
        if query == SHOP_QUERY and any(error.get("extensions", {}).get("code") == "ACCESS_DENIED"
                                       and (error.get("path") or [None])[0] == "locations"
                                       for error in result["errors"]):
            raise RuntimeError("Shopify seed token cannot read locations; grant read_locations and refresh the token")
        if any(error.get("extensions", {}).get("code") == "ACCESS_DENIED"
               and "not approved to access" in error.get("message", "").lower()
               for error in result["errors"]):
            raise RuntimeError("Shopify seed app lacks protected customer data access; configure it in the Dev Dashboard")
        raise RuntimeError("Shopify request failed; inspect the dev store before retrying")
    return result["data"]


def stripe(key, path, *, fields=None, idempotency=None):
    headers = {"Authorization": "Basic " + base64.b64encode((key + ":").encode()).decode()}
    data = None
    if fields is not None:
        data = urlencode(fields).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        headers["Idempotency-Key"] = idempotency
    try:
        return request("https://api.stripe.com/v1/" + path, headers=headers, data=data, method="POST" if data else "GET")
    except HTTPError as exc:
        if exc.code == 402:
            response = json.load(exc)
            return response.get("error", {}).get("payment_intent") or {}
        raise RuntimeError("Stripe test request failed; inspect test mode before retrying") from None


def ensure_twenty_shopify_orders(shop, token, truth, fixture_dir, ledger, begin, complete):
    """Add clearly labeled paid fixtures when failed checkouts did not become orders.

    These supplemental imports are separate from the real gateway attempts and
    must never be presented as an order containing a failed payment.
    """
    base_ids = [record["id"] for i in range(1, 21)
                if (record := ledger.get(f"shopify:{shop}:triax-seed-{i:02d}", {})).get("state") == "done"]
    if len(set(base_ids)) != len(base_ids):
        raise RuntimeError("Duplicate order IDs in the seed ledger; inspect the development store")
    if base_ids:
        nodes = graphql(shop, token, ORDERS_GET, {"ids": base_ids})["nodes"]
        if len(nodes) != len(base_ids) or any(not node or node.get("id") != expected
                                              for node, expected in zip(nodes, base_ids)):
            raise RuntimeError("A seed order is missing; inspect the development store")
    count = len(base_ids)
    seen = set(base_ids)
    def add_order(identifier):
        nonlocal count
        if identifier in seen:
            raise RuntimeError("Duplicate order IDs in seed records; inspect the development store")
        seen.add(identifier)
        count += 1
    for i in range(1, 21):
        marker = f"triax-seed-{i:02d}"
        draft_record = ledger.get(f"shopify-draft:{shop}:{marker}", {})
        if draft_record.get("state") != "done":
            continue
        draft = graphql(shop, token, DRAFT_GET, {"id": draft_record["id"]})["draftOrder"]
        if not draft:
            raise RuntimeError("Seed draft is missing; inspect the development store")
        if draft.get("status") == "COMPLETED":
            identifier = (draft.get("order") or {}).get("id")
            if not identifier:
                raise RuntimeError("Completed seed draft has no associated order; inspect the development store")
            add_order(identifier)
        elif draft.get("status") != "OPEN":
            raise RuntimeError("Seed draft has an unexpected status; inspect the development store")
    for index in (21, 22):
        marker = f"triax-seed-{index:02d}"
        record = f"shopify:{shop}:{marker}"
        prior = ledger.get(record, {})
        if prior.get("state") == "done":
            if not graphql(shop, token, ORDER_GET, {"id": prior["id"]})["order"]:
                raise RuntimeError("A supplemental seed order is missing; inspect the development store")
            add_order(prior["id"])
            continue
        found = graphql(shop, token, SEARCH, {"q": f"tag:{marker}"})["orders"]["nodes"]
        if len(found) > 1:
            raise RuntimeError("Duplicate supplemental seed tags found; inspect the development store")
        if found:
            complete(record, found[0]["id"])
            add_order(found[0]["id"])
            continue
        if prior.get("state") == "pending":
            raise RuntimeError("A supplemental seed write has an uncertain outcome; inspect the development store")
        if count >= 20:
            continue
        sample = json.loads((fixture_dir / truth[0]["fixture"]).read_text(encoding="utf-8"))
        items = [{"title": item["name"], "quantity": item["quantity"], "priceSet": {
            "shopMoney": {"amount": item["price"], "currencyCode": "USD"}}} for item in sample["line_items"]]
        email = f"extra{index}@example.test"
        order = {"email": email, "customer": {"toUpsert": {"email": email}}, "currency": "USD",
                 "lineItems": items, "financialStatus": "PAID", "test": True,
                 "tags": ["triax_seed_id", marker, "triax_seed_supplemental"], "transactions": [{
                     "kind": "SALE", "status": "SUCCESS", "gateway": "Triax imported fixture", "test": True,
                     "amountSet": {"shopMoney": {"amount": truth[0]["price"], "currencyCode": "USD"}}}]}
        begin(record)
        result = graphql(shop, token, CREATE, {"order": order, "options": {
            "sendReceipt": False, "sendFulfillmentReceipt": False}})["orderCreate"]
        if result.get("userErrors") or not result.get("order"):
            raise RuntimeError("Shopify rejected a supplemental seed order; inspect the development store")
        complete(record, result["order"]["id"])
        add_order(result["order"]["id"])
        print(f"Created separate supplemental test order {marker}")
        time.sleep(13)
    if count < 20:
        raise RuntimeError("Fewer than 20 Shopify test orders are available; inspect the development store")
    print(f"Shopify seed orders available: {count} (gateway-failed drafts are counted only if completed)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true", help="create records in the verified development store and Stripe test mode")
    parser.add_argument("--defer-checkouts", action="store_true", help="prepare declined checkouts and continue other fixtures; exit incomplete until verified")
    args = parser.parse_args()
    if not args.execute:
        print("Dry run: no provider records created. Use --execute with dev/test credentials.")
        return
    shop = validate_shop_domain(os.environ["SHOPIFY_DEV_SHOP"])
    token, key = os.environ["SHOPIFY_DEV_SEED_TOKEN"], os.environ["STRIPE_TEST_SEED_KEY"]
    if not key.startswith("sk_test_"):
        raise RuntimeError("Stripe seed key must be a test-mode secret key")
    shop_info = graphql(shop, token, SHOP_QUERY)
    if shop_info["shop"]["plan"]["partnerDevelopment"] is not True:
        raise RuntimeError("Refusing to seed a non-development Shopify store")
    locations = shop_info["locations"]["nodes"]
    if not locations:
        raise RuntimeError("A development-store location is required")
    location_id = locations[0]["id"]
    account_id = stripe(key, "account").get("id")
    if not account_id:
        raise RuntimeError("Unable to verify the Stripe test account")
    ledger_path = Path(os.environ.get("TRIAX_SEED_LEDGER", str(Path(__file__).with_name(".triax_seed_ledger.json"))))
    ledger = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.exists() else {}
    def persist():
        temporary = ledger_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(ledger, indent=2), encoding="utf-8")
        os.replace(temporary, ledger_path)
    def begin(record):
        prior = ledger.get(record)
        if prior and prior.get("state") == "pending":
            raise RuntimeError("A previous seed write has an uncertain outcome; inspect the test provider before retrying")
        ledger[record] = {"state": "pending"}
        persist()
    def complete(record, identifier):
        ledger[record] = {"state": "done", "id": identifier}
        persist()
    fixture_dir = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "commerce"
    truth = json.loads((fixture_dir / "ground_truth.json").read_text())
    unverified_checkouts = []
    for index in range(20):
        seed_id = f"triax-seed-{index + 1:02d}"
        template = truth[index % 10]
        customer = template["email"] if index < 10 else f"extra{index + 1:02d}@example.test"
        # Shopify draft checkout rejects the reserved .test top-level domain.
        if template["payment_status"] == "failed":
            customer = f"{seed_id}@example.com"
        source = json.loads((fixture_dir / template["fixture"]).read_text())
        if template["payment_status"] == "failed":
            if not failed_checkout(shop, token, seed_id, customer, source, ledger, begin, complete, defer=args.defer_checkouts):
                unverified_checkouts.append(seed_id)
            search = []
        else:
            search = graphql(shop, token, SEARCH, {"q": f"tag:{seed_id}"})["orders"]["nodes"]
        if len(search) > 1:
            raise RuntimeError("Duplicate seed tags found; inspect the dev store")
        shop_record = f"shopify:{shop}:{seed_id}"
        if template["payment_status"] != "failed" and not search and ledger.get(shop_record, {}).get("state") == "done":
            search = [{"id": ledger[shop_record]["id"]}]
        if template["payment_status"] == "failed":
            shopify_order_id = None
        elif not search:
            line_items = [{"title": item["name"], "quantity": item["quantity"], "priceSet": {"shopMoney": {"amount": item["price"], "currencyCode": "USD"}}} for item in source["line_items"]]
            financial = {"paid": "PAID", "failed": "PENDING", "refunded": "REFUNDED"}[template["payment_status"]]
            transaction = {"kind": "SALE", "status": "SUCCESS",
                           "gateway": "Triax imported fixture", "test": True,
                           "amountSet": {"shopMoney": {"amount": template["price"], "currencyCode": "USD"}}}
            transactions = [transaction]
            if template["payment_status"] == "refunded":
                transactions.append({**transaction, "kind": "REFUND", "status": "SUCCESS"})
            order = {"email": customer, "customer": {"toUpsert": {"email": customer}}, "currency": "USD", "lineItems": line_items, "financialStatus": financial,
                     "transactions": transactions, "tags": ["triax_seed_id", seed_id], "test": True,
                     "fulfillmentStatus": "FULFILLED" if template["fulfilment_status"] == "fulfilled" else None}
            order = {k: v for k, v in order.items() if v is not None}
            if source["fulfillments"] and template["fulfilment_status"] == "fulfilled":
                order["fulfillment"] = {"locationId": location_id, "trackingCompany": "USPS", "trackingNumber": source["fulfillments"][0]["tracking_number"], "shipmentStatus": "IN_TRANSIT" if template["late"] else "DELIVERED", "notifyCustomer": False}
            begin(shop_record)
            result = graphql(shop, token, CREATE, {"order": order, "options": {"sendReceipt": False, "sendFulfillmentReceipt": False}})["orderCreate"]
            if result.get("userErrors") or not result.get("order"):
                raise RuntimeError("Shopify rejected a seed order; inspect the dev store")
            shopify_order_id = result["order"]["id"]
            complete(shop_record, shopify_order_id)
            time.sleep(13)
        else:
            shopify_order_id = search[0]["id"]
            complete(shop_record, shopify_order_id)
        if template["fulfilment_status"] == "partial":
            details = graphql(shop, token, PARTIAL_QUERY, {"id": shopify_order_id})["order"]
            if details["displayFulfillmentStatus"] != "PARTIALLY_FULFILLED":
                fulfillment_orders = details["fulfillmentOrders"]["nodes"]
                candidates = [(group["id"], item["id"]) for group in fulfillment_orders for item in group["lineItems"]["nodes"] if item["remainingQuantity"] > 0]
                if len(candidates) < 2:
                    raise RuntimeError("Partial-shipment seed needs routed fulfillment orders; inspect and rerun later")
                group_id, line_id = candidates[0]
                fulfillment_record = f"fulfillment:{shop}:{seed_id}"
                begin(fulfillment_record)
                outcome = graphql(shop, token, FULFILL, {"fulfillment": {"lineItemsByFulfillmentOrder": [{"fulfillmentOrderId": group_id,
                    "fulfillmentOrderLineItems": [{"id": line_id, "quantity": 1}]}], "trackingInfo": {"company": "USPS", "number": "TRACK00003"},
                    "notifyCustomer": False}})["fulfillmentCreate"]
                if outcome.get("userErrors") or not outcome.get("fulfillment"):
                    raise RuntimeError("Could not seed the partial shipment; inspect the dev store")
                complete(fulfillment_record, outcome["fulfillment"]["id"])
        search_query = urlencode({"query": f"metadata['triax_seed_id']:'{seed_id}'", "limit": 2})
        stripe_customers = stripe(key, "customers/search?" + search_query).get("data", [])
        if len(stripe_customers) > 1:
            raise RuntimeError("Duplicate Stripe seed customers found; inspect test mode")
        customer_record = f"stripe-customer:{account_id}:{seed_id}"
        if not stripe_customers and ledger.get(customer_record, {}).get("state") == "done":
            stripe_customers = [{"id": ledger[customer_record]["id"]}]
        if stripe_customers:
            stripe_customer = stripe_customers[0]
        else:
            begin(customer_record)
            stripe_customer = stripe(key, "customers", fields={"email": customer,
                "metadata[triax_seed_id]": seed_id}, idempotency=seed_id + "-customer")
        complete(customer_record, stripe_customer["id"])
        existing = stripe(key, "payment_intents/search?" + search_query).get("data", [])
        if len(existing) > 1:
            raise RuntimeError("Duplicate Stripe seed metadata found; inspect test mode")
        payment_record = f"stripe-payment:{account_id}:{seed_id}"
        if not existing and ledger.get(payment_record, {}).get("state") == "done":
            existing = [stripe(key, "payment_intents/" + ledger[payment_record]["id"])]
        if not existing:
            amount = int(Decimal(template["price"]) * 100)
            declined = template["payment_status"] == "failed"
            begin(payment_record)
            intent = stripe(key, "payment_intents", fields={"amount": amount, "currency": "usd", "confirm": "true",
                "payment_method": "pm_card_chargeDeclined" if declined else "pm_card_visa", "automatic_payment_methods[enabled]": "true",
                "automatic_payment_methods[allow_redirects]": "never",
                "metadata[triax_seed_id]": seed_id, "customer": stripe_customer["id"], "receipt_email": customer}, idempotency=seed_id + "-payment-dynamic-v3")
        else:
            intent = existing[0]
        if not intent.get("id"):
            raise RuntimeError("Stripe test payment result is unknown; inspect test mode")
        complete(payment_record, intent["id"])
        if template["payment_status"] == "refunded" and intent.get("id"):
            refunds = stripe(key, "refunds?" + urlencode({"payment_intent": intent["id"], "limit": 10})).get("data", [])
            refund_record = f"stripe-refund:{account_id}:{seed_id}"
            if not any(r.get("metadata", {}).get("triax_seed_id") == seed_id for r in refunds) and ledger.get(refund_record, {}).get("state") != "done":
                begin(refund_record)
                refund = stripe(key, "refunds", fields={"payment_intent": intent["id"], "metadata[triax_seed_id]": seed_id}, idempotency=seed_id + "-refund")
                complete(refund_record, refund["id"])
        print(f"Processed {seed_id}")
    if unverified_checkouts:
        raise RuntimeError("Seed incomplete; verify declined checkouts: " + ", ".join(unverified_checkouts))
    ensure_twenty_shopify_orders(shop, token, truth, fixture_dir, ledger, begin, complete)


if __name__ == "__main__":
    main()
