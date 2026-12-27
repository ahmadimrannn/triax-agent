import asyncio
import base64
import logging
import os
import re
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import parseaddr
from typing import Any
from uuid import UUID

import resend
from bs4 import BeautifulSoup

from integrations.base import ChannelAdapter, NormalizedTicket
from integrations.gmail.auth import get_gmail_service
from utils.resilience import with_resilience

logger = logging.getLogger(__name__)

_QUOTE_HEADER_RE = re.compile(
    r"(?im)^(?:On .+ wrote:|----+Original Message----+|_{5,}|From:\s+.+\nSent:\s+.+)$"
)
_SIGNATURE_RE = re.compile(r"(?m)^--\s*$")


def _decode_b64url(data: str | None) -> str:
    if not data:
        return ""
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8", errors="replace")


def _headers_map(raw: dict[str, Any]) -> dict[str, str]:
    headers = (raw.get("payload") or {}).get("headers") or []
    return {
        (h.get("name") or "").strip().lower(): (h.get("value") or "").strip()
        for h in headers
        if h.get("name")
    }


def _collect_parts(part: dict[str, Any], mime_type: str, out: list[str]) -> None:
    if part.get("mimeType", "").lower() == mime_type:
        body_data = (part.get("body") or {}).get("data")
        if body_data:
            out.append(_decode_b64url(body_data))
    for child in part.get("parts") or []:
        _collect_parts(child, mime_type, out)


def _has_attachment_parts(part: dict[str, Any]) -> bool:
    if (part.get("filename") or "").strip():
        return True
    mime = (part.get("mimeType") or "").lower()
    if mime and not mime.startswith("text/") and not mime.startswith("multipart/"):
        return True
    return any(_has_attachment_parts(child) for child in (part.get("parts") or []))


