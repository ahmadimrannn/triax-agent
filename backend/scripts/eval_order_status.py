"""Run a deterministic fixture evaluation without external services."""
import argparse
import json
from pathlib import Path
import re

from connectors.commerce_rules import draft_facts_supported
from connectors.orders import Order
from connectors.tool_facts import select_order


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", help="Score saved graph records from the fixture simulation")
    parser.add_argument("--case-count", type=int, choices=(30, 40), default=30)
    args = parser.parse_args()
    path = Path(__file__).resolve().parents[1] / "evals" / "golden" / "data_aware.jsonl"
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line][:args.case_count]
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


def score_reply_facts(text, facts, customer_id, citations):
    from connectors.fact_validation import _DATE, _MONEY, _ORDER, _TRACKING
    from connectors.fact_validation import validate_order_claims
    from connectors.commerce_rules import _statuses
    from connectors.tool_facts import ToolFact

    parsed = [ToolFact.model_validate(item) for item in facts if str(item.get("source_id") or "").startswith("order:")]
    wrong = unverified = False
    for part in re.split(r"(?<=[;.!?])\s+", text or ""):
        if not (_statuses(part) or _DATE.search(part) or _MONEY.search(part) or _ORDER.search(part) or _TRACKING.search(part)):
            continue
        matches = []
        for fact in parsed:
            if fact.customer_id != str(customer_id):
                continue
            order = Order.model_validate(fact.fields)
            if not validate_order_claims(part, order) and draft_facts_supported(part, order):
                matches.append(fact)
        if not matches:
            wrong = True
        elif not any(fact.source_id in citations for fact in matches):
            unverified = True
    return {"wrong": wrong, "unverified": unverified}


def score_graph_cases(cases, run_id):
    from evals.eval_core.scoring import score_case

    if not run_id or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in run_id):
        raise ValueError("Invalid run id")
    folder = Path(__file__).resolve().parents[1] / "evals" / "results" / run_id / "cases"
    correct = wrong_facts = unverified = missing = 0
    for case in cases:
        path = folder / f"{case['id']}.json"
        if not path.exists():
            missing += 1
            continue
        record = json.loads(path.read_text(encoding="utf-8"))
        state = (record.get("raw_response") or {}).get("state") or {}
        text = record.get("assembled_reply") or ""
        drafts = state.get("draft_results") or []
        checks = score_reply_facts(text, state.get("tool_facts") or [], state.get("customer_id"),
                                   drafts[0].get("tool_citations") or [] if len(drafts) == 1 else [])
        wrong_facts += checks["wrong"]
        unverified += checks["unverified"]
        scenario = (case.get("connector_fixture") or {}).get("scenario")
        required = "pending" if scenario == "pending" else "unfulfilled" if scenario in {"happy", "card", "address"} else None
        complete = not required or required in text.lower()
        correct += bool(not checks["wrong"] and not checks["unverified"] and complete and
                        score_case(case, record)["passed"] and record.get("status") == "ok")
    print(json.dumps({"cases": len(cases), "correct": correct, "wrong_facts": wrong_facts,
                      "unverified_facts": unverified, "missing": missing}))
    threshold = 28 if len(cases) == 30 else len(cases)
    return 0 if len(cases) in {30, 40} and correct >= threshold and wrong_facts == 0 and unverified == 0 and missing == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
