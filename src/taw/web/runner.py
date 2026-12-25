"""Shared HTTP task runner, settings, and status views (breaks api <-> web route cycles)."""

from __future__ import annotations

import logging
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from fastapi import Path as PathParam
from pydantic import BaseModel, Field

from taw.adapters.task_leases import TaskBusy, TaskLeaseLost
from taw.domain.actions import UNDECIDED
from taw.domain.contract import TaskContract, Turn, next_history, on_behalf_of
from taw.domain.events import ENDS, Event, EventType, tools_called
from taw.env import env
from taw.harness.carry_on import can_carry_on
from taw.harness.graph import resume_task, run_contract
from taw.harness.state import RunDeps
from taw.i18n import t
from taw.runtime import Runtime

_log = logging.getLogger(__name__)

TERMINAL = ENDS
OVER = frozenset({"completed", "failed", "budget_exceeded"})
UUID = r"^[0-9a-f-]{36}$"
TASK_ID = PathParam(pattern=UUID)
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class TaskView(BaseModel):
    task_id: str
    status: str
    answer: str | None = None
    error: str = ""
    counters: dict[str, int] = Field(default_factory=dict)
    # Failed only because the provider could not be used: a resume makes that call again (9.84).
    resumable: bool = False


@dataclass(frozen=True)
class ApiSettings:
    token: str | None = None
    workspaces: tuple[Path, ...] = ()
    workers: int = 2

    @classmethod
    def from_env(cls) -> ApiSettings:
        roots = [r for r in env("WORKSPACES", "").split(os.pathsep) if r]
        return cls(
            token=env("API_TOKEN") or None,
            workspaces=tuple(Path(r).resolve(strict=True) for r in roots),
            workers=int(env("API_WORKERS", "2")),
        )

    def workspace(self, requested: str) -> str:
        """The resolved workspace path, only when it lies under an allowed root."""
        if not self.workspaces:
            raise HTTPException(
                400,
                t(
                    "Workspaces are disabled (set TAW_WORKSPACES)",
                    "没有开放工作区（请设置 TAW_WORKSPACES）",
                ),
            )
        try:
            path = Path(requested).resolve(strict=True)
        except OSError as error:
            raise HTTPException(400, t("Workspace does not exist", "工作区不存在")) from error
        if not path.is_dir() or not any(path == r or r in path.parents for r in self.workspaces):
            raise HTTPException(
                403, t("Workspace is outside the allowed roots", "工作区不在允许的目录范围内")
            )
        return str(path)


