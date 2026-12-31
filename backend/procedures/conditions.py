"""Evaluate procedure conditions without executing customer-supplied code."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


class InvalidCondition(ValueError):
    """The condition does not conform to the procedure condition language."""


@dataclass(frozen=True)
class ConditionResult:
    matches: bool
    missing: tuple[str, ...] = ()


def _operand(node: Any, variables: Mapping[str, Any]) -> tuple[Any, str | None]:
    if not isinstance(node, dict) or len(node) != 1:
        raise InvalidCondition("Operand must contain exactly one var or const")
    if "const" in node:
        return node["const"], None
    path = node.get("var")
    if not isinstance(path, str) or not path or any(not part for part in path.split(".")):
        raise InvalidCondition("Variable must be a nonempty dotted path")
    value: Any = variables
    for part in path.split("."):
        if not isinstance(value, Mapping) or part not in value:
            return None, path
        value = value[part]
    return (value, path) if value is None else (value, None)


def evaluate_condition(condition: Any, variables: Mapping[str, Any]) -> ConditionResult:
    """Return the result and missing inputs so callers can include them in a trace.

    A missing value makes the whole condition false, including under `not`.
    This prevents an absent customer fact from selecting a positive branch.
    """
    def evaluate(node: Any) -> tuple[bool, set[str]]:
        if not isinstance(node, dict) or not isinstance(node.get("op"), str):
            raise InvalidCondition("Condition must be an object with an op")
        op = node["op"]
        if op in {"and", "or"}:
            if set(node) != {"op", "args"} or not isinstance(node["args"], list) or not node["args"]:
                raise InvalidCondition(f"{op} requires a nonempty args list")
            results = [evaluate(child) for child in node["args"]]
            missing = set().union(*(item[1] for item in results))
            return (all(item[0] for item in results) if op == "and" else any(item[0] for item in results)), missing
        if op == "not":
            if set(node) != {"op", "arg"}:
                raise InvalidCondition("not requires one arg")
            result, missing = evaluate(node["arg"])
            return not result, missing
        if op == "exists":
            if set(node) != {"op", "arg"}:
                raise InvalidCondition("exists requires one arg")
            value, missing = _operand(node["arg"], variables)
            return value is not None and missing is None, set()
        if op not in {"eq", "neq", "lt", "lte", "gt", "gte", "in"}:
            raise InvalidCondition(f"Unknown condition op: {op}")
        if set(node) != {"op", "left", "right"}:
            raise InvalidCondition(f"{op} requires left and right operands")
        left, left_missing = _operand(node["left"], variables)
        right, right_missing = _operand(node["right"], variables)
        missing = {item for item in (left_missing, right_missing) if item is not None}
        if missing or left is None or right is None:
            return False, missing or {"null operand"}
        if op == "in":
            if not isinstance(right, list):
                return False, {"in requires a list"}
            if any(type(item) is not type(left) for item in right):
                return False, {"incompatible operand types"}
        elif type(left) is not type(right):
            return False, {"incompatible operand types"}
        try:
            if op == "eq": result = left == right
            elif op == "neq": result = left != right
            elif op == "lt": result = left < right
            elif op == "lte": result = left <= right
            elif op == "gt": result = left > right
            elif op == "gte": result = left >= right
            else: result = left in right
        except (TypeError, ValueError):
            return False, {"incompatible operand types"}
        return bool(result), missing

    matches, missing = evaluate(condition)
    return ConditionResult(matches and not missing, tuple(sorted(missing)))
