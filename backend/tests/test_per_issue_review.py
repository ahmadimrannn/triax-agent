import asyncio
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from api.main import app
from graph.assembler import assemble_ticket_reply, message_fingerprint
from graph.gate import GateBypassError, verify_approval
from tools import db_pool
from tools.database.admins import create_tenant_admin, get_admin_by_email
from tools.database.create_proposal import upsert_draft_proposal
from tools.database.tenants import create_tenant
from tools.database.ticket_actions import write_ticket, write_ticket_issues
from utils.auth import create_access_token


def test_assembler_exact_strings_and_statuses():
    issues = [
        {"issue_id": "0", "category": "integration", "summary": "Webhooks failing"},
        {"issue_id": "1", "category": "billing", "summary": "Double charge on invoice"},
    ]
    proposals = {
        "0": {"draft_text": "Hi customer,\n\nCheck your webhook secret.\n\nBest regards,\nBot"},
        "1": {"draft_text": "We have refunded the duplicate charge."},
    }
    cfg = {
        "greeting": "Hello,",
        "sign_off": "Thanks,\nTriax Support",
        "rejected_issue_line": "We are looking into {summary} and a team member will follow up with you directly.",
    }

    # All approved
    msg_all, st_all = assemble_ticket_reply(
        issues,
        proposals,
        {"0": {"decision": "approved"}, "1": {"decision": "approved"}},
        cfg,
    )
    assert st_all == "resolved"
    assert msg_all == "Hello,\n\nCheck your webhook secret.\n\nWe have refunded the duplicate charge.\n\nThanks,\nTriax Support"

    # Approve + reject
    msg_mix, st_mix = assemble_ticket_reply(
        issues,
        proposals,
        {"0": {"decision": "approved"}, "1": {"decision": "rejected"}},
        cfg,
    )
    assert st_mix == "partially_resolved"
    assert msg_mix == (
        "Hello,\n\nCheck your webhook secret.\n\n"
        "We are looking into Double charge on invoice and a team member will follow up with you directly.\n\n"
        "Thanks,\nTriax Support"
    )

    # Edit + approve
    msg_edit, st_edit = assemble_ticket_reply(
        issues,
        proposals,
        {
            "0": {"decision": "approved", "edited_text": "Custom edited webhook reply."},
            "1": {"decision": "approved"},
        },
        cfg,
    )
    assert st_edit == "resolved"
    assert "Custom edited webhook reply." in msg_edit
    assert "Check your webhook secret." not in msg_edit

    # All rejected
    msg_rej, st_rej = assemble_ticket_reply(
        issues,
        proposals,
        {"0": {"decision": "rejected"}, "1": {"decision": "rejected"}},
        cfg,
    )
    assert msg_rej is None
    assert st_rej == "needs_human_reply"


def test_hash_mismatch_blocks_auto_send():
    final_msg = "Hello,\n\nVerified answer.\n\nBest,\nTeam"
    state = {
        "final_reply_text": final_msg + " TAMPERED",
        "gate_decision": {
            "route": "auto_send",
            "reasons": [],
            "draft_hash": message_fingerprint(final_msg),
        },
    }
    with pytest.raises(GateBypassError):
        verify_approval(state)


