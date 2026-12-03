"""Skill routes (design.md 5.10): packs, approved skills, workspace skills, and the review.

An approval must send back the proposal's hash, so only the text that was shown
can take effect. Workspace skills are listed only for workspaces under the
allowed roots.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException, Query
from fastapi import Path as PathParam
from pydantic import BaseModel, ConfigDict, Field

from taw.domain.skills import (
    MAX_INSTRUCTIONS_CHARS,
    NAME,
    PublishedSkill,
    SkillDraft,
    SkillProposal,
    SkillRefused,
)
from taw.skills.project import project_rules, project_skills
from taw.web.identity import Actor

if TYPE_CHECKING:
    from taw.web.runner import ApiSettings, TaskRunner

UUID = r"^[0-9a-f-]{36}$"
# One object per parameter name: FastAPI binds a Path object to the first name it sees.
PROPOSAL = PathParam(pattern=UUID)
SKILL_NAME = PathParam(pattern=NAME)
PACK = PathParam(pattern=r"^[a-z]{2,20}$")
_STATUS = {"invalid": 400, "approval": 403, "transition": 409, "not_found": 404}


class WriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=NAME)
    title: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=300)
    instructions: str = Field(min_length=1, max_length=MAX_INSTRUCTIONS_CHARS)
    keywords: list[str] = Field(default=[], max_length=12)


class ApproveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class PackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


def _run(work: Callable[[], Any]) -> Any:
    try:
        return work()
    except SkillRefused as error:
        raise HTTPException(_STATUS.get(error.code, 500), str(error)) from error


def proposal_view(proposal: SkillProposal) -> dict[str, Any]:
    keys = {
        "id",
        "proposal_hash",
        "status",
        "proposed_by",
        "decided_by",
        "created",
        "replaces",
        "version",
    }
    return {**proposal.model_dump(include=keys), **proposal.draft.model_dump()}


def _version_view(skill: PublishedSkill) -> dict[str, Any]:
    return skill.model_dump(exclude={"content_hash"})


def mount_skills(
    app: FastAPI, runner: TaskRunner, settings: ApiSettings, guarded: list[Any]
) -> None:
    _mount_reading(app, runner, settings, guarded)
    _mount_deciding(app, runner, guarded)


def _mount_reading(
    app: FastAPI, runner: TaskRunner, settings: ApiSettings, guarded: list[Any]
) -> None:
    skills = runner.runtime.skills

    @app.get("/skills", dependencies=guarded)
    def listing(workspace: str | None = Query(default=None, max_length=4_096)) -> dict[str, Any]:
        root = settings.workspace(workspace) if workspace else None
        rules = project_rules(root)
        return {
            "packs": [
                {
                    **pack.model_dump(
                        include={"id", "title", "description", "industry", "version"}
                    ),
                    "enabled": on,
                    "skills": [
                        s.model_dump(include={"name", "title", "description"}) for s in pack.skills
                    ],
                }
                for pack, on in skills.packs()
            ],
            "versions": [_version_view(s) for s in skills.versions()],
            "project": [
                s.model_dump(include={"name", "description", "origin"})
                for s in project_skills(root)
            ],
            "rules": {"sources": list(rules.sources), "chars": len(rules.text)},
        }

    @app.get("/skills/proposals", dependencies=guarded)
    def proposals(
        task_id: str | None = Query(default=None, pattern=UUID),
        status: str | None = Query(default=None, pattern="^(proposed|published|rejected)$"),
    ) -> list[dict[str, Any]]:
        return [proposal_view(p) for p in skills.proposals(task_id=task_id, status=status)]


def _mount_deciding(app: FastAPI, runner: TaskRunner, guarded: list[Any]) -> None:
    skills = runner.runtime.skills

    @app.post("/skills", status_code=201, dependencies=guarded)
    def write(request: WriteRequest, who: Actor) -> dict[str, Any]:
        words = tuple(word.strip()[:40] for word in request.keywords if word.strip())
        draft = SkillDraft(
            name=request.name,
            title=request.title,
            description=request.description,
            instructions=request.instructions,
            keywords=words,
            reason="written by the user",
        )
        return _version_view(_run(lambda: skills.write(draft, who)))

    @app.post("/skills/proposals/{proposal_id}/approve", dependencies=guarded)
    def approve(request: ApproveRequest, who: Actor, proposal_id: str = PROPOSAL) -> dict[str, Any]:
        saved = _run(lambda: skills.approve(proposal_id, request.proposal_hash, who))
        return _version_view(saved)

    @app.post("/skills/proposals/{proposal_id}/reject", dependencies=guarded)
    def reject(who: Actor, proposal_id: str = PROPOSAL) -> dict[str, Any]:
        return proposal_view(_run(lambda: skills.reject(proposal_id, who)))

    @app.post("/skills/{name}/revoke", dependencies=guarded)
    def revoke(who: Actor, name: str = SKILL_NAME) -> dict[str, Any]:
        restored = _run(lambda: skills.revoke(name, who))
        return {"name": name, "restored_version": restored.version if restored else None}

    @app.post("/skills/packs/{pack_id}", dependencies=guarded)
    def switch(request: PackRequest, who: Actor, pack_id: str = PACK) -> dict[str, Any]:
        _run(lambda: skills.set_pack(pack_id, request.enabled, who))
        return {"id": pack_id, "enabled": request.enabled}
