import io
import json

from scripts import scan_traces_for_pii
from scripts.diagnose_trace_cards import classify_card_matches, classify_noncontent_fields


def test_trace_scan_uses_v2_and_prints_counts_only(monkeypatch, capsys):
    monkeypatch.setenv("LANGFUSE_BASE_URL", "https://example.test")
    monkeypatch.delenv("LANGFUSE_HOST", raising=False)
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "public-fixture")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "secret-fixture")
    payload = {"data": [{"traceId": "trace-a", "id": "41111111-1111-1111-1111-111111111111",
                         "input": "4111 1111 1111 1111, 123 Main Street, sk_live_abcdefghijklmnop"}],
               "meta": {"cursor": None}}
    requests = []

    def fetch(request, timeout):
        requests.append((request.full_url, timeout))
        return io.BytesIO(json.dumps(payload).encode())

    monkeypatch.setattr(scan_traces_for_pii, "urlopen", fetch)
    scan_traces_for_pii.main()
    output = capsys.readouterr().out
    counts = json.loads(output)
    assert counts["traces"] == 1 and counts["observations"] == 1
    assert counts["cards"] == 1 and counts["addresses"] == 1 and counts["tokens"] == 1
    assert counts["uuid_matches_excluded"] >= 1
    assert "4111" not in output and "Main Street" not in output and "secret-fixture" not in output
    assert "/api/public/v2/observations?" in requests[0][0]


def test_card_diagnosis_separates_uuid_matches_from_card_text():
    uuid_matches, other_matches = classify_card_matches({"id": "41111111-1111-1111-1111-111111111111",
                                                          "input": "Card 4111 1111 1111 1111"})
    assert uuid_matches >= 1
    assert other_matches == 1


def test_card_diagnosis_counts_only_public_field_names():
    fields, hexadecimal = classify_noncontent_fields({"traceId": "abcdef4111111111111111abcdef123456", "statusMessage": "Card 4111 1111 1111 1111"})
    assert fields == {"traceId": 1, "statusMessage": 1}
    assert hexadecimal == 1


def test_identifier_candidates_remain_separate_from_content_matches():
    identifier = "abcdef4111111111111111abcdef123456"
    assert scan_traces_for_pii.count_card_candidates(identifier, identifier=True) == (0, 0, 1)
    assert scan_traces_for_pii.count_card_candidates(identifier, identifier=False) == (1, 0, 0)
