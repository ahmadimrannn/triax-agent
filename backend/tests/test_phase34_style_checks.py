from graph.style_checks import style_violations


CONFIG = {"max_reply_words": 20, "banned_words": ["Guaranteed refund"],
          "language_styles": {"en": {"required_lines": ["Contact support."]}}}


def check(reply):
    return style_violations(reply, "en", CONFIG, greeting="Hello,", sign_off="Regards")


def test_banned_word_normalizes_case_and_punctuation():
    assert "banned_word" in check("Hello,\nA GUARANTEED---refund. Contact support.\nRegards")


def test_required_lines_and_surrounding_text():
    assert check("Hello,\nContact support.\nRegards") == []
    assert "missing_required_line" in check("Hello,\nPlease wait.\nRegards")
    assert "missing_greeting" in check("Hi,\nContact support.\nRegards")


def test_reply_length_and_script():
    assert "over_length" in check("Hello, " + "word " * 21 + "Contact support. Regards")
    assert "reply_language_mismatch" in style_violations(
        "ہیلو\nThis is English text\nخدا حافظ", "ur", {}, greeting="ہیلو", sign_off="خدا حافظ",
        body="This is English text")
    assert "reply_language_mismatch" not in style_violations(
        "ہیلو\nآپ کا مسئلہ حل کریں گے\nخدا حافظ", "ur", {}, greeting="ہیلو", sign_off="خدا حافظ",
        body="آپ کا مسئلہ حل کریں گے")
