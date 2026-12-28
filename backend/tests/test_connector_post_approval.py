"""Check that POST calls require a fresh single-use tenant approval."""

import asyncio
import base64
from contextlib import asynccontextmanager
import os
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import psycopg
import pytest
from aiohttp import web
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from connectors.action_executor import ApprovalError, execute_approved_post, prepare_post
from connectors.rest import RestConnector
from connectors.runner import ConnectorRunner, _APPROVED_WRITE
from connectors.vault_store import set_secret
from scripts.safe_test_database import assert_current_test_database
from tools import db_pool


@pytest.mark.asyncio
async def test_post_runner_blocks_without_approval(monkeypatch):
    connector = RestConnector({"base_url": "https://example.test", "endpoint": {"method": "POST", "path": "/lookup"},
                               "mapping": {"status": {"path": "$.status", "type": "string"}}}, {})
    request = AsyncMock()
    monkeypatch.setattr(connector, "_request", request)
    events = []
    async def audit(event):
        events.append(event)
    result = await ConnectorRunner(audit).run(connector, {"tenant_id": uuid4(), "customer_id": uuid4(), "identity_level": "verified"},
                                               uuid4(), {}, {"status"})
    assert result.status == "skipped" and result.hold_reason == "connector_scope_not_allowed"
    request.assert_not_awaited()
    assert len(events) == 1


