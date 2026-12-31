"""Verify a model-selected procedure candidate against deterministic evidence."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class CandidateCheck:
    accepted: bool
    reason: str


def verify_candidate(*, ticket_text: str, quote: str, category: str,
                     trigger_keywords: list[str], allowed_categories: list[str]) -> CandidateCheck:
    if not quote or quote not in ticket_text:
        return CandidateCheck(False, "quote not found in ticket")
    if category not in allowed_categories:
        return CandidateCheck(False, "category not allowed")
    text = ticket_text.casefold()
    for keyword in trigger_keywords:
        keyword = keyword.strip().casefold()
        if keyword and re.search(r"(?<!\w)" + re.escape(keyword) + r"(?!\w)", text):
            return CandidateCheck(True, "accepted")
    return CandidateCheck(False, "trigger keyword not found")
