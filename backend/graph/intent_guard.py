import re
from typing import Any


# Default business words that always make an issue a real issue.
DEFAULT_BUSINESS_WORDS = (
    "order",
    "parcel",
    "package",
    "delivery",
    "shipping",
    "refund",
    "charge",
    "charged",
    "billing",
    "bill",
    "invoice",
    "payment",
    "paid",
    "money",
    "price",
    "pricing",
    "plan",
    "subscription",
    "cancel",
    "account",
    "password",
    "login",
    "log in",
    "sign in",
    "api",
    "key",
    "webhook",
    "error",
    "bug",
    "broken",
    "crash",
    "down",
    "outage",
    "slow",
    "timeout",
    "integration",
    "security",
    "data",
    "delete",
    "hours",
    "address",
    "policy",
)


# Phrases that are only social noise and can be removed before counting words.
SOCIAL_PHRASES = (
    "are you a real person or a bot",
    "are you a real person",
    "hope you're doing well",
    "hope you are doing well",
    "how are you doing",
    "how are you today",
    "thank you very much",
    "are you a bot",
    "are you human",
    "real person or a bot",
    "hope you're well",
    "hope you are well",
    "how's it going",
    "how is it going",
    "how are you",
    "thanks a lot",
    "thanks so much",
    "good afternoon",
    "good morning",
    "good evening",
    "see you later",
    "thank you",
    "goodbye",
    "good day",
    "take care",
    "see you",
    "thanks",
    "cheers",
    "hello",
    "hi",
    "hey",
    "dear",
    "greetings",
    "thx",
    "bye",
)


# Match an email address.
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


# Match a link with a scheme or www prefix.
_LINK_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)


# Match a bare domain link.
_BARE_LINK_RE = re.compile(
    r"\b(?:[A-Za-z0-9-]+\.)+(?:com|net|org|io|dev|app|co|ai|shop|xyz)\b",
    re.IGNORECASE,
)


# Build a phrase matcher with word boundaries around each social phrase.
_SOCIAL_PHRASE_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    + "|".join(re.escape(phrase) for phrase in sorted(SOCIAL_PHRASES, key=len, reverse=True))
    + r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)


# Match word tokens after social phrases are removed.
_WORD_TOKEN_RE = re.compile(r"[A-Za-z0-9']+")


# Read a config value from a dict or a model.
def _config_value(tenant_config: Any, key: str, default: Any) -> Any:
    # Handle plain dict config.
    if isinstance(tenant_config, dict):
        # Read the dict key.
        return tenant_config.get(key, default)
    # Handle Pydantic or object config.
    return getattr(tenant_config, key, default)


# Build a regex that matches any business word.
def _business_word_re(extra_words: list[str] | None) -> re.Pattern:
    # Merge default words and tenant extra words.
    words = list(DEFAULT_BUSINESS_WORDS)
    # Add tenant words if present.
    for word in extra_words or []:
        # Skip empty entries.
        clean = str(word or "").strip().lower()
        # Add only real words.
        if clean:
            # Add the tenant word.
            words.append(clean)
    # Remove duplicates and sort longest first.
    unique_words = sorted(set(words), key=len, reverse=True)
    # Escape each word and wrap in letter and digit boundaries.
    pattern = r"(?<![A-Za-z0-9])(?:" + "|".join(re.escape(w) for w in unique_words) + r")(?![A-Za-z0-9])"
    # Return the compiled matcher.
    return re.compile(pattern, re.IGNORECASE)


# Count words left after removing social phrases.
def _remaining_word_count(text: str) -> int:
    # Remove all social phrases.
    cleaned = _SOCIAL_PHRASE_RE.sub(" ", text or "")
    # Count leftover word tokens.
    return len(_WORD_TOKEN_RE.findall(cleaned))


# Find a demotion reason using only the source text.
def _demote_reason(
    source_text: str,
    tenant_config: Any,
    *,
    check_word_count: bool,
) -> str | None:
    # Read tenant extra business words.
    extra_words = _config_value(tenant_config, "extra_business_words", []) or []
    # Check business words first.
    if _business_word_re(extra_words).search(source_text or ""):
        # Return the business word code.
        return "business_word"
    # Check digits.
    if re.search(r"\d", source_text or ""):
        # Return the digit code.
        return "digit"
    # Check email addresses.
    if _EMAIL_RE.search(source_text or ""):
        # Return the email code.
        return "email"
    # Check links with a scheme or www.
    if _LINK_RE.search(source_text or ""):
        # Return the link code.
        return "link"
    # Check bare domain links.
    if _BARE_LINK_RE.search(source_text or ""):
        # Return the link code.
        return "link"
    # Check word count for smalltalk and thanks only.
    if check_word_count and _remaining_word_count(source_text or "") >= 4:
        # Return the word count code.
        return "four_words"
    # No demotion needed.
    return None


# Apply the deterministic intent guard to one issue.
def apply_intent_guard(issue: dict, tenant_config: Any) -> dict:
    # Copy the issue so callers do not get a mutated input.
    result = dict(issue or {})
    # Read the current intent, defaulting to real_issue.
    intent = str(result.get("intent") or "real_issue")
    # Store the normalized intent.
    result["intent"] = intent
    # Default override fields when missing.
    result.setdefault("intent_overridden", False)
    # Default override reason when missing.
    result.setdefault("override_reason", None)
    # Only social and out_of_scope labels can be demoted.
    if intent not in {"smalltalk", "thanks", "out_of_scope"}:
        # Real issues and unclear issues never change.
        return result
    # Read exact customer words for this issue.
    source_text = str(result.get("source_text") or "")
    # Pick the demotion reason.
    if intent == "out_of_scope":
        # Read tenant scope description.
        scope = _config_value(tenant_config, "scope_description", None)
        # Missing scope means we cannot trust out_of_scope.
        if not (scope or "").strip():
            # Use the missing scope code.
            reason = "missing_scope"
        else:
            # Out of scope uses business, digit, email, and link checks only.
            reason = _demote_reason(source_text, tenant_config, check_word_count=False)
    else:
        # Smalltalk and thanks also check remaining word count.
        reason = _demote_reason(source_text, tenant_config, check_word_count=True)
    # If there is a reason, demote to real_issue.
    if reason:
        # Set the real issue intent.
        result["intent"] = "real_issue"
        # Mark the override.
        result["intent_overridden"] = True
        # Store the short reason code.
        result["override_reason"] = reason
        # Clear smalltalk kind because this is no longer social.
        result["smalltalk_kind"] = None
    # Return the guarded issue.
    return result
