"""The skill tool: propose a reusable how-to for the person's review (design.md 5.10).

Proposing changes nothing a task can see; only the person's approval does. There
is no tool to approve, revoke or switch packs.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from taw.domain.skills import MAX_INSTRUCTIONS_CHARS, NAME, SkillDraft, SkillRefused
from taw.domain.tools import ToolFailure, ToolManifest
from taw.tools.catalog import RegisteredTool, ToolCatalog, ToolContext

PROPOSE_SKILL = "propose_skill"
PROPOSER = "agent"


class ProposeSkillInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=NAME, description="kebab-case; reuse a name to revise that skill")
    title: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=300, description="When to use it")
    instructions: str = Field(min_length=1, max_length=MAX_INSTRUCTIONS_CHARS)
    keywords: list[str] = Field(default=[], max_length=12, description="Words in requests it fits")
    reason: str = Field(min_length=1, max_length=500, description="The correction or request")


def _propose(args: ProposeSkillInput, context: ToolContext) -> Any:
    if context.skills is None:
        raise ToolFailure("This task cannot propose skills")
    words = tuple(word.strip()[:40] for word in args.keywords if word.strip())
    draft = SkillDraft(
        name=args.name,
        title=args.title,
        description=args.description,
        instructions=args.instructions,
        keywords=words,
        reason=args.reason,
        task_id=context.task_id,
    )
    try:
        proposal = context.skills.propose(draft, PROPOSER)
    except SkillRefused as error:
        raise ToolFailure(str(error)) from error
    note = "Filed for the user's review. It is not in effect until they approve."
    return {
        "proposal_id": proposal.id,
        "status": proposal.status,
        "name": args.name,
        "replaces_version": proposal.replaces,
        "note": note,
    }


_DESCRIPTION = (
    "Suggest a reusable multi-step way of doing a kind of task, when the user asks you to keep "
    "a workflow or corrects how you did one. Short preferences belong in propose_memory. "
    "The user reviews it; it is not in effect yet."
)


def register_skill_tools(catalog: ToolCatalog) -> None:
    catalog.register(
        RegisteredTool(
            ToolManifest(
                name=PROPOSE_SKILL,
                description=_DESCRIPTION,
                side_effect="local_write",
                idempotent=False,
            ),
            ProposeSkillInput,
            _propose,
        )
    )
