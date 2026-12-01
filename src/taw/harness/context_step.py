"""The `context` node: the context safety net before each model call (design.md 5.1, TAW 5.7).

Runs after every tool round, so the resumed path runs it too. A cleared call is
released from duplicate blocking so the model can follow the placeholder and read
it again; calls with side effects are never cleared, so their blocking stays.
"""

from __future__ import annotations

from typing import Any

from taw.domain.budget import input_limit
from taw.domain.context import Compaction, compact_tool_history, tool_tokens, window_tokens
from taw.domain.messages import ToolCall, without_provider_blocks
from taw.domain.tools import ToolFailure, call_fingerprint
from taw.harness.state import AgentState, RunDeps, contract_of, model_of, output_limit
from taw.tools.disclosure import offered_specs


def context_node(state: AgentState, deps: RunDeps) -> dict[str, Any]:
    settings = deps.compaction
    if settings is None or state["status"] != "running":
        return {}
    budget = contract_of(state).budget
    scale = state.get("context_scale", 1.0)
    window = window_tokens(
        context_limit=model_of(deps, state).context_limit_tokens,
        max_output=output_limit(state, deps),
        input_limit=input_limit(budget, state["counters"]),
        tools=tool_tokens(
            offered_specs(deps.catalog, state["active_tools"], state.get("deferred_tools") or {})
        ),
        scale=scale,
    )
    result = compact_tool_history(
        state["messages"],
        settings,
        window,
        is_clearable=lambda name: _rereadable(deps, name),
        reread_arguments=lambda call: _ran_with(deps, call),
    )
    if not result.cleared and not result.over_window:
        return {}
    released = {call_fingerprint(c.tool_name, c.reread_arguments) for c in result.cleared}
    deps.store.append(state["task_id"], "context.compacted", _payload(result, window, scale))
    # Anthropic thinking blocks are bound to the history they were made on: once a tool
    # result is cleared they would be refused, so every one is dropped (design.md 5.21).
    messages = without_provider_blocks(result.messages) if result.cleared else result.messages
    return {
        "messages": messages,
        "seen_calls": [f for f in state["seen_calls"] if f not in released],
    }


def _rereadable(deps: RunDeps, name: str) -> bool:
    manifest = deps.catalog.manifest(name)
    return manifest is not None and manifest.rereadable


def _ran_with(deps: RunDeps, call: ToolCall) -> dict[str, Any]:
    """The arguments as executed (defaults filled in), so the fingerprint matches."""
    try:
        return deps.catalog.validate(call["name"], call["arguments"]).model_dump()
    except ToolFailure:
        return dict(call["arguments"])


def _payload(result: Compaction, window: int, scale: float) -> dict[str, Any]:
    return {
        "reason": result.reason,
        "before_estimated_tokens": result.before_tokens,
        "after_estimated_tokens": result.after_tokens,
        "window_tokens": window,
        "scale": round(scale, 4),
        "over_window": result.over_window,
        "cleared": [
            {
                "tool_call_id": c.tool_call_id,
                "tool_name": c.tool_name,
                "estimated_tokens": c.estimated_tokens,
            }
            for c in result.cleared
        ],
        # Context Debt (TAW 5.7): what was dropped and where the original lives.
        "context_debt": [
            {
                "content_ref": f"tool-call:{c.tool_call_id}",
                "reason": "compressed",
                "estimated_tokens": max(1, c.estimated_tokens),
            }
            for c in result.cleared
        ],
    }
