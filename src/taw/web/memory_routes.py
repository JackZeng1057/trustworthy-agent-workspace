"""Memory routes (design.md 5.7): what is remembered, what waits for review, and the decisions.

An approval must send back the proposal's hash, so only the text that was shown
can take effect. Notes are visible here only for the person's own scope and for
workspaces under the allowed roots.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi import Path as PathParam
from pydantic import BaseModel, ConfigDict, Field

from taw.domain.memory import (
    MAX_CONTENT_CHARS,
    USER_SCOPE,
    Memory,
    MemoryDraft,
    MemoryKind,
    MemoryProposal,
    MemoryRefused,
    is_personal,
    is_team,
    workspace_scope,
)
from taw.i18n import t
from taw.web.identity import Actor

if TYPE_CHECKING:
    from taw.web.runner import ApiSettings, TaskRunner

UUID = r"^[0-9a-f-]{36}$"
# One object per parameter name: FastAPI binds a Path object to the first name it sees.
PROPOSAL = PathParam(pattern=UUID)
MEMORY = PathParam(pattern=UUID)
PREFIX = "workspace:"
_STATUS = {"invalid": 400, "approval": 403, "transition": 409, "not_found": 404}


class RememberRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: MemoryKind = "procedural"
    content: str = Field(min_length=1, max_length=MAX_CONTENT_CHARS)
    # Omitted: the note applies everywhere. Given: only in that workspace.
    workspace: str | None = None
    expires_days: int | None = Field(default=None, ge=1, le=3_650)
    # Share with this team instead (enterprise only, design.md 5.22.3); it needs a class.
    team: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:@-]{0,127}$")
    classification: Literal["public", "internal", "confidential"] = "internal"


class ApproveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class _Gate:
    runner: TaskRunner
    settings: ApiSettings

    def visible(self, scope: str, who: str) -> bool:
        """Own notes, notes of workspaces under the allowed roots, and the caller's teams'."""
        if is_team(scope) or is_personal(scope):  # members only; one's own notes (5.22.3)
            return self.runner.runtime.memory.visible(who, scope)
        try:
            self.settings.workspace(scope.removeprefix(PREFIX))
        except HTTPException:
            return False
        return scope.startswith(PREFIX)

    def proposal(self, proposal_id: str, who: str) -> MemoryProposal:
        found = self.runner.runtime.memory.get_proposal(proposal_id)
        if found is None:
            raise HTTPException(404, t("Unknown memory proposal", "找不到这条记忆提议"))
        if not self.visible(found.draft.scope, who):
            raise HTTPException(
                403, t("This note is outside what you may see", "这条笔记不在你能查看的范围内")
            )
        return found

    def run(self, work: Callable[[], Any]) -> Any:
        try:
            return work()
        except MemoryRefused as error:
            raise HTTPException(_STATUS.get(error.code, 500), str(error)) from error

    def shared(self, request: RememberRequest, expires: float | None, who: str) -> dict[str, Any]:
        """A team note: in effect at once, or waiting for review (design.md 5.22.3)."""
        enterprise = self.runner.runtime.enterprise
        if enterprise is None or request.team is None:
            raise HTTPException(
                400,
                t(
                    "Team notes need enterprise features (enterprise.json)",
                    "团队笔记需要企业功能（enterprise.json）",
                ),
            )
        draft = MemoryDraft(
            kind=request.kind,
            scope=enterprise.config.team_scope(request.team),
            content=request.content,
            source="user said",
            expires_at=expires,
            classification=request.classification,
        )
        saved = self.run(lambda: self.runner.runtime.memory.share(draft, who))
        return self.memory_view(saved) if isinstance(saved, Memory) else proposal_view(saved)

    def memory_view(self, memory: Memory) -> dict[str, Any]:
        uses = self.runner.runtime.memory.uses(memory.id)
        return {**memory.model_dump(exclude={"content_hash"}), "uses": uses}


def proposal_view(proposal: MemoryProposal) -> dict[str, Any]:
    keys = {"id", "proposal_hash", "status", "proposed_by", "decided_by", "created", "memory_id"}
    return {**proposal.model_dump(include=keys), **proposal.draft.model_dump()}


def mount_memory(
    app: FastAPI, runner: TaskRunner, settings: ApiSettings, guarded: list[Any]
) -> None:
    gate = _Gate(runner, settings)
    _mount_reading(app, gate, guarded)
    _mount_deciding(app, gate, guarded)


def _mount_reading(app: FastAPI, gate: _Gate, guarded: list[Any]) -> None:
    memory = gate.runner.runtime.memory

    @app.get("/memory", dependencies=guarded)
    def listing(who: Actor) -> list[dict[str, Any]]:
        return [gate.memory_view(m) for m in memory.memories() if gate.visible(m.scope, who)]

    @app.get("/memory/proposals", dependencies=guarded)
    def proposals(
        who: Actor,
        task_id: str | None = Query(default=None, pattern=UUID),
        status: str | None = Query(default=None, pattern="^(proposed|published|rejected)$"),
    ) -> list[dict[str, Any]]:
        found = memory.proposals(task_id=task_id, status=status)
        return [proposal_view(p) for p in found if gate.visible(p.draft.scope, who)]


def _mount_deciding(app: FastAPI, gate: _Gate, guarded: list[Any]) -> None:
    memory = gate.runner.runtime.memory

    @app.post("/memory", status_code=201, dependencies=guarded)
    def remember(request: RememberRequest, who: Actor) -> dict[str, Any]:
        root = gate.settings.workspace(request.workspace) if request.workspace else None
        expires = memory.now() + request.expires_days * 86_400 if request.expires_days else None
        if request.team:
            return gate.shared(request, expires, who)
        scope = workspace_scope(root) if root else USER_SCOPE
        draft = MemoryDraft(
            kind=request.kind,
            scope=scope,
            content=request.content,
            source="user said",
            expires_at=expires,
        )
        return gate.memory_view(gate.run(lambda: memory.remember(draft, who)))

    @app.post("/memory/proposals/{proposal_id}/approve", dependencies=guarded)
    def approve(request: ApproveRequest, who: Actor, proposal_id: str = PROPOSAL) -> dict[str, Any]:
        gate.proposal(proposal_id, who)
        saved = gate.run(lambda: memory.approve(proposal_id, request.proposal_hash, who))
        return gate.memory_view(saved)

    @app.post("/memory/proposals/{proposal_id}/reject", dependencies=guarded)
    def reject(who: Actor, proposal_id: str = PROPOSAL) -> dict[str, Any]:
        gate.proposal(proposal_id, who)
        return proposal_view(gate.run(lambda: memory.reject(proposal_id, who)))

    @app.post("/memory/{memory_id}/revoke", dependencies=guarded)
    def revoke(who: Actor, memory_id: str = MEMORY) -> dict[str, Any]:
        found = memory.get_memory(memory_id)
        if found is None:
            raise HTTPException(404, t("Unknown memory", "找不到这条记忆"))
        if not gate.visible(found.scope, who):
            raise HTTPException(
                403, t("This note is outside what you may see", "这条笔记不在你能查看的范围内")
            )
        return gate.memory_view(memory.revoke(memory_id, who))
