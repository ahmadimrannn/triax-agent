import pytest

from graph.language import select_language, script_language


@pytest.mark.parametrize(("text", "language"), [
    ("मेरा खाता काम नहीं करता", "hi"),
    ("میرا اکاؤنٹ کام نہیں کرتا", "ur"),
    ("my account does not work", None),
    ("मेरा اکاؤنٹ काम نہیں करता", None),
])
def test_script_language(text, language):
    assert script_language(text) == language


def test_short_message_reuses_confident_previous_language():
    assert select_language("yes please", "en", False, "es") == ("es", True)
    assert select_language("yes please", "en", False, None) == ("en", True)


@pytest.mark.parametrize("language", ["fr", "UR", "hi", None])
def test_invalid_latin_model_language_is_unsure(language):
    assert select_language("please help with my account", language, False) == (None, False)


def test_model_uncertainty_and_mixed_scripts_hold():
    assert select_language("please help with my account", "en", True) == (None, False)
    assert select_language("मेरा اکاؤنٹ काम نہیں करता", "en", False) == (None, False)
    assert select_language("こんにちは", "en", False, "en") == (None, False)
