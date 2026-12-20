import uuid
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.fernet import Fernet

from api.main import app
from config.slack_config import SLACK_BOT_SCOPES, get_slack_token_fernet
from integrations.slack import oauth_state
from integrations.slack.client import SlackClient
from integrations.slack.oauth_state import verify_oauth_state
from tools import db_pool
from tools.database.admins import create_tenant_admin, get_admin_by_email
from tools.database.slack import get_active_slack_integration_by_team_id, get_latest_slack_integration
from tools.database.tenants import create_tenant
from utils.auth import create_access_token

ALL_SCOPES = ",".join(SLACK_BOT_SCOPES)


def _setup_env(monkeypatch):
    monkeypatch.setenv("SLACK_ENABLED", "true")
    monkeypatch.setenv("SLACK_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("SLACK_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("SLACK_SIGNING_SECRET", "test-signing-secret")
    monkeypatch.setenv("SLACK_STATE_SECRET", "test-state-secret")
    monkeypatch.setenv("SLACK_TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://example.ngrok-free.app")
    monkeypatch.setenv("DASHBOARD_URL", "http://localhost:3000/dashboard")
    monkeypatch.setenv("DASHBOARD_AUTH_SECRET", "test-auth-secret")


class FakeSlack:
    """Mock Slack API handler with configurable oauth response."""

    def __init__(self, *, team_id="T_TEAM", team_name="Acme Workspace", token="xoxb-fresh-token", scope=ALL_SCOPES, installer="UINSTALLER", fail_oauth=False):
        self.calls: list[str] = []
        self.oauth_requests: list[str] = []
        self.team_id = team_id
        self.team_name = team_name
        self.token = token
        self.scope = scope
        self.installer = installer
        self.fail_oauth = fail_oauth

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request.url.path.rsplit("/", 1)[-1])
        if request.url.path.endswith("/oauth.v2.access"):
            self.oauth_requests.append(request.content.decode())
            if self.fail_oauth:
                return httpx.Response(200, json={"ok": False, "error": "invalid_code"})
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "access_token": self.token,
                    "team": {"id": self.team_id, "name": self.team_name},
                    "bot_user_id": "UBOT",
                    "scope": self.scope,
                    "authed_user": {"id": self.installer},
                },
            )
        return httpx.Response(200, json={"ok": True})

    def client(self) -> SlackClient:
        return SlackClient(transport=httpx.MockTransport(self.handler))


async def _make_admin(tenant_name: str) -> tuple[uuid.UUID, dict[str, str]]:
    tenant_id = await create_tenant(tenant_name, f"sl-{uuid.uuid4().hex[:8]}")
    email = f"slack-admin-{uuid.uuid4().hex[:8]}@example.com"
    await create_tenant_admin(tenant_id, email, "pw-12345678", "Slack Admin")
    admin = await get_admin_by_email(email)
    headers = {"Authorization": f"Bearer {create_access_token(admin)}"}
    return tenant_id, headers


async def _cleanup_tenants(tenant_ids: list[uuid.UUID]) -> None:
    for tid in tenant_ids:
        await db_pool.execute("DELETE FROM oauth_states WHERE tenant_id = %s", (tid,))
        await db_pool.execute("DELETE FROM slack_review_messages WHERE tenant_id = %s", (tid,))
        await db_pool.execute("DELETE FROM integration_resources WHERE tenant_id = %s", (tid,))
        await db_pool.execute("DELETE FROM integrations WHERE tenant_id = %s", (tid,))
        await db_pool.execute("DELETE FROM tenant_admins WHERE tenant_id = %s", (tid,))
        await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tid,))


async def _connect_start(client: httpx.AsyncClient, headers: dict[str, str]) -> str:
    resp = await client.get("/integrations/slack/connect", headers=headers)
    assert resp.status_code == 200, resp.text
    url = resp.json()["authorize_url"]
    qs = parse_qs(urlparse(url).query)
    return qs["state"][0]


