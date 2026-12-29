from connectors.commerce_rules import draft_facts_supported, order_auto_send_holds
from connectors.orders import Order, Shipment
from connectors.orders import canonical_status
from connectors.tool_facts import select_order
from connectors.tool_facts import order_fact, check_order_fact, redacted_order_snapshot, redacted_tool_fact
from connectors.customer_context import connector_failure_reason
from connectors.shadow_report import apply_autonomy, readiness
from connectors.commerce_rules import is_late, late_parcel_reply, no_orders_reply, render_order_facts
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


def test_redaction_preserves_customer_binding_while_masking_fields():
    customer_id = "12345678-1234-1234-1234-123456789012"
    order = Order(order_id="#1234", items=[{"name": "Card 4111 1111 1111 1111"}])
    fact = redacted_tool_fact(order_fact(order, customer_id))
    assert fact["customer_id"] == customer_id
    assert "4111 1111 1111 1111" not in fact["fields"]["items"][0]["name"]


def test_order_snapshot_redacts_merchant_controlled_values_before_drafting():
    order = Order(order_id="#1234", payment_ids=["ch_private"], items=[{"name": "Card 4111 1111 1111 1111 sk_live_abcdefghijklmnop"}])
    snapshot = redacted_order_snapshot(order)
    assert "payment_ids" not in snapshot
    assert "4111 1111 1111 1111" not in snapshot["items"][0]["name"]
    assert "sk_live_abcdefghijklmnop" not in snapshot["items"][0]["name"]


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
    assert canonical_status("info_received") == "pending"
    assert canonical_status("failed_attempt") == "failed"
    order = Order(order_id="#1234", payment_status="paid", totals="10.00", currency="USD")
    fact = order_fact(order, "customer-a")
    reasons = check_order_fact("Order #1234 is paid. Total: EUR 10.00.", fact, "customer-a", [fact.source_id])
    assert "unverified_fact:price" in reasons


def test_failed_delivery_is_held_for_review():
    order = Order(order_id="#1234", payment_status="paid", refund_status="none", dispute_status="none",
                  shipments=[Shipment(status="failed")])
    assert "shipment_exception_requires_review" in order_auto_send_holds(
        intent="shipping_status", verified=True, matched=[order], healthy=True, required_fields=(), draft="")


def test_gate_rejects_paid_claim_on_pending_order():
    from graph.gate import GateConfig, _check_issue
    order = Order(order_id="#1234", payment_status="pending")
    fact = order_fact(order, "customer-a").model_dump(mode="json")
    issue = {"category": "order_status", "urgency": "low"}
    draft = {"status": "ok", "category": "order_status", "grounding_status": "grounded", "uncovered_aspects": [],
             "draft_text": "Order #1234 is paid.", "citations": [], "grounding_type": "connector_data",
             "tool_citations": [fact["source_id"]]}
    commerce = {"order": order.model_dump(), "tool_facts": [fact], "customer_id": "customer-a",
                "recipient_verified": True, "intent": "order_status"}
    reasons, _ = _check_issue("0", issue, [], draft, GateConfig(), commerce)
    assert "unverified_fact:status:paid" in reasons


def test_verified_order_draft_does_not_require_knowledge_base_chunks():
    from graph.gate import GateConfig, _check_issue
    order = Order(order_id="#1234", placed_at="2026-01-01", payment_status="paid", totals="10.00",
                  currency="USD", fulfilment_status="unfulfilled", refund_status="none", dispute_status="none",
                  items=[{"name": "Item", "quantity": 1, "unit_price": "10.00"}])
    fact = order_fact(order, "customer-a").model_dump(mode="json")
    issue = {"category": "order_status", "urgency": "low"}
    draft = {"status": "ok", "category": "order_status", "grounding_status": "grounded", "uncovered_aspects": [],
             "draft_text": render_order_facts(order, "order_status"), "citations": [], "grounding_type": "connector_data",
             "tool_citations": [fact["source_id"]]}
    commerce = {"order": order.model_dump(), "tool_facts": [fact], "customer_id": "customer-a",
                "recipient_verified": True, "intent": "order_status"}
    reasons, _ = _check_issue("0", issue, [], draft, GateConfig(), commerce)
    assert "issue 0: no retrieved chunks" not in reasons
    assert "issue 0: no citations" not in reasons
    assert "issue 0: connector_facts_unverified" not in reasons
    commerce["recipient_verified"] = False
    reasons, _ = _check_issue("0", issue, [], draft, GateConfig(), commerce)
    assert "issue 0: connector_facts_unverified" in reasons


