"""Explicit prompt-cache marks for 百炼 (DashScope), where the automatic cache is best-effort.

百炼 caches the start of a request on its own, but a hit is not certain: on SWE-bench tasks
qwen-plus hit about 40% of the input where DeepSeek, with the same requests, hit about 88%.
A `cache_control` mark makes the hit certain for 5 minutes, renewed on each hit; a hit is
billed at 10% of input instead of 20%, writing the new part at 125%
(https://help.aliyun.com/zh/model-studio/explicit-cache-guide, read 2026-12-10).

The rules the marks follow, from that page:
- at most 4 marks, each on a message whose `content` is a list of parts;
- a mark caches everything from the start up to it (tools included), at least 1,024 tokens;
- a lookup goes back at most 20 content blocks from a mark to find what is already cached.

So three marks at most: the system message (the fixed start), the newest message, and the
message that ended the previous request (just before the newest assistant reply). The
last one keeps a hit when a single reply was followed by more than 20 tool results.
A request carrying a mark uses only the explicit cache, so models not on the page's list
(北京 region) are left unmarked and keep the automatic cache.
"""

from __future__ import annotations

from typing import Any

from taw.adapters.provider_quirks import maker_of

MARK = {"type": "ephemeral"}
# Models with explicit cache in the 北京 region, as the page lists them (2026-12-10).
EXPLICIT_MODELS = frozenset(
    {
        "qwen4-max",
        "qwen3.8-max",
        "qwen3.8-max-0902",
        "qwen3.7-max",
        "qwen3.7-max-2026-05-20",
        "qwen3.7-max-2026-06-08",
        "qwen4-35b-a3b",
        "qwen3.8-2.4t-a95b",
        "qwen3.8-27b",
        "qwen3.7-plus",
        "qwen3.7-plus-2026-05-26",
        "qwen3.6-plus",
        "qwen3.5-plus",
        "qwen3.5-plus-2026-04-20",
        "qwen-plus",
        "qwen3.8-flash",
        "qwen3.7-flash",
        "qwen3.7-flash-2026-07-15",
        "qwen3.6-flash",
        "qwen3.5-flash",
        "qwen-flash",
        "qwen3-coder-flash",
        "qwen3-vl-plus",
    }
)


def marks_cache(base_url: str, model: str) -> bool:
    """True when requests to this model should carry explicit cache marks."""
    host_ok = maker_of(base_url) == "dashscope" and "intl" not in base_url
    return host_ok and model.lower() in EXPLICIT_MODELS


def mark_cache(wired: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The same messages with marks on the fixed start and the ends of the last two requests."""
    if not wired:
        return wired
    replies = [i for i, wire in enumerate(wired) if wire["role"] == "assistant"]
    spots = {len(wired) - 1}
    if wired[0]["role"] == "system":
        spots.add(0)
    if replies and replies[-1] > 0:
        spots.add(replies[-1] - 1)
    return [_marked(wire) if i in spots else wire for i, wire in enumerate(wired)]


def _marked(wire: dict[str, Any]) -> dict[str, Any]:
    """The message with a mark on its last text part; unchanged when it has no text to mark."""
    if wire["role"] == "assistant":  # replies are never where a request ends
        return wire
    content = wire.get("content")
    if isinstance(content, str):
        if not content:
            return wire
        return {**wire, "content": [{"type": "text", "text": content, "cache_control": MARK}]}
    if not isinstance(content, list):
        return wire
    texts = [i for i, part in enumerate(content) if part.get("type") == "text" and part.get("text")]
    if not texts:
        return wire
    last = texts[-1]
    parts = [
        {**part, "cache_control": MARK} if i == last else part for i, part in enumerate(content)
    ]
    return {**wire, "content": parts}
