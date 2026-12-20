from graph.social_check import check_social_reply


# Check one failing rule and its reason.
def _assert_fails(text, reason_part):
    # Run the checker.
    result = check_social_reply(text)
    # The result must fail.
    assert result.passed is False
    # The reason must name the failed rule.
    assert reason_part in result.reason


# A clean short social reply passes.
def test_clean_social_reply_passes():
    # Simple two sentence reply.
    result = check_social_reply("Thanks for reaching out! How can I help you today?")
    # Must pass.
    assert result.passed is True
    # Pass reason is fixed.
    assert result.reason == "pass"


# Digits fail.
def test_digit_fails():
    # Contains a number.
    _assert_fails("We have 3 plans for you.", "digit")


# Links fail.
def test_link_fails():
    # Contains a URL.
    _assert_fails("See https://example.com for details.", "link")


# Emails fail.
def test_email_fails():
    # Contains an email address.
    _assert_fails("Email us at help@example.com.", "email")


# Phone numbers fail.
def test_phone_fails():
    # Contains a phone number.
    _assert_fails("Call 555-123-4567 now.", "phone")


# Currency symbols fail.
def test_currency_symbol_fails():
    # Contains a dollar sign without a digit.
    _assert_fails("That costs $ a lot.", "currency")


# More than thirty words fails.
def test_more_than_thirty_words_fails():
    # Build thirty one words.
    text = " ".join(["hello"] * 31) + "."
    # Must fail on length.
    _assert_fails(text, "too_many_words")


# More than two sentences fails.
def test_more_than_two_sentences_fails():
    # Three short sentences.
    _assert_fails("One. Two. Three.", "too_many_sentences")


# Every banned word or phrase fails.
def test_banned_words_fail():
    # Banned words and phrases from the spec.
    banned = ["refund", "credit", "discount", "guarantee", "promise", "within", "ASAP", "will send", "will be"]
    # Test each one.
    for word in banned:
        # Put the word in a neutral sentence.
        _assert_fails(f"We can discuss a {word} today.", "banned_word")
