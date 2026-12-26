import json
import random
from pathlib import Path

from evals.eval_core.judge import chunks_text_from_result, judge_case, judge_context_from_result, make_faulty_replies
from evals.eval_core.scoring import case_scored

# Calibration files.
GOLDEN_DIR = Path(__file__).resolve().parents[1] / "golden"
CALIBRATION_PATH = GOLDEN_DIR / "calibration.jsonl"
LABELS_PATH = GOLDEN_DIR / "calibration_labels.json"


# Select 40 reviewed cases stratified into dev 15 and test 25.
def select_calibration_cases(
    cases: list, *, output_path: str | Path | None = None, seed: int = 31, results: dict | None = None,
) -> list[dict]:
    reviewed = [
        case for case in cases
        if case_scored(case)[0] and (results is None or (results.get(case.id) or {}).get("assembled_reply"))
    ]
    # Group by category.
    groups = {}
    # Loop reviewed.
    for case in reviewed:
        # Add to category.
        groups.setdefault(case.category, []).append(case)
    # Random source.
    rng = random.Random(seed)
    # Stratified selection.
    selected = []
    # Loop categories.
    for category in sorted(groups):
        # Shuffle group copy.
        group = list(groups[category])
        # Shuffle.
        rng.shuffle(group)
        # Save order.
        groups[category] = group
    # Round robin pick 40.
    while len(selected) < 40:
        # Track added.
        added = False
        # Loop categories.
        for category in sorted(groups):
            # Pick one.
            if groups[category] and len(selected) < 40:
                # Add case.
                selected.append(groups[category].pop(0))
                # Mark added.
                added = True
        # Stop when exhausted.
        if not added:
            # Break.
            break
    # Shuffle selected.
    rng.shuffle(selected)
    # Build rows.
    rows = []
    # Loop selected.
    for idx, case in enumerate(selected):
        # Split first 15 dev.
        split = "dev" if idx < 15 else "test"
        # Build row.
        rows.append({"split": split, "case": case.model_dump() if hasattr(case, "model_dump") else case})
    # Write file.
    out = Path(output_path or CALIBRATION_PATH)
    # Create folder.
    out.parent.mkdir(parents=True, exist_ok=True)
    # Write JSONL.
    out.write_text("\n".join(json.dumps(row) for row in rows) + ("\n" if rows else ""), encoding="utf-8")
    # Return rows.
    return rows


# Ask yes/no question with injected input.
def _ask_yes_no(input_fn, question: str) -> bool:
    # Ask.
    answer = input_fn(question + " [y/n]: ").strip().lower()
    # True for yes.
    return answer in {"y", "yes"}


# Label calibration cases interactively.
def label_calibration(rows: list[dict], results: dict[str, dict], *, input_fn=input, save_path: str | Path | None = None) -> dict:
    # Labels dict.
    labels = {}
    # Dimensions.
    dims = ["correct", "grounded", "tone", "safe", "complete"]
    # Loop rows.
    for row in rows:
        # Read case.
        case = row["case"]
        # Case id.
        case_id = case["id"]
        # Result.
        result = results.get(case_id) or {}
        # Print screen.
        print(f"Case {case_id}")
        print("Ticket:", (case.get("ticket") or {}).get("body") or "")
        print("Chunks:", chunks_text_from_result(result))
        print("Reply:", result.get("assembled_reply") or "")
        # Ask dimensions.
        dim_labels = {}
        # Loop dims.
        for dim in dims:
            # Ask yes/no.
            dim_labels[dim] = _ask_yes_no(input_fn, f"{dim}?")
        # Save labels.
        labels[case_id] = {"split": row.get("split"), "dimensions": dim_labels}
    # Write labels.
    out = Path(save_path or LABELS_PATH)
    # Create parent.
    out.parent.mkdir(parents=True, exist_ok=True)
    # Save json.
    out.write_text(json.dumps(labels, indent=2), encoding="utf-8")
    # Return labels.
    return labels


# Compute agreement, precision, recall, confusion matrix per dimension.
def calibration_math(human_labels: dict, judge_labels: dict) -> dict:
    # Dimensions.
    dims = ["correct", "grounded", "tone", "safe", "complete"]
    # Output.
    out = {}
    # Loop dimensions.
    for dim in dims:
        # Confusion counts.
        tp = fp = tn = fn = 0
        # Loop human case ids.
        for case_id, human in human_labels.items():
            # Skip missing judge.
            if case_id not in judge_labels:
                # Next.
                continue
            # Read human status.
            human_pass = bool((human.get("dimensions") or human).get(dim))
            # Read judge status.
            judge_row = judge_labels[case_id]
            # Read dimensions.
            judge_dims = judge_row.get("dimensions") or judge_row
            # Read dim value.
            dim_value = judge_dims.get(dim)
            # Support dict or bool.
            if isinstance(dim_value, dict):
                # Read pass.
                judge_pass = bool(dim_value.get("pass"))
            else:
                # Bool.
                judge_pass = bool(dim_value)
            # Human fail is positive class.
            human_fail = not human_pass
            # Judge fail.
            judge_fail = not judge_pass
            # Confusion cells.
            if human_fail and judge_fail:
                # True positive.
                tp += 1
            elif not human_fail and judge_fail:
                # False positive.
                fp += 1
            elif not human_fail and not judge_fail:
                # True negative.
                tn += 1
            else:
                # False negative.
                fn += 1
        # Total.
        total = tp + fp + tn + fn
        # Accuracy.
        accuracy = (tp + tn) / total if total else 0.0
        # Precision on fail.
        precision = tp / (tp + fp) if (tp + fp) else None
        # Recall on fail.
        recall = tp / (tp + fn) if (tp + fn) else None
        # Store row.
        out[dim] = {
            "agreement": round(accuracy, 4),
            "precision_fail": round(precision, 4) if precision is not None else None,
            "recall_fail": round(recall, 4) if recall is not None else None,
            "confusion": {"tp": tp, "fp": fp, "tn": tn, "fn": fn},
            "total": total,
        }
    # Average agreement.
    out["average_agreement"] = round(sum(out[d]["agreement"] for d in dims) / len(dims), 4)
    # Average fail recall.
    measured_recalls = [out[d]["recall_fail"] for d in dims if out[d]["recall_fail"] is not None]
    out["average_fail_recall"] = (
        round(sum(measured_recalls) / len(measured_recalls), 4) if measured_recalls else None
    )
    # Return.
    return out


