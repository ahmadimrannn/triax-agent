import asyncio

import pytest

from evals.eval_core.fixture_connectors import FixtureConnector, fixture_context, fixture_provider_context
from evals.eval_core.quota import QuotaExceededError, RunBudgetQuota


def test_fixture_context_refuses_non_eval_mode(monkeypatch):
    monkeypatch.delenv("EVAL_MODE", raising=False)
    with pytest.raises(RuntimeError):
        asyncio.run(fixture_context({"eval_connector_fixture": {"orders": []}}))


def test_fixture_connector_redacts_at_boundary():
    fixture = {"orders": [{"order_id": "#1234", "items": [{"name": "Item"}]}],
               "extra": "4111 1111 1111 1111, 123 Main Street, Boston, US"}
    order = asyncio.run(FixtureConnector(fixture).fetch())[0]
    assert "4111 1111 1111 1111" not in order.items[0].name
    assert "123 Main Street" not in order.items[0].name


def test_fixture_timeout_holds_without_provider_calls(monkeypatch):
    monkeypatch.setenv("EVAL_MODE", "1")
    writes = []

    async def execute(*args):
        writes.append(args)

    monkeypatch.setattr("evals.eval_core.fixture_connectors.db_pool.execute", execute)
    state = {"eval_connector_fixture": {"status": "timeout"}, "identity_level": "verified",
             "customer_id": "customer", "tenant_id": "tenant", "ticket_id": "ticket",
             "ticket_text": "Where is my order?", "tenant_config": {}}
    result = asyncio.run(fixture_provider_context(state))
    assert result["connector_holds"] == ["connector_timeout:fixture"]
    assert result["tenant_config"]["mode"] == "shadow"
    assert writes


def test_fixture_selected_order_produces_scoped_facts(monkeypatch):
    monkeypatch.setenv("EVAL_MODE", "1")

    async def execute(*_args):
        return None

    monkeypatch.setattr("evals.eval_core.fixture_connectors.db_pool.execute", execute)
    fixture = {"status": "ok", "orders": [{"order_id": "#1234", "placed_at": "2026-01-01",
        "fulfilment_status": "unfulfilled", "payment_status": "paid", "totals": "10.00", "currency": "USD",
        "refund_status": "none", "dispute_status": "none", "items": [{"name": "Item", "quantity": 1, "unit_price": "10.00"}]}]}
    state = {"eval_connector_fixture": fixture, "identity_level": "verified", "customer_id": "customer",
             "tenant_id": "tenant", "ticket_id": "ticket", "ticket_text": "Where is my order?", "tenant_config": {}}
    result = asyncio.run(fixture_provider_context(state))
    assert result["commerce"]["recipient_verified"] is True
    assert result["tool_facts"][0]["source_id"] == "order:1234"
    assert result["tool_facts"][0]["customer_id"] == "customer"
    assert not result["connector_holds"]


def test_fixture_case_refuses_regular_graph(monkeypatch):
    from evals.eval_core.runners import run_graph_case
    from evals.eval_core.schema import Case

    monkeypatch.setenv("EVAL_MODE", "1")
    case = Case(id="fixture", category="order_status", ticket={"body": "Where is my order?"},
                expected={"issues": [], "outcome": "hold"}, connector_fixture={"orders": []})
    with pytest.raises(RuntimeError):
        asyncio.run(run_graph_case(None, case, "tenant", {}))


@pytest.mark.parametrize("eval_mode,schema,address", [
    ("0", "eval_phase40_test", "buyer@example.test"),
    ("1", "public", "buyer@example.test"),
    ("1", "eval_phase40_test", "buyer@actual.example.org"),
])
def test_live_store_synthetic_identity_requires_isolation(monkeypatch, eval_mode, schema, address):
    from evals.eval_core.runners import run_graph_case
    from evals.eval_core.schema import Case

    monkeypatch.setenv("EVAL_MODE", eval_mode)
    monkeypatch.setenv("EVAL_FIXTURE_SCHEMA", schema)
    case = Case(id="live", category="order_status", ticket={"body": "Where is my order?", "from_email": address},
                expected={"issues": [], "outcome": "hold"})
    with pytest.raises(RuntimeError, match="Synthetic verified identity"):
        asyncio.run(run_graph_case(None, case, "tenant", {}, eval_verified_sender=True))


