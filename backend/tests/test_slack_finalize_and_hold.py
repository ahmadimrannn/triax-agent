import json
import time
import uuid
from unittest.mock import AsyncMock, patch
from urllib.parse import urlencode

import httpx
import pytest
from psycopg.types.json import Json

from api.dashboard_routes import get_review_queue
from api.main import app
from config.slack_config import SLACK_BOT_SCOPES
from graph.assembler import message_fingerprint
from graph.gate import GateBypassError, draft_fingerprint, route_after_gate, run_gate, verify_approval
from graph.graph_builder import build_graph
from graph.graph_executor import execute_normalized_ticket
from graph.nodes.auto_send import auto_send_node
from graph.nodes.human_review import human_review_node
from graph.schemas.schemas import DraftedAgentResolution, TicketIssue, TriageAgentSchema
from integrations.base import NormalizedTicket
from integrations.slack.client import SlackClient, encrypt_slack_token
from services.review_service import (
    enqueue_slack_review_refresh,
    submit_issue_decision,
)
from tools import db_pool
from tools.database.create_proposal import upsert_draft_proposal
from tools.database.outbound_log import get_outbound_logs
from tools.database.slack import get_slack_review_message
from tools.database.tenants import create_tenant
from tools.database.ticket_actions import write_ticket, write_ticket_issues
from utils.auth import AuthenticatedAdmin
from worker import process_one_job

SECRET = "slack-finalize-test-secret"
REVIEW_CHANNEL = "CREVIEW1"
CUSTOMER_CHANNEL = "C12345"
ORIGINAL_TS = "1700000000.000100"
REVIEW_TS = "1700000099.000111"
ALL_SCOPES = list(SLACK_BOT_SCOPES)


def _sign(body: bytes) -> dict[str, str]:
    import hashlib
    import hmac

    ts = str(int(time.time()))
    basestring = b"v0:" + ts.encode() + b":" + body
    sig = "v0=" + hmac.new(SECRET.encode(), basestring, hashlib.sha256).hexdigest()
    return {"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": sig}


class FakeSlack:
    def __init__(self):
        self.posted: list[dict] = []
        self.review_posts: list[dict] = []
        self.customer_posts: list[dict] = []
        self.updates: list[dict] = []
        self.views_open: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        body = json.loads(request.content.decode()) if request.content else {}
        if method == "chat.postMessage":
            self.posted.append(body)
            if body.get("channel") == REVIEW_CHANNEL:
                self.review_posts.append(body)
                return httpx.Response(200, json={"ok": True, "ts": REVIEW_TS})
            self.customer_posts.append(body)
            return httpx.Response(200, json={"ok": True, "ts": "1700000099.000222"})
        if method == "chat.update":
            self.updates.append(body)
            return httpx.Response(200, json={"ok": True, "ts": body.get("ts")})
        if method == "views.open":
            self.views_open.append(body)
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(200, json={"ok": True})

    def client(self) -> SlackClient:
        return SlackClient(transport=httpx.MockTransport(self.handler))


async def _setup_tenant(review_channel: str | None = REVIEW_CHANNEL):
    tenant_id = await create_tenant("Slack Finalize Tenant", f"sz-{uuid.uuid4().hex[:8]}")
    team_id = f"T{uuid.uuid4().hex[:8].upper()}"
    integration_id = await db_pool.insert_and_return_id(
        """
        INSERT INTO integrations (
            tenant_id, provider, status, external_account_id, external_name,
            access_token_encrypted, scopes, metadata, connected_at
        )
        VALUES (%s, 'slack', 'active', %s, 'Finalize Workspace', %s, %s, %s, now())
        RETURNING id
        """,
        (
            tenant_id,
            team_id,
            encrypt_slack_token("xoxb-finalize-token"),
            ALL_SCOPES,
            Json(
                {
                    "team_id": team_id,
                    "team_name": "Finalize Workspace",
                    "bot_user_id": "UBOTAPP",
                    "review_channel_id": review_channel,
                    "approver_slack_user_ids": ["UAPPROVER"],
                }
            ),
        ),
    )
    return tenant_id, integration_id, team_id


