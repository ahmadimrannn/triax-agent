from graph.body_formality import address_clause_if_needed
import hashlib
import re
import unicodedata
from email.utils import parseaddr
from typing import Any
from graph.style_checks import style_violations
from graph.localized_templates import templates_for
from graph.multilingual_patterns import PATTERNS, normalize
from utils.commitment_guard import unsupported_commitments

_GREETING_RE = re.compile(
    r"^\s*(?:hi|hello|hey|dear)\b[^\n]*[,!:]?\s*\n+",
    re.IGNORECASE,
)
_SIGNOFF_RE = re.compile(
    r"\n+\s*(?:best(?:\s+regards)?|warm\s+regards|regards|thanks|thank\s+you|sincerely|cheers)\b[^\n]*[\s\S]*$",
    re.IGNORECASE,
)

DEFAULT_REJECTED_LINE = "We are looking into {summary} and a team member will follow up with you directly."


def retrieved_evidence(state: dict) -> str:
    return "\n".join(str(chunk.get("chunk_text") or "")
                     for chunks in (state.get("retrieved_results") or {}).values()
                     for chunk in chunks or [])


def customer_name(sender: str | None) -> str | None:
    if not sender or any(unicodedata.category(char).startswith("C") for char in sender):
        return None
    display, _address = parseaddr(sender)
    name = display if "@" in sender else sender
    name = " ".join((name or "").split())
    if not name or len(name) > 64 or any(
        unicodedata.category(char)[0] not in {"L", "M"} and char not in " '-."
        for char in name
    ):
        return None
    return name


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


def commitment_reasons(reply: str, language: str, cfg: dict[str, Any], evidence: str = "") -> list[str]:
    style = (cfg.get("language_styles") or {}).get(language) or {}
    exempt = {line.strip() for line in style.get("required_lines", []) if line.strip()}
    checked = "\n".join(line for line in reply.splitlines() if line.strip() not in exempt)
    if unsupported_commitments(checked, evidence):
        return ["unsupported_commitment"]
    phrases = PATTERNS["languages"].get(language, {}).get("commitment", [])
    normalized_evidence = normalize(evidence)
    for sentence in re.split(r"(?<=[.!?۔؟])\s+|\n+", checked):
        normalized = normalize(sentence)
        if normalized and any(normalize(phrase) in normalized for phrase in phrases) and normalized not in normalized_evidence:
            return ["unsupported_commitment"]
    return []


def validate_assembled_reply(reply: str, language: str | None, cfg: dict[str, Any], evidence: str = "",
                             name: str | None = None) -> list[str]:
    if language not in {"en", "es", "hi", "ur", "roman_ur"}:
        return ["language_unsure"]
    styles = cfg.get("language_styles") or {}
    if language != "en" or styles:
        style = styles.get(language) or {}
        greeting = (style.get("greeting_no_name") or "").strip()
        sign_off = (style.get("sign_off_no_name") or "").strip()
        if name:
            named_greeting = (style.get("greeting") or "").replace("{name}", name).strip()
            named_sign_off = (style.get("sign_off") or "").replace("{name}", name).strip()
            if named_greeting and reply.startswith(named_greeting):
                greeting = named_greeting
            if named_sign_off and reply.rstrip().endswith(named_sign_off):
                sign_off = named_sign_off
    else:
        greeting = (cfg.get("greeting") or "Hi there,").strip()
        sign_off = (cfg.get("sign_off") or "Best regards,\nSupport Team").strip()
    body = reply
    if greeting and body.startswith(greeting):
        body = body[len(greeting):]
    if sign_off and body.rstrip().endswith(sign_off):
        body = body.rstrip()[:-len(sign_off)]
    return (style_violations(reply, language, cfg, greeting=greeting, sign_off=sign_off, body=body)
            + commitment_reasons(reply, language, cfg, evidence))


