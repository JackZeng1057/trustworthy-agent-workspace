"""Shared HTTP task runner, settings, and status views (breaks api <-> web route cycles)."""

from __future__ import annotations

import logging
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from fastapi import Path as PathParam
from pydantic import BaseModel, Field

from taw.domain.contract import TaskContract, Turn, next_history, on_behalf_of
from taw.domain.events import Event, EventType
from taw.env import env
from taw.harness.graph import resume_task, run_contract
from taw.runtime import Runtime

_log = logging.getLogger(__name__)

TERMINAL: frozenset[EventType] = frozenset({"run.completed", "run.failed", "budget.exceeded"})
UUID = r"^[0-9a-f-]{36}$"
TASK_ID = PathParam(pattern=UUID)
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class TaskView(BaseModel):
    task_id: str
    status: str
    answer: str | None = None
    error: str = ""
    counters: dict[str, int] = Field(default_factory=dict)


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
            raise HTTPException(400, "Workspaces are disabled (set TAW_WORKSPACES)")
        try:
            path = Path(requested).resolve(strict=True)
        except OSError as error:
            raise HTTPException(400, "Workspace does not exist") from error
        if not path.is_dir() or not any(path == r or r in path.parents for r in self.workspaces):
            raise HTTPException(403, "Workspace is outside the allowed roots")
        return str(path)


@dataclass
class TaskRunner:
    runtime: Runtime
    workers: int
    _running: set[str] = field(default_factory=set)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self) -> None:
        self._pool = ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix="task")

    def submit(self, task_id: str, work: Any) -> None:
        with self._lock:
            if task_id in self._running:
                raise HTTPException(409, "Task is already running")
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
        except Exception as error:  # recorded, so the status endpoint can report it
            _log.exception("Task %s failed unexpectedly", task_id)
            failure = {"status": "failed", "error": str(error)[:500]}
            self.runtime.deps.store.append(task_id, "run.failed", failure)
        finally:
            with self._lock:
                self._running.discard(task_id)

    def start(self, contract: TaskContract, actor: str) -> str:
        """Run `contract` as created by `actor` (sealed into it when enterprise is on)."""
        if self.runtime.enterprise is not None:
            contract = on_behalf_of(contract, actor)
        task_id = str(uuid.uuid4())
        deps, saver = self.runtime.deps, self.runtime.saver
        self.submit(task_id, lambda: run_contract(contract, deps, saver, task_id))
        return task_id

    def resume(self, task_id: str) -> None:
        deps, saver = self.runtime.deps, self.runtime.saver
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
            raise HTTPException(404, "Unknown previous task")
        with self._lock:
            if previous in self._running:
                raise HTTPException(409, "Previous task is still running")
        contract = TaskContract.model_validate(first.payload["contract"])
        answer = self.runtime.deps.store.answer(previous) or ""
        return next_history(contract, answer)

    def view(self, task_id: str) -> TaskView | None:
        store = self.runtime.deps.store
        latest = store.last_event(task_id)
        with self._lock:
            running = task_id in self._running
        if latest is None and not running:
            return None
        terminal = (
            latest
            if latest is not None and latest.type in TERMINAL
            else store.last_event(task_id, TERMINAL)
        )
        if running or terminal is None:
            return TaskView(task_id=task_id, status="running" if running else _stopped(latest))
        return TaskView(
            task_id=task_id,
            status=str(terminal.payload.get("status", "failed")),
            answer=store.answer(task_id),
            error=str(terminal.payload.get("error", "")),
            counters=dict(terminal.payload.get("counters", {})),
        )

    def close(self) -> None:
        self._pool.shutdown(wait=True)


def _stopped(latest: Event | None) -> str:
    """Not running and not finished: waiting for an approval, or cut off mid-run."""
    waiting = latest is not None and latest.type == "approval.requested"
    return "awaiting_approval" if waiting else "interrupted"
