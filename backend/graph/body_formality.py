"""Conservative body-address formatting for explicitly configured formality."""

import re
import unicodedata

FORMS = {
    "es": {"formal": ("usted", "su"), "casual": ("tú", "tu", "tienes")},
    "ur": {"formal": ("aapka", "aap", "آپ کا", "آپکا", "آپ"),
           "casual": ("tumhara", "tum", "تمہارا", "تم")},
}
ADDRESS_CLAUSES = {
    "es": {"formal": "Respecto a su mensaje, ", "casual": "Respecto a tu mensaje, "},
    "ur": {"formal": "آپ کے پیغام کے سلسلے میں، ", "casual": "تم نے جو پیغام بھیجا، اس کے سلسلے میں، "},
}


def address_forms(body: str, language: str) -> dict[str, dict[str, int]]:
    text = unicodedata.normalize("NFKC", body or "").casefold()
    result = {}
    for style, forms in FORMS.get(language, {}).items():
        ordered = sorted(forms, key=len, reverse=True)
        pattern = r"(?<!\w)(?:" + "|".join(re.escape(form) for form in ordered) + r")(?!\w)"
        occurrences = re.findall(pattern, text)
        result[style] = {form: occurrences.count(form) for form in forms}
    return result


def formality_mismatch(body: str, language: str, formality: str) -> bool:
    if language not in FORMS or formality not in {"formal", "casual"}:
        return False
    other = "casual" if formality == "formal" else "formal"
    return sum(address_forms(body, language)[other].values()) > 0



def formality_missing(body: str, language: str, formality: str) -> bool:
    if language not in FORMS or formality not in {"formal", "casual"}:
        return False
    return not sum(address_forms(body, language)[formality].values())


def address_clause_if_needed(body: str, language: str, formality: str) -> str:
    if not body.strip() or language not in FORMS or formality not in {"formal", "casual"}:
        return ""
    forms = address_forms(body, language)
    other = "casual" if formality == "formal" else "formal"
    if sum(forms[formality].values()) or sum(forms[other].values()):
        return ""
    return ADDRESS_CLAUSES[language][formality]
