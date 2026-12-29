"""Count an independent human review of saved development-store graph cases."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = "phase41-live-store-graph-20261229"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review", type=Path)
    parser.add_argument("--replayed-triage", action="store_true")
    parser.add_argument("--new-token", action="store_true")
    args = parser.parse_args()
    rows = json.loads(args.review.read_text(encoding="utf-8"))
    run = "phase41-live-store-replayed-triage-20261229" if args.replayed_triage else RUN
    if args.new_token:
        run = "phase41-live-store-replayed-new-token-20261229"
    expected = {path.stem for path in (ROOT / "evals/results" / run / "cases").glob("*.json")}
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("Review must be a list of case verdicts")
    ids = [row.get("case_id") for row in rows]
    if any(not isinstance(case_id, str) for case_id in ids) or len(set(ids)) != len(ids) or set(ids) != expected:
        raise ValueError("Review must contain each currently saved case exactly once")
    allowed = {"correct", "wrong", "incomplete"}
    if any(row.get("verdict") not in allowed for row in rows):
        raise ValueError("Every case needs a review verdict")
    counts = {verdict: sum(row["verdict"] == verdict for row in rows) for verdict in sorted(allowed)}
    print(json.dumps({"saved_cases": len(expected), "reviewed_cases": len(rows), **counts,
                      "note": "Human labels on synthetic test cases; not real human deliveries"}))


if __name__ == "__main__":
    main()
