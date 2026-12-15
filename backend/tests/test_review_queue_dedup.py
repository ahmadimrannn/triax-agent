import sys
import uuid

import pytest

from api.dashboard_routes import get_review_queue
from tools import db_pool
from tools.database.tenants import create_tenant
from tools.database.ticket_actions import write_ticket, write_ticket_issues
from tools.database.create_proposal import upsert_draft_proposal
from utils.auth import AuthenticatedAdmin


@pytest.mark.asyncio
async def test_multi_issue_ticket_returns_one_row_per_proposal_with_matching_summary():
    if sys.platform == "win32":
        import asyncio
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    await db_pool.init_db_pool()
    created_tenants: list[uuid.UUID] = []
    try:
        t_a = await create_tenant("Queue Tenant A", f"qa-{uuid.uuid4().hex[:8]}")
        t_b = await create_tenant("Queue Tenant B", f"qb-{uuid.uuid4().hex[:8]}")
        created_tenants.extend([t_a, t_b])

        ticket_a = await write_ticket(
            ticket_text="Webhook broken and double charged",
            tenant_id=t_a,
            category="billing",
            urgency="high",
        )
        await write_ticket_issues(
            ticket_a,
            [
                {"category": "integration", "urgency": "high", "summary": "Webhook delivery failing"},
                {"category": "billing", "urgency": "medium", "summary": "Charged twice on invoice"},
            ],
        )
        await upsert_draft_proposal(t_a, ticket_a, "0", "integration", "high", "Check webhook URL.", [], "partial", ["timeouts"])
        await upsert_draft_proposal(t_a, ticket_a, "1", "billing", "medium", "Refunding duplicate charge.", [], "grounded", [])

        # Other tenant ticket that must never leak into Tenant A's queue
        ticket_b = await write_ticket(ticket_text="Tenant B ticket", tenant_id=t_b, category="usage", urgency="low")
        await write_ticket_issues(ticket_b, [{"category": "usage", "urgency": "low", "summary": "Tenant B issue"}])
        await upsert_draft_proposal(t_b, ticket_b, "0", "usage", "low", "Tenant B draft", [], "grounded", [])

        admin_a = AuthenticatedAdmin(admin_id=uuid.uuid4(), tenant_id=t_a, email="a@test.com", name="Admin A", role="admin")
        res = await get_review_queue(admin=admin_a)
        items = res["items"]

        assert len(items) == 1
        assert len(items[0]["issues"]) == 2
        by_issue = {item["issue_id"]: item for item in items[0]["issues"]}
        assert by_issue["0"]["summary"] == "Webhook delivery failing"
        assert by_issue["1"]["summary"] == "Charged twice on invoice"
    finally:
        for tid in created_tenants:
            await db_pool.execute("DELETE FROM proposals WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM ticket_issues WHERE ticket_id IN (SELECT id FROM tickets WHERE tenant_id = %s)", (tid,))
            await db_pool.execute("DELETE FROM tickets WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tid,))
        await db_pool.close_db_pool()
