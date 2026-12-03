"""Tool calls that write outside the workspace wait for a person (design.md 5.3, 5.6).

A non-read-only MCP tool is not run when the model calls it. The tools node records
the call as an action (operation "call") with the exact arguments, and the run pauses
at the approval node like a file change. Once approved, the call runs once with the
stored arguments, never the model's again, and the model is told what it returned.
A call cannot be rolled back: the other system holds the change.
"""

from __future__ import annotations

import json
from typing import Any

from taw.actions.requests import CallProposal
from taw.domain.actions import ActionError, ActionRecord
from taw.domain.messages import ToolCall
from taw.domain.rendering import tool_text
from taw.domain.tools import ToolFailure
from taw.enterprise.service import EnterpriseDenied
from taw.harness.state import AgentState, RunDeps, contract_of
from taw.tools.action_tools import summary
from taw.tools.catalog import ToolContext

_NOTES = {
    "proposed": "Waiting for the user's approval; it has not run. Do not assume it will.",
    "verified": "The user approved it and it ran once; `result` is what the tool returned.",
    "rejected": "The user rejected this call; it did not run. Do not call it again unless asked.",
    "failed": "Approved, but the call did not complete; `error` says why. It may or may not "
    "have taken effect: check before calling again.",
}


def propose_call(
    deps: RunDeps, context: ToolContext, call: ToolCall, arguments: dict[str, Any]
) -> ActionRecord:
    """Record the call for approval; refused (observe, no action store) as a tool failure."""
    if deps.actions is None:
        raise ToolFailure(f"{call['name']} needs a person's approval, which this task cannot ask")
    proposal = CallProposal(
        tool=call["name"],
        arguments=arguments,
        autonomy=context.autonomy,
        task_id=context.task_id,
        call_id=call["id"],
        workspace_root=str(context.workspace.root) if context.workspace else "",
    )
    try:
        return deps.actions.propose_call(proposal)
    except ActionError as error:
        raise ToolFailure(str(error)) from error


def proposed_text(record: ActionRecord) -> str:
    return tool_text({**summary(record), "note": _NOTES["proposed"]})


def settle_call(state: AgentState, deps: RunDeps, record: ActionRecord) -> tuple[str, bool]:
    """Run an approved call; (what the model is told, whether its result was spilled)."""
    result, error, spilled = None, "", False
    if deps.actions is not None and record.action.status == "approved":
        record, result, error, spilled = _run(state, deps, record)
    action = record.action
    deps.check_lease()
    deps.store.append(
        state["task_id"],
        "action.resolved",
        {
            "action_id": action.id,
            "path": action.path,
            "operation": action.operation,
            "status": action.status,
            "decided_by": record.decided_by,
            "error": error,
        },
    )
    told: dict[str, Any] = {**summary(record), "note": _NOTES.get(action.status, "Not run.")}
    if action.status == "verified":
        told["result"] = result
    if error:
        told["error"] = error
    return tool_text(told), spilled


def _run(
    state: AgentState, deps: RunDeps, record: ActionRecord
) -> tuple[ActionRecord, Any, str, bool]:
    actions, tool = deps.actions, record.action.path
    assert actions is not None  # checked by the caller
    deps.check_lease()
    record = actions.start_call(record.action.id)
    if record.action.status != "approved":  # a crash cut an earlier attempt
        return record, None, "", False
    try:
        _authorize(state, deps, tool)
        parsed = deps.catalog.validate(tool, json.loads(record.proposed_content))
        context = ToolContext(state["task_id"], deps.store, check_lease=deps.check_lease)
        result = deps.catalog.execute(tool, parsed, context)
    except Exception as error:  # whatever the tool raised, the call is over and recorded
        deps.check_lease()
        message = str(error)[:2_000] or type(error).__name__
        return actions.finish_call(record.action.id, message), None, message, False
    deps.check_lease()
    return actions.finish_call(record.action.id), result.content, "", result.truncated


def _authorize(state: AgentState, deps: RunDeps, tool: str) -> None:
    """Asked again at run time: the policy may have changed while the call waited."""
    enterprise = deps.enterprise
    decision = enterprise.tool(contract_of(state).principal, tool) if enterprise else None
    if decision is not None and not decision.allowed:
        deps.store.append(state["task_id"], "enterprise.denied", decision.model_dump())
        raise ToolFailure(str(EnterpriseDenied(decision)))