def test_clarification_draft_lists_dates_and_products(monkeypatch):
    import graph.nodes.draft_agent_node as node
    import connectors.order_snapshot as snapshot
    orders = [Order(order_id="#1234", placed_at="2026-01-01", fulfilment_status="unfulfilled",
                    items=[{"name": "First item"}]),
              Order(order_id="#5678", placed_at="2026-01-02", fulfilment_status="unfulfilled",
                    items=[{"name": "Second item"}])]

    async def load(_state):
        return orders

    async def store(**kwargs):
        return kwargs

    monkeypatch.setattr(snapshot, "load_order_snapshot", load)
    monkeypatch.setattr(node, "_store_draft_result", store)
    state = {"identity_level": "verified", "issues": [{"category": "order_status", "urgency": "low"}],
             "connector_holds": ["needs_clarification"], "order_prompt_allowed": True, "customer_id": "customer-a",
             "tool_facts": [order_fact(order, "customer-a").model_dump(mode="json") for order in orders]}
    result = asyncio.run(node.draft_agent_node(state))["draft_results"][0]
    assert "Which order" in result["draft_text"]
    assert "2026-01-01: First item" in result["draft_text"]
    assert "2026-01-02: Second item" in result["draft_text"]
    assert "#1234" not in result["draft_text"]
    assert result["tool_citations"] == ["order:1234", "order:5678"]


def test_pending_order_produces_an_honest_status_reply():
    order = Order(order_id="#1234", placed_at="2026-01-01", payment_status="pending", totals="10.00",
                  currency="USD", fulfilment_status="unfulfilled", refund_status="none", dispute_status="none",
                  items=[{"name": "Item", "quantity": 1, "unit_price": "10.00"}])
    reply = render_order_facts(order, "order_status")
    assert reply and "Payment: pending" in reply and "Payment: paid" not in reply
    assert draft_facts_supported(reply, order)


def test_shipping_reply_does_not_invent_a_carrier_date():
    order = Order(order_id="#1234", placed_at="2026-01-01", payment_status="paid", totals="10.00",
                  currency="USD", fulfilment_status="unfulfilled", refund_status="none", dispute_status="none",
                  items=[{"name": "Item", "quantity": 1, "unit_price": "10.00"}],
                  shipments=[Shipment(status="in_transit", estimated_arrival="2026-01-05", estimate_source="shopify")])
    reply = render_order_facts(order, "shipping_status")
    assert reply and "No carrier delivery date has been given yet" in reply
    assert "2026-01-05" not in reply
    order.shipments[0].estimate_source = "carrier"
    reply = render_order_facts(order, "shipping_status")
    assert reply and "The carrier's estimate is 2026-01-05" in reply


def test_refund_status_can_be_shown_but_stays_held():
    order = Order(order_id="#1234", placed_at="2026-01-01", payment_status="paid", totals="10.00",
                  currency="USD", fulfilment_status="unfulfilled", refund_status="refunded", dispute_status="none",
                  items=[{"name": "Item", "quantity": 1, "unit_price": "10.00"}])
    reply = render_order_facts(order, "order_status")
    assert reply and "Refund: refunded" in reply
    assert "connector_payment_requires_review" in order_auto_send_holds(
        intent="order_status", verified=True, matched=[order], healthy=True, required_fields=(), draft=reply)


def test_late_reply_uses_carrier_status_without_offering_action():
    order = Order(shipments=[Shipment(status="in_transit", estimated_arrival="2026-01-05",
                                      estimate_source="carrier", late=True)])
    reply = late_parcel_reply(order)
    assert "in transit" in reply and "The carrier's estimate is 2026-01-05" in reply
    assert "refund" not in reply.lower() and "resend" not in reply.lower()


