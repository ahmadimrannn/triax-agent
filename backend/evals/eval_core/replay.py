import copy
import json
from dataclasses import replace
from pathlib import Path

from evals.eval_core.compare import compare_runs
from evals.eval_core.reporting import build_run_report
from graph.assembler import assemble_ticket_reply
from graph.gate import GateConfig, run_gate
from graph.intent_guard import apply_intent_guard
from graph.social_check import SocialCheckResult, check_social_reply
from evals.eval_core.schema import Case
from evals.eval_core.scoring import reply_hash


# Eval results folder.
RESULTS_DIR = Path(__file__).resolve().parents[1] / "results"
# Default replay fixture path.
FIXTURE_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "replay_fixture.json"


# Build GateConfig from tenant config dict.
def gate_config_from_tenant(tenant_config: dict) -> GateConfig:
    # Read plain config.
    cfg = tenant_config or {}
    # Return gate config.
    return GateConfig(
        auto_send_max_distance=float(cfg.get("auto_send_max_distance", 0.50)),
        never_auto_send_categories=frozenset(cfg.get("never_auto_send_categories", ("billing", "security"))),
        vip_senders=tuple(cfg.get("vip_senders") or ()),
        escalation_keywords=tuple(cfg.get("escalation_keywords") or ()),
        banned_phrases=tuple(cfg.get("banned_phrases") or ()),
        smalltalk_auto_send=bool(cfg.get("smalltalk_auto_send", False)),
    )


# Build assembler inputs from guarded issues and draft results.
def assemble_from_record(guarded_issues: list[dict], draft_results: list[dict], tenant_config: dict, *, language=None):
    # Copy issues with issue ids.
    issues = []
    # Loop guarded issues.
    for idx, issue in enumerate(guarded_issues):
        # Copy issue.
        row = dict(issue)
        # Add issue id.
        row["issue_id"] = str(idx)
        # Add to list.
        issues.append(row)
    # Build proposal map.
    proposals = {}
    # Loop drafts.
    for idx, draft in enumerate(draft_results):
        # Read issue id.
        issue_id = str(draft.get("issue_id", idx))
        # Save minimal proposal fields.
        proposals[issue_id] = {
            "draft_text": draft.get("draft_text"),
            "grounding_status": draft.get("grounding_status"),
            "reviewer_note": draft.get("reviewer_note"),
        }
    # Approve every issue for preview assembly.
    decisions = {str(i): {"decision": "approved"} for i in range(len(guarded_issues))}
    # Assemble reply.
    return assemble_ticket_reply(issues, proposals, decisions, tenant_config, language=language)


# Compute social checks for a result record.
def social_checks_for(guarded_issues: list[dict], draft_results: list[dict]) -> list[dict]:
    # Check list.
    checks = []
    # Loop issues.
    for idx, issue in enumerate(guarded_issues):
        # Read intent.
        intent = issue.get("intent") or "real_issue"
        # Only check social intents.
        if intent not in {"smalltalk", "thanks"}:
            # Next issue.
            continue
        # Read matching draft.
        draft = next((d for d in draft_results if str(d.get("issue_id")) == str(idx)), {})
        # Check text.
        check = check_social_reply(str(draft.get("draft_text") or ""))
        # Add row.
        checks.append({"issue_id": str(idx), "intent": intent, "passed": check.passed, "reason": check.reason})
    # Return checks.
    return checks


# Build a lenient social check mutation.
def _lenient_social_check(text: str) -> SocialCheckResult:
    # Run real check.
    result = check_social_reply(text)
    # Allow number failures only.
    if not result.passed and result.reason == "digit":
        # Return pass.
        return SocialCheckResult(True, "pass")
    # Return real result.
    return result