async def _setup_ticket(
    num_issues: int = 1,
    review_channel: str | None = REVIEW_CHANNEL,
    draft_texts: list[str] | None = None,
):
    tenant_id, integration_id, team_id = await _setup_tenant(review_channel)
    thread_id = f"thr-{uuid.uuid4()}"
    ticket_id = await write_ticket(
        ticket_text="Our webhook endpoint returns 401 since yesterday, and we were also charged twice for November.",
        tenant_id=tenant_id,
        category="billing",
        urgency="high",
        source="slack",
        external_id=f"{CUSTOMER_CHANNEL}:{ORIGINAL_TS}",
        thread_ref=ORIGINAL_TS,
        thread_id=thread_id,
        sender="Ada Customer",
        source_integration_id=integration_id,
        external_ticket_id=f"{CUSTOMER_CHANNEL}:{ORIGINAL_TS}",
        external_thread_id=ORIGINAL_TS,
        source_meta={"channel_id": CUSTOMER_CHANNEL, "channel_name": "triax-customers", "slack_user_id": "UCUST"},
    )
    issues = [
        {"category": "integration" if i == 0 else "billing", "urgency": "medium", "summary": f"Summary {i}"}
        for i in range(num_issues)
    ]
    await write_ticket_issues(ticket_id, issues)
    draft_text_list = draft_texts or [f"Draft reply {i}." for i in range(num_issues)]
    for i in range(num_issues):
        text = draft_text_list[i]
        await upsert_draft_proposal(
            tenant_id, ticket_id, str(i), issues[i]["category"], "medium", text, [], "grounded", []
        )
    if review_channel:
        await db_pool.execute(
            """
            INSERT INTO slack_review_messages (ticket_id, tenant_id, integration_id, channel_id, message_ts)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (ticket_id, tenant_id, integration_id, review_channel, REVIEW_TS),
        )
    return tenant_id, integration_id, ticket_id, team_id, thread_id


async def _cleanup(tenant_id: uuid.UUID) -> None:
    await db_pool.execute("DELETE FROM outbound_log WHERE ticket_id IN (SELECT id FROM tickets WHERE tenant_id = %s)", (tenant_id,))
    await db_pool.execute("DELETE FROM ticket_send_claims WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM issue_decisions WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM proposals WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM ticket_issues WHERE ticket_id IN (SELECT id FROM tickets WHERE tenant_id = %s)", (tenant_id,))
    await db_pool.execute("DELETE FROM slack_review_messages WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM jobs WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM inbound_events WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM tickets WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM integration_resources WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM integrations WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM tenant_admins WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM customer_merges WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM customer_identifiers WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM customers WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tenant_id,))


def _click_payload(team_id, ticket_id, issue_id="0", action_id="triax_approve"):
    return {
        "type": "block_actions",
        "team": {"id": team_id},
        "user": {"id": "UAPPROVER"},
        "channel": {"id": REVIEW_CHANNEL},
        "trigger_id": "trigger-1",
        "message": {"ts": REVIEW_TS},
        "actions": [
            {
                "action_id": action_id,
                "value": json.dumps({"ticket_id": str(ticket_id), "issue_id": issue_id}),
            }
        ],
    }


def _view_payload(team_id, ticket_id, issue_id="1", reason="Billing team will follow up"):
    return {
        "type": "view_submission",
        "team": {"id": team_id},
        "user": {"id": "UAPPROVER"},
        "view": {
            "private_metadata": json.dumps(
                {
                    "ticket_id": str(ticket_id),
                    "issue_id": issue_id,
                    "channel_id": REVIEW_CHANNEL,
                    "message_ts": REVIEW_TS,
                }
            ),
            "state": {"values": {"reason_block": {"reason_input": {"value": reason}}}},
        },
    }


async def _post(client, payload):
    body = urlencode({"payload": json.dumps(payload)}).encode("utf-8")
    return await client.post("/webhooks/slack/interactions", content=body, headers=_sign(body))


async def _pending_refresh_job(tenant_id: uuid.UUID):
    return await db_pool.fetch_one(
        """
        SELECT id, tenant_id, job_type, payload, status
        FROM jobs
        WHERE tenant_id = %s AND job_type = 'slack_review_refresh' AND status = 'pending'
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (tenant_id,),
    )


