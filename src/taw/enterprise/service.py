"""Who is acting and whether they may: the choke points of design.md 5.22.1.

Every check that guards an action is recorded in the decision ledger; the
look-ahead used to decide which tools to offer and the status page's dry run
are not. A denial raises `EnterpriseDenied`, a `PermissionError`, so callers
that already report OS permission failures report this one the same way.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any

from taw.adapters.enterprise_file import EnterpriseFile
from taw.adapters.enterprise_store import SqliteDecisionStore
from taw.domain.contract import TaskContract
from taw.domain.enterprise import (
    MEMBER_PREFIX,
    Code,
    Decision,
    EnterpriseConfig,
    Member,
    Permission,
    decide,
    looks_like_bearer,
    over_cap,
)
from taw.tools.browser_tool import INSPECT_PAGE
from taw.tools.memory_tools import PROPOSE_MEMORY
from taw.tools.shell_tool import RUN_SHELL
from taw.tools.test_tool import RUN_TESTS

NO_NETWORK = "the organization policy does not allow external network access"


class EnterpriseDenied(PermissionError):
    def __init__(self, decision: Decision) -> None:
        detail = f": {decision.reason}" if decision.reason else ""
        super().__init__(f"Not allowed for {decision.principal} ({decision.code}){detail}")
        self.decision = decision


class Enterprise:
    def __init__(
        self,
        file: EnterpriseFile,
        ledger: SqliteDecisionStore,
        mcp_server: Callable[[str], str | None] = lambda _name: None,
    ) -> None:
        self._file, self._ledger = file, ledger
        # Registered tool name -> its MCP server, None for other tools; set by the runtime.
        self.mcp_server = mcp_server

    @property
    def config(self) -> EnterpriseConfig:
        return self._file.current()

    @property
    def local_actor(self) -> str:
        """Who the terminal acts as."""
        return MEMBER_PREFIX + self.config.local_member

    def identify(self, token: str) -> Member | None:
        return self._file.identify(token)

    # -- deciding ----------------------------------------------------------------

    def check(  # noqa: PLR0913
        self,
        actor: str | None,
        permission: Permission,
        resource: str,
        problem: str = "",
        *,
        record: bool = True,
        code: Code = "policy_denied",
    ) -> Decision:
        config = self.config
        decision = decide(config, actor, permission, resource, problem, problem_code=code)
        if record:
            self._ledger.record(config.organization, decision)
        return decision

    def require(
        self, actor: str | None, permission: Permission, resource: str, problem: str = ""
    ) -> Decision:
        decision = self.check(actor, permission, resource, problem)
        if not decision.allowed:
            raise EnterpriseDenied(decision)
        return decision

    def authorize(self, actor: str, permission: Permission, resource: str) -> None:
        """The hook the action, memory and skill services call before a person's decision."""
        self.require(actor, permission, resource)

    def admit(self, contract: TaskContract) -> Decision:
        """May this task start at all: its creator, its budget, its file autonomy."""
        cap = over_cap(self.config.policy.max_task_budget, contract.budget)
        problem = f"budget over the organization's cap: {'; '.join(cap)}" if cap else ""
        decision = self.check(
            contract.principal, "task:create", "task:new", problem, code="task_budget_exceeded"
        )
        if decision.allowed and contract.autonomy == "execute_safe":
            decision = self.check(contract.principal, "executor:execute", "autonomy:execute_safe")
        return decision

    def tool(self, actor: str | None, name: str, *, record: bool = True) -> Decision | None:
        """The decision for calling tool `name`; None when no permission guards it."""
        guard = self._guard(name)
        if guard is None:
            return None
        permission, resource, problem = guard
        return self.check(actor, permission, resource, problem, record=record)

    def offered(self, actor: str | None, names: Iterable[str]) -> list[str]:
        """The tools worth showing the model: those this person may call right now."""
        kept = []
        for name in names:
            decision = self.tool(actor, name, record=False)
            if decision is None or decision.allowed:
                kept.append(name)
        return kept

    def _guard(self, name: str) -> tuple[Permission, str, str] | None:
        policy = self.config.policy
        if name in (RUN_SHELL, RUN_TESTS):
            return "executor:execute", name, ""
        if name == INSPECT_PAGE:
            return "executor:execute", name, "" if policy.external_network else NO_NETWORK
        if name == PROPOSE_MEMORY:
            return "memory:propose", name, ""
        server = self.mcp_server(name)
        if server is None:
            return None
        allowed = server in policy.allowed_mcp_servers
        return "mcp:call", f"{server}:{name}", "" if allowed else f"MCP server {server} not allowed"

    def network(self) -> str:
        """Why the network is closed, or '' when the policy allows it."""
        return "" if self.config.policy.external_network else NO_NETWORK

    def mcp_problem(self, server: str, spec: Mapping[str, Any]) -> str:
        """Why an MCP server must not even start; '' when it may (TAW `enterprise-mcp.ts`)."""
        if server not in self.config.policy.allowed_mcp_servers:
            return "not in the organization's allowed MCP servers"
        env = spec.get("env") or {}
        if any(looks_like_bearer(str(value)) for value in env.values()):
            return "passing a bearer token through the environment is forbidden"
        return ""

    # -- reading -----------------------------------------------------------------

    def status(self, actor: str | None) -> dict[str, Any]:
        config = self.config
        member = config.member(actor)
        you = (
            None
            if member is None
            else {
                "id": member.id,
                "roles": list(member.roles),
                "teams": list(member.teams),
                "permissions": sorted(member.permissions()),
            }
        )
        active = sum(1 for m in config.members if not m.disabled)
        return {
            "enabled": True,
            "organization": config.organization,
            "you": you,
            "members": {"active": active, "disabled": len(config.members) - active},
            "policy": config.policy.model_dump(mode="json"),
            "decisions": self._ledger.counts(),
            "default_decision": "deny",
        }

    def close(self) -> None:
        self._ledger.close()

    def recent(self, limit: int = 50, principal: str | None = None) -> list[dict[str, Any]]:
        """The latest recorded decisions, everyone's or one member's."""
        return self._ledger.recent(limit, principal)
