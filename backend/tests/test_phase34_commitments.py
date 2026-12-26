import pytest

from graph.assembler import assemble_ticket_reply


@pytest.mark.parametrize(("language", "promise"), [
    ("en", "We will refund your payment."), ("es", "Le reembolsaremos."),
    ("hi", "हम रिफंड देंगे।"), ("ur", "ہم رقم واپس کریں گے۔"),
    ("roman_ur", "Hum refund karenge."),
])
def test_assembled_reply_holds_unsupported_commitment(language, promise):
    cfg = {"language_styles": {language: {"greeting_no_name": "G", "sign_off_no_name": "S", "required_lines": []}}}
    reasons = []
    assemble_ticket_reply([{"issue_id": "0"}], {"0": {"draft_text": promise}},
                          {"0": {"decision": "approved"}}, cfg, language=language, violations=reasons)
    assert "unsupported_commitment" in reasons


def test_exact_required_line_is_exempt_but_surrounding_text_is_not():
    required = "We will refund your payment."
    cfg = {"language_styles": {"en": {"greeting_no_name": "G", "sign_off_no_name": "S", "required_lines": [required]}}}
    reasons = []
    assemble_ticket_reply([{"issue_id": "0"}], {"0": {"draft_text": "Please contact us."}},
                          {"0": {"decision": "approved"}}, cfg, language="en", violations=reasons)
    assert "unsupported_commitment" not in reasons
    reasons = []
    assemble_ticket_reply([{"issue_id": "0"}], {"0": {"draft_text": "Today: " + required}},
                          {"0": {"decision": "approved"}}, cfg, language="en", violations=reasons)
    assert "unsupported_commitment" in reasons
