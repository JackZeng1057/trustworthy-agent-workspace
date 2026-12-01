"""The JSON Schema the model sees, trimmed to what helps it call the tool (design.md 4.4).

Validation still uses the full Pydantic model (extra fields forbidden, lengths
checked), so dropping titles and housekeeping keywords here costs no safety;
it only stops paying for them on every model call.
"""

from __future__ import annotations

from typing import Any

# Keywords the model does not need: validation enforces them on the server side.
_DROP = frozenset({"title", "additionalProperties", "minLength", "maxLength"})


def compact_schema(schema: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in schema.items():
        trivial = (key == "default" and value is None) or (key == "minimum" and value == 0)
        if key in _DROP or trivial:
            continue
        if key == "properties":
            out[key] = {name: compact_schema(_optional(prop)) for name, prop in value.items()}
        elif key == "required" and not value:
            continue
        else:
            out[key] = value
    return out


def _optional(prop: dict[str, Any]) -> dict[str, Any]:
    """`anyOf: [X, null]` becomes X: leaving an optional argument out already means null."""
    variants = prop.get("anyOf")
    if isinstance(variants, list) and len(variants) == 2 and {"type": "null"} in variants:
        inner = next(v for v in variants if v != {"type": "null"})
        return {**{k: v for k, v in prop.items() if k != "anyOf"}, **inner}
    return prop
