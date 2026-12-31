"""Single-step procedure execution without persistence or provider writes.

The caller owns the transaction, pinned version, wait/resume and durable trace.
This module deliberately cannot execute an action or send a customer message.
"""

import asyncio
import re
from collections.abc import Awaitable, Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from procedures.conditions import evaluate_condition
from procedures.derived import apply_derived_fields
from procedures.models import Act, Ask, Decide, Handoff, Procedure, Read, Reply


class ProcedureError(ValueError):
    pass


@dataclass
class RunState:
    version_id: str
    current_step_id: str
    variables: dict[str, Any] = field(default_factory=dict)
    attempts: dict[str, int] = field(default_factory=dict)
    status: str = "running"
    executed_steps: int = 0


@dataclass(frozen=True)
class StepResult:
    state: RunState
    trace: dict[str, Any]
    output: dict[str, Any] = field(default_factory=dict)


ReadOperation = Callable[[str, str, dict[str, Any]], Awaitable[dict[str, Any] | list[dict[str, Any]] | None]]


def _lookup(values: Mapping[str, Any], path: str) -> Any:
    current: Any = values
    for part in path.split("."):
        if isinstance(current, list) and part.isdecimal() and len(part) <= 3:
            index = int(part)
            if index >= len(current):
                raise ProcedureError("Required procedure variable is missing")
            current = current[index]
            continue
        if not part or not isinstance(current, Mapping) or part not in current:
            raise ProcedureError("Required procedure variable is missing")
        current = current[part]
    if current is None:
        raise ProcedureError("Required procedure variable is null")
    return current


def _inputs(mapping: Mapping[str, str], values: Mapping[str, Any]) -> dict[str, Any]:
    return {key: deepcopy(_lookup(values, path)) for key, path in mapping.items()}


def _has_required(value: Any, path: list[str]) -> bool:
    if isinstance(value, list):
        return bool(value) and all(_has_required(item, path) for item in value)
    if not path:
        return value is not None
    return isinstance(value, Mapping) and path[0] in value and _has_required(value[path[0]], path[1:])


def _allowed_fields(value: Any, paths: set[str]) -> Any:
    """Keep only explicitly selected scalar leaves, including within rows."""
    if isinstance(value, list):
        return [_allowed_fields(item, paths) for item in value if isinstance(item, dict)]
    if not isinstance(value, dict):
        return {}
    filtered: dict[str, Any] = {}
    for key, item in value.items():
        children = {path[len(key) + 1:] for path in paths if path.startswith(key + ".")}
        if children and isinstance(item, (dict, list)):
            selected = _allowed_fields(item, children)
            if selected:
                filtered[key] = selected
        elif key in paths and (item is None or isinstance(item, (str, int, float, bool))):
            filtered[key] = item
    return filtered


def _render(template: str, values: Mapping[str, Any]) -> str:
    pattern = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)\}")

    def replace(match: re.Match[str]) -> str:
        value = _lookup(values, match.group(1))
        if not isinstance(value, (str, int, bool)):
            raise ProcedureError("Template variables must be scalar values")
        return str(value)

    rendered = pattern.sub(replace, template)
    if "{" in rendered or "}" in rendered:
        raise ProcedureError("Invalid template placeholder")
    return rendered


def validate_answer(value: Any, expected_format: str) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or len(value) > 1000:
        return None
    if expected_format == "free_text":
        return value
    if expected_format == "order_number":
        return value if re.fullmatch(r"#?[A-Za-z0-9][A-Za-z0-9-]{0,63}", value) else None
    if expected_format == "email":
        return value if re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value) else None
    if expected_format == "yes_no":
        lowered = value.casefold()
        return lowered if lowered in {"yes", "no"} else None
    raise ProcedureError("Unknown answer format")


