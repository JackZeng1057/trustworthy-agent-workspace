"""The stored record of a proposed file change (design.md 5.6), built from what was proposed."""

from __future__ import annotations

import uuid
from typing import Any

from taw.actions.requests import Proposal
from taw.domain.actions import (
    ActionRecord,
    FileAction,
    PolicyDecision,
    digest,
    proposal_hash,
    text_hash,
    unified_diff,
)


def file_record(  # noqa: PLR0913  (the facts of one proposal)
    proposal: Proposal,
    root: str,
    before: str | None,
    *,
    key: str,
    decision: PolicyDecision,
    now: float,
) -> ActionRecord:
    """A new `proposed` record; `decision` is the policy's answer for this very change."""
    diff, added, removed = unified_diff(proposal.path, before, proposal.content)
    shape: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "task_id": proposal.task_id,
        "root_identity": digest(root),
        "path": proposal.path,
        "operation": "create" if before is None else "replace",
        "before_hash": text_hash(before),
        "after_hash": digest(proposal.content),
        "diff_hash": digest(diff),
        "risk": decision.risk,
        "policy_version": decision.policy_version,
        "idempotency_key": key,
    }
    action = FileAction.model_validate({
        **{k: v for k, v in shape.items() if k != "root_identity"},
        "workspace_root": root,
        "status": "proposed",
        "requires_approval": decision.effect != "allow",
        "proposal_hash": proposal_hash(shape),
        "added_lines": added,
        "removed_lines": removed,
        "created": now,
        "updated": now,
    })  # fmt: skip
    return ActionRecord(action=action, proposed_content=proposal.content,
                        before_content=before, diff=diff)  # fmt: skip
