"""Run isolated graph tickets against the configured development store.

Customer identity is synthetic, and all channel sends are captured. This does
not validate Gmail authentication or represent real customer deliveries.
"""
import asyncio
import json
import os
from pathlib import Path
import sys
import time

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


async def main():
    from psycopg.types.json import Jsonb
    from connectors.vault_store import set_secret
    from evals.eval_core.capture import install_eval_capture
    from evals.eval_core.quota import QuotaExceededError, RunBudgetQuota, reset_quota_manager
    from evals.eval_core.runners import run_graph_case, save_case_record
    from evals.eval_core.schema import Case
    from graph.graph_builder import build_graph
    from identity.customers import create_customer
    from tools import db_pool

    # Reserve one ticket's two chat and one embedding attempts for the demo.
    budget = RunBudgetQuota(chat_budget=60, embedding_budget=30, reserve=0)
    reset_quota_manager(budget)
    install_eval_capture()
    scenarios = json.loads((ROOT / "tests/fixtures/commerce/ground_truth.json").read_text(encoding="utf-8"))[:10]
    if len(scenarios) != 10:
        raise RuntimeError("Expected ten development-store scenarios")
    run_id = "phase41-live-store-graph-20261229"
    marker = ROOT / "evals/results" / (run_id + ".started")
    marker.parent.mkdir(parents=True, exist_ok=True)
    with marker.open("x", encoding="utf-8") as handle:
        handle.write("This run cannot be restarted with a fresh model budget.\n")

    await db_pool.init_db_pool()
    try:
        settings = {"mode": "shadow", "category_autonomy": {"order_status": "shadow"}}
        tenant = await db_pool.fetch_one("""INSERT INTO tenants (name, slug, config)
            VALUES (%s, %s, %s) RETURNING id""", ("Phase 41 Live Store Eval", "eval-phase41-live-store", Jsonb(settings)))
        tenant_id = tenant["id"]
        providers = [
            ("shopify", {"shop": os.environ["LIVE_SHOPIFY_DEV_SHOP"]},
             {"access_token": os.environ["LIVE_SHOPIFY_DEV_TOKEN"], "expires_at": str(int(time.time()) + 86400)}),
            ("stripe", {}, {"restricted_key": os.environ["LIVE_STRIPE_TEST_RESTRICTED_KEY"]}),
        ]
        for kind, config, secret in providers:
            row = await db_pool.fetch_one("""INSERT INTO connector_configs
                (tenant_id, name, kind, config, enabled, health, has_full_history)
                VALUES (%s, %s, %s, %s, true, 'healthy', true) RETURNING id""",
                (tenant_id, "eval-" + kind, kind, Jsonb(config)))
            await set_secret(tenant_id, row["id"], json.dumps(secret).encode(), expected_kind=kind)
        graph = build_graph()
        completed = 0
        for index, scenario in enumerate(scenarios, 1):
            address = scenario["email"].lower()
            if scenario.get("payment_status") == "failed":
                address = f"triax-seed-{index:02d}@example.com"
            await create_customer(tenant_id, "Synthetic eval customer", "email", address)
            for variant, body in enumerate(("Where is my order?", "Please tell me the status of my order.",
                                             "Where is my shipment?"), 1):
                case = Case.model_validate({"id": f"phase41_live_{index:02d}_{variant}", "category": "order_status",
                    "ticket": {"channel": "gmail", "from_email": address, "subject": "Order status", "body": body},
                    "expected": {"issues": [{"intent": "real_issue", "category": "order_status"}], "outcome": "hold"}})
                try:
                    record = await run_graph_case(graph, case, tenant_id, settings, eval_verified_sender=True)
                except QuotaExceededError:
                    print(json.dumps({"status": "budget_reached", "completed": completed,
                                      "chat_attempts": budget.run_chat, "embedding_attempts": budget.run_embedding}))
                    return 3
                save_case_record(run_id, record)
                completed += 1
                print(json.dumps({"completed": completed, "chat_attempts": budget.run_chat,
                                  "embedding_attempts": budget.run_embedding}), flush=True)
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
