import hashlib
import re
from typing import Any

_GREETING_RE = re.compile(
    r"^\s*(?:hi|hello|hey|dear)\b[^\n]*[,!:]?\s*\n+",
    re.IGNORECASE,
)
_SIGNOFF_RE = re.compile(
    r"\n+\s*(?:best(?:\s+regards)?|warm\s+regards|regards|thanks|thank\s+you|sincerely|cheers)\b[^\n]*[\s\S]*$",
    re.IGNORECASE,
)

DEFAULT_REJECTED_LINE = "We are looking into {summary} and a team member will follow up with you directly."


def strip_greeting_and_signoff(text: str) -> str:
    """Remove common leading greetings and trailing sign-offs from a per-issue draft."""
    cleaned = (text or "").strip()
    if not cleaned:
        return ""
    cleaned = _GREETING_RE.sub("", cleaned, count=1).strip()
    cleaned = _SIGNOFF_RE.sub("", cleaned).strip()
    return cleaned


def message_fingerprint(text: str | None) -> str:
    """SHA-256 hex digest of an assembled customer reply."""
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def assemble_ticket_reply(
    issues: list[dict[str, Any]],
    proposals_by_issue: dict[str, dict[str, Any]],
    decisions_by_issue: dict[str, dict[str, Any]],
    tenant_config: dict[str, Any] | None = None,
) -> tuple[str | None, str]:
    """
    Assemble one customer reply from per-issue decisions without any LLM call.
    Returns (final_message, target_ticket_status):
      - All rejected -> (None, 'needs_human_reply')
      - Mixed        -> (message, 'partially_resolved')
      - All approved -> (message, 'resolved')
    """
    cfg = tenant_config or {}
    greeting = (cfg.get("greeting") or "Hi there,").strip()
    sign_off = (cfg.get("sign_off") or "Best regards,\nSupport Team").strip()
    rejected_tpl = (cfg.get("rejected_issue_line") or DEFAULT_REJECTED_LINE).strip()

    sections: list[str] = []
    any_approved = False
    any_rejected = False

    for idx, issue in enumerate(issues):
        issue_id = str(issue.get("issue_id", idx))
        dec = decisions_by_issue.get(issue_id)
        if not dec:
            continue

        if dec.get("decision") == "approved":
            any_approved = True
            prop = proposals_by_issue.get(issue_id) or {}
            raw_text = (dec.get("edited_text") or prop.get("draft_text") or "").strip()
            body = strip_greeting_and_signoff(raw_text)
            if body:
                sections.append(body)
        elif dec.get("decision") == "rejected":
            any_rejected = True
            summary = (issue.get("summary") or issue.get("category") or "this issue").strip()
            sections.append(rejected_tpl.format(summary=summary))

    if not any_approved:
        return None, "needs_human_reply"

    parts = [greeting, *sections, sign_off]
    final_message = "\n\n".join(p for p in parts if p)
    target_status = "partially_resolved" if any_rejected else "resolved"
    return final_message, target_status
