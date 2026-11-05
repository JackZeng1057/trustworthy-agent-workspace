"""The `model` node: budget check, one model call, usage accounting (agent.md 5)."""

from __future__ import annotations

from typing import Any

from taw_py.domain.budget import BudgetExceeded, after_model_call, before_model_call
from taw_py.domain.messages import ModelRequest, assistant
from taw_py.harness.state import AgentState, RunDeps, contract_of


def model_node(state: AgentState, deps: RunDeps) -> dict[str, Any]:
    budget = contract_of(state).budget
    try:
        counters = before_model_call(budget, state["counters"])
    except BudgetExceeded as error:
        return {"status": "budget_exceeded", "error": str(error)}

    request = ModelRequest(
        messages=tuple(state["messages"]),
        tools=tuple(deps.catalog.specs(state["active_tools"])),
        max_output_tokens=budget.max_output_tokens,
    )
    deps.store.append(
        state["task_id"],
        "model.requested",
        {
            "call": counters["model_calls"],
            "model": deps.model.model_id,
            "tools": [spec.name for spec in request.tools],
        },
    )
    try:
        response = deps.model.generate(request)
    except Exception as error:  # provider failures end the run; they are not the model's to fix
        return {"counters": counters, "status": "failed", "error": f"Provider error: {error}"}

    usage = response.usage
    deps.store.append(
        state["task_id"],
        "model.completed",
        {
            "call": counters["model_calls"],
            "finish_reason": response.finish_reason,
            "tool_calls": [call["name"] for call in response.tool_calls],
            "usage": usage.model_dump(),
        },
    )
    message = assistant(response.content, list(response.tool_calls))
    update: dict[str, Any] = {"messages": [*state["messages"], message]}
    try:
        update["counters"] = after_model_call(budget, counters, usage)
    except BudgetExceeded as error:
        update.update(counters=counters, status="budget_exceeded", error=str(error))
        update["answer"] = response.content
    return update


def route_after_model(state: AgentState) -> str:
    if state["status"] != "running":
        return "finish"
    last = state["messages"][-1] if state["messages"] else {}
    return "tools" if last.get("role") == "assistant" and last.get("tool_calls") else "finish"
