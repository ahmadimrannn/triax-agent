import json
import time
import uuid
from unittest.mock import AsyncMock, patch
from urllib.parse import urlencode

import httpx
import pytest
from psycopg.types.json import Json

from api.main import app
from config.slack_config import SLACK_BOT_SCOPES
from graph.graph_builder import build_graph
from graph.graph_executor import execute_normalized_ticket
from graph.schemas.schemas import DraftedAgentResolution, TicketIssue, TriageAgentSchema
from integrations.base import NormalizedTicket
from integrations.slack.client import SlackClient, encrypt_slack_token
from tools import db_pool
from tools.database.admins import create_tenant_admin, get_admin_by_email
from tools.database.create_proposal import upsert_draft_proposal
from tools.database.outbound_log import get_outbound_logs
from tools.database.slack import get_slack_review_message
from tools.database.tenants import create_tenant
from tools.database.ticket_actions import write_ticket, write_ticket_issues
from utils.auth import create_access_token
from worker import process_one_job

SECRET = "slack-interactions-test-secret"
REVIEW_CHANNEL = "CREVIEW1"
CUSTOMER_CHANNEL = "C12345"
ORIGINAL_TS = "1700000000.000100"
REVIEW_TS = "1700000099.000001"
ALL_SCOPES = list(SLACK_BOT_SCOPES)


def _sign(body: bytes) -> dict[str, str]:
    ts = str(int(time.time()))
    import hashlib
    import hmac

    basestring = b"v0:" + ts.encode() + b":" + body
    sig = "v0=" + hmac.new(SECRET.encode(), basestring, hashlib.sha256).hexdigest()
    return {"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": sig}


class FlowSlack:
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
            return httpx.Response(200, json={"ok": True, "ts": "1700000099.000002"})
        if method == "chat.update":
            self.updates.append(body)
            return httpx.Response(200, json={"ok": True, "ts": body.get("ts")})
        if method == "views.open":
            self.views_open.append(body)
            return httpx.Response(200, json={"ok": True})
        if method == "users.info":
            return httpx.Response(200, json={"ok": True, "user": {"id": "UCUST", "profile": {"display_name": "Ada Customer"}}})
        if method == "conversations.info":
            return httpx.Response(200, json={"ok": True, "channel": {"id": CUSTOMER_CHANNEL, "name": "triax-customers"}})
        return httpx.Response(200, json={"ok": True})

    def client(self) -> SlackClient:
        return SlackClient(transport=httpx.MockTransport(self.handler))


