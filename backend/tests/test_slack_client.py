import uuid

import httpx
import pytest

from config.slack_config import get_slack_token_fernet
from integrations.slack.client import (
    SlackChannelError,
    SlackClient,
    SlackNeedsReauth,
    SlackRateLimited,
    encrypt_slack_token,
)
from tools import db_pool
from tools.database.slack import get_slack_integration_by_id
from tools.database.tenants import create_tenant

TEST_TOKEN = "xoxb-test-token-not-real"


async def _make_slack_integration() -> tuple[uuid.UUID, uuid.UUID]:
    tenant_id = await create_tenant("Slack Client Test", f"sc-{uuid.uuid4().hex[:8]}")
    encrypted = encrypt_slack_token(TEST_TOKEN)
    integration_id = await db_pool.insert_and_return_id(
        """
        INSERT INTO integrations (
            tenant_id, provider, status, external_account_id, external_name,
            access_token_encrypted, scopes, metadata, connected_at
        )
        VALUES (%s, 'slack', 'active', %s, %s, %s, %s, '{}'::jsonb, now())
        RETURNING id
        """,
        (tenant_id, f"T-{uuid.uuid4().hex[:8]}", "Test Workspace", encrypted, ["chat:write"]),
    )
    return tenant_id, integration_id


async def _cleanup(tenant_id: uuid.UUID, integration_id: uuid.UUID) -> None:
    await db_pool.execute("DELETE FROM integrations WHERE id = %s AND tenant_id = %s", (integration_id, tenant_id))
    await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tenant_id,))


def _client_with_handler(handler):
    return SlackClient(transport=httpx.MockTransport(handler))


@pytest.fixture(autouse=True)
def _db():
    import asyncio

    if asyncio.get_event_loop_policy().__class__.__name__ == "WindowsSelectorEventLoopPolicy":
        pass
    return


@pytest.mark.asyncio
async def test_token_is_encrypted_in_db_and_decrypts_in_client():
    await db_pool.init_db_pool()
    tenant_id, integration_id = await _make_slack_integration()
    try:
        raw = await db_pool.fetch_one(
            "SELECT access_token_encrypted FROM integrations WHERE id = %s AND tenant_id = %s",
            (integration_id, tenant_id),
        )
        assert raw["access_token_encrypted"] != TEST_TOKEN
        assert TEST_TOKEN not in raw["access_token_encrypted"]
        decrypted = get_slack_token_fernet().decrypt(raw["access_token_encrypted"].encode()).decode()
        assert decrypted == TEST_TOKEN
    finally:
        await _cleanup(tenant_id, integration_id)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_oauth_exchange_posts_form_and_returns_team():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = request.content.decode()
        return httpx.Response(
            200,
            json={
                "ok": True,
                "access_token": "xoxb-new",
                "team": {"id": "T1", "name": "Acme"},
                "bot_user_id": "UBOT",
                "scope": "chat:write,channels:history",
                "authed_user": {"id": "UINSTALLER"},
            },
        )

    data = await _client_with_handler(handler).oauth_exchange(
        code="code-1", redirect_uri="https://example.test/cb", client_id="cid", client_secret="csec"
    )
    assert data["team"]["id"] == "T1"
    assert seen["url"].endswith("/oauth.v2.access")
    assert "code=code-1" in seen["body"]
    assert "client_secret=csec" in seen["body"]


@pytest.mark.asyncio
async def test_post_message_decrypts_token_and_sends_payload():
    await db_pool.init_db_pool()
    tenant_id, integration_id = await _make_slack_integration()
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["auth"] = request.headers.get("authorization")
        captured["json"] = request.read()
        return httpx.Response(200, json={"ok": True, "ts": "1700000001.000100"})

    try:
        ts = await _client_with_handler(handler).post_message(
            integration_id=integration_id,
            channel="C123",
            text="Hello",
            blocks=[{"type": "section", "text": {"type": "mrkdwn", "text": "Hi"}}],
            thread_ts="1700000000.000001",
        )
        assert ts == "1700000001.000100"
        assert captured["auth"] == f"Bearer {TEST_TOKEN}"
        assert b'"channel":"C123"' in captured["json"]
        assert b'"thread_ts":"1700000000.000001"' in captured["json"]
    finally:
        await _cleanup(tenant_id, integration_id)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_open_modal_and_update_message_hit_slack_methods():
    await db_pool.init_db_pool()
    tenant_id, integration_id = await _make_slack_integration()
    urls = []

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        return httpx.Response(200, json={"ok": True})

    try:
        client = _client_with_handler(handler)
        await client.open_modal(integration_id, "trigger-1", {"type": "modal"})
        await client.update_message(integration_id, "C123", "1700000001.000100", "Updated")
        assert urls[0].endswith("/views.open")
        assert urls[1].endswith("/chat.update")
    finally:
        await _cleanup(tenant_id, integration_id)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_rate_limit_429_raises_with_retry_after():
    await db_pool.init_db_pool()
    tenant_id, integration_id = await _make_slack_integration()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "7"}, json={"ok": False, "error": "ratelimited"})

    try:
        with pytest.raises(SlackRateLimited) as exc:
            await _client_with_handler(handler).post_message(integration_id, "C1", "Hi")
        assert exc.value.retry_after == 7
    finally:
        await _cleanup(tenant_id, integration_id)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_invalid_auth_marks_needs_reauth_and_raises():
    await db_pool.init_db_pool()
    tenant_id, integration_id = await _make_slack_integration()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": False, "error": "invalid_auth"})

    try:
        with pytest.raises(SlackNeedsReauth):
            await _client_with_handler(handler).post_message(integration_id, "C1", "Hi")
        row = await get_slack_integration_by_id(integration_id)
        assert row["status"] == "needs_reauth"
    finally:
        await _cleanup(tenant_id, integration_id)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_not_in_channel_raises_clear_error_and_records_last_error():
    await db_pool.init_db_pool()
    tenant_id, integration_id = await _make_slack_integration()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": False, "error": "not_in_channel"})

    try:
        with pytest.raises(SlackChannelError) as exc:
            await _client_with_handler(handler).post_message(integration_id, "C1", "Hi")
        assert "not in that channel" in str(exc.value)
        row = await get_slack_integration_by_id(integration_id)
        assert "not in that channel" in (row["last_error"] or "")
    finally:
        await _cleanup(tenant_id, integration_id)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_users_info_returns_user_and_auth_revoke_calls_endpoint():
    await db_pool.init_db_pool()
    tenant_id, integration_id = await _make_slack_integration()
    urls = []

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        if request.url.path.endswith("/users.info"):
            return httpx.Response(200, json={"ok": True, "user": {"id": "U1", "profile": {"display_name": "Ada"}}})
        return httpx.Response(200, json={"ok": True})

    try:
        client = _client_with_handler(handler)
        user = await client.users_info(integration_id, "U1")
        assert user["profile"]["display_name"] == "Ada"
        await client.auth_revoke(integration_id)
        assert urls[-1].endswith("/auth.revoke")
    finally:
        await _cleanup(tenant_id, integration_id)
        await db_pool.close_db_pool()
