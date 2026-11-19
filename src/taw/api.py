"""Task API (agent.md 5.4): FastAPI over the same runtime as the CLI. Optional `api` extra.

Safe by default: binds to loopback; any other address needs `TAW_API_TOKEN`.
Workspaces must sit under a root listed in `TAW_WORKSPACES` (os.pathsep
separated); with none listed, tasks run without a workspace. Runs execute in a
small thread pool; status and answers are read back from the event store, so
they survive an API restart.
"""

from __future__ import annotations

import hmac
import os
import threading
import uuid
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi import Path as PathParam
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from taw.domain.actions import Autonomy
from taw.domain.checks import OutputChecks
from taw.domain.contract import TaskContract, Turn, make_contract, next_history, on_behalf_of
from taw.domain.enterprise import MEMBER_PREFIX
from taw.domain.skills import Mode
from taw.enterprise.service import EnterpriseDenied
from taw.env import env
from taw.harness.graph import resume_task, run_contract
from taw.runtime import Runtime, open_runtime
from taw.web.action_routes import mount_actions
from taw.web.attachment_routes import AttachmentRef, mount_attachments, resolve
from taw.web.browser_routes import mount_browser
from taw.web.capsule_routes import mount_capsules
from taw.web.config_routes import mount_config
from taw.web.enterprise_routes import mount_enterprise
from taw.web.identity import API_ACTOR, Actor, requiring
from taw.web.memory_routes import mount_memory
from taw.web.model_routes import known_model, mount_models
from taw.web.orchestration_routes import mount_orchestration
from taw.web.routes import mount_ui
from taw.web.skill_routes import mount_skills

TERMINAL = {"run.completed", "run.failed", "budget.exceeded"}
UUID = r"^[0-9a-f-]{36}$"
TASK_ID = PathParam(pattern=UUID)
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class TaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    objective: str = Field(min_length=1, max_length=20_000)
    workspace: str | None = None
    # A follow-up: that task's question and answer (and its own history) come along.
    previous_task_id: str | None = Field(default=None, pattern=UUID)
    # What the task may do to workspace files (agent.md 5.6); read-only unless asked.
    autonomy: Autonomy = "observe"
    # Recall approved notes and allow proposing new ones (agent.md 5.7); off unless asked.
    memory: bool = False
    # A registered model to use; omitted, the router chooses (agent.md 5.8).
    model: str | None = Field(default=None, max_length=200)
    # Start with the skills that fit, allow proposing new ones (agent.md 5.10); off unless asked.
    skills: bool = False
    mode: Mode = "general"
    # Exact conditions the answer must meet, and whether wrong citations are sent back (5.11).
    output_checks: OutputChecks | None = None
    check_citations: bool = False
    # Files uploaded with POST /attachments, by name and SHA-256 (agent.md 5.12).
    attachments: list[AttachmentRef] = Field(default=[], max_length=4)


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
        return cls(token=env("API_TOKEN") or None,
                   workspaces=tuple(Path(r).resolve(strict=True) for r in roots),
                   workers=int(env("API_WORKERS", "2")))  # fmt: skip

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
        self._pool.submit(self._guarded, task_id, work)

    def _guarded(self, task_id: str, work: Any) -> None:
        try:
            work()
        except Exception as error:  # recorded, so the status endpoint can report it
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
        events = self.runtime.deps.store.events(task_id)
        found = events[0].payload.get("contract") if events else None
        return TaskContract.model_validate(found).workspace_root if found else None

    def history_after(self, previous: str) -> tuple[Turn, ...]:
        """The conversation so far, ending with `previous`; it must have finished."""
        events = self.runtime.deps.store.events(previous)
        if not events or "contract" not in events[0].payload:
            raise HTTPException(404, "Unknown previous task")
        with self._lock:
            if previous in self._running:
                raise HTTPException(409, "Previous task is still running")
        contract = TaskContract.model_validate(events[0].payload["contract"])
        answer = self.runtime.deps.store.answer(previous) or ""
        return next_history(contract, answer)

    def view(self, task_id: str) -> TaskView | None:
        events = self.runtime.deps.store.events(task_id)
        with self._lock:
            running = task_id in self._running
        if not events and not running:
            return None
        last = next((e for e in reversed(events) if e.type in TERMINAL), None)
        if running or last is None:
            return TaskView(task_id=task_id, status="running" if running else _stopped(events))
        return TaskView(task_id=task_id, status=str(last.payload.get("status", "failed")),
                        answer=self.runtime.deps.store.answer(task_id),
                        error=str(last.payload.get("error", "")),
                        counters=dict(last.payload.get("counters", {})))  # fmt: skip

    def close(self) -> None:
        self._pool.shutdown(wait=True)


