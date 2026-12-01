"""What callers hand the action service (design.md 5.6): a proposal, a call, an approval."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from taw.domain.actions import Autonomy


@dataclass(frozen=True)
class Proposal:
    workspace_root: str
    path: str
    content: str
    autonomy: Autonomy
    task_id: str | None = None


@dataclass(frozen=True)
class CallProposal:
    """One model call to a tool that writes outside the workspace (design.md 5.3).

    `call_id` keeps two identical calls of one task apart: each needs its own approval.
    `workspace_root` is the task's, or "" for a task without one.
    """

    tool: str
    arguments: dict[str, Any]
    autonomy: Autonomy
    task_id: str
    call_id: str
    workspace_root: str = ""


@dataclass(frozen=True)
class Challenge:
    """What a person's approval must send back; the nonce works once."""

    action_id: str
    proposal_hash: str
    nonce: str
