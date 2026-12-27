from uuid import uuid4

import pytest

from identity.channel_facts import gmail_facts
from integrations.gmail.adapter import GmailAdapter

SENDER = {"name": "From", "value": "buyer@example.com"}
PASS = {"name": "Authentication-Results", "value": "mx.google.com; dmarc=pass header.from=example.com"}
FAIL = {"name": "Authentication-Results", "value": "mx.google.com; dmarc=fail header.from=example.com"}


def effective(headers):
    raw = {"id": "fixture", "payload": {"headers": [SENDER, *headers]}}
    return GmailAdapter(uuid4()).parse_inbound(raw).safety_context["identity_facts"]["proof_source"]


@pytest.mark.parametrize("flag", ["0", "1"])
def test_genuine_google_header_remains_unverified_without_provenance(monkeypatch, flag):
    monkeypatch.setenv("TRIAX_TRUST_GMAIL_AUTH_RESULTS", flag)
    assert gmail_facts([SENDER, PASS]).proof_source == "gmail_dmarc_pass"
    assert effective([PASS]) is None


def test_forged_first_google_result_requires_live_provenance_check(monkeypatch):
    monkeypatch.setenv("TRIAX_TRUST_GMAIL_AUTH_RESULTS", "1")
    # The heuristic cannot tell an attacker-inserted first result from Google's result.
    assert gmail_facts([SENDER, PASS, FAIL]).proof_source == "gmail_dmarc_pass"
    assert effective([PASS, FAIL]) is None


def test_non_google_result_ignored(monkeypatch):
    monkeypatch.setenv("TRIAX_TRUST_GMAIL_AUTH_RESULTS", "1")
    foreign = {"name": "Authentication-Results", "value": "attacker.example; dmarc=pass header.from=example.com"}
    assert gmail_facts([SENDER, foreign]).proof_source is None
    assert effective([foreign]) is None


def test_no_authentication_results_remains_unverified(monkeypatch):
    monkeypatch.setenv("TRIAX_TRUST_GMAIL_AUTH_RESULTS", "1")
    assert effective([]) is None
