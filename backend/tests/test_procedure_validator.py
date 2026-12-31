"""Focused checks for invalid procedure definitions."""
import json
from copy import deepcopy
from pathlib import Path

import pytest
from procedures.validator import validate_procedure

TEMPLATE = Path(__file__).resolve().parents[1] / "procedures/templates/refund_request.json"
CATALOG = {"identity": {"verify"}, "shopify": {"order"}}

@pytest.fixture
def definition():
    return json.loads(TEMPLATE.read_text(encoding="utf-8"))["definition"]

def report(definition, description=""):
    return validate_procedure(definition, read_operations=CATALOG, action_types=set(), description=description)

def test_cycle_is_rejected(definition):
    next(s for s in definition["steps"] if s["id"] == "ask_order")["next"] = "verify"
    assert any("Cycle" in error for error in report(definition).errors)

def test_missing_default_branch_is_rejected(definition):
    del next(s for s in definition["steps"] if s["id"] == "eligible")["default_next"]
    assert not report(definition).valid

def test_unreachable_step_is_rejected(definition):
    definition["steps"].append({"id":"orphan", "type":"handoff", "reason_code":"unreachable"})
    assert any("Unreachable" in error for error in report(definition).errors)

def test_description_number_mismatch_warns(definition):
    assert any("14" in warning for warning in report(definition, "Refunds within 14 days").warnings)

def test_write_operation_is_not_a_read(definition):
    next(s for s in definition["steps"] if s["id"] == "read_order")["operation"] = "refund_order"
    assert any("allowed read" in error for error in report(definition).errors)
