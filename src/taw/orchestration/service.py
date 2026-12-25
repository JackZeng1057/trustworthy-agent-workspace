"""Running a multi-agent plan: workers side by side, results merged in plan order (5.17).

Each worker is an ordinary task, run on the same graph with its share of the
budget in `bounded` mode. It gets no way to change anything: file actions,
memory and skill proposals are switched off and MCP tools that may write are
left out, and there is no tool that starts another worker. A worker is told
to stop before its next model call once the shared time runs out or a person
cancels; one that fails does not stop the others. A call already under way is
waited for (each call has its own deadline), so what it used is counted and no
worker is still running once the result is in; a worker that finishes after the
time ran out or the cancel counts as failed, as one over its share does.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field, replace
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


@dataclass(frozen=True)
class _Parent:
    """The task that sent the workers: why it must stop, and the ids it gave them."""

    halted: Callable[[], str] | None = None
    tasks: dict[str, str] = field(default_factory=dict)


_ALONE = _Parent()  # started by a person, not by a task


class OrchestrationService:
    def __init__(
        self,
        coordinator: Coordinator,
        ledger: SqliteOrchestrationStore,
        deps: Callable[[], RunDeps],
        saver: Any,
    ) -> None:
        self.coordinator, self.ledger = coordinator, ledger
        self._deps, self._saver = deps, saver
        self._cancels: dict[str, threading.Event] = {}
        self._lock = threading.Condition()
        self._closing = False

    def close(self) -> None:
        """Let in-flight calls settle and persist their outcome before closing SQLite."""
        with self._lock:
            self._closing = True
            for cancel in self._cancels.values():
                cancel.set()
            self._lock.wait_for(lambda: not self._cancels)

    def _done(self, execution_id: str) -> None:
        with self._lock:
            self._cancels.pop(execution_id, None)
            self._lock.notify_all()

    def _start_failed(self, execution_id: str, error: BaseException) -> None:
        try:
            self.ledger.finished(execution_id, "failed", None, str(error))
        finally:
            self._done(execution_id)

    def start(self, given: PlanInput, principal: str | None = None) -> str:
        """Check the plan, record it, and run it in the background; returns the execution id.

        `principal`: who started it; every worker runs as a task of theirs (design.md 5.22.1).
        """
        plan = self.coordinator.plan(given)
        execution_id, cancel = self._opened(plan)
        thread = threading.Thread(
            target=self._finish,
            args=(execution_id, plan, cancel, principal),
            daemon=True,
            name=f"orchestration-{execution_id[:8]}",
        )
        try:
            thread.start()
        except BaseException as error:
            self._start_failed(execution_id, error)
            raise
        return execution_id

    def run(
        self, given: PlanInput, cancel: threading.Event, principal: str | None = None
    ) -> tuple[str, OrchestrationResult]:
        """The same, waiting for the result (the terminal)."""
        plan = self.coordinator.plan(given)
        execution_id, _ = self._opened(plan, cancel)
        return execution_id, self._finish(execution_id, plan, cancel, principal)

    def delegate(
        self,
        given: PlanInput,
        *,
        principal: str | None,
        halted: Callable[[], str] | None,
        on_start: Callable[[str, dict[str, str]], None],
    ) -> OrchestrationResult:
        """A task's own helpers (design.md 5.27): run in its thread, stopped when it is."""
        plan = self.coordinator.plan(given)
        execution_id, cancel = self._opened(plan)
        tasks = {worker.id: str(uuid.uuid4()) for worker in plan.workers}
        try:
            on_start(execution_id, tasks)
        except BaseException as error:
            self._start_failed(execution_id, error)
            raise
        return self._finish(execution_id, plan, cancel, principal, _Parent(halted, tasks))

    def cancel(self, execution_id: str) -> bool:
        with self._lock:
            found = self._cancels.get(execution_id)
        if found:
            found.set()
        return found is not None

    def _opened(
        self, plan: CoordinatorPlan, cancel: threading.Event | None = None
    ) -> tuple[str, threading.Event]:
        with self._lock:
            if self._closing:
                raise RuntimeError("Orchestration service is closing")
            execution_id, cancel = self.ledger.started(plan), cancel or threading.Event()
            self._cancels[execution_id] = cancel
        return execution_id, cancel

    def _finish(
        self,
        execution_id: str,
        plan: CoordinatorPlan,
        cancel: threading.Event,
        principal: str | None = None,
        parent: _Parent = _ALONE,
    ) -> OrchestrationResult:
        try:
            result = self.execute(plan, cancel, principal, parent)
        except Exception as error:
            self.ledger.finished(execution_id, "failed", None, str(error))
            raise
        except BaseException:  # Ctrl+C in the terminal: the ledger must not say "running"
            self.ledger.finished(execution_id, "cancelled", None, "Interrupted")
            raise
        else:
            self.ledger.finished(execution_id, result.status, result)
            return result
        finally:
            self._done(execution_id)

    def execute(
        self,
        plan: CoordinatorPlan,
        cancel: threading.Event,
        principal: str | None = None,
        parent: _Parent = _ALONE,
    ) -> OrchestrationResult:
        plan = self.coordinator.verify(plan)
        deadline = time.monotonic() + plan.budget.max_duration_s

        def stop() -> str:
            if cancel.is_set():
                return "Cancelled by a person"
            if parent.halted and (reason := parent.halted()):
                return reason
            return "Time budget exceeded" if time.monotonic() > deadline else ""

        # Waits for every worker: one still in a call when the time ran out was spending
        # tokens nobody counted, and its task ended as completed after the run had said it
        # failed (a real 8-second plan, 2026-12-15).
        with ThreadPoolExecutor(len(plan.workers), thread_name_prefix="worker") as pool:
            futures = [
                pool.submit(
                    self._worker, worker, stop, principal, plan, parent.tasks.get(worker.id)
                )
                for worker in plan.workers
            ]
            try:
                results = [_outcome(w, f) for w, f in zip(plan.workers, futures, strict=True)]
            except BaseException:  # Ctrl+C: no worker starts another call
                cancel.set()
                raise
        return merged(plan, results, cancel.is_set())

    def _worker(
        self,
        worker: Allocation,
        stop: Callable[[], str],
        principal: str | None,
        plan: CoordinatorPlan,
        task_id: str | None,
    ) -> WorkerResult:
        if reason := stop():
            return _failed(worker, reason)
        deps = _read_only(self._deps(), stop)
        share = worker.budget
        budget = Budget(
            execution_mode="bounded",
            max_tool_calls=share.max_tool_calls,
            max_uncached_input_tokens=share.max_tokens,
            max_output_tokens=min(4_000, share.max_tokens),
            max_total_tokens=share.max_tokens,
        )
        contract = make_contract(
            worker.objective,
            workspace_root=worker.workspace,
            budget=budget,
            success_criteria=worker.output_targets or None,
            check_citations=plan.check_citations,
            principal=principal,
            model=plan.model,
        )
        result = run_contract(contract, deps, self._saver, task_id)
        used = uncached(result.counters) + result.counters["output_tokens"]  # type: ignore[arg-type]
        summary = result.answer[:SUMMARY_CHARS]
        if result.status != "completed":
            error = result.error or f"Worker ended as {result.status}"
            return _failed(worker, error, result.task_id, used, summary)
        if late := stop():  # its last call came back after the time ran out or the cancel
            return _failed(worker, late, result.task_id, used, summary)
        if used > share.max_tokens:
            error = f"Worker used {used:,} tokens, over its share of {share.max_tokens:,}"
            return _failed(worker, error, result.task_id, used, summary)
        return WorkerResult(
            worker_id=worker.id,
            task_id=result.task_id,
            status="completed",
            summary=summary,
            tokens_used=used,
        )


def _read_only(base: RunDeps, stop: Callable[[], str]) -> RunDeps:
    """A worker's dependencies: nothing that proposes, commits or writes (design.md 5.17)."""

    def reads(name: str) -> bool:
        manifest = base.catalog.manifest(name)
        return manifest is not None and manifest.side_effect != "local_write"

    tools = tuple(name for name in base.extra_tools if reads(name))
    return replace(
        base,
        actions=None,
        memory=None,
        skills=None,
        deltas=None,
        helpers=None,
        stop=stop,
        extra_tools=tools,
    )


def _outcome(worker: Allocation, future: Future[WorkerResult]) -> WorkerResult:
    try:
        return future.result()
    except Exception as error:
        return _failed(worker, str(error))


def _failed(
    worker: Allocation, error: str, task_id: str = "", used: int = 0, summary: str = ""
) -> WorkerResult:
    return WorkerResult(
        worker_id=worker.id,
        task_id=task_id,
        status="failed",
        error=error[:2_000],
        tokens_used=used,
        summary=summary,
    )
