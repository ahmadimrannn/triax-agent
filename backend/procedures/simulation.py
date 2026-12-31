"""Run procedure simulations against the same step executor with no provider access."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from procedures.executor import ProcedureError, RunState, execute_step
from procedures.models import Decide, Procedure


async def simulate(definition: dict, fixture: dict, expected: dict | None, *, pause_on_missing: bool = False,
                   on_step: Callable[[dict], Awaitable[None]] | None = None) -> dict:
    """Exercise a pinned definition with local fixtures and no external side effects.

    Fixtures map connector.operation to a value, an error marker, or a sequence
    of values. Answers and action outcomes are consumed in step order.
    """
    procedure = Procedure.model_validate(definition)
    state = RunState(version_id="simulation", current_step_id=procedure.start_step_id)
    reference_time = datetime.now(timezone.utc)

    def fixture_values(value: Any) -> Any:
        if isinstance(value, dict) and set(value) == {"fixture_date_days_ago"}:
            days = value["fixture_date_days_ago"]
            if isinstance(days, bool) or not isinstance(days, int) or not -36500 <= days <= 36500:
                raise ValueError("Invalid relative fixture date")
            return (reference_time.date() - timedelta(days=days)).isoformat()
        if isinstance(value, dict):
            return {key: fixture_values(item) for key, item in value.items()}
        if isinstance(value, list):
            return [fixture_values(item) for item in value]
        return value

    data = fixture_values(deepcopy(fixture))
    answers = iter(data.get("answers", []))
    outcomes = iter(data.get("action_outcomes", []))
    reads = data.get("reads", {})
    positions: dict[str, int] = {}
    trace: list[dict] = []
    proposals: list[dict] = []
    fixture_errors: list[str] = []
    error = None
    final_output: dict[str, Any] = {}

    async def read(connector: str, operation: str, inputs: dict) -> Any:
        key = connector + "." + operation
        if key not in reads:
            fixture_errors.append("Missing read fixture: " + key)
            raise ProcedureError("Missing read fixture: " + key)
        value = reads[key]
        if isinstance(value, dict) and "sequence" in value:
            sequence = value["sequence"]
            position = positions.get(key, 0)
            if not isinstance(sequence, list) or position >= len(sequence):
                fixture_errors.append("Read fixture exhausted: " + key)
                raise ProcedureError("Read fixture exhausted: " + key)
            value = sequence[position]
            positions[key] = position + 1
        if isinstance(value, dict) and value.get("fixture_error") is True:
            raise ProcedureError("Fixture connector error")
        return deepcopy(value)

    async def no_sleep(_seconds: float) -> None:
        return None

    try:
        while state.executed_steps < 50:
            kwargs: dict[str, Any] = {}
            if state.status == "waiting_customer":
                answer = next(answers, None)
                if not isinstance(answer, dict):
                    if pause_on_missing:
                        break
                    raise ProcedureError("Missing answer fixture")
                kwargs.update(answer_kind=answer.get("kind"), answer_value=answer.get("value"))
            elif state.status == "waiting_approval":
                outcome = next(outcomes, None)
                if outcome not in {"succeeded", "rejected", "needs_check", "blocked"}:
                    if pause_on_missing and outcome is None:
                        break
                    raise ProcedureError("Missing action outcome fixture")
                kwargs["action_result"] = outcome
            result = await execute_step(procedure, state, read=read, sleep=no_sleep,
                                        reference_time=reference_time, **kwargs)
            state = result.state
            trace.append(result.trace)
            if on_step is not None:
                await on_step(result.trace)
            final_output = deepcopy(result.output)
            if result.trace["outcome"] == "proposal_required":
                proposals.append(deepcopy(result.output))
            if state.status in {"done", "handed_off", "expired", "failed"}:
                break
        else:
            raise ProcedureError("Procedure execution limit reached")
    except (ProcedureError, ValueError, TypeError) as exc:
        error = str(exc)

    path = [{"step_id": item["step_id"], "branch": item["branch_taken"]}
            for item in trace if item["step_type"] == "decide"]
    actual = {"branch_path": path, "final_step_type": trace[-1]["step_type"] if trace else None,
              "proposed_actions": proposals, "executed_actions": [],
              "final_status": state.status, "final_output": final_output}
    differences = {}
    if expected is not None:
        keys = ("branch_path", "final_step_type", "proposed_actions", "executed_actions")
        keys += tuple(key for key in ("final_status", "final_output") if key in expected)
        differences = {key: {"expected": expected.get(key), "actual": actual.get(key)}
                       for key in keys if key not in expected or expected[key] != actual.get(key)}
        if expected.get("executed_actions") != []:
            differences["executed_actions"] = {"expected": "explicit empty list", "actual": expected.get("executed_actions")}
    if error:
        differences["error"] = {"expected": None, "actual": error}
    if fixture_errors:
        differences["fixture_errors"] = {"expected": [], "actual": sorted(set(fixture_errors))}
    return {"passed": not differences, "diff": differences, "actual": actual, "trace": trace}


def missing_coverage(definition: dict, results: list[dict]) -> list[str]:
    """Require every explicit decide branch and its default to be exercised."""
    procedure = Procedure.model_validate(definition)
    covered = {(item["step_id"], item["branch_taken"]) for result in results
               for item in result.get("trace", []) if item.get("step_type") == "decide"}
    missing = []
    for step in procedure.steps:
        if isinstance(step, Decide):
            for branch in [*(str(i) for i in range(len(step.branches))), "default"]:
                if (step.id, branch) not in covered:
                    missing.append(f"{step.id}:{branch}")
    return missing
