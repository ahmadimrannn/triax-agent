"""Check connector routes never return submitted credentials."""

import base64
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

from api.main import app
from utils.auth import AuthenticatedAdmin, get_current_admin
from api.connector_routes import list_connectors
from graph.nodes.context_node import context_node


@pytest.mark.asyncio
async def test_no_secret_in_logs_or_api_responses(monkeypatch, caplog):
    secret = "sensitive-connector-password"
    encoded = base64.b64encode(secret.encode()).decode()
    encrypted = "opaque-encrypted-secret"
    admin = AuthenticatedAdmin(uuid4(), uuid4(), "admin@example.com", "Admin", "admin")
    app.dependency_overrides[get_current_admin] = lambda: admin
    monkeypatch.setattr("api.connector_routes.set_secret", AsyncMock(side_effect=ValueError(secret)))
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            response = await client.put(f"/dashboard/connectors/{uuid4()}/credentials", json={"credentials": {"password": secret}})
            assert response.status_code == 400
            assert all(value not in response.text and value not in caplog.text for value in (secret, encoded, encrypted))
            response = await client.post("/dashboard/connectors", json={"name": 23, "config": {"password": secret}})
            assert response.status_code == 400
            assert secret not in response.text
    finally:
        app.dependency_overrides.pop(get_current_admin, None)


@pytest.mark.asyncio
async def test_connector_health_lists_rest_and_sql(monkeypatch):
    admin = AuthenticatedAdmin(uuid4(), uuid4(), "admin@example.com", "Admin", "admin")
    rows = [{"id": uuid4(), "kind": kind, "name": kind, "config": {}, "allowed_fields": [],
             "enabled": True, "calls": 20, "successes": 20, "p95_ms": 10.0,
             "last_call": None, "last_error": None, "circuit_state": "closed"}
            for kind in ("rest", "sql")]
    monkeypatch.setattr("api.connector_routes.db_pool.fetch_all", AsyncMock(return_value=rows))
    result = await list_connectors(admin)
    assert [item["kind"] for item in result["connectors"]] == ["rest", "sql"]
    assert all(item["healthy"] for item in result["connectors"])


@pytest.mark.asyncio
async def test_unverified_identity_skips_connector_and_holds(monkeypatch):
    tenant, ticket, customer, connector = uuid4(), uuid4(), uuid4(), uuid4()
    configs = [{"id": connector, "kind": "rest", "config": {}, "encrypted_secret": None,
                "encrypted_key": None, "allowed_fields": []}]
    monkeypatch.setattr("graph.nodes.context_node.db_pool.fetch_all", AsyncMock(return_value=configs))
    monkeypatch.setattr("graph.nodes.context_node.db_pool.fetch_one", AsyncMock(return_value={"customer_id": customer,
        "identity_level": "unverified", "active_turn_id": None, "active_revision": None}))
    audit = AsyncMock()
    call = AsyncMock()
    monkeypatch.setattr("graph.nodes.context_node.write_connector_audit", audit)
    monkeypatch.setattr("graph.nodes.context_node.runner.run", call)
    result = await context_node({"tenant_id": tenant, "ticket_id": ticket, "customer_id": customer,
                                 "identity_level": "unverified"})
    assert result["connector_holds"] == ["connector_skipped_unverified_identity"]
    call.assert_not_awaited()
    audit.assert_awaited_once()


@pytest.mark.asyncio
async def test_unverified_connector_test_route_returns_hold_not_500(monkeypatch):
    tenant, ticket, customer, connector = uuid4(), uuid4(), uuid4(), uuid4()
    admin = AuthenticatedAdmin(uuid4(), tenant, "admin@example.com", "Admin", "admin")
    app.dependency_overrides[get_current_admin] = lambda: admin
    ticket_row = {"customer_id": customer, "identity_level": "unverified", "active_turn_id": None, "active_revision": None}
    configs = [{"id": connector, "kind": "rest", "config": {}, "encrypted_secret": None,
                "encrypted_key": None, "allowed_fields": []}]
    monkeypatch.setattr("api.connector_routes.db_pool.fetch_one", AsyncMock(return_value=ticket_row))
    monkeypatch.setattr("api.connector_routes.db_pool.fetch_all", AsyncMock(return_value=configs))
    monkeypatch.setattr("graph.nodes.context_node.write_connector_audit", AsyncMock())
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(f"/dashboard/connectors/{connector}/test/{ticket}")
        assert response.status_code == 200
        assert response.json()["connector_holds"] == ["connector_skipped_unverified_identity"]
    finally:
        app.dependency_overrides.pop(get_current_admin, None)


@pytest.mark.asyncio
async def test_post_approval_routes_require_admin_and_preserve_tenant(monkeypatch):
    tenant, ticket, connector, approval, admin_id = (uuid4() for _ in range(5))
    admin = AuthenticatedAdmin(admin_id, tenant, "admin@example.com", "Admin", "admin")
    prepare = AsyncMock(return_value={"approval_id": approval, "method": "POST", "url": "https://example.test/lookup", "body": {}, "warning": "One attempt"})
    execute = AsyncMock(return_value={"status": "uncertain", "data": {}, "hold_reason": "connector_post_outcome_uncertain"})
    monkeypatch.setattr("api.connector_routes.prepare_post", prepare)
    monkeypatch.setattr("api.connector_routes.execute_approved_post", execute)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.post(f"/dashboard/connectors/{connector}/post-preview/{ticket}")).status_code == 401
            app.dependency_overrides[get_current_admin] = lambda: admin
            assert (await client.post(f"/dashboard/connectors/{connector}/post-preview/{ticket}?operation=lookup")).status_code == 200
            assert (await client.post(f"/dashboard/connectors/post-approvals/{approval}/execute")).json()["status"] == "uncertain"
        prepare.assert_awaited_once_with(tenant, connector, ticket, "lookup")
        execute.assert_awaited_once_with(tenant, approval, admin_id)
    finally:
        app.dependency_overrides.pop(get_current_admin, None)
