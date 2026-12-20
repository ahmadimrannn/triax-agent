import uuid
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from api import dashboard_routes
from config.tenant_config import TenantConfig
from utils.auth import AuthenticatedAdmin


# Admin helper for route function tests.
def _admin(tenant_id=None):
    # Build a tenant scoped admin.
    return AuthenticatedAdmin(
        admin_id=uuid.uuid4(),
        tenant_id=tenant_id or uuid.uuid4(),
        email="admin@test.com",
        name="Admin",
        role="admin",
    )


# Read intent settings returns tenant fields and templates.
@pytest.mark.asyncio
async def test_get_intent_settings_reads_tenant_values(monkeypatch):
    # Build an admin.
    admin = _admin()
    # Fake config.
    cfg = TenantConfig(
        scope_description="Webhook support",
        smalltalk_auto_send=False,
        extra_business_words=["widget"],
    )
    # Patch config and template loaders.
    monkeypatch.setattr(dashboard_routes, "get_tenant_config", AsyncMock(return_value=cfg))
    # Fake templates.
    monkeypatch.setattr(
        dashboard_routes,
        "list_tenant_templates",
        AsyncMock(return_value=[{"kind": "greeting", "language": "en", "text": "Hi"}]),
    )
    # Call the route.
    res = await dashboard_routes.get_intent_settings(admin=admin)
    # Check fields.
    assert res["scope_description"] == "Webhook support"
    # Check switch.
    assert res["smalltalk_auto_send"] is False
    # Check extra words.
    assert res["extra_business_words"] == ["widget"]
    # Check templates.
    assert res["templates"][0]["kind"] == "greeting"


# Cross tenant reads are rejected.
@pytest.mark.asyncio
async def test_get_intent_settings_rejects_cross_tenant():
    # Build an admin.
    admin = _admin()
    # Try another tenant id.
    with pytest.raises(HTTPException) as exc:
        # Call route with another tenant id.
        await dashboard_routes.get_intent_settings(tenant_id=uuid.uuid4(), admin=admin)
    # Must be forbidden.
    assert exc.value.status_code == 403


# Update intent settings writes tenant scoped values.
@pytest.mark.asyncio
async def test_update_intent_settings_updates_config_and_templates(monkeypatch):
    # Build an admin.
    admin = _admin()
    # Track config updates.
    update_cfg = AsyncMock()
    # Track template updates.
    upsert_tpl = AsyncMock()
    # Return saved config after update.
    saved_cfg = TenantConfig(
        scope_description="New scope",
        smalltalk_auto_send=True,
        extra_business_words=["parcel"],
    )
    # Patch DB helpers.
    monkeypatch.setattr(dashboard_routes, "update_tenant_config", update_cfg)
    # Patch template upsert.
    monkeypatch.setattr(dashboard_routes, "upsert_tenant_template", upsert_tpl)
    # Patch config reload.
    monkeypatch.setattr(dashboard_routes, "get_tenant_config", AsyncMock(return_value=saved_cfg))
    # Patch template reload.
    monkeypatch.setattr(dashboard_routes, "list_tenant_templates", AsyncMock(return_value=[]))
    # Build request payload.
    payload = dashboard_routes.IntentSettingsRequest(
        scope_description="New scope",
        smalltalk_auto_send=True,
        extra_business_words=["parcel"],
        templates=[dashboard_routes.IntentTemplateUpdate(kind="greeting", text="Hello")],
    )
    # Call the route.
    res = await dashboard_routes.update_intent_settings(payload=payload, admin=admin)
    # Config update uses the admin tenant id.
    assert update_cfg.call_args.args[0] == admin.tenant_id
    # Template update uses the admin tenant id.
    assert upsert_tpl.call_args.args[0] == admin.tenant_id
    # Returned switch matches saved config.
    assert res["smalltalk_auto_send"] is True


# Cross tenant updates are rejected.
@pytest.mark.asyncio
async def test_update_intent_settings_rejects_cross_tenant():
    # Build an admin.
    admin = _admin()
    # Build a payload for another tenant.
    payload = dashboard_routes.IntentSettingsRequest(
        tenant_id=uuid.uuid4(),
        scope_description="Bad",
    )
    # Expect forbidden.
    with pytest.raises(HTTPException) as exc:
        # Call update route.
        await dashboard_routes.update_intent_settings(payload=payload, admin=admin)
    # Must be forbidden.
    assert exc.value.status_code == 403
