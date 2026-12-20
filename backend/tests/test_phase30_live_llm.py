import asyncio
import json
import os
from collections import Counter
from pathlib import Path

import pytest

from config.llm import model, rate_limited_ainvoke
from config.tenant_config import TenantConfig
from graph.intent_guard import apply_intent_guard
from graph.prompts.prompts import generate_triage_agent_prompt
from graph.schemas.schemas import TriageAgentSchema


# Every test in this file calls the live LLM.
pytestmark = pytest.mark.live_llm


# Fixture path.
FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "intent_cases.jsonl"


# Optional JSONL cache path for live runs.
OUT_PATH = os.getenv("PHASE30_LIVE_OUT")
# Steady delay between fresh calls to avoid the free tier rate limit.
LIVE_DELAY = float(os.getenv("PHASE30_LIVE_DELAY", "4.5"))
# Wait time after a 429 response.
RATE_LIMIT_SLEEP = float(os.getenv("PHASE30_LIVE_429_SLEEP", "65"))


# Load fixture cases.
def _load_cases():
    # Read non-empty JSON lines.
    return [
        json.loads(line)
        for line in FIXTURE_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


# Build a comparable label counter.
def _signature(issues):
    # Count each intent and kind pair.
    counter = Counter()
    # Loop over issues.
    for issue in issues:
        # Default old rows to real_issue.
        intent = issue.get("intent") or "real_issue"
        # Only social intents compare smalltalk_kind.
        kind = None
        # Read social kind.
        if intent in {"smalltalk", "thanks"}:
            # Normalize missing thanks kind to thanks.
            kind = issue.get("smalltalk_kind") or ("thanks" if intent == "thanks" else "other")
        # Add one count.
        counter[(intent, kind)] += 1
    # Return the counter.
    return counter


# Load cached live rows when a cache path is set.
def _load_cache():
    # Empty cache by default.
    cache = {}
    # Read the file when present.
    if OUT_PATH and Path(OUT_PATH).exists():
        # Read each line.
        for line in Path(OUT_PATH).read_text(encoding="utf-8").splitlines():
            # Skip blank lines.
            if not line.strip():
                # Next line.
                continue
            # Parse one row.
            row = json.loads(line)
            # Index by case and run.
            cache[f"{row['case_id']}:{row['run']}"] = row
    # Return the cache.
    return cache


# Save one live row when a cache path is set.
def _save_row(row):
    # Skip when no cache path.
    if not OUT_PATH:
        # Nothing to save.
        return
    # Append one JSON line.
    with open(OUT_PATH, "a", encoding="utf-8") as handle:
        # Write the row.
        handle.write(json.dumps(row) + "\n")
        # Flush immediately for resume safety.
        handle.flush()


# Run all fixture tickets through live triage three times.
@pytest.mark.asyncio
async def test_live_triage_intent_accuracy():
    # Load cases.
    cases = _load_cases()
    # Load cached rows.
    cache = _load_cache()
    # Build the live triage model.
    triage_llm = model.with_structured_output(TriageAgentSchema)
    # Store all run rows.
    rows = []
    # Run each case three times.
    for case in cases:
        # Run three repeats.
        for run in range(3):
            # Read cache key.
            key = f"{case['id']}:{run}"
            # Use cached row when present.
            if key in cache:
                # Append cached row.
                rows.append(cache[key])
                # Next run.
                continue
            # Build the triage prompt.
            prompt = generate_triage_agent_prompt(
                case["ticket_text"],
                categories=["billing", "account", "technical", "integration", "usage", "feature_request", "security", "performance", "other"],
                scope_description=case.get("tenant_scope_description"),
            )
            # Call the live model with retries on quota errors.
            response = None
            # Try up to six times.
            for attempt in range(6):
                # Try one live call.
                try:
                    # Call the live model.
                    response = await rate_limited_ainvoke(triage_llm, prompt)
                    # Stop after success.
                    break
                # Handle quota errors by waiting.
                except Exception as exc:
                    # Read the error text.
                    message = str(exc).lower()
                    # Retry only on rate or quota errors.
                    if "429" in message or "rate-limited" in message or "resource_exhausted" in message or "quota" in message:
                        # Wait for the quota window.
                        await asyncio.sleep(RATE_LIMIT_SLEEP)
                        # Next try.
                        continue
                    # Re raise other errors.
                    raise
            # Fail when all retries fail.
            if response is None:
                # Raise a clear error.
                raise RuntimeError(f"Live triage failed for {case['id']} run {run}")
            # Pace fresh calls below the free tier limit.
            await asyncio.sleep(LIVE_DELAY)
            # Convert raw issues to dicts.
            raw_issues = [issue.model_dump() for issue in response.issues]
            # Build tenant config for the guard.
            cfg = TenantConfig(
                scope_description=case.get("tenant_scope_description"),
                extra_business_words=[],
            )
            # Apply the guard to every issue.
            guarded_issues = [apply_intent_guard(issue, cfg) for issue in raw_issues]
            # Build a compact row.
            row = {
                "case_id": case["id"],
                "run": run,
                "bucket": case["tags"][0],
                "expected_issues": case["expected_issues"],
                "raw_issues": raw_issues,
                "guarded_issues": guarded_issues,
            }
            # Save the row.
            _save_row(row)
            # Keep in memory.
            rows.append(row)

    # Build per bucket totals.
    buckets = ["real_issue", "smalltalk", "thanks", "mixed", "unclear", "out_of_scope"]
    # Prepare summary dict.
    summary = {
        "total_cases": len(cases),
        "runs_per_case": 3,
        "total_runs": len(rows),
        "by_intent": {},
        "real_issue_raw_smalltalk_labels": 0,
        "real_issue_raw_non_real_labels": 0,
        "real_issue_after_guard_smalltalk_labels": 0,
        "real_issue_wrong_before_guard": 0,
        "real_issue_wrong_after_guard": 0,
    }
    # Loop over each bucket.
    for bucket in buckets:
        # Select rows for this bucket.
        bucket_rows = [row for row in rows if row["bucket"] == bucket]
        # Counters for this bucket.
        correct = 0
        correct_after = 0
        demoted = 0
        # Loop over rows.
        for row in bucket_rows:
            # Compare raw labels to expected labels.
            if _signature(row["raw_issues"]) == _signature(row["expected_issues"]):
                # Count correct.
                correct += 1
            # Compare guarded labels to expected labels.
            if _signature(row["guarded_issues"]) == _signature(row["expected_issues"]):
                # Count correct after guard.
                correct_after += 1
            # Count issues demoted by the guard.
            for raw, guarded in zip(row["raw_issues"], row["guarded_issues"]):
                # Read raw intent.
                raw_intent = raw.get("intent") or "real_issue"
                # Read guarded intent.
                guarded_intent = guarded.get("intent") or "real_issue"
                # Count demotions.
                if raw_intent in {"smalltalk", "thanks", "out_of_scope"} and guarded_intent == "real_issue":
                    # Add one.
                    demoted += 1
            # Track real issue specific numbers.
            if bucket == "real_issue":
                # Count raw smalltalk labels.
                summary["real_issue_raw_smalltalk_labels"] += sum(
                    1 for raw in row["raw_issues"] if (raw.get("intent") or "real_issue") == "smalltalk"
                )
                # Count raw non real labels.
                summary["real_issue_raw_non_real_labels"] += sum(
                    1 for raw in row["raw_issues"] if (raw.get("intent") or "real_issue") != "real_issue"
                )
                # Count guarded smalltalk labels.
                summary["real_issue_after_guard_smalltalk_labels"] += sum(
                    1 for guarded in row["guarded_issues"] if (guarded.get("intent") or "real_issue") == "smalltalk"
                )
                # Count wrong before guard.
                if _signature(row["raw_issues"]) != _signature(row["expected_issues"]):
                    # Add one.
                    summary["real_issue_wrong_before_guard"] += 1
                # Count wrong after guard.
                if _signature(row["guarded_issues"]) != _signature(row["expected_issues"]):
                    # Add one.
                    summary["real_issue_wrong_after_guard"] += 1
        # Store bucket result.
        summary["by_intent"][bucket] = {
            "tickets": len({row["case_id"] for row in bucket_rows}),
            "runs": len(bucket_rows),
            "correct": correct,
            "wrong": len(bucket_rows) - correct,
            "demoted_by_guard": demoted,
            "correct_after_guard": correct_after,
            "wrong_after_guard": len(bucket_rows) - correct_after,
        }
    # Print a JSON summary for the report.
    print("\nPHASE30_LIVE_SUMMARY " + json.dumps(summary, sort_keys=True))
    # Save the summary next to the cache when configured.
    if OUT_PATH:
        # Build summary path.
        summary_path = str(OUT_PATH).replace(".jsonl", "_summary.json")
        # Write summary JSON.
        Path(summary_path).write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")
    # Real issue tickets must have zero smalltalk labels after the guard.
    assert summary["real_issue_after_guard_smalltalk_labels"] == 0
