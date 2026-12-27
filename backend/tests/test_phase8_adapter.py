import os
import sys
import uuid
from unittest.mock import AsyncMock, patch

import psycopg
import pytest
from dotenv import load_dotenv

from graph.graph_builder import build_graph
from graph.graph_executor import execute_normalized_ticket
from integrations.base import ChannelAdapter, NormalizedTicket
from tools import db_pool
from tools.database.ticket_actions import write_ticket
from utils.crypto import decrypt_credentials, encrypt_credentials

load_dotenv()


class FakeAdapter(ChannelAdapter):
    """Test adapter turning a synthetic webhook dict into a NormalizedTicket."""

    def __init__(self, tenant_id: uuid.UUID):
        self.tenant_id = tenant_id

    def parse_inbound(self, raw: dict) -> NormalizedTicket:
        return NormalizedTicket(
            tenant_id=self.tenant_id,
            source="webhook",
            external_id=raw["msg_id"],
            thread_ref=raw.get("thread"),
            sender=raw["from"],
            subject=raw.get("title", ""),
            body=raw["text"],
        )

    async def send_reply(self, ticket: NormalizedTicket, text: str) -> None:
        return None

    async def notify(self, message: str) -> None:
        return None

    def verify_request(self, headers: dict[str, str], body: bytes) -> bool:
        return headers.get("X-Fake-Sig") == "valid"


def test_crypto_roundtrip(monkeypatch):
    from cryptography.fernet import Fernet

    monkeypatch.setenv("CREDENTIALS_ENCRYPTION_KEY", Fernet.generate_key().decode())
    secret = {"refresh_token": "1//0gFakeRefreshToken", "client_id": "abc"}
    token = encrypt_credentials(secret)
    assert "1//0gFakeRefreshToken" not in token
    assert decrypt_credentials(token) == secret


def test_fake_adapter_parse_and_verify():
    tenant_id = uuid.uuid4()
    adapter = FakeAdapter(tenant_id)
    raw = {
        "msg_id": "msg-123",
        "thread": "thr-456",
        "from": "alice@example.com",
        "title": "API 429 errors",
        "text": "Our API returns 429 even below monthly quota.",
    }
    ticket = adapter.parse_inbound(raw)
    assert ticket.tenant_id == tenant_id
    assert ticket.source == "webhook"
    assert ticket.external_id == "msg-123"
    assert ticket.thread_ref == "thr-456"
    assert adapter.verify_request({"X-Fake-Sig": "valid"}, b"{}") is True
    assert adapter.verify_request({"X-Fake-Sig": "bad"}, b"{}") is False


@pytest.mark.asyncio
async def test_pipeline_runs_on_normalized_ticket_and_rejects_duplicate_external_id():
    if sys.platform == "win32":
        import asyncio
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    tenant_id = uuid.UUID(os.getenv("TENANT_ID", "ea452427-2c68-45a1-92f1-d7515e5d207f"))
    external_id = f"fake-test-{uuid.uuid4()}"
    adapter = FakeAdapter(tenant_id)
    ticket = adapter.parse_inbound(
        {
            "msg_id": external_id,
            "thread": "thread-test-1",
            "from": "user@example.com",
            "title": "Rate limit question",
            "text": "Why am I seeing 429 errors?",
        }
    )

    await db_pool.init_db_pool()
    created_ticket_id = None
    try:
        from graph.schemas.schemas import DraftedAgentResolution, TicketIssue, TriageAgentSchema

        triage_resp = TriageAgentSchema(language="en", language_unsure=False,
            issues=[TicketIssue(category="usage", urgency="low", summary="Customer is seeing 429 rate limit errors.")]
        )
        chunk_id = str(uuid.uuid4())
        draft_resp = DraftedAgentResolution(
            grounding_status="grounded",
            draft_text="Per-minute rate limits apply independently of monthly quotas.",
            citations=[chunk_id],
            uncovered_aspects="",
        )

        with (
            patch("graph.nodes.triage_agent_node.rate_limited_ainvoke", new=AsyncMock(return_value=triage_resp)),
            patch(
                "graph.nodes.retrieval_node.retrieve_document_chunks",
                new=AsyncMock(return_value=[{"chunk_id": chunk_id, "chunk_text": "Rate limits...", "distance": 0.25}]),
            ),
            patch("graph.nodes.draft_agent_node.rate_limited_ainvoke", new=AsyncMock(return_value=draft_resp)),
        ):
            graph = build_graph()
            final_state = await execute_normalized_ticket(graph, ticket)

        created_ticket_id = final_state["ticket_id"]
        assert created_ticket_id is not None
        assert final_state["gate_decision"]["route"] == "human_review"
        assert "identity_unverified" in final_state["gate_decision"]["reasons"]

        row = await db_pool.fetch_one(
            "SELECT source, external_id, thread_ref FROM tickets WHERE id = %s",
            (created_ticket_id,),
        )
        from tools.database.inbound_safety import _key
        stored_id = _key(_key("webhook", ""), external_id)
        assert row == {"source": "webhook", "external_id": stored_id, "thread_ref": "thread-test-1"}

        # Inserting the same (tenant_id, source, external_id) twice must be rejected by Postgres.
        with pytest.raises(psycopg.errors.UniqueViolation):
            await write_ticket(
                ticket_text="duplicate",
                tenant_id=tenant_id,
                category="usage",
                urgency="low",
                source="webhook",
                external_id=stored_id,
                thread_ref="thread-test-1",
            )
    finally:
        if created_ticket_id is not None:
            await db_pool.execute("DELETE FROM proposals WHERE ticket_id = %s", (created_ticket_id,))
            await db_pool.execute("DELETE FROM ticket_issues WHERE ticket_id = %s", (created_ticket_id,))
            await db_pool.execute("DELETE FROM tickets WHERE id = %s", (created_ticket_id,))
        await db_pool.close_db_pool()
