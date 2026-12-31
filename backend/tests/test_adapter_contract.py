import ast
import base64
import hashlib
import hmac
import json
import os
import sys
import time
import uuid
from pathlib import Path

import psycopg
import pytest
from dotenv import load_dotenv

from graph.gate import GateBypassError
from graph.nodes.auto_send import auto_send_node
from integrations.base import NormalizedTicket
from integrations.registry import ADAPTER_REGISTRY, get_adapter
from tools import db_pool
from tools.database.ticket_actions import write_ticket

load_dotenv()

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def _sample_payload(source: str, external_id: str) -> tuple[dict, dict[str, str], bytes]:
    if source == "gmail":
        raw = {
            "id": external_id,
            "threadId": "thr-gmail-1",
            "payload": {
                "mimeType": "text/plain",
                "headers": [
                    {"name": "From", "value": "user@example.com"},
                    {"name": "Subject", "value": "Help"},
                ],
                "body": {"data": _b64("Hello from Gmail")},
            },
        }
        return raw, {}, b"{}"

    if source == "slack":
        raw = {
            "event_id": external_id,
            "event": {
                "type": "message",
                "user": "U12345",
                "text": "Hello from Slack",
                "ts": "1700000000.000100",
                "channel": "C12345",
            },
        }
        body = json.dumps(raw).encode("utf-8")
        ts = str(int(time.time()))
        headers = {"x-slack-request-timestamp": ts, "x-slack-signature": "v0=bad"}
        return raw, headers, body

    if source == "webhook":
        raw = {
            "id": external_id,
            "thread_id": "thr-wh-1",
            "sender": "wh@example.com",
            "subject": "Webhook ticket",
            "body": "Hello from Webhook",
        }
        body = json.dumps(raw).encode("utf-8")
        headers = {"x-webhook-signature": "sha256=bad"}
        return raw, headers, body

    if source == "email_forward":
        raw = {
            "MessageID": external_id,
            "InReplyTo": "thr-ef-1",
            "From": "cust@example.com",
            "Subject": "Forwarded ticket",
            "TextBody": "Hello via forwarding",
        }
        body = json.dumps(raw).encode("utf-8")
        headers = {"x-email-signature": "sha256=bad"}
        return raw, headers, body

    raise AssertionError(f"Add sample payload for {source}")


@pytest.mark.parametrize("source", sorted(ADAPTER_REGISTRY.keys()))
def test_contract_parse_inbound_returns_normalized_ticket(source):
    tenant_id = uuid.uuid4()
    adapter = get_adapter(source, tenant_id)
    raw, _, _ = _sample_payload(source, f"ext-{source}-1")
    ticket = adapter.parse_inbound(raw)

    assert isinstance(ticket, NormalizedTicket)
    assert ticket.tenant_id == tenant_id
    assert ticket.source == source
    assert ticket.external_id == f"ext-{source}-1"
    assert ticket.body


