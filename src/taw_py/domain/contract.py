"""Task Contract: the validated, immutable description of one task (agent.md 4.1)."""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ExecutionMode = Literal["completion", "bounded"]


class Budget(BaseModel):
    """Limits for a run. `completion` only enforces token limits per call."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    execution_mode: ExecutionMode = "completion"
    max_model_calls: int = Field(default=40, ge=1, le=1_000)
    max_tool_calls: int = Field(default=80, ge=0, le=10_000)
    max_uncached_input_tokens: int = Field(default=998_000, ge=1)
    max_output_tokens: int = Field(default=4_000, ge=1)


class TaskContract(BaseModel):
    """What the run must achieve and what it may touch."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    objective: str = Field(min_length=1, max_length=32_768)
    success_criteria: tuple[str, ...] = ("Answer the request with verifiable evidence.",)
    workspace_root: str | None = None
    budget: Budget = Budget()
    content_hash: str = ""


def make_contract(
    objective: str,
    *,
    workspace_root: str | None = None,
    budget: Budget | None = None,
    success_criteria: tuple[str, ...] | None = None,
) -> TaskContract:
    """Validate input and seal the contract with a hash of its content."""
    fields: dict[str, object] = {
        "objective": objective.strip(),
        "workspace_root": workspace_root,
        "budget": budget or Budget(),
    }
    if success_criteria:
        fields["success_criteria"] = success_criteria
    draft = TaskContract.model_validate(fields)
    payload = draft.model_dump(exclude={"content_hash"})
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return draft.model_copy(update={"content_hash": digest})
