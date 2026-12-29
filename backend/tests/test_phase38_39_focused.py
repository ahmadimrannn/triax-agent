"""Focused offline checks for the commerce and CRM integration."""
import ast
import inspect
import json
from datetime import date
from pathlib import Path
from uuid import uuid4

import pytest

from connectors.commerce_clients import StripeReadClient
from connectors.commerce_rules import (draft_facts_supported, filter_customer_orders, is_late,
                                       order_auto_send_holds, render_order_facts)
from connectors.crm_rules import is_vip, redact_summary
from connectors.hubspot_clients import HubSpotNoteClient
from connectors.orders import Order, map_shopify, map_shopify_graphql, map_stripe
from connectors.tracking import FakeTrackingProvider
from graph.gate import GateConfig, gate_node, run_gate

FIXTURES = Path(__file__).parent / "fixtures" / "commerce"


def sample(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_order_mappers_unknown_and_partial():
    normal = map_shopify(sample("shopify_01.json"))
    assert (normal.order_id, normal.totals, normal.payment_status) == ("#T0001", "48.00", "paid")
    assert normal.shipments[0].tracking_number == "TRACK00001"
    partial = map_shopify(sample("shopify_03.json"))
    assert partial.fulfilment_status == "partial" and len(partial.shipments) == 1
    graphql = map_shopify_graphql(sample("shopify_graphql.json"))
    assert graphql.fulfilment_status == "partial" and graphql.shipments[0].items[0].name == "Wool Scarf"
    assert graphql.shipments[0].estimated_arrival == "2026-11-15T00:00:00Z" and graphql.dispute_status == "none"
    assert len(partial.items) == 2 and len(partial.shipments[0].items) == 1
    unknown = map_shopify({})
    assert unknown.placed_at == unknown.fulfilment_status == unknown.items == "unknown"
    assert unknown.source["items"] == "unknown"
    stripe = map_stripe(sample("stripe_charge.json"))
    assert stripe.totals == "48.50" and stripe.fulfilment_status == "unknown"
    assert stripe.refund_status == "none" and stripe.items == "unknown" and stripe.source["shipments"] == "unknown"


def test_matching_rejects_cross_customer_and_typed_address():
    orders = [sample("shopify_01.json"), sample("shopify_02.json")]
    assert [x["email"] for x in filter_customer_orders("scenario01@example.test", None, orders)] == ["scenario01@example.test"]
    assert filter_customer_orders("scenario01@example.test", "scenario02@example.test", orders) == []
    assert filter_customer_orders("", None, orders) == []


@pytest.mark.asyncio
async def test_send_claim_checks_recipient():
    from connectors.commerce_rules import validate_commerce_claim
    order = map_shopify(sample("shopify_01.json")).model_copy(update={"dispute_status": "none"})
    facts = render_order_facts(order, "order_status")
    assert facts
    class Cursor:
        async def execute(self, query, params):
            self.query = query
        async def fetchone(self):
            return {"identity_level": "verified", "identity_source": "gmail_dmarc_pass", "customer_id": uuid4(), "sender": "other@example.test", "source": "gmail", "order_snapshot": [order.model_dump(mode="json")]}
        async def fetchall(self):
            return [{"value": "scenario01@example.test"}]
    result = await validate_commerce_claim(Cursor(), uuid4(), uuid4(), facts,
        {"order": order.model_dump(mode="json"), "intent": "order_status", "connector_ids": [str(uuid4())]})
    assert result == "order_recipient_mismatch"


def test_connector_gate_requires_exact_known_facts():
    order = map_shopify(sample("shopify_01.json")).model_copy(update={"dispute_status": "none"})
    facts = render_order_facts(order, "order_status")
    assert facts and draft_facts_supported(facts, order)
    assert not draft_facts_supported(facts + " Your balance is 999.", order)
    fields = ("order_id", "placed_at", "items", "totals", "currency", "payment_status", "fulfilment_status", "refund_status")
    args = dict(intent="order_status", verified=True, matched=[order], healthy=True, required_fields=fields, draft=facts)
    assert order_auto_send_holds(**args) == []
    assert order_auto_send_holds(**{**args, "verified": False})
    assert order_auto_send_holds(**{**args, "healthy": False})
    assert order_auto_send_holds(**{**args, "matched": []})
    failed = order.model_copy(update={"payment_status": "failed"})
    assert order_auto_send_holds(**{**args, "matched": [failed]})
    issue = {"category": "other", "urgency": "low", "intent": "real_issue", "is_angry": False}
    draft = {"issue_id": "0", "category": "other", "status": "ok", "grounding_status": "grounded", "grounding_type": "connector_data", "draft_text": facts, "citations": [], "uncovered_aspects": []}
    commerce = {"order": order.model_dump(mode="json"), "intent": "order_status", "recipient_verified": True}
    assert run_gate([issue], {}, [draft], GateConfig(), ticket_text="Where is my order?", commerce=commerce)["route"] == "auto_send"
    vip = run_gate([issue], {}, [draft], GateConfig(), ticket_text="Where is my order?", commerce=commerce,
                   crm_customer={"vip": "yes", "vip_reasons": ["private plan information"]})
    assert vip["route"] == "human_review" and "vip_requires_review" in vip["reasons"]
    assert "private plan information" not in str(vip["reasons"])
    assert run_gate([issue], {}, [draft], GateConfig(), ticket_text="Where is my order?", commerce=commerce,
                    crm_customer={"vip": "no"})["route"] == "auto_send"
    state = {"issues": [issue], "retrieved_results": {}, "draft_results": [draft],
             "ticket_text": "Where is my order?", "commerce": commerce,
             "customer": {"vip": "yes"}, "crm_vip": {"connected": True, "status": "yes"}}
    assert "vip_requires_review" in gate_node(state)["gate_decision"]["reasons"]
    assert gate_node({**state, "crm_vip": {"connected": False}})["gate_decision"]["route"] == "auto_send"
    bad = {**draft, "draft_text": facts + " Extra number 999."}
    assert run_gate([issue], {}, [bad], GateConfig(), ticket_text="Where is my order?", commerce=commerce)["route"] == "human_review"


@pytest.mark.asyncio
@pytest.mark.parametrize("vip_status", ["unknown", "yes"])
async def test_vip_and_connector_hold_override_gate(monkeypatch, vip_status):
    from graph.nodes import confidence_gate_node as module
    monkeypatch.setattr(module, "gate_node", lambda _: {"gate_decision": {"route": "auto_send", "reasons": [], "ticket_score": 0.1, "threshold": 0.5, "draft_hash": "x"}})
    state = {"identity_level": "verified", "language": "en", "tenant_config": {"enabled_languages": ["en"]},
             "connector_holds": ["held_connector: Shopify disconnected, no order data"],
             "crm_vip": {"connected": True, "status": vip_status}}
    result = await module.confidence_gate_node(state)
    assert result["gate_decision"]["route"] == "human_review"
    assert "vip_requires_review" in result["gate_decision"]["reasons"]
    assert any("held_connector" in reason for reason in result["gate_decision"]["reasons"])
    assert is_vip({"plan": "pro"}, {"plans": ["pro"]})[0] == "yes"
    assert is_vip({}, {"plans": ["pro"]})[0] == "unknown"


def test_stripe_read_client_and_hubspot_write_client_http_methods():
    def methods(cls):
        tree = ast.parse(inspect.getsource(cls))
        return {node.attr.lower() for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    assert not (methods(StripeReadClient) & {"post", "put", "patch", "delete", "request"})
    assert not (methods(HubSpotNoteClient) & {"put", "patch", "delete", "request"})
    with pytest.raises(ValueError):
        StripeReadClient("sk_live_forbidden")


@pytest.mark.asyncio
async def test_hubspot_unknown_and_unique_note_claim(monkeypatch):
    from connectors import crm_worker
    claims = set()
    writes = []
    connector_id, ticket_id, tenant_id = uuid4(), uuid4(), uuid4()
    async def fetch(query, params):
        if "connector_configs" in query:
            return {"health_generation": 3}
        return {"crm_context": {}, "source": "gmail", "category": "other", "created_at": __import__("datetime").datetime(2026, 1, 1), "tenant_name": "Demo"}
    async def token(*args):
        return "test-token"
    async def claim(tenant, ticket, connector):
        key = (tenant, ticket, connector)
        if key in claims:
            return False
        claims.add(key)
        return True
    async def finish(*args, **kwargs):
        return None
    async def write(self, contact_id, note, timestamp):
        writes.append((contact_id, note))
        return {"id": "123"}
    monkeypatch.setattr(crm_worker.db_pool, "fetch_one", fetch)
    monkeypatch.setattr(crm_worker, "access_token", token)
    monkeypatch.setattr(crm_worker, "claim_writeback", claim)
    monkeypatch.setattr(crm_worker, "finish_writeback", finish)
    monkeypatch.setattr(HubSpotNoteClient, "create_note", write)
    monkeypatch.setenv("DASHBOARD_URL", "https://dashboard.example.test")
    await crm_worker.process_crm_note(tenant_id, {"ticket_id": str(ticket_id)})
    assert writes == []
    payload = {"ticket_id": str(ticket_id), "connector_id": str(connector_id), "connector_generation": 3, "contact_id": "123", "outcome": "auto-answered"}
    await crm_worker.process_crm_note(tenant_id, payload)
    await crm_worker.process_crm_note(tenant_id, payload)
    assert len(writes) == 1 and writes[0][1].startswith("Written by Triax AI assistant")
    assert f"https://dashboard.example.test/dashboard/tickets/{ticket_id}" in writes[0][1]
    with pytest.raises(RuntimeError):
        await crm_worker.process_crm_note(tenant_id, {**payload, "connector_generation": 2})
    assert len(writes) == 1
    assert "alice@example.test" not in redact_summary("Contact alice@example.test or 4242 4242 4242 4242")


@pytest.mark.parametrize("configured", ["https://example.test", "https://example.test/dashboard/"])
def test_provider_dashboard_root_accepts_existing_slack_url(monkeypatch, configured):
    from config.slack_config import get_dashboard_root
    monkeypatch.setenv("DASHBOARD_URL", configured)
    assert get_dashboard_root() + "/dashboard/connectors" == "https://example.test/dashboard/connectors"


@pytest.mark.asyncio
async def test_hubspot_property_metadata_has_bounded_larger_response(monkeypatch):
    from connectors.base import ConnectorResponseTooLarge
    from connectors import hubspot_clients

    class Response:
        status = 200
        content = None
        def __init__(self, size):
            self.payload = b'{"results":["' + b'a' * size + b'"]}'
            self.content = self
        def raise_for_status(self):
            pass
        async def iter_chunked(self, size):
            for offset in range(0, len(self.payload), size):
                yield self.payload[offset:offset + size]
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            pass

    class Session:
        size = 60000
        def __init__(self, **kwargs):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            pass
        def get(self, *args, **kwargs):
            return Response(self.size)

    monkeypatch.setattr(hubspot_clients.aiohttp, "ClientSession", Session)
    client = hubspot_clients.HubSpotReadClient("test-token")
    assert len((await client.contact_properties())["results"][0]) == 60000
    Session.size = 2 * 1024 * 1024
    with pytest.raises(ConnectorResponseTooLarge):
        await client.contact_properties()


@pytest.mark.asyncio
async def test_ten_ground_truth_scenarios():
    fake = FakeTrackingProvider({"TRACK00001": {"status": "in_transit", "estimated_arrival": "2026-11-15"}})
    for scenario in sample("ground_truth.json"):
        order = map_shopify(sample(scenario["fixture"]))
        assert (order.order_id, order.totals, order.payment_status, order.fulfilment_status) == (scenario["order"], scenario["price"], scenario["payment_status"], scenario["fulfilment_status"])
        if scenario["late"]:
            tracking = await fake.track(order.shipments[0].tracking_number)
            assert is_late(tracking["status"], date.fromisoformat(tracking["estimated_arrival"]), date(2026, 11, 18)) is True


def test_migration_and_unique_crm_claim_in_isolated_schema():
    """Apply the additive DDL in a disposable schema on the configured test DB."""
    import os
    import psycopg
    from psycopg import sql
    from scripts.safe_test_database import assert_current_test_database
    assert_current_test_database()
    schema = "phase38_39_" + uuid4().hex
    migration = (Path(__file__).parents[1] / "migrations" / "026_phase38_39_commerce_crm.sql").read_text(encoding="utf-8")
    with psycopg.connect(os.environ["POSTGRES_URI"], autocommit=True) as conn:
        try:
            conn.execute(sql.SQL("CREATE SCHEMA {} ").format(sql.Identifier(schema)))
            conn.execute(sql.SQL("SET search_path TO {}, public").format(sql.Identifier(schema)))
            conn.execute("""CREATE TABLE tenants (id UUID PRIMARY KEY);
                CREATE TABLE customers (tenant_id UUID NOT NULL, id UUID NOT NULL, UNIQUE (tenant_id, id));
                CREATE TABLE tickets (id UUID PRIMARY KEY, tenant_id UUID NOT NULL, status TEXT NOT NULL,
                    customer_id UUID, identity_level TEXT, identity_source TEXT, source TEXT, active_turn_id UUID);
                CREATE TABLE conversation_turns (id UUID PRIMARY KEY, ticket_id UUID, revision INTEGER);
                CREATE TABLE connector_configs (id UUID PRIMARY KEY, tenant_id UUID NOT NULL, UNIQUE (tenant_id, id));
                CREATE TABLE oauth_states (nonce TEXT PRIMARY KEY, provider TEXT NOT NULL CHECK (provider IN ('slack', 'gmail')));
            """)
            conn.execute(migration)
            conn.execute(migration)
            tenant, ticket, connector = uuid4(), uuid4(), uuid4()
            conn.execute("INSERT INTO tenants VALUES (%s)", (tenant,))
            conn.execute("INSERT INTO tickets (id,tenant_id,status) VALUES (%s,%s,'held_connector')", (ticket, tenant))
            conn.execute("INSERT INTO connector_configs (id,tenant_id) VALUES (%s,%s)", (connector, tenant))
            conn.execute("""SELECT t.customer_id, t.identity_level, t.identity_source, t.source, t.active_turn_id, v.revision AS active_revision
                FROM tickets t LEFT JOIN conversation_turns v ON v.id = t.active_turn_id AND v.ticket_id = t.id
                WHERE t.tenant_id = %s AND t.id = %s""", (tenant, ticket)).fetchone()
            first = conn.execute("INSERT INTO crm_writebacks (tenant_id,ticket_id,connector_id) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING ticket_id", (tenant, ticket, connector)).fetchone()
            second = conn.execute("INSERT INTO crm_writebacks (tenant_id,ticket_id,connector_id) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING ticket_id", (tenant, ticket, connector)).fetchone()
            assert first and second is None
            old_token = conn.execute("SELECT claim_token FROM crm_writebacks WHERE ticket_id = %s AND connector_id = %s", (ticket, connector)).fetchone()[0]
            conn.execute("UPDATE crm_writebacks SET status = 'retryable' WHERE ticket_id = %s AND connector_id = %s", (ticket, connector))
            new_token = conn.execute("""INSERT INTO crm_writebacks (tenant_id,ticket_id,connector_id) VALUES (%s,%s,%s)
                ON CONFLICT (ticket_id,connector_id) DO UPDATE SET status = 'claimed', claim_token = gen_random_uuid()
                WHERE crm_writebacks.status = 'retryable' RETURNING claim_token""", (tenant, ticket, connector)).fetchone()[0]
            assert new_token != old_token
            stale = conn.execute("UPDATE crm_writebacks SET status = 'sent' WHERE ticket_id = %s AND connector_id = %s AND claim_token = %s RETURNING ticket_id", (ticket, connector, old_token)).fetchone()
            assert stale is None
        finally:
            conn.execute("SET search_path TO public")
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))


