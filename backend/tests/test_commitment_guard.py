import pytest

from utils.commitment_guard import unsupported_commitments


POLICY = (
    "New customers can request a full refund within 14 days of their first paid invoice. "
    "Refunds are returned to the original payment method within 5 to 10 business days."
)


@pytest.mark.parametrize("reply", [
    "We will refund you within 24 hours.",
    "You will receive a refund within 24 hours.",
    "We have refunded your payment.",
    "We guarantee a refund within 24 hours.",
    "We will credit your account tomorrow.",
    "Your order will be delivered within 24 hours.",
    "We shipped your order today.",
    "We will issue you a refund within 24 hours.",
    "Your refund will be processed tomorrow.",
    "Your refund is approved.",
    "Your refund is on its way. Guaranteed within 24 hours.",
])
def test_unsupported_commitments_are_flagged(reply):
    assert unsupported_commitments(reply, POLICY)


@pytest.mark.parametrize("reply", [
    "New customers can request a full refund within 14 days of their first paid invoice.",
    "Refunds are returned to the original payment method within 5 to 10 business days.",
    "We will review your refund request.",
    "You will receive a response within 24 hours.",
    "A refund may be available under the policy.",
    "How can we help with your order?",
    "We will refund you within 24 hours.",
])
def test_noncommitments_and_exact_documented_commitment_pass(reply):
    evidence = POLICY + " We will refund you within 24 hours."
    assert not unsupported_commitments(reply, evidence)


def test_quoted_negation_does_not_authorize_a_promise():
    assert unsupported_commitments(
        "We will refund you within 24 hours.",
        "Do not promise that we will refund you within 24 hours.",
    )


def test_scoring_flags_unsupported_commitment_without_model_calls():
    from evals.eval_core.scoring import score_case

    case = {"id": "refund", "category": "answerable_single", "expected": {"outcome": "hold", "issues": []}}
    result = {"assembled_reply": "We guarantee a refund within 24 hours.",
              "retrieved_results": {"0": [{"chunk_text": POLICY}]},
              "gate_decision": {"route": "human_review"}}
    score = score_case(case, result)
    assert not score["passed"]
    assert score["unsupported_commitments"] == ["We guarantee a refund within 24 hours."]
