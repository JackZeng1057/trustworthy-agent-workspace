"""Bounded multi-agent plans: who works on what, within which share (design.md 5.17).

Ported from TAW's `ControlledCoordinator`. On unless switched off; at most three
workers, one level deep. A worker's workspace can only be the parent's or a
folder inside it, two workers never write the same output, and the shared
budget is split evenly. Workers cannot approve, commit or start more workers:
the runner gives them no tools for it. The plan is sealed with a hash and
checked again right before it runs.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_WORKERS = 3
MAX_DEPTH = 1
SUMMARY_CHARS = 6_000
Outcome = Literal["completed", "partial", "failed", "cancelled"]


class OrchestrationRefused(Exception):
    """The plan breaks a rule; the message says which."""


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SharedBudget(_Frozen):
    # Uncached input plus output, over all workers together.
    max_tokens: int = Field(ge=1, le=10_000_000)
    max_tool_calls: int = Field(ge=0, le=10_000)
    max_duration_s: int = Field(ge=1, le=3_600)


class WorkerSpec(_Frozen):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,31}$")
    # What a person reads on the worker's card; the id when empty.
    title: str = Field(default="", max_length=80)
    objective: str = Field(min_length=1, max_length=8_000)
    # None: the parent's workspace. Otherwise the parent's or a folder inside it.
    workspace: str | None = None
    # What this worker delivers; used as its success criteria. Never shared by two workers.
    output_targets: tuple[str, ...] = Field(default=(), max_length=8)
    depth: int = Field(default=1, ge=0)


class PlanInput(_Frozen):
    objective: str = Field(min_length=1, max_length=8_000)
    workspace: str | None = None
    budget: SharedBudget
    workers: tuple[WorkerSpec, ...] = Field(min_length=1)
    # Send a worker's answer back once when a citation is certainly wrong, as a conversation
    # does (design.md 5.11); the worker is then also told how to cite.
    check_citations: bool = True
    # The model the person pinned for the parent task; None: each worker is routed.
    model: str | None = Field(default=None, max_length=200)


class Allocation(WorkerSpec):
    budget: SharedBudget


class CoordinatorPlan(_Frozen):
    objective: str
    workspace: str | None
    budget: SharedBudget
    workers: tuple[Allocation, ...]
    plan_hash: str
    check_citations: bool = True
    model: str | None = None


class WorkerResult(_Frozen):
    worker_id: str
    task_id: str = ""
    status: Literal["completed", "failed"]
    summary: str = ""
    error: str = ""
    tokens_used: int = 0


class OrchestrationResult(_Frozen):
    plan_hash: str
    status: Outcome
    results: tuple[WorkerResult, ...]
    tokens_used: int


def _inside(child: str | None, parent: str | None) -> str | None:
    """The worker's workspace, resolved; refused when it reaches outside the parent's."""
    if child is None:
        return parent
    if parent is None:
        raise OrchestrationRefused("A worker cannot have a workspace when the plan has none")
    folder, root = Path(child).resolve(), Path(parent).resolve()
    if folder != root and root not in folder.parents:
        raise OrchestrationRefused(f"Worker workspace is outside the plan's: {child}")
    return str(folder)


class Coordinator:
    def __init__(self, enabled: bool = False, max_workers: int = MAX_WORKERS) -> None:
        if not 1 <= max_workers <= MAX_WORKERS:
            raise OrchestrationRefused(f"Coordinator supports 1-{MAX_WORKERS} workers")
        self.enabled, self.max_workers = enabled, max_workers

    def status(self) -> dict[str, object]:
        return {
            "enabled": self.enabled,
            "max_workers": self.max_workers,
            "max_depth": MAX_DEPTH,
            "worker_can_approve": False,
            "worker_can_commit": False,
            "worker_can_spawn": False,
            "shared_budget_required": True,
        }

    def plan(self, given: PlanInput) -> CoordinatorPlan:
        if not self.enabled:
            raise OrchestrationRefused("Multi-agent runs are off (TAW_MULTI_AGENT_ENABLED=false)")
        if len(given.workers) > self.max_workers:
            raise OrchestrationRefused(f"At most {self.max_workers} workers")
        if not given.objective.strip() or any(not w.objective.strip() for w in given.workers):
            raise OrchestrationRefused("The plan and every worker need an objective")
        ids: set[str] = set()
        targets: set[str] = set()
        for worker in given.workers:
            if worker.id in ids:
                raise OrchestrationRefused(f"Worker ids must be unique: {worker.id}")
            ids.add(worker.id)
            if worker.depth > MAX_DEPTH:
                raise OrchestrationRefused(f"Worker depth is at most {MAX_DEPTH}")
            if clash := targets & set(worker.output_targets):
                raise OrchestrationRefused(f"Two workers write the same output: {sorted(clash)}")
            targets |= set(worker.output_targets)
        root = _inside(given.workspace, given.workspace)
        return _sealed(given, root, len(given.workers))

    def verify(self, plan: CoordinatorPlan) -> CoordinatorPlan:
        """Re-plan from the plan's own content; refuse it if anything was changed."""
        workers = tuple(WorkerSpec(**w.model_dump(exclude={"budget"})) for w in plan.workers)
        again = self.plan(
            PlanInput(
                objective=plan.objective,
                workspace=plan.workspace,
                budget=plan.budget,
                workers=workers,
                check_citations=plan.check_citations,
                model=plan.model,
            )
        )
        if again != plan:
            raise OrchestrationRefused("Plan integrity check failed")
        return again


def _sealed(given: PlanInput, root: str | None, count: int) -> CoordinatorPlan:
    share = SharedBudget(
        max_tokens=max(1, given.budget.max_tokens // count),
        max_tool_calls=given.budget.max_tool_calls // count,
        max_duration_s=given.budget.max_duration_s,
    )
    workers = tuple(
        Allocation(
            **w.model_dump(exclude={"workspace"}),
            workspace=_inside(w.workspace, root),
            budget=share,
        )
        for w in given.workers
    )
    canonical = {
        "objective": given.objective,
        "workspace": root,
        "budget": given.budget.model_dump(),
        "workers": [w.model_dump() for w in workers],
        "check_citations": given.check_citations,
        "model": given.model,
    }
    digest = hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()
    return CoordinatorPlan(
        objective=given.objective,
        workspace=root,
        budget=given.budget,
        workers=workers,
        plan_hash=digest,
        check_citations=given.check_citations,
        model=given.model,
    )


def merged(
    plan: CoordinatorPlan, results: list[WorkerResult], cancelled: bool
) -> OrchestrationResult:
    """Results in plan order; all done is completed, none is failed, some is partial."""
    done = sum(r.status == "completed" for r in results)
    status: Outcome = (
        "cancelled"
        if cancelled
        else "completed"
        if done == len(results)
        else "failed"
        if done == 0
        else "partial"
    )
    return OrchestrationResult(
        plan_hash=plan.plan_hash,
        status=status,
        results=tuple(results),
        tokens_used=sum(r.tokens_used for r in results),
    )
