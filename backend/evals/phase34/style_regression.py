"""Replay saved draft bodies with a candidate style without provider calls."""

import json
from pathlib import Path

from graph.assembler import assemble_ticket_reply


CASES = Path(__file__).with_name("style_replay_cases.json")


def score_style_regression(config: dict) -> list[dict]:
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    results = []
    for case in cases:
        problems = []
        reply, _ = assemble_ticket_reply(
            [{"issue_id": "0", "intent": "real_issue"}], {"0": {"draft_text": case["body"]}},
            {"0": {"decision": "approved"}}, config, language="en", violations=problems,
        )
        results.append({"id": case["id"], "kind": "style_replay", "passed": bool(reply) and not problems,
                        "reasons": problems, "source": case["source"]})
    return results
