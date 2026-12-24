"""Task Contract: the validated, immutable description of one task (design.md 4.1)."""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from taw.domain.actions import Autonomy
from taw.domain.attachments import MAX_ATTACHMENTS, Attachment
from taw.domain.checks import OutputChecks
from taw.domain.skills import Mode

ExecutionMode = Literal["completion", "bounded"]
# Read-only helpers for parts of the task (design.md 5.27): never, when the model finds the
# task worth splitting, or always (the person asked for them).
HelpersMode = Literal["off", "auto", "on"]


class Budget(BaseModel):
    """Limits for a run. `completion` only enforces token limits per call."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    execution_mode: ExecutionMode = "completion"
    max_model_calls: int = Field(default=40, ge=1, le=1_000)
    max_tool_calls: int = Field(default=80, ge=0, le=10_000)
    max_uncached_input_tokens: int = Field(default=998_000, ge=1)
    max_output_tokens: int = Field(default=4_000, ge=1)
    # `bounded` only: uncached input plus output across the run (a multi-agent worker's share).
    max_total_tokens: int | None = Field(default=None, ge=1)


# Earlier turns of a conversation travel as question/answer text only, never as tool
# results, so a follow-up costs little and stays a cacheable prefix (design.md 5.5).
MAX_TURNS = 8
# Past the limit the oldest turns go several at a time, not one per question: dropping one
# would change the start of every later request, and a provider's prefix cache would miss.
TURNS_AFTER_TRIM = 4
MAX_ANSWER_CHARS = 6_000
# Turns saved 2026-11-11..12 may carry the notes sent with their question (a replay that
# was tried and withdrawn, design.md 9.19). They still load and seal; they are not sent.
MAX_REPLAYED_NOTES = 6_000
MAX_TURN_TOOLS = 200


class Turn(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    question: str = Field(min_length=1, max_length=32_768)
    answer: str = Field(max_length=MAX_ANSWER_CHARS + 100)
    notes: str = Field(default="", max_length=MAX_REPLAYED_NOTES)
    # Tools this turn called: the next one is shown them from the start (design.md 9.85).
    tools: tuple[str, ...] = Field(default=(), max_length=MAX_TURN_TOOLS)


class TaskContract(BaseModel):
    """What the run must achieve and what it may touch."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    objective: str = Field(min_length=1, max_length=32_768)
    success_criteria: tuple[str, ...] = ("Answer the request with verifiable evidence.",)
    workspace_root: str | None = None
    budget: Budget = Budget()
    history: tuple[Turn, ...] = Field(default=(), max_length=MAX_TURNS)
    # What the task may do to workspace files: nothing, propose, or also create new
    # files without asking (design.md 5.6).
    autonomy: Autonomy = "observe"
    # Recall approved notes at the start and let the task propose new ones (design.md 5.7).
    memory: bool = False
    # The model the person picked; None lets the router choose (design.md 5.8).
    model: str | None = Field(default=None, max_length=200)
    # Start with the skills that fit the request and let the task propose new ones (design.md 5.10).
    skills: bool = False
    # work / research / docs: the matching pack always comes along (design.md 5.10).
    mode: Mode = "general"
    # Exact conditions the final answer must meet; checked before the run finishes (design.md 5.11).
    output_checks: OutputChecks | None = None
    # Send an answer with certainly wrong citations back once for correction (design.md 5.11).
    check_citations: bool = False
    # Files handed to this task directly, by content hash (design.md 5.12).
    attachments: tuple[Attachment, ...] = Field(default=(), max_length=MAX_ATTACHMENTS)
    # Who created the task, as `member:<id>`, when enterprise features are on (design.md 5.22.1).
    principal: str | None = Field(default=None, max_length=200)
    # Whether the task may hand parts to helpers, and who decides (design.md 5.27).
    helpers: HelpersMode = "off"
    content_hash: str = ""


