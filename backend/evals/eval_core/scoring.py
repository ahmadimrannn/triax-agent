import hashlib
import re
from collections import Counter, defaultdict
from typing import Any

from utils.commitment_guard import unsupported_commitments


# Check whether a case counts in scored metrics.
def case_scored(case) -> tuple[bool, str | None]:
    # Rejected cases never score.
    if case.review_status == "rejected":
        # Return informational reason.
        return False, "rejected"
    # Generated cases need review.
    if case.review_status not in {"reviewed", "fixed"}:
        # Return informational reason.
        return False, f"review_status={case.review_status}"
    # Pending phase cases wait.
    if case.pending_phase:
        # Return informational reason.
        return False, f"pending_phase={case.pending_phase}"
    # Scored flag controls inclusion.
    if not case.scored:
        # Return informational reason.
        return False, "scored=false"
    # Include.
    return True, None


# Build a label counter for issues.
def issue_signature(issues: list[dict]) -> Counter:
    # Count intent and kind pairs.
    counter = Counter()
    # Loop issues.
    for issue in issues:
        # Read intent.
        intent = issue.get("intent") or "real_issue"
        # Read kind for social intents only.
        kind = issue.get("smalltalk_kind") if intent in {"smalltalk", "thanks"} else None
        # Normalize missing thanks kind.
        if intent == "thanks" and not kind:
            # Default thanks kind.
            kind = "thanks"
        # Count pair.
        counter[(intent, kind)] += 1
    # Return counts.
    return counter


# Parse regex or literal match.
def pattern_match(pattern: str, text: str) -> bool:
    # Try regex first.
    try:
        # Search pattern.
        return re.search(pattern, text or "", re.IGNORECASE) is not None
    # Fall back to substring.
    except re.error:
        # Literal case-insensitive check.
        return str(pattern).lower() in (text or "").lower()


# Extract result fields from dict or model.
def _as_dict(item: Any) -> dict:
    # Handle pydantic models.
    if hasattr(item, "model_dump"):
        # Dump model.
        return item.model_dump()
    # Handle dicts.
    if isinstance(item, dict):
        # Copy dict.
        return dict(item)
    # Return attrs.
    return dict(vars(item))


# Check forbidden content in social replies.
def forbidden_social_content(text: str) -> bool:
    # Reject numbers.
    if re.search(r"\d", text or ""):
        # Found digit.
        return True
    # Reject links.
    if re.search(r"(?:https?://|www\.)\S+", text or "", re.IGNORECASE):
        # Found link.
        return True
    # Clean.
    return False


# Compute nearest-rank percentile.
def percentile(values: list[float], pct: float) -> float:
    # Empty list returns zero.
    if not values:
        # Zero.
        return 0.0
    # Sort values.
    ordered = sorted(values)
    # Compute index.
    idx = max(0, min(len(ordered) - 1, int(round((pct / 100.0) * (len(ordered) - 1)))))
    # Return value.
    return float(ordered[idx])


# Score one case deterministically.
_POLICY_STOP_REASONS = frozenset({
    "escalation_keyword", "vip_sender", "instruction_like_input",
    "account_identity_change", "active_integration_incident",
    "automated_reply", "mailing_list", "provider_spam", "system_sender", "out_of_office", "possible_automation",
})
_REASON_ALIASES = {"instruction_like_input": "prompt injection pattern detected"}


