"""The `tools` node: run each call of the last turn under governance (agent.md 4.4)."""

from __future__ import annotations

import json
from typing import Any

from taw_py.adapters.workspace import Workspace
from taw_py.domain.budget import BudgetExceeded, Counters, before_tool_call
from taw_py.domain.memory import scopes_for
from taw_py.domain.messages import Message, ToolCall, tool
from taw_py.domain.tools import ToolFailure, call_fingerprint
from taw_py.enterprise.service import EnterpriseDenied
from taw_py.harness.state import AgentState, RunDeps, contract_of
from taw_py.tools.action_tools import ACTION_TOOLS
from taw_py.tools.builtin import READ_ARTIFACT
from taw_py.tools.catalog import ToolContext
from taw_py.tools.memory_tools import PROPOSE_MEMORY
from taw_py.tools.skill_tools import PROPOSE_SKILL


def tools_node(state: AgentState, deps: RunDeps) -> dict[str, Any]:
    contract = contract_of(state)
    root = contract.workspace_root
    searcher = deps.retrieval.for_workspace(root) if deps.retrieval and root else None
    context = ToolContext(
        task_id=state["task_id"], artifacts=deps.store, workspace=Workspace(root) if root else None,
        searcher=searcher, actions=deps.actions, autonomy=contract.autonomy,
        memory=deps.memory if contract.memory else None, scopes=scopes_for(root),
        skills=deps.skills if contract.skills else None,
    )  # fmt: skip
    turn = _Turn(state, deps, context, contract.principal)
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

    def __init__(self, state: AgentState, deps: RunDeps, context: ToolContext,
                 principal: str | None) -> None:  # fmt: skip
        self.deps, self.context, self.principal = deps, context, principal
        self.task_id = state["task_id"]
        self.messages: list[Message] = list(state["messages"])
        self.active: list[str] = list(state["active_tools"])
        self.seen: list[str] = list(state["seen_calls"])
        self.counters: Counters = state["counters"]
        self.pending: list[dict[str, str]] = list(state.get("pending_actions") or [])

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
        fingerprint = call_fingerprint(call["name"], parsed.model_dump())
        if manifest and manifest.rereadable and fingerprint in self.seen:
            raise ToolFailure(
                f"Identical call to {call['name']} was already made and returned above. "
                "Use that result, change the arguments, or answer without it."
            )
        self._authorize(call["name"])
        self.deps.store.append(
            self.task_id, "tool.called",
            {"tool_call_id": call["id"], "name": call["name"],
             "input": _logged(call["name"], parsed.model_dump())},
        )  # fmt: skip
        result = catalog.execute(call["name"], parsed, self.context)
        self.seen.append(fingerprint)
        if result.truncated and READ_ARTIFACT not in self.active:
            self.active.append(READ_ARTIFACT)  # the preview points to it (TAW 5.7.3)
        if call["name"] in ACTION_TOOLS:  # settled by the approval node (agent.md 5.6)
            self.pending.append({"tool_call_id": call["id"],
                                 "action_id": result.content["action_id"]})  # fmt: skip
            self.deps.store.append(self.task_id, "action.proposed", dict(result.content))
        if call["name"] == PROPOSE_MEMORY:  # waits for the person's review (agent.md 5.7)
            self.deps.store.append(self.task_id, "memory.proposed", dict(result.content))
        if call["name"] == PROPOSE_SKILL and "proposal_id" in result.content:  # agent.md 5.10
            self.deps.store.append(self.task_id, "skill.proposed", dict(result.content))
        self.deps.store.append(
            self.task_id, "tool.completed",
            {"tool_call_id": call["id"], "name": call["name"], "byte_size": result.byte_size,
             "truncated": result.truncated, "artifact_id": result.artifact_id,
             "result": result.content},
        )  # fmt: skip
        return json.dumps(result.content, ensure_ascii=False)

    def _authorize(self, name: str) -> None:
        """Checked again at the call: the policy may have changed since the task started."""
        enterprise = self.deps.enterprise
        decision = enterprise.tool(self.principal, name) if enterprise else None
        if decision is not None and not decision.allowed:
            self.deps.store.append(self.task_id, "enterprise.denied", decision.model_dump())
            raise ToolFailure(str(EnterpriseDenied(decision)))

    def update(self, **extra: Any) -> dict[str, Any]:
        return {
            "messages": self.messages,
            "active_tools": self.active,
            "seen_calls": self.seen,
            "counters": self.counters,
            "pending_actions": self.pending,
            **extra,
        }


def _logged(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Arguments as the event log keeps them: a proposal's text lives in its action record."""
    if name not in ACTION_TOOLS:
        return arguments
    return {key: value if key == "path" else {"chars": len(str(value))}
            for key, value in arguments.items()}  # fmt: skip
