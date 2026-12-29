"""Run isolated graph tickets against the configured development store.

Customer identity is synthetic, and all channel sends are captured. This does
not validate Gmail authentication or represent real customer deliveries.
"""
import asyncio
import json
import os
from pathlib import Path
import sys

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def configure():
    load_dotenv(ROOT / ".env", override=False)
    load_dotenv(ROOT / ".env.eval", override=True)
    os.environ["EVAL_MODE"] = "1"
    os.environ["EVAL_FIXTURE_SCHEMA"] = "eval_phase40_20261229"
    os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"
    from evals.eval_core.env import assert_eval_db_isolation
    assert_eval_db_isolation()
    if not os.environ.get("LIVE_SHOPIFY_DEV_SHOP") or not os.environ.get("LIVE_SHOPIFY_DEV_TOKEN"):
        raise RuntimeError("Development-store credentials are required")
    if not os.environ.get("LIVE_STRIPE_TEST_RESTRICTED_KEY", "").startswith("rk_test_"):
        raise RuntimeError("Restricted Stripe test credentials are required")


def install_exact_embedding_cache():
    """Reuse identical query embeddings within this isolated single-tenant run."""
    import tools.database.retrieve_chunks as retrieval
    original = retrieval.get_embeddings
    cache = {}

    async def cached(query):
        if query not in cache:
            cache[query] = await original(query)
        return cache[query]

    retrieval.get_embeddings = cached
    return cache


async def main():
    from psycopg.types.json import Jsonb
    from evals.eval_core.capture import install_eval_capture
    from evals.eval_core.quota import QuotaExceededError, reset_quota_manager
    from evals.eval_core.durable_budget import DurableRunBudgetQuota
    from evals.eval_core.runners import run_graph_case, save_case_record
    from evals.eval_core.schema import Case
    from graph.graph_builder import build_graph
    from identity.customers import create_customer
    from tools import db_pool

    # Reserve one ticket's two chat and one embedding attempts for the demo.
    run_id = "phase41-live-store-graph-20261229"
    marker = ROOT / "evals/results" / (run_id + ".started")
    if (ROOT / "evals/results/phase41-live-email-demo-budget.sqlite").exists():
        raise RuntimeError("The shared budget has moved to the Gmail demo")
    if not marker.is_file():
        raise RuntimeError("This continuation requires the existing run marker")
    # The interrupted first process used 2 chat and 2 embedding attempts,
    # measured from the quota state before and after that process.
    budget = DurableRunBudgetQuota(ledger=ROOT / "evals/results" / (run_id + ".sqlite"),
                                   initial_chat=2, initial_embedding=2,
                                   chat_budget=60, embedding_budget=30, reserve=0)
    reset_quota_manager(budget)
    install_eval_capture()
    embedding_cache = install_exact_embedding_cache()
    scenarios = json.loads((ROOT / "tests/fixtures/commerce/ground_truth.json").read_text(encoding="utf-8"))[:10]
    if len(scenarios) != 10:
        raise RuntimeError("Expected ten development-store scenarios")

    await db_pool.init_db_pool()
    try:
        settings = {"mode": "shadow", "category_autonomy": {"order_status": "shadow"},
                    "connector_timeout_seconds": 30, "connector_total_timeout_seconds": 60}
        tenant = await db_pool.fetch_one("SELECT id FROM tenants WHERE slug = %s", ("eval-phase41-live-store",))
        if not tenant:
            raise RuntimeError("Original evaluation tenant is missing")
        tenant_id = tenant["id"]
        await db_pool.execute("UPDATE tenants SET config = %s WHERE id = %s", (Jsonb(settings), tenant_id))
        graph = build_graph()
        completed = 0
        for index, scenario in enumerate(scenarios, 1):
            address = scenario["email"].lower()
            if scenario.get("payment_status") == "failed":
                address = f"triax-seed-{index:02d}@example.com"
            exists = await db_pool.fetch_one("SELECT customer_id FROM customer_identifiers WHERE tenant_id = %s AND type = 'email' AND value = %s", (tenant_id, address))
            if not exists:
                await create_customer(tenant_id, "Synthetic eval customer", "email", address)
            for variant, body in enumerate(("Where is my order?", "Please tell me the status of my order.",
                                             "Where is my shipment?"), 1):
                case = Case.model_validate({"id": f"phase41_live_{index:02d}_{variant}", "category": "order_status",
                    "ticket": {"channel": "gmail", "from_email": address, "subject": "Order status", "body": body},
                    "expected": {"issues": [{"intent": "real_issue", "category": "order_status"}], "outcome": "hold"}})
                if (ROOT / "evals/results" / run_id / "cases" / (case.id + ".json")).is_file():
                    completed += 1
                    continue
                try:
                    record = await run_graph_case(graph, case, tenant_id, settings, eval_verified_sender=True)
                except QuotaExceededError:
                    print(json.dumps({"status": "budget_reached", "completed": completed,
                                      "chat_attempts": budget.run_chat, "embedding_attempts": budget.run_embedding}))
                    return 3
                save_case_record(run_id, record)
                completed += 1
                print(json.dumps({"completed": completed, "chat_attempts": budget.run_chat,
                                  "embedding_attempts": budget.run_embedding, "cached_queries": len(embedding_cache)}), flush=True)
        print(json.dumps({"status": "complete", "completed": completed,
                          "chat_attempts": budget.run_chat, "embedding_attempts": budget.run_embedding}))
        return 0
    finally:
        await db_pool.close_db_pool()


if __name__ == "__main__":
    configure()
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    raise SystemExit(asyncio.run(main()))
