import uuid
from unittest.mock import AsyncMock, patch

import pytest

from graph.gate import GateBypassError, run_gate
from graph.nodes.auto_send import auto_send_node
from graph.nodes.draft_agent_node import draft_agent_node
from graph.schemas.schemas import DraftedAgentResolution


@pytest.mark.asyncio
async def test_invalid_citation_preserves_draft_text_and_holds_for_review():
    valid_id = str(uuid.uuid4())
    bad_id = str(uuid.uuid4())
    tenant_id = uuid.uuid4()
    ticket_id = uuid.uuid4()

    chunks = [{"chunk_id": valid_id, "chunk_text": "Rate limit is 100 rpm.", "distance": 0.15}]
    issues = [{"category": "usage", "urgency": "low", "summary": "Rate limit question"}]

    fake_llm_output = DraftedAgentResolution(
        grounding_status="grounded",
        draft_text="Your plan allows 100 requests per minute.",
        citations=[valid_id, bad_id],
        uncovered_aspects=[],
    )

    state = {
        "identity_level": "verified",
        "tenant_id": tenant_id,
        "tenant_name": "Test Tenant",
        "ticket_id": ticket_id,
        "ticket_text": "What is my rate limit?",
        "language": "en",
        "issues": issues,
        "retrieved_results": {"0": chunks},
    }

    with (
        patch("graph.nodes.draft_agent_node.rate_limited_ainvoke", new=AsyncMock(return_value=fake_llm_output)),
        patch("graph.nodes.draft_agent_node.upsert_draft_proposal", new=AsyncMock()),
    ):
        out = await draft_agent_node(state)

    draft = out["draft_results"][0]
    assert draft["draft_text"] == "Your plan allows 100 requests per minute."
    assert draft["citations"] == [valid_id]
    assert draft["invalid_citations"] == [bad_id]
    assert draft["grounding_status"] == "insufficient_evidence"

    decision = run_gate(issues, {"0": chunks}, out["draft_results"])
    assert decision["route"] == "human_review"

    with pytest.raises(GateBypassError):
        await auto_send_node({"gate_decision": decision, "draft_results": out["draft_results"]})
