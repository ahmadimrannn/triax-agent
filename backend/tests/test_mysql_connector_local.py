"""Check the SQL connector against a disposable TLS MySQL server."""

import os
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from connectors.runner import ConnectorRunner
from connectors.sql import MysqlTLSContext, SqlConnector, validate_query


@pytest.mark.asyncio
async def test_local_mysql_tls_read_only_and_bounded_results(monkeypatch):
    aiomysql = pytest.importorskip("aiomysql")
    host = os.getenv("TRIAX_TEST_MYSQL_HOST")
    if not host:
        pytest.skip("Use the disposable local MySQL test helper")
    port = int(os.environ["TRIAX_TEST_MYSQL_PORT"])
    password = os.environ["TRIAX_TEST_MYSQL_PASSWORD"]
    monkeypatch.setattr("connectors.sql.CheckedResolver.resolve", AsyncMock(return_value=[{"host": "127.0.0.1"}]))
    config = {"dialect": "mysql", "host": host, "port": port, "database": "triax_demo",
              "allowed_tables": [{"schema": "triax_demo", "table": "orders"}],
              "query": "SELECT orders.status FROM triax_demo.orders WHERE orders.email = :email",
              "field_types": {"status": "string"}, "row_limit": 1}
    connector = SqlConnector(config, {"username": "reader", "password": password})
    connector.max_attempts = 1
    events = []
    async def audit(event):
        events.append(event)
    runner = ConnectorRunner(audit)
    state = {"tenant_id": uuid4(), "customer_id": uuid4(), "identity_level": "verified"}
    result = await runner.run(connector, state, uuid4(), {"email": "buyer@example.com"}, {"rows.status"})
    assert result.data == {"rows": [{"status": "shipped"}]}
    large = await runner.run(connector, state, uuid4(), {"email": "large@example.com"}, {"rows.status"})
    assert large.hold_reason == "connector_response_too_large" and not large.data
    wrong_host = SqlConnector({**config, "host": "wrong.example.test"}, {"username": "reader", "password": password})
    wrong_host.max_attempts = 1
    assert (await runner.run(wrong_host, state, uuid4(), {"email": "buyer@example.com"}, {"rows.status"})).status == "failed"
    with pytest.raises(ValueError):
        validate_query("DELETE FROM triax_demo.orders", {("triax_demo", "orders")}, "mysql")
    tls = MysqlTLSContext(host, os.environ["TRIAX_CONNECTOR_CA_BUNDLE"])
    connection = await aiomysql.connect(host="127.0.0.1", port=port, user="reader", password=password,
                                        db="triax_demo", ssl=tls)
    try:
        async with connection.cursor() as cursor:
            with pytest.raises(aiomysql.MySQLError):
                await cursor.execute("DELETE FROM triax_demo.orders")
    finally:
        await connection.ensure_closed()
    assert len(events) == 3
