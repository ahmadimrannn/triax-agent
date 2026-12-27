"""Check connector safety rules without calling external systems."""

import ast
import asyncio
import json
import socket
import ssl
import os
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest
import psycopg
from psycopg import sql
from aiohttp import web

from connectors.network import CheckedResolver, check_address, check_url
from connectors.rest import RestConnector, render_template, validate_template
from connectors.sql import SqlConnector, validate_query
from scripts.safe_test_database import assert_current_test_database
from connectors.base import Connector
from connectors.runner import ConnectorRunner, filter_allowed_fields
from pydantic import BaseModel


class FakeOutput(BaseModel):
    order: str


class FakeConnector(Connector):
    name = "fake"
    auth_type = "none"
    scope = "read"
    output_schema = FakeOutput

    async def execute(self, identity):
        return {"order": "ready"}


@pytest.mark.parametrize("address", ["127.0.0.1", "::1", "10.0.0.1", "192.168.1.1", "172.16.0.1", "169.254.169.254", "0.0.0.0", "::ffff:127.0.0.1", "100.64.0.1"])
def test_ssrf_blocks_private_and_metadata(address, monkeypatch):
    monkeypatch.delenv("TRIAX_ALLOW_PRIVATE_CONNECTOR_HOSTS", raising=False)
    with pytest.raises(ValueError):
        check_address(address)


@pytest.mark.parametrize("host", ["2130706433", "0x7f000001", "metadata.google.internal"])
def test_ssrf_blocks_ambiguous_and_metadata_hosts(host):
    with pytest.raises(ValueError):
        check_url("http://" + host)


@pytest.mark.asyncio
async def test_ssrf_blocks_hostname_resolving_to_private(monkeypatch):
    monkeypatch.delenv("TRIAX_ALLOW_PRIVATE_CONNECTOR_HOSTS", raising=False)
    loop = asyncio.get_running_loop()
    async def resolve(*args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.1", 443))]
    monkeypatch.setattr(loop, "getaddrinfo", resolve)
    with pytest.raises(ValueError):
        await CheckedResolver().resolve("example.test", 443)


@pytest.mark.asyncio
async def test_ssrf_dns_rebinding_is_checked_at_connection(monkeypatch):
    monkeypatch.delenv("TRIAX_ALLOW_PRIVATE_CONNECTOR_HOSTS", raising=False)
    loop = asyncio.get_running_loop()
    addresses = iter(["8.8.8.8", "127.0.0.1"])
    async def resolve(*args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (next(addresses), 443))]
    monkeypatch.setattr(loop, "getaddrinfo", resolve)
    resolver = CheckedResolver()
    assert (await resolver.resolve("example.test", 443))[0]["host"] == "8.8.8.8"
    with pytest.raises(ValueError):
        await resolver.resolve("example.test", 443)


def test_private_hosts_flag_refused_in_production(monkeypatch):
    monkeypatch.setenv("TRIAX_ALLOW_PRIVATE_CONNECTOR_HOSTS", "1")
    monkeypatch.setenv("ENVIRONMENT", "production")
    with pytest.raises(RuntimeError):
        check_address("127.0.0.1")


def test_placeholder_values_cannot_change_request_shape():
    identity = {"email": "x/y?admin=true@example.com"}
    path = render_template("/orders?email={{customer.email}}", identity, url=True)
    assert path == "/orders?email=x%2Fy%3Fadmin%3Dtrue%40example%2Ecom"
    body = render_template({"email": "{{customer.email}}"}, identity)
    assert body == {"email": identity["email"]}
    dangerous = 'buyer@example.com", "admin": true, "x": "'
    rendered = render_template({"email": "{{customer.email}}"}, {"email": dangerous})
    assert json.loads(json.dumps(rendered)) == {"email": dangerous}


@pytest.mark.parametrize("placeholder", ["{{customer.password}}", "{{ticket.email}}", "{{customer.email"])
def test_unknown_placeholder_rejected(placeholder):
    with pytest.raises(ValueError):
        validate_template(placeholder)


@pytest.mark.parametrize("query", [
    "INSERT INTO public.orders VALUES (1)", "UPDATE public.orders SET status = 1",
    "DELETE FROM public.orders", "DROP TABLE public.orders",
    "SELECT * FROM public.orders; DROP TABLE public.orders",
    "SELECT * INTO public.copy FROM public.orders",
    "SELECT * FROM public.orders -- hidden", "SELECT * FROM public.orders /* hidden */",
])
def test_sql_write_statement_rejected(query):
    with pytest.raises(ValueError):
        validate_query(query, {("public", "orders")}, "postgres")


