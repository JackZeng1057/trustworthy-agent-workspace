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
from langgraph.types import Command

from taw.adapters.workspace import Workspace
from taw.domain.attachments import AttachmentRefused
from taw.domain.budget import empty_counters
from taw.domain.contract import TaskContract, make_contract, reseal
from taw.domain.memory import Recall, render
from taw.domain.models import RoutingError
from taw.enterprise.service import EnterpriseDenied
from taw.harness.approval_step import approval_node
from taw.harness.attachment_step import Attached, attached
from taw.harness.check_step import check_node, route_after_check
from taw.harness.context_step import context_node
from taw.harness.guidance_step import guidance
from taw.harness.model_step import model_node, route_after_model
from taw.harness.policy import first_messages, workspace_map
from taw.harness.routing_step import observe_task, route_task
from taw.harness.state import AgentState, RunDeps, contract_of, memory_scopes
from taw.harness.tool_step import gated, tools_node
from taw.tools.action_tools import ACTION_TOOLS
from taw.tools.browser_tool import INSPECT_PAGE
from taw.tools.builtin import READ_ARTIFACT, SEARCH_WORKSPACE
from taw.tools.disclosure import MORE_TOOLS, Disclosure, disclose
from taw.tools.memory_tools import PROPOSE_MEMORY, RECALL_MEMORY
from taw.tools.shell_tool import RUN_SHELL
from taw.tools.table_tool import AGGREGATE_TABLE, has_tables
from taw.tools.test_tool import RUN_TESTS

LIST_FILES = "list_workspace_files"
WORKSPACE_TOOLS = [LIST_FILES, "read_workspace_file", "count_lines"]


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
    graph.add_node("approval", partial(approval_node, deps=deps))
    graph.add_node("context", partial(context_node, deps=deps))
    graph.add_node("check", partial(check_node, deps=deps))
    graph.add_node("finish", partial(_finish_node, deps=deps))
    graph.add_edge(START, "model")
    graph.add_conditional_edges(
        "model", route_after_model, {"tools": "tools", "check": "check", "finish": "finish"}
    )
    graph.add_conditional_edges("check", route_after_check, {"model": "model", "finish": "finish"})
    graph.add_edge("tools", "approval")
    graph.add_edge("approval", "context")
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
    workspace = Workspace(contract.workspace_root) if contract.workspace_root else None
    task_id = task_id or str(uuid.uuid4())
    deps.store.append(task_id, "run.started", {"contract": contract.model_dump()})
    if denied := _denied(contract, deps):  # before anything is recalled or read (5.22.1)
        failure = {"status": "failed", "error": denied, "counters": dict(empty_counters())}
        deps.store.append(task_id, "run.failed", failure)
        return RunResult(task_id=task_id, status="failed", answer="", error=denied,
                         counters=failure["counters"])  # type: ignore[arg-type]  # fmt: skip
    if deps.retrieval and contract.workspace_root:  # the index is ready by the first search
        deps.retrieval.warm(contract.workspace_root)
    state, recalled, refused = _first_state(contract, deps, task_id, workspace is not None)
    if recalled.memories:
        deps.store.append(task_id, "memory.recalled", _recalled_payload(recalled))
    try:
        if refused:
            raise RoutingError(f"Attachment unavailable: {refused}")
        decision = route_task(contract, deps, state)
    except RoutingError as error:  # no model can take it: the task ends before any call
        failure = {"status": "failed", "error": str(error), "counters": dict(state["counters"])}
        deps.store.append(task_id, "run.failed", failure)
        return _result({**state, **failure})
    state["model_id"] = decision.selected if decision else ""
    final = build_graph(deps, checkpointer).invoke(state, _config(task_id, contract))
    return _result(final)


def _first_state(
    contract: TaskContract, deps: RunDeps, task_id: str, has_workspace: bool
) -> tuple[AgentState, Recall, str]:
    """The state a run starts from, what memory it recalled, and why its files are missing."""
    recalled = _recall(contract, deps, task_id)
    guide = guidance(contract, deps, task_id)
    try:
        files = attached(contract, deps, task_id)
    except AttachmentRefused as error:  # the stored bytes are gone or changed
        files, refused = Attached(), str(error)
    else:
        refused = ""
    root = contract.workspace_root
    found = Workspace(root).list_files() if root and has_workspace else []
    listed = workspace_map(found)
    notes = "\n\n".join(p for p in (listed, render(recalled), guide.skills, files.text) if p)
    messages = first_messages(contract, has_workspace, notes, guide.rules)
    if files.images:
        messages[-1] = {**messages[-1], "images": files.images}
    if files.documents:
        messages[-1] = {**messages[-1], "documents": files.documents,
                        "document_tokens": files.document_tokens}  # fmt: skip
    shown = _shown(deps, contract, [
        *(_workspace_tools(deps, contract, listed, has_tables(found)) if has_workspace else []),
        *_memory_tools(deps, contract, recalled),
        *guide.tools,
        *([READ_ARTIFACT] if files.needs_reader else []),
        # Registered only when an allowlist and a driver are set (5.16).
        *([INSPECT_PAGE] if INSPECT_PAGE in deps.catalog.names() else []),
        *deps.extra_tools,
    ])  # fmt: skip
    state: AgentState = {
        "task_id": task_id,
        "contract": contract.model_dump(),
        "messages": messages,
        "active_tools": shown.active,
        "deferred_tools": shown.deferred,
        "seen_calls": [],
        "counters": empty_counters(),
        "status": "running",
        "context_scale": 1.0,
        "answer": "",
        "error": "",
        "pending_actions": [],
        "model_id": "",
    }
    return state, recalled, refused


