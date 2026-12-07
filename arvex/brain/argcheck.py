"""The light check of a tool call's arguments against the tool's schema."""

from __future__ import annotations

_JSON_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool,
               "array": list, "object": dict}


def _type_problem(spec: dict, value) -> str:
    kind = spec.get("type")
    expected = _JSON_TYPES.get(kind) if isinstance(kind, str) else None  # skip union types
    if expected is None:
        return ""
    wrong_bool = isinstance(value, bool) and kind in ("integer", "number")
    return f"should be {kind}" if wrong_bool or not isinstance(value, expected) else ""


def _check_args(schema: dict, args, strict: bool = False) -> str:
    """A light check of required keys and basic types; returns a problem or ''.

    `strict` (a local brain's call, #50) also refuses keys the schema doesn't name, values outside an enum and
    array items of the wrong type. Claude's calls keep the light check."""
    if not isinstance(args, dict):
        return "arguments must be an object"
    for key in schema.get("required", []):
        if key not in args:
            return f"missing {key!r}"
    props = schema.get("properties", {})
    if strict:
        extra = next((key for key in args if key not in props), None)
        if extra is not None:
            return f"unknown argument {str(extra)[:40]!r}"
    for key, spec in props.items():
        if key not in args:
            continue
        value = args[key]
        problem = _type_problem(spec, value)
        if problem:
            return f"{key!r} {problem}"
        if not strict:
            continue
        if "enum" in spec and value not in spec["enum"]:
            return f"{key!r} must be one of {', '.join(map(str, spec['enum']))}"
        items = spec.get("items")
        if isinstance(value, list) and isinstance(items, dict):
            if any(_type_problem(items, v) for v in value):
                return f"each of {key!r} should be {items.get('type')}"
    return ""
