import hashlib
import hmac
import json
import time
import uuid
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from psycopg.types.json import Json

from api.main import app
from integrations.slack.client import encrypt_slack_token
from tools import db_pool
from tools.database.inbound_events import record_slack_message_event_and_job
from tools.database.tenants import create_tenant

SECRET = "slack-events-test-secret"


def _sign(body: bytes, ts: int | None = None, secret: str = SECRET) -> dict[str, str]:
    timestamp = str(ts if ts is not None else int(time.time()))
    basestring = b"v0:" + timestamp.encode() + b":" + body
    sig = "v0=" + hmac.new(secret.encode(), basestring, hashlib.sha256).hexdigest()
    return {"X-Slack-Request-Timestamp": timestamp, "X-Slack-Signature": sig}


async def _make_slack_tenant(
    *,
    team_id: str | None = None,
    bot_user_id: str = "UBOTAPP",
    review_channel_id: str | None = None,
    status: str = "active",
) -> tuple[uuid.UUID, uuid.UUID, str]:
    team = team_id or f"T{uuid.uuid4().hex[:10].upper()}"
    tenant_id = await create_tenant("Slack Events Tenant", f"se-{uuid.uuid4().hex[:8]}")
    metadata = {
        "team_id": team,
        "team_name": "Events Workspace",
        "bot_user_id": bot_user_id,
        "review_channel_id": review_channel_id,
        "approver_slack_user_ids": ["UAPPROVER"],
    }
    integration_id = await db_pool.insert_and_return_id(
        """
        INSERT INTO integrations (
            tenant_id, provider, status, external_account_id, external_name,
            access_token_encrypted, scopes, metadata, connected_at
        )
        VALUES (%s, 'slack', %s, %s, 'Events Workspace', %s, %s, %s, now())
        RETURNING id
        """,
        (
            tenant_id,
            status,
            team,
            encrypt_slack_token("xoxb-events-token"),
            ["chat:write"],
            Json(metadata),
        ),
    )
    return tenant_id, integration_id, team


async def _cleanup(tenants: list[uuid.UUID]) -> None:
    for tid in tenants:
        await db_pool.execute("DELETE FROM jobs WHERE tenant_id = %s", (tid,))
        await db_pool.execute("DELETE FROM inbound_events WHERE tenant_id = %s", (tid,))
        await db_pool.execute("DELETE FROM slack_review_messages WHERE tenant_id = %s", (tid,))
        await db_pool.execute("DELETE FROM tickets WHERE tenant_id = %s", (tid,))
        await db_pool.execute("DELETE FROM integrations WHERE tenant_id = %s", (tid,))
        await db_pool.execute("DELETE FROM tenant_admins WHERE tenant_id = %s", (tid,))
        await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tid,))


def _message_payload(team_id: str, channel: str = "C12345", ts: str = "1700000001.000100", **event_overrides) -> dict:
    event = {
        "type": "message",
        "user": "UCUSTOMER",
        "text": "Our webhook calls are failing with a 401.",
        "ts": ts,
        "channel": channel,
        "channel_type": "channel",
    }
    event.update(event_overrides)
    return {
        "type": "event_callback",
        "team_id": team_id,
        "event_id": f"Ev-{uuid.uuid4().hex}",
        "event": event,
    }


async def _post(client: httpx.AsyncClient, payload: dict, *, headers: dict | None = None, ts: int | None = None):
    body = json.dumps(payload).encode("utf-8")
    signed = headers if headers is not None else _sign(body, ts=ts)
    return await client.post("/webhooks/slack/events", content=body, headers=signed)


