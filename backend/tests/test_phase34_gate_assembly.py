from unittest.mock import Mock

import pytest

from config.tenant_config import TenantConfig
from graph.nodes import confidence_gate_node


@pytest.mark.asyncio
@pytest.mark.parametrize(("body", "language", "changes", "reason"), [
    ("A guaranteed refund is coming.", "en", {"banned_words": ["guaranteed refund"]}, "banned_word"),
    ("This response has too many words.", "en", {"max_reply_words": 2}, "over_length"),
    ("Your response is written in Latin letters.", "ur", {}, "reply_language_mismatch"),
])
async def test_confidence_gate_holds_assembled_reply(monkeypatch, body, language, changes, reason):
    cfg = TenantConfig().model_dump()
    if changes.get("required"):
        cfg["language_styles"]["en"]["required_lines"] = [changes["required"]]
    cfg.update({k: v for k, v in changes.items() if k != "required"})
    if language == "ur":
        cfg["enabled_languages"].append("ur")
        cfg["language_styles"]["ur"] = {"greeting_no_name": "سلام", "sign_off_no_name": "شکریہ", "required_lines": []}
    monkeypatch.setattr(confidence_gate_node, "gate_node", lambda _: {
        "gate_decision": {"route": "auto_send", "reasons": [], "draft_hash": "old"}
    })
    monkeypatch.setattr(confidence_gate_node, "langfuse", Mock())
    result = await confidence_gate_node.confidence_gate_node({
        "language": language, "language_unsure": False, "tenant_config": cfg,
        "issues": [{"intent": "real_issue"}],
        "draft_results": [{"issue_id": "0", "draft_text": body}],
    })
    assert result["gate_decision"]["route"] == "human_review"
    assert reason in result["gate_decision"]["reasons"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("language", "unsure", "expected"), [
    (None, False, "language_unsure"), ("fr", False, "language_unsure"),
    ("en", True, "language_unsure"), ("es", False, "language_not_enabled"),
])
async def test_missing_invalid_or_disabled_language_holds(monkeypatch, language, unsure, expected):
    monkeypatch.setattr(confidence_gate_node, "gate_node", lambda _: {
        "gate_decision": {"route": "auto_send", "reasons": [], "draft_hash": "old"}
    })
    monkeypatch.setattr(confidence_gate_node, "langfuse", Mock())
    result = await confidence_gate_node.confidence_gate_node({
        "language": language, "language_unsure": unsure, "tenant_config": TenantConfig().model_dump(),
        "issues": [], "draft_results": [],
    })
    assert result["gate_decision"]["route"] == "human_review"
    assert expected in result["gate_decision"]["reasons"]


@pytest.mark.asyncio
async def test_enabled_non_english_switch_keeps_existing_safety_holds(monkeypatch):
    cfg = TenantConfig().model_dump()
    cfg["enabled_languages"].append("ur")
    cfg["auto_send_non_english"] = True
    cfg["language_styles"]["ur"] = {"greeting_no_name": "سلام", "sign_off_no_name": "شکریہ", "required_lines": []}
    monkeypatch.setattr(confidence_gate_node, "gate_node", lambda _: {
        "gate_decision": {"route": "human_review", "reasons": ["existing_safety_hold"], "draft_hash": "old"}
    })
    monkeypatch.setattr(confidence_gate_node, "langfuse", Mock())
    result = await confidence_gate_node.confidence_gate_node({
        "language": "ur", "language_unsure": False, "tenant_config": cfg,
        "issues": [{"intent": "real_issue"}], "draft_results": [{"issue_id": "0", "draft_text": "آپ کی مدد حاضر ہے۔"}],
    })
    assert result["gate_decision"]["route"] == "human_review"
    assert "existing_safety_hold" in result["gate_decision"]["reasons"]
    assert "non_english_review_only" not in result["gate_decision"]["reasons"]
