"""Context safety net: collapse old, large, re-readable tool results (agent.md 5.1; TAW 5.7).

Pure functions over provider-neutral messages. The harness decides when they run;
nothing here knows about LangGraph or a provider.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from taw_py.domain.attachments import IMAGE_TOKENS
from taw_py.domain.messages import Message, ModelRequest, ToolCall, ToolSpec, Usage

CLEARED_MARKER = '{"cleared":true,'
# Share of the available input the messages may fill before old results are
# collapsed. Counts here are estimates, so the line sits below the real limit.
WINDOW_FILL_RATIO = 0.85
MAX_CONTEXT_TOKENS = 1_000_000
# Calibration only ever moves the line earlier, and never by more than 4x.
MAX_SCALE = 4.0

Reason = Literal["none", "trigger", "window"]


@dataclass(frozen=True)
class CompactionSettings:
    """`trigger_tokens`: collapse once this much is clearable, even far from the window."""

    keep_recent: int = 1
    min_clear_tokens: int = 1_000
    trigger_tokens: float = math.inf


# Default is a safety net, not a saver: below the line requests are unchanged.
# Measured on DeepSeek (TAW 5.7.4), collapsing pages early cut input by 74-80% but
# the model did not carry running totals, so cross-page counts failed 0/6.
DEFAULT_COMPACTION = CompactionSettings()
# Opt-in, for models that keep notes beside their tool calls. What breaks the
# prefix cache is how far back a change sits, not how often (TAW 5.7.1).
EAGER_COMPACTION = CompactionSettings(trigger_tokens=8_000)


@dataclass(frozen=True)
class ClearedResult:
    tool_call_id: str
    tool_name: str
    estimated_tokens: int
    reread_arguments: dict[str, Any]


@dataclass(frozen=True)
class Compaction:
    messages: list[Message]
    cleared: tuple[ClearedResult, ...]
    before_tokens: int
    after_tokens: int
    reason: Reason
    over_window: bool


def estimate_tokens(text: str) -> int:
    """TAW's estimate: four ASCII characters, or one other character, per token."""
    ascii_count = len(text.encode("ascii", "ignore"))
    return math.ceil(ascii_count / 4) + (len(text) - ascii_count)


def message_tokens(message: Message) -> int:
    calls = message.get("tool_calls")
    extra = estimate_tokens(json.dumps(calls, ensure_ascii=False)) if calls else 0
    images = len(message.get("images") or message.get("image_urls") or [])
    documents = message.get("document_tokens", 0)
    return estimate_tokens(message.get("content", "")) + extra + images * IMAGE_TOKENS + documents


def tool_tokens(specs: Sequence[ToolSpec]) -> int:
    return estimate_tokens(json.dumps([spec.model_dump() for spec in specs], ensure_ascii=False))


def request_tokens(request: ModelRequest) -> int:
    return sum(message_tokens(m) for m in request.messages) + tool_tokens(request.tools)


def calibrate(previous: float, estimate: int, usage: Usage) -> float:
    """Provider-counted input per estimated token; ASCII/4 runs 25-50% low on logs (TAW 5.7.5)."""
    if usage.source != "provider" or usage.input_tokens <= 0 or estimate <= 0:
        return previous
    return min(MAX_SCALE, max(1.0, usage.input_tokens / estimate))


def window_tokens(
    *, context_limit: int, max_output: int, input_limit: int, tools: int, scale: float
) -> int:
    """Estimated message budget for the next call: the filled share, minus tool definitions."""
    window = min(context_limit, MAX_CONTEXT_TOKENS)
    available = min(input_limit, max(0, window - min(window, max_output)))
    return max(0, math.floor(available * WINDOW_FILL_RATIO / max(1.0, scale)) - tools)


def is_cleared(content: str) -> bool:
    return content.startswith(CLEARED_MARKER)


def compact_tool_history(
    messages: Sequence[Message],
    settings: CompactionSettings,
    window: int,
    *,
    is_clearable: Callable[[str], bool],
    reread_arguments: Callable[[ToolCall], dict[str, Any]],
) -> Compaction:
    """Replace old, large, re-readable tool results with a placeholder saying how to reread.

    Every tool call keeps exactly one tool message, the input is not modified, and
    system, user and assistant text is never touched.
    """
    work = _Work(messages, settings, is_clearable, reread_arguments)
    before = sum(work.tokens)
    regular = work.candidates(settings.keep_recent)
    reason: Reason = "none"
    if before > window:
        reason = "window"
    elif regular and sum(work.tokens[i] for i in regular) >= settings.trigger_tokens:
        reason = "trigger"
    if reason == "none":
        return Compaction(list(messages), (), before, before, "none", False)
    work.clear(regular)
    if reason == "window" and sum(work.tokens) > window:
        work.clear(work.candidates(0))
    after = sum(work.tokens)
    return Compaction(work.messages, tuple(work.cleared), before, after, reason, after > window)


class _Work:
    def __init__(
        self,
        messages: Sequence[Message],
        settings: CompactionSettings,
        is_clearable: Callable[[str], bool],
        reread_arguments: Callable[[ToolCall], dict[str, Any]],
    ) -> None:
        self.messages = list(messages)
        self.tokens = [message_tokens(m) for m in messages]
        self.cleared: list[ClearedResult] = []
        self._settings, self._clearable, self._reread = settings, is_clearable, reread_arguments
        self._calls = {c["id"]: c for m in messages for c in m.get("tool_calls", [])}

    def candidates(self, keep_recent: int) -> list[int]:
        tools = [i for i, m in enumerate(self.messages) if m.get("role") == "tool"]
        # Results after the last assistant message have not been seen by the model
        # yet; one turn may carry several parallel calls (TAW 5.7.2, item 1).
        seen_up_to = max(
            (i for i, m in enumerate(self.messages) if m.get("role") == "assistant"), default=-1
        )
        older = tools[: max(0, len(tools) - max(0, keep_recent))]
        return [i for i in older if i < seen_up_to and self._eligible(i)]

    def _eligible(self, index: int) -> bool:
        message = self.messages[index]
        call = self._calls.get(message.get("tool_call_id", ""))
        return (
            call is not None
            and not is_cleared(message.get("content", ""))
            and self.tokens[index] >= self._settings.min_clear_tokens
            and self._clearable(call["name"])
        )

    def clear(self, indexes: list[int]) -> None:
        for index in indexes:
            message = self.messages[index]
            call = self._calls[message["tool_call_id"]]
            arguments = self._reread(call)
            content = _placeholder(call["name"], message.get("content", ""), arguments)
            self.messages[index] = {**message, "content": content}
            self.cleared.append(
                ClearedResult(call["id"], call["name"], self.tokens[index], arguments)
            )
            self.tokens[index] = estimate_tokens(content)


def _placeholder(name: str, content: str, arguments: dict[str, Any]) -> str:
    body = json.dumps(
        {
            "tool": name,
            "bytes": len(content.encode()),
            "reread": {"tool": name, "arguments": arguments},
            "note": "Earlier tool result collapsed to save context. Reread only if still needed.",
        },
        ensure_ascii=False,
    )
    return CLEARED_MARKER + body[1:]
