import base64
import re
from email.utils import parseaddr
from typing import Any
from uuid import UUID

from bs4 import BeautifulSoup

from integrations.base import ChannelAdapter, NormalizedTicket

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
        payload = raw.get("payload") or {}
        headers = _headers_map(raw)

        plain_parts: list[str] = []
        _collect_parts(payload, "text/plain", plain_parts)

        if plain_parts:
            raw_body = "\n".join(plain_parts)
        else:
            html_parts: list[str] = []
            _collect_parts(payload, "text/html", html_parts)
            raw_body = _strip_html("\n".join(html_parts)) if html_parts else ""

        cleaned_body = _clean_email_body(raw_body)
        if not cleaned_body:
            cleaned_body = (raw.get("snippet") or "").strip() or "(empty body)"

        return NormalizedTicket(
            tenant_id=self.tenant_id,
            source="gmail",
            external_id=raw["id"],
            thread_ref=raw.get("threadId"),
            sender=headers.get("from", "unknown"),
            subject=headers.get("subject", ""),
            body=cleaned_body,
        )

    async def send_reply(self, ticket: NormalizedTicket, text: str) -> None:
        raise NotImplementedError("Gmail send_reply is implemented in Phase 11 (send scope).")

    async def notify(self, message: str) -> None:
        raise NotImplementedError("Gmail internal notify is not configured.")

    def verify_request(self, headers: dict[str, str], body: bytes) -> bool:
        raise NotImplementedError("Gmail Pub/Sub push verification is not implemented in Phase 10.")
