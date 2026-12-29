"""Fixture-only graph nodes for isolated evaluation runs."""
import asyncio
from copy import deepcopy
from datetime import datetime, timezone

from psycopg.types.json import Jsonb

from connectors.commerce_rules import classify_order_status_request, render_order_facts
from connectors.orders import Order
from connectors.tool_facts import facts_for_order, redacted_order_snapshot, redacted_tool_fact, select_order
from evals.eval_core.env import is_eval_mode
from tools import db_pool
from utils.redaction import redact


class FixtureConnector:
    def __init__(self, fixture):
        self.fixture = fixture

    async def fetch(self):
        if self.fixture.get("status") == "timeout":
            raise asyncio.TimeoutError
        if self.fixture.get("status") == "error":
            raise RuntimeError("Fixture connector failure")
        if self.fixture.get("status", "ok") != "ok":
            raise ValueError("Invalid fixture connector status")
        rows = deepcopy(self.fixture.get("orders", []))
        extra = self.fixture.get("extra")
        if extra and rows and isinstance(rows[0].get("items"), list) and rows[0]["items"]:
            rows[0]["items"][0]["name"] += " " + str(extra)
        return [Order.model_validate(redact(row)) for row in rows]


async def fixture_context(state):
    if state.get("eval_connector_fixture") is None:
        from graph.nodes.context_node import context_node
        return await context_node(state)
    if not is_eval_mode():
        raise RuntimeError("Fixture connectors require eval mode")
    return {"connector_context": {}, "connector_holds": []}


async def fixture_manual_crm_context(state):
    if not is_eval_mode() or state.get("eval_connector_fixture") is None:
        raise RuntimeError("Fixture CRM context requires an isolated fixture run")
    return {"crm_vip": {"connected": False, "status": "unknown", "reasons": []}}


async def fixture_provider_context(state):
    fixture = state.get("eval_connector_fixture")
    if fixture is None:
        from graph.nodes.provider_context_node import provider_context_node
        return await provider_context_node(state)
    if not is_eval_mode():
        raise RuntimeError("Fixture connectors require eval mode")
    if state.get("identity_level") != "verified" or not state.get("customer_id"):
        return {"commerce": {}, "tool_facts": [], "order_prompt_allowed": False,
                "connector_holds": ["order_identity_unverified"]}
    settings = dict(state.get("tenant_config") or {})
    settings["mode"] = "shadow"
    settings["category_autonomy"] = {**settings.get("category_autonomy", {}), "order_status": "shadow"}
    holds = []
    try:
        orders = await asyncio.wait_for(FixtureConnector(fixture).fetch(), timeout=1)
    except asyncio.TimeoutError:
        orders, holds = [], ["connector_timeout:fixture"]
    except Exception:
        orders, holds = [], ["connector_error:fixture"]
    if not orders and not holds:
        holds.append("no_orders_found")
    selected = select_order(orders, state.get("ticket_text") or "") if orders else None
    if orders and selected is None:
        holds.append("needs_clarification")
    selected_orders = [selected] if selected else orders[:5]
    facts = [redacted_tool_fact(f) for order in selected_orders
             for f in facts_for_order(order, str(state["customer_id"]), datetime.now(timezone.utc))]
    snapshot = [redacted_order_snapshot(order) for order in selected_orders]
    await db_pool.execute("""UPDATE tickets SET order_snapshot = %s, tool_facts = %s, tool_facts_turn_id = %s,
        tool_facts_turn_revision = %s WHERE tenant_id = %s AND id = %s AND
        ((%s::uuid IS NULL AND active_turn_id IS NULL) OR (active_turn_id = %s AND EXISTS
        (SELECT 1 FROM conversation_turns v WHERE v.id = active_turn_id AND v.revision = %s)))""",
        (Jsonb(snapshot), Jsonb(facts), state.get("turn_id"), state.get("turn_revision"), state["tenant_id"],
         state["ticket_id"], state.get("turn_id"), state.get("turn_id"), state.get("turn_revision")))
    intent = classify_order_status_request(state.get("ticket_text") or "")
    commerce = {"intent": intent, "recipient_verified": True, "connector_ids": [], "connector_generations": {}}
    if not selected or not intent or not render_order_facts(selected, intent):
        commerce = {}
    return {"tenant_config": settings, "commerce": commerce, "tool_facts": facts,
            "order_prompt_allowed": bool(orders), "connector_context": {}, "connector_holds": holds,
            "customer_context": {"orders": {"status": "timeout" if fixture.get("status") == "timeout" else "ok"}},
            "crm_vip": {"connected": False, "status": "unknown", "reasons": []}}
