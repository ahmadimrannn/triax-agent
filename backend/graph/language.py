"""Conservative language selection for a customer message."""

import re
import unicodedata

LANGUAGES = frozenset({"en", "es", "hi", "ur", "roman_ur"})
LATIN_LANGUAGES = frozenset({"en", "es", "roman_ur"})

# Trial questions can affect billing; do not depend only on model category labels.
TRIAL_PHRASES = ("free trial", "trial period", "prueba gratuita", "prueba gratis",
                 "मुफ्त परीक्षण", "मुफ़्त परीक्षण", "निःशुल्क परीक्षण",
                 "مفت ٹرائل", "آزمائشی مدت", "muft trial")


def trial_billing_hold(text: str, config: dict) -> bool:
    categories = config.get("never_auto_send_categories", ["billing", "security"])
    return "billing" in categories and any(phrase in (text or "").casefold() for phrase in TRIAL_PHRASES)


def server_error_hold(text: str) -> bool:
    """A reported server error is an outage signal, not grounds for an automated diagnosis."""
    source = (text or "").casefold()
    return bool(re.search(r"\b5\d\d\b", source)) and any(
        marker in source for marker in ("error", "fail", "त्रुटि", "خرابی")
    )


def script_language(text: str) -> str | None:
    hindi = any("\u0900" <= char <= "\u097f" for char in text)
    urdu = any("\u0600" <= char <= "\u06ff" or "\u0750" <= char <= "\u077f"
               or "\u08a0" <= char <= "\u08ff" for char in text)
    if hindi and urdu:
        return None
    return "hi" if hindi else "ur" if urdu else None


def non_english_send_hold(text: str, language: str | None, config: dict) -> bool:
    """Hold known non-English or non-Latin-script messages when disabled."""
    if config.get("auto_send_non_english", False):
        return False
    return language in {"es", "hi", "ur", "roman_ur"} or any(
        "\u0900" <= c <= "\u097f" or "\u0600" <= c <= "\u06ff"
        or "\u0750" <= c <= "\u077f" or "\u08a0" <= c <= "\u08ff" for c in (text or "")
    )


LATIN_CONFLICT_MARKERS = {
    "es": ("necesito", "gracias", "hola", "quiero", "tengo", "pero", "cuando", "por favor", "mi cuenta"),
    "roman_ur": ("mujhe", "nahi", "kya", "chahiye", "kaise", "mera", "bhej", "paise", "aap", "hai"),
}


def latin_language_conflict(text: str, language: str | None) -> dict[str, list[str]]:
    """Report two or more distinct markers in one language for a claimed English input."""
    if language != "en":
        return {}
    text = " ".join(unicodedata.normalize("NFKC", text or "").casefold().split())
    matches = {lang: [m for m in markers if re.search(r"(?<!\w)" + re.escape(m) + r"(?!\w)", text)]
               for lang, markers in LATIN_CONFLICT_MARKERS.items()}
    return {lang: words for lang, words in matches.items() if len(words) >= 2}


def select_language(text: str, model_language: str | None, model_unsure: bool,
                    previous_language: str | None = None) -> tuple[str | None, bool]:
    for char in text:
        if char.isalpha():
            name = unicodedata.name(char, "")
            if not any(script in name for script in ("LATIN", "DEVANAGARI", "ARABIC")):
                return None, False
    script = script_language(text)
    if script:
        return script, True
    if any("\u0900" <= c <= "\u097f" for c in text) and any(
        "\u0600" <= c <= "\u06ff" or "\u0750" <= c <= "\u077f" or "\u08a0" <= c <= "\u08ff"
        for c in text
    ):
        return None, False
    if latin_language_conflict(text, model_language) or (len(re.findall(r"\S+", text)) < 4 and previous_language == "en" and latin_language_conflict(text, "en")):
        return None, False
    if len(re.findall(r"\S+", text)) < 4 and previous_language in LANGUAGES:
        return previous_language, True
    if not model_unsure and model_language in LATIN_LANGUAGES:
        return model_language, True
    return None, False
