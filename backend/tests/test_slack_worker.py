import json
import uuid
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from psycopg.types.json import Json

from graph.graph_builder import build_graph
from graph.schemas.schemas import DraftedAgentResolution, TicketIssue, TriageAgentSchema
from integrations.slack.client import SlackClient, encrypt_slack_token
from tools import db_pool
from tools.database.inbound_events import record_slack_message_event_and_job
from tools.database.outbound_log import get_outbound_logs
from tools.database.tenants import create_tenant
from worker import process_one_job

TS = "1700000000.000100"


class FakeSlackTransport:
    def __init__(self):
        self.posted: list[dict] = []
        self.calls: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        self.calls.append(method)
        if method == "users.info":
            return httpx.Response(
                200,
                json={"ok": True, "user": {"id": "UCUST", "profile": {"display_name": "Ada Customer"}}},
            )
        if method == "conversations.info":
            return httpx.Response(
                200,
                json={"ok": True, "channel": {"id": "C12345", "name": "triax-customers"}},
            )
        if method == "chat.postMessage":
            body = json.loads(request.content.decode())
            self.posted.append(body)
            return httpx.Response(200, json={"ok": True, "ts": "1700000001.000200"})
        return httpx.Response(200, json={"ok": True})

    def client(self) -> SlackClient:
        return SlackClient(transport=httpx.MockTransport(self.handler))


async def _setup_tenant():
    tenant_id = await create_tenant("Slack Worker Tenant", f"sw-{uuid.uuid4().hex[:8]}")
    team_id = f"T{uuid.uuid4().hex[:8].upper()}"
    integration_id = await db_pool.insert_and_return_id(
        """
        INSERT INTO integrations (
            tenant_id, provider, status, external_account_id, external_name,
            access_token_encrypted, scopes, metadata, connected_at
        )
        VALUES (%s, 'slack', 'active', %s, 'Worker Workspace', %s, %s, %s, now())
        RETURNING id
        """,
        (
            tenant_id,
            team_id,
            encrypt_slack_token("xoxb-worker-token"),
            ["chat:write", "channels:history", "channels:read", "groups:history", "groups:read", "users:read"],
            Json(
                {
                    "team_id": team_id,
                    "team_name": "Worker Workspace",
                    "bot_user_id": "UBOTAPP",
                    "review_channel_id": "CREVIEW1",
                    "approver_slack_user_ids": ["UAPPROVER"],
                }
            ),
        ),
    )
    return tenant_id, integration_id, team_id


