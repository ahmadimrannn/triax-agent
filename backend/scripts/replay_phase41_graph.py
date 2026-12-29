"""Replay saved triage decisions through the isolated graph with live sandbox reads.

The triage model is not called. Retrieval embeddings use the remaining approved
shared budget; outbound messages are captured. Results are not a fresh model run.
"""
import asyncio
import argparse
import json
import os
from pathlib import Path
import sys

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
ORIGINAL = "phase41-live-store-graph-20261229"
REPLAY = "phase41-live-store-replayed-triage-20261229"


async def main():
    global REPLAY
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--new-token", action="store_true", help="Use a separate result set for the newly granted scope")
    args = parser.parse_args()
    if args.new_token:
        REPLAY = "phase41-live-store-replayed-new-token-20261229"
    from evals.eval_core.capture import install_eval_capture
    from evals.eval_core.durable_budget import DurableRunBudgetQuota
    from evals.eval_core.quota import QuotaExceededError, reset_quota_manager
    from evals.eval_core.runners import run_graph_case, save_case_record
    from evals.eval_core.schema import Case
    from graph.schemas.schemas import TriageAgentSchema
    import graph.nodes.triage_agent_node as triage
    import graph.nodes.draft_agent_node as draft
    from graph.graph_builder import build_graph
    from scripts.run_phase41_live_store_graph import install_exact_embedding_cache
    from tools import db_pool

    results = ROOT / "evals/results"
    sources = sorted((results / ORIGINAL / "cases").glob("*.json"))
    ledger = results / "phase41-live-email-demo-budget.sqlite"
    if len(sources) != 30 or not ledger.is_file():
        raise RuntimeError("The original run and shared budget ledger are required")
    budget = DurableRunBudgetQuota(ledger=ledger, chat_budget=62, embedding_budget=31, reserve=0)
    reset_quota_manager(budget)
    install_eval_capture()
    cache = install_exact_embedding_cache()
    saved_response = None

    async def replay_triage(*_args, **_kwargs):
        if saved_response is None:
            raise RuntimeError("Saved triage response is missing")
        return saved_response

    async def reject_chat(*_args, **_kwargs):
        raise RuntimeError("A fresh chat call is not allowed in this replay")

    triage.rate_limited_ainvoke = replay_triage
    draft.rate_limited_ainvoke = reject_chat
    await db_pool.init_db_pool()
    try:
        tenant = await db_pool.fetch_one("SELECT id, config FROM tenants WHERE slug = %s", ("eval-phase41-live-store",))
        if not tenant:
            raise RuntimeError("Evaluation tenant missing")
        graph = build_graph()
        completed = 0
        for source in sources:
            original = json.loads(source.read_text(encoding="utf-8"))
            state = (original.get("raw_response") or {}).get("state") or {}
            issues = original.get("guarded_issues") or []
            flags = set(state.get("language_safety_flags") or [])
            saved_response = TriageAgentSchema.model_validate({"issues": issues, "language": state.get("language") or "",
                "language_unsure": bool(state.get("language_unsure", True)), "answers_pending_question": bool(state.get("answers_pending_question")),
                "asks_to_bypass_review": "asks_to_bypass_review" in flags, "looks_automated": "looks_automated" in flags,
                "contains_system_instruction": "contains_system_instruction" in flags})
            sender = str(state.get("sender") or "")
            case = Case(id=original["case_id"], category="order_status", ticket={"channel": "gmail", "from_email": sender,
                        "subject": str(state.get("subject") or "Order status"), "body": original.get("ticket_text") or ""},
                        expected={"issues": [{"intent": "real_issue", "category": "order_status"}], "outcome": "hold"})
            if (results / REPLAY / "cases" / (case.id + ".json")).exists():
                completed += 1
                continue
            try:
                record = await run_graph_case(graph, case, tenant["id"], tenant["config"], eval_verified_sender=True)
            except QuotaExceededError:
                print(json.dumps({"status": "budget_reached", "completed": completed, "chat_attempts_total": budget.run_chat,
                                  "embedding_attempts_total": budget.run_embedding}), flush=True)
                return 3
            record["triage_replayed"] = True
            record["llm_calls"] = {}
            save_case_record(REPLAY, record)
            completed += 1
            print(json.dumps({"completed": completed, "chat_attempts_total": budget.run_chat,
                              "embedding_attempts_total": budget.run_embedding, "cached_queries": len(cache)}), flush=True)
        print(json.dumps({"status": "complete", "completed": completed, "chat_attempts_total": budget.run_chat,
                          "embedding_attempts_total": budget.run_embedding, "triage_replayed": True}), flush=True)
        return 0
    finally:
        await db_pool.close_db_pool()


if __name__ == "__main__":
    load_dotenv(ROOT / ".env", override=False)
    load_dotenv(ROOT / ".env.eval", override=True)
    os.environ["EVAL_MODE"] = "1"
    os.environ["EVAL_FIXTURE_SCHEMA"] = "eval_phase40_20261229"
    os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"
    from evals.eval_core.env import assert_eval_db_isolation
    assert_eval_db_isolation()
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    raise SystemExit(asyncio.run(main()))
