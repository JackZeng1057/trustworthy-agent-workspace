"""The `model` node: budget check, one model call, usage accounting (design.md 5)."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from taw.adapters.openai_compatible import ProviderTimeout
from taw.adapters.provider_errors import out_of_credit
from taw.domain.budget import BudgetExceeded, Counters, after_model_call, before_model_call
from taw.domain.context import calibrate, request_tokens
from taw.domain.events import ModelAdapter
from taw.domain.messages import ModelRequest, ModelResponse, assistant, without_provider_blocks
from taw.domain.models import Requirements
from taw.harness.attachment_step import with_images
from taw.harness.state import AgentState, RunDeps, contract_of, model_of, output_limit
from taw.models.setup import fallback_enabled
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
    requested = {"call": counters["model_calls"], "model": model.model_id,
                 "provider": _provider(deps, model.model_id),
                 "tools": [spec.name for spec in request.tools]}  # fmt: skip
    deps.store.append(state["task_id"], "model.requested", requested)
    try:
        response, timing = _call(model, request, deps, state, counters["model_calls"])
    except Exception as error:  # provider failures end the run; they are not the model's to fix
        moved = _switched(state, deps, model_id=model.model_id, request=request,
                          counters=counters, error=error)  # fmt: skip
        return moved if moved is not None else _failed(state, deps, model.model_id, counters, error)

    deps.check_lease()
    _completed(state, deps, requested, response, timing)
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


def _provider(deps: RunDeps, model_id: str) -> str:
    """The profile the call goes to: a standby's own, else the provider in force."""
    standby = deps.fabric.standby_provider(model_id) if deps.fabric else ""
    return standby or deps.provider


def _switched(  # noqa: PLR0913  (the failed call's facts)
    state: AgentState,
    deps: RunDeps,
    *,
    model_id: str,
    request: ModelRequest,
    counters: Counters,
    error: Exception,
) -> dict[str, Any] | None:
    """The provider cannot be paid for: the same call goes to another saved provider that can,
    and the task carries on there (design.md 9.64). None when there is no such provider."""
    fabric = deps.fabric
    if fabric is None or not fallback_enabled() or not out_of_credit(error):
        return None
    fabric.out_of_credit(model_id)  # the next tasks start elsewhere too
    attached = {a.kind for a in contract_of(state).attachments}
    needs = Requirements(tool_calling=bool(request.tools), images="image" in attached,
                         documents="document" in attached,
                         minimum_context_tokens=request_tokens(request)
                         + request.max_output_tokens)  # fmt: skip
    target = fabric.fallback(model_id, needs)
    if target is None:
        return None
    deps.check_lease()
    switch = {
        "from": model_id,
        "to": target,
        "reason": "out_of_credit",
        "error": str(error)[:300],
        "from_provider": _provider(deps, model_id),
        "to_provider": _provider(deps, target),
    }
    deps.store.append(state["task_id"], "model.switched", switch)
    # Another provider cannot read this one's thinking blocks (design.md 5.21).
    moved: AgentState = {**state, "model_id": target, "counters": counters,
                         "messages": without_provider_blocks(state["messages"])}  # fmt: skip
    return {"model_id": target, **model_node(moved, deps)}


def _failed(
    state: AgentState, deps: RunDeps, model_id: str, counters: Counters, error: Exception
) -> dict[str, Any]:
    deps.check_lease()
    if deps.fabric:  # the next task is routed elsewhere for a while (design.md 5.8)
        deps.fabric.mark_failed(model_id)
    payload = {"call": counters["model_calls"], "model": model_id,
               "provider": deps.provider, "error": str(error)[:300]}  # fmt: skip
    deps.store.append(state["task_id"], "model.failed", payload)
    return {"counters": counters, "status": "failed", "error": f"Provider error: {error}"}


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


# Waits before trying a call again after a network failure: about a minute in all, enough
# for Wi-Fi to come back after the computer wakes (design.md 9.63).
RETRY_WAITS_S = (2.0, 5.0, 15.0, 30.0)


def _call(
    model: ModelAdapter, request: ModelRequest, deps: RunDeps, state: AgentState, call: int
) -> tuple[ModelResponse, dict[str, float]]:
    """The call, tried again when the network failed under it.

    A computer that slept mid-call wakes to a dead connection, and to no network for a
    few seconds; the SDKs' own retries are spent within about two seconds and do not cover
    a stream cut half way. A model call changes nothing, so trying it again is safe."""
    for attempt, wait in enumerate((*RETRY_WAITS_S, None), start=1):
        try:
            return _call_once(model, request, deps, state, call)
        except Exception as error:
            if wait is None or not _network_failure(error):
                raise
            deps.check_lease()
            if deps.stop and deps.stop():
                raise
            retry = {"call": call, "model": model.model_id, "attempt": attempt,
                     "wait_s": wait, "error": str(error)[:300]}  # fmt: skip
            deps.store.append(state["task_id"], "model.retrying", retry)
            time.sleep(wait)
    raise AssertionError("unreachable")  # the last pass returns or raises


def _network_failure(error: BaseException) -> bool:
    """A connection that failed or broke, not a provider's refusal or the call's deadline."""
    if isinstance(error, ProviderTimeout):  # the whole call ran too long (9.40): not the network
        return False
    names = {cls.__name__ for cls in type(error).__mro__}
    # openai/anthropic APIConnectionError (and their APITimeoutError), httpx TransportError
    return bool(names & {"APIConnectionError", "TransportError"}) or isinstance(
        error, ConnectionError
    )


def _call_once(
    model: ModelAdapter, request: ModelRequest, deps: RunDeps, state: AgentState, call: int
) -> tuple[ModelResponse, dict[str, float]]:
    """Run the call, streaming its text to the hub when someone can show it (design.md 5.9).

    Returns the response and, when it streamed, how long the first text took.
    """
    stream: Callable[..., ModelResponse] | None = getattr(model, "generate_stream", None)
    deps.check_lease()
    if deps.deltas is None or stream is None:
        return model.generate(request), {}
    hub, task_id, started = deps.deltas, state["task_id"], time.monotonic()
    timing = {"streamed": 1.0}

    def on_text(text: str) -> None:
        deps.check_lease()
        timing.setdefault("first_token_ms", (time.monotonic() - started) * 1000)
        hub.push(task_id, text)

    hub.begin(task_id, call)
    return stream(request, on_text), timing


def _completed(
    state: AgentState,
    deps: RunDeps,
    requested: dict[str, Any],
    response: ModelResponse,
    timing: dict[str, float],
) -> None:
    """`requested`: the call's `model.requested` facts; its provider is a standby's own (9.64)."""
    payload: dict[str, Any] = {
        "call": requested["call"],
        "provider": requested["provider"],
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
