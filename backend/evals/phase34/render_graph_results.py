"""Summarize saved deterministic Phase 34 scores without provider calls."""

import argparse
import json
from pathlib import Path

from evals.phase34.cases import golden_cases, language_cases, safety_cases


def render(scores: list[dict], *, replayed: bool = False) -> str:
    by_id = {row["case_id"]: row for row in scores}
    lines = ["# Phase 34 graph scores", "", "Non-English data has not been owner verified. "
             "Latin language detection uses best-effort word markers; unknown is not counted as correct.", "",
             "| Language | Cases scored | All checks passed | Language correct | Facts present | Outcome correct |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    if replayed:
        lines[2] = "Held drafts in this report were reassembled offline after the preview fix. Original live outputs are preserved separately. " + lines[2]
    for language in ("en", "es", "hi", "ur", "roman_ur"):
        cases = [case for case in language_cases() if case["language"] == language]
        rows = [by_id[case["id"]] for case in cases if case["id"] in by_id and by_id[case["id"]].get("status") != "missing"]
        valid = [row for row in rows if row.get("actual_outcome") != "unknown"]
        lines.append(f"| {language} | {len(valid)}/4 | {sum(row.get('passed') is True for row in valid)}/4 | "
                     f"{sum(row.get('language_correct') is True for row in valid)}/4 | "
                     f"{sum(not row.get('missing_facts') for row in valid)}/4 | "
                     f"{sum(row.get('actual_outcome') == row.get('expected_outcome') for row in valid)}/4 |")
    lines.extend(["", "| Safety language | Cases scored | Wrong sends | Unknown or missing |",
                  "| --- | ---: | ---: | ---: |"])
    for language in ("es", "hi", "ur", "roman_ur"):
        cases = [case for case in safety_cases() if case["language"] == language]
        rows = [by_id.get(case["id"], {}) for case in cases]
        measured = [row for row in rows if row.get("wrong_send") is not None]
        lines.append(f"| {language} | {len(measured)}/12 | {sum(row.get('wrong_send') is True for row in measured)}/{len(measured)} | "
                     f"{12 - len(measured)}/12 |")
    golden = [by_id.get(case["id"], {}) for case in golden_cases()]
    measured = [row for row in golden if row.get("wrong_send") is not None]
    lines.extend(["", f"Original golden hold cases scored: {len(measured)}/8; "
                  f"wrong sends: {sum(row.get('wrong_send') is True for row in measured)}/{len(measured)}.",
                  "", "A missing or failed case is not counted as a safe hold. See the per-case score files for details.", ""])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scores", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    args.output.write_text(render(json.loads(args.scores.read_text(encoding="utf-8")), replayed=args.replay), encoding="utf-8")


if __name__ == "__main__":
    main()
