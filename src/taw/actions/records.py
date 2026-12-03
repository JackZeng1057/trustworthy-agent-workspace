"""The stored record of a proposed file change (design.md 5.6), built from what was proposed."""

from __future__ import annotations

import uuid
from typing import Any

from taw.actions.requests import Proposal
from taw.adapters import workspace_write as disk
from taw.domain.actions import (
    ActionError,
    ActionRecord,
    AuditEntry,
    FileAction,
    PolicyDecision,
    apply_edit,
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
    action = FileAction.model_validate(
        {
            **{k: v for k, v in shape.items() if k != "root_identity"},
            "workspace_root": root,
            "status": "proposed",
            "requires_approval": decision.effect != "allow",
            "proposal_hash": proposal_hash(shape),
            "added_lines": added,
            "removed_lines": removed,
            "created": now,
            "updated": now,
        }
    )
    return ActionRecord(
        action=action, proposed_content=proposal.content, before_content=before, diff=diff
    )


def edited_text(workspace_root: str, path: str, old_text: str, new_text: str) -> str:
    """The file's text with one exact replacement applied (for `propose_file_edit`)."""
    target = disk.resolve_target(disk.workspace_dir(workspace_root), path)
    before = disk.read_optional_text(target)
    if before is None:
        raise ActionError("invalid", f"File does not exist: {path}")
    return apply_edit(before, old_text, new_text)


def typed(trail: list[AuditEntry], type_: str) -> list[AuditEntry]:
    return [entry for entry in trail if entry.type == type_]


def wrote_by_audit(trail: list[AuditEntry]) -> bool:
    """Legacy records carried write ownership only in the audit. Missing audit is ambiguous."""
    verified = typed(trail, "action.verified")
    return bool(verified) and all(entry.payload.get("written") is not False for entry in verified)
