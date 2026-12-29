"""Run a deterministic fixture evaluation without external services."""
import json
from pathlib import Path

from connectors.commerce_rules import draft_facts_supported
from connectors.orders import Order
from connectors.tool_facts import select_order


def main():
    path = Path(__file__).resolve().parents[1] / "evals" / "golden" / "data_aware.jsonl"
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line][:30]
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


if __name__ == "__main__":
    raise SystemExit(main())
