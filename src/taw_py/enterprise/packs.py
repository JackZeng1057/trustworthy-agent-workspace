"""Registering industry packs and deciding which are in force (agent.md 5.22.4).

Ported from TAW's `IndustryPackSdk.register`: format, hash, the pack's own eval
templates, `pack:register` for the person, and the organization policy. A pack
in force adds its skills to the catalog; one whose `required_permissions` the
task's creator lacks is left out of that task.
"""

from __future__ import annotations

from typing import Any, cast

from taw_py.adapters.industry_store import Entry, IndustryStore
from taw_py.domain.enterprise import Permission
from taw_py.domain.industry import IndustryPack, parse, policy_problem
from taw_py.domain.memory import MemoryRefused, check_content
from taw_py.domain.skills import Pack
from taw_py.enterprise.service import Enterprise
from taw_py.skills.builtin import BUILTIN_NAMES, PACK_IDS
from taw_py.skills.service import SkillService


class PackRefused(ValueError):
    pass


class IndustryPacks:
    def __init__(self, enterprise: Enterprise, store: IndustryStore, skills: SkillService) -> None:
        self._enterprise, self._store, self._skills = enterprise, store, skills

    def listing(self) -> list[Entry]:
        """Every file in the folder, with why it is not in force (empty when it is)."""
        taken: set[str] = set(BUILTIN_NAMES)
        found: list[Entry] = []
        for entry in self._store.entries():
            problem = entry.problem or self._problem(entry, taken)
            if not problem and entry.pack:
                taken |= {s.name for s in entry.pack.skills}
            found.append(Entry(entry.name, entry.pack, problem))
        return found

    def _problem(self, entry: Entry, taken: set[str]) -> str:
        assert entry.pack is not None
        clash = sorted(taken & {s.name for s in entry.pack.skills})
        if clash:
            return f"skill name already used: {', '.join(clash)}"
        return policy_problem(entry.pack, self._enterprise.config.policy)

    def in_force(self) -> tuple[Pack, ...]:
        return tuple(e.pack.as_pack() for e in self.listing() if e.pack and not e.problem)

    def may_use(self, pack: Pack, principal: str | None) -> bool:
        gate = self._enterprise
        return all(gate.check(principal, cast(Permission, p), f"pack:{pack.id}",
                              record=False).allowed for p in pack.required)  # fmt: skip

    def register(self, manifest: dict[str, Any], actor: str) -> IndustryPack:
        try:
            pack = parse(manifest)
            check_content("\n".join(f"{s.description}\n{s.instructions}" for s in pack.skills))
        except (ValueError, MemoryRefused) as error:
            raise PackRefused(str(error)) from error
        self._fits(pack)
        problem = policy_problem(pack, self._enterprise.config.policy)
        self._enterprise.require(actor, "pack:register", f"pack:{pack.id}", problem)
        self._store.save(pack, manifest)
        return pack

    def _fits(self, pack: IndustryPack) -> None:
        if pack.id in PACK_IDS:
            raise PackRefused(f"{pack.id} is a built-in pack")
        others = [
            e.pack for e in self.listing() if e.pack and e.pack.id != pack.id and not e.problem
        ]
        taken = set(BUILTIN_NAMES) | {s.name for s in self._skills.active()}
        taken |= {s.name for other in others for s in other.skills}
        clash = sorted(taken & {s.name for s in pack.skills})
        if clash:
            raise PackRefused(f"skill name already used: {', '.join(clash)}")
        now = next((e.pack for e in self._store.entries() if e.pack and e.pack.id == pack.id), None)
        if now and now.version_key() >= pack.version_key():
            raise PackRefused(
                f"{pack.id} {now.version} is registered; raise the version to replace it"
            )

    def remove(self, pack_id: str, actor: str) -> bool:
        self._enterprise.require(actor, "pack:register", f"pack:{pack_id}")
        return self._store.remove(pack_id)