def make_contract(  # noqa: PLR0913  (one keyword per contract field)
    objective: str,
    *,
    workspace_root: str | None = None,
    budget: Budget | None = None,
    success_criteria: tuple[str, ...] | None = None,
    history: tuple[Turn, ...] = (),
    autonomy: Autonomy = "observe",
    memory: bool = False,
    model: str | None = None,
    skills: bool = False,
    mode: Mode = "general",
    output_checks: OutputChecks | None = None,
    check_citations: bool = False,
    attachments: tuple[Attachment, ...] = (),
    principal: str | None = None,
    helpers: HelpersMode = "off",
) -> TaskContract:
    """Validate input and seal the contract with a hash of its content."""
    fields: dict[str, object] = {
        "objective": objective.strip(),
        "workspace_root": workspace_root,
        "budget": budget or Budget(),
        "history": history,
        "autonomy": autonomy,
        "memory": memory,
        "model": model,
        "skills": skills,
        "mode": mode,
        "output_checks": output_checks,
        "check_citations": check_citations,
        "attachments": attachments,
        "principal": principal,
        "helpers": helpers,
    }
    if success_criteria:
        fields["success_criteria"] = success_criteria
    draft = TaskContract.model_validate(fields)
    return draft.model_copy(update={"content_hash": _digest(draft)})


# Later fields and what each holds in a contract from before it existed: file changes (5.6),
# memory (5.7), a pinned model (5.8), work modes (5.10) and helpers (5.27).
_UNUSED: dict[str, object] = {
    "autonomy": "observe",
    "memory": False,
    "model": None,
    "mode": "general",
    "helpers": "off",
}


def _digest(draft: TaskContract) -> str:
    """Fields left at their defaults hash as they did before they existed, so stored runs
    still verify."""
    payload = draft.model_dump(exclude={"content_hash"})
    for name, unused in _UNUSED.items():
        if payload[name] == unused:
            del payload[name]
    for name in ("skills", "output_checks", "check_citations", "attachments", "principal"):
        if not payload[name]:
            del payload[name]
    if payload["budget"].get("max_total_tokens") is None:  # and budgets before 9.41
        del payload["budget"]["max_total_tokens"]
    for turn in payload["history"]:  # turns without replayed notes hash as before 5.14
        if not turn["notes"]:
            del turn["notes"]
        if not turn["tools"]:  # and turns from before 9.85
            del turn["tools"]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def reseal(contract: TaskContract) -> TaskContract:
    """The same contract sealed again, to check a stored one was not altered."""
    return make_contract(
        contract.objective,
        workspace_root=contract.workspace_root,
        budget=contract.budget,
        success_criteria=contract.success_criteria,
        history=contract.history,
        autonomy=contract.autonomy,
        memory=contract.memory,
        model=contract.model,
        skills=contract.skills,
        mode=contract.mode,
        output_checks=contract.output_checks,
        check_citations=contract.check_citations,
        attachments=contract.attachments,
        principal=contract.principal,
        helpers=contract.helpers,
    )


def on_behalf_of(contract: TaskContract, principal: str | None) -> TaskContract:
    """The same contract created by `principal`, sealed again (design.md 5.22.1)."""
    if principal == contract.principal:
        return contract
    return reseal(contract.model_copy(update={"principal": principal}))


def next_history(
    contract: TaskContract, answer: str, tools: tuple[str, ...] = ()
) -> tuple[Turn, ...]:
    """The history a follow-up to `contract` carries: its turns plus this one, with the
    tools it called."""
    if len(answer) > MAX_ANSWER_CHARS:
        answer = answer[:MAX_ANSWER_CHARS] + "\n[... answer shortened]"
    called = tools[:MAX_TURN_TOOLS]
    turn = Turn(question=contract.objective, answer=answer or "(no answer)", tools=called)
    turns = (*contract.history, turn)
    return turns if len(turns) <= MAX_TURNS else turns[-TURNS_AFTER_TRIM:]