def _denied(contract: TaskContract, deps: RunDeps) -> str:
    """Why the task's creator may not start it; '' when they may or nobody checks."""
    if deps.enterprise is None:
        return ""
    decision = deps.enterprise.admit(contract)
    return "" if decision.allowed else str(EnterpriseDenied(decision))


def _offered(deps: RunDeps, contract: TaskContract, names: list[str]) -> list[str]:
    """Tools the creator could not call are not shown: a refused call wastes a turn."""
    names = [n for n in names if contract.autonomy != "observe" or not gated(deps.catalog, n)]
    return deps.enterprise.offered(contract.principal, names) if deps.enterprise else names


def _shown(deps: RunDeps, contract: TaskContract, names: list[str]) -> Disclosure:
    """What the model sees at the start; rarely needed groups wait for `more_tools`."""
    offered = _offered(deps, contract, names)
    if MORE_TOOLS not in deps.catalog.names():  # a catalog built without it shows everything
        return Disclosure(offered)
    return disclose(offered, contract.objective)


def _workspace_tools(deps: RunDeps, contract: TaskContract, listed: str, tables: bool) -> list[str]:
    tools = [t for t in WORKSPACE_TOOLS if not (listed and t == LIST_FILES)]  # already sent
    if tables and AGGREGATE_TABLE in deps.catalog.names():  # only with a CSV/TSV to add up
        tools.append(AGGREGATE_TABLE)
    tools += [SEARCH_WORKSPACE] if deps.retrieval else []
    if RUN_SHELL in deps.catalog.names():  # only registered when a sandbox works (5.15)
        tools.append(RUN_SHELL)
    if contract.autonomy != "observe":  # read-only tasks never see them
        tools += ACTION_TOOLS if deps.actions else ()
        tools += [RUN_TESTS] if RUN_TESTS in deps.catalog.names() else []  # 5.25
    return tools


def _recall(contract: TaskContract, deps: RunDeps, task_id: str) -> Recall:
    """Approved notes for this task, picked once at the start (agent.md 5.7)."""
    if deps.memory is None or not contract.memory:
        return Recall()
    return deps.memory.recall(memory_scopes(contract, deps), contract.objective, task_id)


def _memory_tools(deps: RunDeps, contract: TaskContract, recalled: Recall) -> list[str]:
    if deps.memory is None or not contract.memory:
        return []
    # The lookup tool is only worth its tokens when some notes did not come along. Offering
    # it always, for a stable prefix, cost more than it saved in a real trial (agent.md 9.19).
    return [PROPOSE_MEMORY, RECALL_MEMORY] if recalled.left_out else [PROPOSE_MEMORY]


def _recalled_payload(recalled: Recall) -> dict[str, Any]:
    return {
        "memory_ids": [m.id for m in recalled.memories],
        "always": len(recalled.always),
        "relevant": len(recalled.relevant),
        "left_out": recalled.left_out,
        "chars": len(render(recalled)),
    }


def resume_task(task_id: str, deps: RunDeps, checkpointer: BaseCheckpointSaver[Any]) -> RunResult:
    """Continue from the last checkpoint after an interruption."""
    graph = build_graph(deps, checkpointer)
    snapshot = graph.get_state({"configurable": {"thread_id": task_id}})
    if not snapshot.values:
        raise ValueError(f"No checkpoint for task {task_id}")
    contract = contract_of(snapshot.values)  # type: ignore[arg-type]
    if reseal(contract).content_hash != contract.content_hash:
        raise ValueError("Task Contract changed after the checkpoint")
    if denied := _denied(contract, deps):  # the policy may have changed since (5.22.1)
        raise ValueError(denied)
    if not snapshot.next:
        return _result(snapshot.values)
    routed = snapshot.values.get("model_id")
    if deps.fabric and routed and routed not in deps.fabric.model_ids():
        raise ValueError(f"The task's model is no longer registered: {routed}")
    waiting = bool(snapshot.interrupts)
    if waiting and _undecided(deps, snapshot.values):
        return _result({**snapshot.values, "__interrupt__": snapshot.interrupts})
    deps.store.append(task_id, "run.started", {"resumed": True})
    # A paused approval restarts only with a resume command; its value carries no decision.
    return _result(graph.invoke(Command(resume=True) if waiting else None,
                                _config(task_id, contract)))  # fmt: skip


def _undecided(deps: RunDeps, values: Any) -> list[str]:
    ids = [item["action_id"] for item in values.get("pending_actions") or []]
    return deps.actions.undecided(ids) if deps.actions else []


def _result(values: Any) -> RunResult:
    # Paused for a person: the graph state still says "running" (agent.md 5.6).
    waiting = bool(values.get("__interrupt__")) and values["status"] == "running"
    return RunResult(
        task_id=values["task_id"],
        status="awaiting_approval" if waiting else values["status"],
        answer=values["answer"],
        error=values["error"],
        counters=dict(values["counters"]),
    )