def test_fact_scoring_distinguishes_wrong_and_uncited_values():
    from scripts.eval_order_status import score_reply_facts
    orders = [Order(order_id="#1", placed_at="2026-01-01", items=[{"name": "First"}], payment_status="pending"),
              Order(order_id="#2", placed_at="2026-01-02", items=[{"name": "Second"}], payment_status="paid")]
    facts = [order_fact(order, "customer-a").model_dump(mode="json") for order in orders]
    reply = "Which order? 2026-01-01: First; 2026-01-02: Second."
    assert score_reply_facts(reply, facts, "customer-a", ["order:1", "order:2"]) == {"wrong": False, "unverified": False}
    assert score_reply_facts(reply, facts, "customer-a", []) == {"wrong": False, "unverified": True}
    assert score_reply_facts("Order #1 is paid.", facts, "customer-a", ["order:1"]) == {"wrong": True, "unverified": False}


def test_polite_order_status_request_is_not_treated_as_an_action():
    from connectors.commerce_rules import classify_order_status_request
    assert classify_order_status_request("Please tell me the status of my order.") == "order_status"
    assert classify_order_status_request("Where is my order #1234?") == "order_status"
    assert classify_order_status_request("Where is my order #1234 and cancel it?") is None
    assert classify_order_status_request("Please tell me the status of my order and cancel it.") is None


def test_unlinked_stripe_payment_never_becomes_a_shopify_order():
    from graph.nodes.provider_context_node import _merge_order_payments
    order = Order(order_id="#1002", payment_status="paid")
    charge = {"id": "ch_unlinked", "status": "succeeded", "amount": 1850, "currency": "usd"}
    orders, unmatched = _merge_order_payments([order], [set()], [charge], has_shopify=True)
    assert [item.order_id for item in orders] == ["#1002"]
    assert unmatched is True
    orders, unmatched = _merge_order_payments([], [], [charge], has_shopify=False)
    assert len(orders) == 1 and orders[0].order_id == "ch_unlinked"
    assert unmatched is False
    orders, unmatched = _merge_order_payments([Order(order_id="#1"), Order(order_id="#2")],
                                               [{"ch_unlinked"}, {"ch_unlinked"}], [charge], has_shopify=True)
    assert unmatched is True


def test_shadow_comparison_handles_empty_and_multiple_orders(monkeypatch):
    import connectors.shadow_report as shadow

    writes = []

    async def execute(*args):
        writes.append(args)

    monkeypatch.setattr(shadow.db_pool, "execute", execute)
    orders = [Order(order_id="#1", placed_at="2026-01-01", items=[{"name": "First"}], payment_status="pending"),
              Order(order_id="#2", placed_at="2026-01-02", items=[{"name": "Second"}], payment_status="paid")]
    facts = [order_fact(order, "customer-a").model_dump(mode="json") for order in orders]
    state = {"tenant_id": "tenant-a", "ticket_id": "ticket-a", "customer_id": "customer-a",
             "shadow_original_drafts": [{"issue_id": "0", "draft_text": "I could not find an order.", "tool_citations": []}],
             "tool_facts": []}
    asyncio.run(shadow.record_shadow_comparison(state, "I could not find an order."))
    assert writes[-1][1][0] == "correct"
    reply = "Which order? 2026-01-01: First; 2026-01-02: Second."
    state["tool_facts"] = facts
    state["shadow_original_drafts"][0].update(draft_text=reply, tool_citations=["order:1", "order:2"])
    asyncio.run(shadow.record_shadow_comparison(state, reply))
    assert writes[-1][1][0] == "correct"
    state["shadow_original_drafts"][0].update(draft_text="Order #1 is paid.", tool_citations=["order:1"])
    asyncio.run(shadow.record_shadow_comparison(state, "Order #1 is pending."))
    assert writes[-1][1][0] == "wrong"
    count = len(writes)
    state["shadow_original_drafts"][0].update(draft_text="Order #1 is pending.", tool_citations=[])
    asyncio.run(shadow.record_shadow_comparison(state, "Order #1 is pending."))
    state["shadow_original_drafts"][0].update(draft_text="I can help.", tool_citations=[])
    asyncio.run(shadow.record_shadow_comparison(state, "Order #1 is pending."))
    assert len(writes) == count


