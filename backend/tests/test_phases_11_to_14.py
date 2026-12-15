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

from graph.gate import draft_fingerprint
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
            "gate_decision": {
                "route": "auto_send",
                "reasons": [],
                "ticket_score": 0.2,
                "threshold": 0.5,
                "draft_hash": draft_fingerprint(draft_results),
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

        with patch("integrations.gmail.adapter.get_gmail_service", new=AsyncMock(return_value=(mock_service, {}))):
            res = await auto_send_node(state)

        assert "auto_send" in res["auto_send_reason"]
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


def test_phase12_slack_webhook_401_and_dedupe(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", "slack-sec")
    monkeypatch.setenv("SLACK_SUPPORT_CHANNEL_ID", "C_SUP")

    from api.main import app

    tenant_id = uuid.UUID("ea452427-2c68-45a1-92f1-d7515e5d207f")
    payload = {
        "type": "event_callback",
        "team_id": "T_TEAM_1",
        "event_id": f"Ev-{uuid.uuid4()}",
        "event": {
            "type": "message",
            "user": "U_CUST",
            "text": "Help needed",
            "ts": "1700000001.000200",
            "thread_ts": "1700000000.000100",
            "channel": "C_SUP",
        },
    }
    body = json.dumps(payload).encode("utf-8")

    with (
        patch("api.main.init_db_pool", new=AsyncMock()),
        patch("api.main.close_db_pool", new=AsyncMock()),
        patch("api.main.build_graph", return_value=MagicMock()),
        patch("api.main._sweep_pending_inbound_events", new=AsyncMock(return_value=0)),
        patch("api.main.get_slack_tenant_by_team_id", new=AsyncMock(return_value=tenant_id)),
        patch("api.main.record_inbound_event", new=AsyncMock(side_effect=[uuid.uuid4(), None])),
        patch("api.main._process_inbound_slack_event", new=AsyncMock()) as bg_mock,
    ):
        with TestClient(app) as client:
            bad = client.post("/webhooks/slack/events", content=body, headers={"X-Slack-Request-Timestamp": str(int(time.time())), "X-Slack-Signature": "v0=bad"})
            assert bad.status_code == 401
            assert bg_mock.call_count == 0

            good_headers = _sign_slack("slack-sec", int(time.time()), body)
            r1 = client.post("/webhooks/slack/events", content=body, headers=good_headers)
            assert r1.status_code == 200
            assert r1.json() == {"ok": True}
            assert bg_mock.call_count == 1

            # Retry with same event_id returns 200 and does not enqueue a second run
            r2 = client.post("/webhooks/slack/events", content=body, headers=good_headers)
            assert r2.status_code == 200
            assert r2.json() == {"ok": True, "duplicate": True}
            assert bg_mock.call_count == 1


@pytest.mark.asyncio
async def test_phase13_slack_auto_send_and_human_review_notify(monkeypatch):
    monkeypatch.delenv("SLACK_BOT_TOKEN", raising=False)
    monkeypatch.setenv("SLACK_REVIEW_CHANNEL_ID", "C_REVIEW")
    tenant_id = uuid.uuid4()
    ticket_id = uuid.uuid4()

    posted = []

    class FakeResp:
        def raise_for_status(self):
            return None
        def json(self):
            return {"ok": True, "ts": "1700000005.000100"}

    async def fake_post(url, headers=None, json=None):
        posted.append(json)
        return FakeResp()

    fake_integration = {
        "credentials": {"bot_token": "xoxb-encrypted-row"},
        "metadata": {"review_channel_id": "C_REVIEW"},
    }

    with (
        patch("httpx.AsyncClient.post", side_effect=fake_post),
        patch("integrations.slack.adapter.get_integration", new=AsyncMock(return_value=fake_integration)),
        patch("graph.nodes.auto_send.log_outbound_send", new=AsyncMock()) as log_mock,
    ):
        # 1. Auto-send posts into customer thread
        drafts = [{"issue_id": "0", "draft_text": "Here is your answer."}]
        await auto_send_node(
            {
                "tenant_id": tenant_id,
                "ticket_id": ticket_id,
                "source": "slack",
                "external_id": "Ev1",
                "thread_ref": "1700000000.000100",
                "sender": "U1",
                "ticket_text": "Question",
                "ticket_meta": {"channel_id": "C_SUP"},
                "draft_results": drafts,
                "gate_decision": {
                    "route": "auto_send",
                    "reasons": [],
                    "ticket_score": 0.2,
                    "threshold": 0.5,
                    "draft_hash": draft_fingerprint(drafts),
                },
            }
        )
        assert posted[-1] == {"channel": "C_SUP", "text": "Here is your answer.", "thread_ts": "1700000000.000100"}
        assert log_mock.call_count == 1

        # 2. Held draft notifies review channel only, nothing in customer thread
        with patch("graph.nodes.human_review.interrupt", return_value={"action": "reject", "reviewer": "test"}):
            await human_review_node(
                {
                    "tenant_id": tenant_id,
                    "ticket_id": ticket_id,
                    "source": "slack",
                    "issues": [{"category": "billing", "summary": "Double charge"}],
                    "draft_results": [{"draft_text": "Checking invoice."}],
                    "gate_decision": {"route": "human_review", "reasons": ["billing always reviewed"], "ticket_score": 0.3, "threshold": 0.5},
                }
            )
        assert posted[-1]["channel"] == "C_REVIEW"
        assert "thread_ts" not in posted[-1]
        assert "Double charge" in posted[-1]["text"]
        assert "Checking invoice." in posted[-1]["text"]
        assert "0.3000" in posted[-1]["text"]
        assert any(b.get("type") == "actions" for b in posted[-1].get("blocks", []))
        assert log_mock.call_count == 1


def test_slack_two_tenants_route_by_team_id_and_unknown_ignored(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", "slack-sec")
    monkeypatch.setenv("SLACK_SUPPORT_CHANNEL_ID", "C_SUP")

    from api.main import app

    t1 = uuid.uuid4()
    t2 = uuid.uuid4()
    team_map = {"T_ONE": t1, "T_TWO": t2}

    async def fake_lookup(team_id: str):
        return team_map.get(team_id)

    def make_body(team_id: str):
        return json.dumps({
            "type": "event_callback",
            "team_id": team_id,
            "event_id": f"Ev-{uuid.uuid4()}",
            "event": {"type": "message", "user": "U1", "text": "Hi", "ts": "1700000001.1", "channel": "C_SUP"},
        }).encode("utf-8")

    with (
        patch("api.main.init_db_pool", new=AsyncMock()),
        patch("api.main.close_db_pool", new=AsyncMock()),
        patch("api.main.build_graph", return_value=MagicMock()),
        patch("api.main._sweep_pending_inbound_events", new=AsyncMock(return_value=0)),
        patch("api.main.get_slack_tenant_by_team_id", side_effect=fake_lookup),
        patch("api.main.record_inbound_event", new=AsyncMock(return_value=uuid.uuid4())) as rec_mock,
        patch("api.main._process_inbound_slack_event", new=AsyncMock()),
    ):
        with TestClient(app) as client:
            b1 = make_body("T_ONE")
            r1 = client.post("/webhooks/slack/events", content=b1, headers=_sign_slack("slack-sec", int(time.time()), b1))
            assert r1.status_code == 200 and r1.json() == {"ok": True}
            assert rec_mock.call_args_list[0].args[0] == t1

            b2 = make_body("T_TWO")
            r2 = client.post("/webhooks/slack/events", content=b2, headers=_sign_slack("slack-sec", int(time.time()), b2))
            assert r2.status_code == 200 and r2.json() == {"ok": True}
            assert rec_mock.call_args_list[1].args[0] == t2

            b_unk = make_body("T_UNKNOWN")
            r_unk = client.post("/webhooks/slack/events", content=b_unk, headers=_sign_slack("slack-sec", int(time.time()), b_unk))
            assert r_unk.status_code == 200 and r_unk.json() == {"ok": True, "ignored": "unknown_team_id"}
            assert rec_mock.call_count == 2
