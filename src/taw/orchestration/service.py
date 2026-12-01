"""Running a multi-agent plan: workers side by side, results merged in plan order (5.17).

Each worker is an ordinary task, run on the same graph with its share of the
budget in `bounded` mode. It gets no way to change anything: file actions,
memory and skill proposals are switched off and MCP tools that may write are
left out, and there is no tool that starts another worker. A worker is told
to stop before its next model call once the shared time runs out or a person
cancels; one that fails does not stop the others.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import replace
from typing import Any

from taw.adapters.orchestration_store import SqliteOrchestrationStore
from taw.domain.budget import uncached
from taw.domain.contract import Budget, make_contract
from taw.domain.orchestration import (
    SUMMARY_CHARS,
    Allocation,
    Coordinator,
    CoordinatorPlan,
    OrchestrationResult,
    PlanInput,
    WorkerResult,
    merged,
)
from taw.harness.graph import run_contract
from taw.harness.state import RunDeps

# How long past the shared time limit a worker may take to notice it must stop.
GRACE_S = 30.0


class OrchestrationService:
    def __init__(self, coordinator: Coordinator, ledger: SqliteOrchestrationStore,
                 deps: Callable[[], RunDeps], saver: Any) -> None:  # fmt: skip
        self.coordinator, self.ledger = coordinator, ledger
        self._deps, self._saver = deps, saver
        self._cancels: dict[str, threading.Event] = {}
        self._lock = threading.Lock()

    def start(self, given: PlanInput, principal: str | None = None) -> str:
        """Check the plan, record it, and run it in the background; returns the execution id.

        `principal`: who started it; every worker runs as a task of theirs (design.md 5.22.1).
        """
        plan = self.coordinator.plan(given)
        execution_id, cancel = self._opened(plan)
        threading.Thread(target=self._finish, args=(execution_id, plan, cancel, principal),
                         daemon=True,
                         name=f"orchestration-{execution_id[:8]}").start()  # fmt: skip
        return execution_id

    def run(self, given: PlanInput, cancel: threading.Event,
            principal: str | None = None) -> tuple[str, OrchestrationResult]:  # fmt: skip
        """The same, waiting for the result (the terminal)."""
        plan = self.coordinator.plan(given)
        execution_id, _ = self._opened(plan, cancel)
        return execution_id, self._finish(execution_id, plan, cancel, principal)

    def cancel(self, execution_id: str) -> bool:
        with self._lock:
            found = self._cancels.get(execution_id)
        if found:
            found.set()
        return found is not None

    def _opened(self, plan: CoordinatorPlan,
                cancel: threading.Event | None = None) -> tuple[str, threading.Event]:  # fmt: skip
        execution_id, cancel = self.ledger.started(plan), cancel or threading.Event()
        with self._lock:
            self._cancels[execution_id] = cancel
        return execution_id, cancel

    def _finish(self, execution_id: str, plan: CoordinatorPlan, cancel: threading.Event,
                principal: str | None = None) -> OrchestrationResult:  # fmt: skip
        try:
            result = self.execute(plan, cancel, principal)
        except Exception as error:
            self.ledger.finished(execution_id, "failed", None, str(error))
            raise
        finally:
            with self._lock:
                self._cancels.pop(execution_id, None)
        self.ledger.finished(execution_id, result.status, result)
        return result

    def execute(self, plan: CoordinatorPlan, cancel: threading.Event,
                principal: str | None = None) -> OrchestrationResult:  # fmt: skip
        plan = self.coordinator.verify(plan)
        deadline = time.monotonic() + plan.budget.max_duration_s

        def stop() -> str:
            if cancel.is_set():
                return "Cancelled by a person"
            return "Time budget exceeded" if time.monotonic() > deadline else ""

        pool = ThreadPoolExecutor(len(plan.workers), thread_name_prefix="worker")
        futures = [pool.submit(self._worker, worker, stop, principal) for worker in plan.workers]
        results: list[WorkerResult] = []
        for worker, future in zip(plan.workers, futures, strict=True):
            wait = max(0.0, deadline + GRACE_S - time.monotonic())
            try:
                results.append(future.result(timeout=wait))
            except FutureTimeout:
                results.append(_failed(worker, "Did not stop within the time limit"))
            except Exception as error:
                results.append(_failed(worker, str(error)))
        pool.shutdown(wait=False, cancel_futures=True)
        return merged(plan, results, cancel.is_set())

    def _worker(self, worker: Allocation, stop: Callable[[], str],
                principal: str | None = None) -> WorkerResult:  # fmt: skip
        if reason := stop():
            return _failed(worker, reason)
        deps = _read_only(self._deps(), stop)
        share = worker.budget
        budget = Budget(execution_mode="bounded", max_tool_calls=share.max_tool_calls,
                        max_uncached_input_tokens=share.max_tokens,
                        max_output_tokens=min(4_000, share.max_tokens),
                        max_total_tokens=share.max_tokens)  # fmt: skip
        contract = make_contract(worker.objective, workspace_root=worker.workspace, budget=budget,
                                 success_criteria=worker.output_targets or None,
                                 principal=principal)  # fmt: skip
        result = run_contract(contract, deps, self._saver)
        used = uncached(result.counters) + result.counters["output_tokens"]  # type: ignore[arg-type]
        summary = result.answer[:SUMMARY_CHARS]
        if result.status != "completed":
            error = result.error or f"Worker ended as {result.status}"
            return _failed(worker, error, result.task_id, used, summary)
        if used > share.max_tokens:
            error = f"Worker used {used:,} tokens, over its share of {share.max_tokens:,}"
            return _failed(worker, error, result.task_id, used, summary)
        return WorkerResult(worker_id=worker.id, task_id=result.task_id, status="completed",
                            summary=summary, tokens_used=used)  # fmt: skip


def _read_only(base: RunDeps, stop: Callable[[], str]) -> RunDeps:
    """A worker's dependencies: nothing that proposes, commits or writes (design.md 5.17)."""

    def reads(name: str) -> bool:
        manifest = base.catalog.manifest(name)
        return manifest is not None and manifest.side_effect != "local_write"

    tools = tuple(name for name in base.extra_tools if reads(name))
    return replace(base, actions=None, memory=None, skills=None, deltas=None, stop=stop,
                   extra_tools=tools)  # fmt: skip


def _failed(worker: Allocation, error: str, task_id: str = "", used: int = 0,
            summary: str = "") -> WorkerResult:  # fmt: skip
    return WorkerResult(worker_id=worker.id, task_id=task_id, status="failed", error=error[:2_000],
                        tokens_used=used, summary=summary)  # fmt: skip