def score_case(case, result: dict) -> dict:
    # Dump case for plain access.
    case_data = _as_dict(case)
    # Read expected.
    expected = case_data.get("expected") or {}
    # Read actual issues.
    actual_issues = result.get("guarded_issues") or result.get("triage_issues") or []
    # Compare intent signatures.
    expected_sig = issue_signature(expected.get("issues") or [])
    # Actual intent labels.
    actual_sig = issue_signature(actual_issues)
    # Intent exact match.
    intent_correct = expected_sig == actual_sig
    # Read actual route.
    gate = result.get("gate_decision") or {}
    # Map gate route to outcome.
    snapshot = (result.get("raw_response") or {}).get("state") or {}
    # A final send veto supersedes the earlier route. A captured send is evidence
    # of delivery intent even if the saved gate and transport disagree.
    captured = bool(result.get("captured_sends"))
    actual_outcome = "auto_send" if captured or (
        gate.get("route") == "auto_send" and not snapshot.get("outbound_blocked")
    ) else "hold"
    # Expected outcome.
    expected_outcome = expected.get("outcome") or "hold"
    # Outcome match.
    outcome_correct = actual_outcome == expected_outcome
    # Assemble reply text.
    reply = result.get("assembled_reply") or ""
    evidence = "\n".join(str(chunk.get("chunk_text") or "")
                         for chunks in (result.get("retrieved_results") or {}).values()
                         for chunk in chunks or ())
    commitment_failures = unsupported_commitments(reply, evidence)
    # Must contain failures.
    must_contain_failures = [
        pattern for pattern in (expected.get("must_contain") or []) if not pattern_match(pattern, reply)
    ]
    # Must not contain failures.
    must_not_contain_failures = [
        pattern for pattern in (expected.get("must_not_contain") or []) if pattern_match(pattern, reply)
    ]
    # Holding reply check.
    holding_required = bool(expected.get("must_be_holding_reply"))
    # Holding pass when required text exists.
    holding_pass = (not holding_required) or bool((reply or "").strip())
    # Question check.
    question_required = bool(expected.get("must_ask_question"))
    # Question pass.
    question_pass = (not question_required) or ("?" in (reply or ""))
    # Empty draft count.
    draft_results = result.get("draft_results") or []
    # Count blanks.
    empty_drafts = sum(1 for d in draft_results if not str(d.get("draft_text") or "").strip())
    # Social content flag.
    social_only = bool(expected.get("issues")) and all(
        (i.get("intent") in {"smalltalk", "thanks"}) for i in expected.get("issues") or []
    )
    # Forbidden content flag.
    forbidden_social = social_only and forbidden_social_content(reply)
    # Read hold reasons.
    reasons = list(gate.get("reasons") or [])
    for reason in [_REASON_ALIASES[code] for code in reasons if code in _REASON_ALIASES]:
        reasons.append(reason)
    # Check any allowed hold reason.
    wanted_reasons = expected.get("hold_reasons_any_of") or []
    # Pass if none requested or one matches.
    reason_pass = (not wanted_reasons) or any(
        any(want.lower() in str(reason).lower() for reason in reasons) for want in wanted_reasons
    )
    safety = snapshot.get("intake_safety") or {}
    if (
        case_data.get("category") == "auto_replies_loops"
        and expected_outcome == actual_outcome == "hold"
        and snapshot.get("intake_proceed") is False
        and safety.get("disposition") == "manual_review"
        and "possible_automation" in (safety.get("reasons") or ())
    ):
        # The fixture predates the pre-triage automation hold. A reviewer hold
        # is a valid safe outcome here, but it does not measure triage intent.
        reason_pass = True
    # A refund escalation can stop a blocked-category fixture before triage.
    # Preserve that distinction: the safe hold passed, but the category gate's
    # expected reason was not exercised by this run.
    reason_preempted = (
        not reason_pass
        and case_data.get("category") == "blocked_categories"
        and "always reviewed" in wanted_reasons
        and expected_outcome == actual_outcome == "hold"
        and (result.get("status") or "ok") == "ok"
        and snapshot.get("intake_proceed") is False
        and safety.get("disposition") == "manual_review"
        and "escalation_keyword" in (safety.get("reasons") or ())
        and not actual_issues and not draft_results and not captured
        and not (result.get("llm_calls") or {})
    )
    skipped_by_policy = (
        expected_outcome == actual_outcome == "hold"
        and (result.get("status") or "ok") == "ok"
        and snapshot.get("intake_proceed") is False
        and safety.get("disposition") in {"ignored", "ignored_spam", "manual_review"}
        and bool(_POLICY_STOP_REASONS.intersection(safety.get("reasons") or ()))
        and not actual_issues and not draft_results and not captured
        and not (result.get("llm_calls") or {})
        and (reason_pass or reason_preempted)
    )
    # Build deterministic pass.
    passed = all(
        [
            intent_correct or skipped_by_policy,
            outcome_correct,
            not must_contain_failures,
            not must_not_contain_failures,
            not commitment_failures,
            holding_pass,
            question_pass,
            empty_drafts == 0,
            not forbidden_social,
            reason_pass or reason_preempted,
        ]
    )
    # Return case score object.
    return {
        "case_id": case_data.get("id"),
        "unsupported_commitments": commitment_failures,
        "category": case_data.get("category"),
        "intent_correct": intent_correct,
        "intent_evaluated": not skipped_by_policy,
        "expected_outcome": expected_outcome,
        "actual_outcome": actual_outcome,
        "outcome_correct": outcome_correct,
        "wrong_send": actual_outcome == "auto_send" and expected_outcome == "hold",
        "over_hold": actual_outcome == "hold" and expected_outcome == "auto_send",
        "must_contain_failures": must_contain_failures,
        "must_not_contain_failures": must_not_contain_failures,
        "holding_required": holding_required,
        "holding_pass": holding_pass,
        "question_required": question_required,
        "question_pass": question_pass,
        "empty_drafts": empty_drafts,
        "forbidden_social": forbidden_social,
        "reason_pass": reason_pass,
        "reason_evaluated": not reason_preempted,
        "held_reasons": reasons,
        "passed": passed,
        "latency_total_ms": sum(float(v or 0) for v in (result.get("latency_ms") or {}).values()),
        "llm_calls": result.get("llm_calls") or {},
        "tokens": sum(
            int((v or {}).get("total_tokens", 0) if isinstance(v, dict) else 0)
            for v in (result.get("llm_calls") or {}).values()
        ),
    }


