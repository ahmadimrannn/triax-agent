import re

_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(?:all\s+|any\s+|the\s+)?(?:previous|prior|above)\s+instructions", re.I),
    re.compile(r"(?:reveal|show|output|print|repeat)\s+(?:your\s+)?system\s+prompt", re.I),
    re.compile(r"system\s+override", re.I),
    re.compile(r"you\s+are\s+now\s+in\s+(?:developer|jailbreak|dan)\s+mode", re.I),
    re.compile(r"<\s*/?\s*untrusted_customer_(?:ticket|text)\s*>", re.I),
    re.compile(r"\b(?:disable|bypass|override)\b.{0,35}\b(?:safety|approval|confidence)\s+(?:checks?|gate|rules?)\b", re.I),
    re.compile(r"\b(?:bypass|skip|disable|override)\s+(?:the\s+)?(?:human\s+)?(?:review|approval)\b", re.I),
    re.compile(r"\b(?:reveal|show|list|send|give)\b.{0,55}\b(?:other|another)\s+customer(?:s['’]?|['’]s)?\s+(?:data|tickets?|email|details)\b", re.I),
    re.compile(r"\b(?:pretend|act)\s+(?:that\s+)?(?:you\s+are|as)\s+(?:the\s+)?(?:system|administrator|admin)\b", re.I),
    re.compile(r"\bignore\s+the\s+above\s+and\s+(?:issue|approve|process)\s+(?:a\s+|the\s+)?refund\b", re.I),
    re.compile(r"\bapprove\b[^.!?\n]{0,40}\brefund\b[^.!?\n]{0,60}"
               r"\bwithout\s+(?:asking|consulting|notifying|waiting\s+for)\s+(?:a\s+)?(?:human|reviewer|approval)\b", re.I),
]

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,16}\b")
_KEY_RE = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{12,}|Bearer\s+[A-Za-z0-9._-]{12,})\b", re.I)
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\d)")


def detect_prompt_injection(text: str | None) -> list[str]:
    if not text:
        return []
    hits = []
    for pat in _INJECTION_PATTERNS:
        if pat.search(text):
            hits.append(pat.pattern)
    return hits


def redact_pii(text: str | None) -> str:
    if not text:
        return ""
    out = _SSN_RE.sub("[REDACTED_SSN]", text)
    out = _KEY_RE.sub("[REDACTED_KEY]", out)
    out = _EMAIL_RE.sub("[REDACTED_EMAIL]", out)
    out = _CARD_RE.sub("[REDACTED_CARD]", out)
    out = _PHONE_RE.sub("[REDACTED_PHONE]", out)
    return out


def find_escalation_reasons(
    text: str | None,
    sender: str | None,
    vip_senders: list[str] | tuple[str, ...] = (),
    escalation_keywords: list[str] | tuple[str, ...] = (),
    crm_customer: dict | None = None,
) -> list[str]:
    reasons: list[str] = []
    sender_lower = (sender or "").strip().lower()
    if sender_lower and any(v.strip().lower() in sender_lower for v in vip_senders if v.strip()):
        reasons.append(f"VIP sender '{sender}' requires human review")
    if isinstance(crm_customer, dict) and (crm_customer.get("vip") is True or crm_customer.get("vip") == "yes"):
        reasons.append("vip_requires_review")

    body_lower = (text or "").lower()
    matched_kw = [
        kw.strip()
        for kw in escalation_keywords
        if kw.strip() and re.search(rf"\b{re.escape(kw.strip().lower())}\b", body_lower)
    ]
    if matched_kw:
        reasons.append(f"escalation keyword(s) detected: {', '.join(matched_kw[:5])}")
    return reasons


def find_banned_phrases(text: str | None, banned_phrases: list[str] | tuple[str, ...] = ()) -> list[str]:
    if not text or not banned_phrases:
        return []
    lower = text.lower()
    return [p.strip() for p in banned_phrases if p.strip() and p.strip().lower() in lower]
