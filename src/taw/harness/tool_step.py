"""The `tools` node: run each call of the last turn under governance (design.md 4.4)."""

from __future__ import annotations

import json
from typing import Any

from taw.adapters.workspace import Workspace
from taw.domain.budget import BudgetExceeded, Counters, before_tool_call
from taw.domain.contract import TaskContract
from taw.domain.messages import Message, ToolCall, tool
from taw.domain.rendering import tool_text
from taw.domain.tools import ToolFailure, ToolResult, call_fingerprint
from taw.enterprise.service import EnterpriseDenied
from taw.harness.call_step import propose_call, proposed_text
from taw.harness.delegate_step import run_helpers
from taw.harness.state import AgentState, RunDeps, contract_of, memory_scopes
from taw.tools.action_tools import ACTION_TOOLS, summary
from taw.tools.builtin import READ_ARTIFACT
from taw.tools.catalog import ToolCatalog, ToolContext
from taw.tools.delegate_tool import DELEGATE, DelegateInput
from taw.tools.disclosure import MORE_TOOLS, group_of, unlock
from taw.tools.memory_tools import PROPOSE_MEMORY
from taw.tools.skill_tools import PROPOSE_SKILL


def gated(catalog: ToolCatalog, name: str) -> bool:
    """Each call waits for a person (design.md 5.3): never offered to an observe task."""
    manifest = catalog.manifest(name)
    return manifest is not None and manifest.requires_approval


def tools_node(state: AgentState, deps: RunDeps) -> dict[str, Any]:
    contract = contract_of(state)
    root = contract.workspace_root
    searcher = deps.retrieval.for_workspace(root) if deps.retrieval and root else None
    context = ToolContext(
        task_id=state["task_id"],
        artifacts=deps.store,
        workspace=Workspace(root) if root else None,
        searcher=searcher,
        actions=deps.actions,
        autonomy=contract.autonomy,
        memory=deps.memory if contract.memory else None,
        scopes=memory_scopes(contract, deps),
        skills=deps.skills if contract.skills else None,
        check_lease=deps.check_lease,
    )
    turn = _Turn(state, deps, context, contract)
    last = state["messages"][-1]
    for call in last.get("tool_calls", []):
        try:
            turn.counters = before_tool_call(
                contract.budget, turn.counters, hard=deps.enterprise is not None
            )
        except BudgetExceeded as error:
            return turn.update(status="budget_exceeded", error=str(error))
        turn.run(call)
    return turn.update()