def test_gmail_demo_identity_cannot_be_used_outside_scoped_eval(monkeypatch):
    from evals.eval_core.runners import run_graph_case
    from evals.eval_core.schema import Case
    monkeypatch.setenv("EVAL_MODE", "1")
    monkeypatch.setenv("EVAL_FIXTURE_SCHEMA", "eval_phase40_20261229")
    case = Case(id="demo", category="order_status", ticket={"channel": "gmail", "body": "Where is my order?",
                "from_email": "someone-else@example.test"}, expected={"issues": [], "outcome": "hold"})
    with pytest.raises(RuntimeError, match="Gmail demo requires"):
        asyncio.run(run_graph_case(None, case, "tenant", {}, eval_unverified_gmail_demo=True))


def test_gmail_demo_identity_stays_unverified(monkeypatch):
    from evals.eval_core.runners import run_graph_case
    from evals.eval_core.schema import Case
    monkeypatch.setenv("EVAL_MODE", "1")
    monkeypatch.setenv("EVAL_FIXTURE_SCHEMA", "eval_phase40_20261229")
    monkeypatch.setenv("TRIAX_PHASE41_TEST_SENDER", "reviewer@example.test")
    seen = []

    class FakeGraph:
        async def astream(self, initial_state, _config, stream_mode):
            seen.append(initial_state)
            yield {"review": {"issues": [], "draft_results": [], "gate_decision": {"route": "human_review"}}}

    case = Case(id="demo", category="order_status", ticket={"channel": "gmail", "body": "Where is my order?",
                "from_email": "reviewer@example.test"}, expected={"issues": [], "outcome": "hold"})
    asyncio.run(run_graph_case(FakeGraph(), case, "tenant", {}, eval_unverified_gmail_demo=True))
    assert seen[0]["safety_context"]["identity_facts"]["proof_source"] is None


def test_fixture_runner_passes_synthetic_identity_and_fixture(monkeypatch):
    from evals.eval_core.runners import run_graph_case
    from evals.eval_core.schema import Case
    import identity.customers

    monkeypatch.setenv("EVAL_MODE", "1")
    created = []
    seen = []

    async def create_customer(*args):
        created.append(args)
        return "fake-customer"

    class FakeGraph:
        async def astream(self, initial_state, _config, stream_mode):
            seen.append((initial_state, stream_mode))
            yield {"fixture": {"issues": [], "draft_results": [], "gate_decision": {"route": "human_review"}}}

    monkeypatch.setattr(identity.customers, "create_customer", create_customer)
    case = Case(id="fixture", category="order_status", ticket={"body": "Where is my order?"},
                expected={"issues": [], "outcome": "hold"}, connector_fixture={"orders": []})
    result = asyncio.run(run_graph_case(FakeGraph(), case, "eval-tenant", {}, fixture_graph=True))
    assert created[0][0] == "eval-tenant"
    assert seen[0][0]["eval_connector_fixture"] == {"orders": []}
    assert seen[0][0]["safety_context"]["identity_facts"]["value"] == seen[0][0]["sender"]
    assert result["gate_decision"]["route"] == "human_review"


def test_run_budget_stays_capped_across_date_change(monkeypatch):
    date = ["2026-01-01"]
    monkeypatch.setattr("evals.eval_core.quota.QuotaManager._load", lambda self: (date[0], 0, 0))
    monkeypatch.setattr("evals.eval_core.quota.QuotaManager._save", lambda self: None)
    quota = RunBudgetQuota(chat_budget=2, embedding_budget=1, chat_limit=10, embedding_limit=10,
                           reserve=0, today_fn=lambda: date[0])
    quota.count_chat()
    date[0] = "2026-01-02"
    quota.count_chat()
    with pytest.raises(QuotaExceededError):
        quota.count_chat()
    quota.count_embedding()
    with pytest.raises(QuotaExceededError):
        quota.count_embedding()


