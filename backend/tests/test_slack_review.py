import json
import uuid
from unittest.mock import patch

import httpx
import pytest
from psycopg.types.json import Json

from api.dashboard_routes import get_review_queue
from config.slack_config import SLACK_BOT_SCOPES
from graph.nodes.human_review import human_review_node
from integrations.slack.adapter import SlackAdapter
from integrations.slack.client import SlackClient, encrypt_slack_token
from integrations.slack.review_message import build_review_message_blocks
from tools import db_pool
from tools.database.create_proposal import upsert_draft_proposal
from tools.database.outbound_log import get_outbound_logs
from tools.database.slack import get_slack_review_message
from tools.database.tenants import create_tenant
from tools.database.ticket_actions import write_ticket, write_ticket_issues
from utils.auth import AuthenticatedAdmin

ALL_SCOPES = list(SLACK_BOT_SCOPES)


class ReviewSlack:
    def __init__(self):
        self.posted: list[dict] = []
        self.updates: list[dict] = []
        self.next_ts = "1700000055.000100"

    def handler(self, request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        body = json.loads(request.content.decode()) if request.content else {}
        if method == "chat.postMessage":
            self.posted.append(body)
            return httpx.Response(200, json={"ok": True, "ts": self.next_ts})
        if method == "chat.update":
            self.updates.append(body)
            return httpx.Response(200, json={"ok": True, "ts": body.get("ts")})
        return httpx.Response(200, json={"ok": True})

    def client(self) -> SlackClient:
        return SlackClient(transport=httpx.MockTransport(self.handler))


async def _setup_tenant(review_channel_id: str | None = "CREVIEW1"):
    tenant_id = await create_tenant("Slack Review Tenant", f"sr-{uuid.uuid4().hex[:8]}")
    team_id = f"T{uuid.uuid4().hex[:8].upper()}"
    integration_id = await db_pool.insert_and_return_id(
        """
        INSERT INTO integrations (
            tenant_id, provider, status, external_account_id, external_name,
            access_token_encrypted, scopes, metadata, connected_at
        )
        VALUES (%s, 'slack', 'active', %s, 'Review Workspace', %s, %s, %s, now())
        RETURNING id
        """,
        (
            tenant_id,
            team_id,
            encrypt_slack_token("xoxb-review-token"),
            ALL_SCOPES,
            Json(
                {
                    "team_id": team_id,
                    "team_name": "Review Workspace",
                    "bot_user_id": "UBOTAPP",
                    "review_channel_id": review_channel_id,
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
    await db_pool.execute("DELETE FROM slack_review_messages WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM tickets WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM integration_resources WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM integrations WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM tenant_admins WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tenant_id,))


@pytest.mark.asyncio
async def test_slack_ticket_appears_in_review_queue_one_row_per_ticket_with_sender_and_channel():
    await db_pool.init_db_pool()
    tenant_id, integration_id, _ = await _setup_tenant()
    try:
        ticket_id = await write_ticket(
            ticket_text="Our webhook calls are failing with a 401 since yesterday.",
            tenant_id=tenant_id,
            category="integration",
            urgency="medium",
            source="slack",
            external_id="C12345:1700000000.000100",
            thread_ref="1700000000.000100",
            thread_id="thr-slack-1",
            sender="Ada Customer",
            subject="",
            source_integration_id=integration_id,
            external_ticket_id="C12345:1700000000.000100",
            external_thread_id="1700000000.000100",
            source_meta={"channel_id": "C12345", "channel_name": "triax-customers", "slack_user_id": "UCUST"},
        )
        await write_ticket_issues(
            ticket_id,
            [
                {"category": "integration", "urgency": "medium", "summary": "Webhook returns 401"},
                {"category": "usage", "urgency": "low", "summary": "Documentation question"},
            ],
        )
        await upsert_draft_proposal(
            tenant_id, ticket_id, "0", "integration", "medium", "Check the webhook signing secret.",
            [], "grounded", [],
        )
        await upsert_draft_proposal(
            tenant_id, ticket_id, "1", "usage", "low", "See the rate limit docs.",
            [], "grounded", [],
        )

        admin = AuthenticatedAdmin(
            admin_id=uuid.uuid4(),
            tenant_id=tenant_id,
            email="admin@test.com",
            name="Admin",
            role="admin",
        )
        res = await get_review_queue(admin=admin)
        items = res["items"]
        assert len(items) == 1
        item = items[0]
        assert item["ticket_id"] == str(ticket_id)
        assert item["ticket_source"] == "slack"
        assert item["sender"] == "Ada Customer"
        assert item["channel_name"] == "triax-customers"
        assert item["source_meta"]["channel_id"] == "C12345"
        assert item["external_thread_id"] == "1700000000.000100"
        assert len(item["issues"]) == 2
    finally:
        await _cleanup(tenant_id)
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_review_message_posts_only_to_review_channel():
    await db_pool.init_db_pool()
    tenant_id, integration_id, _ = await _setup_tenant("CREVIEW1")
    try:
        ticket_id = await write_ticket(
            ticket_text="Hi, our webhook calls have been failing with a 401 since yesterday.",
            tenant_id=tenant_id,
            category="integration",
            urgency="medium",
            source="slack",
            external_id="C12345:1700000000.000100",
            thread_ref="1700000000.000100",
            thread_id="thr-slack-2",
            sender="Ada Customer",
            source_integration_id=integration_id,
            external_ticket_id="C12345:1700000000.000100",
            external_thread_id="1700000000.000100",
            source_meta={"channel_id": "C12345", "channel_name": "triax-customers"},
        )
        fake = ReviewSlack()
        state = {
            "tenant_id": tenant_id,
            "ticket_id": ticket_id,
            "source": "slack",
            "source_integration_id": integration_id,
            "ticket_text": "Hi, our webhook calls have been failing with a 401 since yesterday.",
            "ticket_meta": {"channel_id": "C12345"},
            "source_meta": {"channel_id": "C12345", "channel_name": "triax-customers"},
            "issues": [
                {"category": "integration", "urgency": "medium", "summary": "Webhook returns 401"},
                {"category": "billing", "urgency": "high", "summary": "Duplicate charge"},
            ],
            "draft_results": [
                {
                    "issue_id": "0",
                    "category": "integration",
                    "status": "ok",
                    "grounding_status": "grounded",
                    "draft_text": "Check your webhook signing secret.",
                    "citations": [],
                    "uncovered_aspects": [],
                },
                {
                    "issue_id": "1",
                    "category": "billing",
                    "status": "ok",
                    "grounding_status": "insufficient_evidence",
                    "draft_text": "",
                    "citations": [],
                    "uncovered_aspects": ["No invoice"],
                },
            ],
            "gate_decision": {
                "route": "human_review",
                "reasons": ["issue 1: category 'billing' is always reviewed"],
                "ticket_score": 0.3,
                "threshold": 0.5,
            },
        }

        with (
            patch("integrations.slack.adapter.get_slack_client", return_value=fake.client()),
            patch("graph.nodes.human_review.interrupt", return_value={"action": "reject", "reviewer": "test"}),
        ):
            await human_review_node(state)

        assert len(fake.posted) == 1
        posted = fake.posted[0]
        assert posted["channel"] == "CREVIEW1"
        assert "thread_ts" not in posted
        assert posted["channel"] != "C12345"
        blocks = posted["blocks"]
        assert any(b.get("type") == "actions" for b in blocks)

        action_ids = [
            el.get("action_id")
            for b in blocks
            if b.get("type") == "actions"
            for el in b.get("elements", [])
        ]
        assert action_ids.count("triax_approve") == 2
        assert action_ids.count("triax_reject") == 2
        assert action_ids.count("triax_open_dashboard") == 2

        values = [
            json.loads(el["value"])
            for b in blocks
            if b.get("type") == "actions"
            for el in b.get("elements", [])
            if el.get("action_id") in {"triax_approve", "triax_reject"}
        ]
        assert all(set(v.keys()) == {"ticket_id", "issue_id"} for v in values)
        assert all(v["ticket_id"] == str(ticket_id) for v in values)

        text_blob = json.dumps(blocks)
        assert "Webhook returns 401" in text_blob
        assert "Check your webhook signing secret." in text_blob
        assert "insufficient_evidence" in text_blob
        assert "Pending" in text_blob
        assert f"/review?ticket={ticket_id}" in text_blob

        saved = await get_slack_review_message(ticket_id, tenant_id)
        assert saved is not None
        assert saved["channel_id"] == "CREVIEW1"
        assert saved["message_ts"] == "1700000055.000100"

        assert await get_outbound_logs(ticket_id, tenant_id) == []
    finally:
        await _cleanup(tenant_id)
        await db_pool.close_db_pool()


def test_review_post_refuses_source_channel():
    tenant_id = uuid.uuid4()
    integration_id = uuid.uuid4()
    adapter = SlackAdapter(tenant_id=tenant_id, integration_id=integration_id)
    state = {
        "ticket_id": str(uuid.uuid4()),
        "ticket_text": "Hello",
        "ticket_meta": {"channel_id": "C12345"},
        "source_meta": {"channel_id": "C12345"},
        "issues": [{"category": "integration", "summary": "Webhook", "urgency": "medium"}],
        "draft_results": [],
        "gate_decision": {"reasons": ["held"]},
    }
    with pytest.raises(RuntimeError, match="source channel"):
        import asyncio
        asyncio.run(adapter.post_review_request(state, "C12345"))


def test_review_message_truncation_and_too_many_issues():
    long_message = "M" * 700
    long_draft = "D" * 3000
    blocks, fallback = build_review_message_blocks(
        {
            "ticket_id": str(uuid.uuid4()),
            "ticket_text": long_message,
            "issues": [{"category": "integration", "summary": "Big issue", "urgency": "medium"}],
            "draft_results": [
                {
                    "issue_id": "0",
                    "grounding_status": "grounded",
                    "draft_text": long_draft,
                }
            ],
            "decisions_by_issue": {},
        }
    )
    blob = json.dumps(blocks)
    assert "M" * 501 not in blob
    assert "M" * 500 in blob
    assert "D" * 2501 not in blob
    assert "full draft in dashboard" in blob
    assert len(blocks) <= 50
    assert "held for review" in fallback

    many_blocks, _ = build_review_message_blocks(
        {
            "ticket_id": str(uuid.uuid4()),
            "ticket_text": "short",
            "issues": [
                {"category": "usage", "summary": f"Issue {i}", "urgency": "low"} for i in range(11)
            ],
            "draft_results": [],
            "decisions_by_issue": {},
        }
    )
    many_blob = json.dumps(many_blocks)
    assert "Review in dashboard" in many_blob or "Open in dashboard" in many_blob
    assert "triax_approve" not in many_blob
    assert len(many_blocks) <= 50
