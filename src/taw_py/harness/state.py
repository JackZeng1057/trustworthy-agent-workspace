"""Graph state and run dependencies (agent.md 5).

State holds only JSON-compatible values so the LangGraph checkpointer can
persist it; collaborators that cannot be serialized live in `RunDeps`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, TypedDict

from taw_py.adapters.sqlite_store import SqliteStore
from taw_py.domain.budget import Counters
from taw_py.domain.contract import TaskContract
from taw_py.domain.events import ModelAdapter
from taw_py.domain.messages import Message
from taw_py.tools.catalog import ToolCatalog

RunStatus = Literal["running", "completed", "failed", "budget_exceeded"]


class AgentState(TypedDict):
    task_id: str
    contract: dict[str, object]
    messages: list[Message]
    active_tools: list[str]
    seen_calls: list[str]
    counters: Counters
    status: RunStatus
    answer: str
    error: str


@dataclass(frozen=True)
class RunDeps:
    model: ModelAdapter
    catalog: ToolCatalog
    store: SqliteStore


def contract_of(state: AgentState) -> TaskContract:
    return TaskContract.model_validate(state["contract"])