def test_timeout_produces_a_holding_draft(monkeypatch):
    import graph.nodes.draft_agent_node as node

    async def store(**kwargs):
        return kwargs

    monkeypatch.setattr(node, "_store_draft_result", store)
    state = {"identity_level": "verified", "issues": [{"category": "order_status", "urgency": "low"}],
             "connector_holds": ["connector_timeout:shopify"]}
    result = asyncio.run(node.draft_agent_node(state))["draft_results"][0]
    assert result["grounding_status"] == "insufficient_evidence"
    assert result["reviewer_note"]["reason_code"] == "connector_unavailable"
    assert "team member" in result["draft_text"]


def test_unmatched_payment_produces_a_holding_draft(monkeypatch):
    import graph.nodes.draft_agent_node as node

    async def store(**kwargs):
        return kwargs

    monkeypatch.setattr(node, "_store_draft_result", store)
    state = {"identity_level": "verified", "issues": [{"category": "order_status", "urgency": "low"}],
             "connector_holds": ["unmatched_payment_requires_review"]}
    result = asyncio.run(node.draft_agent_node(state))["draft_results"][0]
    assert result["grounding_status"] == "insufficient_evidence"
    assert result["reviewer_note"]["reason_code"] == "unmatched_payment_requires_review"
    assert "team member" in result["draft_text"]


def test_single_order_selection_requires_complete_history():
    closed = Order(order_id="#1234", fulfilment_status="fulfilled", payment_status="paid")
    assert select_order([closed], "Where is my order?", history_complete=False) is None
    assert select_order([closed], "Where is my order?", history_complete=True) == closed
    assert select_order([closed], "Where is order #9999?", history_complete=True) is None
    open_order = Order(order_id="#1234", fulfilment_status="unfulfilled", payment_status="paid")
    assert select_order([open_order], "Where is my order?", history_complete=False) is None
    assert select_order([open_order], "Where is order #1234?", history_complete=False) == open_order


def test_shopify_history_needs_complete_page_and_customer_match():
    from graph.nodes.provider_context_node import _complete_shopify_history
    row = {"email": "buyer@example.test"}
    scope = {"read_all_orders"}
    assert _complete_shopify_history(True, {"pageInfo": {"hasNextPage": False}}, [row], [row], scope)
    assert not _complete_shopify_history(True, {"pageInfo": {"hasNextPage": True}}, [row], [row], scope)
    assert not _complete_shopify_history(True, {}, [row], [row], scope)
    assert not _complete_shopify_history(False, {"pageInfo": {"hasNextPage": False}}, [row], [row], scope)
    assert not _complete_shopify_history(True, {"pageInfo": {"hasNextPage": False}}, [row], [], scope)
    assert not _complete_shopify_history(True, {"pageInfo": {"hasNextPage": False}}, [row], [row], set())


def test_stripe_charge_history_must_be_complete_and_customer_scoped():
    import pytest
    from graph.nodes.provider_context_node import _complete_stripe_charges
    own = {"id": "ch_1", "receipt_email": "buyer@example.test"}
    other = {"id": "ch_2", "receipt_email": "other@example.test"}
    assert _complete_stripe_charges({"has_more": False, "data": [own]}, "buyer@example.test") == [own]
    for result in ({"has_more": True, "data": [own]}, {"data": [own]}):
        with pytest.raises(RuntimeError, match="incomplete"):
            _complete_stripe_charges(result, "buyer@example.test")
    for charge in (other, {"id": "ch_3"}):
        with pytest.raises(RuntimeError, match="ambiguous"):
            _complete_stripe_charges({"has_more": False, "data": [charge]}, "buyer@example.test")


