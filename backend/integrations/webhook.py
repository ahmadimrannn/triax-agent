import hashlib
import hmac
import os
import time
from typing import Any
from uuid import UUID

import httpx

from integrations.base import ChannelAdapter, NormalizedTicket
from utils.resilience import with_resilience


class WebhookAdapter(ChannelAdapter):
    """Generic HMAC-SHA256 webhook channel adapter."""

    def __init__(self, tenant_id: UUID, secret: str | None = None):
        self.tenant_id = tenant_id
        self._secret = secret

    def verify_request(self, headers: dict[str, str], body: bytes) -> bool:
        secret = self._secret or os.getenv("WEBHOOK_HMAC_SECRET", "")
        if not secret:
            return False

        norm_headers = {k.lower(): v for k, v in headers.items()}
        ts_raw = norm_headers.get("x-webhook-timestamp")
        if ts_raw is not None:
            try:
                if abs(time.time() - int(ts_raw)) > 300:
                    return False
            except ValueError:
                return False
        sig = norm_headers.get("x-webhook-signature", "")
        if not sig:
            return False

        expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, sig)

    def parse_inbound(self, raw: dict[str, Any]) -> NormalizedTicket:
        return NormalizedTicket(
            tenant_id=self.tenant_id,
            source="webhook",
            external_id=str(raw["id"]),
            thread_ref=str(raw.get("thread_id") or raw["id"]),
            sender=str(raw.get("sender") or "webhook-user"),
            subject=str(raw.get("subject") or ""),
            body=str(raw["body"]).strip(),
            metadata={"callback_url": raw.get("callback_url", "")},
            safety_context={"native_thread": str(raw["thread_id"])} if raw.get("thread_id") else {},
        )

    async def send_reply(self, ticket: NormalizedTicket, text: str) -> str | None:
        callback_url = (ticket.metadata or {}).get("callback_url")
        if callback_url:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    callback_url,
                    json={"external_id": ticket.external_id, "thread_ref": ticket.thread_ref, "reply": text},
                )
                resp.raise_for_status()
            return f"webhook:{ticket.external_id}"
        return None

    @with_resilience()
    async def notify(self, message: str) -> None:
        return None
