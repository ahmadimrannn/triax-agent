"""Check connector routes never return submitted credentials."""

import base64
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

from api.main import app
from utils.auth import AuthenticatedAdmin, get_current_admin


@pytest.mark.asyncio
async def test_no_secret_in_logs_or_api_responses(monkeypatch, caplog):
    secret = "sensitive-connector-password"
    encoded = base64.b64encode(secret.encode()).decode()
    encrypted = "opaque-encrypted-secret"
    admin = AuthenticatedAdmin(uuid4(), uuid4(), "admin@example.com", "Admin", "admin")
    app.dependency_overrides[get_current_admin] = lambda: admin
    monkeypatch.setattr("api.connector_routes.set_secret", AsyncMock(side_effect=ValueError(secret)))
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            response = await client.put(f"/dashboard/connectors/{uuid4()}/credentials", json={"credentials": {"password": secret}})
            assert response.status_code == 400
            assert all(value not in response.text and value not in caplog.text for value in (secret, encoded, encrypted))
            response = await client.post("/dashboard/connectors", json={"name": 23, "config": {"password": secret}})
            assert response.status_code == 400
            assert secret not in response.text
    finally:
        app.dependency_overrides.pop(get_current_admin, None)
