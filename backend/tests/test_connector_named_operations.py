"""Check named connector operations, identity namespaces, and OAuth caching."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from aiohttp import web

from api.connector_routes import ConnectorSettings, _validate
from connectors.configuration import expand_operations
from connectors.rest import RestConnector
from connectors.sql import validate_query
from connectors.runner import ConnectorResult, ConnectorRunner
from graph.nodes.context_node import context_node


def test_named_rest_and_sql_operations_validate_fields():
    rest = {"base_url": "https://example.com", "endpoints": {
        "orders": {"path": "/orders/{{customer.email}}", "mapping": {"status": {"path": "$.status", "type": "string"}}},
        "profile": {"path": "/profile/{{customer.external_id}}", "mapping": {"name": {"path": "$.name", "type": "string"}}}},
        "identity_system": "shop"}
    _validate(ConnectorSettings(name="rest", kind="rest", config=rest, allowed_fields=["orders.status", "profile.name"]))
    assert [name for name, _ in expand_operations("rest", rest)] == ["orders", "profile"]
    with pytest.raises(ValueError):
        _validate(ConnectorSettings(name="rest", kind="rest", config={**rest, "identity_system": ""}))
    sql = {"dialect": "postgres", "host": "db.example", "port": 5432, "database": "shop",
           "allowed_tables": [{"schema": "public", "table": "orders"}], "queries": {
               "orders": {"query": "SELECT orders.status FROM public.orders WHERE orders.email = :email", "field_types": {"status": "string"}}}}
    _validate(ConnectorSettings(name="sql", kind="sql", config=sql, allowed_fields=["orders.rows.status"]))


def test_sql_identity_parameter_requires_approved_column():
    tables = {("public", "orders")}
    query = "SELECT orders.status FROM public.orders WHERE orders.customer_email = :email"
    with pytest.raises(ValueError):
        validate_query(query, tables, "postgres")
    validate_query(query, tables, "postgres", {"email": "customer_email"})
    with pytest.raises(ValueError):
        validate_query("SELECT orders.status FROM public.orders WHERE orders.status = :email", tables, "postgres")


@pytest.mark.asyncio
async def test_named_operations_use_namespaced_resolved_identity(monkeypatch):
    tenant, ticket, customer, connector = uuid4(), uuid4(), uuid4(), uuid4()
    config = {"base_url": "https://example.com", "identity_system": "shop", "endpoints": {
        "one": {"path": "/{{customer.external_id}}", "mapping": {"status": {"path": "$.status", "type": "string"}}},
        "two": {"path": "/{{customer.external_id}}", "mapping": {"status": {"path": "$.status", "type": "string"}}}}}
    configs = [{"id": connector, "kind": "rest", "config": config, "encrypted_secret": None,
                "encrypted_key": None, "allowed_fields": ["one.status", "two.status"]}]
    identifiers = [{"type": "external_id", "system": "shop", "value": "own"},
                   {"type": "external_id", "system": "other", "value": "other"}]
    monkeypatch.setattr("graph.nodes.context_node.db_pool.fetch_all", AsyncMock(side_effect=[configs, identifiers]))
    monkeypatch.setattr("graph.nodes.context_node.db_pool.fetch_one", AsyncMock(return_value={"customer_id": customer,
        "identity_level": "verified", "identity_source": "slack_signed", "active_turn_id": None, "active_revision": None}))
    call = AsyncMock(return_value=ConnectorResult({"status": "ready"}, "success"))
    monkeypatch.setattr("graph.nodes.context_node.runner.run", call)
    result = await context_node({"tenant_id": tenant, "ticket_id": ticket, "customer_id": customer, "identity_level": "verified"})
    assert result["connector_context"][str(connector)] == {"one": {"status": "ready"}, "two": {"status": "ready"}}
    assert call.await_count == 2
    assert all(call_args.args[3] == {"external_id": "own"} for call_args in call.await_args_list)


@pytest.mark.asyncio
async def test_oauth_token_cache_is_scoped_to_connector(monkeypatch):
    monkeypatch.setenv("TRIAX_ALLOW_PRIVATE_CONNECTOR_HOSTS", "1")
    monkeypatch.setenv("ENVIRONMENT", "development")
    requests = []
    async def token(request):
        requests.append(1)
        return web.json_response({"access_token": "test-access-token", "expires_in": 300})
    app = web.Application()
    app.router.add_post("/token", token)
    server = web.AppRunner(app)
    await server.setup()
    site = web.TCPSite(server, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        origin = f"http://127.0.0.1:{port}"
        config = {"base_url": origin, "auth": {"type": "oauth_client_credentials", "token_url": origin + "/token"},
                  "endpoint": {"path": "/"}, "mapping": {"status": {"path": "$.status", "type": "string"}}}
        credentials = {"client_id": "test-client", "client_secret": "test-secret"}
        first = RestConnector(config, credentials, cache_namespace="tenant-a:connector-a")
        second = RestConnector(config, credentials, cache_namespace="tenant-a:connector-a")
        other = RestConnector(config, credentials, cache_namespace="tenant-b:connector-a")
        assert (await first._headers()) == (await second._headers())
        await other._headers()
        assert len(requests) == 2
        assert first.sensitive_values() == (b"test-access-token",)
        first._request = AsyncMock(return_value={"status": "test-access-token"})
        async def audit(event):
            pass
        state = {"tenant_id": uuid4(), "customer_id": uuid4(), "identity_level": "verified"}
        result = await ConnectorRunner(audit).run(first, state, uuid4(), {}, {"status"})
        assert result.status == "failed" and not result.data
    finally:
        await server.cleanup()
