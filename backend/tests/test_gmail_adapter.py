import base64
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from integrations.gmail.adapter import GmailAdapter
from integrations.gmail.poller import poll_once


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def _make_gmail_msg(
    msg_id="msg-1",
    thread_id="thr-1",
    sender="Customer <customer@example.com>",
    subject="Help with billing",
    plain=None,
    html=None,
    labels=None,
    extra_headers=None,
):
    headers = [
        {"name": "From", "value": sender},
        {"name": "Subject", "value": subject},
    ]
    for k, v in (extra_headers or {}).items():
        headers.append({"name": k, "value": v})

    parts = []
    if plain is not None:
        parts.append({"mimeType": "text/plain", "body": {"data": _b64(plain)}})
    if html is not None:
        parts.append({"mimeType": "text/html", "body": {"data": _b64(html)}})

    return {
        "id": msg_id,
        "threadId": thread_id,
        "labelIds": labels or ["UNREAD", "Label_1"],
        "payload": {
            "mimeType": "multipart/alternative",
            "headers": headers,
            "parts": parts,
        },
    }


def test_parse_inbound_prefers_plain_and_strips_quotes_and_signature():
    tenant_id = uuid.uuid4()
    adapter = GmailAdapter(tenant_id)
    raw = _make_gmail_msg(
        msg_id="m1",
        thread_id="t99",
        plain=(
            "Hi team, I got charged twice today.\n\n"
            "-- \n"
            "Alice Smith\n"
            "CEO, Acme"
        ),
        html="<p>HTML fallback</p>",
    )
    ticket = adapter.parse_inbound(raw)
    assert ticket.source == "gmail"
    assert ticket.external_id == "m1"
    assert ticket.thread_ref == "t99"
    assert ticket.subject == "Help with billing"
    assert ticket.body == "Hi team, I got charged twice today."


def test_parse_inbound_strips_reply_quote_and_falls_back_to_html():
    tenant_id = uuid.uuid4()
    adapter = GmailAdapter(tenant_id)
    raw = _make_gmail_msg(
        msg_id="m2",
        thread_id="t99",
        html=(
            "<div><p>Here is my invoice number: INV-42.</p>"
            "<p>On Mon, Dec 1, 2026 at 10:00 AM Support wrote:</p>"
            "<blockquote>Please send your invoice number.</blockquote></div>"
        ),
    )
    ticket = adapter.parse_inbound(raw)
    assert ticket.body == "Here is my invoice number: INV-42."


def test_should_skip_self_sent_and_auto_responders():
    own = "support@acme.com"
    assert GmailAdapter.should_skip_message(_make_gmail_msg(labels=["SENT"]), own) == (True, "sent_label")
    assert GmailAdapter.should_skip_message(_make_gmail_msg(sender="Support <support@acme.com>"), own) == (True, "own_email")
    assert GmailAdapter.should_skip_message(_make_gmail_msg(sender="no-reply@vendor.com"), own) == (True, "noreply_sender")
    assert GmailAdapter.should_skip_message(
        _make_gmail_msg(extra_headers={"Auto-Submitted": "auto-replied"}), own
    ) == (True, "auto_submitted:auto-replied")
    assert GmailAdapter.should_skip_message(
        _make_gmail_msg(extra_headers={"Precedence": "bulk"}), own
    ) == (True, "precedence:bulk")
    assert GmailAdapter.should_skip_message(
        _make_gmail_msg(extra_headers={"X-Auto-Response-Suppress": "All"}), own
    ) == (True, "x_auto_response_suppress")
    assert GmailAdapter.should_skip_message(_make_gmail_msg(), own) == (False, None)


@pytest.mark.asyncio
async def test_poll_once_deduplicates_by_external_id():
    tenant_id = uuid.uuid4()
    seen_ids = set()

    messages = [
        _make_gmail_msg(msg_id="m1", thread_id="t1", plain="First ticket"),
        _make_gmail_msg(msg_id="m2", thread_id="t1", plain="Reply in same thread"),
        _make_gmail_msg(msg_id="m3", thread_id="t2", sender="noreply@example.com", plain="Auto reply"),
    ]

    async def fake_execute(_graph, ticket):
        assert ticket.safety_context["account"] == "support@acme.com"
        delivery = (ticket.safety_context["account"], ticket.provider_message_id)
        if delivery in seen_ids:
            return {"intake_safety": {"disposition": "duplicate"}}
        seen_ids.add(delivery)
        disposition = "ignored" if ticket.external_id == "m3" else "continue"
        return {"ticket_id": uuid.uuid4(), "intake_safety": {"disposition": disposition}}

    mock_integration = {"external_account_id": "support@acme.com", "metadata": {"label": "support"}}
    with (
        patch("integrations.gmail.poller.get_gmail_service", new=AsyncMock(return_value=(MagicMock(), mock_integration))),
        patch("integrations.gmail.poller.fetch_unread_messages", new=AsyncMock(return_value=messages)),
        patch("integrations.gmail.poller.ticket_exists", side_effect=AssertionError("Native mail uses transactional dedupe")),
        patch("integrations.gmail.poller.execute_normalized_ticket", side_effect=fake_execute),
    ):
        first = await poll_once(tenant_id, MagicMock())
        assert first == {"checked": 3, "ingested": 2, "skipped_duplicate": 0, "skipped_filtered": 1}

        # Second run with same unread messages creates zero duplicates
        second = await poll_once(tenant_id, MagicMock())
        assert second == {"checked": 3, "ingested": 0, "skipped_duplicate": 3, "skipped_filtered": 0}
