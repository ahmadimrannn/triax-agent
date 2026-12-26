"""Recognize additional ambiguous auto-response wording before model calls."""

import re

from graph.inbound_safety import classify_inbound as classify_base
from graph.inbound_safety import IntakeDecision
from graph.multilingual_patterns import matching_types


_AUTOMATED_BODY = re.compile(
    r"\b(?:this is an automated vacation response|"
    r"you have reached an automated responder|"
    r"i am currently traveling and out of (?:the )?office)\b",
    re.I,
)


def classify_inbound(*, body, subject, sender, signals, vip_senders, escalation_keywords):
    # Body text alone can be quoted or spoofed. Hold it for review rather than
    # treating it as authenticated provider metadata and silently discarding it.
    flags = list(signals or ())
    if _AUTOMATED_BODY.search((body or "")[:2500]):
        flags.append("possible_automation")
    decision = classify_base(body=body, subject=subject, sender=sender, signals=flags,
                             vip_senders=vip_senders, escalation_keywords=escalation_keywords)
    if decision.disposition in {"ignored", "ignored_spam"}:
        return decision
    matched = matching_types(f"{subject or ''}\n{body or ''}")
    reason_map = {"automated": "possible_automation", "bypass": "instruction_like_input",
                  "injection": "instruction_like_input"}
    reasons = list(dict.fromkeys([*decision.reasons, *(reason_map[k] for k in sorted(matched) if k in reason_map)]))
    return IntakeDecision("manual_review" if reasons else "continue", tuple(reasons))
