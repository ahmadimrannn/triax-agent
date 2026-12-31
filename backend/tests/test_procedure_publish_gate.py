"""Fixture coverage and behavior changes must block publication."""
import json
from copy import deepcopy
from pathlib import Path
import pytest
from procedures.publish_gate import evaluate_publish_gate
from procedures.publishing import publish_version
from test_action_audit import action_db
from psycopg.types.json import Jsonb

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

@pytest.mark.asyncio
async def test_transactional_publish_blocks_wrong_fixture_and_publishes_after_fix(action_db):
    admin, tenant, _, run, _, _, _ = action_db
    template = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    definition = template["definition"]
    async with admin.cursor() as cur:
        await cur.execute("""SELECT v.id, v.procedure_id, v.version_number FROM procedure_versions v
            JOIN procedure_runs r ON r.tenant_id = v.tenant_id AND r.procedure_version_id = v.id
            WHERE r.tenant_id = %s AND r.id = %s""", (tenant,run))
        version = await cur.fetchone()
        await cur.execute("""UPDATE procedures SET name = %s, trigger_intent = %s, trigger_keywords = %s,
            allowed_categories = %s WHERE tenant_id = %s AND id = %s""", (definition["name"],definition["trigger_intent"],
            definition["trigger_keywords"],definition["allowed_categories"],tenant,version["procedure_id"]))
        await cur.execute("UPDATE procedure_versions SET definition_json = %s WHERE tenant_id = %s AND id = %s", (Jsonb(definition),tenant,version["id"]))
        for index, sim in enumerate(template["simulations"]):
            expected = deepcopy(sim["expected_json"])
            if index == 0:
                expected["final_step_type"] = "reply"
            await cur.execute("""INSERT INTO procedure_simulations (tenant_id,procedure_version_id,name,customer_fixture_json,
                tool_results_fixture_json,expected_json,created_by) VALUES (%s,%s,%s,%s,%s,%s,'test') RETURNING id""",
                (tenant,version["id"],sim["name"],Jsonb(sim["customer_fixture_json"]),Jsonb(sim["tool_results_fixture_json"]),Jsonb(expected)))
            if index == 0:
                bad_id = (await cur.fetchone())["id"]
    kwargs = {"read_operations":{"identity":{"verify"},"shopify":{"order"}}, "action_types":set()}
    blocked = await publish_version(tenant,version["procedure_id"],version["version_number"],"reviewer",**kwargs)
    assert not blocked["allowed"]
    async with admin.cursor() as cur:
        await cur.execute("SELECT status FROM procedure_versions WHERE tenant_id = %s AND id = %s",(tenant,version["id"]))
        assert (await cur.fetchone())["status"] == "draft"
        await cur.execute("UPDATE procedure_simulations SET expected_json = %s WHERE tenant_id = %s AND id = %s",
                          (Jsonb(template["simulations"][0]["expected_json"]),tenant,bad_id))
    allowed = await publish_version(tenant,version["procedure_id"],version["version_number"],"reviewer",**kwargs)
    assert allowed["allowed"]
    async with admin.cursor() as cur:
        await cur.execute("SELECT status FROM procedure_versions WHERE tenant_id = %s AND id = %s",(tenant,version["id"]))
        assert (await cur.fetchone())["status"] == "published"
        await cur.execute("SELECT count(*) AS count FROM procedure_simulation_runs WHERE tenant_id = %s AND version_id = %s", (tenant,version["id"]))
        assert (await cur.fetchone())["count"] == 2 * len(template["simulations"])
