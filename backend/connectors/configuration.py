"""Expand named connector operations into individual runner calls."""

import re


def expand_operations(kind: str, config: dict) -> list[tuple[str, dict]]:
    """Preserve older single-operation settings and validate operation names."""
    collection = "endpoints" if kind == "rest" else "queries"
    named = config.get(collection)
    if named is None:
        return [("", config)]
    if (kind == "rest" and ({"endpoint", "mapping"} & config.keys())) or (kind == "sql" and ({"query", "field_types"} & config.keys())):
        raise ValueError("Do not mix named and single operations")
    if not isinstance(named, dict) or not named or len(named) > 20:
        raise ValueError("Named operations must be a nonempty object")
    result = []
    for name, value in named.items():
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", name) or not isinstance(value, dict):
            raise ValueError("Invalid operation name")
        shared = {key: item for key, item in config.items() if key != collection}
        if kind == "rest":
            if set(value) - {"method", "path", "body", "mapping"} or "mapping" not in value:
                raise ValueError("Invalid REST endpoint")
            shared["endpoint"] = {key: item for key, item in value.items() if key != "mapping"}
            shared["mapping"] = value["mapping"]
        elif kind == "sql":
            if set(value) != {"query", "field_types"}:
                raise ValueError("Invalid SQL query")
            shared.update(value)
        else:
            raise ValueError("Unknown connector kind")
        result.append((name, shared))
    return result
