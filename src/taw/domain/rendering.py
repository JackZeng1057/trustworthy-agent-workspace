"""How a tool result is written for the model (design.md 9.40).

As JSON, a file's text pays for an escape at every newline, quote and backslash:
the same 48-line Python file measured 531 tokens inside JSON and 458 as plain text.
So multi-line strings leave the JSON: the other fields stay a one-line JSON head,
and each such string follows as a block under a `--- name ---` line, as it is.
"""

from __future__ import annotations

import json
from typing import Any


def tool_text(value: Any) -> str:
    """`value` as the model reads it: a JSON head plus raw blocks for multi-line strings."""
    if not isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    head, blocks = _split(value, "")
    if not blocks:
        return json.dumps(value, ensure_ascii=False)
    parts = [json.dumps(head, ensure_ascii=False)]
    parts += [f"--- {name} ---\n{text}" for name, text in blocks]
    return "\n".join(parts)


def _split(value: dict[str, Any], prefix: str) -> tuple[dict[str, Any], list[tuple[str, str]]]:
    """Multi-line strings out of `value` and of the dicts directly in it."""
    head: dict[str, Any] = {}
    blocks: list[tuple[str, str]] = []
    for key, item in value.items():
        if isinstance(item, str) and "\n" in item:
            blocks.append((prefix + key, item))
        elif isinstance(item, dict) and not prefix:
            inner, found = _split(item, f"{key}.")
            head[key] = inner
            blocks += found
        else:
            head[key] = item
    return head, blocks
