import json
import uuid
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from cryptography.fernet import Fernet
from psycopg.types.json import Json

from config.slack_config import SLACK_BOT_SCOPES, validate_slack_config
from integrations.slack.client import SlackClient, encrypt_slack_token
from integrations.slack.socket_mode import process_socket_envelope
from tools import db_pool
from tools.database.tenants import create_tenant

ALL_SCOPES = list(SLACK_BOT_SCOPES)
REVIEW_CHANNEL = "CREVIEW1"


async def _setup():
    tenant_id = await create_tenant("Socket Mode Tenant", f"sm-{uuid.uuid4().hex[:8]}")
    team_id = f"T{uuid.uuid4().hex[:8].upper()}"
    integration_id = await db_pool.insert_and_return_id(
        """
        INSERT INTO integrations (
            tenant_id, provider, status, external_account_id, external_name,
            access_token_encrypted, scopes, metadata, connected_at
        )
        VALUES (%s, 'slack', 'active', %s, 'Socket Workspace', %s, %s, %s, now())
        RETURNING id
        """,
        (
            tenant_id,
            team_id,
            encrypt_slack_token("xoxb-socket-token"),
            ALL_SCOPES,
            Json(
                {
                    "team_id": team_id,
                    "team_name": "Socket Workspace",
                    "bot_user_id": "UBOTAPP",
                    "review_channel_id": REVIEW_CHANNEL,
                    "approver_slack_user_ids": ["UAPPROVER"],
                }
            ),
        ),
    )
    return tenant_id, integration_id, team_id


async def _cleanup(tenant_id: uuid.UUID) -> None:
    await db_pool.execute("DELETE FROM jobs WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM inbound_events WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM integrations WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tenant_id,))


@pytest.mark.asyncio
async def test_apps_connections_open_uses_app_token():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"ok": True, "url": "wss://wss.slack.test/link"})

    client = SlackClient(transport=httpx.MockTransport(handler))
    url = await client.apps_connections_open("xapp-test-token")
    assert url == "wss://wss.slack.test/link"
    assert seen["path"].endswith("/apps.connections.open")
    assert seen["auth"] == "Bearer xapp-test-token"