@pytest.mark.asyncio
@pytest.mark.parametrize("query", ["INSERT INTO public.orders VALUES (1)", "UPDATE public.orders SET status = 1", "DELETE FROM public.orders", "DROP TABLE public.orders", "SELECT * FROM public.orders; DROP TABLE public.orders", "SELECT * INTO public.copy FROM public.orders", "SELECT * FROM public.orders -- hidden"])
async def test_sql_write_statement_rejected_at_save_and_run(query):
    config = {"dialect": "postgres", "host": "db.example", "port": 5432, "database": "store",
              "query": "SELECT orders.status FROM public.orders WHERE orders.email = :email",
              "allowed_tables": [{"schema": "public", "table": "orders"}], "field_types": {"status": "string"}}
    with pytest.raises(ValueError):
        SqlConnector({**config, "query": query}, {})
    connector = SqlConnector(config, {})
    connector.query = query
    async def audit(event):
        pass
    state = {"tenant_id": uuid4(), "customer_id": uuid4(), "identity_level": "verified"}
    result = await ConnectorRunner(audit).run(connector, state, uuid4(), {"email": "buyer@example.com"}, {"rows.status"})
    assert result.status == "failed" and not result.data


def test_sql_table_outside_allowlist_rejected():
    with pytest.raises(ValueError):
        validate_query("SELECT * FROM public.payments", {("public", "orders")}, "postgres")


@pytest.mark.parametrize("query", [
    "SELECT * FROM public.orders",
    "SELECT * FROM public.orders WHERE orders.email = :email OR 1 = 1",
    "SELECT * FROM public.orders WHERE :email = :email",
    "SELECT * FROM public.orders JOIN public.customers ON orders.customer_id = customers.id WHERE customers.email = :email",
])
def test_sql_requires_bounded_identity_predicate(query):
    with pytest.raises(ValueError):
        validate_query(query, {("public", "orders"), ("public", "customers")}, "postgres")


def test_only_context_node_calls_read_connectors_ast():
    root = Path(__file__).resolve().parents[1]
    offenders = []
    for source in root.rglob("*.py"):
        relative = source.relative_to(root)
        if "tests" in relative.parts or ".venv" in relative.parts:
            continue
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "run" and isinstance(node.func.value, ast.Name) and node.func.value.id == "runner":
                approved_write = relative.as_posix() == "connectors/action_executor.py" and any(
                    keyword.arg == "_write_approval" and isinstance(keyword.value, ast.Name) and keyword.value.id == "_APPROVED_WRITE"
                    for keyword in node.keywords)
                if relative.as_posix() != "graph/nodes/context_node.py" and not approved_write:
                    offenders.append(str(relative))
    assert offenders == []


@pytest.mark.asyncio
async def test_audit_row_exists_for_every_call():
    events = []
    async def audit(event):
        events.append(event)
    runner = ConnectorRunner(audit)
    state = {"tenant_id": uuid4(), "ticket_id": uuid4(), "customer_id": uuid4(), "identity_level": "verified"}
    connector = FakeConnector()
    await runner.run(connector, state, uuid4(), {}, {"order"})
    await runner.run(connector, {**state, "identity_level": "unverified"}, uuid4(), {}, set())
    assert [event["status"] for event in events] == ["success", "skipped"]
    assert all(event["redacted_inputs"] == {} for event in events)


def test_unknown_rest_placeholder_rejected_at_save():
    config = {"base_url": "https://example.com", "endpoint": {"path": "/{{customer.password}}"}, "mapping": {}}
    with pytest.raises(ValueError):
        RestConnector(config, {})