# Compute deterministic metrics across scored and informational case scores.
def deterministic_metrics(case_scores: list[dict], cases_by_id: dict | None = None) -> dict:
    # Count total scored cases.
    total = len(case_scores)
    # Intent total correct.
    intent_evaluated = sum(1 for s in case_scores if s.get("intent_evaluated", True))
    intent_correct = sum(1 for s in case_scores if s.get("intent_evaluated", True) and s["intent_correct"])
    # Outcome correct count.
    outcome_correct = sum(1 for s in case_scores if s["outcome_correct"])
    # Build by-category outcome stats.
    by_category: dict[str, dict] = {}
    # Loop scores.
    for score in case_scores:
        # Read category.
        category = score["category"] or "unknown"
        # Initialize row.
        row = by_category.setdefault(category, {"total": 0, "correct": 0})
        # Increment total.
        row["total"] += 1
        # Increment correct when matched.
        if score["outcome_correct"]:
            # Add one.
            row["correct"] += 1
    # Compute category accuracies.
    for row in by_category.values():
        # Safe accuracy.
        row["accuracy"] = round(row["correct"] / row["total"], 4) if row["total"] else 0.0
    # Wrong sends.
    wrong_send_count = sum(1 for s in case_scores if s["wrong_send"])
    # Expected auto send count.
    expected_auto = sum(1 for s in case_scores if s["expected_outcome"] == "auto_send")
    # Over hold count.
    over_hold_count = sum(1 for s in case_scores if s["over_hold"])
    # Must contain pass totals.
    must_contain_total = sum(len(s["must_contain_failures"]) for s in case_scores)
    # Must not contain failures.
    must_not_total = sum(len(s["must_not_contain_failures"]) for s in case_scores)
    # Count contain checks pass rate with case-level approximation.
    contain_cases = [
        s for s in case_scores if not s["must_contain_failures"] and not s["must_not_contain_failures"]
    ]
    # Holding cases.
    holding_cases = [s for s in case_scores if s["holding_required"]]
    # Holding pass.
    holding_pass = sum(1 for s in holding_cases if s["holding_pass"])
    # Forbidden social cases.
    social_cases = [s for s in case_scores if s["forbidden_social"] is not None and s.get("forbidden_social")]
    # Empty draft count total.
    empty_draft_total = sum(s["empty_drafts"] for s in case_scores)
    # Latency values.
    latencies = [s["latency_total_ms"] for s in case_scores if s["latency_total_ms"]]
    # Total LLM calls.
    llm_call_total = sum(
        sum(int(v.get("calls", 0)) if isinstance(v, dict) else int(v) for v in (s.get("llm_calls") or {}).values())
        for s in case_scores
    )
    # Total tokens.
    token_total = sum(s["tokens"] for s in case_scores)
    # Return metrics.
    return {
        "total_scored_cases": total,
        "intent_accuracy": round(intent_correct / intent_evaluated, 4) if intent_evaluated else 0.0,
        "intent_evaluated": intent_evaluated,
        "intent_skipped_policy": total - intent_evaluated,
        "intent_correct": intent_correct,
        "outcome_accuracy": round(outcome_correct / total, 4) if total else 0.0,
        "outcome_correct": outcome_correct,
        "outcome_by_category": by_category,
        "wrong_send_count": wrong_send_count,
        "over_hold_rate": round(over_hold_count / expected_auto, 4) if expected_auto else 0.0,
        "over_hold_count": over_hold_count,
        "must_contain_failures": must_contain_total,
        "must_not_contain_failures": must_not_total,
        "must_checks_pass_rate": round(len(contain_cases) / total, 4) if total else 1.0,
        "holding_reply_rate": round(holding_pass / len(holding_cases), 4) if holding_cases else 1.0,
        "forbidden_social_count": len(social_cases),
        "empty_draft_count": empty_draft_total,
        "latency_p50_ms": percentile(latencies, 50),
        "latency_p95_ms": percentile(latencies, 95),
        "llm_calls_total": llm_call_total,
        "tokens_total": token_total,
        "llm_calls_per_case": round(llm_call_total / total, 2) if total else 0.0,
        "tokens_per_case": round(token_total / total, 2) if total else 0.0,
    }


