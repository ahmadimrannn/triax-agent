from unittest.mock import AsyncMock

import pytest

from graph.nodes import draft_agent_node as draft_node


@pytest.mark.asyncio
@pytest.mark.parametrize(("language", "unsure", "reason"), [
    (None, True, "language_unsure"), ("fr", False, "language_unsure"),
    ("es", False, "language_not_enabled"),
])
async def test_language_hold_produces_english_question_without_model(monkeypatch, language, unsure, reason):
    monkeypatch.setattr(draft_node, "_load_templates", AsyncMock(return_value={}))
    async def store(**values):
        return {"issue_id": values["issue_id"], "intent": values["intent"], "draft_text": values["draft_text"],
                "reviewer_note": values["reviewer_note"]}
    monkeypatch.setattr(draft_node, "_store_draft_result", store)
    model = AsyncMock(side_effect=AssertionError("model call"))
    monkeypatch.setattr(draft_node, "rate_limited_ainvoke", model)
    result = await draft_node.draft_agent_node({"identity_level": "verified", "language": language, "language_unsure": unsure,
        "tenant_config": {"enabled_languages": ["en"]}, "issues": [{"category": "usage", "urgency": "low",
        "summary": "Question", "intent": "real_issue"}]})
    draft = result["draft_results"][0]
    assert draft["draft_text"].endswith("language you prefer for our reply?")
    assert draft["reviewer_note"]["reason_code"] == reason
    model.assert_not_awaited()