def test_durable_budget_preserves_attempts_across_instances(monkeypatch):
    import sqlite3
    from evals.eval_core.durable_budget import DurableRunBudgetQuota

    original_connect = sqlite3.connect
    uri = "file:phase41-budget-test?mode=memory&cache=shared"
    anchor = original_connect(uri, uri=True)
    monkeypatch.setattr(sqlite3, "connect", lambda *args, **kwargs: original_connect(uri, uri=True, **kwargs))
    monkeypatch.setattr("evals.eval_core.quota.QuotaManager._load", lambda self: ("2026-12-29", 0, 0))
    monkeypatch.setattr("evals.eval_core.quota.QuotaManager._save", lambda self: None)
    kwargs = dict(ledger="ignored", chat_budget=3, embedding_budget=2, chat_limit=100,
                  embedding_limit=100, reserve=0, today_fn=lambda: "2026-12-29")
    first = DurableRunBudgetQuota(initial_chat=1, initial_embedding=1, **kwargs)
    first.count_chat()
    second = DurableRunBudgetQuota(**kwargs)
    assert (second.run_chat, second.run_embedding) == (2, 1)
    second.count_chat()
    second.count_embedding()
    with pytest.raises(QuotaExceededError):
        first.count_chat()
    with pytest.raises(QuotaExceededError):
        first.count_embedding()
    anchor.close()


def test_live_eval_embedding_cache_reuses_only_exact_queries(monkeypatch):
    import tools.database.retrieve_chunks as retrieval
    from scripts.run_phase41_live_store_graph import install_exact_embedding_cache

    calls = []

    async def embed(query):
        calls.append(query)
        return [float(len(calls))]

    monkeypatch.setattr(retrieval, "get_embeddings", embed)
    cache = install_exact_embedding_cache()
    assert asyncio.run(retrieval.get_embeddings("order status")) == [1.0]
    assert asyncio.run(retrieval.get_embeddings("order status")) == [1.0]
    assert asyncio.run(retrieval.get_embeddings("shipping status")) == [2.0]
    assert len(cache) == len(calls) == 2


def test_gmail_diagnostic_requires_explicit_database_flag(monkeypatch):
    import sys
    import scripts.inspect_phase41_gmail as diagnostic

    monkeypatch.setattr(sys, "argv", ["inspect_phase41_gmail.py"])
    monkeypatch.setattr(diagnostic.psycopg, "connect", lambda *_a, **_k: pytest.fail("Database access was attempted"))
    with pytest.raises(RuntimeError, match="Explicit authorization"):
        diagnostic.main()


def test_live_demo_reply_requires_exact_reviewed_draft():
    import hashlib
    from scripts.send_phase41_demo_reply import approved_draft
    record = {"assembled_reply": "Please contact support.", "gate_decision": {"route": "human_review"},
              "raw_response": {"state": {"identity_level": "unverified"}}, "captured_sends": []}
    digest = hashlib.sha256(record["assembled_reply"].encode()).hexdigest()
    assert approved_draft(record, digest) == record["assembled_reply"]
    with pytest.raises(RuntimeError):
        approved_draft(record, "different")
    record["raw_response"]["state"]["identity_level"] = "verified"
    with pytest.raises(RuntimeError):
        approved_draft(record, digest)


def test_gemini_smoke_uses_one_wrapped_invocation(monkeypatch):
    from contextlib import nullcontext
    import config.llm
    import dotenv
    from scripts import check_gemini_once

    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-test-key")
    monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
    monkeypatch.setattr(check_gemini_once.tempfile, "TemporaryDirectory", lambda **_kwargs: nullcontext("fixture"))
    monkeypatch.setattr("evals.eval_core.quota.QuotaManager._load", lambda self: ("2026-01-01", 0, 0))
    monkeypatch.setattr("evals.eval_core.quota.QuotaManager._save", lambda self: None)
    calls = []

    async def invoke(*args):
        calls.append(args)
        return "OK"

    monkeypatch.setattr(config.llm, "rate_limited_ainvoke", invoke)
    asyncio.run(check_gemini_once.main())
    assert len(calls) == 1


def test_fixture_pool_sets_only_a_valid_eval_schema(monkeypatch):
    from tools import db_pool
    statements = []

    class FakeConnection:
        async def execute(self, statement):
            statements.append(statement.as_string())

    async def register(_conn):
        return None

    monkeypatch.setattr(db_pool, "register_vector_async", register)
    monkeypatch.setenv("EVAL_MODE", "1")
    monkeypatch.setenv("EVAL_FIXTURE_SCHEMA", "eval_phase40_test")
    asyncio.run(db_pool.configure_connection(FakeConnection()))
    assert statements == ['SET search_path TO "eval_phase40_test", public']
    monkeypatch.setenv("EVAL_MODE", "0")
    with pytest.raises(RuntimeError):
        asyncio.run(db_pool.configure_connection(FakeConnection()))