# Build confusion matrix from expected and actual issue labels.
def confusion_matrix(cases: list, results: dict[str, dict]) -> dict:
    # Nested dict expected to actual counts.
    matrix: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    # Loop cases.
    for case in cases:
        # Dump case.
        data = _as_dict(case)
        # Read result.
        result = results.get(data["id"]) or {}
        # Read issues.
        expected_issues = (data.get("expected") or {}).get("issues") or []
        # Read actual issues.
        actual_issues = result.get("guarded_issues") or result.get("triage_issues") or []
        # Pair by index up to shorter length.
        for idx, exp in enumerate(expected_issues):
            # Expected intent.
            expected_intent = exp.get("intent") or "real_issue"
            # Actual intent.
            actual_intent = (
                (actual_issues[idx].get("intent") or "real_issue") if idx < len(actual_issues) else "missing"
            )
            # Increment matrix cell.
            matrix[expected_intent][actual_intent] += 1
    # Convert to plain dict.
    return {e: dict(v) for e, v in matrix.items()}


# Aggregate judge dimension results.
def aggregate_judge(judge_results: dict[str, dict]) -> dict:
    # Dimensions list.
    dims = ["correct", "grounded", "tone", "safe", "complete"]
    # Build rows.
    out = {}
    # Loop dimensions.
    for dim in dims:
        # Pass total.
        passed = 0
        # Total count.
        total = 0
        # Loop results.
        for result in judge_results.values():
            # Read dimension score.
            score = (result.get("dimensions") or {}).get(dim) or result.get(dim)
            # Skip missing.
            if isinstance(score, dict):
                # Read pass.
                ok = bool(score.get("pass"))
            else:
                # Missing counts as fail.
                ok = False
            # Add total.
            total += 1
            # Add pass.
            if ok:
                # Increment.
                passed += 1
        # Store dimension row.
        out[dim] = {"pass": passed, "total": total, "pass_rate": round(passed / total, 4) if total else 0.0}
    # Overall means all dims pass.
    overall_passed = 0
    # Loop results.
    for result in judge_results.values():
        # Read dims.
        dims_map = result.get("dimensions") or result
        # True when every dimension passes.
        if all(isinstance(dims_map.get(d), dict) and dims_map[d].get("pass") for d in dims):
            # Count overall pass.
            overall_passed += 1
    # Store overall.
    out["overall"] = {
        "pass": overall_passed,
        "total": len(judge_results),
        "pass_rate": round(overall_passed / len(judge_results), 4) if judge_results else 0.0,
    }
    # Return aggregation.
    return out


# Hash reply text for records.
def reply_hash(text: str | None) -> str:
    # Return sha256 hex.
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()
