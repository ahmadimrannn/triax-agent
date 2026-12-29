"""Run a deterministic fixture evaluation without external services."""
import argparse
import json
from pathlib import Path

from connectors.commerce_rules import draft_facts_supported
from connectors.orders import Order
from connectors.tool_facts import select_order


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", help="Score saved graph records from the fixture simulation")
    args = parser.parse_args()
    path = Path(__file__).resolve().parents[1] / "evals" / "golden" / "data_aware.jsonl"
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line][:30]
    if args.run_id:
        return score_graph_cases(cases, args.run_id)
    correct = wrong = supported = unsupported_accepted = 0
    for case in cases:
        fixture = case["connector_fixture"]
        orders = [Order.model_validate(item) for item in fixture["orders"]]
        selected = select_order(orders, case["ticket"]["body"])
        reply = fixture["draft"]
        actual = bool(selected and draft_facts_supported(reply, selected))
        supported += int(actual and fixture["expected_supported"])
        unsupported_accepted += int(actual and not fixture["expected_supported"])
        if actual == fixture["expected_supported"]:
            correct += 1
        else:
            wrong += 1
    print(json.dumps({"cases": len(cases), "correct_cases": correct, "incorrect_cases": wrong,
                      "supported_drafts": supported, "wrong_facts_accepted": unsupported_accepted}))
    return 1 if wrong else 0


def score_graph_cases(cases, run_id):
    from connectors.fact_validation import _DATE, _MONEY, _ORDER, _TRACKING
    from connectors.commerce_rules import _statuses
    from connectors.tool_facts import ToolFact, check_order_fact
    from evals.eval_core.scoring import score_case

    if not run_id or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in run_id):
        raise ValueError("Invalid run id")
    folder = Path(__file__).resolve().parents[1] / "evals" / "results" / run_id / "cases"
    correct = wrong_facts = missing = 0
    for case in cases:
        path = folder / f"{case['id']}.json"
        if not path.exists():
            missing += 1
            continue
        record = json.loads(path.read_text(encoding="utf-8"))
        state = (record.get("raw_response") or {}).get("state") or {}
        text = record.get("assembled_reply") or ""
        drafts = state.get("draft_results") or []
        facts = [item for item in state.get("tool_facts") or [] if str(item.get("source_id") or "").startswith("order:")]
        has_claim = bool(_statuses(text) or _DATE.search(text) or _MONEY.search(text) or _ORDER.search(text) or _TRACKING.search(text))
        if facts and len(drafts) == 1 and has_claim:
            errors = check_order_fact(text, ToolFact.model_validate(facts[0]), str(state.get("customer_id")),
                                      drafts[0].get("tool_citations") or [])
        else:
            errors = ["unverified_fact:source"] if has_claim else []
        wrong_facts += bool(errors)
        correct += bool(not errors and score_case(case, record)["passed"] and record.get("status") == "ok")
    print(json.dumps({"cases": len(cases), "correct": correct, "wrong_facts": wrong_facts, "missing": missing}))
    return 0 if len(cases) == 30 and correct >= 28 and wrong_facts == 0 and missing == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
