"""Who sent a request, and route guards for enterprise permissions (design.md 5.22.1).

The token check (`api.create_app`) stores the caller on `request.state.actor`:
`member:<id>` when enterprise features are on, `user:api` otherwise. A route
that reads it without the check having run gets `user:api`, which is never a
member, so a forgotten guard refuses rather than grants.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

from fastapi import Depends, Request

from taw.domain.enterprise import Permission

if TYPE_CHECKING:
    from taw.web.runner import TaskRunner

API_ACTOR = "user:api"


def actor_of(request: Request) -> str:
    return str(getattr(request.state, "actor", API_ACTOR))


Actor = Annotated[str, Depends(actor_of)]


def requiring(runner: TaskRunner, permission: Permission, resource: str) -> Any:
    """A route dependency: the caller needs `permission` when enterprise features are on."""

    def check(who: Actor) -> None:
        enterprise = runner.runtime.enterprise
        if enterprise is not None:
            enterprise.require(who, permission, resource)

    return Depends(check)
