"""Task Contract: the validated, immutable description of one task (agent.md 4.1)."""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from taw_py.domain.actions import Autonomy
from taw_py.domain.attachments import MAX_ATTACHMENTS, Attachment
from taw_py.domain.checks import OutputChecks
from taw_py.domain.skills import Mode

ExecutionMode = Literal["completion", "bounded"]


class Budget(BaseModel):
    """Limits for a run. `completion` only enforces token limits per call."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    execution_mode: ExecutionMode = "completion"
    max_model_calls: int = Field(default=40, ge=1, le=1_000)
    max_tool_calls: int = Field(default=80, ge=0, le=10_000)
    max_uncached_input_tokens: int = Field(default=998_000, ge=1)
    max_output_tokens: int = Field(default=4_000, ge=1)


# Earlier turns of a conversation travel as question/answer text only, never as tool
# results, so a follow-up costs little and stays a cacheable prefix (agent.md 5.5).
MAX_TURNS = 8
# Past the limit the oldest turns go several at a time, not one per question: dropping one
# would change the start of every later request, and a provider's prefix cache would miss.
TURNS_AFTER_TRIM = 4
MAX_ANSWER_CHARS = 6_000
# Memory, skills and attached text sent with a question are replayed with it in follow-ups,
# so the replay matches what the provider cached; larger notes are left out (agent.md 5.14).
MAX_REPLAYED_NOTES = 6_000


class Turn(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    question: str = Field(min_length=1, max_length=32_768)
    answer: str = Field(max_length=MAX_ANSWER_CHARS + 100)
    notes: str = Field(default="", max_length=MAX_REPLAYED_NOTES)


class TaskContract(BaseModel):
    """What the run must achieve and what it may touch."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    objective: str = Field(min_length=1, max_length=32_768)
    success_criteria: tuple[str, ...] = ("Answer the request with verifiable evidence.",)
    workspace_root: str | None = None
    budget: Budget = Budget()
    history: tuple[Turn, ...] = Field(default=(), max_length=MAX_TURNS)
    # What the task may do to workspace files: nothing, propose, or also create new
    # files without asking (agent.md 5.6).
    autonomy: Autonomy = "observe"
    # Recall approved notes at the start and let the task propose new ones (agent.md 5.7).
    memory: bool = False
    # The model the person picked; None lets the router choose (agent.md 5.8).
    model: str | None = Field(default=None, max_length=200)
    # Start with the skills that fit the request and let the task propose new ones (agent.md 5.10).
    skills: bool = False
    # work / research / docs: the matching pack always comes along (agent.md 5.10).
    mode: Mode = "general"
    # Exact conditions the final answer must meet; checked before the run finishes (agent.md 5.11).
    output_checks: OutputChecks | None = None
    # Send an answer with certainly wrong citations back once for correction (agent.md 5.11).
    check_citations: bool = False
    # Files handed to this task directly, by content hash (agent.md 5.12).
    attachments: tuple[Attachment, ...] = Field(default=(), max_length=MAX_ATTACHMENTS)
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
    }
    if success_criteria:
        fields["success_criteria"] = success_criteria
    draft = TaskContract.model_validate(fields)
    return draft.model_copy(update={"content_hash": _digest(draft)})


def _digest(draft: TaskContract) -> str:
    """Fields left at their defaults hash as they did before they existed, so stored runs
    still verify."""
    payload = draft.model_dump(exclude={"content_hash"})
    if draft.autonomy == "observe":  # read-only contracts hash as they did before 5.6
        del payload["autonomy"]
    if not draft.memory:  # and contracts without memory as they did before 5.7
        del payload["memory"]
    if draft.model is None:  # and contracts that leave the model to the router, before 5.8
        del payload["model"]
    if payload["mode"] == "general":  # and before 5.10-5.12, when the newer fields are unused
        del payload["mode"]
    for name in ("skills", "output_checks", "check_citations", "attachments"):
        if not payload[name]:
            del payload[name]
    for turn in payload["history"]:  # turns without replayed notes hash as before 5.14
        if not turn["notes"]:
            del turn["notes"]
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
    )


def next_history(contract: TaskContract, answer: str, notes: str = "") -> tuple[Turn, ...]:
    """The history a follow-up to `contract` carries: its turns plus this one.

    `notes` is what rode with the question (memory, skills, attached text) when it was sent.
    """
    if len(answer) > MAX_ANSWER_CHARS:
        answer = answer[:MAX_ANSWER_CHARS] + "\n[... answer shortened]"
    kept = notes if len(notes) <= MAX_REPLAYED_NOTES else ""
    turn = Turn(question=contract.objective, answer=answer or "(no answer)", notes=kept)
    turns = (*contract.history, turn)
    return turns if len(turns) <= MAX_TURNS else turns[-TURNS_AFTER_TRIM:]