def test_unmatched_payment_hold_shows_cited_shopify_fulfilment(monkeypatch):
    import graph.nodes.draft_agent_node as node
    import connectors.order_snapshot as snapshot
    order = Order(order_id="#1234", placed_at="2026-01-01", payment_status="paid", fulfilment_status="fulfilled",
                  refund_status="none", dispute_status="none", source={"order_id": "shopify"},
                  items=[{"name": "Mug", "quantity": 1, "unit_price": "10.00"}])

    async def store(**kwargs):
        return kwargs

    async def load(_state):
        return [order]

    monkeypatch.setattr(node, "_store_draft_result", store)
    monkeypatch.setattr(snapshot, "load_order_snapshot", load)
    state = {"identity_level": "verified", "customer_id": "customer-a", "order_prompt_allowed": True,
             "ticket_text": "Where is my order?", "tool_facts": [order_fact(order, "customer-a").model_dump(mode="json")],
             "issues": [{"category": "order_status", "urgency": "low"}],
             "connector_holds": ["unmatched_payment_requires_review"]}
    result = asyncio.run(node.draft_agent_node(state))["draft_results"][0]
    assert "Order #1234" in result["draft_text"] and "Mug" in result["draft_text"]
    assert "paid" not in result["draft_text"] and "payment" not in result["draft_text"].lower()
    assert result["tool_citations"] == ["order:1234"]
    assert result["reviewer_note"]["reason_code"] == "unmatched_payment_requires_review"


def test_incomplete_history_clarifies_with_verified_order_details(monkeypatch):
    import graph.nodes.draft_agent_node as node
    import connectors.order_snapshot as snapshot
    order = Order(order_id="#1234", placed_at="2026-01-01", payment_status="paid", fulfilment_status="fulfilled",
                  source={"order_id": "shopify"}, items=[{"name": "Mug", "quantity": 1, "unit_price": "10.00"}])

    async def store(**kwargs):
        return kwargs

    async def load(_state):
        return [order]

    monkeypatch.setattr(node, "_store_draft_result", store)
    monkeypatch.setattr(snapshot, "load_order_snapshot", load)
    fact = order_fact(order, "customer-a").model_dump(mode="json")
    state = {"identity_level": "verified", "customer_id": "customer-a", "order_prompt_allowed": True,
             "ticket_text": "Where is my order?", "tool_facts": [fact],
             "issues": [{"category": "order_status", "urgency": "low"}], "connector_holds": ["needs_clarification"]}
    result = asyncio.run(node.draft_agent_node(state))["draft_results"][0]
    assert "Order #1234" in result["draft_text"] and "Mug" in result["draft_text"]
    assert "Is this the order you mean?" in result["draft_text"]
    assert "paid" not in result["draft_text"] and result["tool_citations"] == ["order:1234"]
    fact["fields"]["items"][0]["name"] = "Different item"
    result = asyncio.run(node.draft_agent_node(state))["draft_results"][0]
    assert "Order #1234" not in result["draft_text"]
    assert "Mug" not in result["draft_text"]


def test_fake_provider_timeout_returns_hold(monkeypatch):
    import graph.nodes.provider_context_node as provider

    config = {"id": "connector-a", "kind": "shopify", "config": {"shop": "fixture"},
              "health": "healthy", "health_generation": 1, "has_full_history": True}
    ticket = {"customer_id": "customer-a", "identity_level": "verified", "identity_source": "gmail_dmarc_pass",
              "source": "gmail", "active_turn_id": None, "active_revision": None}

    async def fetch_all(query, _params):
        return [config] if "connector_configs" in query else [{"value": "buyer@example.test"}]

    async def fetch_one(_query, _params):
        return ticket

    async def execute(*_args, **_kwargs):
        return None

    async def token(*_args):
        return "fixture"

    async def slow_read(*_args, **_kwargs):
        await asyncio.sleep(1)
        return {}

    monkeypatch.setattr(provider.db_pool, "fetch_all", fetch_all)
    monkeypatch.setattr(provider.db_pool, "fetch_one", fetch_one)
    monkeypatch.setattr(provider.db_pool, "execute", execute)
    monkeypatch.setattr(provider, "access_token", token)
    monkeypatch.setattr(provider, "audited_read", slow_read)
    monkeypatch.setattr(provider, "ShopifyReadClient", lambda *_args: object())
    state = {"tenant_id": "tenant-a", "ticket_id": "ticket-a", "customer_id": "customer-a",
             "identity_level": "verified", "identity_source": "gmail_dmarc_pass", "source": "gmail",
             "sender": "buyer@example.test", "ticket_text": "Where is my order?",
             "issues": [{"category": "order_status", "intent": "real_issue"}],
             "tenant_config": {"connector_timeout_seconds": 0.001}}
    result = asyncio.run(provider.provider_context_node(state))
    assert "connector_timeout:shopify" in result["connector_holds"]
