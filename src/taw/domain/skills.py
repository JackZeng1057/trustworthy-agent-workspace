"""Skills: short how-to guides a task starts with, and the review new ones pass (design.md 5.10).

Ported from TAW's Capability Pack and Skill PR. Three sources feed one catalog:
built-in packs (shipped with the code, each can be switched off), skills the
person approved (a proposal only takes effect when its exact text is approved),
and SKILL.md files in the workspace. A task gets at most a few of them, picked
by how well they match its request, within a fixed character budget.
"""

from __future__ import annotations

import hashlib
import json
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from taw.domain.memory import terms

SkillSource = Literal["builtin", "industry", "published", "project"]
Mode = Literal["general", "work", "research", "docs"]
ProposalStatus = Literal["proposed", "published", "rejected"]
SkillStatus = Literal["active", "superseded", "revoked"]

NAME = r"^[a-z0-9][a-z0-9-]{1,47}$"
MAX_SKILLS = 3
# What one task may carry of skills: about 750 estimated tokens.
SKILL_BUDGET_CHARS = 3_000
MAX_INSTRUCTIONS_CHARS = 2_000
MIN_RELEVANCE = 0.2
MIN_KEYWORD_HITS = 2  # for built-in skills: a lone broad word is too weak a signal (`match`)
# A shortened skill is only worth sending when this much of it still fits.
MIN_SHORTENED_CHARS = 200
_SOURCE_ORDER = {"project": 0, "published": 1, "industry": 2, "builtin": 3}

# Mode -> the built-in pack whose skills always come along (TAW's /work, /research, /docs).
MODE_PACK: dict[Mode, str] = {"work": "software", "research": "research", "docs": "content"}
MODE_LINES: dict[Mode, str] = {
    "work": "Mode work: inspect the relevant files before proposing edits and produce a concrete "
    "result through the governed file tools.",
    "research": "Mode research: cross-check claims across sources, separate fact from inference, "
    "cite every source and state what stays uncertain.",
    "docs": "Mode docs: read the source material first, then write a structured document for "
    "its audience; save requested files through the governed file tools.",
}


class SkillRefused(Exception):
    """A refused step. `code`: invalid, approval, transition, not_found."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class Skill(BaseModel):
    """One how-to as a task sees it, whatever its source."""

    model_config = ConfigDict(frozen=True)

    name: str
    title: str
    description: str
    instructions: str
    keywords: tuple[str, ...] = ()
    source: SkillSource
    # The built-in or industry pack it belongs to; None for the other sources.
    pack: str | None = None
    # Where it came from: the SKILL.md path, or "v<version>" for an approved skill.
    origin: str = ""


class Pack(BaseModel):
    """A capability pack: rules of thumb plus the skills that apply them.

    Built in, or an industry pack an organization registered (design.md 5.22.4).
    """

    model_config = ConfigDict(frozen=True)

    id: str
    title: str
    description: str
    skills: tuple[Skill, ...]
    industry: str | None = None
    version: str | None = None
    # Permissions a task's creator must all hold before its skills are offered.
    required: tuple[str, ...] = ()


class SkillDraft(BaseModel):
    """A skill someone wants added or changed, before anyone decided (TAW's Skill PR)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(pattern=NAME)
    title: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=300)
    instructions: str = Field(min_length=1, max_length=MAX_INSTRUCTIONS_CHARS)
    keywords: tuple[str, ...] = Field(default=(), max_length=12)
    # Why: the failure or the person's request that prompted it.
    reason: str = Field(min_length=1, max_length=500)
    task_id: str | None = None


