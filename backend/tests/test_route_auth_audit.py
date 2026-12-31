import os
import time
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.routing import APIRoute

from api.main import app
from tools import db_pool
from tools.database.admins import create_tenant_admin, get_admin_by_email
from tools.database.tenants import create_tenant
from utils.auth import (
    create_access_token,
    get_current_admin,
    get_current_action_reviewer,
    get_process_ticket_auth,
    require_superadmin,
)

# Explicit allow-list of routes that do not use admin/service/superadmin Depends()
PUBLIC_ROUTES = {
    ("GET", "/openapi.json"),
    ("GET", "/docs"),
    ("GET", "/docs/oauth2-redirect"),
    ("GET", "/redoc"),
    ("POST", "/auth/login"),
    ("GET", "/approvals/decide"),
    ("POST", "/webhooks/slack/events"),        # signature-verified Slack Events webhook
    ("POST", "/webhooks/slack/interactions"),  # signature-verified Slack Interactivity webhook
    ("GET", "/integrations/slack/callback"),   # protected by signed, single-use OAuth state
    ("POST", "/webhooks/email/inbound/{tenant_slug}"),
    ("POST", "/webhooks/customer/{tenant_slug}"),  # tenant-specific signed webhook
}

AUTH_DEPS = {get_current_admin, get_current_action_reviewer, require_superadmin, get_process_ticket_auth}


def _route_has_auth_dep(route: APIRoute) -> bool:
    for dep in route.dependant.dependencies:
        if dep.call in AUTH_DEPS:
            return True
    return False


def test_every_route_has_auth_or_is_explicitly_public():
    unprotected = []
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        for method in route.methods or ():
            if method in {"HEAD", "OPTIONS"}:
                continue
            if (method, route.path) in PUBLIC_ROUTES:
                continue
            if not _route_has_auth_dep(route):
                unprotected.append(f"{method} {route.path}")
    assert not unprotected, f"Unprotected routes found: {unprotected}"


@pytest.mark.asyncio
async def test_public_routes_reject_requests_without_valid_signature_or_state(monkeypatch):
    """Each public route must reject its request when the signature or OAuth state is missing/invalid."""
    from cryptography.fernet import Fernet

    monkeypatch.setenv("SLACK_SIGNING_SECRET", "route-auth-slack-secret")
    monkeypatch.setenv("SLACK_ENABLED", "true")
    monkeypatch.setenv("SLACK_CLIENT_ID", "route-client-id")
    monkeypatch.setenv("SLACK_CLIENT_SECRET", "route-client-secret")
    monkeypatch.setenv("SLACK_STATE_SECRET", "route-state-secret")
    monkeypatch.setenv("SLACK_TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://example.ngrok-free.app")
    monkeypatch.setenv("DASHBOARD_URL", "http://localhost:3000/dashboard")

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_events = await client.post(
            "/webhooks/slack/events",
            content=b'{"type":"url_verification","challenge":"x"}',
            headers={"X-Slack-Request-Timestamp": str(int(time.time())), "X-Slack-Signature": "v0=bad"},
        )
        assert r_events.status_code == 401

        r_events_missing = await client.post("/webhooks/slack/events", content=b"{}")
        assert r_events_missing.status_code == 401

        r_interactions = await client.post(
            "/webhooks/slack/interactions",
            content=b"payload=%7B%7D",
            headers={"X-Slack-Request-Timestamp": str(int(time.time())), "X-Slack-Signature": "v0=bad"},
        )
        assert r_interactions.status_code == 401

        r_callback_missing = await client.get("/integrations/slack/callback")
        assert r_callback_missing.status_code == 302
        assert "slack_error=invalid_state" in r_callback_missing.headers["location"]

        r_callback_tampered = await client.get("/integrations/slack/callback?code=abc&state=tampered.value")
        assert r_callback_tampered.status_code == 302
        assert "slack_error=invalid_state" in r_callback_tampered.headers["location"]


