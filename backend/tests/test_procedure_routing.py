"""Candidate matching requires all deterministic checks."""
import pytest
from procedures.routing import verify_candidate

@pytest.mark.parametrize("quote,category,keywords,reason", [
    ("not in ticket", "shipping", ["late"], "quote not found in ticket"),
    ("parcel is late", "shipping", ["missing"], "trigger keyword not found"),
    ("parcel is late", "billing", ["late"], "category not allowed"),
])
def test_rejected_candidate_falls_back(quote, category, keywords, reason):
    result = verify_candidate(ticket_text="My parcel is late", quote=quote, category=category,
                              trigger_keywords=keywords, allowed_categories=["shipping"])
    assert not result.accepted
    assert result.reason == reason

def test_matching_candidate_is_accepted():
    result = verify_candidate(ticket_text="My parcel is late", quote="parcel is late", category="shipping",
                              trigger_keywords=["late"], allowed_categories=["shipping"])
    assert result.accepted
