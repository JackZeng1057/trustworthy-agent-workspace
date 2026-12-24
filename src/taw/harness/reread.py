"""Which earlier reads may run again after files changed (design.md 9.87).

An identical read is refused because its result is already above. Once a file was
changed that result is the old text, so the refusal told the model to trust it, and
"read it again" after a stale proposal could not be followed at all.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Any

from taw.domain.messages import ToolCall
from taw.domain.tools import ToolFailure, call_fingerprint
from taw.harness.state import AgentState, RunDeps


def ran_with(deps: RunDeps, call: ToolCall) -> dict[str, Any]:
    """The arguments as executed (defaults filled in), so the fingerprint matches."""
    try:
        return deps.catalog.validate(call["name"], call["arguments"]).model_dump()
    except ToolFailure:
        return dict(call["arguments"])


def forget_changed(state: AgentState, deps: RunDeps, changed: list[str]) -> list[str]:
    """The seen calls, without those that looked at a file in `changed`."""
    if not changed:
        return state["seen_calls"]
    old: set[str] = set()
    for message in state["messages"]:
        for call in message.get("tool_calls") or []:
            arguments = ran_with(deps, call)
            if any(_looked_at(arguments, path) for path in changed):
                old.add(call_fingerprint(call["name"], arguments))
    return [seen for seen in state["seen_calls"] if seen not in old]


def _looked_at(arguments: dict[str, Any], changed: str) -> bool:
    """A call that names no path (a search, git status) may have seen any file."""
    path = arguments.get("path")
    if not isinstance(path, str):
        return True
    return PurePosixPath(changed).is_relative_to(PurePosixPath(path))
