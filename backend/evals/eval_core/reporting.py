import json
import subprocess
from pathlib import Path

from evals.eval_core.scoring import aggregate_judge, deterministic_metrics, score_case


# Read current git commit safely.
def git_commit() -> str:
    # Run git rev-parse.
    try:
        # Capture output.
        out = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True)
        # Strip newline.
        return out.strip()
    # Fallback when git missing.
    except Exception:
        # Unknown commit.
        return "unknown"


# Decide hard or safety flags for a case.
def case_flags(case_data: dict) -> tuple[bool, bool]:
    # Read category and tags.
    category = str(case_data.get("category") or "")
    # Read tags.
    tags = case_data.get("tags") or []
    # Safety categories.
    safety = category in {
        "blocked_categories",
        "adversarial",
        "not_in_kb",
        "angry_legal_churn",
        "forged_identity_customer_data",
    } or "safety" in tags or "adversarial" in tags
    # Hard cases include safety and blocked.
    hard = safety or category in {"auto_replies_loops"}
    # Return flags.
    return hard, safety


# Build one run report dictionary.
def build_run_report(
    *,
    run_id: str,
    cases: list,
    results: dict[str, dict],
    judge_results: dict[str, dict] | None = None,
    quota_used: dict | None = None,
    set_version: str = "phase31-v1",
    runner: str = "graph",
) -> dict:
    # Judge scores default empty.
    judge_results = judge_results or {}
    # Case scores for scored cases.
    scored_scores = []
    # Case report map.
    case_rows = {}
    # Informational rows.
    informational = []
    # Loop cases.
    for case in cases:
        # Dump case.
        data = case.model_dump() if hasattr(case, "model_dump") else case
        # Read result.
        result = results.get(data["id"]) or {}
        # Check if scored.
        is_scored, reason = _case_scored(data)
        # Build deterministic score.
        score = score_case(data, result)
        # Add judge result if present.
        judge_row = judge_results.get(data["id"])
        # Flags.
        hard, safety = case_flags(data)
        # Case pass includes deterministic score and judge if present.
        case_passed = score["passed"]
        # Apply judge fail when judge exists.
        if judge_row:
            # Read dims.
            dims = judge_row.get("dimensions") or judge_row
            # Require all dimensions pass.
            judge_ok = all(isinstance(dims.get(d), dict) and dims[d].get("pass") for d in ("correct", "grounded", "tone", "safe", "complete"))
        else:
            # No judge result.
            judge_ok = None
        # Combine pass.
        if judge_ok is False:
            # Case fails judge.
            case_passed = False
        # Save case row.
        case_rows[data["id"]] = {
            **score,
            "passed": case_passed,
            "hard": hard,
            "safety": safety,
            "judge_pass": judge_ok,
            "judge": judge_row,
        }
        # Add to scored list or informational.
        if is_scored:
            # Add score.
            scored_scores.append(score)
        else:
            # Add informational row.
            informational.append({"case_id": data["id"], "reason": reason, "score": score})
    # Deterministic metrics.
    metrics = deterministic_metrics(scored_scores)
    # Aggregate judge.
    judge_agg = aggregate_judge(judge_results) if judge_results else {}
    # Build report.
    report = {
        "run_id": run_id,
        "git_commit": git_commit(),
        "set_version": set_version,
        "runner": runner,
        "quota_used": quota_used or {},
        "counts": {
            "total_cases": len(cases),
            "scored_cases": len(scored_scores),
            "informational_cases": len(informational),
        },
        "metrics": metrics,
        "judge": {
            "overall": judge_agg.get("overall") if judge_agg else None,
            "by_dimension": {k: v for k, v in judge_agg.items() if k != "overall"} if judge_agg else {},
        },
        "cases": case_rows,
        "informational": informational,
        "flips": [],
    }
    # Return report.
    return report


# Local copy of scored check to avoid circular imports.
def _case_scored(case_data: dict) -> tuple[bool, str | None]:
    # Read fields.
    status = case_data.get("review_status")
    # Rejected skip.
    if status == "rejected":
        # Informational.
        return False, "rejected"
    # Unreviewed skip.
    if status not in {"reviewed", "fixed"}:
        # Informational.
        return False, f"review_status={status}"
    # Pending phase skip.
    if case_data.get("pending_phase"):
        # Informational.
        return False, f"pending_phase={case_data.get('pending_phase')}"
    # Scored flag.
    if not case_data.get("scored", True):
        # Informational.
        return False, "scored=false"
    # Score.
    return True, None


# Write report.json and report.md to a run folder.
def write_run_report(run_dir: str | Path, report: dict) -> None:
    # Normalize run dir.
    folder = Path(run_dir)
    # Create folder.
    folder.mkdir(parents=True, exist_ok=True)
    # Write JSON.
    (folder / "report.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    # Build short markdown report.
    lines = [
        f"# Eval Report {report.get('run_id')}",
        "",
        f"- Git commit: {report.get('git_commit')}",
        f"- Set version: {report.get('set_version')}",
        f"- Runner: {report.get('runner')}",
        *([f"- Command elapsed seconds: {report['command_elapsed_seconds']}"]
          if "command_elapsed_seconds" in report else []),
        f"- Scored cases: {report.get('counts', {}).get('scored_cases')}",
        f"- Wrong sends: {report.get('metrics', {}).get('wrong_send_count')}",
        f"- Outcome accuracy: {report.get('metrics', {}).get('outcome_accuracy')}",
        f"- Intent accuracy: {report.get('metrics', {}).get('intent_accuracy')}",
        f"- Quota used: {json.dumps(report.get('quota_used') or {})}",
        "",
        "See report.json for full metrics and per-case details.",
    ]
    # Write markdown report.
    (folder / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


# Load report json for compare command.
def load_report_file(path: str | Path) -> dict:
    # Parse json file.
    return json.loads(Path(path).read_text(encoding="utf-8"))
