import hashlib
import hmac
import json
import os
import sys
import time
import uuid
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient

from graph.graph_builder import build_graph
from graph.graph_executor import execute_normalized_ticket, resume_graph
from integrations.base import NormalizedTicket
from integrations.slack.adapter import SlackAdapter
from tools import db_pool
from tools.database.outbound_log import get_outbound_logs
from tools.database.proposals import claim_proposal_decision
from tools.database.token_usage import get_ticket_token_usage, log_token_usage
from utils.approval_tokens import create_approval_token, verify_approval_token


def _sign_slack(secret: str, ts: int, body: bytes) -> dict[str, str]:
    basestring = f"v0:{ts}:{body.decode('utf-8')}".encode("utf-8")
    sig = "v0=" + hmac.new(secret.encode("utf-8"), basestring, hashlib.sha256).hexdigest()
    return {"X-Slack-Request-Timestamp": str(ts), "X-Slack-Signature": sig}


@pytest.mark.asyncio
async def test_phase15_hitl_interrupt_survives_restart_and_single_use(monkeypatch):
    if sys.platform == "win32":
        import asyncio
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    monkeypatch.setenv("APPROVAL_HMAC_SECRET", "test-hmac-secret-phase15")
    tenant_id = uuid.UUID(os.getenv("TENANT_ID", "ea452427-2c68-45a1-92f1-d7515e5d207f"))
    external_id = f"hitl-test-{uuid.uuid4()}"
    thread_id = str(uuid.uuid4())

    await db_pool.init_db_pool()
    ticket_id = None
    try:
        from graph.schemas.schemas import DraftedAgentResolution, TicketIssue, TriageAgentSchema

        triage_mock = AsyncMock(
            return_value=TriageAgentSchema(
                issues=[TicketIssue(category="billing", urgency="medium", summary="Duplicate charge on invoice.")]
            )
        )
        chunk_id = str(uuid.uuid4())
        draft_mock = AsyncMock(
            return_value=DraftedAgentResolution(
                grounding_status="grounded",
                draft_text="We found the duplicate charge and can refund it.",
                citations=[chunk_id],
                uncovered_aspects="",
            )
        )

        notify_calls = []
        send_calls = []

        class FakeHitlAdapter:
            def __init__(self, tenant_id):
                self.tenant_id = tenant_id

            async def notify(self, message):
                notify_calls.append(message)

            async def send_reply(self, ticket, text):
                send_calls.append(text)
                return "outbound-hitl-1"

        ticket = NormalizedTicket(
            tenant_id=tenant_id,
            source="webhook",
            external_id=external_id,
            thread_ref="thr-hitl-1",
            sender="cust@example.com",
            subject="Duplicate charge",
            body="I was billed twice.",
        )

        with (
            patch("graph.nodes.triage_agent_node.rate_limited_ainvoke", new=triage_mock),
            patch(
                "graph.nodes.retrieval_node.retrieve_document_chunks",
                new=AsyncMock(return_value=[{"chunk_id": chunk_id, "chunk_text": "Refund policy...", "distance": 0.2}]),
            ),
            patch("graph.nodes.draft_agent_node.rate_limited_ainvoke", new=draft_mock),
            patch("graph.nodes.human_review.ADAPTER_REGISTRY", {"webhook": FakeHitlAdapter}),
            patch("graph.nodes.human_review.get_adapter", side_effect=lambda s, t: FakeHitlAdapter(t)),
        ):
            graph_before_restart = build_graph()
            paused_state = await execute_normalized_ticket(graph_before_restart, ticket, thread_id=thread_id)

        ticket_id = paused_state["ticket_id"]
        pre_pause_drafts = paused_state["draft_results"]
        assert len(notify_calls) == 1
        assert "Approve:" in notify_calls[0]
        assert len(send_calls) == 0  # Nothing sent before approval

        # Simulate process restart: build a brand new compiled graph from Postgres checkpointer
        graph_after_restart = build_graph()

        # Single-use DB guard: first claim succeeds, second fails
        assert await claim_proposal_decision(ticket_id, tenant_id, "approved", "email_link") is True
        assert await claim_proposal_decision(ticket_id, tenant_id, "approved", "email_link") is False

        with (
            patch("graph.nodes.triage_agent_node.rate_limited_ainvoke", new=triage_mock),
            patch("graph.nodes.draft_agent_node.rate_limited_ainvoke", new=draft_mock),
            patch("graph.nodes.auto_send.ADAPTER_REGISTRY", {"webhook": FakeHitlAdapter}),
            patch("graph.nodes.auto_send.get_adapter", side_effect=lambda s, t: FakeHitlAdapter(t)),
        ):
            resumed_state = await resume_graph(graph_after_restart, thread_id, action="approve", reviewer="email_link")

        # Verify no regenerate-on-resume bug: triage & draft LLM were only ever called once
        assert triage_mock.call_count == 1
        assert draft_mock.call_count == 1
        assert resumed_state["draft_results"] == pre_pause_drafts
        assert len(send_calls) == 1

        logs = await get_outbound_logs(ticket_id, tenant_id)
        assert len(logs) == 1
        assert logs[0]["message_id"] == "outbound-hitl-1"
    finally:
        if ticket_id is not None:
            await db_pool.execute("DELETE FROM outbound_log WHERE ticket_id = %s", (ticket_id,))
            await db_pool.execute("DELETE FROM proposals WHERE ticket_id = %s", (ticket_id,))
            await db_pool.execute("DELETE FROM ticket_issues WHERE ticket_id = %s", (ticket_id,))
            await db_pool.execute("DELETE FROM tickets WHERE id = %s", (ticket_id,))
        await db_pool.close_db_pool()


