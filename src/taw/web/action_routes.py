"""File action routes (agent.md 5.6): review a proposal, decide, undo.

Approving takes two requests on purpose: `challenge` hands out the proposal's
hash and a one-time nonce, `approve` must send both back. A client that never
fetched the proposal cannot approve it, and an approval cannot be replayed.
Once a task has no proposal left undecided it is resumed here.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException, Query
from fastapi import Path as PathParam
from pydantic import BaseModel, ConfigDict, Field

from taw.actions.service import Challenge
from taw.domain.actions import UNDECIDED, ActionError, ActionRecord
from taw.web.identity import Actor

if TYPE_CHECKING:
    from taw.web.runner import ApiSettings, TaskRunner

UUID = r"^[0-9a-f-]{36}$"
ID = PathParam(pattern=UUID)
DIFF_CHARS = 200_000
_STATUS = {"invalid": 400, "denied": 403, "approval": 403, "transition": 409, "stale": 409}


class ApproveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    nonce: str = Field(min_length=16, max_length=128)


def public(record: ActionRecord) -> dict[str, Any]:
    """An action without its contents: enough for a list row."""
    keys = {"id", "task_id", "workspace_root", "path", "operation", "status", "risk",
            "requires_approval", "added_lines", "removed_lines", "created", "updated"}  # fmt: skip
    return {**record.action.model_dump(include=keys), "decided_by": record.decided_by}


@dataclass(frozen=True)
class _Gate:
    """Checks shared by every route: the action exists and lies under an allowed root."""

    runner: TaskRunner
    settings: ApiSettings

    def found(self, action_id: str) -> ActionRecord:
        record = self.runner.runtime.actions.get(action_id)
        if record is None:
            raise HTTPException(404, "Unknown action")
        if record.action.workspace_root:  # an external call may belong to no workspace (5.3)
            self.settings.workspace(record.action.workspace_root)
        return record

    def allowed(self, record: ActionRecord) -> bool:
        try:
            if record.action.workspace_root:
                self.settings.workspace(record.action.workspace_root)
        except HTTPException:
            return False
        return True

    def run(self, action_id: str, work: Callable[[], Any]) -> Any:
        """Do `work` on a known action; a refused step becomes its HTTP status."""
        self.found(action_id)
        try:
            return work()
        except ActionError as error:
            raise HTTPException(_STATUS.get(error.code, 500), str(error)) from error

    def decided(self, record: ActionRecord) -> dict[str, Any]:
        """After a decision: resume the task once nothing of it is left undecided."""
        actions, task_id, resumed = self.runner.runtime.actions, record.action.task_id, False
        view = self.runner.view(task_id) if task_id else None
        open_ = [r for r in actions.listing(task_id=task_id) if r.action.status in UNDECIDED]
        if task_id and view and view.status == "awaiting_approval" and not open_:
            self.runner.resume(task_id)
            resumed = True
        return {**public(record), "task_resumed": resumed}


def mount_actions(
    app: FastAPI, runner: TaskRunner, settings: ApiSettings, guarded: list[Any]
) -> None:
    gate = _Gate(runner, settings)
    _mount_reading(app, gate, guarded)
    _mount_deciding(app, gate, guarded)


def _mount_reading(app: FastAPI, gate: _Gate, guarded: list[Any]) -> None:
    actions = gate.runner.runtime.actions

    @app.get("/actions", dependencies=guarded)
    def listing(
        task_id: str | None = Query(default=None, pattern=UUID),
        workspace: str | None = None,
        limit: int = Query(100, ge=1, le=500),
    ) -> list[dict[str, Any]]:
        root = gate.settings.workspace(workspace) if workspace else None
        records = actions.listing(task_id=task_id, workspace_root=root, limit=limit)
        return [public(r) for r in records if gate.allowed(r)]

    @app.get("/actions/{action_id}", dependencies=guarded)
    def read(action_id: str = ID) -> dict[str, Any]:
        record = gate.found(action_id)
        trail = actions.audit_trail(action_id)
        return {**public(record), "proposal_hash": record.action.proposal_hash,
                "diff": record.diff[:DIFF_CHARS], "diff_truncated": len(record.diff) > DIFF_CHARS,
                "audit": [entry.model_dump(exclude={"action_id"}) for entry in trail]}  # fmt: skip


def _mount_deciding(app: FastAPI, gate: _Gate, guarded: list[Any]) -> None:
    actions = gate.runner.runtime.actions

    @app.post("/actions/{action_id}/challenge", dependencies=guarded)
    def challenge(action_id: str = ID) -> dict[str, str]:
        issued: Challenge = gate.run(action_id, lambda: actions.challenge(action_id))
        return {"action_id": action_id, "proposal_hash": issued.proposal_hash,
                "nonce": issued.nonce}  # fmt: skip

    @app.post("/actions/{action_id}/approve", dependencies=guarded)
    def approve(request: ApproveRequest, who: Actor, action_id: str = ID) -> dict[str, Any]:
        sent = Challenge(action_id, request.proposal_hash, request.nonce)
        return gate.decided(gate.run(action_id, lambda: actions.approve(sent, who)))

    @app.post("/actions/{action_id}/reject", dependencies=guarded)
    def reject(who: Actor, action_id: str = ID) -> dict[str, Any]:
        return gate.decided(gate.run(action_id, lambda: actions.reject(action_id, who)))

    @app.post("/actions/{action_id}/rollback", dependencies=guarded)
    def rollback(who: Actor, action_id: str = ID) -> dict[str, Any]:
        return public(gate.run(action_id, lambda: actions.rollback(action_id, who)))
