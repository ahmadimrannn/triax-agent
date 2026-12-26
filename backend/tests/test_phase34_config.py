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

@pytest.mark.asyncio
async def test_new_tenant_defaults_to_non_english_auto_send_off():
    from uuid import uuid4
    from tools import db_pool
    from tools.database.tenants import create_tenant
    from config.tenant_config import get_tenant_config
    await db_pool.init_db_pool()
    tenant_id = None
    try:
        tenant_id = await create_tenant('Phase 34 default test', f'phase34-default-{uuid4().hex}')
        assert (await get_tenant_config(tenant_id)).auto_send_non_english is False
    finally:
        if tenant_id is not None:
            await db_pool.execute('DELETE FROM tenants WHERE id = %s', (tenant_id,))
        await db_pool.close_db_pool()