async def _setup(
    tenant_name: str = "Slack Interactions Tenant",
    *,
    num_issues: int = 1,
    review_channel: str = REVIEW_CHANNEL,
    approvers: list[str] | None = None,
):
    tenant_id = await create_tenant(tenant_name, f"si-{uuid.uuid4().hex[:8]}")
    team_id = f"T{uuid.uuid4().hex[:8].upper()}"
    integration_id = await db_pool.insert_and_return_id(
        """
        INSERT INTO integrations (
            tenant_id, provider, status, external_account_id, external_name,
            access_token_encrypted, scopes, metadata, connected_at
        )
        VALUES (%s, 'slack', 'active', %s, 'Interactions Workspace', %s, %s, %s, now())
        RETURNING id
        """,
        (
            tenant_id,
            team_id,
            encrypt_slack_token("xoxb-interactions-token"),
            ALL_SCOPES,
            Json(
                {
                    "team_id": team_id,
                    "team_name": "Interactions Workspace",
                    "bot_user_id": "UBOTAPP",
                    "review_channel_id": review_channel,
                    "approver_slack_user_ids": approvers if approvers is not None else ["UAPPROVER"],
                }
            ),
        ),
    )
    ticket_id = await write_ticket(
        ticket_text="Our webhook calls have been failing with a 401 since yesterday.",
        tenant_id=tenant_id,
        category="integration",
        urgency="medium",
        source="slack",
        external_id=f"{CUSTOMER_CHANNEL}:{ORIGINAL_TS}",
        thread_ref=ORIGINAL_TS,
        thread_id=f"thr-{uuid.uuid4()}",
        sender="Ada Customer",
        source_integration_id=integration_id,
        external_ticket_id=f"{CUSTOMER_CHANNEL}:{ORIGINAL_TS}",
        external_thread_id=ORIGINAL_TS,
        source_meta={"channel_id": CUSTOMER_CHANNEL, "channel_name": "triax-customers", "slack_user_id": "UCUST"},
    )
    # Legacy review rows still require a confidently detected trigger language.
    await db_pool.execute("INSERT INTO conversation_turns (id, ticket_id) VALUES (%s, %s)", (ticket_id, ticket_id))
    message_id = await db_pool.insert_and_return_id(
        """INSERT INTO conversation_messages (ticket_id, turn_id, tenant_id, direction, sender_role, body,
                                                detected_language, language_confident)
           VALUES (%s, %s, %s, 'inbound', 'customer', 'Webhook issue', 'en', true) RETURNING id""",
        (ticket_id, ticket_id, tenant_id),
    )
    await db_pool.execute("UPDATE conversation_turns SET trigger_message_id=%s WHERE id=%s", (message_id, ticket_id))
    await db_pool.execute("UPDATE tickets SET active_turn_id=%s WHERE id=%s AND tenant_id=%s", (ticket_id, ticket_id, tenant_id))
    issues = [
        {"category": "integration", "urgency": "medium", "summary": f"Issue {i}"} for i in range(num_issues)
    ]
    await write_ticket_issues(ticket_id, issues)
    for i in range(num_issues):
        await upsert_draft_proposal(
            tenant_id,
            ticket_id,
            str(i),
            "integration",
            "medium",
            f"Grounded draft reply for issue {i}.",
            [],
            "grounded",
            [],
        )
    await db_pool.execute(
        """
        INSERT INTO slack_review_messages (ticket_id, tenant_id, integration_id, channel_id, message_ts)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (ticket_id, tenant_id, integration_id, review_channel, REVIEW_TS),
    )
    return tenant_id, integration_id, ticket_id, team_id


async def _cleanup(tenant_ids: list[uuid.UUID]) -> None:
    for tenant_id in tenant_ids:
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


def _click_payload(
    team_id: str,
    ticket_id,
    *,
    issue_id: str = "0",
    action_id: str = "triax_approve",
    channel: str = REVIEW_CHANNEL,
    user: str = "UAPPROVER",
    trigger_id: str = "trigger-123",
    message_ts: str = REVIEW_TS,
) -> dict:
    return {
        "type": "block_actions",
        "team": {"id": team_id},
        "user": {"id": user},
        "channel": {"id": channel},
        "trigger_id": trigger_id,
        "message": {"ts": message_ts},
        "actions": [
            {
                "action_id": action_id,
                "value": json.dumps({"ticket_id": str(ticket_id), "issue_id": issue_id}),
            }
        ],
    }


def _view_payload(
    team_id: str,
    ticket_id,
    *,
    issue_id: str = "0",
    reason: str = "Duplicate charge on the November invoice",
    user: str = "UAPPROVER",
    channel: str = REVIEW_CHANNEL,
    message_ts: str = REVIEW_TS,
) -> dict:
    return {
        "type": "view_submission",
        "team": {"id": team_id},
        "user": {"id": user},
        "view": {
            "private_metadata": json.dumps(
                {
                    "ticket_id": str(ticket_id),
                    "issue_id": issue_id,
                    "channel_id": channel,
                    "message_ts": message_ts,
                }
            ),
            "state": {
                "values": {
                    "reason_block": {"reason_input": {"value": reason}},
                }
            },
        },
    }


async def _post_interaction(client: httpx.AsyncClient, payload: dict):
    body = urlencode({"payload": json.dumps(payload)}).encode("utf-8")
    return await client.post("/webhooks/slack/interactions", content=body, headers=_sign(body))


async def _refresh_jobs(tenant_id: uuid.UUID) -> list[dict]:
    return await db_pool.fetch_all(
        """
        SELECT id, tenant_id, job_type, payload, status
        FROM jobs
        WHERE tenant_id = %s AND job_type = 'slack_review_refresh'
        ORDER BY created_at ASC
        """,
        (tenant_id,),
    )


@pytest.mark.asyncio
async def test_click_from_wrong_channel_rejected(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id, _, ticket_id, team_id = await _setup()
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await _post_interaction(
                client, _click_payload(team_id, ticket_id, channel="C_WRONG")
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["response_type"] == "ephemeral"
            assert data["text"] == "You can't review this"

        assert await db_pool.fetch_all("SELECT id FROM issue_decisions WHERE tenant_id = %s", (tenant_id,)) == []
        assert await _refresh_jobs(tenant_id) == []
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_click_from_non_approver_rejected(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id, _, ticket_id, team_id = await _setup()
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await _post_interaction(
                client, _click_payload(team_id, ticket_id, user="USTRANGER")
            )
            assert resp.status_code == 200
            assert resp.json()["response_type"] == "ephemeral"
            assert resp.json()["text"] == "You can't review this"

        assert await db_pool.fetch_all("SELECT id FROM issue_decisions WHERE tenant_id = %s", (tenant_id,)) == []
        assert await _refresh_jobs(tenant_id) == []
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_click_with_other_tenants_team_rejected(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_a, _, ticket_a, _ = await _setup("Other Tenant A")
    tenant_b, _, _, team_b = await _setup("Other Tenant B")
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Team B's workspace clicks a button that belongs to tenant A's ticket.
            resp = await _post_interaction(client, _click_payload(team_b, ticket_a))
            assert resp.status_code == 200
            assert resp.json()["response_type"] == "ephemeral"
            assert resp.json()["text"] == "You can't review this"

        assert await db_pool.fetch_all("SELECT id FROM issue_decisions WHERE tenant_id = %s", (tenant_a,)) == []
        assert await db_pool.fetch_all("SELECT id FROM issue_decisions WHERE tenant_id = %s", (tenant_b,)) == []
        assert await _refresh_jobs(tenant_a) == []
        assert await _refresh_jobs(tenant_b) == []
    finally:
        await _cleanup([tenant_a, tenant_b])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_approve_records_decision_with_slack_reviewer_identity(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id, _, ticket_id, team_id = await _setup()
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await _post_interaction(client, _click_payload(team_id, ticket_id, action_id="triax_approve"))
            assert resp.status_code == 200
            assert resp.json() == {"ok": True}

        row = await db_pool.fetch_one(
            "SELECT decision, decided_by FROM issue_decisions WHERE tenant_id = %s AND ticket_id = %s AND issue_id = '0'",
            (tenant_id, ticket_id),
        )
        assert row["decision"] == "approved"
        assert row["decided_by"] == "slack:UAPPROVER"
        jobs = await _refresh_jobs(tenant_id)
        assert len(jobs) == 1
        assert jobs[0]["payload"]["ticket_id"] == str(ticket_id)
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_reject_opens_modal(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id, _, ticket_id, team_id = await _setup()
    fake = FlowSlack()
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            with patch("services.slack_handlers.get_slack_client", return_value=fake.client()):
                resp = await _post_interaction(
                    client,
                    _click_payload(team_id, ticket_id, action_id="triax_reject", trigger_id="trigger-xyz"),
                )
                assert resp.status_code == 200
                assert resp.json() == {"ok": True}

        assert len(fake.views_open) == 1
        opened = fake.views_open[0]
        assert opened["trigger_id"] == "trigger-xyz"
        view = opened["view"]
        assert view["type"] == "modal"
        metadata = json.loads(view["private_metadata"])
        assert metadata["ticket_id"] == str(ticket_id)
        assert metadata["issue_id"] == "0"
        assert metadata["channel_id"] == REVIEW_CHANNEL
        assert metadata["message_ts"] == REVIEW_TS
        assert view["blocks"][0]["type"] == "input"
        assert view["blocks"][0]["element"]["action_id"] == "reason_input"

        assert await db_pool.fetch_all("SELECT id FROM issue_decisions WHERE tenant_id = %s", (tenant_id,)) == []
        assert await _refresh_jobs(tenant_id) == []
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_reject_modal_requires_reason(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id, _, ticket_id, team_id = await _setup()
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await _post_interaction(client, _view_payload(team_id, ticket_id, reason="   "))
            assert resp.status_code == 200
            data = resp.json()
            assert data["response_action"] == "errors"
            assert "reason_block" in data["errors"]

        assert await db_pool.fetch_all("SELECT id FROM issue_decisions WHERE tenant_id = %s", (tenant_id,)) == []
        assert await _refresh_jobs(tenant_id) == []
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_reject_with_reason_recorded(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id, _, ticket_id, team_id = await _setup()
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await _post_interaction(
                client,
                _view_payload(team_id, ticket_id, reason="Duplicate charge on the November invoice"),
            )
            assert resp.status_code == 200
            assert resp.text == ""

        row = await db_pool.fetch_one(
            "SELECT decision, reject_reason, decided_by FROM issue_decisions WHERE tenant_id = %s AND ticket_id = %s AND issue_id = '0'",
            (tenant_id, ticket_id),
        )
        assert row["decision"] == "rejected"
        assert row["reject_reason"] == "Duplicate charge on the November invoice"
        assert row["decided_by"] == "slack:UAPPROVER"
        jobs = await _refresh_jobs(tenant_id)
        assert len(jobs) == 1
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_decision_can_change_before_send(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id, _, ticket_id, team_id = await _setup()
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r1 = await _post_interaction(client, _click_payload(team_id, ticket_id, action_id="triax_approve"))
            assert r1.status_code == 200
            r2 = await _post_interaction(
                client, _view_payload(team_id, ticket_id, reason="Not covered by docs")
            )
            assert r2.status_code == 200
            row = await db_pool.fetch_one(
                "SELECT decision, reject_reason FROM issue_decisions WHERE tenant_id = %s AND ticket_id = %s AND issue_id = '0'",
                (tenant_id, ticket_id),
            )
            assert row["decision"] == "rejected"
            assert row["reject_reason"] == "Not covered by docs"

            r3 = await _post_interaction(client, _click_payload(team_id, ticket_id, action_id="triax_approve"))
            assert r3.status_code == 200

        rows = await db_pool.fetch_all(
            "SELECT decision, reject_reason FROM issue_decisions WHERE tenant_id = %s AND ticket_id = %s AND issue_id = '0'",
            (tenant_id, ticket_id),
        )
        assert len(rows) == 1
        assert rows[0]["decision"] == "approved"
        assert rows[0]["reject_reason"] is None
        assert await db_pool.fetch_all("SELECT ticket_id FROM ticket_send_claims WHERE tenant_id = %s", (tenant_id,)) == []
        assert await get_outbound_logs(ticket_id, tenant_id) == []
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_all_decided_sends_one_reply_in_original_thread(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id = None
    try:
        tenant_id, integration_id, team_id = await _setup_tenant_only()
        from identity.customers import create_customer
        await create_customer(tenant_id, "Known Slack fixture", "slack_id", f"{team_id}:UCUST")
        fake = FlowSlack()
        fake_client = fake.client()

        chunk_id = str(uuid.uuid4())
        triage_resp = TriageAgentSchema(language="en", language_unsure=False,
            issues=[TicketIssue(category="billing", urgency="high", summary="Duplicate charge on invoice")]
        )
        draft_resp = DraftedAgentResolution(
            grounding_status="grounded",
            draft_text="Please review your November invoice in the billing dashboard.",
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
            body="How do I review my November invoice?",
            metadata={"channel_id": CUSTOMER_CHANNEL, "thread_ts": ORIGINAL_TS, "slack_user_id": "UCUST"},
            source_integration_id=integration_id,
            source_meta={"channel_id": CUSTOMER_CHANNEL, "channel_name": "triax-customers"},
            safety_context={"native_thread": f"{CUSTOMER_CHANNEL}:{ORIGINAL_TS}", "sender_id": "UCUST", "identity_facts": {"identifier_type": "slack_id", "value": f"{team_id}:UCUST", "proof_source": "slack_signed"}},
            provider_message_id=ORIGINAL_TS,
        )

        graph = build_graph()
        with (
            patch("integrations.slack.adapter.get_slack_client", return_value=fake_client),
            patch("services.slack_handlers.get_slack_client", return_value=fake_client),
            patch("worker.get_slack_client", return_value=fake_client),
            patch("graph.nodes.triage_agent_node.rate_limited_ainvoke", new=AsyncMock(return_value=triage_resp)),
            patch(
                "graph.nodes.retrieval_node.retrieve_document_chunks",
                new=AsyncMock(
                    return_value=[{"chunk_id": chunk_id, "chunk_text": "Duplicate invoices are refunded.", "distance": 0.1}]
                ),
            ),
            patch("graph.nodes.draft_agent_node.rate_limited_ainvoke", new=AsyncMock(return_value=draft_resp)),
        ):
            paused = await execute_normalized_ticket(graph, ticket, thread_id=thread_id)

        ticket_id = paused["ticket_id"]
        assert len(fake.review_posts) == 1, {"intake": paused.get("intake_safety"), "gate": paused.get("gate_decision"), "language": paused.get("language")}
        assert fake.review_posts[0]["channel"] == REVIEW_CHANNEL
        assert fake.customer_posts == []
        review_row = await get_slack_review_message(ticket_id, tenant_id)
        assert review_row["message_ts"] == REVIEW_TS

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            with patch("services.slack_handlers.get_slack_client", return_value=fake_client):
                from tools.database.conversations import approval_ref
                payload = _click_payload(team_id, ticket_id, action_id="triax_approve")
                value = json.loads(payload["actions"][0]["value"])
                value["review_ref"] = approval_ref(paused["turn_id"], paused["turn_revision"])
                payload["actions"][0]["value"] = json.dumps(value)
                resp = await _post_interaction(client, payload)
                assert resp.status_code == 200
                assert resp.json() == {"ok": True}

        jobs = await _refresh_jobs(tenant_id)
        assert len(jobs) == 1
        with (
            patch("worker.get_slack_client", return_value=fake_client),
            patch("integrations.slack.adapter.get_slack_client", return_value=fake_client),
        ):
            await process_one_job(graph, dict(jobs[0]))

        assert len(fake.customer_posts) == 1
        reply = fake.customer_posts[0]
        assert reply["channel"] == CUSTOMER_CHANNEL
        assert reply["thread_ts"] == ORIGINAL_TS
        assert "review your November invoice" in reply["text"]

        logs = await get_outbound_logs(ticket_id, tenant_id)
        assert len(logs) == 1
        claim = await db_pool.fetch_one(
            "SELECT c.status FROM conversation_turn_claims c JOIN conversation_turns v ON v.id=c.turn_id JOIN tickets t ON t.id=v.ticket_id WHERE t.tenant_id=%s AND t.id=%s",
            (tenant_id, ticket_id),
        )
        assert claim["status"] == "sent"

        assert len(fake.updates) == 1
        updated = fake.updates[0]
        assert updated["channel"] == REVIEW_CHANNEL
        assert updated["ts"] == REVIEW_TS
        blob = json.dumps(updated["blocks"])
        assert "triax_approve" not in blob
        assert "triax_reject" not in blob
        assert "Reply sent" in blob
        assert "Approved by <@UAPPROVER>" in blob
    finally:
        await _cleanup([tenant_id] if tenant_id else [])
        await db_pool.close_db_pool()


async def _setup_tenant_only():
    """Create tenant + active Slack integration with a review channel for flow tests."""
    tenant_id = await create_tenant("Slack Flow Tenant", f"sf-{uuid.uuid4().hex[:8]}")
    team_id = f"T{uuid.uuid4().hex[:8].upper()}"
    integration_id = await db_pool.insert_and_return_id(
        """
        INSERT INTO integrations (
            tenant_id, provider, status, external_account_id, external_name,
            access_token_encrypted, scopes, metadata, connected_at
        )
        VALUES (%s, 'slack', 'active', %s, 'Flow Workspace', %s, %s, %s, now())
        RETURNING id
        """,
        (
            tenant_id,
            team_id,
            encrypt_slack_token("xoxb-flow-token"),
            ALL_SCOPES,
            Json(
                {
                    "team_id": team_id,
                    "team_name": "Flow Workspace",
                    "bot_user_id": "UBOTAPP",
                    "review_channel_id": REVIEW_CHANNEL,
                    "approver_slack_user_ids": ["UAPPROVER"],
                }
            ),
        ),
    )
    return tenant_id, integration_id, team_id


@pytest.mark.asyncio
async def test_double_click_sends_once(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id, _, ticket_id, team_id = await _setup()
    fake = FlowSlack()
    fake_client = fake.client()
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            for _ in range(2):
                resp = await _post_interaction(
                    client, _click_payload(team_id, ticket_id, action_id="triax_approve")
                )
                assert resp.status_code == 200
                assert resp.json() == {"ok": True}

        jobs = await _refresh_jobs(tenant_id)
        assert len(jobs) == 2

        resume_calls = {"n": 0}

        async def fake_resume(graph, thread_id, action, reviewer, **kwargs):
            resume_calls["n"] += 1
            integration = await db_pool.fetch_one(
                "SELECT id FROM integrations WHERE tenant_id = %s AND provider = 'slack'",
                (tenant_id,),
            )
            await fake_client.post_message(
                integration_id=integration["id"],
                channel=CUSTOMER_CHANNEL,
                text=kwargs.get("final_message") or "",
                thread_ts=ORIGINAL_TS,
            )
            return {"ok": True, "outbound_sent": True}

        with (
            patch("services.review_service.resume_graph", side_effect=fake_resume),
            patch("worker.get_slack_client", return_value=fake_client),
            patch("integrations.slack.adapter.get_slack_client", return_value=fake_client),
        ):
            for job in jobs:
                await process_one_job(object(), dict(job))

        assert resume_calls["n"] == 1
        assert len(fake.customer_posts) == 1
        claims = await db_pool.fetch_all("SELECT status FROM ticket_send_claims WHERE tenant_id = %s", (tenant_id,))
        assert len(claims) == 1
        assert claims[0]["status"] == "sent"
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_stale_click_after_send_is_safe_and_buttons_removed(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id, _, ticket_id, team_id = await _setup()
    fake = FlowSlack()
    fake_client = fake.client()
    try:
        await db_pool.execute(
            """
            INSERT INTO ticket_send_claims (ticket_id, tenant_id, status, final_message, final_hash, claimed_by)
            VALUES (%s, %s, 'sent', 'Already sent reply', 'hash-x', 'slack:UAPPROVER')
            """,
            (ticket_id, tenant_id),
        )
        await db_pool.execute(
            """
            INSERT INTO issue_decisions (ticket_id, issue_id, tenant_id, decision, decided_by)
            VALUES (%s, '0', %s, 'approved', 'slack:UAPPROVER')
            """,
            (ticket_id, tenant_id),
        )

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await _post_interaction(
                client, _click_payload(team_id, ticket_id, action_id="triax_approve")
            )
            assert resp.status_code == 200
            assert resp.json()["text"] == "Already sent"

        jobs = await _refresh_jobs(tenant_id)
        assert len(jobs) == 1
        with (
            patch("worker.get_slack_client", return_value=fake_client),
            patch("services.review_service.resume_graph", new=AsyncMock(side_effect=AssertionError("must not resend"))),
        ):
            await process_one_job(object(), dict(jobs[0]))

        assert fake.customer_posts == []
        assert len(fake.updates) == 1
        blob = json.dumps(fake.updates[0]["blocks"])
        assert "triax_approve" not in blob
        assert "triax_reject" not in blob
        assert "Reply sent" in blob
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_dashboard_decision_refreshes_slack_message(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    monkeypatch.setenv("DASHBOARD_AUTH_SECRET", "dashboard-test-secret")
    await db_pool.init_db_pool()
    tenant_id, _, ticket_id, _ = await _setup()
    fake = FlowSlack()
    fake_client = fake.client()
    try:
        email = f"dash-{uuid.uuid4().hex[:8]}@example.com"
        await create_tenant_admin(tenant_id, email, "pw-12345678", "Dash Admin")
        admin = await get_admin_by_email(email)
        headers = {"Authorization": f"Bearer {create_access_token(admin)}"}

        app.state.graph = object()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            with patch(
                "services.review_service.resume_graph",
                new=AsyncMock(return_value={"ok": True, "outbound_sent": True}),
            ) as resume_mock:
                resp = await client.post(
                    f"/dashboard/review-queue/{ticket_id}/decide",
                    json={"issue_id": "0", "action": "approve"},
                    headers=headers,
                )
                assert resp.status_code == 200
                assert resume_mock.call_count == 1

        jobs = await _refresh_jobs(tenant_id)
        assert len(jobs) == 1
        with (
            patch("worker.get_slack_client", return_value=fake_client),
            patch("services.review_service.resume_graph", new=AsyncMock(return_value={"ok": True})),
        ):
            await process_one_job(object(), dict(jobs[0]))

        assert len(fake.updates) == 1
        updated = fake.updates[0]
        assert updated["channel"] == REVIEW_CHANNEL
        blob = json.dumps(updated["blocks"])
        assert "triax_approve" not in blob
        assert "Reply sent" in blob
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()
