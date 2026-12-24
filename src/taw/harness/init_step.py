"""Initial state assembly for a run: workspace map, memory recall, guidance, and tool disclosure."""

from __future__ import annotations

from typing import Any

from taw.adapters.workspace import Workspace
from taw.domain.attachments import AttachmentRefused
from taw.domain.budget import empty_counters
from taw.domain.contract import TaskContract
from taw.domain.memory import Recall, render
from taw.domain.messages import Message
from taw.enterprise.service import EnterpriseDenied
from taw.harness.attachment_step import Attached, attached
from taw.harness.delegate_step import asked_note, offered_helpers
from taw.harness.guidance_step import guidance
from taw.harness.policy import first_messages, workspace_map
from taw.harness.state import AgentState, RunDeps, memory_scopes
from taw.harness.tool_step import gated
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


def denied_reason(contract: TaskContract, deps: RunDeps) -> str:
    """Why the task's creator may not start it; '' when they may or nobody checks."""
    if deps.enterprise is None:
        return ""
    decision = deps.enterprise.admit(contract)
    return "" if decision.allowed else str(EnterpriseDenied(decision))


def first_state(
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
    shown = _shown(
        deps,
        contract,
        [
            *(_workspace_tools(deps, contract, listed, has_tables(found)) if has_workspace else []),
            *_memory_tools(deps, contract, recalled),
            *guide.tools,
            *([READ_ARTIFACT] if files.needs_reader else []),
            *([INSPECT_PAGE] if INSPECT_PAGE in deps.catalog.names() else []),
            *deps.extra_tools,
            *offered_helpers(deps, contract, has_workspace or bool(deps.extra_tools)),
        ],
    )
    messages = _initial_messages(contract, has_workspace, notes, guide.rules, files)
    if asked := asked_note(contract, shown.active):
        messages[-1] = {**messages[-1], "content": f"{messages[-1]['content']}\n\n{asked}"}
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


def recalled_payload(recalled: Recall) -> dict[str, Any]:
    return {
        "memory_ids": [m.id for m in recalled.memories],
        "always": len(recalled.always),
        "relevant": len(recalled.relevant),
        "left_out": recalled.left_out,
        "chars": len(render(recalled)),
    }


def _initial_messages(
    contract: TaskContract,
    has_workspace: bool,
    notes: str,
    rules: str,
    files: Attached,
) -> list[Message]:
    messages = first_messages(contract, has_workspace, notes, rules)
    if files.images:
        messages[-1] = {**messages[-1], "images": files.images}
    if files.documents:
        messages[-1] = {
            **messages[-1],
            "documents": files.documents,
            "document_tokens": files.document_tokens,
        }
    return messages


def _offered(deps: RunDeps, contract: TaskContract, names: list[str]) -> list[str]:
    """Tools the creator could not call are not shown: a refused call wastes a turn."""
    names = [n for n in names if contract.autonomy != "observe" or not gated(deps.catalog, n)]
    return deps.enterprise.offered(contract.principal, names) if deps.enterprise else names


def _shown(deps: RunDeps, contract: TaskContract, names: list[str]) -> Disclosure:
    """What the model sees at the start; rarely needed groups wait for `more_tools`."""
    offered = _offered(deps, contract, names)
    if MORE_TOOLS not in deps.catalog.names():  # a catalog built without it shows everything
        return Disclosure(offered)
    changes = contract.autonomy != "observe"  # a read-only task keeps the shortest list
    used = {name for turn in contract.history for name in turn.tools} if changes else set()
    return disclose(offered, contract.objective, deps.extra_groups, used)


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
    """Approved notes for this task, picked once at the start (design.md 5.7)."""
    if deps.memory is None or not contract.memory:
        return Recall()
    return deps.memory.recall(memory_scopes(contract, deps), contract.objective, task_id)


def _memory_tools(deps: RunDeps, contract: TaskContract, recalled: Recall) -> list[str]:
    if deps.memory is None or not contract.memory:
        return []
    # The lookup tool is only worth its tokens when some notes did not come along. Offering
    # it always, for a stable prefix, cost more than it saved in a real trial (design.md 9.19).
    return [PROPOSE_MEMORY, RECALL_MEMORY] if recalled.left_out else [PROPOSE_MEMORY]
