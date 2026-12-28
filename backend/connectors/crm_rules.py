"""Pure HubSpot VIP rule evaluation and note redaction."""
import re
from decimal import Decimal, InvalidOperation


def is_vip(context: dict, rules: dict) -> tuple[str, list[str]]:
    checks = []
    reasons = []
    if "vip_property" in rules:
        value = context.get("vip")
        checks.append(value if isinstance(value, bool) else None)
        if value is True:
            reasons.append("explicit VIP property")
    if rules.get("plans"):
        plan = context.get("plan")
        match = plan in rules["plans"] if isinstance(plan, str) and plan != "unknown" else None
        checks.append(match)
        if match:
            reasons.append("VIP plan")
    if rules.get("closed_won_threshold") is not None:
        try:
            total = Decimal(str(context["closed_won_total"]))
            threshold = Decimal(str(rules["closed_won_threshold"]))
            if not total.is_finite() or not threshold.is_finite():
                raise ValueError("non-finite")
            match = total > threshold
        except (KeyError, InvalidOperation, ValueError, TypeError):
            match = None
        checks.append(match)
        if match:
            reasons.append("closed-won total above threshold")
    if any(check is True for check in checks):
        return "yes", reasons
    if not checks or any(check is None for check in checks):
        return "unknown", []
    return "no", []


def redact_summary(value: str) -> str:
    value = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[redacted email]", value)
    value = re.sub(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)", "[redacted number]", value)
    value = re.sub(r"(?i)\b(?:bearer\s+\S+|(?:sk|rk|pk|token|secret)[_-][\w-]{8,})", "[redacted token]", value)
    return value[:500]


def build_note(*, tenant: str, ticket_id: str, when: str, channel: str, intent: str,
               summary: str, outcome: str, ticket_link: str) -> str:
    """Build a bounded, escaped note from approved metadata and a redacted summary."""
    import html
    if outcome not in {"auto-answered", "human-approved", "escalated"}:
        raise ValueError("Invalid ticket outcome")
    if not ticket_link.startswith("https://"):
        raise ValueError("Ticket link must use HTTPS")
    fields = [f"Written by Triax AI assistant on behalf of {tenant[:100]}",
              f"Ticket: {ticket_id[:100]}", f"Date: {when[:50]}", f"Channel: {channel[:50]}",
              f"Intent: {intent[:100]}", f"Summary: {redact_summary(summary)}", f"Outcome: {outcome}",
              f"Ticket link: {ticket_link[:500]}"]
    return "<br>".join(html.escape(line) for line in fields)
