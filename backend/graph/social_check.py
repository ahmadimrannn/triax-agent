import re
from dataclasses import dataclass


@dataclass(frozen=True)
class SocialCheckResult:
    # True when the reply passes all rules.
    passed: bool
    # Short reason code for pass or fail.
    reason: str


# Match a link with a scheme or www prefix.
_LINK_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)


# Match a bare domain link.
_BARE_LINK_RE = re.compile(
    r"\b(?:[A-Za-z0-9-]+\.)+(?:com|net|org|io|dev|app|co|ai|shop|xyz)\b",
    re.IGNORECASE,
)


# Match an email address.
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


# Match a phone number with separators.
_PHONE_RE = re.compile(r"(?<![A-Za-z0-9])\+?\d[\d\s().-]{6,}\d(?![A-Za-z0-9])")


# Match any digit.
_DIGIT_RE = re.compile(r"\d")


# Match common currency symbols.
_CURRENCY_RE = re.compile(r"[$€£¥₹]")


# Match banned words and phrases.
_BANNED_WORDS = (
    "refund",
    "credit",
    "discount",
    "guarantee",
    "promise",
    "within",
    "asap",
    "will send",
    "will be",
)


# Build a matcher for all banned words and phrases.
_BANNED_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    + "|".join(re.escape(word) for word in sorted(_BANNED_WORDS, key=len, reverse=True))
    + r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)


# Count sentences by splitting on sentence punctuation.
def _sentence_count(text: str) -> int:
    # Split into chunks at punctuation.
    chunks = re.split(r"[.!?]+", text or "")
    # Count chunks that have letters or digits.
    return sum(1 for chunk in chunks if re.search(r"[A-Za-z0-9]", chunk))


# Check a short social reply against strict rules.
def check_social_reply(text: str) -> SocialCheckResult:
    # Normalize the text.
    clean = (text or "").strip()
    # Empty text cannot be sent.
    if not clean:
        # Fail on empty text.
        return SocialCheckResult(False, "empty")
    # Emails are not allowed. Check before bare links so emails get the email code.
    if _EMAIL_RE.search(clean):
        # Fail on email.
        return SocialCheckResult(False, "email")
    # Links are not allowed.
    if _LINK_RE.search(clean) or _BARE_LINK_RE.search(clean):
        # Fail on link.
        return SocialCheckResult(False, "link")
    # Phone numbers are not allowed.
    if _PHONE_RE.search(clean):
        # Fail on phone.
        return SocialCheckResult(False, "phone")
    # Currency symbols are not allowed.
    if _CURRENCY_RE.search(clean):
        # Fail on currency.
        return SocialCheckResult(False, "currency")
    # Digits are not allowed.
    if _DIGIT_RE.search(clean):
        # Fail on digit.
        return SocialCheckResult(False, "digit")
    # Limit the word count.
    if len(clean.split()) > 30:
        # Fail on too many words.
        return SocialCheckResult(False, "too_many_words")
    # Limit the sentence count.
    if _sentence_count(clean) > 2:
        # Fail on too many sentences.
        return SocialCheckResult(False, "too_many_sentences")
    # Banned words and phrases are not allowed.
    if _BANNED_RE.search(clean):
        # Fail on banned wording.
        return SocialCheckResult(False, "banned_word")
    # All checks passed.
    return SocialCheckResult(True, "pass")
