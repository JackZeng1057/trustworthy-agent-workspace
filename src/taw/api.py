"""Task API (design.md 5.4): FastAPI over the same runtime as the CLI; installed by default.

Safe by default: binds to loopback; any other address needs `TAW_API_TOKEN`.
Workspaces must sit under a root listed in `TAW_WORKSPACES` (os.pathsep
separated); with none listed, tasks run without a workspace. Runs execute in a
small thread pool; status and answers are read back from the event store, so
they survive an API restart.
"""

from __future__ import annotations

import hmac
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from taw.domain.actions import Autonomy
from taw.domain.checks import OutputChecks
from taw.domain.contract import HelpersMode, make_contract
from taw.domain.enterprise import MEMBER_PREFIX
from taw.domain.skills import Mode
from taw.enterprise.service import EnterpriseDenied
from taw.i18n import t
from taw.runtime import Runtime
from taw.web.action_routes import mount_actions
from taw.web.attachment_routes import AttachmentRef, mount_attachments, resolve
from taw.web.browser_routes import mount_browser
from taw.web.capsule_routes import mount_capsules
from taw.web.config_routes import mount_config
from taw.web.enterprise_routes import mount_enterprise
from taw.web.identity import API_ACTOR, Actor, requiring
from taw.web.lang import RequestLanguage
from taw.web.memory_routes import mount_memory
from taw.web.model_routes import known_model, mount_models
from taw.web.orchestration_routes import mount_orchestration
from taw.web.routes import mount_ui
from taw.web.runner import (
    LOOPBACK,
    OVER,
    TASK_ID,
    TERMINAL,
    UUID,
    ApiSettings,
    TaskRunner,
    TaskView,
)
from taw.web.skill_routes import mount_skills

__all__ = [
    "LOOPBACK",
    "TASK_ID",
    "TERMINAL",
    "UUID",
    "ApiSettings",
    "TaskRequest",
    "TaskRunner",
    "TaskView",
    "create_app",
    "main",
]


class TaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    objective: str = Field(min_length=1, max_length=20_000)
    workspace: str | None = None
    # A follow-up: that task's question and answer (and its own history) come along.
    previous_task_id: str | None = Field(default=None, pattern=UUID)
    # What the task may do to workspace files (design.md 5.6); read-only unless asked.
    autonomy: Autonomy = "observe"
    # Recall approved notes and allow proposing new ones (design.md 5.7); off unless asked.
    memory: bool = False
    # A registered model to use; omitted, the router chooses (design.md 5.8).
    model: str | None = Field(default=None, max_length=200)
    # Start with the skills that fit, allow proposing new ones (design.md 5.10); off unless asked.
    skills: bool = False
    mode: Mode = "general"
    # Read-only helpers for parts of the task (design.md 5.27); off unless asked.
    helpers: HelpersMode = "off"
    # Exact conditions the answer must meet, and whether wrong citations are sent back (5.11).
    output_checks: OutputChecks | None = None
    check_citations: bool = False
    # Files uploaded with POST /attachments, by name and SHA-256 (design.md 5.12).
    attachments: list[AttachmentRef] = Field(default=[], max_length=4)


def create_app(runtime: Runtime, settings: ApiSettings) -> FastAPI:
    runner = TaskRunner(runtime, settings.workers)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        runner.close()
        runtime.close()

    def auth(request: Request, authorization: str | None = Header(default=None)) -> None:
        given = (authorization or "").removeprefix("Bearer ")
        if runtime.enterprise is not None:  # each person's own token (design.md 5.22.1)
            member = runtime.enterprise.identify(given) if given else None
            if member is None:
                raise HTTPException(
                    401, t("Missing or unknown member token", "缺少成员令牌，或令牌无效")
                )
            request.state.actor = MEMBER_PREFIX + member.id
            return
        if settings.token is not None and not hmac.compare_digest(
            given.encode(), settings.token.encode()
        ):
            raise HTTPException(401, t("Missing or wrong bearer token", "缺少访问令牌，或令牌不对"))
        request.state.actor = API_ACTOR

    app = FastAPI(title="TAW", lifespan=lifespan)
    app.add_exception_handler(EnterpriseDenied, _denied)
    app.add_middleware(RequestLanguage)  # the page's language (design.md 9.74)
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
        contract = make_contract(
            request.objective,
            workspace_root=root,
            history=history,
            autonomy=request.autonomy,
            memory=request.memory,
            skills=request.skills,
            mode=request.mode,
            output_checks=request.output_checks,
            check_citations=request.check_citations,
            attachments=resolve(runner.runtime.deps.attachments, request.attachments),
            model=known_model(runner, request.model),
            helpers=request.helpers,
        )
        task_id = runner.start(contract, who)
        return TaskView(task_id=task_id, status="running")

    @app.get("/tasks/{task_id}", dependencies=guarded)
    def read(task_id: str = TASK_ID) -> TaskView:
        view = runner.view(task_id)
        if view is None:
            raise HTTPException(404, t("Unknown task", "找不到这个任务"))
        return view

    @app.get("/tasks/{task_id}/events", dependencies=guarded)
    def events(
        task_id: str = TASK_ID, after: int = Query(0, ge=0), limit: int = Query(500, ge=1, le=1000)
    ) -> list[dict[str, Any]]:
        """Pass the last sequence as after to read the next page."""
        found = runner.runtime.deps.store.events(task_id, after, limit=limit)
        if not found and runner.view(task_id) is None:
            raise HTTPException(404, t("Unknown task", "找不到这个任务"))
        return [e.model_dump() for e in found]

    _mount_control(app, runner, settings, guarded)


def _mount_control(
    app: FastAPI, runner: TaskRunner, settings: ApiSettings, guarded: list[Any]
) -> None:
    """Stopping a running task and carrying on with one that was cut off."""
    stopping = [*guarded, requiring(runner, "task:create", "task:cancel")]

    @app.post("/tasks/{task_id}/cancel", status_code=202, dependencies=stopping)
    def cancel(task_id: str = TASK_ID) -> TaskView:
        if not runner.cancel(task_id, t("Stopped by you.", "已按你的要求停止。")):
            raise HTTPException(409, t("Task is not running here", "这个任务没有在这里运行"))
        return TaskView(task_id=task_id, status="running")

    resuming = [*guarded, requiring(runner, "task:create", "task:resume")]

    @app.post("/tasks/{task_id}/resume", status_code=202, dependencies=resuming)
    def resume(task_id: str = TASK_ID) -> TaskView:
        view = runner.view(task_id)
        if view is None:
            raise HTTPException(404, t("Unknown task", "找不到这个任务"))
        if view.status in OVER and not view.resumable:
            raise HTTPException(
                409,
                t("Task is over; nothing is left to continue", "任务已经结束，没有可以继续的部分"),
            )
        if root := runner.workspace_of(task_id):  # the allowed roots may have shrunk since
            settings.workspace(root)
        runner.resume(task_id)
        return TaskView(task_id=task_id, status="running")


def main() -> None:
    """The `taw-api` entry point; the serving itself lives in `taw.serve`."""
    from taw.serve import main as serve  # noqa: PLC0415  (serve imports this module)

    serve()


if __name__ == "__main__":
    main()