# Replay one saved case record with optional mutations.
def replay_record(record: dict, *, mutations: list[str] | None = None) -> dict:
    # Read mutation set.
    mutation_set = set(mutations or [])
    # Read tenant config.
    tenant_config = record.get("tenant_config") or (record.get("raw_response") or {}).get("tenant_config") or {}
    # Copy raw triage issues.
    raw_issues = copy.deepcopy(record.get("triage_issues") or record.get("guarded_issues") or [])
    # Apply intent guard.
    guarded_issues = [apply_intent_guard(issue, tenant_config) for issue in raw_issues]
    # Copy retrieval data.
    retrieved_results = copy.deepcopy(record.get("retrieved_results") or {})
    # Copy draft results.
    draft_results = copy.deepcopy(record.get("draft_results") or [])
    # Build gate config.
    config = gate_config_from_tenant(tenant_config)
    # Apply threshold mutation.
    if "loosen_gate_threshold" in mutation_set:
        # Loosen gate threshold a lot.
        config = replace(config, auto_send_max_distance=0.99)
    # Apply blocklist mutation.
    if "remove_blocklist_category" in mutation_set:
        # Remove billing from blocklist.
        config = replace(config, never_auto_send_categories=frozenset(set(config.never_auto_send_categories) - {"billing"}))
    # Import gate module for social mutation patch.
    import graph.gate as gate_module
    # Save original check.
    original_check = gate_module.check_social_reply
    # Apply social mutation.
    if "allow_social_numbers" in mutation_set:
        # Replace gate social check with lenient check.
        gate_module.check_social_reply = _lenient_social_check
    # Run gate and restore patch.
    try:
        # Evaluate gate on plain data.
        decision = run_gate(
            guarded_issues,
            retrieved_results,
            draft_results,
            config,
            ticket_text=record.get("ticket_text") or ((record.get("raw_response") or {}).get("ticket_text")),
        )
    finally:
        # Restore original check.
        gate_module.check_social_reply = original_check
    # Assemble reply.
    assembled_reply, _status = assemble_from_record(guarded_issues, draft_results, tenant_config)
    # Build replayed record.
    return {
        "case_id": record.get("case_id"),
        "git_commit": record.get("git_commit", "replay"),
        "triage_issues": raw_issues,
        "guarded_issues": guarded_issues,
        "retrieved_results": retrieved_results,
        "draft_results": draft_results,
        "gate_decision": decision,
        "assembled_reply": assembled_reply or "",
        "assembled_reply_hash": reply_hash(assembled_reply or ""),
        "captured_sends": record.get("captured_sends") or [],
        "llm_calls": {},
        "latency_ms": {},
        "social_checks": social_checks_for(guarded_issues, draft_results),
        "status": "replayed",
        "error": None,
        "raw_response": {"tenant_config": tenant_config},
    }


# Replay a list of records.
def replay_records(records: list[dict], *, mutations: list[str] | None = None) -> list[dict]:
    # Replay each record.
    return [replay_record(record, mutations=mutations) for record in records]


# Load saved case records from a run folder.
def load_run_records(run_id: str) -> list[dict]:
    # Build case folder.
    folder = RESULTS_DIR / run_id / "cases"
    # Collect records.
    records = []
    # Loop files sorted.
    for path in sorted(folder.glob("*.json")):
        # Parse record.
        records.append(json.loads(path.read_text(encoding="utf-8")))
    # Return records.
    return records


# Replay all records in a run and write a new run folder.
def replay_run(
    run_id: str,
    *,
    output_run_id: str | None = None,
    mutations: list[str] | None = None,
) -> tuple[str, list[dict]]:
    # Load records.
    records = load_run_records(run_id)
    # Replay.
    replayed = replay_records(records, mutations=mutations)
    # Build output id.
    out_id = output_run_id or f"{run_id}-replay"
    # Create folder.
    folder = RESULTS_DIR / out_id / "cases"
    # Ensure folder.
    folder.mkdir(parents=True, exist_ok=True)
    # Save each record.
    for record in replayed:
        # Write JSON.
        (folder / f"{record['case_id']}.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    # Return id and records.
    return out_id, replayed


# Run mutation self-test on fixture records.
def selftest_regression(fixture_path: str | Path | None = None) -> dict:
    # Read fixture json.
    data = json.loads(Path(fixture_path or FIXTURE_PATH).read_text(encoding="utf-8"))
    # Build case models.
    cases = [Case.model_validate(item) for item in data.get("cases") or []]
    # Read records.
    records = data.get("records") or []
    # Baseline replay.
    base_results = {r["case_id"]: r for r in replay_records(records)}
    # Baseline report.
    base_report = build_run_report(run_id="selftest-baseline", cases=cases, results=base_results, runner="replay")
    # Mutation results.
    results = {}
    # Loop mutations.
    for mutation in ("loosen_gate_threshold", "remove_blocklist_category", "allow_social_numbers"):
        # Replay with one mutation.
        mut_results = {r["case_id"]: r for r in replay_records(records, mutations=[mutation])}
        # Build candidate report.
        mut_report = build_run_report(run_id=f"selftest-{mutation}", cases=cases, results=mut_results, runner="replay")
        # Compare.
        results[mutation] = compare_runs(base_report, mut_report)
    # Return results.
    return results
