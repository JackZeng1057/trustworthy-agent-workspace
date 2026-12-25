"""Model routes (design.md 5.8): the registered models, their measured results, a verdict."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException
from fastapi import Path as PathParam
from pydantic import BaseModel, ConfigDict

from taw.i18n import t

if TYPE_CHECKING:
    from taw.web.runner import TaskRunner

FEEDBACK_TASK = PathParam(pattern=r"^[0-9a-f-]{36}$")


class Feedback(BaseModel):
    model_config = ConfigDict(extra="forbid")

    good: bool


def known_model(runner: TaskRunner, model: str | None) -> str | None:
    """A model named in a request must be registered; None leaves the choice to the router."""
    if model is not None and model not in runner.runtime.fabric.model_ids():
        raise HTTPException(400, t(f"Model is not registered: {model}", f"模型没有登记：{model}"))
    return model


def mount_models(app: FastAPI, runner: TaskRunner, guarded: list[Any]) -> None:
    fabric = runner.runtime.fabric

    @app.get("/models", dependencies=guarded)
    def models() -> dict[str, Any]:
        evals = fabric.eval_profiles()
        listed = [
            {
                **profile.model_dump(),
                "evals": [e.model_dump() for e in evals if e.model_id == profile.id],
                "regret": fabric.regrets(profile.id, evals),
            }
            for profile in fabric.profiles()
        ]
        return {
            "default": fabric.default_model,
            "models": listed,
            "route_location": runner.runtime.deps.route_location,
        }

    @app.post("/tasks/{task_id}/feedback", dependencies=guarded)
    def feedback(request: Feedback, task_id: str = FEEDBACK_TASK) -> dict[str, str]:
        """The person's verdict on an answer: evidence for routing later tasks."""
        if not fabric.judge(task_id, request.good):
            raise HTTPException(
                404,
                t("This task left no run record to judge", "这个任务没有留下运行记录，无法评价"),
            )
        return {"status": "recorded"}
