import uuid
from unittest.mock import AsyncMock

import pytest

from config.tenant_config import TenantConfig
from graph.assembler import assemble_ticket_reply, message_fingerprint


# Mixed ticket has one greeting and one smalltalk line, and skips thanks.
def test_mixed_ticket_has_one_greeting_and_smalltalk_line_after_greeting():
    # Real issue, smalltalk issue, and thanks issue.
    issues = [
        {"issue_id": "0", "category": "integration", "summary": "Webhook", "intent": "real_issue"},
        {"issue_id": "1", "category": "other", "summary": "Greeting", "intent": "smalltalk", "smalltalk_kind": "greeting"},
        {"issue_id": "2", "category": "other", "summary": "Thanks", "intent": "thanks", "smalltalk_kind": "thanks"},
    ]
    # Draft text per issue.
    proposals = {
        "0": {"draft_text": "Check your webhook secret."},
        "1": {"draft_text": "Thanks for reaching out! How can I help you today?"},
        "2": {"draft_text": "You are welcome!"},
    }
    # Approve everything.
    decisions = {
        "0": {"decision": "approved"},
        "1": {"decision": "approved"},
        "2": {"decision": "approved"},
    }
    # Tenant greeting and sign off.
    cfg = {"greeting": "Hello,", "sign_off": "Best regards,\nSupport"}
    # Assemble the reply.
    msg, status = assemble_ticket_reply(issues, proposals, decisions, cfg)
    # Greeting appears exactly once.
    assert msg.count("Hello,") == 1
    # Smalltalk line comes right after the greeting.
    assert msg.startswith("Hello,\n\nThanks for reaching out!")
    # Real issue body is present.
    assert "Check your webhook secret." in msg
    # Thanks reply is skipped in a mixed ticket.
    assert "You are welcome!" not in msg
    # Real issue resolved the ticket.
    assert status == "resolved"


# Unclear issue becomes a clearly separated question section.
def test_unclear_becomes_separated_question_section():
    # One unclear issue.
    issues = [{"issue_id": "0", "category": "other", "summary": "Unclear", "intent": "unclear"}]
    # Clarifying question draft.
    proposals = {"0": {"draft_text": "Could you share which feature is failing?"}}
    # Approve the issue.
    decisions = {"0": {"decision": "approved"}}
    # Greeting and sign off.
    cfg = {"greeting": "Hello,", "sign_off": "Best regards,\nSupport"}
    # Assemble the reply.
    msg, status = assemble_ticket_reply(issues, proposals, decisions, cfg)
    # Question section must be labelled.
    assert "Question: Could you share which feature is failing?" in msg
    # The question section must be its own paragraph.
    assert "\n\nQuestion:" in msg
    # Approved reply resolves the ticket.
    assert status == "resolved"


# An approved holding reply keeps the ticket in needs_human_reply.
def test_holding_reply_stays_needs_human_reply():
    # One real issue.
    issues = [{"issue_id": "0", "category": "usage", "summary": "Question", "intent": "real_issue"}]
    # Holding reply with a no evidence note.
    proposals = {
        "0": {
            "draft_text": "Thanks for your message. A team member can review this request and follow up with you directly.",
            "grounding_status": "insufficient_evidence",
            "reviewer_note": {"reason_code": "no_evidence"},
        }
    }
    # Approve the holding reply.
    decisions = {"0": {"decision": "approved"}}
    # Assemble the reply.
    msg, status = assemble_ticket_reply(issues, proposals, decisions, {"greeting": "Hello,"})
    # Message must still be sent.
    assert msg is not None
    # Status must stay needs_human_reply.
    assert status == "needs_human_reply"


# A skipped thanks issue never makes a mixed ticket resolved.
def test_thanks_never_changes_ticket_status_to_resolved():
    # Real issue plus thanks issue.
    issues = [
        {"issue_id": "0", "category": "usage", "summary": "Question", "intent": "real_issue"},
        {"issue_id": "1", "category": "other", "summary": "Thanks", "intent": "thanks", "smalltalk_kind": "thanks"},
    ]
    # Draft text per issue.
    proposals = {
        "0": {"draft_text": "Check the docs."},
        "1": {"draft_text": "You are welcome!"},
    }
    # Real issue rejected, thanks approved.
    decisions = {
        "0": {"decision": "rejected"},
        "1": {"decision": "approved"},
    }
    # Assemble the reply.
    msg, status = assemble_ticket_reply(issues, proposals, decisions, {"greeting": "Hello,"})
    # No reply is sent.
    assert msg is None
    # Status must not be resolved.
    assert status == "needs_human_reply"


# Finalize computes the hash over the final assembled message text.
@pytest.mark.asyncio
async def test_finalize_hash_is_over_final_assembled_text(monkeypatch):
    # Import the review service module.
    from services import review_service
    # One real issue proposal.
    proposals = [
        {
            "issue_id": "0",
            "category": "usage",
            "summary": "Question",
            "intent": "real_issue",
            "draft_text": "Check the docs.",
        }
    ]
    # Approve the issue.
    decisions = {"0": {"decision": "approved"}}
    # Patch all database calls.
    monkeypatch.setattr(review_service, "get_ticket_send_claim", AsyncMock(return_value=None))
    # Patch pending proposals.
    monkeypatch.setattr(review_service, "_pending_proposals", AsyncMock(return_value=proposals))
    # Patch decisions.
    monkeypatch.setattr(review_service, "get_issue_decisions", AsyncMock(return_value=decisions))
    # Patch tenant config.
    monkeypatch.setattr(review_service, "get_tenant_config", AsyncMock(return_value=TenantConfig()))
    monkeypatch.setattr(review_service, "_review_language", AsyncMock(return_value="en"))
    monkeypatch.setattr(review_service, "fetch_one", AsyncMock(return_value={"sender": "customer@example.test"}))
    monkeypatch.setattr(review_service, "record_safety_hold", AsyncMock())
    # Capture the claim call.
    claim_mock = AsyncMock(return_value=True)
    # Patch claim.
    monkeypatch.setattr(review_service, "try_claim_ticket_send", claim_mock)
    # No graph thread id.
    monkeypatch.setattr(review_service, "get_ticket_thread_id", AsyncMock(return_value=None))
    # Skip final DB updates.
    monkeypatch.setattr(review_service, "finalize_ticket_send_state", AsyncMock())
    # Run finalize.
    await review_service.finalize_if_all_decided(
        ticket_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        graph=None,
        decided_by="admin",
    )
    # Read claim arguments.
    kwargs = claim_mock.call_args.kwargs
    # Hash must match the final assembled message.
    assert kwargs["final_hash"] == message_fingerprint(kwargs["final_message"])
