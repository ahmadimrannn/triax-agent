import pytest
from pydantic import ValidationError

from config.tenant_config import TenantConfig


def test_defaults_are_review_only_english():
    config = TenantConfig()
    assert config.enabled_languages == ["en"]
    assert config.auto_send_non_english is False
    assert config.kb_language == "en"


def test_enabling_language_requires_complete_style():
    with pytest.raises(ValidationError):
        TenantConfig(enabled_languages=["en", "es"])
    with pytest.raises(ValidationError):
        TenantConfig(enabled_languages=["es"], language_styles={"es": {"greeting": "Hola"}})
    with pytest.raises(ValidationError):
        TenantConfig(enabled_languages=["es"], language_styles={"es": {
            "greeting": " ", "greeting_no_name": "Hola", "sign_off": "Saludos",
            "sign_off_no_name": "Saludos", "required_lines": [],
        }})
    config = TenantConfig(enabled_languages=["es"], language_styles={"es": {
        "greeting": "Hola {name}", "greeting_no_name": "Hola", "sign_off": "Saludos {name}",
        "sign_off_no_name": "Saludos", "required_lines": [],
    }})
    assert config.enabled_languages == ["es"]


def test_more_than_five_style_samples_are_rejected():
    with pytest.raises(ValidationError):
        TenantConfig(style_samples=["sample"] * 6)
