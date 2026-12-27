import json
import logging
import time
import uuid
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.fernet import Fernet
from psycopg.types.json import Json

from api.main import app
from config.slack_config import SLACK_BOT_SCOPES
from graph.gate import draft_fingerprint
from graph.graph_builder import build_graph
from graph.nodes.auto_send import auto_send_node
from graph.nodes.human_review import human_review_node
from graph.schemas.schemas import DraftedAgentResolution, TicketIssue, TriageAgentSchema
from integrations.slack.client import SlackClient, encrypt_slack_token
from tools import db_pool
from tools.database.admins import create_tenant_admin, get_admin_by_email
from tools.database.jobs import enqueue_job
from tools.database.outbound_log import get_outbound_logs
from tools.database.slack import get_latest_slack_integration
from tools.database.tenants import create_tenant
from tools.database.ticket_actions import write_ticket, write_ticket_issues
from tools.database.create_proposal import upsert_draft_proposal
from utils.auth import create_access_token
from worker import process_one_job

ALL_SCOPES = list(SLACK_BOT_SCOPES)
REVIEW_CHANNEL = "CREVIEW1"
CUSTOMER_CHANNEL = "C12345"
ORIGINAL_TS = "1700000000.000100"


async def _make_integration(
    *,
    review_channel: str | None = REVIEW_CHANNEL,
    tenant_name: str = "Slack Failure Tenant",
):
    tenant_id = await create_tenant(tenant_name, f"sfail-{uuid.uuid4().hex[:8]}")
    team_id = f"T{uuid.uuid4().hex[:8].upper()}"
    integration_id = await db_pool.insert_and_return_id(
        """
        INSERT INTO integrations (
            tenant_id, provider, status, external_account_id, external_name,
            access_token_encrypted, scopes, metadata, connected_at
        )
        VALUES (%s, 'slack', 'active', %s, 'Failure Workspace', %s, %s, %s, now())
        RETURNING id
        """,
        (
            tenant_id,
            team_id,
            encrypt_slack_token("xoxb-failure-token"),
            ALL_SCOPES,
            Json(
                {
                    "team_id": team_id,
                    "team_name": "Failure Workspace",
                    "bot_user_id": "UBOTAPP",
                    "review_channel_id": review_channel,
                    "approver_slack_user_ids": ["UAPPROVER"],
                }
            ),
        ),
    )
    return tenant_id, integration_id, team_id


async def _make_ticket(tenant_id, integration_id, num_issues=1):
    ticket_id = await write_ticket(
        ticket_text="Our webhook returns 401 since yesterday.",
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
        source_meta={"channel_id": CUSTOMER_CHANNEL, "channel_name": "triax-customers"},
    )
    issues = [
        {"category": "integration", "urgency": "medium", "summary": f"Issue {i}"} for i in range(num_issues)
    ]
    await write_ticket_issues(ticket_id, issues)
    for i in range(num_issues):
        await upsert_draft_proposal(
            tenant_id, ticket_id, str(i), "integration", "medium", f"Draft reply {i}.", [], "grounded", []
        )
    return ticket_id, issues


