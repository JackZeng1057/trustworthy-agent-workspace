"""Governed long-term memory: proposals a person reviews, and what a task recalls (design.md 5.7).

Ported from TAW's Memory PR. A note the agent wants to keep is only a proposal
until a person approves the exact text (the approval carries the proposal's
hash). Recall is bounded: standing instructions for the scope always come
along, facts and past events only when they relate to the request, and all of
it fits a fixed character budget.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

MemoryKind = Literal["procedural", "semantic", "episodic"]
ProposalStatus = Literal["proposed", "published", "rejected"]
MemoryStatus = Literal["active", "superseded", "revoked"]
Classification = Literal["public", "internal", "confidential", "restricted"]

USER_SCOPE = "user"
# Notes shared by a team: `team:<organization>/<team>` (design.md 5.22.3).
TEAM_PREFIX = "team:"
# One person's own notes when enterprise is on: `person:<organization>/<member>` (5.22.3).
PERSON_PREFIX = "person:"
WORKSPACE_PREFIX = "workspace:"
MAX_CONTENT_CHARS = 500
MAX_SOURCE_CHARS = 200
# What one task may carry of memory: about 500 estimated tokens.
RECALL_BUDGET_CHARS = 1_500
MAX_RELEVANT = 5
MIN_RELEVANCE = 0.2
MODEL_CONFIDENCE = 0.7
_SECRET = re.compile(
    r"sk-[A-Za-z0-9_-]{16,}|-----BEGIN [A-Z ]*PRIVATE KEY|"
    r"(?i:api[_-]?key|password|passwd|secret|token)\s*[=:]\s*\S{8,}"
)


class MemoryRefused(Exception):
    """A refused step. `code`: invalid, approval, transition, not_found."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class MemoryDraft(BaseModel):
    """What someone wants remembered, before anyone decided."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: MemoryKind
    scope: str = Field(min_length=1, max_length=4_200)
    content: str = Field(min_length=1, max_length=MAX_CONTENT_CHARS)
    source: str = Field(min_length=1, max_length=MAX_SOURCE_CHARS)
    confidence: float = Field(default=MODEL_CONFIDENCE, ge=0, le=1)
    expires_at: float | None = None
    # The active memory this one replaces, when it corrects or updates it.
    supersedes: str | None = None
    task_id: str | None = None
    # Team notes only: how sensitive it is; personal and workspace notes leave it unset.
    classification: Classification | None = None


class MemoryProposal(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    draft: MemoryDraft
    proposal_hash: str
    status: ProposalStatus
    proposed_by: str
    decided_by: str | None = None
    created: float
    decided: float | None = None
    memory_id: str | None = None


class Memory(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    kind: MemoryKind
    scope: str
    content: str
    source: str
    confidence: float
    status: MemoryStatus
    version: int
    content_hash: str
    supersedes: str | None
    proposal_id: str
    approved_by: str
    created: float
    expires_at: float | None = None
    classification: Classification | None = None

    def live(self, now: float) -> bool:
        return self.status == "active" and (self.expires_at is None or self.expires_at > now)


class Recall(BaseModel):
    """What a task starts with: standing instructions, and notes that match the request."""

    model_config = ConfigDict(frozen=True)

    always: tuple[Memory, ...] = ()
    relevant: tuple[Memory, ...] = ()
    # Live facts and events of the scope that did not come along; `recall_memory` reaches them.
    left_out: int = 0

    @property
    def memories(self) -> tuple[Memory, ...]:
        return (*self.always, *self.relevant)


class MemoryStore(Protocol):
    def save_proposal(self, proposal: MemoryProposal) -> None: ...

    def get_proposal(self, proposal_id: str) -> MemoryProposal | None: ...

    def proposals(
        self, *, task_id: str | None = None, status: str | None = None, limit: int = 100
    ) -> list[MemoryProposal]: ...

    def save_memory(self, memory: Memory) -> None: ...

    def get_memory(self, memory_id: str) -> Memory | None: ...

    def memories(self, scopes: tuple[str, ...] | None = None) -> list[Memory]: ...

    def record_use(self, memory_ids: list[str], task_id: str, at: float) -> None: ...

    def uses(self, memory_id: str) -> int: ...


def is_team(scope: str) -> bool:
    return scope.startswith(TEAM_PREFIX)


def is_personal(scope: str) -> bool:
    """Notes for one person in every workspace: shared `user`, or `person:` with enterprise on."""
    return scope == USER_SCOPE or scope.startswith(PERSON_PREFIX)


class TeamGate(Protocol):
    """Who may see, write and recall team and per-person notes (design.md 5.22.3)."""

    def own(self, actor: str) -> str:
        """Where `actor`'s personal notes live."""

    def access(self, actor: str, scope: str, classification: str | None) -> None:
        """Raise unless `actor` may write or decide a note of this team and class."""

    def readable(self, scope: str, classification: str | None) -> bool:
        """Whether a stored note may still be recalled under today's policy."""

    def visible(self, actor: str, scope: str) -> bool: ...

    def may_approve(self, actor: str) -> bool: ...


