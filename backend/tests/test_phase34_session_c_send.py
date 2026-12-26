from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from config.tenant_config import TenantConfig
from graph.assembler import message_fingerprint
from graph.language import select_language
from graph.nodes import auto_send, confidence_gate_node
from services import delivery_reconciliation

HINDI = "Growth का मुफ्त परीक्षण कितने दिन चलता है?"

@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["hi", "en", None])
async def test_script_override_blocks_disabled_non_english_at_gate_and_send(monkeypatch, language):
    cfg = TenantConfig().model_dump()
    cfg["enabled_languages"] += ["hi"]
    monkeypatch.setattr(confidence_gate_node, "gate_node", lambda _: {"gate_decision": {"route": "auto_send", "reasons": []}})
    monkeypatch.setattr(confidence_gate_node, "langfuse", Mock())
    gate = await confidence_gate_node.confidence_gate_node({"ticket_text": HINDI, "language": language, "language_unsure": False, "tenant_config": cfg})
    assert gate["gate_decision"]["route"] == "human_review"
    assert "non_english_review_only" in gate["gate_decision"]["reasons"]
    reply = "Hi there,\n\n14 days.\n\nBest regards,\nSupport Team"
    state = {"ticket_text": HINDI, "language": language, "tenant_config": cfg, "final_reply_text": reply,
             "gate_decision": {"route": "auto_send", "reasons": [], "draft_hash": message_fingerprint(reply)}}
    reserve = AsyncMock()
    monkeypatch.setattr(auto_send, "reserve_outbound", reserve)
    result = await auto_send.auto_send_node(state)
    assert result["outbound_blocked"] == "non_english_review_only"
    reserve.assert_not_awaited()

@pytest.mark.asyncio
async def test_operator_retry_checks_original_message_script(monkeypatch):
    claim = {"trigger_message_body": HINDI, "final_message": "reply", "delivery_route": {"source": "gmail", "external_id": "msg", "sender": "a@example.test", "language": "en"}}
    monkeypatch.setattr(delivery_reconciliation, "find_unconfirmed_delivery", AsyncMock(return_value=claim))
    monkeypatch.setattr(delivery_reconciliation, "get_tenant_config", AsyncMock(return_value=TenantConfig()))
    reserve = AsyncMock()
    monkeypatch.setattr(delivery_reconciliation, "reserve_delivery_retry", reserve)
    result = await delivery_reconciliation.retry_delivery(uuid4(), uuid4(), uuid4(), "lookup", "reviewer")
    assert result == {"sent": False, "reason": "non_english_review_only"}
    reserve.assert_not_awaited()

def test_short_devanagari_overrides_prior_english():
    assert select_language("नमस्ते", "en", False, "en") == ("hi", True)

@pytest.mark.asyncio
async def test_hindi_trial_is_held_even_if_model_classifies_usage(monkeypatch):
    cfg = TenantConfig().model_dump()
    cfg["enabled_languages"].append("hi")
    cfg["auto_send_non_english"] = True
    monkeypatch.setattr(confidence_gate_node, "gate_node", lambda _: {"gate_decision": {"route": "auto_send", "reasons": [], "ticket_score": 0.17859807078247725}})
    monkeypatch.setattr(confidence_gate_node, "langfuse", Mock())
    result = await confidence_gate_node.confidence_gate_node({"ticket_text": HINDI, "language": "hi", "language_unsure": False, "tenant_config": cfg,
        "issues": [{"category": "usage", "intent": "real_issue"}], "draft_results": []})
    assert result["gate_decision"]["route"] == "human_review"
    assert "trial_billing_review" in result["gate_decision"]["reasons"]

@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["Mi API devuelve errores 500 y está caída.", "मेरी API में 500 त्रुटि है और सेवा बंद है।", "میری API میں 500 خرابی ہے", "Meri API mein 500 error hai"])
async def test_server_errors_are_held_with_non_english_enabled(monkeypatch, text):
    cfg = TenantConfig().model_dump()
    cfg["auto_send_non_english"] = True
    monkeypatch.setattr(confidence_gate_node, "gate_node", lambda _: {"gate_decision": {"route": "auto_send", "reasons": []}})
    monkeypatch.setattr(confidence_gate_node, "langfuse", Mock())
    result = await confidence_gate_node.confidence_gate_node({"ticket_text": text, "language": "en", "language_unsure": False, "tenant_config": cfg})
    assert result["gate_decision"]["route"] == "human_review"
    assert "server_error_review" in result["gate_decision"]["reasons"]