@pytest.mark.asyncio
async def test_slack_admin_routes_require_admin():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        assert (await client.get("/integrations/slack/connect")).status_code == 401
        assert (await client.post("/integrations/slack/disconnect")).status_code == 401
        assert (await client.patch("/integrations/slack/settings", json={})).status_code == 401
        assert (await client.post("/integrations/slack/test-review-channel")).status_code == 401
        assert (await client.get("/integrations/slack/status")).status_code == 401


@pytest.mark.asyncio
async def test_cross_tenant_and_superadmin_auth_enforced(monkeypatch):
    monkeypatch.setenv("DASHBOARD_AUTH_SECRET", "test-auth-secret")
    monkeypatch.setenv("SUPERADMIN_API_KEY", "super-secret-key")
    monkeypatch.setenv("SERVICE_API_KEY", "service-secret-key")

    await db_pool.init_db_pool()
    created_tenant_ids = []
    try:
        tid_a = await create_tenant(name="AuthAuditA", slug=f"auth-audit-a-{uuid.uuid4().hex[:8]}")
        tid_b = await create_tenant(name="AuthAuditB", slug=f"auth-audit-b-{uuid.uuid4().hex[:8]}")
        created_tenant_ids.extend([tid_a, tid_b])

        email_a = f"admin_a_{uuid.uuid4().hex[:8]}@example.com"
        await create_tenant_admin(tid_a, email_a, "pw12345678", "Admin A")
        admin_a = await get_admin_by_email(email_a)
        token_a = create_access_token(admin_a)
        hdr_a = {"Authorization": f"Bearer {token_a}"}

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Unauthenticated calls must fail with 401/403
            assert (await client.get("/tickets")).status_code == 401
            assert (await client.post("/tickets/process", json={"ticket_text": "hi"})).status_code == 401
            assert (await client.get("/tenants")).status_code == 403
            assert (await client.post("/tenants", json={"name": "X", "slug": "x"})).status_code == 403
            assert (await client.delete(f"/tenants/{tid_b}")).status_code == 403

            # Superadmin key works for /tenants
            r_list = await client.get("/tenants", headers={"X-Superadmin-Key": "super-secret-key"})
            assert r_list.status_code == 200

            # Cross-tenant calls by admin A targeting tenant B must return 403
            assert (await client.get(f"/tickets?tenant_id={tid_b}", headers=hdr_a)).status_code == 403
            assert (await client.get(f"/tickets/{uuid.uuid4()}?tenant_id={tid_b}", headers=hdr_a)).status_code == 403
            assert (
                await client.post(
                    f"/tickets/{uuid.uuid4()}/decide",
                    json={"tenant_id": str(tid_b), "action": "approve"},
                    headers=hdr_a,
                )
            ).status_code == 403
            assert (
                await client.post(
                    f"/documents/upload?title=doc&tenant_id={tid_b}",
                    files={"file": ("doc.txt", b"hello", "text/plain")},
                    headers=hdr_a,
                )
            ).status_code == 403
            assert (await client.get(f"/tenants/{tid_b}/usage", headers=hdr_a)).status_code == 403
            assert (await client.patch(f"/tenants/{tid_b}/config", json={"mode": "assist"}, headers=hdr_a)).status_code == 403
            assert (
                await client.post(
                    "/tickets/process",
                    json={"tenant_id": str(tid_b), "ticket_text": "hi"},
                    headers=hdr_a,
                )
            ).status_code == 403

            # Service key can call /tickets/process with explicit tenant_id
            app.state.graph = MagicMock()
            with patch("api.main.execute_graph", new=AsyncMock(return_value={"ok": True})):
                r_svc = await client.post(
                    "/tickets/process",
                    json={"tenant_id": str(tid_b), "ticket_text": "hi"},
                    headers={"X-Service-Key": "service-secret-key"},
                )
                assert r_svc.status_code == 200
    finally:
        for tid in created_tenant_ids:
            await db_pool.execute("DELETE FROM tenant_admins WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tid,))
        await db_pool.close_db_pool()
