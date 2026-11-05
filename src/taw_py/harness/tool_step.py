"""The `tools` node: run each call of the last turn under governance (agent.md 4.4)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from taw_py.adapters.workspace import Workspace
from taw_py.domain.budget import BudgetExceeded, Counters, before_tool_call
from taw_py.domain.messages import Message, ToolCall, tool
from taw_py.domain.tools import ToolFailure
from taw_py.harness.state import AgentState, RunDeps, contract_of
from taw_py.tools.builtin import READ_ARTIFACT
from taw_py.tools.catalog import ToolContext


def tools_node(state: AgentState, deps: RunDeps) -> dict[str, Any]:
    contract = contract_of(state)
    root = contract.workspace_root
    context = ToolContext(state["task_id"], deps.store, Workspace(root) if root else None)
    turn = _Turn(state, deps, context)
    last = state["messages"][-1]
    for call in last.get("tool_calls", []):
        try:
            turn.counters = before_tool_call(contract.budget, turn.counters)
        except BudgetExceeded as error:
            return turn.update(status="budget_exceeded", error=str(error))
        turn.run(call)
    return turn.update()


class _Turn:
    """Accumulates one tool round so every call gets exactly one tool message."""

    def __init__(self, state: AgentState, deps: RunDeps, context: ToolContext) -> None:
        self.deps, self.context = deps, context
        self.task_id = state["task_id"]
        self.messages: list[Message] = list(state["messages"])
        self.active: list[str] = list(state["active_tools"])
        self.seen: list[str] = list(state["seen_calls"])
        self.counters: Counters = state["counters"]

    def run(self, call: ToolCall) -> None:
        try:
            content = self._execute(call)
        except (ToolFailure, OSError, ValueError) as error:  # the model can choose again
            content = json.dumps({"error": str(error)[:2_000]}, ensure_ascii=False)
            self.deps.store.append(
                self.task_id, "tool.completed",
                {"tool_call_id": call["id"], "name": call["name"], "failed": True,
                 "error": str(error)[:2_000]},
            )  # fmt: skip
        self.messages.append(tool(call["id"], content))

    def _execute(self, call: ToolCall) -> str:
        catalog = self.deps.catalog
        parsed = catalog.validate(call["name"], call["arguments"])
        manifest = catalog.manifest(call["name"])
        fingerprint = _fingerprint(call["name"], parsed.model_dump())
        if manifest and manifest.rereadable and fingerprint in self.seen:
            raise ToolFailure(
                f"Identical call to {call['name']} was already made and returned above. "
                "Use that result, change the arguments, or answer without it."
            )
        self.deps.store.append(
            self.task_id, "tool.called",
            {"tool_call_id": call["id"], "name": call["name"], "input": parsed.model_dump()},
        )  # fmt: skip
        result = catalog.execute(call["name"], parsed, self.context)
        self.seen.append(fingerprint)
        if result.truncated and READ_ARTIFACT not in self.active:
            self.active.append(READ_ARTIFACT)  # the preview points to it (TAW 5.7.3)
        self.deps.store.append(
            self.task_id, "tool.completed",
            {"tool_call_id": call["id"], "name": call["name"], "byte_size": result.byte_size,
             "truncated": result.truncated, "artifact_id": result.artifact_id,
             "result": result.content},
        )  # fmt: skip
        return json.dumps(result.content, ensure_ascii=False)

    def update(self, **extra: Any) -> dict[str, Any]:
        return {
            "messages": self.messages,
            "active_tools": self.active,
            "seen_calls": self.seen,
            "counters": self.counters,
            **extra,
        }


def _fingerprint(name: str, arguments: dict[str, Any]) -> str:
    canonical = json.dumps(arguments, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(f"{name}:{canonical}".encode()).hexdigest()