async def _cleanup(tenant_id: uuid.UUID) -> None:
    await db_pool.execute("DELETE FROM outbound_log WHERE ticket_id IN (SELECT id FROM tickets WHERE tenant_id = %s)", (tenant_id,))
    await db_pool.execute("DELETE FROM ticket_send_claims WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM issue_decisions WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM proposals WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM ticket_issues WHERE ticket_id IN (SELECT id FROM tickets WHERE tenant_id = %s)", (tenant_id,))
    await db_pool.execute("DELETE FROM tickets WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM slack_review_messages WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM integration_resources WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM jobs WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM inbound_events WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM integrations WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM tenant_admins WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM customer_merges WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM customer_identifiers WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM customers WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tenant_id,))


@pytest.mark.asyncio
async def test_worker_job_produces_ticket_with_slack_source_fields():
    await db_pool.init_db_pool()
    tenant_id, integration_id, team_id = await _setup_tenant()
    from identity.customers import create_customer
    await create_customer(tenant_id, "Known Slack fixture", "slack_id", f"{team_id}:UCUST")
    try:
        fake = FakeSlackTransport()
        fake_client = fake.client()

        inserted = await record_slack_message_event_and_job(
            tenant_id=tenant_id,
            integration_id=integration_id,
            team_id=team_id,
            channel_id="C12345",
            ts=TS,
            user_id="UCUST",
            text="How can I configure the webhook signing secret?",
        )
        assert inserted is True
        job_row = await db_pool.fetch_one(
            "SELECT id, tenant_id, job_type, payload FROM jobs WHERE tenant_id = %s AND job_type = 'slack_message'",
            (tenant_id,),
        )

        chunk_id = str(uuid.uuid4())
        triage_resp = TriageAgentSchema(
            language="en", language_unsure=False,
            issues=[TicketIssue(category="integration", urgency="medium", summary="Webhook signing secret setup")]
        )
        draft_resp = DraftedAgentResolution(
            grounding_status="grounded",
            draft_text="Hi Ada,\n\nVerify the webhook signing secret matches the value in your dashboard.\n\nBest regards,\nTriax",
            citations=[chunk_id],
            uncovered_aspects="",
        )

        graph = build_graph()
        with (
            patch("worker.get_slack_client", return_value=fake_client),
            patch("integrations.slack.adapter.get_slack_client", return_value=fake_client),
            patch("graph.nodes.triage_agent_node.rate_limited_ainvoke", new=AsyncMock(return_value=triage_resp)),
            patch(
                "graph.nodes.retrieval_node.retrieve_document_chunks",
                new=AsyncMock(return_value=[{"chunk_id": chunk_id, "chunk_text": "Verify the signing secret.", "distance": 0.1}]),
            ),
            patch("graph.nodes.draft_agent_node.rate_limited_ainvoke", new=AsyncMock(return_value=draft_resp)),
        ):
            await process_one_job(graph, dict(job_row))

        ticket = await db_pool.fetch_one(
            """
            SELECT id, tenant_id, source, external_id, external_ticket_id, external_thread_id, thread_ref,
                   sender, source_integration_id, source_resource_id, source_meta
            FROM tickets
            WHERE tenant_id = %s
            """,
            (tenant_id,),
        )
        assert ticket is not None
        assert ticket["tenant_id"] == tenant_id
        assert ticket["source"] == "slack"
        from tools.database.inbound_safety import _key
        assert ticket["external_id"] == _key(_key("slack", str(integration_id)), f"C12345:{TS}")
        assert ticket["external_ticket_id"] == f"C12345:{TS}"
        assert ticket["external_thread_id"] == TS
        assert ticket["thread_ref"] == TS
        assert ticket["sender"] == "Ada Customer"
        assert ticket["source_integration_id"] == integration_id
        assert ticket["source_resource_id"] is not None
        assert ticket["source_meta"]["channel_id"] == "C12345"
        assert ticket["source_meta"]["channel_name"] == "triax-customers"
        assert ticket["source_meta"]["slack_user_id"] == "UCUST"

        resource = await db_pool.fetch_one(
            "SELECT provider_resource_id, name, resource_type FROM integration_resources WHERE tenant_id = %s AND integration_id = %s",
            (tenant_id, integration_id),
        )
        assert resource["provider_resource_id"] == "C12345"
        assert resource["name"] == "triax-customers"
        assert resource["resource_type"] == "slack_channel"

        assert len(fake.posted) == 1, await db_pool.fetch_one("SELECT status, intake_safety, last_error FROM tickets WHERE id=%s", (ticket["id"],))
        posted = fake.posted[0]
        assert posted["channel"] == "C12345"
        assert posted["thread_ts"] == TS
        assert "webhook signing secret" in posted["text"]

        logs = await get_outbound_logs(ticket["id"], tenant_id)
        assert len(logs) == 1
        assert logs[0]["source"] == "slack"
        assert logs[0]["message_id"] == "1700000001.000200"

        claim = await db_pool.fetch_one(
            "SELECT c.status FROM conversation_turn_claims c JOIN conversation_turns v ON v.id=c.turn_id JOIN tickets t ON t.id=v.ticket_id WHERE t.id=%s AND t.tenant_id=%s",
            (ticket["id"], tenant_id),
        )
        assert claim["status"] == "sent"

        job_after = await db_pool.fetch_one(
            "SELECT status FROM jobs WHERE id = %s AND tenant_id = %s",
            (job_row["id"], tenant_id),
        )
        assert job_after["status"] == "done"
    finally:
        await _cleanup(tenant_id)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_slack_message_job_dropped_when_integration_disconnected():
    await db_pool.init_db_pool()
    tenant_id, integration_id, team_id = await _setup_tenant()
    try:
        await record_slack_message_event_and_job(
            tenant_id=tenant_id,
            integration_id=integration_id,
            team_id=team_id,
            channel_id="C12345",
            ts=TS,
            user_id="UCUST",
            text="Ignored because disconnected",
        )
        job_row = await db_pool.fetch_one(
            "SELECT id, tenant_id, job_type, payload FROM jobs WHERE tenant_id = %s AND job_type = 'slack_message'",
            (tenant_id,),
        )
        await db_pool.execute(
            "UPDATE integrations SET status = 'disconnected' WHERE id = %s AND tenant_id = %s",
            (integration_id, tenant_id),
        )
        with patch("worker.get_slack_client", side_effect=AssertionError("Slack should not be called")), \
             patch("worker.execute_normalized_ticket", new=AsyncMock(side_effect=AssertionError("pipeline should not run"))):
            await process_one_job(object(), dict(job_row))

        tickets = await db_pool.fetch_all("SELECT id FROM tickets WHERE tenant_id = %s", (tenant_id,))
        assert tickets == []
        job_after = await db_pool.fetch_one(
            "SELECT status FROM jobs WHERE id = %s AND tenant_id = %s",
            (job_row["id"], tenant_id),
        )
        assert job_after["status"] == "done"
    finally:
        await _cleanup(tenant_id)
        await db_pool.close_db_pool()
