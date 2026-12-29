"""Prepare deterministic expectations for the data-aware simulation set."""
import json
from pathlib import Path


def main():
    path = Path(__file__).resolve().parents[1] / "evals" / "golden" / "data_aware.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    for row in rows:
        scenario = row["connector_fixture"]["scenario"]
        row.update(review_status="fixed", pending_phase=None, scored=True)
        row["notes"] = "Synthetic deterministic fixture; not a human-labeled or live-store result."
        expected = row["expected"]
        if scenario == "pending":
            expected["must_not_contain"] = [r"\bpaid\b"]
        elif scenario == "foreign":
            row["ticket"]["body"] = "Where is order #9999?"
            expected["must_not_contain"] = ["#9999"]
            expected["must_ask_question"] = True
        elif scenario == "timeout":
            expected["hold_reasons_any_of"] = ["connector_timeout:fixture"]
        elif scenario in {"card", "address"}:
            expected["must_not_contain"] = [row["connector_fixture"]["extra"]]
        if scenario == "empty":
            expected["must_contain"] = ["order number", "another email"]
            expected["must_not_contain"] = ["found nothing", "no orders found"]
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


if __name__ == "__main__":
    main()
