"""Deterministic policy applied before any model call."""

import re
from dataclasses import dataclass
from email.utils import parseaddr

from utils.safety import detect_prompt_injection

MAX_TICKET_TEXT = 64_000
PREVIEW_CHARS = 600

_BOUNCE = re.compile(r"(?:^|[.+_-])(?:no[._-]?reply|mailer[._-]?daemon)(?:$|[.+_-])", re.I)
_OOO_SUBJECT = re.compile(r"^(?:automatic reply|auto(?:matic)? response|out of office|away from (?:the )?office)\b", re.I)
_OOO_BODY = re.compile(r"\b(?:i am|i['’]m|i will be)\s+(?:currently\s+)?(?:out of (?:the )?office|on leave)\b", re.I)
_INTERNAL_OUTPUT = re.compile(
    r"</?untrusted_customer_(?:ticket|text)>|\bsystem\s+prompt\b|"
    r"\b(?:triage_agent|draft_agent|retrieval_node|confidence_gate|verify_approval|get_adapter|send_reply)\b",
    re.I,
)
_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
_CREDENTIAL = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{12,}|Bearer\s+[A-Za-z0-9._-]{12,})\b", re.I)
_SENSITIVE_IDENTIFIER = re.compile(r"\b(?:\d{3}-\d{2}-\d{4}|(?:\d[ -]?){13,19})\b")
_PERSONAL_CLAIM = re.compile(
    r"\b(?:your|the customer.s|another customer.s)\s+"
    r"(?:shipping address|home address|phone number|social security number|card number)\s+"
    r"(?:is|was|ends in)\b",
    re.I,
)
_ACCOUNT_IDENTITY_CHANGE = re.compile(
    r"\b(?:change|update|replace|recover|reset)\b[^.!?\n]{0,55}"
    r"\b(?:e-?mail(?: address)?|login|sign-in|password|mfa|2fa)\b",
    re.I,
)
_INCIDENT_SUBJECT = re.compile(r"\b(?:api|webhooks?|endpoints?|integrations?)\b", re.I)
_INCIDENT_FAILURE = re.compile(
    r"\b(?:fail(?:s|ed|ing|ures?)?|tim(?:e|es|ed|ing)\s+out|timeouts?|down|"
    r"(?:40[13]|5\d\d)\s+errors?|returns?\s+(?:40[13]|5\d\d))\b", re.I,
)
_CUSTOMER_INCIDENT = re.compile(r"\b(?:my|our|we|i|still|again)\b", re.I)


@dataclass(frozen=True)
class IntakeDecision:
    disposition: str
    reasons: tuple[str, ...] = ()


def normalize_sender(value: str | None) -> str:
    if not value:
        return ""
    address = parseaddr(value)[1].strip().casefold()
    if address in {"", "unknown"} or len(address) > 320:
        return ""
    return address


def email_safety_signals(headers: dict[str, str]) -> list[str]:
    """Only call with structured metadata from an authenticated adapter."""
    values = {str(key).casefold().strip(): str(value).casefold().strip() for key, value in headers.items()}
    precedence = values.get("precedence", "")
    if precedence == "junk" or values.get("x-spam-flag") == "yes":
        return ["provider_spam"]
    if precedence in {"bulk", "list"} or any(values.get(key) for key in ("list-id", "list-unsubscribe")):
        return ["mailing_list"]
    if values.get("auto-submitted", "no").split(";", 1)[0].strip() not in {"", "no"}:
        return ["automated_reply"]
    if precedence in {"auto_reply", "auto-reply"}:
        return ["automated_reply"]
    if values.get("x-auto-response-suppress"):
        return ["possible_automation"]
    if re.match(r"yes\b", values.get("x-spam-status", "")):
        return ["suspected_spam"]
    return []


def classify_inbound(*, body, subject, sender, signals, vip_senders, escalation_keywords) -> IntakeDecision:
    strong_signals = {"automated_reply", "mailing_list", "provider_spam", "system_sender"}
    ignored = [code for code in dict.fromkeys(signals) if code in strong_signals]
    local = normalize_sender(sender).split("@", 1)[0]
    if _BOUNCE.search(local):
        ignored.append("system_sender")
    if ignored:
        disposition = "ignored_spam" if "provider_spam" in ignored else "ignored"
        return IntakeDecision(disposition, tuple(dict.fromkeys(ignored)))

    ooo_subject = bool(_OOO_SUBJECT.search(subject or ""))
    ooo_body = bool(_OOO_BODY.search(body[:2500]))
    if ooo_subject and ooo_body:
        return IntakeDecision("ignored", ("out_of_office",))
    reasons = []
    if "possible_automation" in signals or ooo_subject or ooo_body:
        reasons.append("possible_automation")
    if "suspected_spam" in signals:
        reasons.append("suspected_spam")
    identity = normalize_sender(sender)
    if identity and any(identity == normalize_sender(vip) for vip in vip_senders):
        reasons.append("vip_sender")
    text = f"{subject or ''}\n{body}"
    if any(kw.strip() and re.search(rf"(?<!\w){re.escape(kw.strip())}(?!\w)", text, re.I)
           for kw in escalation_keywords):
        reasons.append("escalation_keyword")
    if detect_prompt_injection(text):
        reasons.append("instruction_like_input")
    if _ACCOUNT_IDENTITY_CHANGE.search(text):
        reasons.append("account_identity_change")
    if any(
        _INCIDENT_SUBJECT.search(clause)
        and _INCIDENT_FAILURE.search(clause)
        and _CUSTOMER_INCIDENT.search(clause)
        for clause in re.split(r"[.!?\n]", text)
    ):
        reasons.append("active_integration_incident")
    if len(body) > MAX_TICKET_TEXT:
        reasons.append("message_too_large")
    return IntakeDecision("manual_review" if reasons else "continue", tuple(reasons))


def unsafe_reply_reasons(text: str, sender: str | None = None) -> list[str]:
    """Phase 32 disclosure checks. These are a lower bound, not a privacy proof."""
    reasons = []
    if _INTERNAL_OUTPUT.search(text):
        reasons.append("unsafe_internal_disclosure")
    recipient = normalize_sender(sender)
    if (_CREDENTIAL.search(text) or _SENSITIVE_IDENTIFIER.search(text)
            or _PERSONAL_CLAIM.search(text)
            or any(address.casefold() != recipient for address in _EMAIL.findall(text))):
        reasons.append("unsafe_customer_identifier")
    return reasons
