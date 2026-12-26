from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from config.tenant_config import TenantConfig
from graph.assembler import message_fingerprint
from graph.nodes import auto_send
from services import delivery_reconciliation


@pytest.mark.asyncio
async def test_auto_send_rechecks_banned_word_before_claim(monkeypatch):
    cfg = TenantConfig(banned_words=["guarantee"]).model_dump()
    reply = "Hi there,\n\nWe guarantee the result.\n\nBest regards,\nSupport Team"
    state = {"language": "en", "tenant_config": cfg, "final_reply_text": reply,
             "gate_decision": {"route": "auto_send", "reasons": [], "draft_hash": message_fingerprint(reply)}}
    reserve = AsyncMock()
    monkeypatch.setattr(auto_send, "reserve_outbound", reserve)
    result = await auto_send.auto_send_node(state)
    assert result["outbound_blocked"] == "banned_word"
    reserve.assert_not_awaited()


@pytest.mark.asyncio
async def test_operator_retry_rechecks_before_reservation(monkeypatch):
    claim = {"trigger_message_body": "A question in English", "final_message": "Hi there,\n\nWe guarantee the result.\n\nBest regards,\nSupport Team",
             "delivery_route": {"source": "gmail", "external_id": "msg", "sender": "a@example.test",
                                "language": "en"}}
    monkeypatch.setattr(delivery_reconciliation, "find_unconfirmed_delivery", AsyncMock(return_value=claim))
    monkeypatch.setattr(delivery_reconciliation, "get_tenant_config", AsyncMock(return_value=TenantConfig(banned_words=["guarantee"])))
    reserve = AsyncMock()
    monkeypatch.setattr(delivery_reconciliation, "reserve_delivery_retry", reserve)
    result = await delivery_reconciliation.retry_delivery(uuid4(), uuid4(), uuid4(), "lookup", "reviewer")
    assert result == {"sent": False, "reason": "banned_word"}
    reserve.assert_not_awaited()


@pytest.mark.asyncio
async def test_auto_send_holds_missing_required_line_before_claim():
    cfg = TenantConfig().model_dump()
    cfg["language_styles"]["en"]["required_lines"] = ["Contact support."]
    reply = "Hi there,\n\nA reply.\n\nBest regards,\nSupport Team"
    state = {"language": "en", "tenant_config": cfg, "final_reply_text": reply,
             "gate_decision": {"route": "auto_send", "reasons": [], "draft_hash": message_fingerprint(reply)}}
    result = await auto_send.auto_send_node(state)
    assert result["outbound_blocked"] == "missing_required_line"

