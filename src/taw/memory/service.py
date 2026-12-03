"""The memory service (design.md 5.7): propose, approve, reject, revoke, recall.

A proposal changes nothing a task can see. Only an approval that carries the
proposal's hash publishes it, so what takes effect is exactly the text the
person read. The model can propose and read; it has no way to approve or revoke.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable

from taw.domain.enterprise import Authorize, allow_all
from taw.domain.memory import (
    PERSON_PREFIX,
    USER_SCOPE,
    Memory,
    MemoryDraft,
    MemoryProposal,
    MemoryRefused,
    MemoryStore,
    NoTeams,
    Recall,
    TeamGate,
    check_content,
    draft_hash,
    is_team,
    relevance,
    score,
    select,
    terms,
)

USER_ACTOR = "user"


class MemoryService:
    def __init__(self, store: MemoryStore, now: Callable[[], float] = time.time) -> None:
        self._store, self._now = store, now
        self._lock = threading.RLock()
        # Asked before a person's decision counts (design.md 5.22.1); off, nobody is checked.
        self.authorize: Authorize = allow_all
        # Who may see, write and recall team notes; off, there are none (design.md 5.22.3).
        self.teams: TeamGate = NoTeams()

    def now(self) -> float:
        return self._now()

    # -- proposing ---------------------------------------------------------------

    def propose(self, draft: MemoryDraft, proposed_by: str) -> MemoryProposal:
        """File a note for review. The same pending note is returned, not filed twice."""
        draft = draft.model_copy(
            update={"content": draft.content.strip(), "source": draft.source.strip()}
        )
        check_content(draft.content)
        if is_team(draft.scope) and draft.classification in (None, "restricted"):
            raise MemoryRefused("invalid", "A team note needs a classification below restricted")
        if not self.teams.readable(draft.scope, draft.classification):
            raise MemoryRefused("invalid", "No task could recall a note in this scope")
        digest = draft_hash(draft)
        with self._lock:
            live = [m for m in self._store.memories((draft.scope,)) if m.live(self._now())]
            if any(m.content_hash == digest or m.content == draft.content for m in live):
                raise MemoryRefused("invalid", "This is already remembered")
            if draft.supersedes and not any(m.id == draft.supersedes for m in live):
                raise MemoryRefused("invalid", "The memory to replace is not active in this scope")
            for pending in self._store.proposals(status="proposed", limit=500):
                if pending.proposal_hash == digest:
                    return pending
            proposal = MemoryProposal(
                id=str(uuid.uuid4()),
                draft=draft,
                proposal_hash=digest,
                status="proposed",
                proposed_by=proposed_by,
                created=self._now(),
            )
            self._store.save_proposal(proposal)
        return proposal

    def share(self, draft: MemoryDraft, actor: str) -> Memory | MemoryProposal:
        """A team note a person wrote: in effect at once when they may approve, else for review."""
        self._team(actor, draft)
        if self.teams.may_approve(actor):
            return self.remember(draft, actor)
        self.authorize(actor, "memory:propose", draft.scope)
        return self.propose(draft.model_copy(update={"confidence": 1.0}), actor)

    def remember(self, draft: MemoryDraft, actor: str = USER_ACTOR) -> Memory:
        """A note the person wrote themself: proposed and approved in one step.

        A personal note goes to the writer's own scope (one per person with enterprise on).
        """
        if draft.scope == USER_SCOPE:
            draft = draft.model_copy(update={"scope": self.teams.own(actor)})
        self._may_decide(actor, draft.scope, "memory:new")
        self._team(actor, draft)
        proposal = self.propose(draft.model_copy(update={"confidence": 1.0}), actor)
        return self._publish(proposal.id, proposal.proposal_hash, actor)

    # -- deciding (people only) --------------------------------------------------

    def approve(self, proposal_id: str, proposal_hash: str, actor: str) -> Memory:
        """Publish exactly the text that was shown; the hash proves it is that text."""
        draft = self._proposal(proposal_id).draft
        self._may_decide(actor, draft.scope, f"memory-proposal:{proposal_id}")
        self._team(actor, draft)
        return self._publish(proposal_id, proposal_hash, actor)

    def _publish(self, proposal_id: str, proposal_hash: str, actor: str) -> Memory:
        with self._lock:
            proposal = self._proposal(proposal_id)
            if proposal.status == "published" and proposal.memory_id:
                return self._memory(proposal.memory_id)
            if proposal.status != "proposed":
                raise MemoryRefused("transition", f"Cannot approve from {proposal.status}")
            if proposal_hash != proposal.proposal_hash:
                raise MemoryRefused("approval", "Approval does not match this proposal's text")
            draft, now = proposal.draft, self._now()
            replaced = self._store.get_memory(draft.supersedes) if draft.supersedes else None
            if draft.supersedes and (replaced is None or replaced.status != "active"):
                # Another proposal replaced it first: two version-2 notes would both be active.
                raise MemoryRefused(
                    "transition",
                    "The note this replaces is no longer active; propose the change again",
                )
            if replaced:
                self._store.save_memory(replaced.model_copy(update={"status": "superseded"}))
            memory = Memory(
                id=str(uuid.uuid4()),
                kind=draft.kind,
                scope=draft.scope,
                content=draft.content,
                source=draft.source,
                confidence=draft.confidence,
                status="active",
                version=(replaced.version + 1) if replaced else 1,
                content_hash=proposal.proposal_hash,
                supersedes=replaced.id if replaced else None,
                proposal_id=proposal.id,
                approved_by=actor,
                created=now,
                expires_at=draft.expires_at,
                classification=draft.classification,
            )
            self._store.save_memory(memory)
            self._store.save_proposal(
                proposal.model_copy(
                    update={
                        "status": "published",
                        "decided_by": actor,
                        "decided": now,
                        "memory_id": memory.id,
                    }
                )
            )
        return memory

    def reject(self, proposal_id: str, actor: str) -> MemoryProposal:
        draft = self._proposal(proposal_id).draft
        self._may_decide(actor, draft.scope, f"memory-proposal:{proposal_id}")
        self._team(actor, draft)
        with self._lock:
            proposal = self._proposal(proposal_id)
            if proposal.status == "rejected":
                return proposal
            if proposal.status != "proposed":
                raise MemoryRefused("transition", f"Cannot reject from {proposal.status}")
            rejected = proposal.model_copy(
                update={"status": "rejected", "decided_by": actor, "decided": self._now()}
            )
            self._store.save_proposal(rejected)
        return rejected

    def revoke(self, memory_id: str, actor: str = USER_ACTOR) -> Memory:
        """Stop a memory from being recalled; the record stays for the history."""
        found = self._memory(memory_id)
        self._may_decide(actor, found.scope, f"memory:{memory_id}")
        self.teams.access(actor, found.scope, found.classification)
        with self._lock:
            memory = self._memory(memory_id)
            if memory.status != "revoked":
                memory = memory.model_copy(update={"status": "revoked"})
                self._store.save_memory(memory)
        return memory

    # -- reading -----------------------------------------------------------------

    def recall(self, scopes: tuple[str, ...], objective: str, task_id: str | None = None) -> Recall:
        """What a task starts with, within the budget; the use is recorded against the task."""
        recalled = select(self._readable(scopes), objective, self._now())
        if task_id and recalled.memories:
            self._store.record_use([m.id for m in recalled.memories], task_id, self._now())
        return recalled

    def search(self, scopes: tuple[str, ...], query: str, limit: int = 5) -> list[Memory]:
        """Live memories that share terms with `query`, best first (for `recall_memory`)."""
        wanted, now = terms(query), self._now()
        live = [m for m in self._readable(scopes) if m.live(now)]
        matching = [m for m in live if relevance(wanted, m) > 0]
        return sorted(matching, key=lambda m: (-score(wanted, m, now), m.id))[:limit]

    def memories(self, scopes: tuple[str, ...] | None = None) -> list[Memory]:
        return self._store.memories(scopes)

    def proposals(
        self, *, task_id: str | None = None, status: str | None = None, limit: int = 100
    ) -> list[MemoryProposal]:
        return self._store.proposals(task_id=task_id, status=status, limit=limit)

    def get_proposal(self, proposal_id: str) -> MemoryProposal | None:
        return self._store.get_proposal(proposal_id)

    def get_memory(self, memory_id: str) -> Memory | None:
        return self._store.get_memory(memory_id)

    def uses(self, memory_id: str) -> int:
        return self._store.uses(memory_id)

    def visible(self, actor: str, scope: str) -> bool:
        """Whether `actor` may see notes of `scope` (team notes: members only)."""
        return self.teams.visible(actor, scope)

    def _readable(self, scopes: tuple[str, ...]) -> list[Memory]:
        found = self._store.memories(scopes)
        return [m for m in found if self.teams.readable(m.scope, m.classification)]

    def _may_decide(self, actor: str, scope: str, resource: str) -> None:
        # One's own personal notes change only one's own tasks: proposing rights decide them
        # (else a member's would wait forever); everything else needs approving rights (5.22.3).
        own = scope.startswith(PERSON_PREFIX)
        self.authorize(actor, "memory:propose" if own else "memory:approve", resource)

    def _team(self, actor: str, draft: MemoryDraft) -> None:
        self.teams.access(actor, draft.scope, draft.classification)

    def _proposal(self, proposal_id: str) -> MemoryProposal:
        proposal = self._store.get_proposal(proposal_id)
        if proposal is None:
            raise MemoryRefused("not_found", f"Unknown memory proposal: {proposal_id}")
        return proposal

    def _memory(self, memory_id: str) -> Memory:
        memory = self._store.get_memory(memory_id)
        if memory is None:
            raise MemoryRefused("not_found", f"Unknown memory: {memory_id}")
        return memory
