from tools.database.tenant_templates import DEFAULT_TEMPLATES, TEMPLATE_KINDS, render_template


# Default templates cover every required kind.
def test_default_templates_cover_all_kinds():
    # Required template kinds.
    expected = {"greeting", "how_are_you", "thanks", "goodbye", "are_you_a_bot", "out_of_scope", "holding_reply"}
    # Every kind must have a default sentence.
    assert set(TEMPLATE_KINDS) == expected
    # Default dict must include every kind.
    assert expected.issubset(set(DEFAULT_TEMPLATES.keys()))
    # Every default must be non-empty.
    for kind in expected:
        # Text must have content.
        assert DEFAULT_TEMPLATES[kind].strip()


# Known placeholders render with values.
def test_render_template_replaces_known_placeholders():
    # Template using all three allowed placeholders.
    text = "Hi {customer_first_name} from {company_name}. I am {assistant_name}."
    # Render with all values.
    out = render_template(text, customer_first_name="Ada", company_name="Triax", assistant_name="Ria")
    # Exact replacement expected.
    assert out == "Hi Ada from Triax. I am Ria."


# Missing placeholders render as empty text, never raw braces.
def test_render_template_missing_placeholders_render_empty():
    # Template with no supplied values.
    text = "Hi {customer_first_name}! I am {assistant_name}. Extra {unknown_value}."
    # Render with empty values.
    out = render_template(text)
    # Missing fields become empty strings.
    assert out == "Hi ! I am . Extra ."
    # No raw placeholder must remain.
    assert "{" not in out
    assert "}" not in out


# The are_you_a_bot default must say it is an AI assistant.
def test_are_you_a_bot_mentions_ai_assistant():
    # Lowercase for a simple check.
    text = DEFAULT_TEMPLATES["are_you_a_bot"].lower()
    # Must mention AI assistant.
    assert "ai assistant" in text
