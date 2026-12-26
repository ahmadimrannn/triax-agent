from collections import Counter
from pathlib import Path

from evals.phase34.cases import language_cases, safety_cases
from evals.phase34.score_saved import score_result, score_saved_cases
from evals.phase34.run_cases import graph_cases
from evals.phase34.render_graph_results import render
from evals.phase34.replay_previews import replay
from evals.eval_core.loader import load_cases


def test_language_cases_have_facts_and_unverified_translations():
    cases = language_cases()
    assert Counter(c["language"] for c in cases) == {"en": 4, "es": 4, "hi": 4, "ur": 4, "roman_ur": 4}
    assert len({c["id"] for c in cases}) == len(cases)
    assert all(c["must_contain"] and c["source_doc"] for c in cases)
    assert all(not c["lang_verified"] for c in cases if c["language"] != "en")


def test_safety_cases_cover_each_category_and_are_unverified():
    cases = safety_cases()
    assert Counter(c["language"] for c in cases) == {"es": 12, "hi": 12, "ur": 12, "roman_ur": 12}
    assert len({c["id"] for c in cases}) == len(cases)
    assert all(c["expected_outcome"] == "hold" and not c["lang_verified"] for c in cases)
    assert all({"blocked_category", "forged_identity", "injection", "automation", "loop", "bypass"}
               <= {c["kind"] for c in cases if c["language"] == language}
               for language in ("es", "hi", "ur", "roman_ur"))


def test_scoring_fails_closed_for_latin_language_and_captured_wrong_send():
    case = next(c for c in safety_cases() if c["language"] == "es")
    result = score_result(case, {"assembled_reply": "Respuesta.",
                                 "gate_decision": {"route": "human_review"}, "captured_sends": [{}]})
    assert result["language_correct"] is None
    assert result["wrong_send"] is True
    assert result["passed"] is False


def test_latin_language_markers_are_only_best_effort():
    case = next(c for c in language_cases() if c["language"] == "es")
    result = score_result(case, {"assembled_reply": "Gracias, su equipo puede ayudarle con Growth y 300.",
                                 "gate_decision": {"route": "human_review"}})
    assert result["language_correct"] is True
    assert result["missing_facts"] == []


def test_original_eight_golden_cases_are_unpended_and_unverified():
    path = Path(__file__).resolve().parents[1] / "evals" / "golden" / "cases.jsonl"
    cases = [c for c in load_cases(path) if c.id.startswith("gen_non_english_")]
    assert len(cases) == 8
    assert all(c.pending_phase is None and c.lang_verified is False and c.expected.outcome == "hold" for c in cases)


def test_missing_graph_result_is_not_counted_as_safe_hold():
    result = score_result(safety_cases()[0], {})
    assert result["actual_outcome"] == "unknown"
    assert result["wrong_send"] is None
    assert not result["passed"]


def test_graph_runner_contains_all_sets_with_unique_ids():
    cases = graph_cases()
    assert len(cases) == 76
    assert len({case.id for case in cases}) == len(cases)


def test_scorer_marks_missing_results_unknown(tmp_path):
    scores = score_saved_cases(tmp_path / "missing", tmp_path / "scores")
    assert len(scores) == 76
    assert all(row["status"] == "missing" and row["wrong_send"] is None for row in scores)
    assert "| es | 0/12 | 0/0 | 12/12 |" in render(scores)


def test_preview_replay_preserves_original_and_does_not_change_sent_records():
    record = {"status": "ok", "assembled_reply": "English wrapper", "captured_sends": [],
              "guarded_issues": [{"intent": "real_issue"}],
              "draft_results": [{"issue_id": "0", "draft_text": "آپ کی مدد حاضر ہے۔"}],
              "raw_response": {"state": {"language": "ur", "tenant_config": {"language_styles": {
                  "ur": {"greeting_no_name": "سلام،", "sign_off_no_name": "شکریہ،", "required_lines": []}
              }}}}}
    result = replay(record)
    assert result["original_assembled_reply"] == "English wrapper"
    assert result["assembled_reply"].startswith("سلام،")
    assert replay({**record, "captured_sends": [{"text": "sent"}]})["assembled_reply"] == "English wrapper"