class _Turn:
    """Accumulates one tool round so every call gets exactly one tool message."""

    def __init__(
        self, state: AgentState, deps: RunDeps, context: ToolContext, contract: TaskContract
    ) -> None:
        self.deps, self.context, self.contract = deps, context, contract
        self.principal = contract.principal
        self.task_id = state["task_id"]
        self.messages: list[Message] = list(state["messages"])
        self.active: list[str] = list(state["active_tools"])
        self.seen: list[str] = list(state["seen_calls"])
        self.counters: Counters = state["counters"]
        self.pending: list[dict[str, str]] = list(state.get("pending_actions") or [])
        self.deferred = {k: list(v) for k, v in (state.get("deferred_tools") or {}).items()}

    def run(self, call: ToolCall) -> None:
        self.deps.check_lease()
        try:
            content = self._execute(call)
        except (ToolFailure, OSError, ValueError) as error:  # the model can choose again
            self.deps.check_lease()
            content = json.dumps({"error": str(error)[:2_000]}, ensure_ascii=False)
            self.deps.store.append(
                self.task_id,
                "tool.completed",
                {
                    "tool_call_id": call["id"],
                    "name": call["name"],
                    "failed": True,
                    "error": str(error)[:2_000],
                },
            )
        self.messages.append(tool(call["id"], content))

    def _execute(self, call: ToolCall) -> str:
        catalog = self.deps.catalog
        parsed = catalog.validate(call["name"], call["arguments"])
        if call["name"] == MORE_TOOLS:  # shows a held-back group (design.md 9.39)
            return self._unlock(call, str(parsed.model_dump()["group"]))
        if group := group_of(call["name"], self.deferred):  # called by name: show it, then run
            unlock(group, self.active, self.deferred)
        self._authorize(call["name"])  # first, so a denied attempt is still audited
        if call["name"] not in self.active:  # in the catalog is not offered to this task
            raise ToolFailure(f"{call['name']} is not available in this task")
        manifest = catalog.manifest(call["name"])
        fingerprint = call_fingerprint(call["name"], parsed.model_dump())
        if manifest and manifest.rereadable and fingerprint in self.seen:
            raise ToolFailure(
                f"Identical call to {call['name']} was already made and returned above. "
                "Use that result, change the arguments, or answer without it."
            )
        self.deps.store.append(
            self.task_id,
            "tool.called",
            {
                "tool_call_id": call["id"],
                "name": call["name"],
                "input": _logged(call["name"], parsed.model_dump()),
            },
        )
        self.seen.append(fingerprint)
        if manifest and manifest.requires_approval:  # an external write waits (design.md 5.3)
            return self._propose_call(call, parsed.model_dump())
        if isinstance(parsed, DelegateInput):  # needs the task's budget and events (5.27)
            return self._delegate(call, parsed)
        result = catalog.execute(call["name"], parsed, self.context)
        self._record(call, result)
        return tool_text(result.content)

    def _record(self, call: ToolCall, result: ToolResult) -> None:
        """What the call left for later steps and the log: a proposal to settle, a note."""
        if result.truncated and READ_ARTIFACT not in self.active:
            self.active.append(READ_ARTIFACT)  # the preview points to it (TAW 5.7.3)
        if call["name"] in ACTION_TOOLS:  # settled by the approval node (design.md 5.6)
            self.pending.append(
                {"tool_call_id": call["id"], "action_id": result.content["action_id"]}
            )
            self.deps.store.append(self.task_id, "action.proposed", dict(result.content))
        if call["name"] == PROPOSE_MEMORY:  # waits for the person's review (design.md 5.7)
            self.deps.store.append(self.task_id, "memory.proposed", dict(result.content))
        if call["name"] == PROPOSE_SKILL and "proposal_id" in result.content:  # design.md 5.10
            self.deps.store.append(self.task_id, "skill.proposed", dict(result.content))
        self.deps.store.append(
            self.task_id,
            "tool.completed",
            {
                "tool_call_id": call["id"],
                "name": call["name"],
                "byte_size": result.byte_size,
                "truncated": result.truncated,
                "artifact_id": result.artifact_id,
                "result": result.content,
            },
        )

    def _propose_call(self, call: ToolCall, arguments: dict[str, Any]) -> str:
        self.deps.check_lease()
        record = propose_call(self.deps, self.context, call, arguments)
        self.pending.append({"tool_call_id": call["id"], "action_id": record.action.id})
        shown = summary(record)
        self.deps.store.append(self.task_id, "action.proposed", shown)
        done = {"tool_call_id": call["id"], "name": call["name"], "byte_size": 0, "result": shown}
        self.deps.store.append(self.task_id, "tool.completed", done)
        return proposed_text(record)

    def _delegate(self, call: ToolCall, given: DelegateInput) -> str:
        result, used = run_helpers(self.deps, self.contract, self.task_id, self.counters, given)
        spent = self.counters.get("helper_tokens", 0) + used
        self.counters = {**self.counters, "helper_tokens": spent}
        text = tool_text(result)
        done = {"tool_call_id": call["id"], "name": DELEGATE, "byte_size": len(text.encode())}
        self.deps.store.append(self.task_id, "tool.completed", {**done, "result": result})
        return text

    def _unlock(self, call: ToolCall, group: str) -> str:
        self.deps.store.append(
            self.task_id,
            "tool.called",
            {"tool_call_id": call["id"], "name": MORE_TOOLS, "input": {"group": group}},
        )
        result = unlock(group, self.active, self.deferred)
        self.deps.store.append(
            self.task_id,
            "tool.completed",
            {"tool_call_id": call["id"], "name": MORE_TOOLS, "byte_size": 0, "result": result},
        )
        return tool_text(result)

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
            "deferred_tools": self.deferred,
            "seen_calls": self.seen,
            "counters": self.counters,
            "pending_actions": self.pending,
            **extra,
        }


def _logged(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Arguments as the event log keeps them: a proposal's text lives in its action record."""
    if name not in ACTION_TOOLS:
        return arguments
    return {
        key: value if key == "path" else {"chars": len(str(value))}
        for key, value in arguments.items()
    }
