"""Fixture coverage and behavior changes must block publication."""
import json
from copy import deepcopy
from pathlib import Path
import pytest
from procedures.publish_gate import evaluate_publish_gate

TEMPLATE = Path(__file__).resolve().parents[1] / "procedures/templates/refund_request.json"

async def gate(definition, simulations):
    return await evaluate_publish_gate(definition, simulations, read_operations={"identity":{"verify"},
                                       "shopify":{"order"}}, action_types=set())

@pytest.mark.asyncio
async def test_wrong_threshold_fails_expected_simulations():
    template = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    definition = deepcopy(template["definition"])
    step = next(s for s in definition["steps"] if s["id"] == "eligible")
    step["branches"][0]["condition"]["args"][1]["right"]["const"] = 14
    result = await gate(definition, template["simulations"])
    assert not result["allowed"]
    assert any(not item["passed"] for item in result["simulations"])

@pytest.mark.asyncio
async def test_uncovered_decide_branch_blocks_publish():
    template = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    result = await gate(template["definition"], template["simulations"][:1])
    assert not result["allowed"]
    assert result["uncovered_branches"]

@pytest.mark.asyncio
async def test_no_simulations_blocks_publish():
    template = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    result = await gate(template["definition"], [])
    assert not result["allowed"]
    assert "At least one simulation is required" in result["reasons"]

@pytest.mark.asyncio
async def test_failed_gate_returns_http_409(monkeypatch):
    from unittest.mock import AsyncMock
    from uuid import uuid4
    from api import procedure_routes
    from utils.auth import AuthenticatedAdmin
    monkeypatch.setattr(procedure_routes, "publish_version", AsyncMock(return_value={"allowed":False, "reasons":["Simulation failed"]}))
    monkeypatch.setattr(procedure_routes, "read_catalog", AsyncMock(return_value={}))
    actor = AuthenticatedAdmin(admin_id=uuid4(), tenant_id=uuid4(), email="admin@example.test", name="Admin", role="admin")
    response = await procedure_routes.publish(uuid4(), 1, actor)
    assert response.status_code == 409