@pytest.mark.asyncio
async def test_customer_context_isolates_timeout():
    import asyncio
    from datetime import datetime, timezone
    from connectors.customer_context import ContextSection, fetch_customer_context
    async def good():
        return ContextSection("ok", datetime.now(timezone.utc), {"value": "safe"})
    async def slow():
        await asyncio.sleep(0.1)
        return await good()
    result = await fetch_customer_context(good, slow, None, timeout_seconds=0.01)
    assert result.identity.status == "ok" and result.orders.status == "unhealthy" and result.crm.status == "not_connected"


@pytest.mark.asyncio
async def test_live_context_filters_identity_and_keeps_order_out_of_graph_state(monkeypatch):
    from graph.nodes import provider_context_node as node
    tenant, ticket, customer, connector = uuid4(), uuid4(), uuid4(), uuid4()
    email = "scenario01@example.test"
    writes = []
    calls = []
    async def fetch_all(query, params):
        if "connector_configs" in query:
            return [{"id": connector, "kind": "shopify", "config": {"shop": "example.myshopify.com"}, "health": "healthy", "health_generation": 0, "has_full_history": True}]
        if "customer_identifiers" in query:
            return [{"value": email}]
        return []
    async def fetch_one(query, params):
        return {"customer_id": customer, "identity_level": "verified", "identity_source": "gmail_dmarc_pass", "source": "gmail", "active_turn_id": None, "active_revision": None}
    async def execute(query, params):
        writes.append((query, params))
    async def token(*args):
        return "safe-test-token"
    async def audited(runner, state, connector_id, identity_email, request, sensitive, **kwargs):
        calls.append(identity_email)
        return await request()
    async def customers(self, identity_email):
        return {"customers": {"nodes": [{"id": "gid://shopify/Customer/12", "defaultEmailAddress": {"emailAddress": identity_email}}]}}
    async def orders(self, identifier):
        return {"currentAppInstallation": {"accessScopes": [{"handle": "read_all_orders"}]}, "customer": {"defaultEmailAddress": {"emailAddress": email}, "orders": {"pageInfo": {"hasNextPage": False}, "nodes": [{
            "name": "#T0001", "email": email, "createdAt": "2026-11-01", "displayFinancialStatus": "PAID",
            "displayFulfillmentStatus": "FULFILLED", "currencyCode": "USD", "disputes": [],
            "totalPriceSet": {"shopMoney": {"amount": "48.00"}}, "totalDiscountsSet": {"shopMoney": {"amount": "0.00"}},
            "lineItems": {"nodes": [{"name": "Canvas Backpack", "quantity": 1, "originalUnitPriceSet": {"shopMoney": {"amount": "48.00"}}}]},
            "transactions": [], "fulfillments": []}]}}}
    monkeypatch.setattr(node.db_pool, "fetch_all", fetch_all)
    monkeypatch.setattr(node.db_pool, "fetch_one", fetch_one)
    monkeypatch.setattr(node.db_pool, "execute", execute)
    monkeypatch.setattr(node, "access_token", token)
    monkeypatch.setattr(node, "audited_read", audited)
    monkeypatch.setattr(node.ShopifyReadClient, "find_customers", customers)
    monkeypatch.setattr(node.ShopifyReadClient, "orders_for_customer", orders)
    state = {"tenant_id": tenant, "ticket_id": ticket, "customer_id": customer, "identity_level": "verified",
             "source": "gmail", "identity_source": "gmail_dmarc_pass", "sender": email, "message_body": "Where is my order?", "issues": [], "tenant_config": {}}
    result = await node.provider_context_node(state)
    assert result["order_prompt_allowed"] and result["commerce"]["intent"] == "order_status"
    assert "order" not in result["commerce"] and "orders" not in result["connector_context"]
    assert any("SET order_snapshot" in query for query, _ in writes)
    before = len(calls)
    result = await node.provider_context_node({**state, "message_body": "Check my order for other@example.test"})
    assert len(calls) == before and "order_email_mismatch" in result["connector_holds"]