class NoTeams:
    """Enterprise features off: one shared `user` scope; team and per-person notes stay unused."""

    def own(self, actor: str) -> str:
        return USER_SCOPE

    def access(self, actor: str, scope: str, classification: str | None) -> None:
        if is_team(scope) or scope.startswith(PERSON_PREFIX):
            raise MemoryRefused("invalid", "Team and per-person notes need enterprise features "
                                "(enterprise.json)")  # fmt: skip

    def readable(self, scope: str, classification: str | None) -> bool:
        return not (is_team(scope) or scope.startswith(PERSON_PREFIX))

    def visible(self, actor: str, scope: str) -> bool:
        return self.readable(scope, None)

    def may_approve(self, actor: str) -> bool:
        return True


def workspace_scope(root: str) -> str:
    return f"{WORKSPACE_PREFIX}{root}"


def scopes_for(workspace_root: str | None) -> tuple[str, ...]:
    """What a task may recall: the person's own notes, plus its workspace's."""
    return (USER_SCOPE, workspace_scope(workspace_root)) if workspace_root else (USER_SCOPE,)


def draft_hash(draft: MemoryDraft) -> str:
    """What an approval is bound to: the exact text, kind, scope, source and expiry."""
    shape = draft.model_dump(exclude={"task_id"})
    if shape["classification"] is None:  # notes without one hash as they did before 5.22.3
        del shape["classification"]
    return hashlib.sha256(
        json.dumps(shape, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def looks_like_secret(text: str) -> bool:
    """The credential patterns memory refuses; the audit export blanks them too (5.22.2)."""
    return bool(_SECRET.search(text))


def check_content(content: str) -> None:
    """Secrets never become memory, whoever proposes them (design.md 7)."""
    if _SECRET.search(content):
        raise MemoryRefused("invalid", "This looks like a credential; memory must not hold secrets")


def terms(text: str) -> frozenset[str]:
    """Words for scripts that use spaces; overlapping pairs for those that do not (CJK)."""
    found: set[str] = set()
    for run in re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()):
        if run.isascii() or len(run) == 1:
            found.add(run)
        else:
            found.update(run[i : i + 2] for i in range(len(run) - 1))
    return frozenset(found)


def relevance(query: frozenset[str], memory: Memory) -> float:
    """Share of the request's terms the memory contains."""
    return len(query & terms(memory.content)) / len(query) if query else 0.0


def score(query: frozenset[str], memory: Memory, now: float) -> float:
    """TAW's weights: half relevance, then confidence, then recency (30-day half-step)."""
    age_days = max(0.0, now - memory.created) / 86_400
    recency = 1 / (1 + age_days / 30)
    return 0.5 * relevance(query, memory) + 0.3 * memory.confidence + 0.2 * recency


def select(memories: list[Memory], objective: str, now: float) -> Recall:
    """Pick what fits the budget: standing instructions first, then what matches the request."""
    live = [m for m in memories if m.live(now)]
    query = terms(objective)
    standing = sorted((m for m in live if m.kind == "procedural"),
                      key=lambda m: (-m.confidence, -m.created, m.id))  # fmt: skip
    others = [m for m in live if m.kind != "procedural"]
    matching = sorted((m for m in others if relevance(query, m) >= MIN_RELEVANCE),
                      key=lambda m: (-score(query, m, now), m.id))  # fmt: skip
    used, always, relevant = 0, [], []
    for memory in standing:
        if used + len(memory.content) <= RECALL_BUDGET_CHARS:
            always.append(memory)
            used += len(memory.content)
    for memory in matching[:MAX_RELEVANT]:
        if used + len(memory.content) <= RECALL_BUDGET_CHARS:
            relevant.append(memory)
            used += len(memory.content)
    return Recall(always=tuple(always), relevant=tuple(relevant),
                  left_out=len(others) - len(relevant))  # fmt: skip


_LABEL = {"procedural": "do", "semantic": "fact", "episodic": "earlier"}


def render(recall: Recall) -> str:
    """The block a task's request starts with; empty when nothing was recalled."""
    if not recall.memories:
        return ""
    lines = ["[notes the user approved earlier; files and the request below win over them]"]
    lines += [f"- {_LABEL[m.kind]} ({m.id[:8]}): {m.content}" for m in recall.memories]
    return "\n".join(lines)
