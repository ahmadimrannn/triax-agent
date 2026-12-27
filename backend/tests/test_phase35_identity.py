"""Focused checks for customer identity helpers."""

import pytest
import os
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
import ast
import httpx
import hashlib
import hmac
import json
import asyncio

from identity.resolver import ChannelFacts, normalize_identifier, resolve_identity
from identity.customers import create_customer, merge_customers
from identity.channel_facts import gmail_facts
from api.customer_routes import CustomerWebhookConfig, configure_customer_webhook, get_customer
from api.slack_routes import slack_status
from graph.nodes.identity_node import identity_node
from graph.nodes.inbound_admission import route_after_admission
from tools import db_pool
from api.main import app
from graph.nodes.draft_agent_node import draft_agent_node
from graph.nodes.confidence_gate_node import confidence_gate_node
from worker import _process_slack_message_job, process_one_job
from integrations.gmail.adapter import GmailAdapter
from scripts.safe_test_database import assert_current_test_database


def test_email_normalization_preserves_aliases():
    """Keep dots and plus tags while removing display names."""
    assert normalize_identifier("email", " Buyer <First.Last+tag@Example.COM> ") == ("first.last+tag@example.com", "")


@pytest.mark.parametrize("kind,value,system", [
    ("email", "not-an-email", ""),
    ("external_id", "id-1", ""),
    ("email", "a@example.com", "shop"),
    ("unknown", "value", ""),
])
def test_invalid_identifier_rejected(kind, value, system):
    """Reject identifiers that cannot be scoped safely."""
    with pytest.raises(ValueError):
        normalize_identifier(kind, value, system)


def test_gmail_authentication_results_and_injected_header():
    """Use only the first authentication result and the single From."""
    sender = {"name": "From", "value": "Buyer <buyer@example.com>"}
    passed = {"name": "Authentication-Results", "value": "mx.google.com; dmarc=pass header.from=example.com"}
    failed = {"name": "Authentication-Results", "value": "mx.google.com; dmarc=fail header.from=example.com"}
    assert gmail_facts([sender, passed]).proof_source == "gmail_dmarc_pass"
    assert gmail_facts([sender, failed, passed]).proof_source is None
    assert gmail_facts([sender]).proof_source is None
    assert gmail_facts([sender, sender, passed]).proof_source is None
    aligned = {"name": "Authentication-Results", "value": "mx.google.com; spf=pass smtp.mailfrom=bounce@example.com; dkim=pass header.d=example.com"}
    assert gmail_facts([sender, aligned]).proof_source == "gmail_spf_dkim_pass"
    aligned["value"] += "; dmarc=fail header.from=example.com"
    assert gmail_facts([sender, aligned]).proof_source is None
    commented = {"name": "Authentication-Results", "value": "mx.google.com; dmarc=fail (dmarc=pass header.from=example.com) header.from=example.com"}
    assert gmail_facts([sender, commented]).proof_source is None


def test_gmail_proof_disabled_until_header_provenance_is_validated(monkeypatch):
    """Keep Gmail identity unverified until the operator enables trust."""
    raw = {"id": "m1", "payload": {"headers": [
        {"name": "From", "value": "buyer@example.com"},
        {"name": "Authentication-Results", "value": "mx.google.com; dmarc=pass header.from=example.com"},
    ]}, "snippet": "help", "_triax_gmail_account": "account"}
    monkeypatch.delenv("TRIAX_TRUST_GMAIL_AUTH_RESULTS", raising=False)
    adapter = GmailAdapter(uuid4())
    assert adapter.parse_inbound(raw).safety_context["identity_facts"]["proof_source"] is None
    monkeypatch.setenv("TRIAX_TRUST_GMAIL_AUTH_RESULTS", "1")
    assert adapter.parse_inbound(raw).safety_context["identity_facts"]["proof_source"] is None


def test_resolver_does_not_read_message_body():
    """Keep customer message text out of the resolver module."""
    path = Path(__file__).resolve().parents[1] / "identity" / "resolver.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    forbidden = {"body", "message_body", "ticket_text", "message_text"}
    assert not {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)} & forbidden
    assert not {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)} & forbidden


def test_manual_review_still_resolves_identity():
    """Resolve new held tickets without starting the model flow."""
    assert route_after_admission({"intake_proceed": False, "intake_safety": {"disposition": "manual_review"}}) == "manual_identity"
    assert route_after_admission({"intake_proceed": False, "intake_safety": {"disposition": "duplicate"}}) == "stop"


