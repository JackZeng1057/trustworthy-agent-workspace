"""Team notes under the enterprise file: members, organization and classification (5.22.3).

Ported from TAW's `TeamMemoryService` rules: only a team's members see, write
and recall its notes; deciding needs `memory:approve` as well; a note's class
must be one the policy allows, and never `restricted`. Every write or decision
check is recorded like any other permission decision.
"""

from __future__ import annotations

from taw_py.domain.memory import is_team
from taw_py.enterprise.service import Enterprise


class EnterpriseTeams:
    def __init__(self, enterprise: Enterprise) -> None:
        self._enterprise = enterprise

    def _class_problem(self, classification: str | None) -> str:
        allowed = self._enterprise.config.policy.allowed_data_classifications
        if classification is None:
            return "a team note needs a classification"
        if classification == "restricted" or classification not in allowed:
            return f"classification {classification} is not allowed for team notes"
        return ""

    def access(self, actor: str, scope: str, classification: str | None) -> None:
        if not is_team(scope):
            return
        mine = scope in self._enterprise.config.team_scopes(actor)
        problem = "" if mine else "not a member of this team"
        self._enterprise.require(actor, "memory:read", scope,
                                 problem or self._class_problem(classification))  # fmt: skip

    def readable(self, scope: str, classification: str | None) -> bool:
        if not is_team(scope):
            return True
        config = self._enterprise.config
        ours = scope.startswith(config.team_scope(""))  # this organization's teams only
        return ours and not self._class_problem(classification)

    def visible(self, actor: str, scope: str) -> bool:
        return not is_team(scope) or scope in self._enterprise.config.team_scopes(actor)

    def may_approve(self, actor: str) -> bool:
        return self._enterprise.check(actor, "memory:approve", "-", record=False).allowed
