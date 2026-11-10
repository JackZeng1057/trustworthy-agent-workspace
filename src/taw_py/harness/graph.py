"""The LangGraph state graph and the run / resume entry points (agent.md 5)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from functools import partial
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from taw_py.adapters.workspace import Workspace
from taw_py.domain.budget import empty_counters
from taw_py.domain.contract import TaskContract, make_contract
from taw_py.harness.context_step import context_node
from taw_py.harness.model_step import model_node, route_after_model
from taw_py.harness.policy import first_messages
from taw_py.harness.state import AgentState, RunDeps, contract_of
from taw_py.harness.tool_step import tools_node
from taw_py.tools.builtin import SEARCH_WORKSPACE

WORKSPACE_TOOLS = ["list_workspace_files", "read_workspace_file", "count_lines"]


@dataclass(frozen=True)
class RunResult:
    task_id: str
    status: str
    answer: str
    error: str
    counters: dict[str, int]


def build_graph(deps: RunDeps, checkpointer: BaseCheckpointSaver[Any]) -> CompiledStateGraph[Any]:
    graph = StateGraph(AgentState)
    graph.add_node("model", partial(model_node, deps=deps))
    graph.add_node("tools", partial(tools_node, deps=deps))
    graph.add_node("context", partial(context_node, deps=deps))
    graph.add_node("finish", partial(_finish_node, deps=deps))
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", route_after_model, {"tools": "tools", "finish": "finish"})
    graph.add_edge("tools", "context")
    graph.add_edge("context", "model")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)


def _finish_node(state: AgentState, deps: RunDeps) -> dict[str, Any]:
    status = "completed" if state["status"] == "running" else state["status"]
    answer = state["answer"]
    if status == "completed":
        answer = state["messages"][-1].get("content", "")
        deps.store.save_artifact(
            state["task_id"], answer, media_type="text/markdown", role="answer"
        )
    event = {"completed": "run.completed", "budget_exceeded": "budget.exceeded"}.get(
        status, "run.failed"
    )
    deps.store.append(
        state["task_id"], event,  # type: ignore[arg-type]
        {"status": status, "error": state["error"], "counters": dict(state["counters"])},
    )  # fmt: skip
    return {"status": status, "answer": answer}


def _config(task_id: str, contract: TaskContract) -> RunnableConfig:
    # LangGraph counts every node as a step; three per tool round plus finish.
    limit = (
        10_000
        if contract.budget.execution_mode == "completion"
        else (3 * contract.budget.max_model_calls + 5)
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
    workspace = Workspace(contract.workspace_root) if contract.workspace_root else None
    task_id = task_id or str(uuid.uuid4())
    state: AgentState = {
        "task_id": task_id,
        "contract": contract.model_dump(),
        "messages": first_messages(contract, workspace is not None),
        "active_tools": [*(_workspace_tools(deps) if workspace else []), *deps.extra_tools],
        "seen_calls": [],
        "counters": empty_counters(),
        "status": "running",
        "context_scale": 1.0,
        "answer": "",
        "error": "",
    }
    deps.store.append(task_id, "run.started", {"contract": state["contract"]})
    final = build_graph(deps, checkpointer).invoke(state, _config(task_id, contract))
    return _result(final)


def _workspace_tools(deps: RunDeps) -> list[str]:
    return [*WORKSPACE_TOOLS, SEARCH_WORKSPACE] if deps.retrieval else list(WORKSPACE_TOOLS)


def resume_task(task_id: str, deps: RunDeps, checkpointer: BaseCheckpointSaver[Any]) -> RunResult:
    """Continue from the last checkpoint after an interruption."""
    graph = build_graph(deps, checkpointer)
    snapshot = graph.get_state({"configurable": {"thread_id": task_id}})
    if not snapshot.values:
        raise ValueError(f"No checkpoint for task {task_id}")
    contract = contract_of(snapshot.values)  # type: ignore[arg-type]
    if make_contract(contract.objective, workspace_root=contract.workspace_root,
                     budget=contract.budget, success_criteria=contract.success_criteria,
                     history=contract.history).content_hash != contract.content_hash:  # fmt: skip
        raise ValueError("Task Contract changed after the checkpoint")
    if not snapshot.next:
        return _result(snapshot.values)
    deps.store.append(task_id, "run.started", {"resumed": True})
    return _result(graph.invoke(None, _config(task_id, contract)))


def _result(values: Any) -> RunResult:
    return RunResult(
        task_id=values["task_id"],
        status=values["status"],
        answer=values["answer"],
        error=values["error"],
        counters=dict(values["counters"]),
    )