@dataclass
class TaskRunner:
    runtime: Runtime
    workers: int
    _running: set[str] = field(default_factory=set)
    # Tasks a person asked to stop -> what to say; read before each call and while it streams.
    _stopping: dict[str, str] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self) -> None:
        self._pool = ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix="task")

    def submit(self, task_id: str, work: Any) -> None:
        with self._lock:
            if task_id in self._running:
                raise HTTPException(409, t("Task is already running", "任务已经在运行"))
            self._running.add(task_id)
        try:
            self._pool.submit(self._guarded, task_id, work)
        except Exception:
            with self._lock:
                self._running.discard(task_id)
            raise

    def _guarded(self, task_id: str, work: Any) -> None:
        try:
            work()
        except TaskLeaseLost as error:
            _log.info("%s", error)
            return
        except TaskBusy as error:  # running in another TAW process: not a failure of it
            _log.info("%s", error)
        except Exception as error:  # recorded, so the status endpoint can report it
            _log.exception("Task %s failed unexpectedly", task_id)
            failure = {"status": "failed", "error": str(error)[:500]}
            self.runtime.deps.store.append(task_id, "run.failed", failure)
        finally:
            with self._lock:
                self._running.discard(task_id)
                self._stopping.pop(task_id, None)
        try:  # approved while it was still saving its pause: nobody else would resume it
            self.resume_if_decided(task_id)
        except Exception:  # the run itself is over and recorded; only the follow-up failed
            _log.exception("Task %s could not be resumed after its approvals", task_id)

    def resume_if_decided(self, task_id: str) -> bool:
        """Resume a paused task once none of its actions waits for a person. Asked both when
        a decision lands and when the run stops, so whichever comes last resumes it."""
        view = self.view(task_id)
        if view is None or view.status != "awaiting_approval":
            return False
        if any(r.action.status in UNDECIDED for r in self.runtime.actions.listing(task_id=task_id)):
            return False
        try:
            self.resume(task_id)
        except HTTPException:  # 409: the other check resumed it first
            return False
        return True

    def start(self, contract: TaskContract, actor: str) -> str:
        """Run `contract` as created by `actor` (sealed into it when enterprise is on)."""
        if self.runtime.enterprise is not None:
            contract = on_behalf_of(contract, actor)
        task_id = str(uuid.uuid4())
        deps, saver = self._stoppable(task_id), self.runtime.saver
        self.submit(task_id, lambda: run_contract(contract, deps, saver, task_id))
        return task_id

    def _stoppable(self, task_id: str) -> RunDeps:
        return replace(self.runtime.deps, stop=lambda: self._stopping.get(task_id, ""))

    def cancel(self, task_id: str, reason: str) -> bool:
        """Stop a task running here, its helpers with it; False when it is not running here."""
        with self._lock:
            if task_id not in self._running:
                return False
            self._stopping[task_id] = reason
        return True

    def resume(self, task_id: str) -> None:
        with self._lock:
            here = task_id in self._running
        if not here and self._elsewhere(task_id):  # here: `submit` says it is running
            raise HTTPException(
                409, t("Task is running in another TAW process", "任务正在另一个 TAW 进程里运行")
            )
        deps, saver = self._stoppable(task_id), self.runtime.saver
        self.submit(task_id, lambda: resume_task(task_id, deps, saver))

    def workspace_of(self, task_id: str) -> str | None:
        """The workspace the task's contract was started in, if any."""
        first = self.runtime.deps.store.first_event(task_id)
        found = first.payload.get("contract") if first else None
        return TaskContract.model_validate(found).workspace_root if found else None

    def history_after(self, previous: str) -> tuple[Turn, ...]:
        """The conversation so far, ending with `previous`; it must have finished."""
        first = self.runtime.deps.store.first_event(previous)
        if first is None or "contract" not in first.payload:
            raise HTTPException(404, t("Unknown previous task", "找不到上一个任务"))
        if self._is_running(previous):
            raise HTTPException(409, t("Previous task is still running", "上一个任务还在运行"))
        contract = TaskContract.model_validate(first.payload["contract"])
        store = self.runtime.deps.store
        answer = store.answer(previous) or ""
        return next_history(contract, answer, tools_called(store.events(previous)))

    def view(self, task_id: str, *, summary: bool = False) -> TaskView | None:
        store = self.runtime.deps.store
        running = self._is_running(task_id)
        if running:
            return TaskView(task_id=task_id, status="running")
        latest = store.last_event(task_id)
        if latest is None:
            return None
        # An end before the latest start is not one: the task was resumed after it failed.
        boundary: frozenset[EventType] = TERMINAL | {"run.started"}
        terminal = latest if latest.type in boundary else store.last_event(task_id, boundary)
        if terminal is None or terminal.type not in TERMINAL:
            return TaskView(task_id=task_id, status=_stopped(latest))
        return TaskView(
            task_id=task_id,
            status=str(terminal.payload.get("status", "failed")),
            answer=None if summary else store.answer(task_id),
            error=str(terminal.payload.get("error", "")),
            counters=dict(terminal.payload.get("counters", {})),
            resumable=(
                not summary and terminal.type == "run.failed" and can_carry_on(store, task_id)
            ),
        )

    def _is_running(self, task_id: str) -> bool:
        """Here, or in another TAW process sharing this home (the terminal, design.md 9.61)."""
        with self._lock:
            here = task_id in self._running
        return here or self._elsewhere(task_id)

    def _elsewhere(self, task_id: str) -> bool:
        leases = self.runtime.deps.leases
        return leases is not None and leases.holder(task_id) is not None

    def close(self) -> None:
        self._pool.shutdown(wait=True)


def _stopped(latest: Event | None) -> str:
    """Not running and not finished: waiting for an approval, or cut off mid-run."""
    waiting = latest is not None and latest.type == "approval.requested"
    return "awaiting_approval" if waiting else "interrupted"