@pytest.mark.asyncio
async def test_slack_status_refreshes_stale_scope_list(monkeypatch):
    """Use Slack's current scopes when the stored list is stale."""
    tenant, integration = uuid4(), uuid4()
    monkeypatch.setattr("api.slack_routes.get_latest_slack_integration", AsyncMock(return_value={
        "id": integration, "status": "active", "scopes": ["users:read"], "metadata": {},
    }))
    slack = SimpleNamespace(granted_scopes=AsyncMock(return_value=["users:read", "users:read.email"]))
    monkeypatch.setattr("api.slack_routes.get_slack_client", lambda: slack)
    save = AsyncMock()
    monkeypatch.setattr("api.slack_routes.db_pool.execute", save)
    result = await slack_status(SimpleNamespace(tenant_id=tenant))
    assert result["email_scope_reconnect_required"] is False
    save.assert_awaited_once()
    assert save.await_args.args[1][1:] == (integration, tenant)


@pytest.mark.asyncio
async def test_unsigned_and_bad_signature_webhooks_are_rejected(monkeypatch):
    """Reject unverified webhook requests before queueing work."""
    tenant = uuid4()
    monkeypatch.setattr("api.main.db_pool.fetch_one", AsyncMock(return_value={"id": tenant}))
    monkeypatch.setattr("api.main.get_integration", AsyncMock(return_value={"external_account_id": "shop", "credentials": {"webhook_secret": "secret"}}))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post("/webhooks/customer/shop", content=b'{}')).status_code == 401
        assert (await client.post("/webhooks/customer/shop", content=b'{}', headers={"x-webhook-signature": "sha256=bad"})).status_code == 401


@pytest.mark.asyncio
async def test_signed_webhook_queues_only_signed_customer_id(monkeypatch):
    """Keep the customer ID inside the signed delivery payload."""
    tenant = uuid4()
    monkeypatch.setattr("api.main.db_pool.fetch_one", AsyncMock(return_value={"id": tenant}))
    monkeypatch.setattr("api.main.get_integration", AsyncMock(return_value={"external_account_id": "shop", "credentials": {"webhook_secret": "secret"}}))
    cur = AsyncMock()
    cur.fetchone.return_value = {"id": uuid4()}
    @asynccontextmanager
    async def cursor():
        """Return the fake database cursor."""
        yield cur
    @asynccontextmanager
    async def transaction():
        """Represent a database transaction."""
        yield
    @asynccontextmanager
    async def connection():
        """Return the fake connection."""
        yield SimpleNamespace(cursor=cursor, transaction=transaction)
    monkeypatch.setattr(db_pool, "get_db_connection", connection)
    raw = json.dumps({"id": "event-1", "body": "help", "customer_id": "signed-id"}).encode()
    signature = "sha256=" + hmac.new(b"secret", raw, hashlib.sha256).hexdigest()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/webhooks/customer/shop?customer_id=other", content=raw, headers={"x-webhook-signature": signature})
    assert response.status_code == 200
    job = cur.execute.await_args_list[1].args[1][2].obj
    assert job["raw"]["customer_id"] == "signed-id"


@pytest.mark.asyncio
async def test_unverified_draft_is_fixed_without_model(monkeypatch):
    """Use the tenant reply without calling the draft model."""
    store = AsyncMock(return_value={"issue_id": "0", "draft_text": "Please use your registered email."})
    model_call = AsyncMock(side_effect=AssertionError("Model must not run"))
    monkeypatch.setattr("graph.nodes.draft_agent_node._store_draft_result", store)
    monkeypatch.setattr("graph.nodes.draft_agent_node.rate_limited_ainvoke", model_call)
    state = {"tenant_id": uuid4(), "ticket_id": uuid4(), "identity_level": "unverified",
             "tenant_config": {"unverified_identity_reply": "Please use your registered email."},
             "issues": [{"category": "billing", "urgency": "low", "summary": "help"}]}
    result = await draft_agent_node(state)
    assert result["draft_results"][0]["draft_text"] == "Please use your registered email."
    model_call.assert_not_awaited()