class SkillProposal(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    draft: SkillDraft
    proposal_hash: str
    status: ProposalStatus
    proposed_by: str
    # The active version this would replace when proposed; approval refuses if it moved.
    replaces: int | None = None
    decided_by: str | None = None
    created: float
    decided: float | None = None
    version: int | None = None


class PublishedSkill(BaseModel):
    """One approved version of a skill; older versions stay for rollback."""

    model_config = ConfigDict(frozen=True)

    name: str
    version: int
    title: str
    description: str
    instructions: str
    keywords: tuple[str, ...]
    status: SkillStatus
    content_hash: str
    proposal_id: str
    approved_by: str
    created: float

    def as_skill(self) -> Skill:
        return Skill(
            name=self.name,
            title=self.title,
            description=self.description,
            instructions=self.instructions,
            keywords=self.keywords,
            source="published",
            origin=f"v{self.version}",
        )


class Selection(BaseModel):
    """What a task starts with, and what had to be shortened to fit."""

    model_config = ConfigDict(frozen=True)

    skills: tuple[Skill, ...] = ()
    shortened: tuple[str, ...] = ()
    mode: Mode = "general"


class SkillStore(Protocol):
    def save_proposal(self, proposal: SkillProposal) -> None: ...

    def get_proposal(self, proposal_id: str) -> SkillProposal | None: ...

    def proposals(
        self, *, task_id: str | None = None, status: str | None = None, limit: int = 100
    ) -> list[SkillProposal]: ...

    def save_skill(self, skill: PublishedSkill) -> None: ...

    def versions(self, name: str | None = None) -> list[PublishedSkill]: ...

    def pack_switches(self) -> dict[str, bool]: ...

    def set_pack(self, pack: str, enabled: bool, at: float) -> None: ...


def draft_hash(draft: SkillDraft) -> str:
    """What an approval is bound to: everything the person read, except the task it came from."""
    shape = draft.model_dump(exclude={"task_id"})
    return hashlib.sha256(
        json.dumps(shape, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def match(skill: Skill, objective: str) -> float:
    """Keyword hits, plus how much of the request its description covers; 0 when unrelated.

    A built-in skill needs two keywords: its list is long and broad, and broad words sit
    inside unrelated ones ("数据" in "数据库", "校验" in "校验码"). A skill picked by mistake costs
    tokens and steers the work (2026-11-13: one hit put data-validation on 10 of 15 eval
    questions; design.md 9.38). A skill a person approved, an industry pack's or a project's own
    has a few chosen words: one is enough. Naming the skill always counts.
    """
    folded = objective.casefold()
    hits = sum(1 for word in skill.keywords if word and word.casefold() in folded)
    if skill.name.casefold() in folded:
        hits += MIN_KEYWORD_HITS
    needed = MIN_KEYWORD_HITS if skill.source == "builtin" else 1
    query = terms(objective)
    covered = terms(f"{skill.title} {skill.description}")
    share = len(query & covered) / len(query) if query else 0.0
    return hits + share if hits >= needed or share >= MIN_RELEVANCE else 0.0


def select(skills: list[Skill], objective: str, mode: Mode = "general") -> Selection:
    """The best few for this request within the budget; a mode's pack always comes first."""
    pack = MODE_PACK.get(mode)
    ranked = []
    for skill in skills:
        score = match(skill, objective) + (10.0 if pack and skill.pack == pack else 0.0)
        if score > 0:
            ranked.append((score, skill))
    ranked.sort(key=lambda item: (-item[0], _SOURCE_ORDER[item[1].source], item[1].name))
    chosen: list[Skill] = []
    shortened: list[str] = []
    room = SKILL_BUDGET_CHARS
    for _score, candidate in ranked[:MAX_SKILLS]:
        skill = candidate
        if len(skill.instructions) > room:
            if room < MIN_SHORTENED_CHARS:
                break
            skill = skill.model_copy(update={"instructions": skill.instructions[:room]})
            shortened.append(skill.name)
        chosen.append(skill)
        room -= len(skill.instructions)
    return Selection(skills=tuple(chosen), shortened=tuple(shortened), mode=mode)


def render(selection: Selection) -> str:
    """The block a task's request starts with; empty when no skill and no mode apply."""
    lines: list[str] = []
    if selection.mode != "general":
        lines.append(MODE_LINES[selection.mode])
    if selection.skills:
        lines.append("[skills picked for this task: how to work, not facts; the request wins]")
    for skill in selection.skills:
        lines.append(f"## {skill.name}\n{skill.instructions}")
        if skill.name in selection.shortened:
            where = f"; full text in {skill.origin}" if skill.source == "project" else ""
            lines.append(f"(shortened to fit{where})")
    return "\n".join(lines)