@pytest.mark.asyncio
async def test_socket_mode_events_envelope_acks_and_enqueues_job():
    await db_pool.init_db_pool()
    tenant_id, integration_id, team_id = await _setup()
    try:
        envelope = {
            "type": "events_api",
            "envelope_id": "env-1",
            "accepts_response_payload": False,
            "payload": {
                "type": "event_callback",
                "team_id": team_id,
                "event": {
                    "type": "message",
                    "user": "UCUST",
                    "text": "Help via socket mode",
                    "ts": "1700000100.000100",
                    "channel": "C_SUPPORT",
                    "channel_type": "channel",
                },
            },
        }
        ack = await process_socket_envelope(envelope)
        assert ack == {"envelope_id": "env-1"}

        dedupe = f"{team_id}:C_SUPPORT:1700000100.000100"
        event_row = await db_pool.fetch_one(
            "SELECT integration_id, dedupe_key FROM inbound_events WHERE tenant_id = %s AND dedupe_key = %s",
            (tenant_id, dedupe),
        )
        assert event_row["integration_id"] == integration_id
        job = await db_pool.fetch_one(
            "SELECT job_type, payload FROM jobs WHERE tenant_id = %s AND idempotency_key = %s",
            (tenant_id, f"slack_message:{dedupe}"),
        )
        assert job["job_type"] == "slack_message"
        assert job["payload"]["text"] == "Help via socket mode"

        # Mentions delivered as app_mention are also handled and deduped by channel:ts.
        mention_envelope = {
            "type": "events_api",
            "envelope_id": "env-2",
            "payload": {
                "type": "event_callback",
                "team_id": team_id,
                "event": {
                    "type": "app_mention",
                    "user": "UCUST",
                    "text": "<@UBOTAPP> hello",
                    "ts": "1700000101.000100",
                    "channel": "C_SUPPORT",
                    "channel_type": "channel",
                },
            },
        }
        ack2 = await process_socket_envelope(mention_envelope)
        assert ack2 == {"envelope_id": "env-2"}
        jobs = await db_pool.fetch_all(
            "SELECT id FROM jobs WHERE tenant_id = %s AND job_type = 'slack_message'",
            (tenant_id,),
        )
        assert len(jobs) == 2
    finally:
        await _cleanup(tenant_id)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_socket_mode_interactive_ephemeral_uses_response_url_and_errors_ack_payload():
    await db_pool.init_db_pool()
    tenant_id, integration_id, team_id = await _setup()
    try:
        fake_client = AsyncMock()
        fake_client.post_response_url = AsyncMock()
        envelope = {
            "type": "interactive",
            "envelope_id": "env-3",
            "accepts_response_payload": True,
            "payload": {
                "type": "block_actions",
                "team": {"id": team_id},
                "user": {"id": "UAPPROVER"},
                "channel": {"id": "C_WRONG"},
                "response_url": "https://hooks.slack.test/response",
                "actions": [{"action_id": "triax_approve", "value": "{}"}],
            },
        }
        with patch("integrations.slack.socket_mode.get_slack_client", return_value=fake_client):
            ack = await process_socket_envelope(envelope)
        assert ack == {"envelope_id": "env-3"}
        fake_client.post_response_url.assert_awaited_once()
        args = fake_client.post_response_url.await_args.args
        assert args[0] == "https://hooks.slack.test/response"
        assert args[1]["response_type"] == "ephemeral"
        assert args[1]["text"] == "You can't review this"

        view_envelope = {
            "type": "interactive",
            "envelope_id": "env-4",
            "accepts_response_payload": True,
            "payload": {
                "type": "view_submission",
                "team": {"id": team_id},
                "user": {"id": "UAPPROVER"},
                "view": {
                    "private_metadata": json.dumps(
                        {
                            "ticket_id": str(uuid.uuid4()),
                            "issue_id": "0",
                            "channel_id": REVIEW_CHANNEL,
                        }
                    ),
                    "state": {"values": {"reason_block": {"reason_input": {"value": " "}}}},
                },
            },
        }
        ack2 = await process_socket_envelope(view_envelope)
        assert ack2["envelope_id"] == "env-4"
        assert ack2["payload"]["response_action"] == "errors"
        assert "reason_block" in ack2["payload"]["errors"]
    finally:
        await _cleanup(tenant_id)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_socket_mode_does_not_swallow_processing_errors():
    envelope = {
        "type": "events_api",
        "envelope_id": "env-err",
        "payload": {"type": "event_callback"},
    }
    with patch(
        "integrations.slack.socket_mode.handle_slack_event_payload",
        new=AsyncMock(side_effect=RuntimeError("db down")),
    ):
        with pytest.raises(RuntimeError):
            await process_socket_envelope(envelope)


def test_socket_mode_requires_app_token_when_enabled(monkeypatch):
    monkeypatch.setenv("SLACK_ENABLED", "true")
    monkeypatch.setenv("SLACK_SOCKET_MODE", "true")
    monkeypatch.setenv("SLACK_CLIENT_ID", "cid")
    monkeypatch.setenv("SLACK_CLIENT_SECRET", "csecret")
    monkeypatch.setenv("SLACK_SIGNING_SECRET", "signing")
    monkeypatch.setenv("SLACK_STATE_SECRET", "state")
    monkeypatch.setenv("SLACK_TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://example.ngrok-free.dev")
    monkeypatch.setenv("DASHBOARD_URL", "http://localhost:3000/dashboard")
    monkeypatch.delenv("SLACK_APP_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="SLACK_APP_TOKEN"):
        validate_slack_config()