def _stopped(events: list[Any]) -> str:
    """Not running and not finished: waiting for an approval, or cut off mid-run."""
    waiting = bool(events) and events[-1].type == "approval.requested"
    return "awaiting_approval" if waiting else "interrupted"


def create_app(runtime: Runtime, settings: ApiSettings) -> FastAPI:
    runner = TaskRunner(runtime, settings.workers)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        runner.close()
        runtime.close()

    def auth(request: Request, authorization: str | None = Header(default=None)) -> None:
        given = (authorization or "").removeprefix("Bearer ")
        if runtime.enterprise is not None:  # each person's own token (agent.md 5.22.1)
            member = runtime.enterprise.identify(given) if given else None
            if member is None:
                raise HTTPException(401, "Missing or unknown member token")
            request.state.actor = MEMBER_PREFIX + member.id
            return
        if settings.token is not None and not hmac.compare_digest(
            given.encode(), settings.token.encode()
        ):
            raise HTTPException(401, "Missing or wrong bearer token")
        request.state.actor = API_ACTOR

    app = FastAPI(title="TAW", lifespan=lifespan)
    app.add_exception_handler(EnterpriseDenied, _denied)
    guarded = [Depends(auth)]
    _routes(app, runner, settings, guarded)
    mount_actions(app, runner, settings, guarded)
    mount_memory(app, runner, settings, guarded)
    mount_models(app, runner, guarded)
    mount_skills(app, runner, settings, guarded)
    mount_attachments(app, runner, guarded)
    mount_config(app, runner, settings, guarded)
    mount_browser(app, runner, guarded)
    mount_orchestration(app, runner, settings, guarded)
    mount_capsules(app, runner, settings, guarded)
    mount_ui(app, runner, settings, guarded)
    mount_enterprise(app, runner, guarded)
    return app


async def _denied(_request: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=403)


def _routes(app: FastAPI, runner: TaskRunner, settings: ApiSettings, guarded: list[Any]) -> None:
    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/tasks", status_code=202, dependencies=guarded)
    def create(request: TaskRequest, who: Actor) -> TaskView:
        root = settings.workspace(request.workspace) if request.workspace else None
        history = runner.history_after(request.previous_task_id) if request.previous_task_id else ()
        contract = make_contract(request.objective, workspace_root=root, history=history,
                                 autonomy=request.autonomy, memory=request.memory,
                                 skills=request.skills, mode=request.mode,
                                 output_checks=request.output_checks,
                                 check_citations=request.check_citations,
                                 attachments=resolve(runner.runtime.deps.attachments,
                                                     request.attachments),
                                 model=known_model(runner, request.model))  # fmt: skip
        task_id = runner.start(contract, who)
        return TaskView(task_id=task_id, status="running")

    @app.get("/tasks/{task_id}", dependencies=guarded)
    def read(task_id: str = TASK_ID) -> TaskView:
        view = runner.view(task_id)
        if view is None:
            raise HTTPException(404, "Unknown task")
        return view

    @app.get("/tasks/{task_id}/events", dependencies=guarded)
    def events(task_id: str = TASK_ID, after: int = Query(0, ge=0)) -> list[dict[str, Any]]:
        found = runner.runtime.deps.store.events(task_id, after)
        if not found and runner.view(task_id) is None:
            raise HTTPException(404, "Unknown task")
        return [e.model_dump() for e in found]

    resuming = [*guarded, requiring(runner, "task:create", "task:resume")]

    @app.post("/tasks/{task_id}/resume", status_code=202, dependencies=resuming)
    def resume(task_id: str = TASK_ID) -> TaskView:
        if runner.view(task_id) is None:
            raise HTTPException(404, "Unknown task")
        if root := runner.workspace_of(task_id):  # the allowed roots may have shrunk since
            settings.workspace(root)
        runner.resume(task_id)
        return TaskView(task_id=task_id, status="running")


def main() -> None:
    import uvicorn  # noqa: PLC0415  (api extra; imported only when serving)

    settings = ApiSettings.from_env()
    host = env("API_HOST", "127.0.0.1")
    runtime = open_runtime(stream=True)
    if host not in LOOPBACK and not (settings.token or runtime.enterprise):
        runtime.close()
        raise SystemExit("Refusing to listen beyond loopback without TAW_API_TOKEN")
    port = int(env("API_PORT", "8000"))
    uvicorn.run(create_app(runtime, settings), host=host, port=port)


if __name__ == "__main__":
    main()