@pytest.mark.asyncio
async def test_connect_start_requires_admin(monkeypatch):
    _setup_env(monkeypatch)
    await db_pool.init_db_pool()
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/integrations/slack/connect")
            assert resp.status_code == 401
    finally:
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_connect_start_uses_admins_tenant_not_query(monkeypatch):
    _setup_env(monkeypatch)
    await db_pool.init_db_pool()
    tenant_a = None
    tenant_b = None
    try:
        tenant_a, headers_a = await _make_admin("Connect Tenant A")
        tenant_b, _ = await _make_admin("Connect Tenant B")
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(
                f"/integrations/slack/connect?tenant_id={tenant_b}&admin_id={uuid.uuid4()}",
                headers=headers_a,
            )
            assert resp.status_code == 200
            url = resp.json()["authorize_url"]
            assert url.startswith("https://slack.com/oauth/v2/authorize?")
            qs = parse_qs(urlparse(url).query)
            assert qs["redirect_uri"][0] == "https://example.ngrok-free.app/integrations/slack/callback"
            assert set(qs["scope"][0].split(",")) == set(SLACK_BOT_SCOPES)
            claims = verify_oauth_state(qs["state"][0])
            assert claims["tenant_id"] == str(tenant_a)
            assert claims["tenant_id"] != str(tenant_b)
    finally:
        await _cleanup_tenants([t for t in (tenant_a, tenant_b) if t])
        await db_pool.close_db_pool()


def test_state_tampered_rejected(monkeypatch):
    _setup_env(monkeypatch)
    state, _, _ = oauth_state.create_oauth_state(uuid.uuid4(), uuid.uuid4())
    tampered = state[:-1] + ("0" if state[-1] != "0" else "1")
    with pytest.raises(ValueError):
        verify_oauth_state(tampered)
    with pytest.raises(ValueError):
        verify_oauth_state("not-a-state")


