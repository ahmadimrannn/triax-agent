"""Slack channel adapter. Slack Web API calls go through integrations.slack.client."""

import hashlib
import hmac
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from config.slack_config import get_dashboard_url, get_signing_secret
from integrations.base import ChannelAdapter, NormalizedTicket
from integrations.slack.client import get_slack_client
from integrations.slack.review_message import build_review_message_blocks as _build_review_message_blocks

logger = logging.getLogger(__name__)

MAX_TIMESTAMP_AGE_SECONDS = 300


def verify_slack_signature(headers: dict[str, str], body: bytes, signing_secret: str | None = None) -> bool:
    """Verify Slack's v0 HMAC-SHA256 signature and reject timestamps older than 5 minutes."""
    secret = signing_secret or get_signing_secret() or os.getenv("SLACK_SIGNING_SECRET", "")
    if not secret:
        return False

    norm_headers = {k.lower(): v for k, v in headers.items()}
    ts_str = norm_headers.get("x-slack-request-timestamp", "")
    sig = norm_headers.get("x-slack-signature", "")
    if not ts_str or not sig:
        return False

    try:
        ts = int(ts_str)
    except ValueError:
        return False

    if abs(time.time() - ts) > MAX_TIMESTAMP_AGE_SECONDS:
        return False

    basestring = b"v0:" + str(ts).encode("ascii") + b":" + body
    expected = "v0=" + hmac.new(secret.encode("utf-8"), basestring, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)


