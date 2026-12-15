import asyncio
import hashlib
import hmac
import os
import time
from typing import Any
from uuid import UUID

import resend
from bs4 import BeautifulSoup

from integrations.base import ChannelAdapter, NormalizedTicket
from utils.resilience import with_resilience


class EmailForwardAdapter(ChannelAdapter):
    """
    Inbound email-forwarding adapter (avoids Google's restricted gmail.readonly CASA audit).
    Limit: outbound replies are sent via Resend from the verified forwarding domain with
    In-Reply-To / References headers, not directly from the tenant's Gmail Sent folder.
    """

    def __init__(self, tenant_id: UUID, webhook_secret: str | None = None):
        self.tenant_id = tenant_id
        self._webhook_secret = webhook_secret

    def verify_request(self, headers: dict[str, str], body: bytes) -> bool:
        secret = self._webhook_secret or os.getenv("EMAIL_FORWARD_WEBHOOK_SECRET", "")
        if not secret:
            return False
        norm = {k.lower(): v for k, v in headers.items()}
        ts_raw = norm.get("x-email-timestamp")
        if ts_raw is not None:
            try:
                if abs(time.time() - int(ts_raw)) > 300:
                    return False
            except ValueError:
                return False
        sig = norm.get("x-email-signature", "")
        if not sig.startswith("sha256="):
            return False
        expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, sig)

    def parse_inbound(self, raw: dict[str, Any]) -> NormalizedTicket:
        text_body = (raw.get("TextBody") or raw.get("text") or "").strip()
        if not text_body and (raw.get("HtmlBody") or raw.get("html")):
            soup = BeautifulSoup(raw.get("HtmlBody") or raw.get("html") or "", "html.parser")
            text_body = soup.get_text("\n").strip()

        attachments = raw.get("Attachments") or raw.get("attachments") or []
        has_attachments = bool(attachments)
        if not text_body and has_attachments:
            text_body = "[Customer sent an attachment with no text]"

        msg_id = str(raw.get("MessageID") or raw.get("message_id") or raw.get("id") or "")
        return NormalizedTicket(
            tenant_id=self.tenant_id,
            source="email_forward",
            external_id=msg_id,
            thread_ref=str(raw.get("InReplyTo") or raw.get("thread_id") or msg_id),
            sender=str(raw.get("From") or raw.get("from") or "unknown"),
            subject=str(raw.get("Subject") or raw.get("subject") or ""),
            body=text_body or "(empty body)",
            has_attachments=has_attachments,
            metadata={
                "message_id_header": msg_id,
                "references_header": str(raw.get("References") or ""),
                "reply_to": str(raw.get("ReplyTo") or ""),
            },
        )

    @with_resilience()
    async def send_reply(self, ticket: NormalizedTicket, text: str) -> str | None:
        api_key = os.getenv("RESEND_API_KEY", "")
        from_email = os.getenv("RESEND_FROM_EMAIL", "Triax Support <support@triax.app>")
        if not api_key:
            raise RuntimeError("RESEND_API_KEY is not configured.")
        resend.api_key = api_key
        subj = ticket.subject.strip()
        reply_subj = subj if subj.lower().startswith("re:") else (f"Re: {subj}" if subj else "Re: Your support request")
        headers = {}
        msg_id_hdr = (ticket.metadata or {}).get("message_id_header", "")
        if msg_id_hdr:
            headers["In-Reply-To"] = msg_id_hdr
            headers["References"] = msg_id_hdr

        resp = await asyncio.to_thread(
            resend.Emails.send,
            {
                "from": from_email,
                "to": [ticket.sender],
                "subject": reply_subj,
                "text": text,
                "headers": headers,
            },
        )
        return (resp or {}).get("id") if isinstance(resp, dict) else getattr(resp, "id", None)

    @with_resilience()
    async def notify(self, message: str) -> None:
        return None