@pytest.mark.asyncio
async def test_slack_identity_uses_connected_team_and_profile(monkeypatch):
    """Accept Slack identity proof only for the connected team."""
    tenant, integration = uuid4(), uuid4()
    monkeypatch.setattr("worker.get_slack_integration_by_id", AsyncMock(return_value={
        "tenant_id": tenant, "status": "active", "external_account_id": "T1",
    }))
    client = SimpleNamespace(
        users_info=AsyncMock(return_value={"team_id": "T1", "profile": {"email": "user@example.com"}}),
        conversations_info=AsyncMock(return_value={"name": "support"}),
    )
    monkeypatch.setattr("worker.get_slack_client", lambda: client)
    monkeypatch.setattr("worker.upsert_slack_channel_resource", AsyncMock(return_value=None))
    execute = AsyncMock()
    monkeypatch.setattr("worker.execute_normalized_ticket", execute)
    payload = {"integration_id": str(integration), "team_id": "T1", "channel_id": "C1", "ts": "100.01", "user": "U1", "text": "help"}
    await _process_slack_message_job(None, tenant, payload)
    facts = execute.await_args.args[1].safety_context["identity_facts"]
    assert facts["proof_source"] == "slack_signed" and facts["email"] == "user@example.com" and facts["value"] == "T1:U1"
    payload["team_id"] = "other-team"
    await _process_slack_message_job(None, tenant, payload)
    assert execute.await_args.args[1].safety_context["identity_facts"]["proof_source"] is None


@pytest.mark.asyncio
async def test_webhook_job_rejects_sender_controlled_callback(monkeypatch):
    """Do not pass a sender-selected URL to the outbound adapter."""
    execute = AsyncMock()
    monkeypatch.setattr("worker.execute_normalized_ticket", execute)
    monkeypatch.setattr("worker.mark_job_done", AsyncMock())
    payload = {"raw": {"id": "1", "body": "help", "customer_id": "c1", "callback_url": "http://127.0.0.1/internal"}, "system": "shop"}
    await process_one_job(None, {"id": uuid4(), "tenant_id": uuid4(), "job_type": "webhook_signed", "payload": payload})
    ticket = execute.await_args.args[1]
    assert "callback_url" not in ticket.metadata
    assert ticket.safety_context["identity_facts"]["value"] == "c1"


@pytest.mark.asyncio
async def test_signed_webhook_without_reply_route_is_held(monkeypatch):
    """Keep signed webhook replies in review until delivery is configured."""
    monkeypatch.setattr("graph.nodes.confidence_gate_node.gate_node", lambda state: {"gate_decision": {"route": "auto_send", "reasons": [], "threshold": 0.5}})
    state = {"identity_level": "verified", "language": "en", "tenant_config": {"enabled_languages": ["en"]},
             "safety_context": {"identity_facts": {"proof_source": "webhook_signed"}}}
    result = await confidence_gate_node(state)
    assert result["gate_decision"]["route"] == "human_review"
    assert "webhook_reply_not_configured" in result["gate_decision"]["reasons"]


