"""Check connector auditing and breaker state in an isolated database."""

import os
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row
from pydantic import BaseModel

from connectors.audit import begin_connector_audit, write_connector_audit
from connectors.base import Connector
from connectors.runner import ConnectorRunner
from connectors.runtime_state import DatabaseRuntimeState
from scripts.safe_test_database import assert_current_test_database
from tools import db_pool


class Output(BaseModel):
    status: str


class BrokenConnector(Connector):
    name = "broken"
    auth_type = "none"
    scope = "read"
    output_schema = Output
    max_attempts = 1

    async def execute(self, identity):
        raise ConnectionError("private provider error")


@pytest.mark.asyncio
async def test_audit_row_exists_for_every_call_and_breaker_is_shared(monkeypatch):
    assert_current_test_database()
    schema = sql.Identifier("connector_" + uuid4().hex)
    migration = (Path(__file__).resolve().parents[1] / "migrations" / "024_phase36_connectors.sql").read_text(encoding="utf-8")
    async with await psycopg.AsyncConnection.connect(os.environ["POSTGRES_URI"], row_factory=dict_row) as conn:
        async with conn.transaction(force_rollback=True):
            await conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
            await conn.execute(sql.SQL("SET LOCAL search_path TO {}").format(schema))
            await conn.execute("CREATE TABLE tenants (id UUID PRIMARY KEY)")
            await conn.execute(migration, prepare=False)
            await conn.execute(migration, prepare=False)
            tenant, connector_id = uuid4(), uuid4()
            await conn.execute("INSERT INTO tenants (id) VALUES (%s)", (tenant,))
            await conn.execute("INSERT INTO connector_configs (id, tenant_id, name, kind) VALUES (%s, %s, %s, %s)", (connector_id, tenant, "fake", "fake"))

            @asynccontextmanager
            async def connection():
                yield conn

            async def execute(query, params=()):
                await conn.execute(query, params)

            async def fetch_one(query, params=()):
                return await (await conn.execute(query, params)).fetchone()

            monkeypatch.setattr(db_pool, "get_db_connection", connection)
            monkeypatch.setattr(db_pool, "execute", execute)
            monkeypatch.setattr(db_pool, "fetch_one", fetch_one)
            first = ConnectorRunner(write_connector_audit, runtime_state=DatabaseRuntimeState(), failure_threshold=1, begin_audit=begin_connector_audit)
            second = ConnectorRunner(write_connector_audit, runtime_state=DatabaseRuntimeState(), failure_threshold=1, begin_audit=begin_connector_audit)
            state = {"tenant_id": tenant, "customer_id": uuid4(), "identity_level": "verified"}
            assert (await first.run(BrokenConnector(), state, connector_id, {}, set())).status == "failed"
            assert (await second.run(BrokenConnector(), state, connector_id, {}, set())).status == "breaker_blocked"
            assert (await first.run(BrokenConnector(), {**state, "identity_level": "unverified"}, connector_id, {}, set())).status == "skipped"
            rows = await (await conn.execute("SELECT status, redacted_inputs FROM connector_call_audit ORDER BY id")).fetchall()
            assert [row["status"] for row in rows] == ["failed", "breaker_blocked", "skipped"]
            assert all(row["redacted_inputs"] == {} for row in rows)
