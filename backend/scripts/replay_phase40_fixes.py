"""Replay the corrected deterministic draft paths from saved fixture cases."""
import argparse
import asyncio
import json
import os
from pathlib import Path


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    if not args.run_id or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in args.run_id):
        raise SystemExit("Invalid run id")
    os.environ["EVAL_MODE"] = "1"
    os.environ["POSTGRES_URI"] = "postgresql://fixture@localhost/fixture_main"
    os.environ["EVAL_DATABASE_URL"] = "postgresql://fixture@127.0.0.1/fixture_eval"
    os.environ["GEMINI_API_KEY"] = "fixture-only-no-network"
    from connectors.orders import Order
    from connectors.tool_facts import redacted_order_snapshot, select_order
    from evals.eval_core.fixture_connectors import FixtureConnector, fixture_provider_context
    import connectors.order_snapshot as snapshots
    import graph.nodes.draft_agent_node as draft_node
    from scripts.eval_order_status import score_reply_facts
    from tools import db_pool

    root = Path(__file__).resolve().parents[1]
    cases = [json.loads(line) for line in (root / "evals/golden/data_aware.jsonl").read_text(encoding="utf-8").splitlines() if line]
    folder = root / "evals/results" / args.run_id / "cases"
    original_execute, original_load = db_pool.execute, snapshots.load_order_snapshot
    original_store, original_call = draft_node._store_draft_result, draft_node.rate_limited_ainvoke

    async def no_write(*_args, **_kwargs):
        return None

    async def no_model(*_args, **_kwargs):
        raise RuntimeError("The deterministic replay must not call a model")

    async def store(**kwargs):
        return {**kwargs, "status": "ok"}

    db_pool.execute, draft_node._store_draft_result, draft_node.rate_limited_ainvoke = no_write, store, no_model
    total = passed = missing = 0
    failures = []
    try:
        for case in cases:
            fixture = case["connector_fixture"]
            total += 1
            path = folder / f"{case['id']}.json"
            if not path.exists():
                missing += 1
                continue
            state = (json.loads(path.read_text(encoding="utf-8")).get("raw_response") or {}).get("state") or {}
            state["eval_connector_fixture"] = fixture
            try:
                orders = await FixtureConnector(fixture).fetch()
            except (TimeoutError, RuntimeError):
                orders = []
            selected = select_order(orders, state.get("ticket_text") or "")
            current = [Order.model_validate(redacted_order_snapshot(order)) for order in ([selected] if selected else orders[:5])]

            async def load(_state):
                return current

            snapshots.load_order_snapshot = load
            state.update(await fixture_provider_context(state))
            result = await draft_node.draft_agent_node(state)
            draft = result["draft_results"][0]
            text = draft.get("draft_text") or ""
            fact_score = score_reply_facts(text, state.get("tool_facts") or [], state.get("customer_id"),
                                           draft.get("tool_citations") or [])
            scenario = fixture["scenario"]
            expected = ("pending" in text.lower() if scenario == "pending" else
                        "?" in text if scenario in {"foreign", "two_open"} else
                        "order number" in text.lower() if scenario == "empty" else
                        "team member" in text.lower() if scenario == "timeout" else
                        "unfulfilled" in text.lower())
            ok = expected and not fact_score["wrong"] and not fact_score["unverified"]
            passed += int(ok)
            if not ok:
                failures.append({"case": case["id"], "scenario": fixture["scenario"], "expected": expected, **fact_score})
    finally:
        db_pool.execute, snapshots.load_order_snapshot = original_execute, original_load
        draft_node._store_draft_result, draft_node.rate_limited_ainvoke = original_store, original_call
    print(json.dumps({"cases": total, "passed": passed, "missing": missing, "failures": failures, "live_model_calls": 0}))
    return 0 if total == passed and not missing else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