def test_shopify_callback_and_webhook_authentication():
    import base64
    import hashlib
    import hmac
    from urllib.parse import urlencode
    from connectors.commerce_clients import validate_shop_domain
    from connectors.shopify_auth import verify_callback, verify_webhook
    params = [("code", "example"), ("shop", "safe.myshopify.com"), ("state", "nonce")]
    signature = hmac.new(b"test-secret", urlencode(sorted(params)).encode(), hashlib.sha256).hexdigest()
    assert verify_callback(params + [("hmac", signature)], "test-secret")
    assert not verify_callback(params + [("hmac", signature), ("shop", "other.myshopify.com")], "test-secret")
    body = b'{"myshopify_domain":"safe.myshopify.com"}'
    digest = base64.b64encode(hmac.digest(b"test-secret", body, "sha256")).decode()
    assert verify_webhook(body, digest, "test-secret")
    assert not verify_webhook(body + b" ", digest, "test-secret")
    with pytest.raises(ValueError):
        validate_shop_domain("safe.myshopify.com.attacker.test")


@pytest.mark.asyncio
async def test_tracking_cache_returns_age_on_provider_failure(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from connectors import tracking_cache
    from connectors.orders import Shipment
    now = datetime.now(timezone.utc)
    async def cached(*args):
        return {"status": "in_transit", "estimated_arrival": "2026-11-15", "fetched_at": now - timedelta(hours=2), "expires_at": now - timedelta(hours=1)}
    async def unavailable(*args, **kwargs):
        raise RuntimeError("unavailable")
    monkeypatch.setattr(tracking_cache.db_pool, "fetch_one", cached)
    monkeypatch.setattr(tracking_cache, "_master_key", lambda: b"x" * 32)
    monkeypatch.setattr(tracking_cache, "audited_read", unavailable)
    result = await tracking_cache.shipment_tracking(None, {"tenant_id": uuid4()}, {"id": uuid4(), "health": "healthy", "health_generation": 0},
        "scenario01@example.test", "test-key", "#T0001", Shipment(tracking_number="TRACK00001"))
    assert result[0] == "in_transit" and result[2] >= 7200 and result[3] is True


@pytest.mark.asyncio
async def test_send_claim_requires_current_order_and_healthy_connectors():
    from connectors.commerce_rules import validate_commerce_claim
    order = map_shopify(sample("shopify_01.json")).model_copy(update={"dispute_status": "none"})
    text = render_order_facts(order, "order_status")
    connector, tenant, ticket = uuid4(), uuid4(), uuid4()
    class Cursor:
        def __init__(self, healthy=True, identity="verified", snapshot=None):
            self.healthy, self.identity = healthy, identity
            self.snapshot = snapshot if snapshot is not None else [order.model_dump(mode="json")]
        async def execute(self, query, params):
            self.query = query
        async def fetchone(self):
            return {"identity_level": self.identity, "identity_source": "gmail_dmarc_pass", "source": "gmail",
                    "customer_id": uuid4(), "sender": "scenario01@example.test", "order_snapshot": self.snapshot}
        async def fetchall(self):
            if "customer_identifiers" in self.query:
                return [{"value": "scenario01@example.test"}]
            return [{"id": connector, "health_generation": 3}] if self.healthy else []
    commerce = {"intent": "order_status", "connector_ids": [str(connector)], "connector_generations": {str(connector): 3}}
    assert await validate_commerce_claim(Cursor(), tenant, ticket, text, commerce) is None
    assert await validate_commerce_claim(Cursor(healthy=False), tenant, ticket, text, commerce) == "connector_unhealthy"
    assert await validate_commerce_claim(Cursor(), tenant, ticket, text, {**commerce, "connector_generations": {str(connector): 2}}) == "connector_unhealthy"
    assert await validate_commerce_claim(Cursor(identity="unverified"), tenant, ticket, text, commerce) == "connector_identity_unverified"
    assert await validate_commerce_claim(Cursor(snapshot=[]), tenant, ticket, text, commerce) == "connector_order_changed"
    assert await validate_commerce_claim(Cursor(), tenant, ticket, text + " Extra 999.", commerce) == "connector_facts_unverified"


@pytest.mark.asyncio
async def test_provider_data_not_exported_to_trace(monkeypatch):
    from graph import graph_executor
    async def connected(*args):
        return {"kind": "shopify"}
    async def absent(*args):
        return None
    monkeypatch.setattr(graph_executor.db_pool, "pool", object())
    monkeypatch.setattr(graph_executor.db_pool, "fetch_one", connected)
    assert await graph_executor._safe_trace_callbacks(uuid4()) == []
    monkeypatch.setattr(graph_executor.db_pool, "fetch_one", absent)
    assert await graph_executor._safe_trace_callbacks(uuid4()) == [graph_executor.langfuse_handler]
    assert await graph_executor._resume_trace_callbacks("any-thread") == []