@pytest.mark.asyncio
async def test_events_bad_signature_401(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await _post(
                client,
                _message_payload("T_UNKNOWN"),
                headers={"X-Slack-Request-Timestamp": str(int(time.time())), "X-Slack-Signature": "v0=bad"},
            )
            assert resp.status_code == 401
    finally:
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_events_old_timestamp_401(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await _post(client, _message_payload("T_UNKNOWN"), ts=int(time.time()) - 301)
            assert resp.status_code == 401
    finally:
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_url_verification_challenge(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    try:
        payload = {"type": "url_verification", "challenge": "challenge-xyz"}
        blip = None
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            with patch(
                "services.slack_handlers.get_active_slack_integration_by_team_id",
                new=AsyncMock(side_effect=AssertionError("must not query DB for url_verification")),
            ) as lookup_mock:
                resp = await _post(client, payload)
                assert resp.status_code == 200
                assert resp.json() == {"challenge": "challenge-xyz"}
                assert lookup_mock.call_count == 0
    finally:
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_unknown_team_ignored_no_ticket_no_job(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    try:
        unknown_team = f"TUNKNOWN{uuid.uuid4().hex[:6].upper()}"
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await _post(client, _message_payload(unknown_team))
            assert resp.status_code == 200
            assert resp.json()["ok"] is True

        jobs = await db_pool.fetch_all(
            "SELECT id FROM jobs WHERE payload->>'team_id' = %s", (unknown_team,)
        )
        events = await db_pool.fetch_all(
            "SELECT id FROM inbound_events WHERE dedupe_key LIKE %s", (f"{unknown_team}:%",)
        )
        assert jobs == []
        assert events == []
    finally:
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_known_team_creates_job_for_right_tenant(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id, integration_id, team_id = await _make_slack_tenant()
    try:
        payload = _message_payload(team_id, channel="CUSR1", ts="1700000010.000100")
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await _post(client, payload)
            assert resp.status_code == 200
            assert resp.json() == {"ok": True}

        dedupe_key = f"{team_id}:CUSR1:1700000010.000100"
        event_row = await db_pool.fetch_one(
            "SELECT tenant_id, integration_id, dedupe_key FROM inbound_events WHERE tenant_id = %s AND dedupe_key = %s",
            (tenant_id, dedupe_key),
        )
        assert event_row["tenant_id"] == tenant_id
        assert event_row["integration_id"] == integration_id
        assert event_row["dedupe_key"] == dedupe_key

        job = await db_pool.fetch_one(
            "SELECT tenant_id, job_type, payload, status FROM jobs WHERE tenant_id = %s AND idempotency_key = %s",
            (tenant_id, f"slack_message:{dedupe_key}"),
        )
        assert job["tenant_id"] == tenant_id
        assert job["job_type"] == "slack_message"
        assert job["status"] == "pending"
        assert job["payload"]["integration_id"] == str(integration_id)
        assert job["payload"]["tenant_id"] == str(tenant_id)
        assert job["payload"]["team_id"] == team_id
        assert job["payload"]["channel_id"] == "CUSR1"
        assert job["payload"]["ts"] == "1700000010.000100"
        assert job["payload"]["user"] == "UCUSTOMER"

        tickets = await db_pool.fetch_all("SELECT id FROM tickets WHERE tenant_id = %s", (tenant_id,))
        assert tickets == []
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_two_tenants_two_workspaces_never_cross(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    t1, i1, team1 = await _make_slack_tenant()
    t2, i2, team2 = await _make_slack_tenant()
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r1 = await _post(client, _message_payload(team1, channel="C1", ts="1700000011.000100"))
            r2 = await _post(client, _message_payload(team2, channel="C2", ts="1700000012.000100"))
            assert r1.status_code == 200 and r2.status_code == 200

        j1 = await db_pool.fetch_one(
            "SELECT tenant_id, payload FROM jobs WHERE idempotency_key = %s",
            (f"slack_message:{team1}:C1:1700000011.000100",),
        )
        j2 = await db_pool.fetch_one(
            "SELECT tenant_id, payload FROM jobs WHERE idempotency_key = %s",
            (f"slack_message:{team2}:C2:1700000012.000100",),
        )
        assert j1["tenant_id"] == t1 and j1["payload"]["integration_id"] == str(i1)
        assert j2["tenant_id"] == t2 and j2["payload"]["integration_id"] == str(i2)
        assert j1["payload"]["team_id"] == team1
        assert j2["payload"]["team_id"] == team2
    finally:
        await _cleanup([t1, t2])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_bot_message_ignored(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id, integration_id, team_id = await _make_slack_tenant()
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await _post(client, _message_payload(team_id, bot_id="B123"))
            assert resp.status_code == 200
        jobs = await db_pool.fetch_all("SELECT payload FROM jobs WHERE tenant_id = %s", (tenant_id,))
        assert len(jobs) == 1
        assert "automated_reply" in jobs[0]["payload"]["safety_flags"]
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_edit_event_ignored(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id, _, team_id = await _make_slack_tenant()
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await _post(client, _message_payload(team_id, subtype="message_changed"))
            assert resp.status_code == 200
        assert await db_pool.fetch_all("SELECT id FROM jobs WHERE tenant_id = %s", (tenant_id,)) == []
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_thread_reply_ignored(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id, _, team_id = await _make_slack_tenant()
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            payload = _message_payload(team_id, thread_ts="1700000000.000001", ts="1700000013.000100")
            resp = await _post(client, payload)
            assert resp.status_code == 200
        jobs = await db_pool.fetch_all("SELECT payload FROM jobs WHERE tenant_id = %s", (tenant_id,))
        assert len(jobs) == 1
        assert jobs[0]["payload"]["thread_ts"] == "1700000000.000001"
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_dm_ignored(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id, _, team_id = await _make_slack_tenant()
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await _post(client, _message_payload(team_id, channel_type="im"))
            assert resp.status_code == 200
        assert await db_pool.fetch_all("SELECT id FROM jobs WHERE tenant_id = %s", (tenant_id,)) == []
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_message_in_review_channel_ignored(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id, _, team_id = await _make_slack_tenant(review_channel_id="CREVIEW1")
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await _post(client, _message_payload(team_id, channel="CREVIEW1"))
            assert resp.status_code == 200
        assert await db_pool.fetch_all("SELECT id FROM jobs WHERE tenant_id = %s", (tenant_id,)) == []
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_own_bot_user_message_ignored_and_empty_text_ignored(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id, _, team_id = await _make_slack_tenant(bot_user_id="UBOTAPP")
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r1 = await _post(client, _message_payload(team_id, user="UBOTAPP", ts="1700000014.1"))
            r2 = await _post(client, _message_payload(team_id, text="   ", ts="1700000014.2"))
            assert r1.status_code == 200 and r2.status_code == 200
        assert await db_pool.fetch_all("SELECT id FROM jobs WHERE tenant_id = %s", (tenant_id,)) == []
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_slack_retry_creates_one_ticket(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id, _, team_id = await _make_slack_tenant()
    try:
        payload = _message_payload(team_id, channel="CRETRY", ts="1700000020.000100")
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            responses = [await _post(client, payload) for _ in range(3)]
        assert [r.status_code for r in responses] == [200, 200, 200]
        assert responses[0].json() == {"ok": True}
        assert responses[1].json() == {"ok": True, "duplicate": True}
        assert responses[2].json() == {"ok": True, "duplicate": True}

        events = await db_pool.fetch_all(
            "SELECT id FROM inbound_events WHERE tenant_id = %s AND dedupe_key = %s",
            (tenant_id, f"{team_id}:CRETRY:1700000020.000100"),
        )
        jobs = await db_pool.fetch_all(
            "SELECT id FROM jobs WHERE tenant_id = %s AND job_type = 'slack_message'",
            (tenant_id,),
        )
        assert len(events) == 1
        assert len(jobs) == 1
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_events_handler_makes_no_llm_or_slack_call(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id, _, team_id = await _make_slack_tenant()
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            with (
                patch("integrations.slack.client.SlackClient.post_message", new=AsyncMock(side_effect=AssertionError("Slack API call"))),
                patch("integrations.slack.client.SlackClient.update_message", new=AsyncMock(side_effect=AssertionError("Slack API call"))),
                patch("integrations.slack.client.SlackClient.users_info", new=AsyncMock(side_effect=AssertionError("Slack API call"))),
                patch("integrations.slack.client.get_slack_client", side_effect=AssertionError("Slack client used")),
                patch("config.llm.rate_limited_ainvoke", new=AsyncMock(side_effect=AssertionError("LLM call"))),
                patch("graph.graph_executor.execute_graph", new=AsyncMock(side_effect=AssertionError("LLM pipeline called"))),
            ):
                resp = await _post(client, _message_payload(team_id, channel="CNOCALL", ts="1700000030.1"))
                assert resp.status_code == 200
        job = await db_pool.fetch_one(
            "SELECT id FROM jobs WHERE tenant_id = %s AND idempotency_key LIKE %s",
            (tenant_id, "%:CNOCALL:1700000030.1"),
        )
        assert job is not None
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_db_failure_returns_500_and_retry_succeeds(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id, _, team_id = await _make_slack_tenant()
    try:
        calls = {"n": 0}

        async def flaky(**kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("db down")
            return await record_slack_message_event_and_job(**kwargs)

        payload = _message_payload(team_id, channel="CDB500", ts="1700000040.1")
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            with patch("services.slack_handlers.record_slack_message_event_and_job", side_effect=flaky):
                first = await _post(client, payload)
                assert first.status_code == 500
                assert await db_pool.fetch_all(
                    "SELECT id FROM inbound_events WHERE tenant_id = %s AND dedupe_key LIKE %s",
                    (tenant_id, "%:CDB500:1700000040.1"),
                ) == []

                retry = await _post(client, payload)
                assert retry.status_code == 200
                assert retry.json() == {"ok": True}

        job = await db_pool.fetch_one(
            "SELECT id FROM jobs WHERE tenant_id = %s AND idempotency_key LIKE %s",
            (tenant_id, "%:CDB500:1700000040.1"),
        )
        assert job is not None
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_app_uninstalled_marks_integration_disconnected(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SECRET)
    await db_pool.init_db_pool()
    tenant_id, integration_id, team_id = await _make_slack_tenant()
    try:
        payload = {
            "type": "event_callback",
            "team_id": team_id,
            "event": {"type": "app_uninstalled"},
        }
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await _post(client, payload)
            assert resp.status_code == 200

        row = await db_pool.fetch_one(
            "SELECT status, access_token_encrypted, disconnected_at FROM integrations WHERE id = %s AND tenant_id = %s",
            (integration_id, tenant_id),
        )
        assert row["status"] == "disconnected"
        assert row["access_token_encrypted"] is None
        assert row["disconnected_at"] is not None
    finally:
        await _cleanup([tenant_id])
        await db_pool.close_db_pool()
