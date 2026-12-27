"""Check approval expiry and credential redaction at the POST boundary."""

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

import connectors.action_executor as executor
from connectors.runner import contains_sensitive_data


class Cursor:
    def __init__(self, rows):
        self.rows = iter(rows)
        self.queries = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def execute(self, query, params=()):
        self.queries.append(query)

    async def fetchone(self):
        return next(self.rows)


class Connection:
    def __init__(self, cursor):
        self.test_cursor = cursor

    def transaction(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def cursor(self):
        return self.test_cursor


def use_cursor(monkeypatch, cursor):
    @asynccontextmanager
    async def connection():
        yield Connection(cursor)
    monkeypatch.setattr(executor.db_pool, "get_db_connection", connection)


def test_known_credentials_are_detected_in_url_encoded_output():
    assert contains_sensitive_data(b"https://example.test/?key=a%40b", (b"a@b",))
    assert contains_sensitive_data(b"https://example.test/?key=a%4ab", (b"aJb",))


@pytest.mark.asyncio
async def test_post_preview_refuses_known_credential_in_body(monkeypatch):
    cursor = Cursor([{"total": 0}])
    use_cursor(monkeypatch, cursor)
    config = {"base_url": "https://example.test", "endpoint": {"method": "POST", "path": "/lookup", "body": {"value": "example-secret"}}}
    monkeypatch.setattr(executor, "_snapshot", AsyncMock(return_value=({"encrypted_key": b"key"}, config, {}, [], b"ciphertext", b"digest")))
    monkeypatch.setattr(executor, "unwrap_tenant_key", lambda *args: b"key")
    monkeypatch.setattr(executor, "decrypt_secret", lambda *args: b'{"token":"example-secret"}')
    with pytest.raises(executor.ApprovalError, match="preview contains a credential"):
        await executor.prepare_post(uuid4(), uuid4(), uuid4(), "")
    assert not any("INSERT INTO connector_post_approvals" in query for query in cursor.queries)


@pytest.mark.asyncio
async def test_post_approval_checks_expiry_when_claiming(monkeypatch):
    connector_id, ticket_id, customer_id = uuid4(), uuid4(), uuid4()
    approval = {"status": "pending", "valid": True, "connector_id": connector_id, "ticket_id": ticket_id,
                "customer_id": customer_id, "operation": "", "fingerprint": b"digest"}
    cursor = Cursor([approval, None])
    use_cursor(monkeypatch, cursor)
    config = {"base_url": "https://example.test", "endpoint": {"method": "POST", "path": "/lookup"}, "mapping": {}}
    monkeypatch.setattr(executor, "_snapshot", AsyncMock(return_value=({"encrypted_key": None}, config, {}, [], b"", b"digest")))
    with pytest.raises(executor.ApprovalError):
        await executor.execute_approved_post(uuid4(), uuid4(), uuid4())
    assert any("expires_at > clock_timestamp()" in query for query in cursor.queries if "UPDATE connector_post_approvals" in query)
