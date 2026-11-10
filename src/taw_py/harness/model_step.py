"""The `model` node: budget check, one model call, usage accounting (agent.md 5)."""

from __future__ import annotations

from typing import Any

from taw_py.domain.budget import BudgetExceeded, after_model_call, before_model_call
from taw_py.domain.context import calibrate, request_tokens
from taw_py.domain.messages import ModelRequest, ModelResponse, assistant
from taw_py.harness.state import AgentState, RunDeps, contract_of, model_of


def model_node(state: AgentState, deps: RunDeps) -> dict[str, Any]:
    budget = contract_of(state).budget
    try:
        counters = before_model_call(budget, state["counters"])
    except BudgetExceeded as error:
        return {"status": "budget_exceeded", "error": str(error)}

    model = model_of(deps, state)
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
            "model": model.model_id,
            "tools": [spec.name for spec in request.tools],
        },
    )
    try:
        response = model.generate(request)
    except Exception as error:  # provider failures end the run; they are not the model's to fix
        if deps.fabric:  # the next task is routed elsewhere for a while (agent.md 5.8)
            deps.fabric.mark_failed(model.model_id)
        return {"counters": counters, "status": "failed", "error": f"Provider error: {error}"}

    _completed(state, deps, counters["model_calls"], response)
    update: dict[str, Any] = {
        "messages": [*state["messages"], assistant(response.content, list(response.tool_calls))],
        "context_scale": calibrate(
            state.get("context_scale", 1.0), request_tokens(request), response.usage
        ),
    }
    try:
        update["counters"] = after_model_call(budget, counters, response.usage)
    except BudgetExceeded as error:
        update.update(counters=counters, status="budget_exceeded", error=str(error))
        update["answer"] = response.content
    return update


def _completed(state: AgentState, deps: RunDeps, call: int, response: ModelResponse) -> None:
    deps.store.append(
        state["task_id"],
        "model.completed",
        {
            "call": call,
            "finish_reason": response.finish_reason,
            "tool_calls": [c["name"] for c in response.tool_calls],
            "usage": response.usage.model_dump(),
        },
    )


def route_after_model(state: AgentState) -> str:
    if state["status"] != "running":
        return "finish"
    last = state["messages"][-1] if state["messages"] else {}
    return "tools" if last.get("role") == "assistant" and last.get("tool_calls") else "finish"
