"""Team and per-person notes under the enterprise file (agent.md 5.22.3).

Ported from TAW's `TeamMemoryService` rules: only a team's members see, write
and recall its notes; deciding needs `memory:approve` as well; a note's class
must be one the policy allows, and never `restricted`. Personal notes are kept
per person (`person:<organization>/<member>`): only that person sees, decides
and recalls them, and the shared `user` scope of single-person use is set aside.
Every write or decision check is recorded like any other permission decision.
"""

from __future__ import annotations

from taw_py.domain.memory import PERSON_PREFIX, USER_SCOPE, is_personal, is_team
from taw_py.enterprise.service import Enterprise


class EnterpriseTeams:
    def __init__(self, enterprise: Enterprise) -> None:
        self._enterprise = enterprise

    def own(self, actor: str) -> str:
        # Someone who is not an active member has no notes of their own; `user` is refused below.
        return self._enterprise.config.person_scope(actor) or USER_SCOPE

    def _class_problem(self, classification: str | None) -> str:
        allowed = self._enterprise.config.policy.allowed_data_classifications
        if classification is None:
            return "a team note needs a classification"
        if classification == "restricted" or classification not in allowed:
            return f"classification {classification} is not allowed for team notes"
        return ""

    def _problem(self, actor: str, scope: str, classification: str | None) -> str | None:
        """Why `actor` may not write or decide this note; None when the scope needs no check."""
        if is_team(scope):
            mine = scope in self._enterprise.config.team_scopes(actor)
            return self._class_problem(classification) if mine else "not a member of this team"
        if scope == USER_SCOPE:
            return "personal notes are kept per person when enterprise features are on"
        if scope.startswith(PERSON_PREFIX):
            return "" if scope == self.own(actor) else "these are someone else's personal notes"
        return None

    def access(self, actor: str, scope: str, classification: str | None) -> None:
        problem = self._problem(actor, scope, classification)
        if problem is not None:
            self._enterprise.require(actor, "memory:read", scope, problem)

    def readable(self, scope: str, classification: str | None) -> bool:
        config = self._enterprise.config
        if is_team(scope):  # this organization's teams only, within today's policy
            return scope.startswith(config.team_scope("")) and not self._class_problem(
                classification
            )
        if is_personal(scope):
            return scope.startswith(f"{PERSON_PREFIX}{config.organization}/")
        return True

    def visible(self, actor: str, scope: str) -> bool:
        if is_team(scope):
            return scope in self._enterprise.config.team_scopes(actor)
        return not is_personal(scope) or scope == self._enterprise.config.person_scope(actor)

    def may_approve(self, actor: str) -> bool:
        return self._enterprise.check(actor, "memory:approve", "-", record=False).allowed
