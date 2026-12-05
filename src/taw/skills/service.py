"""The skill service (design.md 5.10): catalog, selection, and the review a new skill goes through.

A proposal changes nothing a task can see. Only an approval that carries the
proposal's hash publishes it, and only while the version it would replace is
still the active one. Revoking the active version brings the previous one back.
The model can propose; it has no way to approve, revoke or switch packs.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable

from taw.domain.enterprise import Authorize, allow_all
from taw.domain.memory import MemoryRefused, check_content
from taw.domain.skills import (
    Mode,
    Pack,
    PublishedSkill,
    Selection,
    Skill,
    SkillDraft,
    SkillProposal,
    SkillRefused,
    SkillStore,
    draft_hash,
    select,
)
from taw.skills.builtin import BUILTIN_NAMES, PACK_IDS
from taw.skills.builtin import packs as builtin_packs
from taw.skills.project import project_skills

USER_ACTOR = "user"


class SkillService:
    def __init__(self, store: SkillStore, now: Callable[[], float] = time.time) -> None:
        self._store, self._now = store, now
        self._lock = threading.RLock()
        # Asked before a person's decision counts, and which built-in packs the organization
        # lets tasks see (design.md 5.22.1); off, nobody is checked and every pack may be used.
        self.authorize: Authorize = allow_all
        self.pack_allowed: Callable[[str], bool] = lambda _pack_id: True
        # Industry packs in force, and whether a task's creator may use a pack (5.22.4).
        self.extra_packs: Callable[[], tuple[Pack, ...]] = tuple
        self.may_use: Callable[[Pack, str | None], bool] = lambda _pack, _principal: True

    # -- what tasks see ----------------------------------------------------------

    def packs(self) -> list[tuple[Pack, bool]]:
        switches = self._store.pack_switches()
        return [
            (pack, switches.get(pack.id, True) and self.pack_allowed(pack.id))
            for pack in (*builtin_packs(), *self.extra_packs())
        ]

    def catalog(self, workspace_root: str | None, principal: str | None = None) -> list[Skill]:
        """Skills of the enabled packs, the active approved ones, and the workspace's own."""
        packed = [
            skill
            for pack, on in self.packs()
            if on and self.may_use(pack, principal)
            for skill in pack.skills
        ]
        return [*packed, *(s.as_skill() for s in self.active()), *project_skills(workspace_root)]

    def select(
        self, workspace_root: str | None, objective: str, mode: Mode, principal: str | None = None
    ) -> Selection:
        return select(self.catalog(workspace_root, principal), objective, mode)

    def active(self) -> list[PublishedSkill]:
        return [s for s in self._store.versions() if s.status == "active"]

    def versions(self, name: str | None = None) -> list[PublishedSkill]:
        return self._store.versions(name)

    def proposals(
        self, *, task_id: str | None = None, status: str | None = None, limit: int = 100
    ) -> list[SkillProposal]:
        return self._store.proposals(task_id=task_id, status=status, limit=limit)

    def get_proposal(self, proposal_id: str) -> SkillProposal | None:
        return self._store.get_proposal(proposal_id)

    # -- proposing ---------------------------------------------------------------

    def propose(self, draft: SkillDraft, proposed_by: str) -> SkillProposal:
        """File a skill for review. The same pending draft is returned, not filed twice."""
        if draft.name in BUILTIN_NAMES:
            raise SkillRefused("invalid", f"{draft.name} is a built-in skill; pick another name")
        try:
            check_content(f"{draft.instructions}\n{draft.description}")
        except MemoryRefused as error:
            raise SkillRefused("invalid", str(error)) from error
        digest = draft_hash(draft)
        with self._lock:
            current = self._current(draft.name)
            if current and current.content_hash == digest:
                raise SkillRefused("invalid", "This exact skill is already in effect")
            for pending in self._store.proposals(status="proposed", limit=500):
                if pending.proposal_hash == digest:
                    return pending
            proposal = SkillProposal(
                id=str(uuid.uuid4()),
                draft=draft,
                proposal_hash=digest,
                status="proposed",
                proposed_by=proposed_by,
                replaces=current.version if current else None,
                created=self._now(),
            )
            self._store.save_proposal(proposal)
        return proposal

    def write(self, draft: SkillDraft, actor: str = USER_ACTOR) -> PublishedSkill:
        """A skill the person wrote themself: proposed and approved in one step."""
        self.authorize(actor, "pack:register", f"skill:{draft.name}")
        proposal = self.propose(draft, actor)
        return self._publish(proposal.id, proposal.proposal_hash, actor)

    # -- deciding (people only) --------------------------------------------------

    def approve(self, proposal_id: str, proposal_hash: str, actor: str) -> PublishedSkill:
        """Publish exactly the text that was shown, over exactly the version that was shown."""
        self.authorize(actor, "pack:register", f"skill-proposal:{proposal_id}")
        return self._publish(proposal_id, proposal_hash, actor)

    def _publish(self, proposal_id: str, proposal_hash: str, actor: str) -> PublishedSkill:
        with self._lock:
            proposal = self._proposal(proposal_id)
            if proposal.status == "published" and proposal.version:
                return self._version(proposal.draft.name, proposal.version)
            if proposal.status != "proposed":
                raise SkillRefused("transition", f"Cannot approve from {proposal.status}")
            if proposal_hash != proposal.proposal_hash:
                raise SkillRefused("approval", "Approval does not match this proposal's text")
            draft, now = proposal.draft, self._now()
            current = self._current(draft.name)
            if (current.version if current else None) != proposal.replaces:
                raise SkillRefused("transition", "The skill changed since this was proposed")
            if current:
                self._store.save_skill(current.model_copy(update={"status": "superseded"}))
            known = self._store.versions(draft.name)
            skill = PublishedSkill(
                name=draft.name,
                version=(known[0].version + 1) if known else 1,
                title=draft.title,
                description=draft.description,
                instructions=draft.instructions,
                keywords=draft.keywords,
                status="active",
                content_hash=proposal.proposal_hash,
                proposal_id=proposal.id,
                approved_by=actor,
                created=now,
            )
            self._store.save_skill(skill)
            self._store.save_proposal(
                proposal.model_copy(
                    update={
                        "status": "published",
                        "decided_by": actor,
                        "decided": now,
                        "version": skill.version,
                    }
                )
            )
        return skill

    def reject(self, proposal_id: str, actor: str) -> SkillProposal:
        self.authorize(actor, "pack:register", f"skill-proposal:{proposal_id}")
        with self._lock:
            proposal = self._proposal(proposal_id)
            if proposal.status == "rejected":
                return proposal
            if proposal.status != "proposed":
                raise SkillRefused("transition", f"Cannot reject from {proposal.status}")
            rejected = proposal.model_copy(
                update={"status": "rejected", "decided_by": actor, "decided": self._now()}
            )
            self._store.save_proposal(rejected)
        return rejected

    def revoke(self, name: str, actor: str = USER_ACTOR) -> PublishedSkill | None:
        """Retire the active version; the newest earlier one becomes active again (rollback).

        Returns the version now in effect, or None when the skill is gone entirely.
        """
        self.authorize(actor, "pack:register", f"skill:{name}")
        with self._lock:
            current = self._current(name)
            if current is None:
                raise SkillRefused("not_found", f"No active skill named {name}")
            self._store.save_skill(current.model_copy(update={"status": "revoked"}))
            earlier = [s for s in self._store.versions(name) if s.status == "superseded"]
            if not earlier:
                return None
            restored = earlier[0].model_copy(update={"status": "active"})
            self._store.save_skill(restored)
        return restored

    def set_pack(self, pack_id: str, enabled: bool, actor: str = USER_ACTOR) -> None:
        if pack_id not in PACK_IDS and pack_id not in {p.id for p in self.extra_packs()}:
            raise SkillRefused("not_found", f"No pack named {pack_id}")
        self.authorize(actor, "pack:register", f"pack:{pack_id}")
        if enabled and not self.pack_allowed(pack_id):
            raise SkillRefused("invalid", f"The organization policy does not allow {pack_id}")
        self._store.set_pack(pack_id, enabled, self._now())

    def _current(self, name: str) -> PublishedSkill | None:
        return next((s for s in self._store.versions(name) if s.status == "active"), None)

    def _version(self, name: str, version: int) -> PublishedSkill:
        found = next((s for s in self._store.versions(name) if s.version == version), None)
        if found is None:
            raise SkillRefused("not_found", f"Unknown skill version: {name} v{version}")
        return found

    def _proposal(self, proposal_id: str) -> SkillProposal:
        proposal = self._store.get_proposal(proposal_id)
        if proposal is None:
            raise SkillRefused("not_found", f"Unknown skill proposal: {proposal_id}")
        return proposal