@pytest.mark.asyncio
async def test_customer_resolution_history_retry_and_merge(monkeypatch):
    """Keep customers scoped, retry safe, and merge their tickets."""
    assert_current_test_database()
    schema = sql.Identifier(f"phase35_{uuid4().hex}")
    migration = (Path(__file__).resolve().parents[1] / "migrations" / "023_phase35_customer_identity.sql").read_text(encoding="utf-8")
    async with await psycopg.AsyncConnection.connect(os.environ["POSTGRES_URI"], row_factory=dict_row) as conn:
        async with conn.transaction(force_rollback=True):
            await conn.execute(sql.SQL("CREATE SCHEMA {} ").format(schema))
            await conn.execute(sql.SQL("SET LOCAL search_path TO {} ").format(schema))
            await conn.execute("CREATE TABLE tenants (id uuid PRIMARY KEY)")
            await conn.execute("CREATE TABLE integrations (tenant_id uuid, provider text, external_account_id text, status text, refresh_token_encrypted text, updated_at timestamptz DEFAULT now(), UNIQUE (tenant_id, provider, external_account_id))")
            await conn.execute("CREATE TABLE tickets (id uuid PRIMARY KEY, tenant_id uuid NOT NULL REFERENCES tenants(id), subject text, status text, active_turn_id uuid, created_at timestamptz DEFAULT now())")
            await conn.execute(migration, prepare=False)
            @asynccontextmanager
            async def connection():
                yield conn
            async def fetch_one(query, params):
                return await (await conn.execute(query, params)).fetchone()
            async def fetch_all(query, params):
                return await (await conn.execute(query, params)).fetchall()
            monkeypatch.setattr(db_pool, "get_db_connection", connection)
            monkeypatch.setattr(db_pool, "fetch_one", fetch_one)
            monkeypatch.setattr(db_pool, "fetch_all", fetch_all)
            tenant, other = uuid4(), uuid4()
            await conn.execute("INSERT INTO tenants VALUES (%s), (%s)", (tenant, other))
            monkeypatch.setattr("api.customer_routes.encrypt_credentials", lambda data: "encrypted-token")
            config_result = await configure_customer_webhook(CustomerWebhookConfig(system="Shop", secret="a" * 32), SimpleNamespace(tenant_id=tenant))
            assert config_result == {"ok": True, "system": "shop"}
            config_row = await (await conn.execute("SELECT status, refresh_token_encrypted FROM integrations WHERE tenant_id = %s", (tenant,))).fetchone()
            assert config_row == {"status": "active", "refresh_token_encrypted": "encrypted-token"}
            known = await create_customer(tenant, "Known", "email", "buyer@example.com")
            other_customer = await create_customer(other, "Other tenant", "email", "buyer@example.com")
            facts = ChannelFacts("email", "Buyer <buyer@example.com>", "gmail_dmarc_pass", delivery_key="known-delivery")
            verified = await resolve_identity(tenant, facts)
            assert (verified.customer_id, verified.level) == (known, "verified")
            known_ticket = uuid4()
            await conn.execute("INSERT INTO tickets (id, tenant_id) VALUES (%s, %s)", (known_ticket, tenant))
            state = {
                "tenant_id": tenant, "ticket_id": known_ticket, "source": "gmail", "external_id": "known-delivery",
                "ticket_text": "My email is other@x.com", "safety_context": {"account": "gmail-account", "identity_facts": {
                    "identifier_type": "email", "value": "buyer@example.com", "proof_source": "gmail_dmarc_pass",
                }},
            }
            customer_lookup = AsyncMock()
            monkeypatch.setattr("integrations.context_and_actions.MockCustomerContextProvider._get_context", customer_lookup)
            saved = await identity_node(state)
            assert (saved["customer_id"], saved["identity_level"]) == (known, "verified")
            assert (await get_customer(known, SimpleNamespace(tenant_id=tenant)))["tickets"][0]["id"] == known_ticket
            assert not await (await conn.execute("SELECT id FROM customer_identifiers WHERE tenant_id = %s AND value = 'other@x.com'", (tenant,))).fetchone()
            customer_lookup.assert_not_awaited()
            spoof = await resolve_identity(tenant, ChannelFacts("email", "buyer@example.com", delivery_key="spoof"))
            assert (spoof.customer_id, spoof.level) == (known, "unverified")
            new = ChannelFacts("email", "new@example.com", "gmail_dmarc_pass", delivery_key="first")
            first = await resolve_identity(tenant, new)
            assert first.level == "unverified"
            assert (await resolve_identity(tenant, new)).level == "unverified"
            assert (await resolve_identity(tenant, ChannelFacts("email", "new@example.com", "gmail_dmarc_pass", delivery_key="second"))).level == "verified"
            ticket = uuid4()
            await conn.execute("INSERT INTO tickets (id, tenant_id, customer_id, identity_level) VALUES (%s, %s, %s, 'verified')", (ticket, tenant, first.customer_id))
            extra_known, extra_new = uuid4(), uuid4()
            await conn.execute("INSERT INTO tickets (id, tenant_id, customer_id) VALUES (%s, %s, %s), (%s, %s, %s)", (extra_known, tenant, known, extra_new, tenant, first.customer_id))
            with pytest.raises(ValueError):
                await merge_customers(tenant, known, known, "admin@example.com")
            with pytest.raises(ValueError):
                await merge_customers(tenant, other_customer, known, "admin@example.com")
            await merge_customers(tenant, first.customer_id, known, "admin@example.com")
            profile = await get_customer(first.customer_id, SimpleNamespace(tenant_id=tenant))
            assert profile["customer"]["id"] == known
            assert {entry["id"] for entry in profile["tickets"]} == {ticket, known_ticket, extra_known, extra_new}
            assert {item["value"] for item in profile["identifiers"]} == {"buyer@example.com", "new@example.com"}
            assert len(profile["identifiers"]) == 2
            source = await (await conn.execute("SELECT merged_into_id FROM customers WHERE tenant_id = %s AND id = %s", (tenant, first.customer_id))).fetchone()
            assert source["merged_into_id"] == known
            audit = await (await conn.execute("SELECT count(*) AS n FROM customer_merges WHERE tenant_id = %s AND source_id = %s AND target_id = %s", (tenant, first.customer_id, known))).fetchone()
            assert audit["n"] == 1
            with pytest.raises(ValueError):
                await merge_customers(other, first.customer_id, known, "admin@example.com")


