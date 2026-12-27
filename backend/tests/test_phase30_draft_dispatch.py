import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from graph.nodes.draft_agent_node import draft_agent_node
from graph.nodes.retrieval_node import retrieval_node
from graph.schemas.schemas import DraftedAgentResolution
from tools.database.tenant_templates import DEFAULT_TEMPLATES


# Build state for draft node tests.
def _state(issues, retrieved=None, sender="Ada Customer"):
    # Return a minimal graph state.
    return {
        "tenant_id": uuid.uuid4(),
        "identity_level": "verified",
        "tenant_name": "Triax",
        "ticket_id": uuid.uuid4(),
        "ticket_text": "test ticket",
        "sender": sender,
        "issues": issues,
        "retrieved_results": retrieved or {},
        "tenant_config": {"templates": dict(DEFAULT_TEMPLATES), "tone": "friendly"},
        "language": "en",
    }


# Retrieval skips issues that are not real issues.
@pytest.mark.asyncio
async def test_retrieval_skips_non_real_issues():
    # One smalltalk issue and one real issue.
    issues = [
        {"category": "other", "urgency": "low", "summary": "hi", "intent": "smalltalk", "smalltalk_kind": "greeting"},
        {"category": "usage", "urgency": "low", "summary": "rate limit", "intent": "real_issue"},
    ]
    # Mock retrieval.
    mock = AsyncMock(return_value=[{"chunk_id": "c1", "chunk_text": "text", "distance": 0.1}])
    # Patch retrieval function.
    with patch("graph.nodes.retrieval_node.retrieve_document_chunks", new=mock):
        # Run retrieval.
        out = await retrieval_node({"tenant_id": uuid.uuid4(), "issues": issues, "tenant_config": {}})
    # Only the real issue is searched.
    assert mock.call_count == 1
    # Smalltalk issue has no chunks.
    assert out["retrieved_results"]["0"] == []
    # Real issue has one chunk.
    assert len(out["retrieved_results"]["1"]) == 1


# Template paths use no LLM calls.
@pytest.mark.asyncio
async def test_smalltalk_thanks_and_out_of_scope_use_templates_without_llm():
    # Three non real issues with template kinds.
    issues = [
        {"category": "other", "urgency": "low", "summary": "hi", "intent": "smalltalk", "smalltalk_kind": "greeting"},
        {"category": "other", "urgency": "low", "summary": "thanks", "intent": "thanks", "smalltalk_kind": "thanks"},
        {"category": "other", "urgency": "low", "summary": "off topic", "intent": "out_of_scope"},
    ]
    # LLM must not be called.
    llm = AsyncMock(side_effect=AssertionError("LLM should not be called"))
    # Patch LLM and DB writes.
    with (
        patch("graph.nodes.draft_agent_node.rate_limited_ainvoke", new=llm),
        patch("graph.nodes.draft_agent_node.upsert_draft_proposal", new=AsyncMock()),
        patch("graph.nodes.draft_agent_node.log_token_usage", new=AsyncMock()),
    ):
        # Run draft node.
        out = await draft_agent_node(_state(issues))
    # No LLM calls.
    assert llm.call_count == 0
    # Every reply is non-empty.
    assert all(d["draft_text"].strip() for d in out["draft_results"])


# Social kind other calls LLM and falls back to holding reply when check fails.
@pytest.mark.asyncio
async def test_social_llm_check_failure_uses_holding_reply_and_note():
    # Smalltalk with unknown kind.
    issues = [{"category": "other", "urgency": "low", "summary": "smalltalk", "intent": "smalltalk", "smalltalk_kind": "other"}]
    # LLM returns a bad reply with a number.
    llm = AsyncMock(return_value=SimpleNamespace(draft_text="We will be here 24/7!"))
    # Patch calls.
    with (
        patch("graph.nodes.draft_agent_node.rate_limited_ainvoke", new=llm),
        patch("graph.nodes.draft_agent_node.upsert_draft_proposal", new=AsyncMock()),
        patch("graph.nodes.draft_agent_node.log_token_usage", new=AsyncMock()),
    ):
        # Run draft node.
        out = await draft_agent_node(_state(issues))
    # One LLM call.
    assert llm.call_count == 1
    # Draft result.
    draft = out["draft_results"][0]
    # Holding reply is used.
    assert draft["draft_text"].strip()
    # Note records the failed social check.
    assert draft["reviewer_note"]["reason_code"] == "social_check_failed"


