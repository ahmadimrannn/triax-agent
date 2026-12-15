import asyncio
import os
import sys
import uuid
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from api.main import app
from graph.graph_builder import build_graph
from graph.schemas.schemas import DraftedAgentResolution, TicketIssue, TriageAgentSchema
from tools import db_pool


if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


@pytest.mark.asyncio
async def test_15_concurrent_process_ticket_calls_no_pool_timeout(monkeypatch):
    monkeypatch.setenv("SERVICE_API_KEY", "test-service-key")

    tenant_id = os.getenv("TENANT_ID", "ea452427-2c68-45a1-92f1-d7515e5d207f")
    await db_pool.init_db_pool()
    assert db_pool.pool is not None
    assert db_pool.pool.max_size == 20

    app.state.graph = build_graph()
    created_ticket_ids: list[str] = []

    triage_resp = TriageAgentSchema(
        issues=[TicketIssue(category="usage", urgency="low", summary="Pool concurrency test")]
    )
    draft_resp = DraftedAgentResolution(
        grounding_status="insufficient_evidence",
        draft_text="",
        citations=[],
        uncovered_aspects=["test"],
    )

    try:
        with (
            patch("graph.nodes.triage_agent_node.rate_limited_ainvoke", new=AsyncMock(return_value=triage_resp)),
            patch("graph.nodes.draft_agent_node.rate_limited_ainvoke", new=AsyncMock(return_value=draft_resp)),
            patch("tools.database.retrieve_chunks.get_embeddings", new=AsyncMock(return_value=[0.01] * 384)),
            patch("graph.nodes.human_review.interrupt", return_value={"action": "reject", "reviewer": "test"}),
        ):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                tasks = [
                    client.post(
                        "/tickets/process",
                        json={"tenant_id": tenant_id, "ticket_text": f"Concurrency test ticket {i} {uuid.uuid4()}"},
                        headers={"X-Service-Key": "test-service-key"},
                    )
                    for i in range(15)
                ]
                responses = await asyncio.gather(*tasks)

        for resp in responses:
            assert resp.status_code == 200, f"Unexpected status {resp.status_code}: {resp.text}"
            tid = resp.json().get("ticket_id")
            if tid:
                created_ticket_ids.append(tid)
        assert len(created_ticket_ids) == 15
    finally:
        if created_ticket_ids:
            await db_pool.execute("DELETE FROM proposals WHERE ticket_id = ANY(%s::uuid[])", (created_ticket_ids,))
            await db_pool.execute("DELETE FROM ticket_issues WHERE ticket_id = ANY(%s::uuid[])", (created_ticket_ids,))
            await db_pool.execute("DELETE FROM tickets WHERE id = ANY(%s::uuid[])", (created_ticket_ids,))
        await db_pool.close_db_pool()
