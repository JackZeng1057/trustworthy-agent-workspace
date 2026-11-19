"""Transactional file actions: propose, approve, commit, verify, roll back (agent.md 5.6).

Ported from TAW's Workspace Action. Pure rules only: the policy, the state
machine, hashes and diffs. Nothing here touches the disk or a database, and the
model never holds what an approval needs (the one-time nonce).
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict

Autonomy = Literal["observe", "propose", "execute_safe"]
Operation = Literal["create", "replace"]
ActionStatus = Literal[
    "proposed", "approved", "rejected", "verified", "stale", "failed", "rolled_back"
]
Effect = Literal["deny", "allow", "require_approval"]

POLICY_VERSION = "action-policy-v1"
MAX_TEXT_BYTES = 1_048_576
# A decision is still owed for these; every other status is final for the run.
UNDECIDED: frozenset[str] = frozenset({"proposed"})
_NEXT: dict[str, frozenset[str]] = {
    "proposed": frozenset({"approved", "rejected", "stale"}),
    "approved": frozenset({"verified", "stale", "failed"}),
    "verified": frozenset({"rolled_back"}),
}


class ActionError(Exception):
    """A refused step. `code` says why: invalid, denied, approval, transition, stale, failed."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class PolicyDecision(BaseModel):
    model_config = ConfigDict(frozen=True)

    effect: Effect
    risk: Literal["low", "medium"]
    reason: str
    policy_version: str = POLICY_VERSION


def evaluate_policy(autonomy: Autonomy, operation: Operation) -> PolicyDecision:
    """Same table as TAW: observe never writes, a new file may run under execute_safe."""
    risk: Literal["low", "medium"] = "low" if operation == "create" else "medium"
    if autonomy == "observe":
        reason = "Observe autonomy cannot propose or apply workspace writes."
        return PolicyDecision(effect="deny", risk=risk, reason=reason)
    if autonomy == "execute_safe" and risk == "low":
        reason = "A new local text file is reversible and may apply under execute_safe."
        return PolicyDecision(effect="allow", risk=risk, reason=reason)
    reason = (
        "Propose autonomy requires explicit approval before commit."
        if autonomy == "propose"
        else "Replacing an existing file requires explicit approval."
    )
    return PolicyDecision(effect="require_approval", risk=risk, reason=reason)


class FileAction(BaseModel):
    """One proposed change to one workspace file, and where it stands."""

    model_config = ConfigDict(frozen=True)

    id: str
    task_id: str | None
    workspace_root: str
    path: str
    operation: Operation
    status: ActionStatus
    risk: Literal["low", "medium"]
    policy_version: str
    requires_approval: bool
    idempotency_key: str
    before_hash: str | None
    after_hash: str
    diff_hash: str
    proposal_hash: str
    added_lines: int
    removed_lines: int
    created: float
    updated: float


class ActionRecord(BaseModel):
    """The action plus what is needed to apply, verify and undo it."""

    model_config = ConfigDict(frozen=True)

    action: FileAction
    proposed_content: str
    before_content: str | None
    diff: str
    # SHA-256 of the one-time nonce handed to the person, never the nonce itself.
    nonce_hash: str | None = None
    decided_by: str | None = None
    verification_hash: str | None = None


class AuditEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    action_id: str
    sequence: int
    type: str
    at: float
    payload: dict[str, Any]


class ActionStore(Protocol):
    def create(self, record: ActionRecord) -> None: ...

    def update(self, record: ActionRecord) -> None: ...

    def get(self, action_id: str) -> ActionRecord | None: ...

    def by_key(self, workspace_root: str, idempotency_key: str) -> ActionRecord | None: ...

    def listing(
        self, *, task_id: str | None = None, workspace_root: str | None = None, limit: int = 100
    ) -> list[ActionRecord]: ...

    def audit(self, action_id: str, type_: str, at: float, payload: dict[str, Any]) -> None: ...

    def audit_trail(self, action_id: str) -> list[AuditEntry]: ...


def transition(action: FileAction, to: ActionStatus, now: float) -> FileAction:
    if to not in _NEXT.get(action.status, frozenset()):
        raise ActionError("transition", f"Cannot move an action from {action.status} to {to}")
    return action.model_copy(update={"status": to, "updated": now})


def text_hash(text: str | None) -> str | None:
    return None if text is None else hashlib.sha256(text.encode()).hexdigest()


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def proposal_hash(shape: dict[str, Any]) -> str:
    """What an approval is bound to: the path, both contents, the diff and the policy."""
    return digest(json.dumps(shape, sort_keys=True, ensure_ascii=False))


def unified_diff(path: str, before: str | None, after: str) -> tuple[str, int, int]:
    """The diff a person reviews, plus how many lines it adds and removes."""
    old = [] if before is None else before.splitlines(keepends=True)
    lines = list(
        difflib.unified_diff(
            old,
            after.splitlines(keepends=True),
            fromfile="/dev/null" if before is None else f"a/{path}",
            tofile=f"b/{path}",
        )
    )
    body = [line for line in lines if not line.startswith(("+++", "---"))]
    added = sum(line.startswith("+") for line in body)
    removed = sum(line.startswith("-") for line in body)
    text = "".join(line if line.endswith("\n") else f"{line}\n" for line in lines)
    return text, added, removed


def apply_edit(before: str, old_text: str, new_text: str) -> str:
    """Replace the one place `old_text` occurs; anything else is the model's to fix.

    Reads number their lines (agent.md 9.40); text copied with those numbers still
    matches, the numbers taken off both sides."""
    if before.count(old_text) == 0 and _numbered(old_text):
        old_text, new_text = (
            _unnumbered(old_text),
            _unnumbered(new_text) if _numbered(new_text) else new_text,
        )
    found = before.count(old_text)
    if found == 0:
        raise ActionError("invalid", "old_text was not found in the file; read it and copy exactly")
    if found > 1:
        raise ActionError(
            "invalid", f"old_text occurs {found} times; include more surrounding text"
        )
    return before.replace(old_text, new_text, 1)


_NUMBER = re.compile(r"^\d+\t", re.MULTILINE)


def _numbered(text: str) -> bool:
    """Every line starts with a read's `number<TAB>`."""
    lines = text.splitlines()
    return bool(lines) and all(_NUMBER.match(line) for line in lines)


def _unnumbered(text: str) -> str:
    return _NUMBER.sub("", text)