@pytest.mark.asyncio
async def test_per_issue_review_api_lifecycle_and_concurrency(monkeypatch):
    monkeypatch.setenv("DASHBOARD_AUTH_SECRET", "test-phase3-secret")
    await db_pool.init_db_pool()
    tenant_id = None
    try:
        tenant_id = await create_tenant(name="Phase3Review", slug=f"p3-{uuid.uuid4().hex[:8]}")
        email = f"p3_{uuid.uuid4().hex[:8]}@example.com"
        await create_tenant_admin(tenant_id, email, "pw12345678", "P3 Admin")
        admin = await get_admin_by_email(email)
        hdr = {"Authorization": f"Bearer {create_access_token(admin)}"}

        ticket_id = await write_ticket(
            ticket_text="Webhook broken and charged twice",
            tenant_id=tenant_id,
            category="billing",
            urgency="high",
            thread_id=f"thr-{uuid.uuid4()}",
            sender="cust@example.com",
            subject="Two issues",
        )
        await write_ticket_issues(
            ticket_id,
            [
                {"category": "integration", "urgency": "medium", "summary": "Webhooks failing"},
                {"category": "billing", "urgency": "high", "summary": "Double charge"},
            ],
        )
        await upsert_draft_proposal(
            tenant_id=tenant_id,
            ticket_id=ticket_id,
            issue_id="0",
            category="integration",
            urgency="medium",
            draft_text="Verify your HMAC header.",
            citations=[],
            grounding_status="grounded",
            uncovered_aspects=[],
        )
        await upsert_draft_proposal(
            tenant_id=tenant_id,
            ticket_id=ticket_id,
            issue_id="1",
            category="billing",
            urgency="high",
            draft_text="",
            citations=[],
            grounding_status="insufficient_evidence",
            uncovered_aspects=["Missing invoice"],
        )

        app.state.graph = MagicMock()
        transport = httpx.ASGITransport(app=app)
        with (
            patch("services.review_service._review_language", new=AsyncMock(return_value="en")),
            patch("services.review_service.resume_graph", new=AsyncMock(return_value={"ok": True})) as resume_mock,
        ):
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # 1. Queue returns 1 ticket row with 2 issues
                q = await client.get("/dashboard/review-queue", headers=hdr)
                assert q.status_code == 200
                items = q.json()["items"]
                assert len(items) == 1
                assert items[0]["ticket_id"] == str(ticket_id)
                assert items[0]["sender"] == "cust@example.com"
                assert items[0]["subject"] == "Two issues"
                assert len(items[0]["issues"]) == 2

                # 2. Approve empty draft -> 422
                r_empty = await client.post(
                    f"/dashboard/review-queue/{ticket_id}/decide",
                    json={"issue_id": "1", "action": "approve"},
                    headers=hdr,
                )
                assert r_empty.status_code == 422

                # 3. Reject without reason -> 422
                r_noreason = await client.post(
                    f"/dashboard/review-queue/{ticket_id}/decide",
                    json={"issue_id": "1", "action": "reject", "reject_reason": "  "},
                    headers=hdr,
                )
                assert r_noreason.status_code == 422

                # 4. Approve issue 0 -> all_decided=False, nothing resumed
                r_i0 = await client.post(
                    f"/dashboard/review-queue/{ticket_id}/decide",
                    json={"issue_id": "0", "action": "approve"},
                    headers=hdr,
                )
                assert r_i0.status_code == 200
                assert r_i0.json()["all_decided"] is False
                assert resume_mock.call_count == 0

                # 5. Change decision on issue 0 before send (edit + approve)
                r_i0_edit = await client.post(
                    f"/dashboard/review-queue/{ticket_id}/decide",
                    json={"issue_id": "0", "action": "approve", "edited_text": "Edited HMAC fix."},
                    headers=hdr,
                )
                assert r_i0_edit.status_code == 200

                # 6. Preview endpoint shows current assembled draft
                prev = await client.get(f"/dashboard/review-queue/{ticket_id}/preview", headers=hdr)
                assert prev.status_code == 200
                assert "Edited HMAC fix." in prev.json()["final_message"]

                # 7. Concurrent race on last issue (issue 1 reject): exactly one 200, one 409
                res_a, res_b = await asyncio.gather(
                    client.post(
                        f"/dashboard/review-queue/{ticket_id}/decide",
                        json={"issue_id": "1", "action": "reject", "reject_reason": "Needs billing team"},
                        headers=hdr,
                    ),
                    client.post(
                        f"/dashboard/review-queue/{ticket_id}/decide",
                        json={"issue_id": "1", "action": "reject", "reject_reason": "Needs billing team"},
                        headers=hdr,
                    ),
                )
                codes = sorted([res_a.status_code, res_b.status_code])
                assert codes == [200, 409]
                assert resume_mock.call_count == 1

                # 8. Decisions locked after send -> 409
                r_locked = await client.post(
                    f"/dashboard/review-queue/{ticket_id}/decide",
                    json={"issue_id": "0", "action": "approve"},
                    headers=hdr,
                )
                assert r_locked.status_code == 409
    finally:
        if tenant_id is not None:
            await db_pool.execute("DELETE FROM ticket_send_claims WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM issue_decisions WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM proposals WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM ticket_issues WHERE ticket_id IN (SELECT id FROM tickets WHERE tenant_id = %s)", (tenant_id,))
            await db_pool.execute("DELETE FROM tickets WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM tenant_admins WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tenant_id,))
        await db_pool.close_db_pool()