# Unclear issues make one LLM call and produce a question.
@pytest.mark.asyncio
async def test_unclear_uses_one_llm_call_for_question():
    # One unclear issue.
    issues = [{"category": "other", "urgency": "low", "summary": "unclear", "intent": "unclear"}]
    # LLM returns a short question.
    llm = AsyncMock(return_value=SimpleNamespace(draft_text="Could you share which feature is failing?"))
    # Patch calls.
    with (
        patch("graph.nodes.draft_agent_node.rate_limited_ainvoke", new=llm),
        patch("graph.nodes.draft_agent_node.upsert_draft_proposal", new=AsyncMock()),
        patch("graph.nodes.draft_agent_node.log_token_usage", new=AsyncMock()),
    ):
        # Run draft node.
        out = await draft_agent_node(_state(issues))
    # One LLM call.
    assert llm.call_count == 1
    # Reply must be the clarifying question.
    assert out["draft_results"][0]["draft_text"] == "Could you share which feature is failing?"


# Insufficient evidence gets holding reply, note, and evidence fields.
@pytest.mark.asyncio
async def test_insufficient_evidence_sets_holding_reply_and_reviewer_note():
    # One real issue.
    issues = [{"category": "usage", "urgency": "low", "summary": "Missing answer", "intent": "real_issue"}]
    # One retrieved chunk.
    retrieved = {"0": [{"chunk_id": "c1", "chunk_text": "text", "distance": 0.4}]}
    # LLM reports insufficient evidence.
    llm = AsyncMock(
        return_value=DraftedAgentResolution(
            grounding_status="insufficient_evidence",
            draft_text="",
            citations=[],
            uncovered_aspects=["missing info"],
        )
    )
    # Capture proposal writes.
    upsert = AsyncMock()
    # Patch calls.
    with (
        patch("graph.nodes.draft_agent_node.rate_limited_ainvoke", new=llm),
        patch("graph.nodes.draft_agent_node.upsert_draft_proposal", new=upsert),
        patch("graph.nodes.draft_agent_node.log_token_usage", new=AsyncMock()),
    ):
        # Run draft node.
        out = await draft_agent_node(_state(issues, retrieved))
    # Draft result.
    draft = out["draft_results"][0]
    # Draft text is the holding reply, not empty.
    assert draft["draft_text"].strip()
    # Reviewer note has the no evidence code.
    note = draft["reviewer_note"]
    # Check code.
    assert note["reason_code"] == "no_evidence"
    # Issue summary is stored.
    assert note["issue_summary"] == "Missing answer"
    # Best distance is stored.
    assert note["best_distance"] == 0.4
    # Chunk ids are stored.
    assert note["retrieved_chunk_ids"] == ["c1"]
    # Suggested action is stored.
    assert "knowledge base article" in note["suggested_action"]
    # Proposal write includes the note.
    assert upsert.call_args.kwargs["reviewer_note"]["reason_code"] == "no_evidence"


# No issue ends with an empty draft text.
@pytest.mark.asyncio
async def test_invariant_no_empty_draft_text_for_all_intents():
    # One issue of each intent.
    issues = [
        {"category": "other", "urgency": "low", "summary": "hi", "intent": "smalltalk", "smalltalk_kind": "greeting"},
        {"category": "other", "urgency": "low", "summary": "thanks", "intent": "thanks", "smalltalk_kind": "thanks"},
        {"category": "other", "urgency": "low", "summary": "off topic", "intent": "out_of_scope"},
        {"category": "other", "urgency": "low", "summary": "unclear", "intent": "unclear"},
        {"category": "usage", "urgency": "low", "summary": "real", "intent": "real_issue"},
    ]
    # Retrieved chunk for real issue.
    retrieved = {"4": [{"chunk_id": "c1", "chunk_text": "text", "distance": 0.1}]}
    # LLM returns a short question for unclear.
    async def fake_llm(runnable, prompt, **kwargs):
        # Return a valid unclear question.
        return SimpleNamespace(draft_text="Could you share more detail?")
    # Patch calls.
    with (
        patch("graph.nodes.draft_agent_node.rate_limited_ainvoke", side_effect=fake_llm),
        patch("graph.nodes.draft_agent_node.upsert_draft_proposal", new=AsyncMock()),
        patch("graph.nodes.draft_agent_node.log_token_usage", new=AsyncMock()),
    ):
        # Unclear must be called only once (smalltalk/thanks/out_of_scope use templates, real fails).
        out = await draft_agent_node(_state(issues, retrieved))
    # Every result has text.
    for draft in out["draft_results"]:
        # Skipped thanks in mixed ticket is the only allowed exception but we still prefer text.
        if draft.get("skipped"):
            # Skip reason must be recorded.
            assert draft.get("skip_reason")
            # Skip draft may be empty.
            continue
        # Draft text must be non-empty.
        assert (draft["draft_text"] or "").strip()
