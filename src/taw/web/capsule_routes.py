"""Work capsule routes (design.md 5.18): pack a task, check a capsule, rerun it, compare.

A capsule sent in from elsewhere is verified before anything else, and its
workspace must lie under the allowed roots like any task's. A rerun starts as
an ordinary task; `compare` lines up any two finished tasks.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException
from fastapi import Path as PathParam
from pydantic import BaseModel, ConfigDict, Field

from taw.capsules.service import file_hasher, pack, prepare_rerun
from taw.domain.capsule import CapsuleRefused, changed_files, compared, verified
from taw.web.identity import Actor

if TYPE_CHECKING:
    from taw.web.runner import ApiSettings, TaskRunner

UUID = r"^[0-9a-f-]{36}$"
# One Path object per parameter: FastAPI cannot share one between two path names.
TASK_ID, ORIGINAL, RERUN = (PathParam(pattern=UUID) for _ in range(3))


class RerunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capsule: dict[str, Any]
    model: str = Field(min_length=1, max_length=200)


def mount_capsules(
    app: FastAPI, runner: TaskRunner, settings: ApiSettings, guarded: list[Any]
) -> None:
    store = runner.runtime.deps.store

    def packed(task_id: str) -> Any:
        try:
            return pack(store, task_id)
        except CapsuleRefused as error:
            raise HTTPException(404, str(error)) from error

    @app.get("/tasks/{task_id}/capsule", dependencies=guarded)
    def capsule(task_id: str = TASK_ID) -> dict[str, Any]:
        return packed(task_id).model_dump(mode="json")  # type: ignore[no-any-return]

    @app.post("/capsules/verify", dependencies=guarded)
    def verify(body: dict[str, Any]) -> dict[str, Any]:
        try:
            found = verified(body)
        except CapsuleRefused as error:
            return {"valid": False, "error": str(error)}
        return {"valid": True, "task_id": found.task_id, "changed_files": _changed(found, settings)}

    @app.post("/capsules/rerun", status_code=202, dependencies=guarded)
    def rerun(request: RerunRequest, who: Actor) -> dict[str, Any]:
        try:
            found = verified(request.capsule)
            if found.contract.workspace_root:
                settings.workspace(found.contract.workspace_root)
            models = runner.runtime.fabric.model_ids()
            contract, changed = prepare_rerun(found, request.model, models)
        except CapsuleRefused as error:
            raise HTTPException(400, str(error)) from error
        return {
            "task_id": runner.start(contract, who),
            "status": "running",
            "changed_files": changed,
        }

    @app.get("/capsules/compare/{original}/{rerun_id}", dependencies=guarded)
    def compare(original: str = ORIGINAL, rerun_id: str = RERUN) -> dict[str, Any]:
        before, after = packed(original), packed(rerun_id)
        rows = compared(before.outcome, after.outcome)
        answers = {"original": before.outcome.answer, "rerun": after.outcome.answer}
        return {
            "rows": [{"what": w, "original": a, "rerun": b} for w, a, b in rows],
            "answers": answers,
        }


def _changed(found: Any, settings: ApiSettings) -> list[str]:
    """Files changed since the capsule; hashing reads local files, so only under the allowed
    roots (a capsule names any path it likes)."""
    root = found.contract.workspace_root
    if not root:
        return []
    settings.workspace(root)
    return changed_files(found, file_hasher(root))