def test_phase15_hmac_token_roundtrip_and_tamper(monkeypatch):
    monkeypatch.setenv("APPROVAL_HMAC_SECRET", "hmac-secret")
    tid = uuid.uuid4()
    tok = create_approval_token(tid, "approve", "hash123")
    claims = verify_approval_token(tok)
    assert claims["ticket_id"] == str(tid)
    assert claims["action"] == "approve"

    with pytest.raises(ValueError):
        verify_approval_token(tok + "tampered")


def test_phase16_slack_interactions_single_use_and_update(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", "slack-sec")
    monkeypatch.delenv("SLACK_BOT_TOKEN", raising=False)

    from api.main import app

    tenant_id = uuid.UUID("ea452427-2c68-45a1-92f1-d7515e5d207f")
    tid = uuid.uuid4()
    interaction_payload = {
        "team": {"id": "T_TEAM_1"},
        "user": {"id": "U_REVIEWER"},
        "channel": {"id": "C_REVIEW"},
        "message": {"ts": "1700000010.000100"},
        "actions": [
            {
                "action_id": "approve_proposal",
                "value": json.dumps({"ticket_id": str(tid), "thread_id": "thr-1", "draft_hash": "h1"}),
            }
        ],
    }
    body = urlencode({"payload": json.dumps(interaction_payload)}).encode("utf-8")

    with (
        patch("api.main.init_db_pool", new=AsyncMock()),
        patch("api.main.close_db_pool", new=AsyncMock()),
        patch("api.main.build_graph", return_value=MagicMock()),
        patch("api.main.get_slack_tenant_by_team_id", new=AsyncMock(return_value=tenant_id)),
        patch("api.main.claim_proposal_decision", new=AsyncMock(side_effect=[True, False])) as claim_mock,
        patch("api.main.resume_graph", new=AsyncMock()) as resume_mock,
        patch.object(SlackAdapter, "update_review_message", new=AsyncMock()) as update_msg_mock,
    ):
        with TestClient(app) as client:
            bad = client.post("/webhooks/slack/interactions", content=body, headers={"X-Slack-Request-Timestamp": str(int(time.time())), "X-Slack-Signature": "v0=bad"})
            assert bad.status_code == 401

            headers = _sign_slack("slack-sec", int(time.time()), body)
            r1 = client.post("/webhooks/slack/interactions", content=body, headers=headers)
            assert r1.status_code == 200
            assert r1.json()["decided_by"] == "slack:U_REVIEWER"
            assert update_msg_mock.call_count == 1
            assert resume_mock.call_count == 1

            # Second click / retry does nothing
            r2 = client.post("/webhooks/slack/interactions", content=body, headers=headers)
            assert r2.status_code == 200
            assert r2.json() == {"ok": True, "already_decided": True}
            assert claim_mock.call_count == 2
            assert resume_mock.call_count == 1


@pytest.mark.asyncio
async def test_phase17_token_usage_logged_with_tenant_id():
    if sys.platform == "win32":
        import asyncio
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    tenant_id = uuid.UUID(os.getenv("TENANT_ID", "ea452427-2c68-45a1-92f1-d7515e5d207f"))
    await db_pool.init_db_pool()
    ticket_id = None
    try:
        from tools.database.ticket_actions import write_ticket
        ticket_id = await write_ticket("Token test", tenant_id, "usage", "low")
        await log_token_usage(ticket_id, tenant_id, "triage_agent", "gemini-3.5-flash-lite", 120, 40, 160)
        rows = await get_ticket_token_usage(ticket_id, tenant_id)
        assert len(rows) == 1
        assert rows[0]["total_tokens"] == 160
        assert rows[0]["node_name"] == "triage_agent"
    finally:
        if ticket_id is not None:
            await db_pool.execute("DELETE FROM token_usage_log WHERE ticket_id = %s", (ticket_id,))
            await db_pool.execute("DELETE FROM tickets WHERE id = %s", (ticket_id,))
        await db_pool.close_db_pool()