@pytest.mark.asyncio
async def test_rest_connector_local_server_and_redirect_blocked(monkeypatch):
    monkeypatch.setenv("TRIAX_ALLOW_PRIVATE_CONNECTOR_HOSTS", "1")
    monkeypatch.setenv("ENVIRONMENT", "development")
    seen = []
    async def endpoint(request):
        seen.append(request.query.get("email"))
        return web.json_response({"status": "ready"})
    async def redirect(request):
        raise web.HTTPFound("http://169.254.169.254/latest/meta-data/")
    app = web.Application()
    app.router.add_get("/orders", endpoint)
    app.router.add_get("/redirect", redirect)
    server = web.AppRunner(app)
    await server.setup()
    site = web.TCPSite(server, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        base = f"http://127.0.0.1:{port}"
        mapping = {"status": {"path": "$.status", "type": "string"}}
        connector = RestConnector({"base_url": base, "endpoint": {"path": "/orders?email={{customer.email}}"}, "mapping": mapping}, {})
        events = []
        async def audit(event):
            events.append(event)
        runner = ConnectorRunner(audit)
        state = {"tenant_id": uuid4(), "customer_id": uuid4(), "identity_level": "verified"}
        result = await runner.run(connector, state, uuid4(), {"email": "a/b?x=1@example.com"}, {"status"})
        assert result.data == {"status": "ready"} and events[0]["status"] == "success"
        assert seen == ["a/b?x=1@example.com"]
        redirected = RestConnector({"base_url": base, "endpoint": {"path": "/redirect"}, "mapping": mapping}, {})
        blocked = await runner.run(redirected, state, uuid4(), {}, {"status"})
        assert blocked.status == "failed" and not blocked.data
    finally:
        await server.cleanup()


def test_field_allowlist_filters_each_sql_row():
    data = {"rows": [{"status": "paid", "card": "hidden"}]}
    assert filter_allowed_fields(data, {"rows.status"}) == {"rows": [{"status": "paid"}]}
    assert filter_allowed_fields(data, set()) == {}


def test_only_action_executor_calls_write_connectors_ast():
    root = Path(__file__).resolve().parents[1]
    offenders = []
    for source in root.rglob("*.py"):
        relative = source.relative_to(root)
        if "tests" in relative.parts or ".venv" in relative.parts:
            continue
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == "_APPROVED_WRITE" and relative.as_posix() not in {"connectors/runner.py", "connectors/action_executor.py"}:
                offenders.append(str(relative))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "execute" and isinstance(node.func.value, ast.Name) and node.func.value.id == "connector":
                if relative.as_posix() != "connectors/runner.py":
                    offenders.append(str(relative))
    assert offenders == []


@pytest.mark.asyncio
async def test_demo_postgres_get_orders_by_email_typed_data():
    assert_current_test_database()
    url = os.environ["POSTGRES_URI"]
    parsed = urlsplit(url)
    schema = "connector_test_" + uuid4().hex
    identifier = sql.Identifier(schema)
    async with await psycopg.AsyncConnection.connect(url, autocommit=True) as conn:
        await conn.execute(sql.SQL("CREATE SCHEMA {}").format(identifier))
        try:
            seed = (Path(__file__).resolve().parents[2] / "tools" / "demo_postgres" / "seed.sql").read_text(encoding="utf-8")
            await conn.execute(seed.replace("triax_demo", schema), prepare=False)
            connector = SqlConnector({"dialect": "postgres", "host": parsed.hostname,
                "port": parsed.port or 5432, "database": unquote(parsed.path.lstrip("/")),
                "allowed_tables": [{"schema": schema, "table": "orders_by_customer"}],
                "query": f"SELECT orders_by_customer.id, orders_by_customer.status FROM {schema}.orders_by_customer WHERE orders_by_customer.email = :email",
                "field_types": {"id": "integer", "status": "string"}},
                {"username": unquote(parsed.username or ""), "password": unquote(parsed.password or "")})
            async def audit(event):
                pass
            runner = ConnectorRunner(audit)
            state = {"tenant_id": uuid4(), "customer_id": uuid4(), "identity_level": "verified"}
            result = await runner.run(connector, state, uuid4(), {"email": "buyer@example.com"}, {"rows.id", "rows.status"})
            assert result.data == {"rows": [{"id": 1001, "status": "shipped"}]}
            await conn.execute(sql.SQL("INSERT INTO {}.orders (id, customer_id, status, total) VALUES (%s, %s, %s, %s)").format(identifier),
                               (1003, 1, "x" * 100000, 1))
            oversized = await runner.run(connector, state, uuid4(), {"email": "buyer@example.com"}, {"rows.id", "rows.status"})
            assert oversized.hold_reason == "connector_response_too_large" and not oversized.data
        finally:
            await conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(identifier))


@pytest.mark.asyncio
async def test_sql_row_limit_and_timeout(monkeypatch):
    monkeypatch.setattr("connectors.sql.validate_query", lambda *args: None)
    monkeypatch.setattr("connectors.sql.CheckedResolver.resolve", AsyncMock(return_value=[{"host": "8.8.8.8"}]))
    queries = []

    class Cursor:
        def __init__(self):
            self.fetched = 0
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            return False
        async def execute(self, query, params):
            queries.append(query)
        async def fetchone(self):
            self.fetched += 1
            return ('{"status": "ready"}',)

    class Connection:
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            return False
        def transaction(self):
            return self
        async def execute(self, *args):
            pass
        def cursor(self, **kwargs):
            return Cursor()

    monkeypatch.setattr("connectors.sql.psycopg.AsyncConnection.connect", AsyncMock(return_value=Connection()))
    config = {"dialect": "postgres", "host": "database.example", "port": 5432, "database": "db",
              "query": "SELECT orders.status FROM public.orders WHERE orders.email = :email",
              "allowed_tables": [{"schema": "public", "table": "orders"}],
              "field_types": {"status": "string"}, "row_limit": 2, "timeout_seconds": 0.1}
    connector = SqlConnector(config, {"username": "readonly", "password": "secret"})
    assert len((await connector.execute({"email": "a@example.com"}))["rows"]) == 2
    assert "LIMIT 2" in queries[-1] and "OCTET_LENGTH" in queries[-1]

    class SlowCursor(Cursor):
        async def execute(self, query, params):
            await asyncio.sleep(1)

    class SlowConnection(Connection):
        def cursor(self, **kwargs):
            return SlowCursor()

    monkeypatch.setattr("connectors.sql.psycopg.AsyncConnection.connect", AsyncMock(return_value=SlowConnection()))
    connector.max_attempts = 1
    async def audit(event):
        pass
    runner = ConnectorRunner(audit)
    state = {"tenant_id": uuid4(), "customer_id": uuid4(), "identity_level": "verified"}
    result = await runner.run(connector, state, uuid4(), {"email": "a@example.com"}, {"rows.status"})
    assert result.hold_reason == "connector_unavailable"


