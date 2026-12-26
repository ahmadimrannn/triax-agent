"""Phrase matches add review; they do not establish safety."""

import json
from pathlib import Path
import unicodedata


PATTERNS = json.loads(Path(__file__).with_name("language_patterns.json").read_text(encoding="utf-8"))


def normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def matching_types(text: str) -> set[str]:
    source = normalize(text)
    return {kind for patterns in PATTERNS["languages"].values()
            for kind, phrases in patterns.items() if any(normalize(phrase) in source for phrase in phrases)}
