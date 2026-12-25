"""Multi-agent routes (design.md 5.17): check a plan, run it in the background, look, cancel.

As in TAW, starting a run answers at once with its id; the merged result is
read from `/orchestration/executions/{id}`. Workspaces follow the same
allowlist as tasks.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException, Query
from fastapi import Path as PathParam

from taw.domain.orchestration import OrchestrationRefused, PlanInput
from taw.i18n import t
from taw.orchestration.service import OrchestrationService
from taw.web.identity import Actor, requiring

if TYPE_CHECKING:
    from taw.web.runner import ApiSettings, TaskRunner

UUID = r"^[0-9a-f-]{36}$"


def _allowed(given: PlanInput, settings: ApiSettings) -> PlanInput:
    """The plan with its workspace checked against the allowlist (workers must lie inside it)."""
    root = settings.workspace(given.workspace) if given.workspace else None
    return given.model_copy(update={"workspace": root})


def mount_orchestration(
    app: FastAPI, runner: TaskRunner, settings: ApiSettings, guarded: list[Any]
) -> None:
    def service() -> OrchestrationService:
        if runner.runtime.orchestration is None:
            raise HTTPException(409, t("Multi-agent runs are not set up", "没有设置多智能体运行"))
        return runner.runtime.orchestration

    @app.get("/orchestration/status", dependencies=guarded)
    def status() -> dict[str, object]:
        return service().coordinator.status()

    @app.post("/orchestration/plans", dependencies=guarded)
    def plan(given: PlanInput) -> dict[str, Any]:
        try:
            return service().coordinator.plan(_allowed(given, settings)).model_dump()
        except OrchestrationRefused as error:
            raise HTTPException(400, str(error)) from error

    @app.post("/orchestration/executions", status_code=202, dependencies=guarded)
    def start(given: PlanInput, who: Actor) -> dict[str, str]:
        enterprise = runner.runtime.enterprise
        if enterprise is not None:  # each worker is then checked as a task of `who` (5.22.1)
            enterprise.require(who, "task:create", "orchestration:new")
        try:
            principal = who if enterprise is not None else None
            return {"execution_id": service().start(_allowed(given, settings), principal)}
        except OrchestrationRefused as error:
            raise HTTPException(400, str(error)) from error

    _mount_reading(app, service, guarded, runner)


def _mount_reading(
    app: FastAPI,
    service: Callable[[], OrchestrationService],
    guarded: list[Any],
    runner: TaskRunner,
) -> None:
    @app.get("/orchestration/executions", dependencies=guarded)
    def listing(limit: int = Query(50, ge=1, le=500)) -> list[dict[str, Any]]:
        return service().ledger.listing(limit)

    @app.get("/orchestration/executions/{execution_id}", dependencies=guarded)
    def read(execution_id: str = PathParam(pattern=UUID)) -> dict[str, Any]:
        found = service().ledger.get(execution_id)
        if found is None:
            raise HTTPException(404, t("Unknown orchestration execution", "找不到这次多智能体运行"))
        return found

    @app.post(
        "/orchestration/executions/{execution_id}/cancel",
        status_code=202,
        dependencies=[*guarded, requiring(runner, "task:create", "orchestration:cancel")],
    )
    def cancel(execution_id: str = PathParam(pattern=UUID)) -> dict[str, str]:
        if not service().cancel(execution_id):
            raise HTTPException(
                409, t("Orchestration execution is not running", "这次多智能体运行没有在进行")
            )
        return {"execution_id": execution_id, "status": "cancelling"}
