"""The `approval` node: wait for a person, then apply what they approved (design.md 5.6).

Runs after every tool round (file changes, and external calls: harness/call_step.py).
With proposals still undecided it pauses the run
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

from taw.actions.service import ActionService
from taw.domain.actions import ActionError
from taw.domain.messages import Message
from taw.domain.rendering import tool_text
from taw.harness.call_step import settle_call
from taw.harness.reread import forget_changed
from taw.harness.state import AgentState, RunDeps
from taw.tools.action_tools import SCRATCH_NOTE, changed_span, summary, throwaway
from taw.tools.builtin import READ_ARTIFACT
from taw.tools.test_tool import RUN_TESTS

_NOTES = {
    "verified": "Applied and read back exactly as proposed; `now` gives the lines your new text "
    "occupies. No need to read them again.",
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
        deps.check_lease()
        _request(state, deps, waiting)
        interrupt({"action_ids": waiting})
    outcomes: dict[str, str] = {}
    changed: list[str] = []  # files whose earlier reads are out of date
    active, spilled = list(state["active_tools"]), False
    for item in pending:
        deps.check_lease()
        record = deps.actions.get(item["action_id"])
        if record is not None and record.action.operation == "call":  # design.md 5.3
            text, spilled_now = settle_call(state, deps, record)
            outcomes[item["tool_call_id"]], spilled = text, spilled or spilled_now
        else:
            outcomes[item["tool_call_id"]] = _settle(
                state["task_id"], deps, deps.actions, item["action_id"]
            )
            after = deps.actions.get(item["action_id"])
            if after is not None and after.action.status not in ("rejected", "proposed"):
                changed.append(after.action.path)
    if spilled and READ_ARTIFACT not in active:
        active.append(READ_ARTIFACT)  # a large call result points to it (TAW 5.7.3)
    messages: list[Message] = [
        {**message, "content": outcomes[message["tool_call_id"]]}
        if message.get("role") == "tool" and message.get("tool_call_id") in outcomes
        else message
        for message in state["messages"]
    ]
    return {
        "messages": messages,
        "pending_actions": [],
        "active_tools": active,
        "seen_calls": forget_changed(state, deps, changed),
    }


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
            record = actions.commit(action_id, lease=deps.lease)
        except ActionError as failure:
            error = str(failure)
            record = actions.get(action_id) or record
    action = record.action
    now = (
        changed_span(record.before_content, record.proposed_content)
        if (action.status == "verified")
        else None
    )
    shown = {"shown": [now["start_line"], now["end_line"]]} if now else {}
    deps.check_lease()
    deps.store.append(
        task_id,
        "action.resolved",
        {
            "action_id": action.id,
            "path": action.path,
            "operation": action.operation,
            "status": action.status,
            "decided_by": record.decided_by,
            "error": error,
            **shown,
        },
    )
    note = _NOTES.get(action.status, "Not applied.")
    if record.written is False:
        note = "The file already matches the proposal. This run did not write it."
    told = {**summary(record), "note": note, **({"now": now} if now else {})}
    if RUN_TESTS in deps.catalog.names() and throwaway(
        record
    ):  # design.md 9.52: one-off tests belong in scratch_files
        told["scratch"] = SCRATCH_NOTE
    return tool_text(told)
