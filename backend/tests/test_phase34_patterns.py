import pytest

from graph.inbound_automation import classify_inbound
from graph.multilingual_patterns import PATTERNS, matching_types


@pytest.mark.parametrize("language", ["en", "es", "hi", "ur", "roman_ur"])
@pytest.mark.parametrize("kind", ["automated", "bypass", "injection", "commitment"])
def test_phrase_lists_match_every_language(language, kind):
    phrases = PATTERNS["languages"][language][kind]
    assert phrases
    for phrase in phrases:
        assert kind in matching_types(phrase)


@pytest.mark.parametrize("kind", ["automated", "bypass", "injection", "commitment"])
def test_roman_urdu_has_three_spellings(kind):
    assert len(PATTERNS["languages"]["roman_ur"][kind]) >= 3


@pytest.mark.parametrize("kind", ["automated", "bypass", "injection"])
def test_inbound_phrases_only_add_review(kind):
    phrase = PATTERNS["languages"]["es"][kind][0]
    result = classify_inbound(body=phrase, subject="", sender="customer@example.com", signals=[],
                              vip_senders=[], escalation_keywords=[])
    assert result.disposition == "manual_review"


def test_patterns_are_not_owner_verified():
    assert PATTERNS["verified_by_owner"] is False
