"""Enterprise status and dry-run decisions for the caller (agent.md 5.22.1, TAW `/api/enterprise`).

The status shows the caller's own identity, roles and permissions, the policy,
and recent recorded decisions: their own, or everyone's for those with
`audit:read`. Tokens and their hashes never leave the server. A dry run is not
recorded. With enterprise features off both routes say so.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from taw_py.domain.enterprise import Permission
from taw_py.web.identity import Actor

if TYPE_CHECKING:
    from taw_py.api import TaskRunner

OFF = {"enabled": False, "default_decision": "allow (single person)"}


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    permission: Permission
    resource: str = Field(default="-", min_length=1, max_length=256)


def mount_enterprise(app: FastAPI, runner: TaskRunner, guarded: list[Any]) -> None:
    @app.get("/enterprise/status", dependencies=guarded)
    def status(who: Actor, limit: int = Query(20, ge=0, le=200)) -> dict[str, Any]:
        enterprise = runner.runtime.enterprise
        if enterprise is None:
            return OFF
        found = enterprise.status(who)
        you = found["you"]
        everyone = you is not None and "audit:read" in you["permissions"]
        mine = you["id"] if you else "-"
        return {**found, "recent": enterprise.recent(limit, None if everyone else mine)}

    @app.post("/enterprise/decisions", dependencies=guarded)
    def decide(request: DecisionRequest, who: Actor) -> dict[str, Any]:
        enterprise = runner.runtime.enterprise
        if enterprise is None:
            raise HTTPException(409, "Enterprise features are off")
        decision = enterprise.check(who, request.permission, request.resource, record=False)
        return {"decision": decision.model_dump()}
