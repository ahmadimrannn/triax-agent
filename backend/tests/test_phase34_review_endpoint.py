from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from api.dashboard_routes import DashboardDecisionRequest, decide_review_item
from config.tenant_config import TenantConfig
from services import review_service


@pytest.mark.asyncio
async def test_review_endpoint_rejects_edit_with_banned_word(monkeypatch):
    tenant_id, ticket_id = uuid4(), uuid4()
    monkeypatch.setattr(review_service, "get_ticket_send_claim", AsyncMock(return_value=None))
    monkeypatch.setattr(review_service, "_pending_proposals", AsyncMock(return_value=[{
        "issue_id": "0", "draft_text": "Existing draft", "turn_id": None, "turn_revision": None,
    }]))
    monkeypatch.setattr(review_service, "get_tenant_config", AsyncMock(return_value=TenantConfig(banned_words=["guaranteed refund"])))
    monkeypatch.setattr(review_service, "_review_language", AsyncMock(return_value="en"))
    monkeypatch.setattr(review_service, "get_issue_decisions", AsyncMock(return_value={}))
    save = AsyncMock()
    monkeypatch.setattr(review_service, "upsert_issue_decision", save)
    body = DashboardDecisionRequest(issue_id="0", action="approve", edited_text="A GUARANTEED---refund is coming.")
    with pytest.raises(HTTPException) as exc:
        await decide_review_item(SimpleNamespace(), ticket_id, body, SimpleNamespace(tenant_id=tenant_id, email="reviewer@example.test"))
    assert exc.value.status_code == 422
    assert "banned_word" in exc.value.detail
    save.assert_not_awaited()
