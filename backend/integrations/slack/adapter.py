import hashlib
import hmac
import json
import os
import time
from typing import Any
from uuid import UUID

import httpx

from integrations.base import ChannelAdapter, NormalizedTicket
from tools.database.integrations import get_integration
from utils.resilience import with_resilience

SLACK_POST_MESSAGE_URL = "https://slack.com/api/chat.postMessage"
SLACK_UPDATE_MESSAGE_URL = "https://slack.com/api/chat.update"
MAX_TIMESTAMP_AGE_SECONDS = 300


class SlackAdapter(ChannelAdapter):
    """ChannelAdapter implementation for Slack Events API + Web API."""

    def __init__(
        self,
        tenant_id: UUID,
        signing_secret: str | None = None,
        bot_token: str | None = None,
        review_channel_id: str | None = None,
    ):
        self.tenant_id = tenant_id
        self._signing_secret = signing_secret
        self._bot_token = bot_token
        self._review_channel_id = review_channel_id

    async def _resolve_config(self) -> tuple[str, str]:
        """Return (bot_token, review_channel_id) from integrations table or env vars."""
        bot_token = self._bot_token
        review_channel = self._review_channel_id

        if not bot_token or not review_channel:
            integration = await get_integration(self.tenant_id, "slack")
            if integration:
                creds = integration.get("credentials") or {}
                meta = integration.get("metadata") or {}
                bot_token = bot_token or creds.get("bot_token") or creds.get("token")
                review_channel = review_channel or meta.get("review_channel_id")

        bot_token = bot_token or os.getenv("SLACK_BOT_TOKEN", "")
        review_channel = review_channel or os.getenv("SLACK_REVIEW_CHANNEL_ID", "")
        return bot_token, review_channel

    def verify_request(self, headers: dict[str, str], body: bytes) -> bool:
        """
        Verify Slack request signature (v0=HMAC_SHA256) and reject timestamps > 5 minutes old.
        """
        secret = self._signing_secret or os.getenv("SLACK_SIGNING_SECRET", "")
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

        basestring = f"v0:{ts}:{body.decode('utf-8', errors='replace')}".encode("utf-8")
        expected = "v0=" + hmac.new(secret.encode("utf-8"), basestring, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, sig)

    @staticmethod
    def should_skip_event(
        raw: dict[str, Any],
        support_channel_id: str | None = None,
        bot_user_id: str | None = None,
    ) -> tuple[bool, str | None]:
        """Ignore bot's own messages, non-message events, and messages outside the support channel."""
        event = raw.get("event") if "event" in raw else raw
        if not isinstance(event, dict):
            return True, "invalid_event"

        if event.get("type") != "message":
            return True, f"event_type:{event.get('type')}"

        if event.get("bot_id") or event.get("subtype") == "bot_message":
            return True, "bot_message"

        if bot_user_id and event.get("user") == bot_user_id:
            return True, "own_bot_user"

        if support_channel_id and event.get("channel") != support_channel_id:
            return True, "other_channel"

        has_files = bool(event.get("files"))
        if not (event.get("text") or "").strip() and not has_files:
            return True, "empty_text"

        return False, None

    def parse_inbound(self, raw: dict[str, Any]) -> NormalizedTicket:
        event = raw.get("event") if "event" in raw else raw
        external_id = str(raw.get("event_id") or event["ts"])
        thread_ref = str(event.get("thread_ts") or event["ts"])
        has_attachments = bool(event.get("files"))
        text_body = (event.get("text") or "").strip()
        if not text_body and has_attachments:
            text_body = "[Customer sent an attachment with no text]"
        elif has_attachments:
            text_body = f"{text_body}\n\n[Note: Customer included {len(event.get('files') or [])} attachment(s)]"

        return NormalizedTicket(
            tenant_id=self.tenant_id,
            source="slack",
            external_id=external_id,
            thread_ref=thread_ref,
            sender=str(event.get("user") or "unknown"),
            subject="",
            body=text_body,
            has_attachments=has_attachments,
            metadata={"channel_id": str(event.get("channel") or "")},
        )

    @with_resilience()
    async def send_reply(self, ticket: NormalizedTicket, text: str) -> str | None:
        """Post an auto-approved reply into the original Slack thread."""
        bot_token, _ = await self._resolve_config()
        if not bot_token:
            raise RuntimeError("SLACK_BOT_TOKEN is not configured.")

        channel_id = (ticket.metadata or {}).get("channel_id") or os.getenv("SLACK_SUPPORT_CHANNEL_ID", "")
        if not channel_id:
            raise RuntimeError("Slack channel_id is missing on ticket metadata.")

        payload: dict[str, Any] = {
            "channel": channel_id,
            "text": text,
        }
        if ticket.thread_ref:
            payload["thread_ts"] = ticket.thread_ref

        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                SLACK_POST_MESSAGE_URL,
                headers={"Authorization": f"Bearer {bot_token}"},
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()

        if not data.get("ok"):
            raise RuntimeError(f"Slack chat.postMessage failed: {data.get('error')}")
        return data.get("ts")

    @with_resilience()
    async def notify(self, message: str) -> None:
        """
        Post a held-draft notification to the Slack review channel.
        If `message` is a JSON payload with `_slack_review: True`, renders Block Kit
        Approve/Reject buttons; otherwise posts plain text.
        """
        bot_token, review_channel = await self._resolve_config()
        if not bot_token or not review_channel:
            raise RuntimeError("SLACK_BOT_TOKEN or SLACK_REVIEW_CHANNEL_ID is not configured.")

        payload: dict[str, Any] = {"channel": review_channel, "text": message}
        try:
            parsed = json.loads(message)
            if isinstance(parsed, dict) and parsed.get("_slack_review"):
                btn_value = json.dumps({
                    "ticket_id": parsed["ticket_id"],
                    "thread_id": parsed.get("thread_id", ""),
                    "draft_hash": parsed.get("draft_hash", ""),
                })
                payload["text"] = parsed["fallback_text"]
                payload["blocks"] = [
                    {"type": "section", "text": {"type": "mrkdwn", "text": parsed["markdown_text"]}},
                    {
                        "type": "actions",
                        "elements": [
                            {
                                "type": "button",
                                "text": {"type": "plain_text", "text": "Approve"},
                                "style": "primary",
                                "action_id": "approve_proposal",
                                "value": btn_value,
                            },
                            {
                                "type": "button",
                                "text": {"type": "plain_text", "text": "Reject"},
                                "style": "danger",
                                "action_id": "reject_proposal",
                                "value": btn_value,
                            },
                        ],
                    },
                ]
        except (ValueError, TypeError):
            pass

        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                SLACK_POST_MESSAGE_URL,
                headers={"Authorization": f"Bearer {bot_token}"},
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()

        if not data.get("ok"):
            raise RuntimeError(f"Slack notify failed: {data.get('error')}")

    @with_resilience()
    async def update_review_message(self, channel_id: str, message_ts: str, text: str) -> None:
        """Update a Slack review message after Approve/Reject to remove buttons and show who decided."""
        bot_token, _ = await self._resolve_config()
        if not bot_token:
            raise RuntimeError("SLACK_BOT_TOKEN is not configured.")

        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                SLACK_UPDATE_MESSAGE_URL,
                headers={"Authorization": f"Bearer {bot_token}"},
                json={
                    "channel": channel_id,
                    "ts": message_ts,
                    "text": text,
                    "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text": text}}],
                },
            )
            resp.raise_for_status()
            data = resp.json()

        if not data.get("ok"):
            raise RuntimeError(f"Slack chat.update failed: {data.get('error')}")
