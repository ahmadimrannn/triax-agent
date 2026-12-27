import hashlib
import hmac
import json
import uuid
from unittest.mock import AsyncMock, patch

import pytest

from integrations.context_and_actions import MockCustomerContextProvider, MockRefundActionTool
from integrations.email_forward.adapter import EmailForwardAdapter
from tools.database.token_usage import get_tenant_billing_report
from utils.onboarding import extract_text_from_html, parse_eval_csv


def test_email_forward_adapter_html_and_signature():
    tid = uuid.uuid4()
    adapter = EmailForwardAdapter(tid, webhook_secret="ef-secret")
    payload = {
        "MessageID": "<msg-1@example.com>",
        "From": "buyer@acme.com",
        "Subject": "Invoice question",
        "HtmlBody": "<html><body><p>Can I get my March invoice?</p></body></html>",
        "Attachments": [{"Name": "inv.pdf"}],
    }
    body = json.dumps(payload).encode("utf-8")
    sig = "sha256=" + hmac.new(b"ef-secret", body, hashlib.sha256).hexdigest()
    assert adapter.verify_request({"X-Email-Signature": sig}, body) is True
    assert adapter.verify_request({"X-Email-Signature": "sha256=bad"}, body) is False

    ticket = adapter.parse_inbound(payload)
    assert ticket.source == "email_forward"
    assert ticket.has_attachments is True
    assert "March invoice" in ticket.body


@pytest.mark.asyncio
async def test_mock_context_provider_and_action_tool():
    tid = uuid.uuid4()
    ticket_id = uuid.uuid4()
    ctx = await MockCustomerContextProvider().get_context({
        "tenant_id": tid, "customer_id": uuid.uuid4(), "identity_level": "verified"
    })
    assert ctx["plan"] == "Growth"

    action = await MockRefundActionTool().propose(tid, ticket_id, {"amount_usd": 49})
    assert action.requires_human_approval is True
    assert action.tool_name == "refund_charge"


def test_onboarding_html_and_csv_helpers():
    text = extract_text_from_html("<html><nav>Menu</nav><body><h1>FAQ</h1><p>Rate limit is 100 RPM.</p></body></html>")
    assert "Menu" not in text
    assert "Rate limit is 100 RPM." in text

    csv_raw = "ticket_text,expected_resolution,expected_route\nWhy 429?,Explain burst limit,auto_send\nRefund me,Hold for billing,human_review\n"
    cases = parse_eval_csv(csv_raw)
    assert len(cases) == 2
    assert cases[0]["expected_route"] == "auto_send"
    assert cases[1]["expected_route"] == "human_review"


@pytest.mark.asyncio
async def test_buyer_analytics_new_fields():
    tid = uuid.uuid4()
    with (
        patch(
            "tools.database.token_usage.fetch_one",
            new=AsyncMock(
                side_effect=[
                    {"ticket_volume": 10},
                    {"auto_sent_count": 6, "reviewed_count": 4},
                    {"input_tokens": 1000, "output_tokens": 500, "total_tokens": 1500},
                    {"failed_count": 0},
                    {"approved_count": 2, "approved_unedited": 2, "shadow_correct": 4, "shadow_wrong": 1},
                ]
            ),
        ),
        patch(
            "tools.database.token_usage.fetch_all",
            new=AsyncMock(side_effect=[[], [{"category": "usage", "count": 7}]]),
        ),
    ):
        report = await get_tenant_billing_report(tid)

    assert report["cost_per_resolved_ticket_usd"] >= 0
    assert report["approval_without_edit_rate_pct"] == 100.0
    assert report["shadow_accuracy_pct"] == 80.0
    assert report["estimated_hours_saved"] > 0
    assert report["top_categories"][0]["category"] == "usage"
