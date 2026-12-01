"""The `model` node: budget check, one model call, usage accounting (design.md 5)."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from taw.domain.budget import BudgetExceeded, after_model_call, before_model_call
from taw.domain.context import calibrate, request_tokens
from taw.domain.events import ModelAdapter
from taw.domain.messages import ModelRequest, ModelResponse, assistant
from taw.harness.attachment_step import with_images
from taw.harness.state import AgentState, RunDeps, contract_of, model_of, output_limit
from taw.tools.disclosure import offered_specs


def model_node(state: AgentState, deps: RunDeps) -> dict[str, Any]:
    budget = contract_of(state).budget
    if deps.stop and (reason := deps.stop()):
        return {"status": "failed", "error": reason}
    try:
        counters = before_model_call(budget, state["counters"], hard=deps.enterprise is not None)
    except BudgetExceeded as error:
        return {"status": "budget_exceeded", "error": str(error)}

    model = model_of(deps, state)
    request = _request(state, deps)
    deps.store.append(
        state["task_id"],
        "model.requested",
        {
            "call": counters["model_calls"],
            "model": model.model_id,
            "provider": deps.provider,
            "tools": [spec.name for spec in request.tools],
        },
    )
    try:
        response, timing = _call(model, request, deps, state, counters["model_calls"])
    except Exception as error:  # provider failures end the run; they are not the model's to fix
        if deps.fabric:  # the next task is routed elsewhere for a while (design.md 5.8)
            deps.fabric.mark_failed(model.model_id)
        failure = {"call": counters["model_calls"], "model": model.model_id,
                   "provider": deps.provider, "error": str(error)[:300]}  # fmt: skip
        deps.store.append(state["task_id"], "model.failed", failure)
        return {"counters": counters, "status": "failed", "error": f"Provider error: {error}"}

    _completed(state, deps, counters["model_calls"], response, timing)
    update: dict[str, Any] = {
        "output_scale": _scale(state, response),
        "messages": [
            *state["messages"],
            assistant(response.content, list(response.tool_calls), response.provider_blocks),
        ],
        "context_scale": calibrate(
            state.get("context_scale", 1.0), request_tokens(request), response.usage
        ),
    }
    try:
        update["counters"] = after_model_call(budget, counters, response.usage)
    except BudgetExceeded as error:
        # The call happened and was paid for: its usage is counted, not dropped.
        spent = error.counters or counters
        update.update(counters=spent, status="budget_exceeded", error=str(error))
        update["answer"] = response.content
    return update


MAX_OUTPUT_SCALE = 4


def _scale(state: AgentState, response: ModelResponse) -> int:
    """The output limit's multiple from the next call on (design.md 9.40).

    A reply cut off by the limit (DeepSeek can spend it all thinking) doubles it for the rest
    of the run, up to MAX_OUTPUT_SCALE. Kept, not reset after one call: on SWE-bench the reply
    after a single doubled call was cut off again and the task failed with nothing changed.
    Only tokens produced are billed, so a larger limit costs nothing until it is used."""
    scale = state.get("output_scale", 1)
    return min(MAX_OUTPUT_SCALE, scale * 2) if response.finish_reason == "length" else scale


def _request(state: AgentState, deps: RunDeps) -> ModelRequest:
    contract = contract_of(state)
    return ModelRequest(
        messages=tuple(with_images(m, deps, contract) for m in state["messages"]),
        tools=tuple(
            offered_specs(deps.catalog, state["active_tools"], state.get("deferred_tools") or {})
        ),
        max_output_tokens=output_limit(state, deps),  # raised after a cut-off reply (9.40)
    )


def _call(
    model: ModelAdapter, request: ModelRequest, deps: RunDeps, state: AgentState, call: int
) -> tuple[ModelResponse, dict[str, float]]:
    """Run the call, streaming its text to the hub when someone can show it (design.md 5.9).

    Returns the response and, when it streamed, how long the first text took.
    """
    stream: Callable[..., ModelResponse] | None = getattr(model, "generate_stream", None)
    if deps.deltas is None or stream is None:
        return model.generate(request), {}
    hub, task_id, started = deps.deltas, state["task_id"], time.monotonic()
    timing = {"streamed": 1.0}

    def on_text(text: str) -> None:
        timing.setdefault("first_token_ms", (time.monotonic() - started) * 1000)
        hub.push(task_id, text)

    hub.begin(task_id, call)
    return stream(request, on_text), timing


def _completed(
    state: AgentState, deps: RunDeps, call: int, response: ModelResponse, timing: dict[str, float]
) -> None:
    payload: dict[str, Any] = {
        "call": call,
        "provider": deps.provider,
        "finish_reason": response.finish_reason,
        "tool_calls": [c["name"] for c in response.tool_calls],
        "usage": response.usage.model_dump(),
    }
    if timing.get("streamed"):  # how long until the first text showed, when it streamed
        first = timing.get("first_token_ms")
        payload |= {"streamed": True, "first_token_ms": round(first) if first is not None else None}
    deps.store.append(state["task_id"], "model.completed", payload)


def route_after_model(state: AgentState) -> str:
    if state["status"] != "running":
        return "finish"
    last = state["messages"][-1] if state["messages"] else {}
    return "tools" if last.get("role") == "assistant" and last.get("tool_calls") else "check"
