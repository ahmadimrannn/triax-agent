from connectors.commerce_rules import draft_facts_supported, order_auto_send_holds
from connectors.orders import Order, Shipment


def test_pending_order_does_not_support_paid_claim():
    order = Order(order_id="#1234", payment_status="pending")
    assert not draft_facts_supported("Order #1234 is paid.", order)
    assert draft_facts_supported("Order #1234 is pending.", order)


def test_another_order_number_is_not_supported():
    order = Order(order_id="#1234", payment_status="paid")
    assert not draft_facts_supported("Order #9876 is paid.", order)


def test_late_shipment_always_adds_a_hold():
    order = Order(order_id="#1234", payment_status="paid", refund_status="none",
                  dispute_status="none", shipments=[Shipment(status="in_transit", late=True)])
    reasons = order_auto_send_holds(intent="order_status", verified=True, matched=[order],
                                    healthy=True, required_fields=(), draft="Order #1234 is paid.")
    assert "parcel_late" in reasons


def test_negated_status_is_not_treated_as_a_positive_fact():
    order = Order(order_id="#1234", payment_status="paid")
    assert not draft_facts_supported("Order #1234 is not paid.", order)
