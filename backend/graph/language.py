"""Conservative language selection for a customer message."""

import re
import unicodedata

LANGUAGES = frozenset({"en", "es", "hi", "ur", "roman_ur"})
LATIN_LANGUAGES = frozenset({"en", "es", "roman_ur"})


def script_language(text: str) -> str | None:
    hindi = any("\u0900" <= char <= "\u097f" for char in text)
    urdu = any("\u0600" <= char <= "\u06ff" or "\u0750" <= char <= "\u077f"
               or "\u08a0" <= char <= "\u08ff" for char in text)
    if hindi and urdu:
        return None
    return "hi" if hindi else "ur" if urdu else None


def select_language(text: str, model_language: str | None, model_unsure: bool,
                    previous_language: str | None = None) -> tuple[str | None, bool]:
    for char in text:
        if char.isalpha():
            name = unicodedata.name(char, "")
            if not any(script in name for script in ("LATIN", "DEVANAGARI", "ARABIC")):
                return None, False
    if len(re.findall(r"\S+", text)) < 4 and previous_language in LANGUAGES:
        return previous_language, True
    script = script_language(text)
    if script:
        return script, True
    if any("\u0900" <= c <= "\u097f" for c in text) and any(
        "\u0600" <= c <= "\u06ff" or "\u0750" <= c <= "\u077f" or "\u08a0" <= c <= "\u08ff"
        for c in text
    ):
        return None, False
    if not model_unsure and model_language in LATIN_LANGUAGES:
        return model_language, True
    return None, False