@pytest.mark.asyncio
async def test_state_expired_rejected(monkeypatch):
    _setup_env(monkeypatch)
    await db_pool.init_db_pool()
    tenant_id = None
    try:
        tenant_id, headers = await _make_admin("Expired State Tenant")
        monkeypatch.setattr(oauth_state, "STATE_TTL_SECONDS", -5)
        fake = FakeSlack()
        monkeypatch.setattr("api.slack_routes.get_slack_client", lambda: fake.client())
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            state = await _connect_start(client, headers)
            resp = await client.get(f"/integrations/slack/callback?code=abc&state={state}")
            assert resp.status_code == 302
            assert "slack_error=invalid_state" in resp.headers["location"]
            assert len(fake.oauth_requests) == 0
            assert await get_latest_slack_integration(tenant_id) is None
    finally:
        await _cleanup_tenants([tenant_id] if tenant_id else [])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_state_reuse_rejected(monkeypatch):
    _setup_env(monkeypatch)
    await db_pool.init_db_pool()
    tenant_id = None
    try:
        tenant_id, headers = await _make_admin("Reuse State Tenant")
        fake = FakeSlack()
        monkeypatch.setattr("api.slack_routes.get_slack_client", lambda: fake.client())
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            state = await _connect_start(client, headers)
            first = await client.get(f"/integrations/slack/callback?code=code1&state={state}")
            assert "slack=connected" in first.headers["location"]
            second = await client.get(f"/integrations/slack/callback?code=code1&state={state}")
            assert second.status_code == 302
            assert "slack_error=invalid_state" in second.headers["location"]
            assert len(fake.oauth_requests) == 1
    finally:
        await _cleanup_tenants([tenant_id] if tenant_id else [])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_callback_stores_team_id_and_tenant(monkeypatch):
    _setup_env(monkeypatch)
    await db_pool.init_db_pool()
    tenant_id = None
    try:
        tenant_id, headers = await _make_admin("Callback Store Tenant")
        fake = FakeSlack(team_id="T_STORE", team_name="Store Workspace", installer="UINST")
        monkeypatch.setattr("api.slack_routes.get_slack_client", lambda: fake.client())
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            state = await _connect_start(client, headers)
            resp = await client.get(f"/integrations/slack/callback?code=code-ok&state={state}")
            assert resp.status_code == 302
            assert resp.headers["location"].startswith("http://localhost:3000/dashboard/settings/integrations")
            assert "slack=connected" in resp.headers["location"]

        row = await get_latest_slack_integration(tenant_id)
        assert row is not None
        assert row["tenant_id"] == tenant_id
        assert row["external_account_id"] == "T_STORE"
        assert row["external_name"] == "Store Workspace"
        assert row["status"] == "active"
        assert row["connected_at"] is not None
        assert row["metadata"]["bot_user_id"] == "UBOT"
        assert row["metadata"]["team_id"] == "T_STORE"
        assert "chat:write" in row["scopes"]
    finally:
        await _cleanup_tenants([tenant_id] if tenant_id else [])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_token_is_encrypted_in_db(monkeypatch):
    _setup_env(monkeypatch)
    await db_pool.init_db_pool()
    tenant_id = None
    try:
        tenant_id, headers = await _make_admin("Encrypted Token Tenant")
        plain_token = "xoxb-super-secret-plain"
        fake = FakeSlack(token=plain_token)
        monkeypatch.setattr("api.slack_routes.get_slack_client", lambda: fake.client())
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            state = await _connect_start(client, headers)
            await client.get(f"/integrations/slack/callback?code=c&state={state}")

        raw = await db_pool.fetch_one(
            "SELECT access_token_encrypted FROM integrations WHERE tenant_id = %s AND provider = 'slack'",
            (tenant_id,),
        )
        assert raw["access_token_encrypted"] != plain_token
        assert plain_token not in raw["access_token_encrypted"]
        decrypted = get_slack_token_fernet().decrypt(raw["access_token_encrypted"].encode()).decode()
        assert decrypted == plain_token
    finally:
        await _cleanup_tenants([tenant_id] if tenant_id else [])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_installer_added_as_approver(monkeypatch):
    _setup_env(monkeypatch)
    await db_pool.init_db_pool()
    tenant_id = None
    try:
        tenant_id, headers = await _make_admin("Approver Tenant")
        fake = FakeSlack(installer="UINSTALLER9")
        monkeypatch.setattr("api.slack_routes.get_slack_client", lambda: fake.client())
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            state = await _connect_start(client, headers)
            await client.get(f"/integrations/slack/callback?code=c&state={state}")

        row = await get_latest_slack_integration(tenant_id)
        assert row["metadata"]["approver_slack_user_ids"] == ["UINSTALLER9"]
    finally:
        await _cleanup_tenants([tenant_id] if tenant_id else [])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_workspace_taken_by_other_tenant_refused_nothing_stored(monkeypatch):
    _setup_env(monkeypatch)
    await db_pool.init_db_pool()
    tenants = []
    try:
        tenant_a, headers_a = await _make_admin("Taken A")
        tenant_b, _ = await _make_admin("Taken B")
        tenants.extend([tenant_a, tenant_b])

        # Tenant B already has an active Slack workspace for T_TAKEN.
        from integrations.slack.client import encrypt_slack_token

        await db_pool.execute(
            """
            INSERT INTO integrations (tenant_id, provider, status, external_account_id, external_name,
                access_token_encrypted, scopes, metadata, connected_at)
            VALUES (%s, 'slack', 'active', 'T_TAKEN', 'Other Workspace', %s, %s, '{}'::jsonb, now())
            """,
            (tenant_b, encrypt_slack_token("xoxb-other"), ["chat:write"]),
        )

        fake = FakeSlack(team_id="T_TAKEN")
        monkeypatch.setattr("api.slack_routes.get_slack_client", lambda: fake.client())
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            state = await _connect_start(client, headers_a)
            resp = await client.get(f"/integrations/slack/callback?code=c&state={state}")
            assert resp.status_code == 302
            assert "slack_error=workspace_taken" in resp.headers["location"]

        assert await get_latest_slack_integration(tenant_a) is None
        row_b = await get_latest_slack_integration(tenant_b)
        assert row_b["external_account_id"] == "T_TAKEN"
        assert row_b["status"] == "active"
    finally:
        await _cleanup_tenants(tenants)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_same_tenant_reconnect_updates_same_row(monkeypatch):
    _setup_env(monkeypatch)
    await db_pool.init_db_pool()
    tenant_id = None
    try:
        tenant_id, headers = await _make_admin("Reconnect Tenant")
        fake = FakeSlack(team_id="T_RECON", team_name="First Name", token="xoxb-first", installer="UONE")
        monkeypatch.setattr("api.slack_routes.get_slack_client", lambda: fake.client())
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            state1 = await _connect_start(client, headers)
            await client.get(f"/integrations/slack/callback?code=c1&state={state1}")
            row1 = await get_latest_slack_integration(tenant_id)
            first_id = row1["id"]

            # Save review settings on the first connection.
            resp_settings = await client.patch(
                "/integrations/slack/settings",
                json={"review_channel_id": "C1234567"},
                headers=headers,
            )
            assert resp_settings.status_code == 200

            # Reconnect same workspace with a new token and team name.
            fake.team_name = "Renamed Workspace"
            fake.token = "xoxb-second"
            state2 = await _connect_start(client, headers)
            resp2 = await client.get(f"/integrations/slack/callback?code=c2&state={state2}")
            assert "slack=connected" in resp2.headers["location"]

        rows = await db_pool.fetch_all(
            "SELECT id, access_token_encrypted, metadata, external_name, status FROM integrations WHERE tenant_id = %s AND provider = 'slack'",
            (tenant_id,),
        )
        assert len(rows) == 1
        assert rows[0]["id"] == first_id
        assert rows[0]["status"] == "active"
        assert rows[0]["external_name"] == "Renamed Workspace"
        assert rows[0]["metadata"]["review_channel_id"] == "C1234567"
        assert rows[0]["metadata"]["approver_slack_user_ids"] == ["UONE"]
        decrypted = get_slack_token_fernet().decrypt(rows[0]["access_token_encrypted"].encode()).decode()
        assert decrypted == "xoxb-second"
    finally:
        await _cleanup_tenants([tenant_id] if tenant_id else [])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_missing_scopes_refused(monkeypatch):
    _setup_env(monkeypatch)
    await db_pool.init_db_pool()
    tenant_id = None
    try:
        tenant_id, headers = await _make_admin("Missing Scopes Tenant")
        fake = FakeSlack(scope="channels:history,channels:read")
        monkeypatch.setattr("api.slack_routes.get_slack_client", lambda: fake.client())
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            state = await _connect_start(client, headers)
            resp = await client.get(f"/integrations/slack/callback?code=c&state={state}")
            assert "slack_error=missing_scopes" in resp.headers["location"]
        assert await get_latest_slack_integration(tenant_id) is None
    finally:
        await _cleanup_tenants([tenant_id] if tenant_id else [])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_user_denied_redirects(monkeypatch):
    _setup_env(monkeypatch)
    await db_pool.init_db_pool()
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/integrations/slack/callback?error=access_denied&state=whatever")
            assert resp.status_code == 302
            assert "slack_error=denied" in resp.headers["location"]
    finally:
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_exchange_failed_redirects(monkeypatch):
    _setup_env(monkeypatch)
    await db_pool.init_db_pool()
    tenant_id = None
    try:
        tenant_id, headers = await _make_admin("Exchange Fail Tenant")
        fake = FakeSlack(fail_oauth=True)
        monkeypatch.setattr("api.slack_routes.get_slack_client", lambda: fake.client())
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            state = await _connect_start(client, headers)
            resp = await client.get(f"/integrations/slack/callback?code=c&state={state}")
            assert "slack_error=exchange_failed" in resp.headers["location"]
    finally:
        await _cleanup_tenants([tenant_id] if tenant_id else [])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_disconnect_revokes_wipes_token_and_events_ignored_after(monkeypatch):
    _setup_env(monkeypatch)
    await db_pool.init_db_pool()
    tenant_id = None
    try:
        tenant_id, headers = await _make_admin("Disconnect Tenant")
        fake = FakeSlack(team_id="T_DISCONNECT")
        monkeypatch.setattr("api.slack_routes.get_slack_client", lambda: fake.client())
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            state = await _connect_start(client, headers)
            await client.get(f"/integrations/slack/callback?code=c&state={state}")
            row_before = await get_latest_slack_integration(tenant_id)
            assert row_before["status"] == "active"

            resp = await client.post("/integrations/slack/disconnect", headers=headers)
            assert resp.status_code == 200
            assert resp.json()["status"] == "disconnected"

        row = await db_pool.fetch_one(
            "SELECT status, access_token_encrypted, disconnected_at FROM integrations WHERE id = %s AND tenant_id = %s",
            (row_before["id"], tenant_id),
        )
        assert row["status"] == "disconnected"
        assert row["access_token_encrypted"] is None
        assert row["disconnected_at"] is not None
        assert "auth.revoke" in fake.calls
        assert await get_active_slack_integration_by_team_id("T_DISCONNECT") is None
    finally:
        await _cleanup_tenants([tenant_id] if tenant_id else [])
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_settings_validation_and_status_never_returns_token(monkeypatch):
    _setup_env(monkeypatch)
    await db_pool.init_db_pool()
    tenant_id = None
    try:
        tenant_id, headers = await _make_admin("Settings Tenant")
        secret_token = "xoxb-status-secret"
        fake = FakeSlack(token=secret_token)
        monkeypatch.setattr("api.slack_routes.get_slack_client", lambda: fake.client())
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r_not_default = await client.patch(
                "/integrations/slack/settings",
                json={"review_channel_id": "C123456"},
                headers=headers,
            )
            assert r_not_default.status_code == 404  # no integration yet

            state = await _connect_start(client, headers)
            await client.get(f"/integrations/slack/callback?code=c&state={state}")

            bad_channel = await client.patch(
                "/integrations/slack/settings",
                json={"review_channel_id": "not-a-channel!"},
                headers=headers,
            )
            assert bad_channel.status_code == 422

            bad_approver = await client.patch(
                "/integrations/slack/settings",
                json={"approver_slack_user_ids": ["not-user"]},
                headers=headers,
            )
            assert bad_approver.status_code == 422

            good = await client.patch(
                "/integrations/slack/settings",
                json={"review_channel_id": "C123456", "approver_slack_user_ids": ["U1", "W2"]},
                headers=headers,
            )
            assert good.status_code == 200
            assert good.json()["review_channel_id"] == "C123456"
            assert good.json()["approver_slack_user_ids"] == ["U1", "W2"]

            status = await client.get("/integrations/slack/status", headers=headers)
            assert status.status_code == 200
            data = status.json()
            assert data["connected"] is True
            assert data["team_name"] == "Acme Workspace"
            assert data["review_channel_id"] == "C123456"
            assert data["approver_slack_user_ids"] == ["U1", "W2"]
            assert secret_token not in status.text
            assert "access_token" not in status.text
    finally:
        await _cleanup_tenants([tenant_id] if tenant_id else [])
        await db_pool.close_db_pool()


def test_slack_disabled_missing_env_fails_validation(monkeypatch):
    from config.slack_config import validate_slack_config

    monkeypatch.setenv("SLACK_ENABLED", "true")
    monkeypatch.delenv("SLACK_CLIENT_ID", raising=False)
    with pytest.raises(RuntimeError, match="SLACK_CLIENT_ID"):
        validate_slack_config()

    monkeypatch.setenv("SLACK_ENABLED", "false")
    monkeypatch.delenv("SLACK_CLIENT_SECRET", raising=False)
    validate_slack_config()
