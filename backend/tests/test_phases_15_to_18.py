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
            return_value=TriageAgentSchema(language="en", language_unsure=False,
                issues=[TicketIssue(category="billing", urgency="medium", summary="Duplicate charge on invoice.")]
            )
        )
        chunk_id = str(uuid.uuid4())
        draft_mock = AsyncMock(
            return_value=DraftedAgentResolution(
                grounding_status="grounded",
                draft_text="Please review the duplicate charge on your invoice.",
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
            safety_context={"native_thread": "thr-hitl-1", "sender_id": "cust@example.com"},
            provider_message_id=external_id,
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

        # Phase 33 links bind approval to the active turn and revision.
        from services.review_service import decide_turn_from_link, ReviewDecisionError
        from tools.database.conversations import active_turn_review, approval_ref
        active = await active_turn_review(ticket_id, tenant_id)
        assert active is not None
        review_ref = approval_ref(active["turn_id"], active["revision"])

        with (
            patch("graph.nodes.triage_agent_node.rate_limited_ainvoke", new=triage_mock),
            patch("graph.nodes.draft_agent_node.rate_limited_ainvoke", new=draft_mock),
            patch("graph.nodes.auto_send.ADAPTER_REGISTRY", {"webhook": FakeHitlAdapter}),
            patch("graph.nodes.auto_send.get_adapter", side_effect=lambda s, t: FakeHitlAdapter(t)),
        ):
            resumed = await decide_turn_from_link(graph=graph_after_restart, ticket_id=ticket_id, tenant_id=tenant_id,
                                                  action="approve", review_ref=review_ref, draft_hash=active["draft_hash"])
            assert resumed["sent"] is True
            with pytest.raises(ReviewDecisionError):
                await decide_turn_from_link(graph=graph_after_restart, ticket_id=ticket_id, tenant_id=tenant_id,
                                            action="approve", review_ref=review_ref, draft_hash=active["draft_hash"])

        # Restart and approval must not regenerate the model drafts.
        assert triage_mock.call_count == 1
        assert draft_mock.call_count == 0
        assert len(pre_pause_drafts) == 1
        assert "registered email" in pre_pause_drafts[0]["draft_text"]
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


@pytest.mark.asyncio
async def test_phase16_slack_interactions_single_use_and_update(monkeypatch):
    import httpx
    from psycopg.types.json import Json
    from tools.database.tenants import create_tenant
    from tools.database.create_proposal import upsert_draft_proposal
    from tools.database.ticket_actions import write_ticket, write_ticket_issues
    from integrations.slack.client import encrypt_slack_token

    monkeypatch.setenv("SLACK_SIGNING_SECRET", "slack-sec")

    from api.main import app

    await db_pool.init_db_pool()
    tenant_id = None
    try:
        tenant_id = await create_tenant("Phase16 Slack", f"p16-{uuid.uuid4().hex[:8]}")
        team_id = f"T{uuid.uuid4().hex[:8].upper()}"
        integration_id = await db_pool.insert_and_return_id(
            """
            INSERT INTO integrations (tenant_id, provider, status, external_account_id, external_name,
                access_token_encrypted, scopes, metadata, connected_at)
            VALUES (%s, 'slack', 'active', %s, 'Phase16 Workspace', %s, %s, %s, now())
            RETURNING id
            """,
            (
                tenant_id,
                team_id,
                encrypt_slack_token("xoxb-phase16"),
                ["chat:write"],
                Json(
                    {
                        "team_id": team_id,
                        "team_name": "Phase16 Workspace",
                        "bot_user_id": "UBOT",
                        "review_channel_id": "CREVIEW1",
                        "approver_slack_user_ids": ["UREVIEWER"],
                    }
                ),
            ),
        )
        ticket_id = await write_ticket(
            ticket_text="Webhook failing",
            tenant_id=tenant_id,
            category="integration",
            urgency="medium",
            source="slack",
            external_id="C1:1700000010.000100",
            thread_ref="1700000010.000100",
            thread_id="thr-phase16",
            sender="Customer",
            source_integration_id=integration_id,
            external_ticket_id="C1:1700000010.000100",
            external_thread_id="1700000010.000100",
        )
        await write_ticket_issues(
            ticket_id, [{"category": "integration", "urgency": "medium", "summary": "Webhook failing"}]
        )
        await upsert_draft_proposal(
            tenant_id, ticket_id, "0", "integration", "medium", "Check your webhook secret.",
            [], "grounded", [],
        )
        await db_pool.execute(
            "INSERT INTO slack_review_messages (ticket_id, tenant_id, integration_id, channel_id, message_ts) VALUES (%s, %s, %s, 'CREVIEW1', '1700000010.000200')",
            (ticket_id, tenant_id, integration_id),
        )

        interaction_payload = {
            "type": "block_actions",
            "team": {"id": team_id},
            "user": {"id": "UREVIEWER"},
            "channel": {"id": "CREVIEW1"},
            "message": {"ts": "1700000010.000200"},
            "actions": [
                {
                    "action_id": "triax_approve",
                    "value": json.dumps({"ticket_id": str(ticket_id), "issue_id": "0"}),
                }
            ],
        }
        body = urlencode({"payload": json.dumps(interaction_payload)}).encode("utf-8")

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            bad = await client.post(
                "/webhooks/slack/interactions",
                content=body,
                headers={"X-Slack-Request-Timestamp": str(int(time.time())), "X-Slack-Signature": "v0=bad"},
            )
            assert bad.status_code == 401

            headers = _sign_slack("slack-sec", int(time.time()), body)
            r1 = await client.post("/webhooks/slack/interactions", content=body, headers=headers)
            assert r1.status_code == 200
            assert r1.json() == {"ok": True}

            decision = await db_pool.fetch_one(
                "SELECT decision, decided_by FROM issue_decisions WHERE ticket_id = %s AND tenant_id = %s AND issue_id = '0'",
                (ticket_id, tenant_id),
            )
            assert decision["decision"] == "approved"
            assert decision["decided_by"] == "slack:UREVIEWER"

            refresh_jobs = await db_pool.fetch_all(
                "SELECT id FROM jobs WHERE tenant_id = %s AND job_type = 'slack_review_refresh'",
                (tenant_id,),
            )
            assert len(refresh_jobs) == 1

            # Decisions can still change before the reply is claimed.
            r2 = await client.post("/webhooks/slack/interactions", content=body, headers=headers)
            assert r2.status_code == 200
            assert r2.json() == {"ok": True}

            # Once sent, the stale click is refused with an ephemeral message.
            await db_pool.execute(
                "INSERT INTO ticket_send_claims (ticket_id, tenant_id, status, final_message, final_hash, claimed_by) VALUES (%s, %s, 'sent', 'Hi', 'h', 'slack:UREVIEWER')",
                (ticket_id, tenant_id),
            )
            r3 = await client.post("/webhooks/slack/interactions", content=body, headers=headers)
            assert r3.status_code == 200
            assert r3.json()["response_type"] == "ephemeral"
            assert r3.json()["text"] == "Already sent"
            refresh_jobs = await db_pool.fetch_all(
                "SELECT id FROM jobs WHERE tenant_id = %s AND job_type = 'slack_review_refresh'",
                (tenant_id,),
            )
            assert len(refresh_jobs) == 3
    finally:
        if tenant_id is not None:
            await db_pool.execute("DELETE FROM jobs WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM slack_review_messages WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM ticket_send_claims WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM issue_decisions WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM proposals WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM ticket_issues WHERE ticket_id IN (SELECT id FROM tickets WHERE tenant_id = %s)", (tenant_id,))
            await db_pool.execute("DELETE FROM tickets WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM integrations WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tenant_id,))
        await db_pool.close_db_pool()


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
