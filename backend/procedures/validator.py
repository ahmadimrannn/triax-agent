"""Validate procedure graphs before saving or publishing them."""

import re
from dataclasses import dataclass, field
from typing import Any, Mapping

from pydantic import ValidationError

from procedures.conditions import InvalidCondition, evaluate_condition
from procedures.models import Act, Ask, Decide, Handoff, Procedure, Read, Reply


@dataclass
class ValidationReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return not self.errors


def _targets(step: Any) -> list[str]:
    if isinstance(step, Ask):
        return [step.next, step.on_fail]
    if isinstance(step, Read):
        return [step.next, step.on_not_found, step.on_error, step.on_missing]
    if isinstance(step, Decide):
        return [branch.next for branch in step.branches] + [step.default_next]
    if isinstance(step, Act):
        return [step.on_approved, step.on_rejected, step.on_needs_check, step.on_blocked]
    return []


def _numbers(value: Any) -> set[str]:
    result: set[str] = set()
    pending = [value]
    seen: set[int] = set()
    while pending:
        current = pending.pop()
        if isinstance(current, bool) or current is None:
            continue
        if isinstance(current, (int, float)):
            result.add(str(current))
        elif isinstance(current, str):
            result.update(re.findall(r"(?<![\w.])-?\d+(?:\.\d+)?(?![\w.])", current))
        elif isinstance(current, (list, dict)) and id(current) not in seen:
            seen.add(id(current))
            pending.extend(current.values() if isinstance(current, dict) else current)
    return result


def _condition_numbers(condition: Any) -> set[str]:
    """Collect numeric constants, excluding names and operators in the tree."""
    found: set[str] = set()
    pending = [condition]
    while pending:
        node = pending.pop()
        if isinstance(node, dict):
            if set(node) == {"const"}:
                value = node["const"]
                values = value if isinstance(value, list) else [value]
                found.update(str(item) for item in values
                             if isinstance(item, (int, float)) and not isinstance(item, bool))
            else:
                pending.extend(node.values())
        elif isinstance(node, list):
            pending.extend(node)
    return found


def validate_procedure(
    definition: dict[str, Any],
    *,
    read_operations: Mapping[str, set[str]],
    action_types: set[str],
    description: str = "",
) -> ValidationReport:
    """Fail closed when the caller has not supplied a trusted operation catalog."""
    report = ValidationReport()
    try:
        procedure = Procedure.model_validate(definition)
    except ValidationError as exc:
        report.errors.extend(f"{'.'.join(map(str, item['loc']))}: {item['msg']}" for item in exc.errors())
        return report

    steps = {step.id: step for step in procedure.steps}
    if len(steps) != len(procedure.steps):
        report.errors.append("Step ids must be unique")
    if procedure.start_step_id not in steps:
        report.errors.append("Start step does not exist")
    condition_numbers: set[str] = set()
    for step in procedure.steps:
        for target in _targets(step):
            if target not in steps:
                report.errors.append(f"{step.id}: target {target!r} does not exist")
        if isinstance(step, Read) and step.operation not in read_operations.get(step.connector, set()):
            report.errors.append(f"{step.id}: connector operation is not an allowed read")
        if isinstance(step, Read):
            for path in step.required_fields:
                if path not in step.allowed_fields:
                    report.errors.append(f"{step.id}: required field {path!r} is not allowlisted")
            for name, spec in step.derived_fields.items():
                if not name.isidentifier() or name in step.allowed_fields:
                    report.errors.append(f"{step.id}: invalid derived output name {name!r}")
                for path in (spec.source, spec.currency_source):
                    if path is not None and path not in step.allowed_fields and not (
                        spec.function == "count" and any(field.startswith(path + ".") for field in step.allowed_fields)
                    ):
                        report.errors.append(f"{step.id}: derived input {path!r} is not allowlisted")
                if spec.function == "cents_to_display" and not spec.currency_source:
                    report.errors.append(f"{step.id}: currency source is required")
        if isinstance(step, Act) and step.action_type not in action_types:
            report.errors.append(f"{step.id}: unknown action type")
        if isinstance(step, Reply) and step.mode == "template" and not step.text:
            report.errors.append(f"{step.id}: template text is required")
        if isinstance(step, Decide):
            for branch in step.branches:
                try:
                    evaluate_condition(branch.condition, {})
                except InvalidCondition as exc:
                    report.errors.append(f"{step.id}: {exc}")
                condition_numbers.update(_condition_numbers(branch.condition))

    visited: set[str] = set()
    active: set[str] = set()

    def visit(step_id: str) -> None:
        if step_id in active:
            report.errors.append(f"Cycle includes step {step_id}")
            return
        if step_id in visited or step_id not in steps:
            return
        visited.add(step_id)
        active.add(step_id)
        step = steps[step_id]
        targets = _targets(step)
        if not targets and not isinstance(step, (Reply, Handoff)):
            report.errors.append(f"{step_id}: path does not end in a reply or handoff")
        for target in targets:
            visit(target)
        active.remove(step_id)

    visit(procedure.start_step_id)
    for step_id in sorted(steps.keys() - visited):
        report.errors.append(f"Unreachable step: {step_id}")
    if description:
        described = set(re.findall(r"(?<![\w.])-?\d+(?:\.\d+)?(?![\w.])", description))
        for number in sorted(described - condition_numbers):
            report.warnings.append(f"Number {number} appears in the description but not a condition")
        for number in sorted(condition_numbers - described):
            report.warnings.append(f"Number {number} appears in a condition but not the description")
    return report
