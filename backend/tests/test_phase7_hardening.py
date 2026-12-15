import hashlib
import hmac
import time
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.main import app, get_cors_origins
from integrations.email_forward.adapter import EmailForwardAdapter
from integrations.webhook import WebhookAdapter
from utils.auth import _get_auth_secret


def test_cors_refuses_wildcard_in_production(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    with pytest.raises(RuntimeError):
        get_cors_origins()

    monkeypatch.setenv("CORS_ORIGINS", "*")
    with pytest.raises(RuntimeError):
        get_cors_origins()

    monkeypatch.setenv("CORS_ORIGINS", "https://app.triax.example")
    assert get_cors_origins() == ["https://app.triax.example"]


def test_dashboard_auth_secret_has_no_fallbacks(monkeypatch):
    monkeypatch.delenv("DASHBOARD_AUTH_SECRET", raising=False)
    monkeypatch.setenv("APPROVAL_HMAC_SECRET", "other-secret")
    monkeypatch.setenv("CREDENTIALS_ENCRYPTION_KEY", "another-secret")
    with pytest.raises(RuntimeError, match="DASHBOARD_AUTH_SECRET"):
        _get_auth_secret()


def test_neon_proxy_nonce_replay_rejected(monkeypatch):
    monkeypatch.setenv("DASHBOARD_AUTH_SECRET", "proxy-secret-xyz")
    ts = str(int(time.time()))
    nonce = f"nonce-{uuid.uuid4()}"
    email = "admin@example.com"
    sig = hmac.new(
        b"proxy-secret-xyz",
        f"{email}:{ts}:{nonce}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    headers = {
        "x-neon-user-email": email,
        "x-neon-ts": ts,
        "x-neon-nonce": nonce,
        "x-neon-sig": sig,
    }

    seen: set[str] = set()

    async def fake_fetch_one(query: str, params: tuple = ()):
        if "INSERT INTO proxy_nonces" in query:
            n = params[0]
            if n in seen:
                return None
            seen.add(n)
            return {"nonce": n}
        return None

    fake_admin = {
        "id": uuid.uuid4(),
        "tenant_id": uuid.uuid4(),
        "email": email,
        "name": "Admin",
        "role": "admin",
    }

    with (
        patch("api.main.init_db_pool", new=AsyncMock()),
        patch("api.main.close_db_pool", new=AsyncMock()),
        patch("api.main.build_graph", return_value=MagicMock()),
        patch("tools.db_pool.execute", new=AsyncMock()),
        patch("tools.db_pool.fetch_one", side_effect=fake_fetch_one),
        patch("tools.database.admins.get_admin_by_email", new=AsyncMock(return_value=fake_admin)),
        patch(
            "api.dashboard_routes.get_tenant",
            new=AsyncMock(return_value={"id": fake_admin["tenant_id"], "name": "Test Tenant", "config": {}}),
        ),
    ):
        with TestClient(app) as client:
            first = client.get("/auth/me", headers=headers)
            assert first.status_code == 200
            second = client.get("/auth/me", headers=headers)
            assert second.status_code == 401
            assert "Replayed" in second.json()["detail"]


def test_webhook_and_email_forward_timestamp_replay_check():
    body = b'{"id": "1"}'
    secret = "whsec_test"
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

    wh = WebhookAdapter(uuid.uuid4(), secret=secret)
    assert wh.verify_request({"x-webhook-signature": sig}, body) is True
    assert wh.verify_request({"x-webhook-signature": sig, "x-webhook-timestamp": str(int(time.time()))}, body) is True
    assert wh.verify_request({"x-webhook-signature": sig, "x-webhook-timestamp": str(int(time.time()) - 600)}, body) is False

    ef = EmailForwardAdapter(uuid.uuid4(), webhook_secret=secret)
    assert ef.verify_request({"x-email-signature": sig}, body) is True
    assert ef.verify_request({"x-email-signature": sig, "x-email-timestamp": str(int(time.time()) - 600)}, body) is False
