"""Reassemble held drafts in their detected language without provider calls."""

import argparse
import json
from pathlib import Path

from evals.eval_core.replay import assemble_from_record


def replay(record: dict) -> dict:
    result = dict(record)
    state = (record.get("raw_response") or {}).get("state") or {}
    language = state.get("language")
    if (record.get("status") == "ok" and not record.get("captured_sends")
            and not state.get("final_reply_text") and language in {"en", "es", "hi", "ur", "roman_ur"}):
        reply, _ = assemble_from_record(record.get("guarded_issues") or [], record.get("draft_results") or [],
                                        state.get("tenant_config") or record.get("tenant_config") or {}, language=language)
        result["original_assembled_reply"] = record.get("assembled_reply")
        result["assembled_reply"] = reply or ""
        result["preview_replayed"] = True
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for path in args.source.glob("*.json"):
        result = replay(json.loads(path.read_text(encoding="utf-8")))
        (args.output / path.name).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