@pytest.mark.asyncio
async def test_two_issues_approve_one_reject_one_final_reply(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id = None
    try:
        tenant_id, integration_id, team_id = await _setup_tenant()
        from identity.customers import create_customer
        await create_customer(tenant_id, "Known Slack fixture", "slack_id", f"{team_id}:UCUST")
        fake = FakeSlack()
        fake_client = fake.client()

        chunk_id = str(uuid.uuid4())
        triage_resp = TriageAgentSchema(language="en", language_unsure=False,
            issues=[
                TicketIssue(category="integration", urgency="medium", summary="Webhook signing setup"),
                TicketIssue(category="billing", urgency="high", summary="Charged twice for November"),
            ]
        )

        async def fake_draft(runnable, prompt, **kwargs):
            if "Webhook signing setup" in prompt:
                return DraftedAgentResolution(
                    grounding_status="grounded",
                    draft_text="Verify your webhook signing secret in the dashboard.",
                    citations=[chunk_id],
                    uncovered_aspects="",
                )
            return DraftedAgentResolution(
                grounding_status="grounded",
                draft_text="We have refunded the duplicate November charge.",
                citations=[chunk_id],
                uncovered_aspects="",
            )

        thread_id = str(uuid.uuid4())
        ticket = NormalizedTicket(
            tenant_id=tenant_id,
            source="slack",
            external_id=f"{CUSTOMER_CHANNEL}:{ORIGINAL_TS}",
            external_ticket_id=f"{CUSTOMER_CHANNEL}:{ORIGINAL_TS}",
            external_thread_id=ORIGINAL_TS,
            thread_ref=ORIGINAL_TS,
            sender="Ada Customer",
            subject="",
            body="How do I configure webhook signing and review my November invoice?",
            metadata={"channel_id": CUSTOMER_CHANNEL, "thread_ts": ORIGINAL_TS, "slack_user_id": "UCUST"},
            source_integration_id=integration_id,
            source_meta={"channel_id": CUSTOMER_CHANNEL, "channel_name": "triax-customers"},
            safety_context={"native_thread": f"{CUSTOMER_CHANNEL}:{ORIGINAL_TS}", "sender_id": "UCUST", "identity_facts": {"identifier_type": "slack_id", "value": f"{team_id}:UCUST", "proof_source": "slack_signed"}},
            provider_message_id=ORIGINAL_TS,
        )

        graph = build_graph()
        with (
            patch("integrations.slack.adapter.get_slack_client", return_value=fake_client),
            patch("api.slack_routes.get_slack_client", return_value=fake_client),
            patch("worker.get_slack_client", return_value=fake_client),
            patch("graph.nodes.triage_agent_node.rate_limited_ainvoke", new=AsyncMock(return_value=triage_resp)),
            patch(
                "graph.nodes.retrieval_node.retrieve_document_chunks",
                new=AsyncMock(return_value=[{"chunk_id": chunk_id, "chunk_text": "Refund and webhook policy.", "distance": 0.1}]),
            ),
            patch("graph.nodes.draft_agent_node.rate_limited_ainvoke", side_effect=fake_draft),
        ):
            paused = await execute_normalized_ticket(graph, ticket, thread_id=thread_id)

        ticket_id = paused["ticket_id"]
        assert len(fake.review_posts) == 1, {"intake": paused.get("intake_safety"), "gate": paused.get("gate_decision"), "language": paused.get("language")}
        assert fake.customer_posts == []
        initial_clicks = [
            el.get("action_id")
            for b in fake.review_posts[0]["blocks"]
            if b.get("type") == "actions"
            for el in b.get("elements", [])
        ]
        assert initial_clicks.count("triax_approve") == 2

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            with patch("api.slack_routes.get_slack_client", return_value=fake_client):
                from tools.database.conversations import approval_ref
                review_ref = approval_ref(paused["turn_id"], paused["turn_revision"])
                payload = _click_payload(team_id, ticket_id, issue_id="0", action_id="triax_approve")
                value = json.loads(payload["actions"][0]["value"])
                value["review_ref"] = review_ref
                payload["actions"][0]["value"] = json.dumps(value)
                r1 = await _post(client, payload)
                assert r1.status_code == 200 and r1.json() == {"ok": True}

        job1 = await _pending_refresh_job(tenant_id)
        with (
            patch("worker.get_slack_client", return_value=fake_client),
            patch("integrations.slack.adapter.get_slack_client", return_value=fake_client),
        ):
            await process_one_job(graph, dict(job1))

        # One of two decided: nothing is sent to the customer yet.
        assert fake.customer_posts == []
        assert await get_outbound_logs(ticket_id, tenant_id) == []
        assert await db_pool.fetch_all("SELECT ticket_id FROM ticket_send_claims WHERE tenant_id = %s", (tenant_id,)) == []
        assert len(fake.updates) == 1
        mid_blob = json.dumps(fake.updates[0]["blocks"])
        assert "Approved by <@UAPPROVER>" in mid_blob
        assert "Pending" in mid_blob
        assert "triax_approve" in mid_blob

        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            with patch("api.slack_routes.get_slack_client", return_value=fake_client):
                payload = _view_payload(team_id, ticket_id, issue_id="1", reason="Billing team will follow up")
                metadata = json.loads(payload["view"]["private_metadata"])
                metadata["review_ref"] = review_ref
                payload["view"]["private_metadata"] = json.dumps(metadata)
                r2 = await _post(client, payload)
                assert r2.status_code == 200 and r2.text == ""

        job2 = await _pending_refresh_job(tenant_id)
        with (
            patch("worker.get_slack_client", return_value=fake_client),
            patch("integrations.slack.adapter.get_slack_client", return_value=fake_client),
        ):
            await process_one_job(graph, dict(job2))

        expected = (
            "Hi there,\n\n"
            "Verify your webhook signing secret in the dashboard.\n\n"
            "We are looking into Charged twice for November and a team member will follow up with you directly.\n\n"
            "Best regards,\nSupport Team"
        )
        assert len(fake.customer_posts) == 1
        reply = fake.customer_posts[0]
        assert reply["channel"] == CUSTOMER_CHANNEL
        assert reply["thread_ts"] == ORIGINAL_TS
        assert reply["text"] == expected
        assert reply["text"].count("Hi there,") == 1
        assert reply["text"].count("Best regards,\nSupport Team") == 1
        assert reply["text"].count("We are looking into Charged twice for November") == 1
        assert "refunded the duplicate November charge" not in reply["text"]

        logs = await get_outbound_logs(ticket_id, tenant_id)
        assert len(logs) == 1
        claim = await db_pool.fetch_one(
            "SELECT c.status, c.final_message, c.final_hash FROM conversation_turn_claims c JOIN conversation_turns v ON v.id=c.turn_id JOIN tickets t ON t.id=v.ticket_id WHERE t.tenant_id=%s AND t.id=%s",
            (tenant_id, ticket_id),
        )
        assert claim["status"] == "sent"
        assert claim["final_message"] == expected
        assert claim["final_hash"] == message_fingerprint(expected)
        assert claim["final_hash"] != message_fingerprint("Verify your webhook signing secret in the dashboard.")

        ticket_row = await db_pool.fetch_one(
            "SELECT status FROM tickets WHERE id = %s AND tenant_id = %s", (ticket_id, tenant_id)
        )
        assert ticket_row["status"] == "partially_resolved"

        assert len(fake.updates) == 2
        final_blocks = json.dumps(fake.updates[1]["blocks"])
        assert "triax_approve" not in final_blocks and "triax_reject" not in final_blocks
        assert "Reply sent" in final_blocks
        assert "Approved by <@UAPPROVER>" in final_blocks
        assert "Rejected by <@UAPPROVER>: Billing team will follow up" in final_blocks
    finally:
        if tenant_id:
            await _cleanup(tenant_id)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_not_all_decided_sends_nothing():
    await db_pool.init_db_pool()
    tenant_id, integration_id, ticket_id, _, _ = await _setup_ticket(num_issues=2)
    fake = FakeSlack()
    fake_client = fake.client()
    try:
        await submit_issue_decision(
            ticket_id=ticket_id,
            issue_id="0",
            tenant_id=tenant_id,
            action="approve",
            decided_by="slack:UAPPROVER",
        )
        await enqueue_slack_review_refresh(ticket_id, tenant_id)
        job = await _pending_refresh_job(tenant_id)
        with (
            patch("worker.get_slack_client", return_value=fake_client),
            patch("services.review_service.resume_graph", new=AsyncMock(side_effect=AssertionError("not all decided"))),
        ):
            await process_one_job(object(), dict(job))

        assert fake.customer_posts == []
        assert await get_outbound_logs(ticket_id, tenant_id) == []
        assert await db_pool.fetch_all("SELECT ticket_id FROM ticket_send_claims WHERE tenant_id = %s", (tenant_id,)) == []
        assert len(fake.updates) == 1
        blob = json.dumps(fake.updates[0]["blocks"])
        assert "Approved by <@UAPPROVER>" in blob
        assert "Pending" in blob
        assert "triax_approve" in blob
    finally:
        await _cleanup(tenant_id)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_all_rejected_sends_nothing_ticket_needs_human_reply():
    await db_pool.init_db_pool()
    tenant_id, _, ticket_id, _, _ = await _setup_ticket(num_issues=1)
    fake = FakeSlack()
    fake_client = fake.client()
    try:
        await submit_issue_decision(
            ticket_id=ticket_id,
            issue_id="0",
            tenant_id=tenant_id,
            action="reject",
            decided_by="slack:UAPPROVER",
            reject_reason="Not covered by documentation",
        )
        await enqueue_slack_review_refresh(ticket_id, tenant_id)
        job = await _pending_refresh_job(tenant_id)
        with (
            patch("worker.get_slack_client", return_value=fake_client),
            patch(
                "services.review_service.resume_graph",
                new=AsyncMock(return_value={"ok": True}),
            ) as resume_mock,
        ):
            await process_one_job(object(), dict(job))

        assert fake.customer_posts == []
        assert await get_outbound_logs(ticket_id, tenant_id) == []
        args = resume_mock.call_args.args
        kwargs = resume_mock.call_args.kwargs
        assert args[2] == "reject"
        assert kwargs.get("final_message") is None

        claim = await db_pool.fetch_one(
            "SELECT status, final_message FROM ticket_send_claims WHERE tenant_id = %s AND ticket_id = %s",
            (tenant_id, ticket_id),
        )
        assert claim["status"] == "no_send"
        assert claim["final_message"] is None
        ticket_row = await db_pool.fetch_one(
            "SELECT status FROM tickets WHERE id = %s AND tenant_id = %s", (ticket_id, tenant_id)
        )
        assert ticket_row["status"] == "needs_human_reply"

        assert len(fake.updates) == 1
        blob = json.dumps(fake.updates[0]["blocks"])
        assert "triax_approve" not in blob and "triax_reject" not in blob
        assert "Closed without a reply" in blob
    finally:
        await _cleanup(tenant_id)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_hold_sends_nothing_to_customer_channel():
    await db_pool.init_db_pool()
    tenant_id, integration_id, ticket_id, _, _ = await _setup_ticket(num_issues=1)
    fake = FakeSlack()
    fake_client = fake.client()
    try:
        state = {
            "tenant_id": tenant_id,
            "ticket_id": ticket_id,
            "source": "slack",
            "source_integration_id": integration_id,
            "ticket_text": "Our webhook endpoint returns 401.",
            "ticket_meta": {"channel_id": CUSTOMER_CHANNEL},
            "source_meta": {"channel_id": CUSTOMER_CHANNEL, "channel_name": "triax-customers"},
            "issues": [{"category": "billing", "urgency": "high", "summary": "Billing question"}],
            "draft_results": [
                {
                    "issue_id": "0",
                    "grounding_status": "grounded",
                    "draft_text": "Draft reply held for review.",
                    "citations": [],
                    "uncovered_aspects": [],
                }
            ],
            "gate_decision": {"route": "human_review", "reasons": ["category 'billing' is always reviewed"], "ticket_score": 0.2, "threshold": 0.5},
        }
        with (
            patch("integrations.slack.adapter.get_slack_client", return_value=fake_client),
            patch("graph.nodes.human_review.interrupt", return_value={"action": "reject", "reviewer": "test"}),
        ):
            await human_review_node(state)

        assert len(fake.review_posts) == 1
        assert fake.review_posts[0]["channel"] == REVIEW_CHANNEL
        assert fake.customer_posts == []
        assert all(p["channel"] != CUSTOMER_CHANNEL for p in fake.posted)
        assert await get_outbound_logs(ticket_id, tenant_id) == []
        assert await db_pool.fetch_all("SELECT ticket_id FROM ticket_send_claims WHERE tenant_id = %s", (tenant_id,)) == []
    finally:
        await _cleanup(tenant_id)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_gate_crash_sends_nothing():
    crashed = run_gate(
        [None],  # a malformed issue crashes the gate logic, which must fail closed
        {},
        [],
    )
    assert crashed["route"] == "human_review"
    assert route_after_gate({"gate_decision": crashed}) == "human_review"
    assert any("gate_error" in r for r in crashed["reasons"])

    await db_pool.init_db_pool()
    tenant_id, integration_id, ticket_id, _, _ = await _setup_ticket(num_issues=1)
    fake = FakeSlack()
    fake_client = fake.client()
    try:
        state = {
            "tenant_id": tenant_id,
            "ticket_id": ticket_id,
            "source": "slack",
            "source_integration_id": integration_id,
            "ticket_text": "Broken ticket that crashed the gate.",
            "ticket_meta": {"channel_id": CUSTOMER_CHANNEL},
            "source_meta": {"channel_id": CUSTOMER_CHANNEL},
            "issues": [{"category": "integration", "urgency": "medium", "summary": "Crash"}],
            "draft_results": [{"issue_id": "0", "grounding_status": "grounded", "draft_text": "Draft.", "citations": []}],
            "gate_decision": crashed,
        }
        with (
            patch("integrations.slack.adapter.get_slack_client", return_value=fake_client),
            patch("graph.nodes.human_review.interrupt", return_value={"action": "reject", "reviewer": "test"}),
        ):
            await human_review_node(state)

        assert fake.customer_posts == []
        assert await get_outbound_logs(ticket_id, tenant_id) == []
    finally:
        await _cleanup(tenant_id)
        await db_pool.close_db_pool()


def test_billing_category_always_held():
    chunk_id = str(uuid.uuid4())
    issues = [{"category": "billing", "urgency": "high", "summary": "Duplicate charge"}]
    chunks = {"0": [{"chunk_id": chunk_id, "chunk_text": "Refund policy.", "distance": 0.1}]}
    drafts = [
        {
            "issue_id": "0",
            "category": "billing",
            "status": "ok",
            "grounding_status": "grounded",
            "draft_text": "We refunded your charge.",
            "citations": [chunk_id],
            "uncovered_aspects": [],
        }
    ]
    decision = run_gate(issues, chunks, drafts)
    assert decision["route"] == "human_review"
    assert any("category 'billing' is always reviewed" in r for r in decision["reasons"])
    assert route_after_gate({"gate_decision": decision}) == "human_review"
    with pytest.raises(GateBypassError):
        verify_approval({"gate_decision": decision, "draft_results": drafts})


@pytest.mark.asyncio
async def test_missing_review_channel_posts_nothing_to_slack_and_keeps_dashboard_row():
    await db_pool.init_db_pool()
    tenant_id, integration_id, ticket_id, _, _ = await _setup_ticket(num_issues=1, review_channel=None)
    fake = FakeSlack()
    fake_client = fake.client()
    try:
        state = {
            "tenant_id": tenant_id,
            "ticket_id": ticket_id,
            "source": "slack",
            "source_integration_id": integration_id,
            "ticket_text": "Held ticket with no review channel.",
            "ticket_meta": {"channel_id": CUSTOMER_CHANNEL},
            "source_meta": {"channel_id": CUSTOMER_CHANNEL},
            "issues": [{"category": "billing", "urgency": "high", "summary": "Draft 0"}],
            "draft_results": [{"issue_id": "0", "grounding_status": "grounded", "draft_text": "Draft reply 0."}],
            "gate_decision": {"route": "human_review", "reasons": ["billing"], "ticket_score": 0.2, "threshold": 0.5},
        }
        with (
            patch("integrations.slack.adapter.get_slack_client", return_value=fake_client),
            patch("graph.nodes.human_review.interrupt", return_value={"action": "reject", "reviewer": "test"}),
        ):
            await human_review_node(state)

        assert fake.posted == []
        assert fake.updates == []
        assert await get_slack_review_message(ticket_id, tenant_id) is None
        assert await get_outbound_logs(ticket_id, tenant_id) == []

        admin = AuthenticatedAdmin(
            admin_id=uuid.uuid4(), tenant_id=tenant_id, email="admin@test.com", name="Admin", role="admin"
        )
        queue = await get_review_queue(admin=admin)
        items = queue["items"]
        assert len(items) == 1
        assert items[0]["ticket_id"] == str(ticket_id)
        assert items[0]["ticket_source"] == "slack"
    finally:
        await _cleanup(tenant_id)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_shadow_mode_sends_nothing():
    drafts = [{"issue_id": "0", "draft_text": "Would send this draft."}]
    state = {
        "tenant_id": uuid.uuid4(),
        "ticket_id": uuid.uuid4(),
        "source": "slack",
        "external_id": "C1:1700000000.1",
        "thread_ref": "1700000000.1",
        "external_thread_id": "1700000000.1",
        "draft_results": drafts,
        "tenant_config": {"mode": "shadow"},
        "gate_decision": {
            "route": "auto_send",
            "reasons": [],
            "ticket_score": 0.1,
            "threshold": 0.5,
            "draft_hash": draft_fingerprint(drafts),
        },
    }
    with (
        patch("graph.nodes.auto_send.get_adapter", side_effect=AssertionError("shadow must not send")),
        patch("integrations.slack.client.SlackClient.post_message", new=AsyncMock(side_effect=AssertionError("shadow must not call Slack"))),
    ):
        out = await auto_send_node(state)
    assert "Shadow mode" in out["auto_send_reason"]