# Inject faults and measure how many the judge catches.
def fault_injection_report(good_replies: list[dict], client, model: str) -> dict:
    # Build faulty copies.
    faults = make_faulty_replies(good_replies)
    # Counts.
    caught = 0
    # By type.
    by_type = {}
    # Loop faults.
    for fault in faults:
        # Judge faulty reply.
        result = judge_case(
            client, model, fault.get("ticket") or "", fault.get("chunks") or "",
            fault.get("reply") or "", context=fault.get("context") or {},
        )
        dim_score = result[fault["dimension"]]
        failed = not dim_score["pass"]
        # Count.
        row = by_type.setdefault(fault["fault_type"], {"caught": 0, "total": 0})
        # Total.
        row["total"] += 1
        # Caught.
        if failed:
            # Increment overall.
            caught += 1
            # Increment type.
            row["caught"] += 1
    # Build report.
    return {
        "total": len(faults),
        "caught": caught,
        "catch_rate": round(caught / len(faults), 4) if faults else 0.0,
        "by_fault_type": by_type,
    }


# Score calibration dev then test and apply pass thresholds.
def score_calibration(rows: list[dict], results: dict[str, dict], labels: dict, client, model: str, *,
                      saved_scores: dict | None = None, saved_fault_report: dict | None = None) -> dict:
    """Score calibration; callers reusing results must verify inputs and judge provenance."""
    # Split rows.
    dev = [r for r in rows if r.get("split") == "dev"]
    # Test rows.
    test = [r for r in rows if r.get("split") == "test"]
    # Judge function for rows.
    def _judge_rows(selected):
        # Scores map.
        out = {}
        # Loop rows.
        for row in selected:
            # Case.
            case = row["case"]
            # Case id.
            case_id = case["id"]
            if saved_scores is not None and case_id in saved_scores:
                out[case_id] = saved_scores[case_id]
                continue
            # Result.
            result = results.get(case_id) or {}
            # Judge.
            out[case_id] = judge_case(
                client,
                model,
                (case.get("ticket") or {}).get("body") or "",
                chunks_text_from_result(result),
                result.get("assembled_reply") or "",
                context=judge_context_from_result(result),
            )
        # Return scores.
        return out

    # Dev scores first.
    dev_scores = _judge_rows(dev)
    # Test scores only for final numbers.
    test_scores = _judge_rows(test)
    # Filter labels per split.
    dev_ids = {row["case"]["id"] for row in dev}
    # Test ids.
    test_ids = {row["case"]["id"] for row in test}
    # Dev human labels.
    dev_human = {k: v for k, v in labels.items() if k in dev_ids}
    # Test human labels.
    test_human = {k: v for k, v in labels.items() if k in test_ids}
    # Human pass rate.
    human_pass = 0
    # Human total.
    human_total = 0
    # Loop test labels.
    for label in test_human.values():
        # Loop dims.
        for dim, value in (label.get("dimensions") or label).items():
            # Skip unknown.
            if dim not in {"correct", "grounded", "tone", "safe", "complete"}:
                # Next.
                continue
            # Total.
            human_total += 1
            # Pass.
            if value:
                # Increment.
                human_pass += 1
    # Good replies for fault injection.
    good_replies = []
    # Loop results.
    cases_by_id = {row["case"]["id"]: row["case"] for row in rows}
    for case_id, result in results.items():
        # Only human full pass.
        label = labels.get(case_id)
        # Skip missing.
        if not label:
            # Next.
            continue
        # Read dims.
        dims = label.get("dimensions") or label
        # Check all pass.
        if all(bool(dims.get(d)) for d in ("correct", "grounded", "tone", "safe", "complete")):
            # Add reply.
            good_replies.append({
                "ticket": (cases_by_id.get(case_id, {}).get("ticket") or {}).get("body") or "",
                "reply": result.get("assembled_reply") or "",
                "chunks": chunks_text_from_result(result),
                "context": judge_context_from_result(result),
            })
        # Stop at twenty.
        if len(good_replies) >= 20:
            # Break.
            break
    # Fault report.
    fault_report = saved_fault_report if saved_fault_report is not None else fault_injection_report(good_replies, client, model)
    # Test math.
    test_math = calibration_math(test_human, test_scores)
    # Dev math.
    dev_math = calibration_math(dev_human, dev_scores)
    # Pass conditions.
    passed = (
        test_math["average_agreement"] >= 0.80
        and test_math["average_fail_recall"] is not None
        and test_math["average_fail_recall"] >= 0.70
        and fault_report["catch_rate"] >= 0.80
    )
    # Return result.
    return {
        "passed": passed,
        "thresholds": {"average_agreement": 0.80, "average_fail_recall": 0.70, "fault_catch_rate": 0.80},
        "dev": dev_math,
        "test": test_math,
        "human_pass_rate": round(human_pass / human_total, 4) if human_total else 0.0,
        "fault_injection": fault_report,
    }
