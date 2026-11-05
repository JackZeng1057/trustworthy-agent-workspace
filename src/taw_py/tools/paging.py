"""Byte-bounded paging over a stored Artifact."""

from __future__ import annotations

import json
from typing import Any


def page(content: str, offset: int, envelope: dict[str, Any], budget: int) -> dict[str, Any]:
    """Largest slice from `offset` whose JSON page fits in `budget` bytes.

    Python strings index code points, so a slice never splits a character; the
    size check runs on the serialized page, so JSON escapes are counted too.
    """
    if offset < 0 or offset > len(content):
        raise ValueError(f"offset {offset} is outside 0..{len(content)}")

    def body(count: int) -> dict[str, Any]:
        end = offset + count
        return {
            **envelope,
            "offset": offset,
            "content": content[offset:end],
            "next_offset": None if end >= len(content) else end,
            "total_chars": len(content),
        }

    def fits(count: int) -> bool:
        return len(json.dumps(body(count), ensure_ascii=False).encode()) <= budget

    low, high = 0, len(content) - offset
    while low < high:
        mid = (low + high + 1) // 2
        if fits(mid):
            low = mid
        else:
            high = mid - 1
    if low == 0 and offset < len(content):
        raise ValueError("Page budget too small to make progress")
    return body(low)
