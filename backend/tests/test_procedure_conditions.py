"""Boundary and missing-input condition behavior."""
import pytest
from procedures.conditions import evaluate_condition
from procedures.executor import RunState, execute_step
from procedures.models import Procedure

@pytest.mark.parametrize("days,limit,expected", [(30,30,True),(31,30,False),(30,14,False),(14,14,True)])
def test_age_threshold_boundaries(days, limit, expected):
    condition = {"op":"lte", "left":{"var":"order.days_old"}, "right":{"const":limit}}
    assert evaluate_condition(condition, {"order":{"days_old":days}}).matches is expected

@pytest.mark.asyncio
async def test_missing_value_selects_default_and_is_traced():
    definition = {"name":"Age", "trigger_intent":"age", "trigger_keywords":["age"], "allowed_categories":["billing"],
      "start_step_id":"check", "steps":[{"id":"check", "type":"decide", "branches":[{"condition":
      {"op":"lte", "left":{"var":"order.days_old"}, "right":{"const":30}}, "next":"yes"}],
      "default_next":"no"},{"id":"yes","type":"handoff","reason_code":"yes"},
      {"id":"no","type":"handoff","reason_code":"no"}]}
    async def no_read(*args):
        raise AssertionError("No connector call expected")
    result = await execute_step(Procedure.model_validate(definition), RunState("v1", "check"), read=no_read)
    assert result.state.current_step_id == "no"
    assert result.trace["branch_taken"] == "default"
    assert "order.days_old" in result.trace["error"]
