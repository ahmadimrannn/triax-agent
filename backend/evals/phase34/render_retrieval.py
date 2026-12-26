"""Write a retrieval report from saved checkpoints; no provider calls."""

import argparse
import json
from pathlib import Path

from evals.phase34.retrieval_cases import retrieval_cases


def report_text(cases_dir: Path) -> str:
    cases = retrieval_cases()
    rows = []
    for case in cases:
        path = cases_dir / f"{case['id']}.json"
        saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        rows.append((case, saved))
    lines = ["# Phase 34 cross-language retrieval results", "",
             "Non-English questions are not owner verified. Missing checkpoints are not counted as hits.", "",
             "| Language | Native hits / measured | Summary hits / measured |", "| --- | ---: | ---: |"]
    for language in ("en", "es", "hi", "ur", "roman_ur"):
        subset = [row for case, row in rows if case["language"] == language]
        native = [row["native"] for row in subset if "native" in row]
        summaries = [row["summary_query"] for row in subset if "summary_query" in row]
        lines.append(f"| {language} | {sum(bool(item['hit_top5']) for item in native)}/{len(native)} | "
                     f"{sum(bool(item['hit_top5']) for item in summaries)}/{len(summaries)} |")
    lines.extend(["", "| Case | Expected document | Native hit | Native distance | Summary hit | Summary distance |",
                  "| --- | --- | --- | ---: | --- | ---: |"])
    for case, row in rows:
        def format_result(key):
            value = row.get(key)
            if value is None:
                return "NOT MEASURED", "NOT MEASURED"
            return ("yes" if value["hit_top5"] else "no", str(value["distance"]) if value["distance"] is not None else "—")
        native_hit, native_distance = format_result("native")
        summary_hit, summary_distance = format_result("summary_query")
        lines.append(f"| {case['id']} | {case['doc']} | {native_hit} | {native_distance} | {summary_hit} | {summary_distance} |")
    lines.extend(["", "Distances are the recorded cosine distances for the first matching expected chunk, "
                  "including outside the top five. A hit requires the expected document and all answer markers "
                  "in the same top-five chunk.", ""])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases_dir", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(report_text(args.cases_dir), encoding="utf-8")


if __name__ == "__main__":
    main()
