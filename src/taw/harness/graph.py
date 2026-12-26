"""The LangGraph state graph and the run / resume entry points (design.md 5)."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, replace
from functools import partial
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from taw.adapters.keep_awake import awake
from taw.adapters.lease_checkpoint import LeaseCheckpointSaver
from taw.adapters.task_leases import TaskLease
from taw.adapters.workspace import Workspace
from taw.domain.budget import empty_counters
from taw.domain.contract import TaskContract, make_contract, reseal
from taw.domain.models import RoutingError
from taw.harness.approval_step import approval_node
from taw.harness.carry_on import can_carry_on
from taw.harness.check_step import check_node, route_after_check
from taw.harness.context_step import context_node
from taw.harness.init_step import (
    LIST_FILES,
    WORKSPACE_TOOLS,
    denied_reason,
    first_state,
    recalled_payload,
)
from taw.harness.model_step import model_node, route_after_model
from taw.harness.routing_step import observe_task, route_task
from taw.harness.state import AgentState, RunDeps, contract_of
from taw.harness.tool_step import tools_node

__all__ = [
    "LIST_FILES",
    "WORKSPACE_TOOLS",
    "RunResult",
    "build_graph",
    "resume_task",
    "run_contract",
    "run_task",
]


@dataclass(frozen=True)
class RunResult:
    task_id: str
    status: str
    answer: str
    error: str
    counters: dict[str, int]


def build_graph(deps: RunDeps, checkpointer: BaseCheckpointSaver[Any]) -> CompiledStateGraph[Any]:
    graph = StateGraph(AgentState)
    nodes = {
        "model": model_node,
        "tools": tools_node,
        "approval": approval_node,
        "context": context_node,
        "check": check_node,
        "finish": _finish_node,
    }
    for name, node in nodes.items():
        graph.add_node(name, partial(_run_node, node, deps=deps))
    graph.add_edge(START, "model")
    graph.add_conditional_edges(
        "model", route_after_model, {"tools": "tools", "check": "check", "finish": "finish"}
    )
    graph.add_conditional_edges("check", route_after_check, {"model": "model", "finish": "finish"})
    graph.add_conditional_edges("tools", _after_tools, {"approval": "approval", "finish": "finish"})
    graph.add_edge("approval", "context")
    graph.add_edge("context", "model")
    graph.add_edge("finish", END)
    saver = LeaseCheckpointSaver(checkpointer, deps.lease) if deps.lease else checkpointer
    return graph.compile(checkpointer=saver)


def _run_node(
    node: Callable[[AgentState, RunDeps], dict[str, Any]], state: AgentState, deps: RunDeps
) -> dict[str, Any]:
    deps.check_lease()
    update = node(state, deps)
    deps.check_lease()
    return update


def _after_tools(state: AgentState) -> str:
    return "approval" if state["status"] == "running" else "finish"


def _finish_node(state: AgentState, deps: RunDeps) -> dict[str, Any]:
    status = "completed" if state["status"] == "running" else state["status"]
    answer = state["answer"]
    if status == "completed":
        answer = state["messages"][-1].get("content", "")
        deps.check_lease()
        deps.store.save_artifact(
            state["task_id"], answer, media_type="text/markdown", role="answer"
        )
    event = {"completed": "run.completed", "budget_exceeded": "budget.exceeded"}.get(
        status, "run.failed"
    )
    deps.check_lease()
    deps.store.append(
        state["task_id"],
        event,  # type: ignore[arg-type]
        {"status": status, "error": state["error"], "counters": dict(state["counters"])},
    )
    observe_task(state, deps, contract_of(state))
    if deps.deltas:
        deps.deltas.wake()  # a live reader sees the final status at once
    return {"status": status, "answer": answer}


def _config(task_id: str, contract: TaskContract) -> RunnableConfig:
    # LangGraph counts every node as a step; four per tool round plus finish.
    limit = (
        10_000
        if contract.budget.execution_mode == "completion"
        else (4 * contract.budget.max_model_calls + 5)
    )
    return RunnableConfig(configurable={"thread_id": task_id}, recursion_limit=limit)


def run_task(
    objective: str,
    deps: RunDeps,
    checkpointer: BaseCheckpointSaver[Any],
    *,
    workspace_root: str | None = None,
    contract: TaskContract | None = None,
) -> RunResult:
    contract = contract or make_contract(objective, workspace_root=workspace_root)
    return run_contract(contract, deps, checkpointer)


def run_contract(
    contract: TaskContract,
    deps: RunDeps,
    checkpointer: BaseCheckpointSaver[Any],
    task_id: str | None = None,
) -> RunResult:
    """Run to the end. `task_id` lets a caller (the API) hand the id out before the run."""
    task_id = task_id or str(uuid.uuid4())
    with _running(deps, task_id) as lease:
        return _run_contract(contract, replace(deps, lease=lease), checkpointer, task_id)


def _run_contract(
    contract: TaskContract, deps: RunDeps, checkpointer: BaseCheckpointSaver[Any], task_id: str
) -> RunResult:
    workspace = Workspace(contract.workspace_root) if contract.workspace_root else None
    deps.check_lease()
    deps.store.append(task_id, "run.started", {"contract": contract.model_dump()})
    if denied := denied_reason(contract, deps):  # before anything is recalled or read (5.22.1)
        failure = {"status": "failed", "error": denied, "counters": dict(empty_counters())}
        deps.store.append(task_id, "run.failed", failure)
        return RunResult(
            task_id=task_id,
            status="failed",
            answer="",
            error=denied,
            counters=failure["counters"],  # type: ignore[arg-type]
        )
    if deps.retrieval and contract.workspace_root:  # the index is ready by the first search
        deps.retrieval.warm(contract.workspace_root)
    state, recalled, refused = first_state(contract, deps, task_id, workspace is not None)
    deps.check_lease()
    if recalled.memories:
        deps.store.append(task_id, "memory.recalled", recalled_payload(recalled))
    try:
        if refused:
            raise RoutingError(f"Attachment unavailable: {refused}")
        decision = route_task(contract, deps, state)
    except RoutingError as error:  # no model can take it: the task ends before any call
        deps.check_lease()
        failure = {"status": "failed", "error": str(error), "counters": dict(state["counters"])}
        deps.store.append(task_id, "run.failed", failure)
        return _result({**state, **failure})
    state["model_id"] = decision.selected if decision else ""
    final = build_graph(deps, checkpointer).invoke(state, _config(task_id, contract))
    return _result(final)


def resume_task(task_id: str, deps: RunDeps, checkpointer: BaseCheckpointSaver[Any]) -> RunResult:
    """Continue from the last checkpoint after an interruption. Raises TaskBusy when another
    TAW process runs it: resuming there too ran it twice (design.md 9.61)."""
    with _running(deps, task_id) as lease:
        return _resume_task(task_id, replace(deps, lease=lease), checkpointer)


@contextmanager
def _running(deps: RunDeps, task_id: str) -> Iterator[TaskLease | None]:
    """Hold the task's lease (design.md 9.61) and keep the computer from idle-sleeping (9.62)
    for as long as the task runs here."""
    with deps.leases.held(task_id) if deps.leases else nullcontext() as lease, awake():
        yield lease


def _resume_task(task_id: str, deps: RunDeps, checkpointer: BaseCheckpointSaver[Any]) -> RunResult:
    graph = build_graph(deps, checkpointer)
    snapshot = graph.get_state({"configurable": {"thread_id": task_id}})
    if not snapshot.values:
        raise ValueError(f"No checkpoint for task {task_id}")
    contract = contract_of(snapshot.values)  # type: ignore[arg-type]
    if reseal(contract).content_hash != contract.content_hash:
        raise ValueError("Task Contract changed after the checkpoint")
    if denied := denied_reason(contract, deps):  # the policy may have changed since (5.22.1)
        raise ValueError(denied)
    # Not `snapshot.next`: it is also empty when a step ran but the checkpoint after it was
    # never saved, and the rest of the task was then never done (design.md 9.93).
    over = all(step.name == "finish" and step.result for step in snapshot.tasks)
    if over and not can_carry_on(deps.store, task_id):
        return _result(snapshot.values)
    routed = snapshot.values.get("model_id")
    if deps.fabric and routed and not deps.fabric.knows(routed):
        raise ValueError(f"The task's model is no longer registered: {routed}")
    waiting = bool(snapshot.interrupts)
    if waiting and _undecided(deps, snapshot.values):
        return _result({**snapshot.values, "__interrupt__": snapshot.interrupts})
    deps.check_lease()
    if over:  # a provider failure ended it: the same model call is made again (9.84)
        again = {"status": "running", "error": ""}
        graph.update_state(_config(task_id, contract), again, as_node="context")
    deps.store.append(task_id, "run.started", {"resumed": True})
    # A paused approval restarts only with a resume command; its value carries no decision.
    return _result(
        graph.invoke(Command(resume=True) if waiting else None, _config(task_id, contract))
    )


def _undecided(deps: RunDeps, values: Any) -> list[str]:
    ids = [item["action_id"] for item in values.get("pending_actions") or []]
    return deps.actions.undecided(ids) if deps.actions else []


def _result(values: Any) -> RunResult:
    # Paused for a person: the graph state still says "running" (design.md 5.6).
    waiting = bool(values.get("__interrupt__")) and values["status"] == "running"
    return RunResult(
        task_id=values["task_id"],
        status="awaiting_approval" if waiting else values["status"],
        answer=values["answer"],
        error=values["error"],
        counters=dict(values["counters"]),
    )
