"""Organization policy, roles and permission decisions (design.md 5.22.1, TAW `authorization.ts`).

Pure rules: who may do what, and whether a task's budget fits the organization's
cap. Reading the file, recording decisions and the choke points live elsewhere.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from taw.domain.contract import Budget
from taw.domain.memory import PERSON_PREFIX, TEAM_PREFIX, Classification, scopes_for

Role = Literal["owner", "admin", "operator", "member", "auditor", "service"]
Permission = Literal[
    "organization:admin",
    "policy:read",
    "policy:write",
    "task:create",
    "task:read",
    "executor:execute",
    "mcp:connect",
    "mcp:call",
    "memory:propose",
    "memory:approve",
    "memory:read",
    "vault:read",
    "pack:register",
    "audit:read",
]
Code = Literal[
    "allowed", "unknown_member", "permission_denied", "policy_denied", "task_budget_exceeded"
]
PERMISSIONS: tuple[Permission, ...] = get_args(Permission)
MEMBER_PREFIX = "member:"
_ID = r"^[A-Za-z0-9][A-Za-z0-9._:@-]{0,127}$"

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    "owner": frozenset(PERMISSIONS),
    "admin": frozenset(
        {
            "organization:admin",
            "policy:read",
            "policy:write",
            "task:create",
            "task:read",
            "memory:approve",
            "memory:read",
            "pack:register",
            "audit:read",
        }
    ),
    "operator": frozenset(
        {
            "policy:read",
            "task:create",
            "task:read",
            "executor:execute",
            "mcp:connect",
            "mcp:call",
            "memory:propose",
            "memory:read",
            "vault:read",
        }
    ),
    "member": frozenset(
        {"policy:read", "task:create", "task:read", "memory:propose", "memory:read"}
    ),
    "auditor": frozenset({"policy:read", "task:read", "memory:read", "audit:read"}),
    "service": frozenset(
        {
            "policy:read",
            "task:create",
            "task:read",
            "executor:execute",
            "mcp:connect",
            "mcp:call",
            "memory:read",
            "vault:read",
        }
    ),
}


class Member(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=_ID)
    roles: tuple[Role, ...] = Field(min_length=1, max_length=6)
    token_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    disabled: bool = False
    # Teams whose shared notes this person sees and may write (design.md 5.22.3).
    teams: tuple[str, ...] = Field(default=(), max_length=64)

    @field_validator("teams")
    @classmethod
    def _team_ids(cls, teams: tuple[str, ...]) -> tuple[str, ...]:
        if any(not re.fullmatch(_ID, team) for team in teams):
            raise ValueError("team ids are letters, digits and . _ : @ -")
        return teams

    @model_validator(mode="after")
    def _separated(self) -> Member:
        if "admin" in self.roles and "operator" in self.roles:  # static separation of duties
            raise ValueError(f"{self.id}: one person cannot be both admin and operator")
        return self

    def permissions(self) -> frozenset[Permission]:
        return frozenset().union(*(ROLE_PERMISSIONS[role] for role in self.roles))


class BudgetCap(BaseModel):
    """The most any one task may ask for; field names follow `Budget`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_model_calls: int = Field(default=50, ge=1)
    max_tool_calls: int = Field(default=200, ge=0)
    max_uncached_input_tokens: int = Field(default=998_000, ge=1)
    max_output_tokens: int = Field(default=100_000, ge=1)


class Policy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    allowed_mcp_servers: tuple[str, ...] = Field(default=(), max_length=64)
    # None: every built-in pack; a list keeps the others away from tasks.
    allowed_packs: tuple[str, ...] | None = Field(default=None, max_length=128)
    # Industries whose packs may be registered and used; none by default (design.md 5.22.4).
    allowed_industries: tuple[str, ...] = Field(default=(), max_length=64)
    allowed_data_classifications: tuple[Classification, ...] = Field(
        default=("public", "internal", "confidential"), min_length=1
    )
    external_network: bool = False
    max_task_budget: BudgetCap = BudgetCap()

    def pack_allowed(self, pack_id: str) -> bool:
        return self.allowed_packs is None or pack_id in self.allowed_packs


class EnterpriseConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    organization: str = Field(pattern=_ID)
    local_member: str = Field(pattern=_ID)
    members: tuple[Member, ...] = Field(min_length=1, max_length=1_000)
    policy: Policy = Policy()

    @model_validator(mode="after")
    def _consistent(self) -> EnterpriseConfig:
        ids = [m.id for m in self.members]
        if len(set(ids)) != len(ids):
            raise ValueError("member ids must be unique")
        hashes = [m.token_sha256 for m in self.members]
        if len(set(hashes)) != len(hashes):
            raise ValueError("each member needs a token of their own")
        if self.local_member not in ids:
            raise ValueError("local_member must be one of the members")
        return self

    def team_scope(self, team: str) -> str:
        return f"{TEAM_PREFIX}{self.organization}/{team}"

    def team_scopes(self, actor: str | None) -> tuple[str, ...]:
        member = self.member(actor)
        return tuple(self.team_scope(team) for team in member.teams) if member else ()

    def person_scope(self, actor: str | None) -> str | None:
        """Where an active member's own notes live; None for anyone else (5.22.3)."""
        member = self.member(actor)
        return f"{PERSON_PREFIX}{self.organization}/{member.id}" if member else None

    def member(self, actor: str | None) -> Member | None:
        """The active member behind `alice` or `member:alice`; None for anyone else."""
        name = (actor or "").removeprefix(MEMBER_PREFIX)
        found = next((m for m in self.members if m.id == name), None)
        return None if found is None or found.disabled else found


class Decision(BaseModel):
    model_config = ConfigDict(frozen=True)

    allowed: bool
    code: Code
    principal: str
    permission: Permission
    resource: str
    reason: str = ""


def decide(  # noqa: PLR0913
    config: EnterpriseConfig,
    actor: str | None,
    permission: Permission,
    resource: str,
    policy_problem: str = "",
    *,
    problem_code: Code = "policy_denied",
) -> Decision:
    """Role first, then the organization policy problem the caller found (if any)."""
    member = config.member(actor)

    def result(code: Code, reason: str = "") -> Decision:
        return Decision(
            allowed=code == "allowed",
            code=code,
            permission=permission,
            principal=member.id if member else str(actor or "-"),
            resource=resource[:300],
            reason=reason,
        )

    if member is None:
        return result("unknown_member", "not an active member")
    if permission not in member.permissions():
        return result("permission_denied", f"roles {', '.join(member.roles)} lack {permission}")
    if policy_problem:
        return result(problem_code, policy_problem)
    return result("allowed")


def over_cap(cap: BudgetCap, budget: Budget) -> list[str]:
    """The budget fields above the organization's cap."""
    limits = cap.model_dump().items()
    return [
        f"{name} {getattr(budget, name):,} > {limit:,}"
        for name, limit in limits
        if getattr(budget, name) > limit
    ]


def looks_like_bearer(value: str) -> bool:
    """A credential handed to an MCP server through its environment (TAW forbids it)."""
    text = value.strip()
    return text.lower().startswith("bearer ") or (text.startswith("eyJ") and "." in text)


# What the action, memory and skill services call before a person's decision takes effect:
# (actor, permission, resource) -> None, raising when not allowed. Off: nobody is checked.
Authorize = Callable[[str, Permission, str], None]


def allow_all(_actor: str, _permission: Permission, _resource: str) -> None:
    return None


def recall_scopes(
    config: EnterpriseConfig | None, actor: str | None, workspace_root: str | None
) -> tuple[str, ...]:
    """What `actor`'s task may recall: their own notes, the workspace's and their teams' (5.22.3).

    Without enterprise features the one shared `user` scope stands for "the person".
    """
    shared = scopes_for(workspace_root)
    if config is None:
        return shared
    own = config.person_scope(actor)
    return (*((own,) if own else ()), *shared[1:], *config.team_scopes(actor))