async def _cleanup(tenant_id: uuid.UUID) -> None:
    await db_pool.execute("DELETE FROM outbound_log WHERE ticket_id IN (SELECT id FROM tickets WHERE tenant_id = %s)", (tenant_id,))
    await db_pool.execute("DELETE FROM ticket_send_claims WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM issue_decisions WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM proposals WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM ticket_issues WHERE ticket_id IN (SELECT id FROM tickets WHERE tenant_id = %s)", (tenant_id,))
    await db_pool.execute("DELETE FROM slack_review_messages WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM jobs WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM dead_letter_jobs WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM inbound_events WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM tickets WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM integration_resources WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM oauth_states WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM integrations WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM tenant_admins WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM customer_merges WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM customer_identifiers WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM customers WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tenant_id,))


class SlackAPIStub:
    def __init__(self, responses: dict[str, object] | None = None):
        self.responses = responses or {}
        self.calls: list[tuple[str, dict]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        raw = request.content.decode() if request.content else ""
        try:
            body = json.loads(raw) if raw else {}
        except ValueError:
            body = dict(parse_qs(raw))
        self.calls.append((method, body))
        configured = self.responses.get(method)
        if callable(configured):
            return configured(request)
        if isinstance(configured, httpx.Response):
            return configured
        if method == "users.info":
            return httpx.Response(200, json={"ok": True, "user": {"id": "UCUST", "profile": {"display_name": "Ada"}}})
        if method == "conversations.info":
            return httpx.Response(200, json={"ok": True, "channel": {"id": CUSTOMER_CHANNEL, "name": "triax-customers"}})
        if method == "chat.postMessage":
            return httpx.Response(200, json={"ok": True, "ts": "1700000099.000300"})
        return httpx.Response(200, json={"ok": True})

    def client(self) -> SlackClient:
        return SlackClient(transport=httpx.MockTransport(self.handler))


async def _job_row(tenant_id, integration_id, team_id, *, attempts: int = 1, status: str = "processing"):
    job_id = await enqueue_job(
        tenant_id,
        "slack_message",
        f"slack_message:test:{uuid.uuid4().hex}",
        {
            "tenant_id": str(tenant_id),
            "integration_id": str(integration_id),
            "team_id": team_id,
            "channel_id": CUSTOMER_CHANNEL,
            "ts": ORIGINAL_TS,
            "user": "UCUST",
            "text": "Our webhook returns 401 since yesterday.",
        },
        max_attempts=3,
    )
    await db_pool.execute(
        "UPDATE jobs SET attempts = %s, status = %s WHERE id = %s AND tenant_id = %s",
        (attempts, status, job_id, tenant_id),
    )
    return await db_pool.fetch_one(
        "SELECT id, tenant_id, job_type, payload, status, attempts FROM jobs WHERE id = %s AND tenant_id = %s",
        (job_id, tenant_id),
    )


@pytest.mark.asyncio
async def test_slack_rate_limit_requeues_without_burning_attempt():
    await db_pool.init_db_pool()
    tenant_id, integration_id, team_id = await _make_integration()
    try:
        job = await _job_row(tenant_id, integration_id, team_id, attempts=1)
        limited = SlackAPIStub(
            {"users.info": httpx.Response(429, headers={"Retry-After": "12"}, json={"ok": False, "error": "ratelimited"})}
        )
        with patch("worker.get_slack_client", return_value=limited.client()):
            await process_one_job(object(), dict(job))

        after = await db_pool.fetch_one(
            "SELECT id, tenant_id, job_type, payload, status, attempts, run_after, last_error FROM jobs WHERE id = %s AND tenant_id = %s",
            (job["id"], tenant_id),
        )
        assert after["status"] == "pending"
        assert after["attempts"] == 0
        assert after["run_after"] is not None
        assert "rate limited" in (after["last_error"] or "").lower()
        assert await db_pool.fetch_all("SELECT id FROM dead_letter_jobs WHERE tenant_id = %s", (tenant_id,)) == []

        ok = SlackAPIStub()
        with (
            patch("worker.get_slack_client", return_value=ok.client()),
            patch("worker.execute_normalized_ticket", new=AsyncMock(return_value={"ok": True})) as pipeline_mock,
        ):
            await process_one_job(object(), dict(after))
        done = await db_pool.fetch_one(
            "SELECT status, attempts FROM jobs WHERE id = %s AND tenant_id = %s",
            (job["id"], tenant_id),
        )
        assert done["status"] == "done"
        assert done["attempts"] == 0
        assert pipeline_mock.call_count == 1
    finally:
        await _cleanup(tenant_id)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_invalid_auth_marks_needs_reauth_and_dead_letters_job(monkeypatch):
    monkeypatch.setenv("DASHBOARD_AUTH_SECRET", "failure-test-secret")
    await db_pool.init_db_pool()
    tenant_id, integration_id, team_id = await _make_integration()
    try:
        email = f"fail-{uuid.uuid4().hex[:8]}@example.com"
        await create_tenant_admin(tenant_id, email, "pw-12345678", "Fail Admin")
        admin = await get_admin_by_email(email)
        headers = {"Authorization": f"Bearer {create_access_token(admin)}"}

        job = await _job_row(tenant_id, integration_id, team_id, attempts=1)
        invalid = SlackAPIStub({"users.info": httpx.Response(200, json={"ok": False, "error": "invalid_auth"})})
        with (
            patch("worker.get_slack_client", return_value=invalid.client()),
            patch("worker.execute_normalized_ticket", new=AsyncMock(side_effect=AssertionError("must be dropped"))),
        ):
            await process_one_job(object(), dict(job))

        integration = await get_latest_slack_integration(tenant_id)
        assert integration["status"] == "needs_reauth"
        job_after = await db_pool.fetch_one(
            "SELECT status FROM jobs WHERE id = %s AND tenant_id = %s", (job["id"], tenant_id)
        )
        assert job_after is None
        dead = await db_pool.fetch_all("SELECT last_error FROM dead_letter_jobs WHERE tenant_id = %s AND original_job_id = %s", (tenant_id, job["id"]))
        assert len(dead) == 1 and "invalid_auth" in dead[0]["last_error"]

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            status = await client.get("/integrations/slack/status", headers=headers)
            assert status.status_code == 200
            data = status.json()
            assert data["connected"] is False
            assert data["status"] == "needs_reauth"
    finally:
        await _cleanup(tenant_id)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_not_in_channel_review_post_keeps_dashboard_warning(monkeypatch):
    monkeypatch.setenv("DASHBOARD_AUTH_SECRET", "failure-test-secret")
    await db_pool.init_db_pool()
    tenant_id, integration_id, team_id = await _make_integration()
    ticket_id, _ = await _make_ticket(tenant_id, integration_id)
    failing = SlackAPIStub({"chat.postMessage": httpx.Response(200, json={"ok": False, "error": "not_in_channel"})})
    failing_client = failing.client()
    try:
        email = f"fail2-{uuid.uuid4().hex[:8]}@example.com"
        await create_tenant_admin(tenant_id, email, "pw-12345678", "Fail Admin")
        admin = await get_admin_by_email(email)
        headers = {"Authorization": f"Bearer {create_access_token(admin)}"}

        state = {
            "tenant_id": tenant_id,
            "ticket_id": ticket_id,
            "source": "slack",
            "source_integration_id": integration_id,
            "ticket_text": "Our webhook returns 401 since yesterday.",
            "ticket_meta": {"channel_id": CUSTOMER_CHANNEL},
            "source_meta": {"channel_id": CUSTOMER_CHANNEL, "channel_name": "triax-customers"},
            "issues": [{"category": "integration", "urgency": "medium", "summary": "Issue 0"}],
            "draft_results": [{"issue_id": "0", "grounding_status": "grounded", "draft_text": "Draft reply 0."}],
            "gate_decision": {"route": "human_review", "reasons": ["held"], "ticket_score": 0.6, "threshold": 0.5},
        }
        with (
            patch("integrations.slack.adapter.get_slack_client", return_value=failing_client),
            patch("graph.nodes.human_review.interrupt", return_value={"action": "reject", "reviewer": "test"}),
        ):
            await human_review_node(state)

        assert [c for c in failing.calls if c[0] == "chat.postMessage" and c[1].get("channel") == CUSTOMER_CHANNEL] == []
        assert await get_outbound_logs(ticket_id, tenant_id) == []
        integration = await get_latest_slack_integration(tenant_id)
        assert "not in that channel" in (integration["last_error"] or "")

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            queue = await client.get("/dashboard/review-queue", headers=headers)
            assert queue.status_code == 200
            assert any(item["ticket_id"] == str(ticket_id) for item in queue.json()["items"])

            status = await client.get("/integrations/slack/status", headers=headers)
            assert status.status_code == 200
            assert "not in that channel" in (status.json()["health"] or "")

            with patch("api.slack_routes.get_slack_client", return_value=failing_client):
                test_resp = await client.post("/integrations/slack/test-review-channel", headers=headers)
                assert test_resp.status_code == 200
                assert test_resp.json()["ok"] is False
                assert "not in that channel" in test_resp.json()["error"]
    finally:
        await _cleanup(tenant_id)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_send_failure_marks_send_failed_and_retry_sends_once():
    from config.tenant_config import TenantConfig
    from graph.assembler import message_fingerprint
    await db_pool.init_db_pool()
    tenant_id, integration_id, team_id = await _make_integration()
    ticket_id, _ = await _make_ticket(tenant_id, integration_id)
    await db_pool.execute("""UPDATE tickets SET safety_source_scope='fixture-scope', safety_conversation='fixture-thread',
                              intake_safety=%s WHERE id=%s AND tenant_id=%s""",
                          (Json({'disposition': 'continue', 'reasons': []}), ticket_id, tenant_id))
    stub = SlackAPIStub({'chat.postMessage': lambda _: httpx.Response(200, json={'ok': False, 'error': 'channel_not_found'})})
    client = stub.client()
    reply = 'Hi there,\n\nGrounded draft reply.\n\nBest regards,\nSupport Team'
    state = {'tenant_id': tenant_id, 'ticket_id': ticket_id, 'source': 'slack',
             'external_id': f'{CUSTOMER_CHANNEL}:{ORIGINAL_TS}', 'thread_ref': ORIGINAL_TS,
             'external_thread_id': ORIGINAL_TS, 'source_integration_id': integration_id,
             'source_meta': {'channel_id': CUSTOMER_CHANNEL}, 'sender': 'Ada Customer',
             'ticket_text': 'Question about the webhook', 'language': 'en',
             'tenant_config': TenantConfig().model_dump(), 'final_reply_text': reply,
             'gate_decision': {'route': 'auto_send', 'reasons': [], 'draft_hash': message_fingerprint(reply)}}
    try:
        with patch('integrations.slack.adapter.get_slack_client', return_value=client):
            first = await auto_send_node(state)
            second = await auto_send_node(state)
        assert first['outbound_blocked'] == 'delivery_uncertain'
        assert first['outbound_sent'] is False
        assert second['outbound_blocked'] == 'send_claim_unavailable'
        assert second['outbound_sent'] is False
        ticket = await db_pool.fetch_one('SELECT status, last_error FROM tickets WHERE id=%s AND tenant_id=%s', (ticket_id,tenant_id))
        assert ticket['status'] == 'send_failed' and ticket['last_error']
        claim = await db_pool.fetch_one('SELECT status, final_message FROM ticket_send_claims WHERE ticket_id=%s AND tenant_id=%s', (ticket_id,tenant_id))
        assert claim['status'] == 'claimed' and claim['final_message'] == reply
        assert await get_outbound_logs(ticket_id,tenant_id) == []
        assert len([body for method,body in stub.calls if method == 'chat.postMessage']) == 1
    finally:
        await _cleanup(tenant_id)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_retry_after_ticket_row_written_reuses_ticket():
    await db_pool.init_db_pool()
    tenant_id, integration_id, team_id = await _make_integration()
    from identity.customers import create_customer
    await create_customer(tenant_id, "Known Slack fixture", "slack_id", f"{team_id}:UCUST")
    # Seed the same durable admission that exists after a worker crashes.
    from config.tenant_config import TenantConfig
    from integrations.slack.adapter import SlackAdapter
    from tools.database.conversations import admit_delivery
    initial_ticket = SlackAdapter(tenant_id, integration_id=integration_id).build_ticket_from_job(
        integration_id=integration_id, tenant_id=tenant_id, channel_id=CUSTOMER_CHANNEL,
        ts=ORIGINAL_TS, slack_user_id='UCUST', text='How can I configure the webhook signing secret?',
        sender_display_name='Ada', channel_name='triax-customers')
    state = initial_ticket.model_dump()
    state.update(ticket_text=initial_ticket.body, message_body=initial_ticket.body, thread_id=str(uuid.uuid4()))
    ticket_id, admission, turn_id, _, proceed = await admit_delivery(state, TenantConfig())
    assert proceed is True, admission
    await db_pool.execute("UPDATE conversation_turns SET status='failed', processing_lease_until=NULL WHERE id=%s", (turn_id,))
    await db_pool.execute("UPDATE tickets SET status='failed' WHERE id=%s AND tenant_id=%s", (ticket_id,tenant_id))
    stub = SlackAPIStub()
    client = stub.client()
    try:
        job = dict(await _job_row(tenant_id, integration_id, team_id, attempts=2))
        job["payload"]["text"] = "How can I configure the webhook signing secret?"
        chunk_id = str(uuid.uuid4())
        triage_resp = TriageAgentSchema(language="en", language_unsure=False,
            issues=[TicketIssue(category="integration", urgency="medium", summary="Webhook signing setup")]
        )
        draft_resp = DraftedAgentResolution(
            grounding_status="grounded",
            draft_text="Verify your webhook signing secret.",
            citations=[chunk_id],
            uncovered_aspects="",
        )
        graph = build_graph()
        with (
            patch("worker.get_slack_client", return_value=client),
            patch("integrations.slack.adapter.get_slack_client", return_value=client),
            patch("graph.nodes.triage_agent_node.rate_limited_ainvoke", new=AsyncMock(return_value=triage_resp)),
            patch(
                "graph.nodes.retrieval_node.retrieve_document_chunks",
                new=AsyncMock(return_value=[{"chunk_id": chunk_id, "chunk_text": "Verify the signing secret.", "distance": 0.1}]),
            ),
            patch("graph.nodes.draft_agent_node.rate_limited_ainvoke", new=AsyncMock(return_value=draft_resp)),
        ):
            await process_one_job(graph, dict(job))

        tickets = await db_pool.fetch_all(
            "SELECT id FROM tickets WHERE tenant_id = %s", (tenant_id,)
        )
        assert len(tickets) == 1
        assert tickets[0]["id"] == ticket_id

        issues = await db_pool.fetch_all(
            "SELECT id FROM ticket_issues WHERE ticket_id = %s", (ticket_id,)
        )
        assert len(issues) == 1

        logs = await get_outbound_logs(ticket_id, tenant_id)
        assert len(logs) == 1
        customer_posts = [body for method, body in stub.calls if method == "chat.postMessage"]
        assert len(customer_posts) == 1
        assert customer_posts[0]["channel"] == CUSTOMER_CHANNEL
        assert customer_posts[0]["thread_ts"] == ORIGINAL_TS
        job_after = await db_pool.fetch_one(
            "SELECT status FROM jobs WHERE id = %s AND tenant_id = %s", (job["id"], tenant_id)
        )
        assert job_after["status"] == "done"
    finally:
        await _cleanup(tenant_id)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_oauth_callback_logs_no_code_state_or_token(monkeypatch, caplog):
    from integrations.slack import oauth_state

    monkeypatch.setenv("SLACK_ENABLED", "true")
    monkeypatch.setenv("SLACK_CLIENT_ID", "cid")
    monkeypatch.setenv("SLACK_CLIENT_SECRET", "csecret")
    monkeypatch.setenv("SLACK_SIGNING_SECRET", "signing")
    monkeypatch.setenv("SLACK_STATE_SECRET", "state-secret-for-test")
    monkeypatch.setenv("SLACK_TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://example.ngrok-free.app")
    monkeypatch.setenv("DASHBOARD_URL", "http://localhost:3000/dashboard")
    monkeypatch.setenv("DASHBOARD_AUTH_SECRET", "oauth-log-test-secret")

    await db_pool.init_db_pool()
    tenant_id = None
    try:
        tenant_id = await create_tenant("OAuth Log Tenant", f"log-{uuid.uuid4().hex[:8]}")
        email = f"log-{uuid.uuid4().hex[:8]}@example.com"
        await create_tenant_admin(tenant_id, email, "pw-12345678", "Log Admin")
        admin = await get_admin_by_email(email)
        headers = {"Authorization": f"Bearer {create_access_token(admin)}"}

        plain_token = "xoxb-do-not-log-this-token"
        secret_code = "code-do-not-log-this"
        fake = SlackAPIStub(
            {
                "oauth.v2.access": httpx.Response(
                    200,
                    json={
                        "ok": True,
                        "access_token": plain_token,
                        "team": {"id": f"T{uuid.uuid4().hex[:8].upper()}", "name": "Log Workspace"},
                        "bot_user_id": "UBOT",
                        "scope": ",".join(SLACK_BOT_SCOPES),
                        "authed_user": {"id": "UINSTALLER"},
                    },
                )
            }
        )
        transport = httpx.ASGITransport(app=app)
        caplog.clear()
        with caplog.at_level(logging.DEBUG):
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                started = await client.get("/integrations/slack/connect", headers=headers)
                assert started.status_code == 200
                state = parse_qs(urlparse(started.json()["authorize_url"]).query)["state"][0]
                with patch("api.slack_routes.get_slack_client", return_value=fake.client()):
                    cb = await client.get(
                        f"/integrations/slack/callback?code={secret_code}&state={state}"
                    )
                    assert cb.status_code == 302
                    assert "slack=connected" in cb.headers["location"]
                    assert secret_code not in cb.headers["location"]
                    assert plain_token not in cb.headers["location"]
                    assert state not in cb.headers["location"]

        combined_logs = caplog.text
        assert plain_token not in combined_logs
        assert secret_code not in combined_logs
        assert state not in combined_logs
    finally:
        if tenant_id:
            await _cleanup(tenant_id)
        await db_pool.close_db_pool()