class SlackAdapter(ChannelAdapter):
    """ChannelAdapter implementation for Slack Events API + Web API."""

    def __init__(
        self,
        tenant_id: UUID,
        signing_secret: str | None = None,
        integration_id: UUID | None = None,
    ):
        self.tenant_id = tenant_id
        self._signing_secret = signing_secret
        self._integration_id = integration_id

    def verify_request(self, headers: dict[str, str], body: bytes) -> bool:
        return verify_slack_signature(headers, body, self._signing_secret)

    @staticmethod
    def should_skip_event(
        raw: dict[str, Any],
        support_channel_id: str | None = None,
        bot_user_id: str | None = None,
        review_channel_id: str | None = None,
        allow_thread_replies: bool = False,
    ) -> tuple[bool, str | None]:
        """
        Apply the D6 filters: top-level human messages only, no bot/subtype/thread/DM/review-channel messages.
        """
        event = raw.get("event") if "event" in raw else raw
        if not isinstance(event, dict):
            return True, "invalid_event"

        if event.get("type") != "message":
            return True, f"event_type:{event.get('type')}"

        if event.get("bot_id") or event.get("subtype"):
            return True, "bot_or_subtype"

        if bot_user_id and event.get("user") == bot_user_id:
            return True, "own_bot_user"

        if event.get("channel_type") in {"im", "mpim"}:
            return True, "direct_message"

        thread_ts = event.get("thread_ts")
        ts = event.get("ts")
        if thread_ts and thread_ts != ts and not allow_thread_replies:
            return True, "thread_reply"

        if support_channel_id and event.get("channel") != support_channel_id:
            return True, "other_channel"

        if review_channel_id and event.get("channel") == review_channel_id:
            return True, "review_channel"

        has_files = bool(event.get("files"))
        if not (event.get("text") or "").strip() and not has_files:
            return True, "empty_text"

        return False, None

    def parse_inbound(self, raw: dict[str, Any]) -> NormalizedTicket:
        event = raw.get("event") if "event" in raw else raw
        external_id = str(raw.get("event_id") or event["ts"])
        thread_ref = str(event.get("thread_ts") or event.get("ts") or "")
        has_attachments = bool(event.get("files"))
        text_body = (event.get("text") or "").strip()
        if not text_body and has_attachments:
            text_body = "[Customer sent an attachment with no text]"
        elif has_attachments:
            text_body = f"{text_body}\n\n[Note: Customer included {len(event.get('files') or [])} attachment(s)]"

        channel_id = str(event.get("channel") or "")
        return NormalizedTicket(
            tenant_id=self.tenant_id,
            source="slack",
            external_id=external_id,
            thread_ref=thread_ref,
            sender=str(event.get("user") or "unknown"),
            subject="",
            body=text_body,
            has_attachments=has_attachments,
            metadata={"channel_id": channel_id},
            source_integration_id=self._integration_id,
            external_thread_id=thread_ref or None,
            source_meta={"channel_id": channel_id},
            safety_context={"native_thread": f"{channel_id}:{thread_ref}"}
            if channel_id and thread_ref else {},
        )

    def build_ticket_from_job(
        self,
        *,
        integration_id: UUID,
        tenant_id: UUID,
        channel_id: str,
        ts: str,
        slack_user_id: str,
        text: str,
        sender_display_name: str,
        channel_name: str,
        source_resource_id: UUID | None = None,
        safety_flags: list[str] | None = None,
        thread_ts: str | None = None,
        event_ts: str | None = None,
        excluded_reason: str | None = None,
        internal_author: bool = False,
    ) -> NormalizedTicket:
        """Build the Slack NormalizedTicket for a worker `slack_message` job."""
        external_ticket_id = f"{channel_id}:{ts}"
        root_ts = thread_ts or ts
        delivery_ts = event_ts or ts
        try:
            provider_timestamp = datetime.fromtimestamp(float(delivery_ts), timezone.utc)
        except (ValueError, OverflowError, OSError):
            provider_timestamp = None
        return NormalizedTicket(
            tenant_id=tenant_id,
            source="slack",
            external_id=external_ticket_id,
            external_ticket_id=external_ticket_id,
            external_thread_id=root_ts,
            thread_ref=root_ts,
            provider_message_id=delivery_ts,
            provider_timestamp=provider_timestamp,
            sender=sender_display_name or slack_user_id or "unknown",
            subject="",
            body=text or "(empty message)",
            has_attachments=False,
            safety_context={
                "native_thread": f"{channel_id}:{root_ts}", "flags": safety_flags or [],
                "sender_id": slack_user_id,
                "slack_thread_reply": root_ts != ts,
                "slack_internal_author": internal_author,
                "excluded_reason": excluded_reason,
            },
            metadata={"channel_id": channel_id, "thread_ts": root_ts, "slack_user_id": slack_user_id},
            source_integration_id=integration_id,
            source_resource_id=source_resource_id,
            source_meta={
                "channel_id": channel_id,
                "channel_name": channel_name or channel_id,
                "slack_user_id": slack_user_id,
                "ts": ts,
            },
        )

    async def send_reply(self, ticket: NormalizedTicket, text: str) -> str | None:
        """Post a reply into the original Slack thread (thread_ts = original message ts)."""
        integration_id = ticket.source_integration_id or self._integration_id
        if integration_id is None:
            raise RuntimeError("Slack integration_id is missing on the ticket.")

        channel_id = (
            (ticket.source_meta or {}).get("channel_id")
            or (ticket.metadata or {}).get("channel_id")
        )
        if not channel_id:
            raise RuntimeError("Slack channel_id is missing on ticket metadata.")

        thread_ts = ticket.external_thread_id or ticket.thread_ref
        client = get_slack_client()
        return await client.post_message(
            integration_id=integration_id,
            channel=str(channel_id),
            text=text,
            thread_ts=str(thread_ts) if thread_ts else None,
        )

    async def post_review_request(self, state: dict[str, Any], review_channel_id: str) -> dict[str, Any]:
        """Post the per-issue Block Kit review message to the tenant's review channel only."""
        integration_id = state.get("source_integration_id") or self._integration_id
        if integration_id is None:
            raise RuntimeError("Slack integration_id is missing while posting review request.")

        ticket_meta = state.get("ticket_meta") or {}
        source_meta = state.get("source_meta") or {}
        source_channel = (
            source_meta.get("channel_id")
            or ticket_meta.get("channel_id")
        )
        if source_channel and str(review_channel_id) == str(source_channel):
            raise RuntimeError("Refusing to post a review message to the ticket's source channel.")

        blocks, fallback_text = _build_review_message_blocks(state)

        client = get_slack_client()
        message_ts = await client.post_message(
            integration_id=integration_id,
            channel=review_channel_id,
            text=fallback_text,
            blocks=blocks,
        )
        return {"channel_id": review_channel_id, "message_ts": message_ts}

    async def notify(self, message: str) -> None:
        raise NotImplementedError("Slack notifications go through post_review_request.")

    async def update_review_message(self, channel_id: str, message_ts: str, text: str) -> None:
        if self._integration_id is None:
            raise RuntimeError("Slack integration_id is required to update a review message.")
        await get_slack_client().update_message(
            integration_id=self._integration_id,
            channel=channel_id,
            message_ts=message_ts,
            text=text,
            blocks=[{"type": "section", "text": {"type": "mrkdwn", "text": text}}],
        )


# Capture mode substitutes outbound adapters. Ingress still uses real normalization.
SlackInboundAdapter = SlackAdapter