@pytest.mark.parametrize("source", sorted(ADAPTER_REGISTRY.keys()))
def test_contract_bad_signature_rejected(source, monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", "test-slack-secret")
    monkeypatch.setenv("WEBHOOK_HMAC_SECRET", "test-webhook-secret")
    adapter = get_adapter(source, uuid.uuid4())
    _, bad_headers, body = _sample_payload(source, f"ext-{source}-sig")
    assert adapter.verify_request(bad_headers, body) is False


@pytest.mark.parametrize("source", sorted(ADAPTER_REGISTRY.keys()))
@pytest.mark.asyncio
async def test_contract_duplicate_external_id_rejected(source):
    if sys.platform == "win32":
        import asyncio
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    tenant_id = uuid.UUID(os.getenv("TENANT_ID", "ea452427-2c68-45a1-92f1-d7515e5d207f"))
    external_id = f"contract-{source}-{uuid.uuid4()}"
    adapter = get_adapter(source, tenant_id)
    raw, _, _ = _sample_payload(source, external_id)
    ticket = adapter.parse_inbound(raw)

    await db_pool.init_db_pool()
    ticket_id = None
    try:
        ticket_id = await write_ticket(
            ticket_text=ticket.body,
            tenant_id=tenant_id,
            category="usage",
            urgency="low",
            source=ticket.source,
            external_id=ticket.external_id,
            thread_ref=ticket.thread_ref,
        )
        with pytest.raises(psycopg.errors.UniqueViolation):
            await write_ticket(
                ticket_text=ticket.body,
                tenant_id=tenant_id,
                category="usage",
                urgency="low",
                source=ticket.source,
                external_id=ticket.external_id,
                thread_ref=ticket.thread_ref,
            )
    finally:
        if ticket_id is not None:
            await db_pool.execute("DELETE FROM tickets WHERE id = %s", (ticket_id,))
        await db_pool.close_db_pool()


def test_contract_send_reply_only_called_from_guarded_paths():
    """Provider reply calls must be confined to the guarded send node."""
    allowed = {("graph/nodes/auto_send.py", "auto_send_node")}
    offenders: list[str] = []
    for py_file in BACKEND_DIR.rglob("*.py"):
        rel = py_file.relative_to(BACKEND_DIR)
        if ".venv" in rel.parts or "tests" in rel.parts or "integrations" in rel.parts:
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        guarded_ranges = [
            (node.lineno, node.end_lineno) for node in tree.body
            if isinstance(node, ast.AsyncFunctionDef) and (rel.as_posix(), node.name) in allowed
        ]
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr == "send_reply" and not any(
                start <= node.lineno <= end for start, end in guarded_ranges
            ):
                offenders.append(rel.as_posix())
    assert offenders == [], f"send_reply referenced outside guarded send paths: {offenders}"


@pytest.mark.asyncio
async def test_contract_auto_send_blocks_without_gate_approval():
    with pytest.raises(GateBypassError):
        await auto_send_node({"gate_decision": {"route": "human_review", "reasons": ["held"]}})


def test_webhook_valid_signature_accepted(monkeypatch):
    monkeypatch.setenv("WEBHOOK_HMAC_SECRET", "my-secret")
    adapter = get_adapter("webhook", uuid.uuid4())
    body = b'{"id":"1","body":"hi"}'
    sig = "sha256=" + hmac.new(b"my-secret", body, hashlib.sha256).hexdigest()
    assert adapter.verify_request({"X-Webhook-Signature": sig}, body) is True


@pytest.mark.asyncio
async def test_reserved_operator_retry_uses_guarded_send_node(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from graph import assembler, language
    from graph.nodes import auto_send
    from services import delivery_reconciliation as service

    tenant, ticket_id, turn_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    route = {"source":"gmail", "external_id":"message", "sender":"buyer@example.test", "thread_ref":"thread"}
    claim = {"delivery_route":route, "final_message":"Hello", "final_hash":"fingerprint",
             "revision":1, "trigger_message_body":"Hello"}
    monkeypatch.setattr(service, "find_unconfirmed_delivery", AsyncMock(return_value=claim))
    monkeypatch.setattr(service, "get_tenant_config", AsyncMock(return_value=SimpleNamespace(
        mode="auto", auto_send_non_english=True, model_dump=lambda: {})))
    monkeypatch.setattr(language, "latin_language_conflict", lambda *args: False)
    monkeypatch.setattr(language, "non_english_send_hold", lambda *args: False)
    monkeypatch.setattr(service, "unsafe_reply_reasons", lambda *args: [])
    monkeypatch.setattr(service, "read_evidence_chunks", AsyncMock(return_value=[]))
    def assemble(*args, **kwargs):
        kwargs["fingerprints"].append("fingerprint")
        return "Hello", None
    monkeypatch.setattr(assembler, "assemble_ticket_reply", assemble)
    sender = SimpleNamespace(send_reply=AsyncMock(return_value="provider-id"))
    monkeypatch.setattr(auto_send, "get_adapter", lambda *_: sender)
    finished = AsyncMock()
    monkeypatch.setattr(service, "finish_turn_send", finished)
    reserve = AsyncMock(return_value=(None,"retry_requires_current_no_match"))
    monkeypatch.setattr(service, "reserve_delivery_retry", reserve)
    denied = await service.retry_delivery(ticket_id,tenant,turn_id,"lookup","reviewer")
    assert denied == {"sent":False, "reason":"retry_requires_current_no_match"}
    sender.send_reply.assert_not_awaited()
    reserve.return_value = ({"final_message":"Hello", "revision":1}, None)
    result = await service.retry_delivery(ticket_id,tenant,turn_id,"lookup","reviewer")
    assert result == {"sent":True, "reason":None}
    sender.send_reply.assert_awaited_once()
    finished.assert_awaited_once()


@pytest.mark.asyncio
async def test_graph_state_cannot_select_reserved_retry_path():
    with pytest.raises(GateBypassError):
        await auto_send_node({"gate_decision":{"route":"human_review", "reasons":["held"]},
                              "_reserved_retry":["untrusted", "payload"]})
