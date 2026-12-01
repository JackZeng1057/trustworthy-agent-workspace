"""The file action service (design.md 5.6): propose, challenge, approve, commit, roll back.

Every step is checked against the stored record, not against what a caller says:
an approval must carry the proposal's hash and a one-time nonce issued for it,
a commit refuses a file that changed since the proposal, and a rollback refuses
a file that changed since the commit. The model can only propose.
"""

from __future__ import annotations

import secrets
import threading
import time
import uuid
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from taw.actions.records import file_record
from taw.actions.requests import CallProposal, Challenge, Proposal
from taw.adapters import workspace_write as disk
from taw.adapters.task_leases import TaskLease
from taw.domain.actions import (
    MAX_TEXT_BYTES,
    UNDECIDED,
    ActionError,
    ActionRecord,
    ActionStatus,
    ActionStore,
    AuditEntry,
    Operation,
    apply_edit,
    auto_safe,
    call_record,
    call_text,
    digest,
    evaluate_policy,
    text_hash,
    transition,
)
from taw.domain.enterprise import Authorize, allow_all

AUTO_ACTOR = "policy:auto"
__all__ = ["AUTO_ACTOR", "ActionService", "CallProposal", "Challenge", "Proposal"]


class ActionService:
    def __init__(self, store: ActionStore, now: Callable[[], float] = time.time) -> None:
        self._store, self._now = store, now
        self._lock = threading.RLock()
        # Asked before a person's decision counts (design.md 5.22.1); off, nobody is checked.
        self.authorize: Authorize = allow_all

    # -- reading -----------------------------------------------------------------

    def get(self, action_id: str) -> ActionRecord | None:
        return self._store.get(action_id)

    def listing(
        self, *, task_id: str | None = None, workspace_root: str | None = None, limit: int = 100
    ) -> list[ActionRecord]:
        return self._store.listing(task_id=task_id, workspace_root=workspace_root, limit=limit)

    def audit_trail(self, action_id: str) -> list[AuditEntry]:
        return self._store.audit_trail(action_id)

    def undecided(self, action_ids: list[str]) -> list[str]:
        """Those still waiting for a person."""
        records = (self._store.get(action_id) for action_id in action_ids)
        return [r.action.id for r in records if r and r.action.status in UNDECIDED]

    def edited(self, workspace_root: str, path: str, old_text: str, new_text: str) -> str:
        """The file's text with one exact replacement applied (for `propose_file_edit`)."""
        target = disk.resolve_target(disk.workspace_dir(workspace_root), path)
        before = disk.read_optional_text(target)
        if before is None:
            raise ActionError("invalid", f"File does not exist: {path}")
        return apply_edit(before, old_text, new_text)

    # -- proposing ---------------------------------------------------------------

    def propose(self, proposal: Proposal) -> ActionRecord:
        if len(proposal.content.encode()) > MAX_TEXT_BYTES:
            raise ActionError("invalid", f"Proposed text exceeds {MAX_TEXT_BYTES} bytes")
        root = disk.workspace_dir(proposal.workspace_root)
        before = disk.read_optional_text(disk.resolve_target(root, proposal.path))
        operation: Operation = "create" if before is None else "replace"
        decision = evaluate_policy(proposal.autonomy, operation, proposal.path)
        if decision.effect == "deny":
            raise ActionError("denied", decision.reason)
        if before == proposal.content:
            raise ActionError("invalid", "The file already has exactly this content")
        after_hash = digest(proposal.content)
        key = digest(f"{proposal.task_id}:{proposal.path}:{text_hash(before)}:{after_hash}")
        with self._lock:
            existing = self._store.by_key(str(root), key)
            if existing:
                return existing
            record = file_record(proposal, str(root), before, key=key, decision=decision,
                                 now=self._now())  # fmt: skip
            self._store.create(record)
            self._audit(record, "action.proposed", {"policy": decision.model_dump()})
            if decision.effect == "allow":
                record = self._decide(record, "approved", AUTO_ACTOR)
        return record

    def propose_call(self, call: CallProposal) -> ActionRecord:
        """An external tool call (design.md 5.3): recorded now, run only once approved."""
        decision = evaluate_policy(call.autonomy, "call")
        if decision.effect == "deny":
            raise ActionError("denied", decision.reason)
        text = call_text(call.arguments)
        key = digest(f"{call.task_id}:{call.call_id}:{call.tool}:{digest(text)}")
        with self._lock:
            if existing := self._store.by_key(call.workspace_root, key):
                return existing
            record = call_record(action_id=str(uuid.uuid4()), task_id=call.task_id,
                                 workspace_root=call.workspace_root, tool=call.tool, text=text,
                                 key=key, decision=decision, now=self._now())  # fmt: skip
            self._store.create(record)
            self._audit(record, "action.proposed", {"policy": decision.model_dump()})
        return record

    # -- deciding (people only) --------------------------------------------------

    def challenge(self, action_id: str) -> Challenge:
        """Issue a fresh one-time nonce for a proposal; the previous one stops working."""
        with self._lock:
            record = self._require(action_id)
            if record.action.status != "proposed":
                raise ActionError("transition", "Only a proposed action can be approved")
            nonce = secrets.token_urlsafe(24)
            self._store.update(record.model_copy(update={"nonce_hash": digest(nonce)}))
        return Challenge(action_id, record.action.proposal_hash, nonce)

    def approve(self, challenge: Challenge, actor: str) -> ActionRecord:
        self.authorize(actor, "executor:execute", f"action:{challenge.action_id}")
        with self._lock:
            record = self._require(challenge.action_id)
            if record.action.status != "proposed":
                raise ActionError("transition", f"Cannot approve from {record.action.status}")
            bound = (
                record.nonce_hash is not None
                and secrets.compare_digest(record.nonce_hash, digest(challenge.nonce))
                and secrets.compare_digest(record.action.proposal_hash, challenge.proposal_hash)
            )
            if not bound:
                raise ActionError("approval", "Approval is not bound to this proposal and nonce")
            return self._decide(record, "approved", actor)

    def reject(self, action_id: str, actor: str) -> ActionRecord:
        self.authorize(actor, "executor:execute", f"action:{action_id}")
        with self._lock:
            record = self._require(action_id)
            if record.action.status == "rejected":
                return record
            return self._decide(record, "rejected", actor)

    def _decide(self, record: ActionRecord, to: ActionStatus, actor: str) -> ActionRecord:
        action = transition(record.action, to, self._now())
        updated = record.model_copy(
            update={"action": action, "nonce_hash": None, "decided_by": actor}
        )
        self._store.update(updated)
        self._audit(updated, f"action.{to}", {"actor": actor})
        return updated

    def commit(self, action_id: str, *, lease: TaskLease | None = None) -> ActionRecord:
        """Write an approved change and read it back; safe to call again after a crash."""
        with self._lock:
            if lease is not None:
                lease.check()
            record = self._require(action_id)
            action = record.action
            if action.status == "verified":
                return record
            if action.operation == "call":  # runs through its tool (harness/call_step.py)
                raise ActionError("transition", "An external call is run, not committed")
            if action.status != "approved":
                raise ActionError("transition", f"Cannot commit from {action.status}")
            if record.decided_by == AUTO_ACTOR and not auto_safe(action.path):  # approved by v1
                self._move(record, "stale", {"reason": "auto-approval no longer allowed"})
                raise ActionError("stale", "A person must approve this file now; propose it again")
            target = disk.resolve_target(disk.workspace_dir(action.workspace_root), action.path)
            current = text_hash(disk.read_optional_text(target))
            if lease is not None:
                lease.check()
            if current not in (action.before_hash, action.after_hash):
                self._move(record, "stale", {"expected": action.before_hash, "actual": current})
                raise ActionError("stale", "The file changed after the proposal; propose again")
            if current == action.after_hash:
                # Matching contents do not establish who wrote them after an interruption.
                done = {"verification_hash": current, "written": False}
                return self._move(record, "verified", done)
            return self._apply(record, target, lease)

    def _apply(self, record: ActionRecord, target: Path, lease: TaskLease | None) -> ActionRecord:
        try:
            guard = lease.protect if lease is not None else nullcontext
            disk.atomic_write_text(target, record.proposed_content, replace_guard=guard)
            verification = text_hash(disk.read_optional_text(target))
        except OSError as error:
            if lease is not None:
                lease.check()
            self._move(record, "failed", {"error": str(error)[:500]})
            raise ActionError("failed", f"Write failed: {error}") from error
        if lease is not None:
            lease.check()
        expected = record.action.after_hash
        if verification != expected:
            self._move(record, "failed", {"expected": expected, "read": verification})
            raise ActionError("failed", "The written file did not match the proposal")
        return self._move(record, "verified", {"verification_hash": verification, "written": True})

    def rollback(self, action_id: str, actor: str) -> ActionRecord:
        """Put the earlier content back, only while the file is still what the commit wrote."""
        self.authorize(actor, "executor:execute", f"action:{action_id}")
        with self._lock:
            record = self._require(action_id)
            action = record.action
            if action.status == "rolled_back":
                return record
            if action.operation == "call":
                raise ActionError("transition", "An external call cannot be undone")
            if action.status != "verified":
                raise ActionError("transition", f"Cannot roll back from {action.status}")
            if not self._can_undo(record):
                raise ActionError(
                    "stale", "TAW did not write this file or cannot verify who wrote it"
                )
            root = disk.workspace_dir(action.workspace_root)
            target = disk.resolve_target(root, action.path, undoing=True)
            if text_hash(disk.read_optional_text(target)) != action.after_hash:
                raise ActionError("stale", "The file changed after it was applied; not rolled back")
            if record.before_content is None:
                target.unlink()
            else:
                disk.atomic_write_text(target, record.before_content)
            if text_hash(disk.read_optional_text(target)) != action.before_hash:
                raise ActionError("failed", "Rollback did not restore the earlier content")
            return self._move(record, "rolled_back", {"actor": actor})

    def _can_undo(self, record: ActionRecord) -> bool:
        if record.written is not None:
            return record.written
        # Legacy records carried write ownership only in the audit. Missing audit is ambiguous.
        verified = _typed(self._store.audit_trail(record.action.id), "action.verified")
        return bool(verified) and all(
            entry.payload.get("written") is not False for entry in verified
        )

    def start_call(self, action_id: str) -> ActionRecord:
        """Mark an approved call as running, once; found already started, a crash cut it."""
        with self._lock:
            record = self._require(action_id)
            if record.action.status != "approved":
                return record
            if _typed(self._store.audit_trail(action_id), "action.call_started"):
                return self._move(record, "failed", {"error": "interrupted; it may have run"})
            self._audit(record, "action.call_started", {})
            return record

    def finish_call(self, action_id: str, error: str = "") -> ActionRecord:
        """Record how a started call ended: `verified` means the tool reported success."""
        with self._lock:
            record = self._require(action_id)
            if error:
                return self._move(record, "failed", {"error": error[:500]})
            return self._move(record, "verified", {"verification_hash": record.action.after_hash})

    # -- shared ------------------------------------------------------------------

    def _move(
        self, record: ActionRecord, to: ActionStatus, details: dict[str, Any]
    ) -> ActionRecord:
        update: dict[str, Any] = {"action": transition(record.action, to, self._now())}
        if to == "verified":
            update["verification_hash"] = details["verification_hash"]
            update["written"] = details.get("written")
        updated = record.model_copy(update=update)
        self._store.update(updated)
        self._audit(updated, f"action.{to}", details)
        return updated

    def _require(self, action_id: str) -> ActionRecord:
        record = self._store.get(action_id)
        if record is None:
            raise ActionError("invalid", f"Unknown action: {action_id}")
        return record

    def _audit(self, record: ActionRecord, type_: str, payload: dict[str, Any]) -> None:
        action = record.action
        facts = {"path": action.path, "operation": action.operation,
                 "proposal_hash": action.proposal_hash, "status": action.status}  # fmt: skip
        self._store.audit(action.id, type_, self._now(), {**facts, **payload})


def _typed(trail: list[AuditEntry], type_: str) -> list[AuditEntry]:
    return [entry for entry in trail if entry.type == type_]
