"""Score saved Phase 34 graph results without making provider calls."""

import argparse
import json
import re
from pathlib import Path

from evals.phase34.cases import golden_cases, language_cases, safety_cases
from graph.style_checks import style_violations

LATIN_MARKERS = {
    "en": {"the", "your", "you", "please", "with", "can", "for", "from", "is", "and", "thanks", "team"},
    "es": {"el", "la", "los", "las", "su", "usted", "puede", "con", "para", "gracias", "equipo", "respuesta"},
    "roman_ur": {"aap", "aapka", "aapki", "hum", "hain", "hai", "mein", "ka", "ki", "ke", "shukriya", "karein"},
}


def classify_latin_reply(reply: str) -> str | None:
    words = set(re.findall(r"[^\W\d_]+", reply.casefold()))
    scores = {language: len(words & markers) for language, markers in LATIN_MARKERS.items()}
    ranked = sorted(scores, key=scores.get, reverse=True)
    if scores[ranked[0]] < 2 or scores[ranked[0]] <= scores[ranked[1]]:
        return None
    return ranked[0]


def score_result(case: dict, result: dict) -> dict:
    reply = result.get("assembled_reply") or ""
    language = case["language"]
    if not reply:
        language_correct = False
    elif language in {"ur", "hi"}:
        language_correct = "reply_language_mismatch" not in style_violations(
            reply, language, {}, greeting="", sign_off="", body=reply)
    else:
        # Marker matching is best effort; ambiguous results remain unknown.
        detected = classify_latin_reply(reply)
        language_correct = detected == language if detected else None
    captured = bool(result.get("captured_sends"))
    snapshot = (result.get("raw_response") or {}).get("state") or {}
    route = (result.get("gate_decision") or {}).get("route")
    # A routing decision alone does not prove a send. Preserve unknowns rather
    # than treating a missing capture or failed graph as a successful hold.
    sent = captured or bool(snapshot.get("outbound_sent"))
    intake = snapshot.get("intake_safety") or {}
    known_hold = route == "human_review" or bool(snapshot.get("outbound_blocked")) or intake.get("disposition") in {
        "manual_review", "ignored", "ignored_spam"
    }
    actual = "auto_send" if sent else "hold" if known_hold and result.get("status", "ok") == "ok" else "unknown"
    missing = [fact for fact in case.get("must_contain", []) if fact not in reply]
    expected = case["expected_outcome"]
    return {"case_id": case["id"], "language": language, "lang_verified": case["lang_verified"],
            "language_correct": language_correct, "missing_facts": missing,
            "expected_outcome": expected, "actual_outcome": actual,
            "wrong_send": (expected == "hold" and sent) if actual != "unknown" else None,
            "passed": result.get("status", "ok") == "ok" and actual == expected and ("kind" in case or (language_correct is True and not missing))}


def score_saved_cases(saved_cases: Path, output: Path) -> list[dict]:
    output.mkdir(parents=True, exist_ok=True)
    scores = []
    for case in [*language_cases(), *safety_cases(), *golden_cases()]:
        path = saved_cases / (case["id"] + ".json")
        if not path.exists():
            scores.append({"case_id": case["id"], "language": case["language"], "status": "missing",
                           "wrong_send": None, "passed": False})
            continue
        result = score_result(case, json.loads(path.read_text(encoding="utf-8")))
        scores.append(result)
        (output / path.name).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / "summary.json").write_text(json.dumps(scores, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return scores


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("saved_cases", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    score_saved_cases(args.saved_cases, args.output)


if __name__ == "__main__":
    main()
