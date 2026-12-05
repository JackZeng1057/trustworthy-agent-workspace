"""Controlled browser routes (design.md 5.16): check a plan, approve it, run it, look back.

As with file actions, approving takes two requests: `challenge` hands out the
plan's hash and a one-time nonce, `execute` must send both back with the same
plan. A plan that only looks at a page needs neither. Every run is written to
the ledger before the driver is called, so a crash still leaves a trace.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException, Query
from fastapi import Path as PathParam
from pydantic import BaseModel, ConfigDict, Field

from taw.domain.browser import BrowserPlan, BrowserPolicy, BrowserRefused
from taw.i18n import t
from taw.web.identity import Actor

if TYPE_CHECKING:
    from taw.runtime import Runtime
    from taw.web.runner import TaskRunner

PAGE_CHARS = 12_000
_STATUS = {"invalid": 400, "approval": 403, "driver": 502}


class ExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan: BrowserPlan
    plan_hash: str = Field(default="", pattern=r"^([0-9a-f]{64})?$")
    nonce: str = Field(default="", max_length=128)


def _refused(error: BrowserRefused) -> HTTPException:
    return HTTPException(_STATUS[error.code], str(error))


def _policy(runtime: Runtime) -> BrowserPolicy:
    if runtime.browser.policy is None:
        raise HTTPException(
            409,
            t(
                f"Browser is not set up: {runtime.browser.reason}",
                f"浏览器没有设置好：{runtime.browser.reason}",
            ),
        )
    return runtime.browser.policy


def _execute(runtime: Runtime, request: ExecuteRequest, who: str) -> dict[str, Any]:
    """Authorize, write the run to the ledger, run it, and record how it ended."""
    if runtime.enterprise is not None:  # a person's plan may click and type (5.22.1)
        runtime.enterprise.require(
            who, "executor:execute", "browser:plan", runtime.enterprise.network()
        )
    ledger = runtime.browser_ledger
    if not runtime.browser.ready or ledger is None:
        raise HTTPException(
            409,
            t(
                f"Browser is not set up: {runtime.browser.reason}",
                f"浏览器没有设置好：{runtime.browser.reason}",
            ),
        )
    try:
        evaluated = _policy(runtime).authorize(request.plan, request.plan_hash, request.nonce)
    except BrowserRefused as error:
        raise _refused(error) from error
    execution_id = ledger.started(evaluated, who)
    try:
        view = runtime.browser.run(request.plan)
    except BrowserRefused as error:
        ledger.finished(execution_id, error=str(error))
        raise _refused(error) from error
    ledger.finished(execution_id, final_url=view.final_url)
    return {
        "execution_id": execution_id,
        "status": "succeeded",
        "final_url": view.final_url,
        "title": view.title,
        "text": view.text[:PAGE_CHARS],
    }


def mount_browser(app: FastAPI, runner: TaskRunner, guarded: list[Any]) -> None:
    runtime = runner.runtime

    @app.post("/browser/plans/evaluate", dependencies=guarded)
    def evaluate(plan: BrowserPlan) -> dict[str, Any]:
        try:
            return _policy(runtime).evaluate(plan).model_dump()
        except BrowserRefused as error:
            raise _refused(error) from error

    @app.post("/browser/plans/challenge", dependencies=guarded)
    def challenge(plan: BrowserPlan) -> dict[str, str]:
        try:
            plan_hash, nonce = _policy(runtime).challenge(plan)
        except BrowserRefused as error:
            raise _refused(error) from error
        return {"plan_hash": plan_hash, "nonce": nonce}

    @app.post("/browser/plans/execute", dependencies=guarded)
    def execute(request: ExecuteRequest, who: Actor) -> dict[str, Any]:
        return _execute(runtime, request, who)

    _mount_reading(app, runner, guarded)


def _mount_reading(app: FastAPI, runner: TaskRunner, guarded: list[Any]) -> None:
    runtime = runner.runtime

    @app.get("/browser/status", dependencies=guarded)
    def status() -> dict[str, Any]:
        found = runtime.browser
        return {
            "ready": found.ready,
            "reason": found.reason,
            "allowed_origins": sorted(found.policy.allowed) if found.policy else [],
            "driver_configured": found.driver is not None,
            "mutation_approval_required": True,
        }

    ledger = runtime.browser_ledger
    if ledger is None:
        return

    @app.get("/browser/executions", dependencies=guarded)
    def listing(limit: int = Query(100, ge=1, le=500)) -> list[dict[str, Any]]:
        return ledger.listing(limit)

    @app.get("/browser/executions/{execution_id}", dependencies=guarded)
    def read(execution_id: str = PathParam(pattern=r"^[0-9a-f-]{36}$")) -> dict[str, Any]:
        found = ledger.get(execution_id)
        if found is None:
            raise HTTPException(404, t("Unknown browser execution", "找不到这次浏览器运行"))
        return found
