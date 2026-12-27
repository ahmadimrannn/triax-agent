"""Check identity, field filtering, auditing, and connector failures."""

from uuid import uuid4
import asyncio
import base64

import pytest
from pydantic import BaseModel

from connectors.base import Connector
from connectors.runner import ConnectorRunner


class FakeOutput(BaseModel):
    order: str
    private_note: str


class FakeConnector(Connector):
    name = "fake"
    auth_type = "none"
    scope = "read"
    output_schema = FakeOutput
    max_attempts = 1

    def __init__(self):
        self.calls = 0
        self.failure = False

    async def execute(self, identity):
        self.calls += 1
        if self.failure:
            raise ConnectionError("secret from provider")
        return {"order": "ready", "private_note": "private"}


@pytest.mark.asyncio
async def test_unverified_identity_skips_connector_and_holds():
    events = []

    async def audit(event):
        events.append(event)

    runner, connector = ConnectorRunner(audit), FakeConnector()
    state = {"tenant_id": uuid4(), "customer_id": uuid4(), "identity_level": "unverified"}
    result = await runner.run(connector, state, uuid4(), {}, {"order"})
    assert result.hold_reason == "connector_skipped_unverified_identity"
    assert connector.calls == 0 and events[0]["status"] == "skipped"


@pytest.mark.asyncio
async def test_field_allowlist_default_deny():
    events = []

    async def audit(event):
        events.append(event)

    runner, connector = ConnectorRunner(audit), FakeConnector()
    state = {"tenant_id": uuid4(), "customer_id": uuid4(), "identity_level": "verified"}
    result = await runner.run(connector, state, uuid4(), {}, set())
    assert result.data == {} and result.status == "success"
    assert len(events) == 1 and events[0]["redacted_inputs"] == {}


@pytest.mark.asyncio
async def test_circuit_breaker_opens_when_system_down_ticket_held_no_500(caplog):
    events = []

    async def audit(event):
        events.append(event)

    runner, connector = ConnectorRunner(audit, failure_threshold=1), FakeConnector()
    connector.failure = True
    state = {"tenant_id": uuid4(), "customer_id": uuid4(), "identity_level": "verified"}
    connector_id = uuid4()
    assert (await runner.run(connector, state, connector_id, {}, set())).hold_reason == "connector_unavailable"
    assert (await runner.run(connector, state, connector_id, {}, set())).status == "breaker_blocked"
    assert connector.calls == 1 and len(events) == 2
    assert "secret from provider" not in caplog.text


@pytest.mark.asyncio
async def test_fake_connector_passes_contract_suite(caplog):
    events = []

    async def audit(event):
        events.append(event)

    state = {"tenant_id": uuid4(), "customer_id": uuid4(), "identity_level": "verified"}
    runner = ConnectorRunner(audit, failure_threshold=10)
    connector = FakeConnector()
    result = await runner.run(connector, state, uuid4(), {}, {"order"})
    assert result.data == {"order": "ready"} and result.status == "success"
    assert events[-1]["response_bytes"] > 0 and events[-1]["redacted_inputs"] == {}

    class BadSchema(FakeConnector):
        async def execute(self, identity):
            return {"unknown": "secret"}

    result = await runner.run(BadSchema(), state, uuid4(), {}, {"unknown"})
    assert result.status == "failed" and not result.data

    result = await runner.run(connector, state, uuid4(), {}, {"order"}, max_bytes=2)
    assert result.status == "oversize" and result.hold_reason == "connector_response_too_large"

    class Slow(FakeConnector):
        timeout_seconds = 0.001
        async def execute(self, identity):
            await asyncio.sleep(1)
            return {}

    result = await runner.run(Slow(), state, uuid4(), {}, set())
    assert result.hold_reason == "connector_unavailable"
    assert len(events) == 4
    assert "private" not in caplog.text and "secret" not in caplog.text


@pytest.mark.asyncio
async def test_connector_retries_only_transient_errors(monkeypatch):
    async def audit(event):
        pass

    async def no_wait(delay):
        pass

    monkeypatch.setattr("utils.resilience.asyncio.sleep", no_wait)
    state = {"tenant_id": uuid4(), "customer_id": uuid4(), "identity_level": "verified"}
    runner = ConnectorRunner(audit)

    class Sometimes(FakeConnector):
        max_attempts = 2
        async def execute(self, identity):
            self.calls += 1
            if self.calls == 1:
                raise ConnectionError("sensitive")
            return {"order": "ready", "private_note": "private"}

    transient = Sometimes()
    assert (await runner.run(transient, state, uuid4(), {}, {"order"})).status == "success"
    assert transient.calls == 2

    class Permanent(FakeConnector):
        max_attempts = 2
        async def execute(self, identity):
            self.calls += 1
            raise ValueError("sensitive")

    permanent = Permanent()
    assert (await runner.run(permanent, state, uuid4(), {}, set())).status == "failed"
    assert permanent.calls == 1


@pytest.mark.asyncio
async def test_no_secret_in_connector_outputs_or_logs(caplog):
    events = []
    async def audit(event):
        events.append(event)
    runner = ConnectorRunner(audit)
    state = {"tenant_id": uuid4(), "customer_id": uuid4(), "identity_level": "verified"}
    secret = b"connector-secret-example"

    class Echo(FakeConnector):
        def __init__(self, value):
            super().__init__()
            self.value = value
        async def execute(self, identity):
            return {"order": self.value, "private_note": ""}

    for value in (secret.decode(), base64.b64encode(secret).decode(), secret.hex()):
        result = await runner.run(Echo(value), state, uuid4(), {}, {"order"}, sensitive_values=(secret,))
        assert not result.data and result.status == "failed"
        assert value not in repr(result) and value not in repr(events)
        assert value not in caplog.text


@pytest.mark.asyncio
async def test_read_cache_isolated_by_customer_configuration_and_fields():
    events = []
    async def audit(event):
        events.append(event)
    runner = ConnectorRunner(audit)
    connector = FakeConnector()
    connector.cache_seconds = 60
    connector.config = {"version": 1}
    connector.credentials = {"token": "example-token"}
    connector_id = uuid4()
    state = {"tenant_id": uuid4(), "customer_id": uuid4(), "identity_level": "verified"}
    first = await runner.run(connector, state, connector_id, {}, {"order"})
    first.data["order"] = "changed by caller"
    second = await runner.run(connector, state, connector_id, {}, {"order"})
    assert second.data == {"order": "ready"} and connector.calls == 1
    await runner.run(connector, {**state, "customer_id": uuid4()}, connector_id, {}, {"order"})
    await runner.run(connector, state, connector_id, {}, {"private_note"})
    connector.config = {"version": 2}
    await runner.run(connector, state, connector_id, {}, {"order"})
    assert connector.calls == 4 and len(events) == 5