@pytest.mark.asyncio
async def test_mysql_connector_uses_read_only_transaction_and_bound_parameters(monkeypatch):
    monkeypatch.setattr("connectors.sql.CheckedResolver.resolve", AsyncMock(return_value=[{"host": "8.8.8.8"}]))
    statements = []

    class Cursor:
        def __init__(self):
            self.fetched = False
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            return False
        async def execute(self, query, params=None):
            statements.append((query, params))
        async def fetchone(self):
            if self.fetched:
                return None
            self.fetched = True
            return ('{"status": "paid"}',)

    class Connection:
        def cursor(self, *args):
            return Cursor()
        async def ensure_closed(self):
            pass

    fake_mysql = SimpleNamespace(connect=AsyncMock(return_value=Connection()), SSCursor=object)
    monkeypatch.setitem(sys.modules, "aiomysql", fake_mysql)
    config = {"dialect": "mysql", "host": "db.example", "port": 3306, "database": "store",
              "query": "SELECT orders.status FROM shop.orders WHERE orders.email = :email",
              "allowed_tables": [{"schema": "shop", "table": "orders"}],
              "field_types": {"status": "string"}}
    connector = SqlConnector(config, {"username": "readonly", "password": "secret"})
    async def audit(event):
        pass
    state = {"tenant_id": uuid4(), "customer_id": uuid4(), "identity_level": "verified"}
    result = await ConnectorRunner(audit).run(connector, state, uuid4(), {"email": "buyer@example.com"}, {"rows.status"})
    assert result.data == {"rows": [{"status": "paid"}]}
    assert statements[0][0] == "SET TRANSACTION READ ONLY"
    assert statements[1][0] == "START TRANSACTION READ ONLY"
    assert statements[2][1] == {"email": "buyer@example.com"}
    options = fake_mysql.connect.await_args.kwargs
    assert options["host"] == "8.8.8.8" and options["ssl"].expected_hostname == "db.example"
    assert options["ssl"].check_hostname and options["ssl"].verify_mode == ssl.CERT_REQUIRED


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["rest", "sql"])
async def test_rest_and_sql_connectors_pass_contract_suite(kind, monkeypatch, caplog):
    if kind == "rest":
        connector = RestConnector({"base_url": "https://example.com", "endpoint": {"path": "/orders"},
                                   "mapping": {"status": {"path": "$.status", "type": "string"}}}, {})
        output, allowed = {"status": "ready"}, {"status"}
    else:
        connector = SqlConnector({"dialect": "postgres", "host": "db.example", "port": 5432,
            "database": "store", "allowed_tables": [{"schema": "public", "table": "orders"}],
            "query": "SELECT orders.status FROM public.orders WHERE orders.email = :email",
            "field_types": {"status": "string"}}, {})
        output, allowed = {"rows": [{"status": "ready"}]}, {"rows.status"}
    connector.max_attempts = 1
    events = []
    async def audit(event):
        events.append(event)
    async def success(identity):
        return output
    monkeypatch.setattr(connector, "execute", success)
    runner = ConnectorRunner(audit, failure_threshold=1)
    state = {"tenant_id": uuid4(), "customer_id": uuid4(), "identity_level": "verified"}
    identity = {"email": "buyer@example.com"}
    assert (await runner.run(connector, state, uuid4(), identity, allowed)).data == output
    assert (await runner.run(connector, state, uuid4(), identity, set())).data == {}
    assert (await runner.run(connector, state, uuid4(), identity, allowed, max_bytes=1)).status == "oversize"
    async def failure(identity):
        raise ConnectionError("private credential")
    monkeypatch.setattr(connector, "execute", failure)
    connector_id = uuid4()
    assert (await runner.run(connector, state, connector_id, identity, allowed)).status == "failed"
    assert (await runner.run(connector, state, connector_id, identity, allowed)).status == "breaker_blocked"
    assert len(events) == 5 and all(event["redacted_inputs"] == {} for event in events)
    assert "private credential" not in caplog.text
