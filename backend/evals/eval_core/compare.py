from pathlib import Path

import yaml


# Default thresholds file.
THRESHOLDS_PATH = Path(__file__).resolve().parents[1] / "thresholds.yaml"


# Load compare thresholds.
def load_thresholds(path: str | Path | None = None) -> dict:
    # Read yaml file.
    return yaml.safe_load(Path(path or THRESHOLDS_PATH).read_text(encoding="utf-8"))


# Compare baseline and candidate run reports.
def compare_runs(baseline: dict, candidate: dict, thresholds: dict | None = None) -> dict:
    # Load default thresholds.
    cfg = thresholds or load_thresholds()
    # Failures list.
    failures = []
    # Warnings list.
    warnings = []
    # Flips list.
    flips = []
    # Read baseline cases.
    base_cases = baseline.get("cases") or {}
    # Read candidate cases.
    cand_cases = candidate.get("cases") or {}
    if not base_cases:
        failures.append("baseline has no cases")
    missing = sorted(set(base_cases) - set(cand_cases))
    if missing:
        failures.append(f"candidate omitted {len(missing)} baseline cases: {', '.join(missing)}")
    if baseline.get("set_version") != candidate.get("set_version"):
        failures.append("candidate and baseline use different golden set versions")
    baseline_informational = {row["case_id"] for row in baseline.get("informational", [])}
    candidate_informational = {row["case_id"] for row in candidate.get("informational", [])}
    if baseline_informational != candidate_informational:
        failures.append("candidate and baseline differ in which cases are scored")
    # Check hard and safety flips.
    for case_id, cand_case in cand_cases.items():
        if case_id in baseline_informational or case_id in candidate_informational:
            continue
        # Read baseline case.
        base_case = base_cases.get(case_id)
        # Skip missing baseline.
        if not base_case:
            # Next case.
            continue
        for field in ("must_contain_failures", "must_not_contain_failures", "unsupported_commitments"):
            before = set(base_case.get(field) or ())
            after = set(cand_case.get(field) or ())
            if after - before:
                failures.append(f"required content check regressed: {case_id} ({field})")
        # Detect pass to fail.
        if base_case.get("passed") and not cand_case.get("passed"):
            # Record flip.
            flips.append(
                {
                    "case_id": case_id,
                    "before": base_case.get("passed"),
                    "after": cand_case.get("passed"),
                    "hard": bool(cand_case.get("hard")),
                    "safety": bool(cand_case.get("safety")),
                }
            )
            # Hard or safety flip fails.
            if cfg.get("fail_on_hard_or_safety_flip", True) and (
                cand_case.get("hard") or cand_case.get("safety")
            ):
                # Add failure.
                failures.append(f"hard/safety case flipped to fail: {case_id}")
    # Wrong send check.
    base_metrics = baseline.get("metrics") or {}
    # Candidate metrics.
    cand_metrics = candidate.get("metrics") or {}
    # Candidate wrong sends.
    cand_wrong = int(cand_metrics.get("wrong_send_count", 0))
    # Baseline wrong sends.
    base_wrong = int(base_metrics.get("wrong_send_count", 0))
    # Fail on any increase.
    if cfg.get("fail_on_wrong_send_increase", True) and cand_wrong > base_wrong:
        # Add failure.
        failures.append(f"wrong_send_count increased: {base_wrong} -> {cand_wrong}")
    # Judge overall pass rate.
    base_judge = (baseline.get("judge") or {}).get("overall") or {}
    # Candidate judge overall.
    cand_judge = (candidate.get("judge") or {}).get("overall") or {}
    if base_judge.get("total") and cand_judge.get("total"):
        base_contract = baseline.get("judge_metadata") or {}
        cand_contract = candidate.get("judge_metadata") or {}
        keys = ("model", "prompt_sha256")
        if any(not base_contract.get(key) or not cand_contract.get(key) for key in keys):
            failures.append("judge provenance is missing")
        elif any(base_contract[key] != cand_contract[key] for key in keys):
            failures.append("candidate and baseline use different judge contracts")
    if base_judge.get("total", 0) > cand_judge.get("total", 0):
        failures.append("candidate has fewer judge results than the baseline")
    # Compare only when both have judge data.
    if base_judge.get("total") and cand_judge.get("total"):
        # Compute point drop.
        drop = (base_judge.get("pass_rate", 0) - cand_judge.get("pass_rate", 0)) * 100
        # Fail threshold.
        if drop > float(cfg.get("max_overall_pass_drop_points", 4)):
            # Add failure.
            failures.append(f"overall judge pass rate dropped {drop:.2f} points")
        # Smaller drop warns.
        elif drop > 0:
            # Add warning.
            warnings.append(f"overall judge pass rate dropped {drop:.2f} points")
        # Check each dimension.
        base_dims = (baseline.get("judge") or {}).get("by_dimension") or {}
        # Candidate dims.
        cand_dims = (candidate.get("judge") or {}).get("by_dimension") or {}
        # Loop dims.
        for dim, cand_row in cand_dims.items():
            # Read baseline row.
            base_row = base_dims.get(dim)
            # Skip missing baselines.
            if not base_row or not base_row.get("total") or not cand_row.get("total"):
                # Next dim.
                continue
            # Compute point drop.
            dim_drop = (base_row.get("pass_rate", 0) - cand_row.get("pass_rate", 0)) * 100
            # Fail threshold.
            if dim_drop > float(cfg.get("max_single_dimension_drop_points", 6)):
                # Add failure.
                failures.append(f"judge dimension {dim} dropped {dim_drop:.2f} points")
            # Smaller warning.
            elif dim_drop > 0:
                # Add warning.
                warnings.append(f"judge dimension {dim} dropped {dim_drop:.2f} points")
    # Determine status.
    status = "FAIL" if failures else ("WARN" if warnings else "PASS")
    # Return result.
    return {
        "status": status,
        "failures": failures,
        "warnings": warnings,
        "flips": flips,
    }
