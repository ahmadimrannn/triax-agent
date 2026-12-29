from connectors.commerce_rules import draft_facts_supported, order_auto_send_holds
from connectors.orders import Order, Shipment
from connectors.orders import canonical_status
from connectors.tool_facts import select_order
from connectors.tool_facts import order_fact, check_order_fact
from connectors.customer_context import connector_failure_reason
from connectors.shadow_report import apply_autonomy, readiness
from connectors.commerce_rules import is_late, late_parcel_reply, no_orders_reply
from utils.redaction import redact
from datetime import date
import asyncio


def test_pending_order_does_not_support_paid_claim():
    order = Order(order_id="#1234", payment_status="pending")
    assert not draft_facts_supported("Order #1234 is paid.", order)
    assert draft_facts_supported("Order #1234 is pending.", order)
    fact = order_fact(order, "customer-a")
    assert "unverified_fact:status:paid" in check_order_fact("Order #1234 is paid.", fact, "customer-a", [fact.source_id])


def test_another_order_number_is_not_supported():
    order = Order(order_id="#1234", payment_status="paid")
    assert not draft_facts_supported("Order #9876 is paid.", order)
    fact = order_fact(order, "customer-a")
    assert "unverified_fact:order_id" in check_order_fact("Order #9876 is paid.", fact, "customer-a", [fact.source_id])
    assert check_order_fact("Order #1234 is paid.", fact, "customer-b", [fact.source_id]) == ["unverified_fact:source"]


def test_late_shipment_always_adds_a_hold():
    order = Order(order_id="#1234", payment_status="paid", refund_status="none",
                  dispute_status="none", shipments=[Shipment(status="in_transit", late=True)])
    reasons = order_auto_send_holds(intent="order_status", verified=True, matched=[order],
                                    healthy=True, required_fields=(), draft="Order #1234 is paid.")
    assert "parcel_late" in reasons


def test_negated_status_is_not_treated_as_a_positive_fact():
    order = Order(order_id="#1234", payment_status="paid")
    assert not draft_facts_supported("Order #1234 is not paid.", order)


def test_two_open_orders_are_not_guessed():
    orders = [Order(order_id="#1234", fulfilment_status="unfulfilled"), Order(order_id="#4321", fulfilment_status="unfulfilled")]
    assert select_order(orders, "Where is my order?") is None
    assert select_order(orders, "Where is order #1234?") == orders[0]
    assert select_order(orders, "Where is order #9999?") is None


def test_timeout_becomes_a_hold_reason():
    assert connector_failure_reason("shopify", asyncio.TimeoutError()) == "connector_timeout:shopify"


def test_redaction_masks_payment_address_and_token():
    result = redact("4111 1111 1111 1111, 123 Main Street, Boston, US, sk_live_abcdefghijklmnop")
    assert "4111 1111 1111 1111" not in result and "1111" in result
    assert "123 Main Street" not in result and "Boston" in result and "US" in result
    assert "sk_live_abcdefghijklmnop" not in result


def test_late_rule_and_reply_do_not_offer_actions():
    assert is_late("in_transit", date(2026, 1, 1), date(2026, 1, 5), 3)
    assert not is_late("in_transit", date(2026, 1, 1), date(2026, 1, 4), 3)
    assert "refund" not in late_parcel_reply().lower() and "resend" not in late_parcel_reply().lower()


def test_category_autonomy_routes_only_auto_to_send():
    decision = {"route": "auto_send", "reasons": []}
    assert apply_autonomy(decision, "shadow")["route"] == "human_review"
    assert apply_autonomy(decision, "suggest")["route"] == "human_review"
    assert apply_autonomy(decision, "auto")["route"] == "auto_send"


def test_promotion_requires_sufficient_reviewed_examples():
    assert readiness(30, 0, 30, 27, 30)["ready_for_auto"]
    assert not readiness(29, 0, 29, 29, 29)["ready_for_auto"]
    assert not readiness(30, 1, 30, 30, 30)["ready_for_auto"]
    assert not readiness(30, 0, 30, 26, 30)["ready_for_auto"]
    assert not readiness(30, 0, 30, 30, 29)["ready_for_auto"]


def test_empty_order_reply_asks_for_number_without_banned_claims():
    reply = no_orders_reply().lower()
    assert "order number" in reply and "another email" in reply
    assert "found nothing" not in reply and "no orders found" not in reply


def test_status_mapping_and_currency_pair_are_checked():
    assert canonical_status("OUT_FOR_DELIVERY") == "out_for_delivery"
    assert canonical_status("succeeded") == "paid"
    order = Order(order_id="#1234", payment_status="paid", totals="10.00", currency="USD")
    fact = order_fact(order, "customer-a")
    reasons = check_order_fact("Order #1234 is paid. Total: EUR 10.00.", fact, "customer-a", [fact.source_id])
    assert "unverified_fact:price" in reasons
