import base64
import hashlib
import hmac
import json
import os
import sys
import time
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from graph.assembler import message_fingerprint
from graph.nodes.auto_send import auto_send_node
from graph.nodes.human_review import human_review_node
from integrations.gmail.adapter import GmailAdapter
from integrations.slack.adapter import SlackAdapter
from tools import db_pool
from tools.database.outbound_log import get_outbound_logs
from tools.database.ticket_actions import write_ticket


def _sign_slack(secret: str, ts: int, body: bytes) -> dict[str, str]:
    basestring = f"v0:{ts}:{body.decode('utf-8')}".encode("utf-8")
    sig = "v0=" + hmac.new(secret.encode("utf-8"), basestring, hashlib.sha256).hexdigest()
    return {"X-Slack-Request-Timestamp": str(ts), "X-Slack-Signature": sig}


@pytest.mark.asyncio
async def test_phase11_gmail_send_reply_headers_and_outbound_log():
    if sys.platform == "win32":
        import asyncio
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    tenant_id = uuid.UUID(os.getenv("TENANT_ID", "ea452427-2c68-45a1-92f1-d7515e5d207f"))
    external_id = f"gmail-send-test-{uuid.uuid4()}"

    await db_pool.init_db_pool()
    ticket_id = None
    try:
        ticket_id = await write_ticket(
            ticket_text="How do rate limits work?",
            tenant_id=tenant_id,
            category="usage",
            urgency="low",
            source="gmail",
            external_id=external_id,
            thread_ref="thr-gmail-99",
        )

        draft_results = [{"issue_id": "0", "draft_text": "Per-minute limits apply separately."}]
        final_reply = "Hi there,\n\nPer-minute limits apply separately.\n\nBest regards,\nSupport Team"
        state = {
            "tenant_id": tenant_id,
            "ticket_id": ticket_id,
            "source": "gmail",
            "external_id": external_id,
            "thread_ref": "thr-gmail-99",
            "sender": "customer@example.com",
            "subject": "Rate limit question",
            "ticket_text": "How do rate limits work?",
            "ticket_meta": {"message_id_header": "<orig-123@mail.example.com>", "references_header": ""},
            "draft_results": draft_results,
            "language": "en",
            "final_reply_text": final_reply,
            "gate_decision": {
                "route": "auto_send",
                "reasons": [],
                "ticket_score": 0.2,
                "threshold": 0.5,
                "draft_hash": message_fingerprint(final_reply),
            },
        }

        sent_calls = []
        mock_service = MagicMock()

        def fake_send(userId, body):
            sent_calls.append(body)
            m = MagicMock()
            m.execute.return_value = {"id": "sent-gmail-msg-1"}
            return m

        mock_service.users.return_value.messages.return_value.send.side_effect = fake_send

        with (patch("integrations.gmail.adapter.get_gmail_service", new=AsyncMock(return_value=(mock_service, {}))),
              patch("graph.nodes.auto_send.reserve_outbound", new=AsyncMock(return_value=None))):
            res = await auto_send_node(state)

        assert res["outbound_sent"]
        assert len(sent_calls) == 1
        assert sent_calls[0]["threadId"] == "thr-gmail-99"
        raw_mime = base64.urlsafe_b64decode(sent_calls[0]["raw"] + "==").decode("utf-8", errors="replace")
        assert "Subject: Re: Rate limit question" in raw_mime
        assert "In-Reply-To: <orig-123@mail.example.com>" in raw_mime
        assert "References: <orig-123@mail.example.com>" in raw_mime

        logs = await get_outbound_logs(ticket_id, tenant_id)
        assert len(logs) == 1
        assert logs[0]["message_id"] == "sent-gmail-msg-1"
        assert logs[0]["source"] == "gmail"
    finally:
        if ticket_id is not None:
            await db_pool.execute("DELETE FROM outbound_log WHERE ticket_id = %s", (ticket_id,))
            await db_pool.execute("DELETE FROM tickets WHERE id = %s", (ticket_id,))
        await db_pool.close_db_pool()