def _strip_html(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()
    text = soup.get_text("\n")
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _clean_email_body(text: str) -> str:
    """Remove quoted reply blocks and standard email signatures."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    # Cut at standard signature delimiter (-- )
    sig_match = _SIGNATURE_RE.search(text)
    if sig_match:
        text = text[: sig_match.start()]

    # Cut at reply quote header ("On ... wrote:", "-----Original Message-----", etc.)
    quote_match = _QUOTE_HEADER_RE.search(text)
    if quote_match:
        text = text[: quote_match.start()]

    # Remove any remaining '>' quoted lines
    cleaned_lines = [
        line for line in text.splitlines()
        if not line.lstrip().startswith(">")
    ]
    return "\n".join(cleaned_lines).strip()


class GmailAdapter(ChannelAdapter):
    """ChannelAdapter implementation for Gmail messages."""

    def __init__(self, tenant_id: UUID):
        self.tenant_id = tenant_id

    @staticmethod
    def should_skip_message(raw: dict[str, Any], own_email: str | None = None) -> tuple[bool, str | None]:
        """
        Skip own sent mail and auto-responders so the system cannot loop on itself.
        """
        label_ids = set(raw.get("labelIds") or [])
        if "SENT" in label_ids:
            return True, "sent_label"

        headers = _headers_map(raw)
        _, sender_addr = parseaddr(headers.get("from", ""))
        sender_lower = sender_addr.lower()

        if own_email and sender_lower == own_email.strip().lower():
            return True, "own_email"

        if any(token in sender_lower for token in ("no-reply", "noreply", "mailer-daemon")):
            return True, "noreply_sender"

        auto_submitted = headers.get("auto-submitted", "").lower()
        if auto_submitted and auto_submitted != "no":
            return True, f"auto_submitted:{auto_submitted}"

        precedence = headers.get("precedence", "").lower()
        if precedence in {"bulk", "junk", "list", "auto_reply"}:
            return True, f"precedence:{precedence}"

        if "x-auto-response-suppress" in headers:
            return True, "x_auto_response_suppress"

        return False, None

    def parse_inbound(self, raw: dict[str, Any]) -> NormalizedTicket:
        from dataclasses import asdict, replace
        from identity.channel_facts import gmail_facts

        payload = raw.get("payload") or {}
        headers = _headers_map(raw)
        identity = gmail_facts(payload.get("headers") or [])
        # Require an operator to validate Gmail header provenance first.
        if os.getenv("TRIAX_TRUST_GMAIL_AUTH_RESULTS") != "1":
            identity = replace(identity, proof_source=None)

        plain_parts: list[str] = []
        _collect_parts(payload, "text/plain", plain_parts)

        if plain_parts:
            raw_body = "\n".join(plain_parts)
        else:
            html_parts: list[str] = []
            _collect_parts(payload, "text/html", html_parts)
            raw_body = _strip_html("\n".join(html_parts)) if html_parts else ""

        cleaned_body = _clean_email_body(raw_body)
        has_attachments = _has_attachment_parts(payload)
        if not cleaned_body:
            if has_attachments:
                cleaned_body = "[Customer sent an attachment with no text]"
            else:
                cleaned_body = (raw.get("snippet") or "").strip() or "(empty body)"

        from graph.inbound_safety import email_safety_signals

        flags = email_safety_signals(headers)
        skipped, reason = self.should_skip_message(raw, raw.get("_triax_gmail_own_email"))
        own = reason in {"sent_label", "own_email"}
        system = own or (
            skipped and (reason == "noreply_sender" or (reason or "").startswith("auto_submitted:"))
        ) or (payload.get("mimeType") or "").lower() == "multipart/report"
        if own or (system and not flags):
            flags.append("system_sender")
        if "SPAM" in (raw.get("labelIds") or []):
            flags.append("provider_spam")
        try:
            provider_timestamp = datetime.fromtimestamp(int(raw["internalDate"]) / 1000, timezone.utc)
        except (KeyError, ValueError, OverflowError, OSError, TypeError):
            provider_timestamp = None
        return NormalizedTicket(
            tenant_id=self.tenant_id,
            source="gmail",
            external_id=raw["id"],
            thread_ref=raw.get("threadId"),
            external_thread_id=raw.get("threadId"),
            provider_message_id=raw["id"],
            provider_timestamp=provider_timestamp,
            sender_role="system" if system else "customer",
            message_direction="outbound" if own else "inbound",
            sender=headers.get("from", "unknown"),
            subject=headers.get("subject", ""),
            body=cleaned_body,
            has_attachments=has_attachments,
            metadata={
                "message_id_header": headers.get("message-id", ""),
                "references_header": headers.get("references", ""),
                "mailbox_sender": raw.get("_triax_gmail_own_email"),
            },
            safety_context={
                "native_thread": raw.get("threadId"), "flags": flags,
                "account": raw.get("_triax_gmail_account"),
                "identity_facts": asdict(identity),
                **({"excluded_reason": reason} if own else {}),
            },
        )

    async def send_reply(self, ticket: NormalizedTicket, text: str) -> str | None:
        """Send a threaded reply via Gmail API (threadId, In-Reply-To, References, Re: subject)."""
        service, integration = await get_gmail_service(self.tenant_id)
        account = ticket.safety_context.get("account")
        if account and account != str(integration.get("id") or integration.get("external_account_id") or ""):
            raise RuntimeError("The registered Gmail mailbox changed after intake.")

        msg = EmailMessage()
        msg["To"] = ticket.sender
        msg["Auto-Submitted"] = "auto-replied"
        subj = (ticket.subject or "").strip()
        if subj and not subj.lower().startswith("re:"):
            msg["Subject"] = f"Re: {subj}"
        elif subj:
            msg["Subject"] = subj
        else:
            msg["Subject"] = "Re: Your support request"

        msg_id_header = (ticket.metadata or {}).get("message_id_header", "").strip()
        refs_header = (ticket.metadata or {}).get("references_header", "").strip()
        if msg_id_header:
            msg["In-Reply-To"] = msg_id_header
            msg["References"] = f"{refs_header} {msg_id_header}".strip() if refs_header else msg_id_header

        msg.set_content(text)
        raw_b64 = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")

        body: dict[str, Any] = {"raw": raw_b64}
        if ticket.thread_ref:
            body["threadId"] = ticket.thread_ref

        sent = await asyncio.to_thread(
            service.users().messages().send(userId="me", body=body).execute
        )
        return sent.get("id")

    @with_resilience()
    async def notify(self, message: str) -> None:
        """Send an internal reviewer approval email via Resend (never via customer send_reply)."""
        api_key = os.getenv("RESEND_API_KEY")
        reviewer_email = os.getenv("REVIEWER_EMAIL")
        from_email = os.getenv("RESEND_FROM_EMAIL", "Triax Review <onboarding@resend.dev>")

        if not api_key or not reviewer_email:
            logger.info("Approval notification (email not configured): %s", message)
            return

        resend.api_key = api_key
        await asyncio.to_thread(
            resend.Emails.send,
            {
                "from": from_email,
                "to": [reviewer_email],
                "subject": "[Triax] Draft held for human approval",
                "text": message,
            },
        )

    def verify_request(self, headers: dict[str, str], body: bytes) -> bool:
        return False
