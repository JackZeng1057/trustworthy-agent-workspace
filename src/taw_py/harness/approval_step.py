"""The `approval` node: wait for a person, then apply what they approved (agent.md 5.6).

Runs after every tool round. With proposals still undecided it pauses the run
with a LangGraph interrupt; the checkpoint keeps the pause across restarts. The
decision is read from the action store, never from the resume value or from
graph state, so nothing the model writes can count as an approval. Once every
proposal is decided, approved ones are committed and read back, and each
proposing call's tool message is replaced with the outcome before the model
sees it.

A node restarts from its first line when resumed, so everything before the
interrupt is repeatable: it only reads.
"""

from __future__ import annotations

import json
from typing import Any

from langgraph.types import interrupt

from taw_py.actions.service import ActionService
from taw_py.domain.actions import ActionError
from taw_py.domain.messages import Message
from taw_py.harness.state import AgentState, RunDeps
from taw_py.tools.action_tools import summary

_NOTES = {
    "verified": "Applied and read back: the file now has this content.",
    "rejected": "The user rejected this change. Do not propose it again unless asked.",
    "proposed": "Still waiting for the user; not applied. Do not assume it will be.",
    "stale": "Not applied: the file changed after the proposal. Read it again, then propose.",
    "failed": "Not applied: writing or verifying the file failed.",
}


def approval_node(state: AgentState, deps: RunDeps) -> dict[str, Any]:
    pending = state.get("pending_actions") or []
    if not pending or deps.actions is None or state["status"] != "running":
        return {}
    waiting = deps.actions.undecided([item["action_id"] for item in pending])
    if waiting:
        _request(state, deps, waiting)
        interrupt({"action_ids": waiting})
    outcomes = {
        item["tool_call_id"]: _settle(state["task_id"], deps, deps.actions, item["action_id"])
        for item in pending
    }
    messages: list[Message] = [
        {**message, "content": outcomes[message["tool_call_id"]]}
        if message.get("role") == "tool" and message.get("tool_call_id") in outcomes
        else message
        for message in state["messages"]
    ]
    return {"messages": messages, "pending_actions": []}


def _request(state: AgentState, deps: RunDeps, waiting: list[str]) -> None:
    """Record that the run is waiting, once per wait."""
    events = deps.store.events(state["task_id"])
    if events and events[-1].type == "approval.requested":
        return
    deps.store.append(state["task_id"], "approval.requested", {"action_ids": waiting})


def _settle(task_id: str, deps: RunDeps, actions: ActionService, action_id: str) -> str:
    """Commit an approved action; return what the model is told about it."""
    record = actions.get(action_id)
    if record is None:
        return json.dumps({"error": f"Unknown action: {action_id}"})
    error = ""
    if record.action.status == "approved":
        try:
            record = actions.commit(action_id)
        except ActionError as failure:
            error = str(failure)
            record = actions.get(action_id) or record
    action = record.action
    deps.store.append(
        task_id, "action.resolved",
        {"action_id": action.id, "path": action.path, "operation": action.operation,
         "status": action.status, "decided_by": record.decided_by, "error": error},
    )  # fmt: skip
    note = _NOTES.get(action.status, "Not applied.")
    return json.dumps({**summary(record), "note": note}, ensure_ascii=False)