def test_phase12_slack_verify_request_rejects_stale_timestamp(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", "slack-sec")
    adapter = SlackAdapter(uuid.uuid4())
    body = b'{"type":"event_callback"}'
    stale_ts = int(time.time()) - 301
    headers = _sign_slack("slack-sec", stale_ts, body)
    assert adapter.verify_request(headers, body) is False

    fresh_ts = int(time.time())
    assert adapter.verify_request(_sign_slack("slack-sec", fresh_ts, body), body) is True


@pytest.mark.asyncio
async def test_phase12_slack_webhook_401_and_dedupe(monkeypatch):
    import httpx
    from psycopg.types.json import Json
    from tools.database.tenants import create_tenant
    from integrations.slack.client import encrypt_slack_token

    monkeypatch.setenv("SLACK_SIGNING_SECRET", "slack-sec")

    from api.main import app

    team_id = f"TTEAM1{uuid.uuid4().hex[:6].upper()}"
    tenant_id = None
    await db_pool.init_db_pool()
    try:
        tenant_id = await create_tenant("Phase12 Slack", f"p12-{uuid.uuid4().hex[:8]}")
        await db_pool.execute(
            """
            INSERT INTO integrations (tenant_id, provider, status, external_account_id, external_name,
                access_token_encrypted, scopes, metadata, connected_at)
            VALUES (%s, 'slack', 'active', %s, 'Phase12 Workspace', %s, %s, %s, now())
            """,
            (
                tenant_id,
                team_id,
                encrypt_slack_token("xoxb-phase12"),
                ["chat:write"],
                Json({"team_id": team_id, "bot_user_id": "UBOT", "review_channel_id": None}),
            ),
        )

        ts_value = "1700000001.000200"
        payload = {
            "type": "event_callback",
            "team_id": team_id,
            "event_id": f"Ev-{uuid.uuid4()}",
            "event": {
                "type": "message",
                "user": "U_CUST",
                "text": "Help needed",
                "ts": ts_value,
                "channel": "C_SUP",
                "channel_type": "channel",
            },
        }
        body = json.dumps(payload).encode("utf-8")

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            bad = await client.post(
                "/webhooks/slack/events",
                content=body,
                headers={"X-Slack-Request-Timestamp": str(int(time.time())), "X-Slack-Signature": "v0=bad"},
            )
            assert bad.status_code == 401

            good_headers = _sign_slack("slack-sec", int(time.time()), body)
            r1 = await client.post("/webhooks/slack/events", content=body, headers=good_headers)
            assert r1.status_code == 200
            assert r1.json() == {"ok": True}

            r2 = await client.post("/webhooks/slack/events", content=body, headers=good_headers)
            assert r2.status_code == 200
            assert r2.json() == {"ok": True, "duplicate": True}

            rows = await db_pool.fetch_all(
                "SELECT id FROM jobs WHERE tenant_id = %s AND job_type = 'slack_message'",
                (tenant_id,),
            )
            assert len(rows) == 1
    finally:
        if tenant_id is not None:
            await db_pool.execute("DELETE FROM jobs WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM inbound_events WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM integrations WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tenant_id,))
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_phase13_slack_auto_send_and_human_review_notify(monkeypatch):
    import httpx
    from psycopg.types.json import Json
    from tools.database.tenants import create_tenant
    from integrations.slack.client import SlackClient, encrypt_slack_token

    await db_pool.init_db_pool()
    tenant_id = None
    ticket_id = None
    posted: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        body = json.loads(request.content.decode()) if request.content else {}
        if method == "chat.postMessage":
            posted.append(body)
            return httpx.Response(200, json={"ok": True, "ts": "1700000005.000100"})
        return httpx.Response(200, json={"ok": True})

    fake_client = SlackClient(transport=httpx.MockTransport(handler))
    try:
        tenant_id = await create_tenant("Phase13 Slack", f"p13-{uuid.uuid4().hex[:8]}")
        team_id = f"T{uuid.uuid4().hex[:8].upper()}"
        integration_id = await db_pool.insert_and_return_id(
            """
            INSERT INTO integrations (tenant_id, provider, status, external_account_id, external_name,
                access_token_encrypted, scopes, metadata, connected_at)
            VALUES (%s, 'slack', 'active', %s, 'Phase13 Workspace', %s, %s, %s, now())
            RETURNING id
            """,
            (
                tenant_id,
                team_id,
                encrypt_slack_token("xoxb-phase13"),
                ["chat:write"],
                Json(
                    {
                        "team_id": team_id,
                        "team_name": "Phase13 Workspace",
                        "bot_user_id": "UBOT",
                        "review_channel_id": "C_REVIEW",
                        "approver_slack_user_ids": ["U_REVIEWER"],
                    }
                ),
            ),
        )
        ticket_id = await write_ticket(
            ticket_text="Question",
            tenant_id=tenant_id,
            category="usage",
            urgency="low",
            source="slack",
            external_id="Ev1",
            thread_ref="1700000000.000100",
            thread_id="thr-phase13",
            sender="U1",
            source_integration_id=integration_id,
            external_ticket_id="C_SUP:1700000000.000100",
            external_thread_id="1700000000.000100",
            source_meta={"channel_id": "C_SUP", "channel_name": "support"},
        )

        drafts = [{"issue_id": "0", "draft_text": "Here is your answer."}]
        final_reply = "Hi there,\n\nHere is your answer.\n\nBest regards,\nSupport Team"
        with (patch("integrations.slack.adapter.get_slack_client", return_value=fake_client),
              patch("graph.nodes.auto_send.reserve_outbound", new=AsyncMock(return_value=None))):
            await auto_send_node(
                {
                    "tenant_id": tenant_id,
                    "ticket_id": ticket_id,
                    "source": "slack",
                    "external_id": "Ev1",
                    "thread_ref": "1700000000.000100",
                    "external_thread_id": "1700000000.000100",
                    "source_integration_id": integration_id,
                    "source_meta": {"channel_id": "C_SUP"},
                    "sender": "U1",
                    "ticket_text": "Question",
                    "ticket_meta": {"channel_id": "C_SUP"},
                    "draft_results": drafts,
                    "language": "en",
                    "final_reply_text": final_reply,
                    "gate_decision": {
                        "route": "auto_send",
                        "reasons": [],
                        "ticket_score": 0.2,
                        "threshold": 0.5,
                        "draft_hash": message_fingerprint(final_reply),
                    },
                }
            )
        assert posted[-1] == {"channel": "C_SUP", "text": final_reply, "thread_ts": "1700000000.000100"}
        logs = await get_outbound_logs(ticket_id, tenant_id)
        assert len(logs) == 1

        # Held draft posts the Block Kit review message to the review channel only.
        with (
            patch("integrations.slack.adapter.get_slack_client", return_value=fake_client),
            patch("graph.nodes.human_review.interrupt", return_value={"action": "reject", "reviewer": "test"}),
        ):
            await human_review_node(
                {
                    "tenant_id": tenant_id,
                    "ticket_id": ticket_id,
                    "source": "slack",
                    "source_integration_id": integration_id,
                    "ticket_text": "I was charged twice",
                    "ticket_meta": {"channel_id": "C_SUP"},
                    "source_meta": {"channel_id": "C_SUP"},
                    "issues": [{"category": "billing", "urgency": "high", "summary": "Double charge"}],
                    "draft_results": [
                        {
                            "issue_id": "0",
                            "grounding_status": "grounded",
                            "draft_text": "Checking invoice.",
                        }
                    ],
                    "gate_decision": {
                        "route": "human_review",
                        "reasons": ["issue 0: category 'billing' is always reviewed"],
                        "ticket_score": 0.3,
                        "threshold": 0.5,
                    },
                }
            )
        assert posted[-1]["channel"] == "C_REVIEW"
        assert "thread_ts" not in posted[-1]
        blob = json.dumps(posted[-1])
        assert "Double charge" in blob
        assert "Checking invoice." in blob
        assert "triax_approve" in blob
        assert len(await get_outbound_logs(ticket_id, tenant_id)) == 1
    finally:
        if tenant_id is not None:
            await db_pool.execute("DELETE FROM outbound_log WHERE ticket_id IN (SELECT id FROM tickets WHERE tenant_id = %s)", (tenant_id,))
            await db_pool.execute("DELETE FROM ticket_send_claims WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM issue_decisions WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM proposals WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM ticket_issues WHERE ticket_id IN (SELECT id FROM tickets WHERE tenant_id = %s)", (tenant_id,))
            await db_pool.execute("DELETE FROM slack_review_messages WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM tickets WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM integration_resources WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM integrations WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM tenant_admins WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tenant_id,))
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_slack_two_tenants_route_by_team_id_and_unknown_ignored(monkeypatch):
    import httpx
    from psycopg.types.json import Json
    from tools.database.tenants import create_tenant
    from integrations.slack.client import encrypt_slack_token

    monkeypatch.setenv("SLACK_SIGNING_SECRET", "slack-sec")

    from api.main import app

    created_tenants: list[uuid.UUID] = []
    await db_pool.init_db_pool()

    async def make_body(team_id: str, ts: str) -> bytes:
        return json.dumps({
            "type": "event_callback",
            "team_id": team_id,
            "event_id": f"Ev-{uuid.uuid4()}",
            "event": {
                "type": "message",
                "user": "U1",
                "text": "Hi",
                "ts": ts,
                "channel": "C_SUP",
                "channel_type": "channel",
            },
        }).encode("utf-8")

    try:
        teams = {}
        for label in ("ONE", "TWO"):
            team_id = f"TTEAM{label}{uuid.uuid4().hex[:6].upper()}"
            tid = await create_tenant(f"Phase12 {label}", f"p12-{label.lower()}-{uuid.uuid4().hex[:8]}")
            created_tenants.append(tid)
            await db_pool.execute(
                """
                INSERT INTO integrations (tenant_id, provider, status, external_account_id, external_name,
                    access_token_encrypted, scopes, metadata, connected_at)
                VALUES (%s, 'slack', 'active', %s, %s, %s, %s, %s, now())
                """,
                (
                    tid,
                    team_id,
                    f"Workspace {label}",
                    encrypt_slack_token("xoxb-phase12-two"),
                    ["chat:write"],
                    Json({"team_id": team_id, "bot_user_id": "UBOT", "review_channel_id": None}),
                ),
            )
            teams[label] = (tid, team_id)

        t1, team1 = teams["ONE"]
        t2, team2 = teams["TWO"]
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            b1 = await make_body(team1, "1700000011.1")
            r1 = await client.post("/webhooks/slack/events", content=b1, headers=_sign_slack("slack-sec", int(time.time()), b1))
            assert r1.status_code == 200 and r1.json() == {"ok": True}

            b2 = await make_body(team2, "1700000012.2")
            r2 = await client.post("/webhooks/slack/events", content=b2, headers=_sign_slack("slack-sec", int(time.time()), b2))
            assert r2.status_code == 200 and r2.json() == {"ok": True}

            b_unk = await make_body("T_UNKNOWN_PHASE12", "1700000013.3")
            r_unk = await client.post("/webhooks/slack/events", content=b_unk, headers=_sign_slack("slack-sec", int(time.time()), b_unk))
            assert r_unk.status_code == 200 and r_unk.json() == {"ok": True, "ignored": "unknown_team_id"}

        j1 = await db_pool.fetch_one(
            "SELECT tenant_id FROM jobs WHERE idempotency_key LIKE %s",
            (f"slack_message:{team1}:%",),
        )
        j2 = await db_pool.fetch_one(
            "SELECT tenant_id FROM jobs WHERE idempotency_key LIKE %s",
            (f"slack_message:{team2}:%",),
        )
        assert j1["tenant_id"] == t1
        assert j2["tenant_id"] == t2
        unknown_jobs = await db_pool.fetch_all(
            "SELECT id FROM jobs WHERE payload->>'team_id' = %s", ("T_UNKNOWN_PHASE12",)
        )
        assert unknown_jobs == []
    finally:
        for tid in created_tenants:
            await db_pool.execute("DELETE FROM jobs WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM inbound_events WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM integrations WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tid,))
        await db_pool.close_db_pool()
