from graph.prompts.prompts import generate_triage_agent_prompt
from graph.schemas.schemas import TicketIssue


# Schema accepts the new intent fields.
def test_ticket_issue_has_intent_fields():
    # Build an explicit smalltalk issue.
    issue = TicketIssue(
        category="other",
        urgency="low",
        summary="Greeting",
        intent="smalltalk",
        source_text="Hi!",
        smalltalk_kind="greeting",
    )
    # New fields must be kept.
    assert issue.intent == "smalltalk"
    # Source text must be kept.
    assert issue.source_text == "Hi!"
    # Smalltalk kind must be kept.
    assert issue.smalltalk_kind == "greeting"
    # Old callers must still work with defaults.
    old = TicketIssue(category="usage", urgency="low", summary="Question")
    # Default intent is real_issue.
    assert old.intent == "real_issue"
    # Default source text is empty.
    assert old.source_text == ""
    # Default smalltalk kind is none.
    assert old.smalltalk_kind is None


# Prompt includes definitions, scope, and examples.
def test_triage_prompt_has_intents_scope_and_examples():
    # Generate a prompt with a tenant scope.
    prompt = generate_triage_agent_prompt(
        "What's the capital of France?",
        categories=["other"],
        scope_description="SaaS webhook and billing platform",
    )
    # Every intent name must appear.
    for token in ["real_issue", "smalltalk", "thanks", "unclear", "out_of_scope"]:
        # Check the token.
        assert token in prompt
    # New output fields must be requested.
    for token in ["source_text", "smalltalk_kind"]:
        # Check the token.
        assert token in prompt
    # Tenant scope must be passed in.
    assert "SaaS webhook and billing platform" in prompt
    # Mixed ticket examples must be included.
    assert "mixed" in prompt.lower()
