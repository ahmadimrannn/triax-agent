"""Evaluate publish prerequisites without allowing simulations to make writes."""

from typing import Any

from procedures.simulation import missing_coverage, simulate
from procedures.models import Procedure
from procedures.validator import validate_procedure


async def evaluate_publish_gate(definition: dict, simulations: list[dict], *,
                                read_operations: dict[str, set[str]],
                                action_types: set[str], description: str = "") -> dict[str, Any]:
    """Validate and execute every fixture, returning an explicit blocking report.

    This function only evaluates a definition. The caller must atomically lock
    and recheck the version and fixtures before making a version published.
    """
    report = validate_procedure(definition, read_operations=read_operations,
                                action_types=action_types, description=description)
    result: dict[str, Any] = {"allowed": False, "validation_errors": report.errors,
                              "validation_warnings": report.warnings,
                              "simulations": [], "uncovered_branches": [], "reasons": []}
    if not report.valid:
        result["reasons"].append("Procedure validation failed")
    if not simulations:
        result["reasons"].append("At least one simulation is required")
        return result
    try:
        Procedure.model_validate(definition)
    except ValueError:
        return result
    for simulation in simulations:
        customer = simulation.get("customer_fixture_json") or {}
        fixtures = simulation.get("tool_results_fixture_json") or {}
        expected = simulation.get("expected_json")
        if not isinstance(customer, dict) or not isinstance(fixtures, dict) or not isinstance(expected, dict):
            evaluation = {"passed": False, "diff": {"fixture": "Fixtures must be objects"}, "trace": []}
        else:
            # Answers and action outcomes may be supplied with the customer fixture.
            combined = dict(customer)
            combined["reads"] = fixtures
            try:
                evaluation = await simulate(definition, combined, expected)
            except (TypeError, ValueError) as exc:
                evaluation = {"passed": False, "diff": {"fixture": str(exc)}, "trace": []}
        result["simulations"].append({"id": simulation.get("id"), **evaluation})
    result["uncovered_branches"] = missing_coverage(definition, result["simulations"])
    if any(not item["passed"] for item in result["simulations"]):
        result["reasons"].append("One or more simulations failed")
    if result["uncovered_branches"]:
        result["reasons"].append("Some decision branches are not covered")
    result["allowed"] = not result["reasons"]
    return result
