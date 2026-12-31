"""Offline execution and wait/resume tests with fixture connectors."""
import json
from pathlib import Path
import pytest
from procedures.executor import RunState, execute_step
from procedures.models import Procedure
from procedures.simulation import simulate
from test_action_audit import action_db
from procedures.storage import create_run
from psycopg.types.json import Jsonb
from uuid import uuid4

TEMPLATE = Path(__file__).resolve().parents[1] / "procedures/templates/late_parcel.json"

@pytest.mark.asyncio
async def test_late_parcel_fixture_proposes_refund_with_trace():
    template = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    scenario = next(s for s in template["simulations"] if s["name"] == "At eight days")
    result = await simulate(template["definition"], {**scenario["customer_fixture_json"],
                            "reads":scenario["tool_results_fixture_json"]}, scenario["expected_json"])
    assert result["passed"], result["diff"]
    assert result["actual"]["executed_actions"] == []
    assert any(step["outcome"] == "proposal_required" for step in result["trace"])
    assert [step["seq"] for step in result["trace"]] == list(range(1, len(result["trace"]) + 1))

@pytest.mark.asyncio
async def test_ask_resumes_and_unclear_response_hands_off():
    definition = {"name":"Ask", "trigger_intent":"ask", "trigger_keywords":["order"], "allowed_categories":["shipping"],
      "start_step_id":"ask", "steps":[{"id":"ask", "type":"ask", "question_text":"Order number?",
      "expected_format":"order_number", "save_to_var":"order", "next":"done", "on_fail":"handoff"},
      {"id":"done", "type":"reply", "mode":"template", "text":"Thanks {order}"},
      {"id":"handoff", "type":"handoff", "reason_code":"unclear"}]}
    procedure = Procedure.model_validate(definition)
    async def no_read(*args):
        raise AssertionError("No read expected")
    first = await execute_step(procedure, RunState("pinned-v1", "ask"), read=no_read)
    resumed = await execute_step(procedure, first.state, read=no_read, answer_kind="answers_question", answer_value="1001")
    assert resumed.state.version_id == "pinned-v1"
    assert resumed.state.variables["order"] == "1001"
    unclear = await execute_step(procedure, first.state, read=no_read, answer_kind="unclear")
    assert unclear.trace["outcome"] == "reask"
    unclear_again = await execute_step(procedure, unclear.state, read=no_read, answer_kind="unclear")
    assert unclear_again.state.status == "handed_off"

@pytest.mark.asyncio
async def test_run_stays_pinned_after_new_publication(action_db):
    admin, tenant, ticket, original_run, _, _, _ = action_db
    async with admin.cursor() as cur:
        await cur.execute("SELECT procedure_version_id FROM procedure_runs WHERE tenant_id = %s AND id = %s", (tenant, original_run))
        version1 = (await cur.fetchone())["procedure_version_id"]
        definition = {"name":"Audit", "trigger_intent":"audit", "trigger_keywords":["audit"], "allowed_categories":["billing"],
                      "start_step_id":"reply", "steps":[{"id":"reply","type":"reply","mode":"template","text":"Version one"}]}
        await cur.execute("UPDATE procedure_versions SET definition_json = %s, definition_hash = 'one', status = 'published', published_by = 'tester', published_at = now() WHERE tenant_id = %s AND id = %s", (Jsonb(definition),tenant,version1))
        first = await create_run(tenant,ticket,"pinned-issue","pinned-thread",version1)
        assert first["procedure_version_id"] == version1
        await cur.execute("UPDATE procedure_versions SET status = 'archived' WHERE tenant_id = %s AND id = %s", (tenant,version1))
        version2 = uuid4()
        changed = {**definition, "steps":[{"id":"reply","type":"reply","mode":"template","text":"Version two"}]}
        await cur.execute("""INSERT INTO procedure_versions (id, tenant_id, procedure_id, trigger_intent, version_number,
            status, definition_json, definition_hash, created_by, published_by, published_at)
            SELECT %s,tenant_id,procedure_id,trigger_intent,2,'published',%s,'two','test','test',now()
            FROM procedure_versions WHERE tenant_id = %s AND id = %s""", (version2,Jsonb(changed),tenant,version1))
        resumed = await create_run(tenant,ticket,"pinned-issue","pinned-thread",version2)
        assert resumed["id"] == first["id"]
        assert resumed["procedure_version_id"] == version1
        await cur.execute("""SELECT v.definition_json FROM procedure_runs r JOIN procedure_versions v
            ON v.tenant_id = r.tenant_id AND v.id = r.procedure_version_id WHERE r.tenant_id = %s AND r.id = %s""", (tenant,first["id"]))
        assert (await cur.fetchone())["definition_json"]["steps"][0]["text"] == "Version one"
