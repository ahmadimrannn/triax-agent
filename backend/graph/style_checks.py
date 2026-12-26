"""Best-effort checks for the final customer-facing text."""

import re
import unicodedata

from graph.body_formality import formality_mismatch, formality_missing


def _words(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


def style_violations(reply: str, language: str, config: dict, *, greeting: str, sign_off: str,
                     body: str | None = None) -> list[str]:
    reasons = []
    style = (config.get("language_styles") or {}).get(language) or {}
    if not greeting or not reply.startswith(greeting):
        reasons.append("missing_greeting")
    if not sign_off or not reply.rstrip().endswith(sign_off):
        reasons.append("missing_sign_off")
    if len(reply.split()) > config.get("max_reply_words", 250):
        reasons.append("over_length")
    normalized = f" {_words(reply)} "
    if any(f" {_words(word)} " in normalized for word in config.get("banned_words", []) if _words(word)):
        reasons.append("banned_word")
    if any(line not in reply for line in style.get("required_lines", [])):
        reasons.append("missing_required_line")
    if formality_mismatch(body if body is not None else reply, language, config.get("formality", "neutral")):
        reasons.append("formality_mismatch")
    if formality_missing(body if body is not None else reply, language, config.get("formality", "neutral")):
        reasons.append("formality_missing")
    if language in {"ur", "hi"}:
        text = body if body is not None else reply
        letters = [char for char in text if char.isalpha()]
        if language == "hi":
            target = sum("\u0900" <= char <= "\u097f" for char in letters)
        else:
            target = sum("\u0600" <= char <= "\u06ff" or "\u0750" <= char <= "\u077f"
                         or "\u08a0" <= char <= "\u08ff" for char in letters)
        if not letters or target * 2 <= len(letters):
            reasons.append("reply_language_mismatch")
    return reasons
