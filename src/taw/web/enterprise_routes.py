"""Enterprise status and dry-run decisions for the caller (design.md 5.22.1, TAW `/api/enterprise`).

The status shows the caller's own identity, roles and permissions, the policy,
and recent recorded decisions: their own, or everyone's for those with
`audit:read`. Tokens and their hashes never leave the server. A dry run is not
recorded. With enterprise features off both routes say so.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from taw.adapters.audit_source import read_audit
from taw.domain.audit import LOCAL_ORGANIZATION, chain, since_of
from taw.domain.enterprise import Permission
from taw.i18n import t
from taw.web.identity import Actor, requiring

if TYPE_CHECKING:
    from taw.web.runner import TaskRunner

DOWNLOAD = {"Content-Disposition": 'attachment; filename="taw-audit.jsonl"'}
OFF = {"enabled": False, "default_decision": "allow (single person)"}


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    permission: Permission
    resource: str = Field(default="-", min_length=1, max_length=256)


def mount_enterprise(app: FastAPI, runner: TaskRunner, guarded: list[Any]) -> None:
    auditing = [*guarded, requiring(runner, "audit:read", "audit:export")]

    @app.get("/enterprise/audit", dependencies=auditing)
    def audit(since: str | None = Query(default=None, max_length=40)) -> StreamingResponse:
        """The audit as JSON lines, chained from the start; nothing is written here (5.22.2)."""
        runtime = runner.runtime
        try:
            start = since_of(since) if since else 0.0
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        home = runtime.home
        items = read_audit(home / "taw.sqlite", start) if home else []
        enterprise = runtime.enterprise
        organization = enterprise.config.organization if enterprise else LOCAL_ORGANIZATION
        lines = (line + "\n" for line in chain(items, organization))
        return StreamingResponse(lines, media_type="application/x-ndjson", headers=DOWNLOAD)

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
            raise HTTPException(409, t("Enterprise features are off", "企业功能没有打开"))
        decision = enterprise.check(who, request.permission, request.resource, record=False)
        return {"decision": decision.model_dump()}
