"""Choosing a task's model at its start, and recording how the task went (design.md 5.8).

The choice is made once and kept in graph state, so a resumed task continues on
the same model. Without a fabric every task simply runs on the configured model.
"""

from __future__ import annotations

from taw.domain.context import request_tokens
from taw.domain.contract import TaskContract
from taw.domain.messages import ModelRequest
from taw.domain.models import Requirements, RouteDecision, TaskCategory, category_of
from taw.harness.state import AgentState, RunDeps
from taw.tools.disclosure import offered_specs


def category(contract: TaskContract) -> TaskCategory:
    return category_of(contract.workspace_root is not None, contract.autonomy != "observe")


def route_task(contract: TaskContract, deps: RunDeps, state: AgentState) -> RouteDecision | None:
    """Pick the model for `state`'s first request; raises RoutingError when none fits."""
    if deps.fabric is None:
        return None
    first = ModelRequest(
        messages=tuple(state["messages"]),
        tools=tuple(
            offered_specs(deps.catalog, state["active_tools"], state.get("deferred_tools") or {})
        ),
        max_output_tokens=contract.budget.max_output_tokens,
    )
    needs = Requirements(
        tool_calling=bool(state["active_tools"]),
        images=any(a.kind == "image" for a in contract.attachments),
        documents=any(a.kind == "document" for a in contract.attachments),
        minimum_context_tokens=request_tokens(first) + contract.budget.max_output_tokens,
        location=deps.route_location,
        preferred_model=contract.model,
    )
    decision = deps.fabric.choose(needs, category(contract))
    deps.store.append(state["task_id"], "model.routed", decision.model_dump())
    return decision


def observe_task(state: AgentState, deps: RunDeps, contract: TaskContract) -> None:
    """After the final event: what this task says about the model that ran it."""
    model_id = state.get("escalated_from") or state.get("model_id")
    if deps.fabric and model_id:
        deps.fabric.observe(deps.store.events(state["task_id"]), model_id, category(contract))