async def execute_step(
    procedure: Procedure,
    state: RunState,
    *,
    read: ReadOperation,
    answer_kind: Literal["answers_question", "clearly_solved", "unclear"] | None = None,
    answer_value: Any = None,
    action_result: Literal["succeeded", "rejected", "needs_check", "blocked"] | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    reference_time: datetime | None = None,
) -> StepResult:
    """Execute exactly one bounded step and return a trace for atomic storage."""
    if state.status not in {"running", "waiting_customer", "waiting_approval"}:
        raise ProcedureError("Run is not active")
    if state.executed_steps >= 50:
        raise ProcedureError("Procedure execution limit reached")
    steps = {step.id: step for step in procedure.steps}
    step = steps.get(state.current_step_id)
    if step is None:
        raise ProcedureError("Current step does not exist in pinned version")
    if state.status == "waiting_customer" and not isinstance(step, Ask):
        raise ProcedureError("Customer response does not match waiting step")
    if state.status == "waiting_approval" and not isinstance(step, Act):
        raise ProcedureError("Action response does not match waiting step")
    new = deepcopy(state)
    new.executed_steps += 1
    started = datetime.now(timezone.utc).isoformat()
    outcome, branch, error = "", None, None
    inputs_summary: dict[str, Any] = {}
    outputs_summary: dict[str, Any] = {}
    output: dict[str, Any] = {}

    if isinstance(step, Ask):
        if state.status == "running":
            new.status = "waiting_customer"
            outcome = "waiting_customer"
            output = {"question": _render(step.question_text, new.variables)}
        else:
            if answer_kind not in {"answers_question", "clearly_solved", "unclear"}:
                raise ProcedureError("Customer reply classification is required")
            if answer_kind == "clearly_solved":
                new.status = "done"
                outcome = "clearly_solved"
                output = {"reply": "Thank you for letting us know."}
            else:
                answer = validate_answer(answer_value, step.expected_format) if answer_kind == "answers_question" else None
                if answer is not None:
                    new.variables[step.save_to_var] = answer
                    new.current_step_id, new.status, outcome = step.next, "running", "answered"
                else:
                    attempts = new.attempts.get(step.id, 0) + 1
                    new.attempts[step.id] = attempts
                    unclear_key = step.id + ":unclear"
                    unclear_count = new.attempts.get(unclear_key, 0)
                    if answer_kind == "unclear":
                        unclear_count += 1
                        new.attempts[unclear_key] = unclear_count
                    if unclear_count >= 2:
                        new.status, outcome = "handed_off", "unclear_reply_handoff"
                        output = {"reason_code": "unclear_customer_reply",
                                  "note": "The customer response remained unclear after a re-ask."}
                    elif attempts >= step.max_attempts:
                        new.current_step_id, new.status, outcome = step.on_fail, "running", "attempts_exhausted"
                    else:
                        outcome = "reask"
                        output = {"question": _render(step.question_text, new.variables)}
    elif isinstance(step, Read):
        inputs_summary = {"connector": step.connector, "operation": step.operation,
                          "input_names": sorted(step.inputs)}
        try:
            args = _inputs(step.inputs, new.variables)
        except ProcedureError:
            new.current_step_id, outcome = step.on_missing, "missing_input"
        else:
            result = None
            for attempt in range(3):
                try:
                    result = await read(step.connector, step.operation, args)
                    break
                except Exception:
                    if attempt == 2:
                        error = "connector_error"
                    else:
                        await sleep(0.1 * (2 ** attempt))
            if error:
                new.current_step_id, outcome = step.on_error, "error"
            elif not result:
                new.current_step_id, outcome = step.on_not_found, "not_found"
            elif not isinstance(result, (dict, list)) or (isinstance(result, list) and any(not isinstance(row, dict) for row in result)):
                new.current_step_id, outcome, error = step.on_error, "error", "invalid_read_result"
            else:
                filtered = _allowed_fields(result, set(step.allowed_fields))
                missing_required = False
                if step.required_fields:
                    rows = filtered if isinstance(filtered, list) else [filtered]
                    missing_required = any(not _has_required(item, path.split("."))
                                           for item in rows for path in step.required_fields)
                if not filtered or missing_required or (isinstance(filtered, list) and not any(filtered)):
                    new.current_step_id, outcome = step.on_missing, "missing_field"
                else:
                    try:
                        if step.derived_fields:
                            if not isinstance(filtered, dict):
                                raise ValueError("Derived fields require an object")
                            filtered = apply_derived_fields(filtered, step.derived_fields,
                                                            reference_time or datetime.now(timezone.utc))
                    except (ValueError, TypeError, OverflowError):
                        new.current_step_id, outcome = step.on_missing, "missing_or_invalid_derived_input"
                    else:
                        new.variables[step.save_to_var] = filtered
                        new.current_step_id, outcome = step.next, "success"
                        outputs_summary = {"saved_to": step.save_to_var,
                                           "allowed_fields": sorted(step.allowed_fields)}
    elif isinstance(step, Decide):
        new.current_step_id = step.default_next
        branch = "default"
        missing: set[str] = set()
        for index, candidate in enumerate(step.branches):
            result = evaluate_condition(candidate.condition, new.variables)
            missing.update(result.missing)
            if result.missing:
                break
            if result.matches:
                new.current_step_id, branch = candidate.next, str(index)
                break
        outcome = "decided"
        if missing:
            error = "missing_or_invalid_condition_input: " + ", ".join(sorted(missing))
    elif isinstance(step, Act):
        inputs_summary = {"action_type": step.action_type, "input_names": sorted(step.inputs)}
        if state.status == "running":
            try:
                params = _inputs(step.inputs, new.variables)
            except ProcedureError:
                new.current_step_id, outcome = step.on_blocked, "missing_input"
            else:
                new.status, outcome = "waiting_approval", "proposal_required"
                output = {"action_type": step.action_type, "params": params}
        else:
            targets = {"succeeded": step.on_approved, "rejected": step.on_rejected,
                       "needs_check": step.on_needs_check, "blocked": step.on_blocked}
            if action_result not in targets:
                raise ProcedureError("Action outcome is required")
            new.current_step_id, new.status, outcome = targets[action_result], "running", action_result
    elif isinstance(step, Reply):
        new.status, outcome = "done", "reply"
        output = {"mode": step.mode, "text": _render(step.text, new.variables) if step.mode == "template" else "",
                  "evidence": deepcopy(new.variables) if step.mode == "draft" else {}}
    elif isinstance(step, Handoff):
        new.status, outcome = "handed_off", "handoff"
        output = {"reason_code": step.reason_code, "note": _render(step.note_template, new.variables)}
    else:
        raise ProcedureError("Unknown step type")
    trace = {"seq": new.executed_steps, "step_id": step.id, "step_type": step.type,
             "started_at": started, "ended_at": datetime.now(timezone.utc).isoformat(),
             "outcome": outcome, "branch_taken": branch, "error": error,
             "inputs_summary": inputs_summary, "outputs_summary": outputs_summary}
    return StepResult(new, trace, output)