@pytest.mark.asyncio
async def test_approved_post_local_server_escapes_body_and_does_not_retry(monkeypatch):
    monkeypatch.setenv("TRIAX_ALLOW_PRIVATE_CONNECTOR_HOSTS", "1")
    monkeypatch.setenv("ENVIRONMENT", "development")
    bodies = []
    async def endpoint(request):
        bodies.append(await request.json())
        return web.Response(status=503)
    app = web.Application()
    app.router.add_post("/lookup", endpoint)
    server = web.AppRunner(app)
    await server.setup()
    site = web.TCPSite(server, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        connector = RestConnector({"base_url": f"http://127.0.0.1:{port}", "endpoint": {"method": "POST", "path": "/lookup", "body": {"email": "{{customer.email}}"}},
                                   "mapping": {"status": {"path": "$.status", "type": "string"}}}, {})
        async def audit(event):
            pass
        email = 'buyer@example.com", "admin": true, "extra": "'
        state = {"tenant_id": uuid4(), "customer_id": uuid4(), "identity_level": "verified"}
        result = await ConnectorRunner(audit).run(connector, state, uuid4(), {"email": email}, {"status"}, _write_approval=_APPROVED_WRITE)
        assert result.status == "failed" and bodies == [{"email": email}]
    finally:
        await server.cleanup()


@pytest.mark.asyncio
async def test_post_requires_verified_single_use_approval_and_never_retries(monkeypatch):
    assert_current_test_database()
    monkeypatch.setenv("TRIAX_VAULT_MASTER_KEY", base64.b64encode(os.urandom(32)).decode())
    schema_name = "connector_post_" + uuid4().hex
    schema = sql.Identifier(schema_name)
    async with await psycopg.AsyncConnection.connect(os.environ["POSTGRES_URI"], autocommit=True, row_factory=dict_row) as setup:
        await setup.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        try:
            await setup.execute(sql.SQL("SET search_path TO {}").format(schema))
            await setup.execute("CREATE TABLE tenants (id UUID PRIMARY KEY)")
            await setup.execute("CREATE TABLE customers (id UUID PRIMARY KEY, tenant_id UUID NOT NULL, merged_into_id UUID)")
            await setup.execute("CREATE TABLE customer_identifiers (tenant_id UUID, customer_id UUID, type TEXT, system TEXT, value TEXT)")
            await setup.execute("CREATE TABLE tickets (id UUID PRIMARY KEY, tenant_id UUID, customer_id UUID, identity_level TEXT, identity_source TEXT, active_turn_id UUID)")
            await setup.execute("CREATE TABLE conversation_turns (id UUID PRIMARY KEY, ticket_id UUID, revision INTEGER)")
            for filename in ("024_phase36_connectors.sql", "025_phase37_post_approvals.sql"):
                migration = (Path(__file__).resolve().parents[1] / "migrations" / filename).read_text(encoding="utf-8")
                await setup.execute(migration, prepare=False)
                await setup.execute(migration, prepare=False)
            tenant, ticket, customer, connector, admin = (uuid4() for _ in range(5))
            await setup.execute("INSERT INTO tenants (id) VALUES (%s)", (tenant,))
            await setup.execute("INSERT INTO customers VALUES (%s, %s, NULL)", (customer, tenant))
            await setup.execute("INSERT INTO customer_identifiers VALUES (%s, %s, 'email', '', %s)", (tenant, customer, "buyer@example.com"))
            await setup.execute("INSERT INTO tickets VALUES (%s, %s, %s, 'verified', 'slack_signed', NULL)", (ticket, tenant, customer))
            config = {"base_url": "https://example.test", "endpoint": {"method": "POST", "path": "/lookup",
                      "body": {"email": "{{customer.email}}"}}, "mapping": {"status": {"path": "$.status", "type": "string"}}}
            await setup.execute("INSERT INTO connector_configs (id, tenant_id, name, kind, config, allowed_fields, enabled) VALUES (%s,%s,%s,'rest',%s,%s,true)",
                                (connector, tenant, "test", Jsonb(config), ["status"]))

            @asynccontextmanager
            async def connection():
                async with await psycopg.AsyncConnection.connect(os.environ["POSTGRES_URI"], autocommit=True, row_factory=dict_row) as conn:
                    await conn.execute(sql.SQL("SET search_path TO {}").format(schema))
                    yield conn

            async def fetch_one(query, params=()):
                async with connection() as conn:
                    return await (await conn.execute(query, params)).fetchone()

            async def execute(query, params=()):
                async with connection() as conn:
                    await conn.execute(query, params)

            monkeypatch.setattr(db_pool, "get_db_connection", connection)
            monkeypatch.setattr(db_pool, "fetch_one", fetch_one)
            monkeypatch.setattr(db_pool, "execute", execute)
            request = AsyncMock(return_value={"status": "ok"})
            monkeypatch.setattr("connectors.rest.RestConnector._request", request)

            preview = await prepare_post(tenant, connector, ticket, "")
            assert preview["body"] == {"email": "buyer@example.com"}
            assert request.await_count == 0
            with pytest.raises(ApprovalError):
                await execute_approved_post(uuid4(), preview["approval_id"], admin)
            assert request.await_count == 0
            outcomes = await asyncio.gather(execute_approved_post(tenant, preview["approval_id"], admin),
                                            execute_approved_post(tenant, preview["approval_id"], admin), return_exceptions=True)
            assert sum(isinstance(item, ApprovalError) for item in outcomes) == 1
            assert sum(isinstance(item, dict) and item["status"] == "succeeded" for item in outcomes) == 1
            assert request.await_count == 1

            stale = await prepare_post(tenant, connector, ticket, "")
            await setup.execute("UPDATE connector_configs SET config = %s WHERE id = %s", (Jsonb({**config, "base_url": "https://changed.test"}), connector))
            with pytest.raises(ApprovalError):
                await execute_approved_post(tenant, stale["approval_id"], admin)
            assert request.await_count == 1

            identity_change = await prepare_post(tenant, connector, ticket, "")
            await setup.execute("UPDATE customer_identifiers SET value = %s WHERE customer_id = %s", ("changed@example.com", customer))
            with pytest.raises(ApprovalError):
                await execute_approved_post(tenant, identity_change["approval_id"], admin)
            await setup.execute("UPDATE customer_identifiers SET value = %s WHERE customer_id = %s", ("buyer@example.com", customer))

            turn = uuid4()
            await setup.execute("INSERT INTO conversation_turns VALUES (%s, %s, 1)", (turn, ticket))
            await setup.execute("UPDATE tickets SET active_turn_id = %s WHERE id = %s", (turn, ticket))
            old_turn = await prepare_post(tenant, connector, ticket, "")
            await setup.execute("UPDATE conversation_turns SET revision = 2 WHERE id = %s", (turn,))
            with pytest.raises(ApprovalError):
                await execute_approved_post(tenant, old_turn["approval_id"], admin)
            await setup.execute("UPDATE tickets SET active_turn_id = NULL WHERE id = %s", (ticket,))

            await set_secret(tenant, connector, b'{"token":"local-example-secret"}')
            secret_preview = await prepare_post(tenant, connector, ticket, "")
            encrypted = await (await setup.execute("SELECT encrypted_secret FROM connector_configs WHERE id = %s", (connector,))).fetchone()
            assert "local-example-secret" not in repr(secret_preview)
            assert base64.b64encode(bytes(encrypted["encrypted_secret"])).decode() not in repr(secret_preview)
            await set_secret(tenant, connector, b'{"token":"replacement-example-secret"}')
            with pytest.raises(ApprovalError):
                await execute_approved_post(tenant, secret_preview["approval_id"], admin)

            expired = await prepare_post(tenant, connector, ticket, "")
            await setup.execute("UPDATE connector_post_approvals SET expires_at = now() - interval '1 second' WHERE id = %s", (expired["approval_id"],))
            with pytest.raises(ApprovalError):
                await execute_approved_post(tenant, expired["approval_id"], admin)


            uncertain = await prepare_post(tenant, connector, ticket, "")
            request.side_effect = TimeoutError("remote timeout")
            result = await execute_approved_post(tenant, uncertain["approval_id"], admin)
            assert result["status"] == "uncertain" and request.await_count == 2
            with pytest.raises(ApprovalError):
                await execute_approved_post(tenant, uncertain["approval_id"], admin)
            assert request.await_count == 2

            await setup.execute("UPDATE tickets SET identity_level = 'unverified' WHERE id = %s", (ticket,))
            with pytest.raises(ApprovalError):
                await prepare_post(tenant, connector, ticket, "")
        finally:
            await setup.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