@pytest.mark.asyncio
async def test_concurrent_merges_move_data_once(monkeypatch):
    """Serialize repeated merges and keep one audit row."""
    assert_current_test_database()
    schema = sql.Identifier(f"phase35_race_{uuid4().hex}")
    migration = (Path(__file__).resolve().parents[1] / "migrations" / "023_phase35_customer_identity.sql").read_text(encoding="utf-8")
    async with await psycopg.AsyncConnection.connect(os.environ["POSTGRES_URI"], row_factory=dict_row) as setup:
        async with setup.transaction():
            await setup.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
            await setup.execute(sql.SQL("SET LOCAL search_path TO {}").format(schema))
            await setup.execute("CREATE TABLE tenants (id uuid PRIMARY KEY)")
            await setup.execute("CREATE TABLE tickets (id uuid PRIMARY KEY, tenant_id uuid NOT NULL REFERENCES tenants(id), created_at timestamptz DEFAULT now())")
            await setup.execute(migration, prepare=False)
            tenant = uuid4()
            await setup.execute("INSERT INTO tenants VALUES (%s)", (tenant,))
            source = (await (await setup.execute("INSERT INTO customers (tenant_id) VALUES (%s) RETURNING id", (tenant,))).fetchone())["id"]
            target = (await (await setup.execute("INSERT INTO customers (tenant_id) VALUES (%s) RETURNING id", (tenant,))).fetchone())["id"]
        try:
            @asynccontextmanager
            async def connection():
                """Open one transaction in the isolated schema."""
                async with await psycopg.AsyncConnection.connect(os.environ["POSTGRES_URI"], row_factory=dict_row) as conn:
                    async with conn.transaction():
                        await conn.execute(sql.SQL("SET LOCAL search_path TO {}").format(schema))
                        yield conn
            monkeypatch.setattr(db_pool, "get_db_connection", connection)
            results = await asyncio.gather(
                merge_customers(tenant, source, target, "admin"),
                merge_customers(tenant, source, target, "admin"),
                return_exceptions=True,
            )
            assert sum(value is None for value in results) == 1
            assert sum(isinstance(value, ValueError) for value in results) == 1
            async with setup.transaction():
                await setup.execute(sql.SQL("SET LOCAL search_path TO {}").format(schema))
                row = await (await setup.execute("SELECT count(*) AS n FROM customer_merges WHERE tenant_id = %s", (tenant,))).fetchone()
                assert row["n"] == 1
        finally:
            async with setup.transaction():
                await setup.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


def test_migration_keeps_existing_tickets_unverified():
    """Keep old tickets unlinked and enforce tenant isolation."""
    assert_current_test_database()
    migration = (Path(__file__).resolve().parents[1] / "migrations" / "023_phase35_customer_identity.sql").read_text(encoding="utf-8")
    schema = sql.Identifier(f"phase35_{uuid4().hex}")
    with psycopg.connect(os.environ["POSTGRES_URI"]) as conn:
        with conn.transaction(force_rollback=True):
            conn.execute(sql.SQL("CREATE SCHEMA {} ").format(schema))
            conn.execute(sql.SQL("SET LOCAL search_path TO {} ").format(schema))
            conn.execute("CREATE TABLE tenants (id uuid PRIMARY KEY)")
            conn.execute("CREATE TABLE tickets (id uuid PRIMARY KEY, tenant_id uuid NOT NULL REFERENCES tenants(id), created_at timestamptz DEFAULT now())")
            tenant, ticket = uuid4(), uuid4()
            conn.execute("INSERT INTO tenants VALUES (%s)", (tenant,))
            conn.execute("INSERT INTO tickets (id, tenant_id) VALUES (%s, %s)", (ticket, tenant))
            conn.execute(migration, prepare=False)
            conn.execute(migration, prepare=False)
            assert conn.execute("SELECT customer_id, identity_level FROM tickets WHERE id = %s", (ticket,)).fetchone() == (None, "unverified")
            other = uuid4()
            conn.execute("INSERT INTO tenants VALUES (%s)", (other,))
            customer = conn.execute("INSERT INTO customers (tenant_id) VALUES (%s) RETURNING id", (other,)).fetchone()[0]
            with pytest.raises(psycopg.errors.ForeignKeyViolation):
                with conn.transaction():
                    conn.execute("UPDATE tickets SET customer_id = %s WHERE id = %s", (customer, ticket))
