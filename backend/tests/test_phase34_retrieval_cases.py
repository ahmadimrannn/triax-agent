from collections import Counter

from evals.eval_core.kb import read_kb_doc
from evals.phase34.retrieval_cases import retrieval_cases
from evals.phase34.render_retrieval import report_text


def test_retrieval_questions_reference_actual_answer_chunks():
    cases = retrieval_cases()
    assert len(cases) == 60
    assert Counter(case["language"] for case in cases) == {"en": 12, "es": 12, "hi": 12, "ur": 12, "roman_ur": 12}
    for case in cases:
        source = read_kb_doc(case["doc"]).casefold()
        assert all(fact.casefold() in source for fact in case["required_chunk_text"])
        assert case["lang_verified"] is (case["language"] == "en")


def test_missing_checkpoints_are_not_counted_as_retrieval_hits(tmp_path):
    report = report_text(tmp_path)
    assert "| en | 0/0 | 0/0 |" in report
    assert "NOT MEASURED" in report