def assemble_ticket_reply(
    issues: list[dict[str, Any]],
    proposals_by_issue: dict[str, dict[str, Any]],
    decisions_by_issue: dict[str, dict[str, Any]],
    tenant_config: dict[str, Any] | None = None,
    *,
    language: str | None = None,
    violations: list[str] | None = None,
    preassembled_reply: str | None = None,
    fingerprints: list[str] | None = None,
    evidence: str = "",
    name: str | None = None,
) -> tuple[str | None, str]:
    """
    Assemble one customer reply from per-issue decisions without any LLM call.
    Returns (final_message, target_ticket_status):
      - All rejected -> (None, 'needs_human_reply')
      - Mixed        -> (message, 'partially_resolved')
      - All approved -> (message, 'resolved')
    """
    cfg = tenant_config or {}
    if preassembled_reply is not None:
        problems = validate_assembled_reply(preassembled_reply, language, cfg, evidence, name)
        if violations is not None:
            violations.extend(problems)
        if not problems and fingerprints is not None:
            fingerprints.append(message_fingerprint(preassembled_reply))
        return preassembled_reply, "resolved"
    greeting = (cfg.get("greeting") or "Hi there,").strip()
    sign_off = (cfg.get("sign_off") or "Best regards,\nSupport Team").strip()
    if language is not None and (cfg.get("language_styles") or language != "en"):
        language_style = (cfg.get("language_styles") or {}).get(language) or {}
        greeting = (language_style.get("greeting_no_name") or "").strip()
        sign_off = (language_style.get("sign_off_no_name") or "").strip()
        if name:
            greeting = (language_style.get("greeting") or greeting).replace("{name}", name).strip()
            sign_off = (language_style.get("sign_off") or sign_off).replace("{name}", name).strip()
    rejected_tpl = (cfg.get("rejected_issue_line") or DEFAULT_REJECTED_LINE).strip()
    if language:
        overrides = (cfg.get("language_template_overrides") or {}).get(language) or {}
        if overrides.get("rejected_issue_line"):
            rejected_tpl = overrides["rejected_issue_line"]
        elif language != "en":
            rejected_tpl = templates_for(language)["rejected_issue_line"]

    sections: list[str] = []
    # Track whether any issue is not social.
    has_non_social = any(str(issue.get("intent") or "real_issue") not in {"smalltalk", "thanks"} for issue in issues)
    # Store the single smalltalk line for mixed tickets.
    social_line: str | None = None
    any_approved = False
    any_rejected = False
    # Track approved holding replies.
    has_holding_reply = False

    for idx, issue in enumerate(issues):
        issue_id = str(issue.get("issue_id", idx))
        dec = decisions_by_issue.get(issue_id)
        if not dec:
            continue

        # Read the issue intent, defaulting old rows to real_issue.
        intent = str(issue.get("intent") or "real_issue")
        # Skip thanks in mixed tickets.
        if intent == "thanks" and has_non_social:
            # Skip without counting as approved.
            continue

        if dec.get("decision") == "approved":
            any_approved = True
            prop = proposals_by_issue.get(issue_id) or {}
            raw_text = (dec.get("edited_text") or prop.get("draft_text") or "").strip()
            body = strip_greeting_and_signoff(raw_text)
            # Check holding reply markers on real issues.
            if intent == "real_issue":
                # Read the reviewer note.
                note = prop.get("reviewer_note")
                # Read the reason code from a dict note.
                reason_code = note.get("reason_code") if isinstance(note, dict) else None
                # Mark holding replies that need manual follow up.
                if reason_code == "no_evidence" or prop.get("grounding_status") == "insufficient_evidence":
                    # Keep the ticket in needs_human_reply.
                    has_holding_reply = True
            # Skip empty bodies.
            if not body:
                # Nothing to add.
                continue
            # Put one short smalltalk line after the greeting in mixed tickets.
            if intent == "smalltalk" and has_non_social:
                # Use only the first smalltalk line.
                if social_line is None:
                    # Collapse whitespace to one line.
                    social_line = " ".join(body.split())
                # Do not add this to normal sections.
                continue
            # Put unclear questions in their own labelled section.
            if intent == "unclear":
                # Add a clear question section.
                sections.append(f"Question: {body}" if language in {None, "en"} else body)
                # Next issue.
                continue
            # Add the normal section.
            sections.append(body)
        elif dec.get("decision") == "rejected":
            any_rejected = True
            summary = (issue.get("summary") or issue.get("category") or "this issue").strip()
            sections.append(rejected_tpl.replace("{summary}", summary))

    if not any_approved:
        return None, "needs_human_reply"

    # Attach an address form to the answer itself when the model omitted one.
    # Do not rewrite contradictory wording; style validation holds that draft.
    content = "\n\n".join(([social_line] if social_line else []) + sections)
    address_clause = address_clause_if_needed(content, language, cfg.get("formality", "neutral"))
    if address_clause and sections:
        sections[0] = address_clause + sections[0]
    elif address_clause and social_line:
        social_line = address_clause + social_line

    # Build parts with greeting first and the social line next.
    parts = [greeting]
    # Add the single smalltalk line right after the greeting when present.
    if social_line:
        # Add the smalltalk line.
        parts.append(social_line)
    # Add normal sections.
    parts.extend(sections)
    if language:
        style = (cfg.get("language_styles") or {}).get(language) or {}
        for line in style.get("required_lines", []):
            if line and not any(line in part for part in parts):
                parts.append(line)
    # Add the sign off.
    parts.append(sign_off)
    final_message = "\n\n".join(p for p in parts if p)
    if language is not None:
        problems = style_violations(final_message, language, cfg, greeting=greeting, sign_off=sign_off,
                                    body="\n\n".join(part for part in parts[1:-1] if part))
        problems.extend(commitment_reasons(final_message, language, cfg, evidence))
        if violations is not None:
            violations.extend(problems)
    elif violations is not None:
        problems = ["language_unsure"]
        violations.extend(problems)
    else:
        problems = []
    if not problems and fingerprints is not None:
        fingerprints.append(message_fingerprint(final_message))
    # Holding replies stay in needs_human_reply.
    if has_holding_reply:
        # Keep the ticket in the human reply status.
        target_status = "needs_human_reply"
    else:
        # Use the old mixed status logic.
        target_status = "partially_resolved" if any_rejected else "resolved"
    return final_message, target_status
