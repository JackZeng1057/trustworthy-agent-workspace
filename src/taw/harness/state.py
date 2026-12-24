"""Graph state and run dependencies (design.md 5).

State holds only JSON-compatible values so the LangGraph checkpointer can
persist it; collaborators that cannot be serialized live in `RunDeps`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Literal, NotRequired, Protocol, TypedDict

from taw.actions.service import ActionService
from taw.adapters.attachment_store import AttachmentStore
from taw.adapters.delta_hub import DeltaHub
from taw.adapters.sqlite_store import SqliteStore
from taw.adapters.task_leases import TaskLease, TaskLeases
from taw.domain.budget import Counters, total_left
from taw.domain.context import DEFAULT_COMPACTION, CompactionSettings
from taw.domain.contract import TaskContract
from taw.domain.enterprise import recall_scopes
from taw.domain.events import ModelAdapter
from taw.domain.messages import Message
from taw.domain.models import Location
from taw.domain.orchestration import OrchestrationResult, PlanInput
from taw.enterprise.service import Enterprise
from taw.memory.service import MemoryService
from taw.models.fabric import ModelFabric
from taw.retrieval.service import Retrieval
from taw.skills.service import SkillService
from taw.tools.catalog import ToolCatalog

RunStatus = Literal["running", "completed", "failed", "budget_exceeded"]


class RunStopped(Exception):
    """A person (or a deadline) ended the run while a model call was streaming."""


class HelperRunner(Protocol):
    def delegate(
        self,
        given: PlanInput,
        *,
        principal: str | None,
        halted: Callable[[], str] | None,
        on_start: Callable[[str, dict[str, str]], None],
    ) -> OrchestrationResult:
        """Run the plan and wait. `halted` says why the parent must stop, "" to go on;
        `on_start` gets the execution id and each worker's task id before any starts."""
        ...


class AgentState(TypedDict):
    task_id: str
    contract: dict[str, object]
    messages: list[Message]
    active_tools: list[str]
    # Tool groups held back until the task needs them (tools/disclosure.py, design.md 9.39).
    deferred_tools: NotRequired[dict[str, list[str]]]
    seen_calls: list[str]
    counters: Counters
    status: RunStatus
    # Provider-counted input per estimated token on the last call (design.md 5.1).
    context_scale: float
    answer: str
    error: str
    # File actions proposed in the latest tool round, settled before the next model
    # call: [{"tool_call_id", "action_id"}] (design.md 5.6).
    pending_actions: list[dict[str, str]]
    # The model routed for this task at its start; a resumed task keeps it (design.md 5.8).
    model_id: str
    # Answers sent back by the check node, and whether the latest one was (design.md 5.11).
    corrections: NotRequired[int]
    check_retry: NotRequired[bool]
    # The output limit's multiple, raised for the rest of the run by a reply cut off at the
    # limit (design.md 9.38, 9.40); and how many empty cut-off replies were asked again.
    output_scale: NotRequired[int]
    cut_offs: NotRequired[int]
    # A change was asked for and only described, so the answer went back once (unedited.py).
    unedited_sent: NotRequired[bool]
    # That answer, kept until the next one says whether a change was needed at all (9.84).
    unedited_answer: NotRequired[str]
    # Helpers were switched on and none was sent, so the answer went back once (delegate_step).
    helpers_reminded: NotRequired[bool]
    # The model a task was routed to, when a failed answer moved it on (escalation.py).
    escalated_from: NotRequired[str]


@dataclass(frozen=True)
class RunDeps:
    model: ModelAdapter
    catalog: ToolCatalog
    store: SqliteStore
    # None turns the context safety net off.
    compaction: CompactionSettings | None = DEFAULT_COMPACTION
    # None: no search_workspace tool (design.md 5.2).
    retrieval: Retrieval | None = None
    # Offered from the first call whatever the workspace (MCP tools, design.md 5.3).
    extra_tools: tuple[str, ...] = ()
    # MCP server -> its tools, for servers shown only on request or via `more_tools`.
    extra_groups: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    # None: no task can propose file changes, whatever its contract says.
    actions: ActionService | None = None
    # None: no task recalls or proposes memory, whatever its contract says.
    memory: MemoryService | None = None
    # None: every task runs on `model`. Otherwise the task's model is routed among these.
    fabric: ModelFabric | None = None
    # Only models running here (`local`) or only remote ones (`cloud`) may be routed.
    route_location: Location | None = None
    # None: answers arrive whole. Otherwise text is published here as it is generated.
    deltas: DeltaHub | None = None
    # None: no task picks or proposes skills, whatever its contract says (design.md 5.10).
    skills: SkillService | None = None
    # None: tasks cannot carry attachments (design.md 5.12).
    attachments: AttachmentStore | None = None
    # Asked before every model call; a non-empty answer ends the run as failed with that
    # reason (a multi-agent worker's time limit or cancellation, design.md 5.17).
    stop: Callable[[], str] | None = None
    # Runs a plan of read-only helpers (orchestration/service.py); None: no task gets them,
    # whatever its contract says. Always None for a helper, so it cannot start more (5.27).
    helpers: HelperRunner | None = None
    # None: enterprise features are off. Otherwise every task and guarded tool call is
    # checked against the creator's roles and the organization policy (design.md 5.22.1).
    enterprise: Enterprise | None = None
    # The provider profile in force (adapters/provider_profiles.py), "" when none: each
    # model call records it, so usage and failures add up per profile on the page.
    provider: str = ""
    # The runtime shares leases between processes; only a running task has a particular lease.
    leases: TaskLeases | None = None
    lease: TaskLease | None = None

    def check_lease(self) -> None:
        if self.lease is not None:
            self.lease.check()


def model_of(deps: RunDeps, state: AgentState) -> ModelAdapter:
    """The adapter this task was routed to; the single configured model without a fabric."""
    model_id = state.get("model_id")
    return deps.fabric.adapter(model_id) if deps.fabric and model_id else deps.model


def memory_scopes(contract: TaskContract, deps: RunDeps) -> tuple[str, ...]:
    """The creator's own notes, the workspace's, and their teams' when enterprise is on (5.22.3)."""
    config = deps.enterprise.config if deps.enterprise else None
    return recall_scopes(config, contract.principal, contract.workspace_root)


def contract_of(state: AgentState) -> TaskContract:
    return TaskContract.model_validate(state["contract"])


def output_limit(state: AgentState, deps: RunDeps) -> int:
    """This call's output limit: the contract's, raised after a reply cut off at the limit
    (model_step), never past the organization's cap. The context window reserves the same."""
    budget = contract_of(state).budget
    limit = budget.max_output_tokens * state.get("output_scale", 1)
    if deps.enterprise is not None:
        limit = min(limit, deps.enterprise.config.policy.max_task_budget.max_output_tokens)
    left = total_left(budget, state["counters"])  # a worker's share (bounded)
    return limit if left is None else max(1, min(limit, left))
