"""Work capsules: a finished task, packed to check, move and run again (design.md 5.18).

Ported from TAW's Work Capsule, which has the schema and hash check but no way
for a person to use it. A capsule holds the task's sealed contract, how it
ended, and what it rested on: the workspace files it read (with their hashes
when packed), the tools it used, the notes and skills it was given. It holds
no keys, no tool output and no file contents beyond the answer itself. The
whole capsule is sealed with a hash; a changed capsule is refused.

The same contract can then run on another model, read-only, and the two runs
are compared side by side: how each ended and what each cost.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from taw.domain.contract import TaskContract, reseal
from taw.domain.events import Event

# Kept from when the project was called TAW-Py, so capsules written then still verify.
FORMAT = "taw-py.work-capsule/1"
ANSWER_CHARS = 20_000
READS = frozenset({"read_workspace_file", "count_lines"})
FileHash = Callable[[str], str | None]


class CapsuleRefused(Exception):
    """The capsule is damaged or altered, or cannot run here; the message says why."""


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FileRead(_Frozen):
    path: str
    # SHA-256 of the file when the capsule was packed; None if it was gone by then.
    sha256: str | None


class Outcome(_Frozen):
    status: str
    error: str = ""
    model: str = ""
    answer: str = Field(default="", max_length=ANSWER_CHARS)
    answer_truncated: bool = False
    counters: dict[str, int] = {}
    duration_s: float = 0.0
    # Output-check failures on the last check, when the contract had checks.
    check_failures: tuple[str, ...] = ()


class Evidence(_Frozen):
    files_read: tuple[FileRead, ...] = ()
    tools_used: dict[str, int] = {}
    memory_ids: tuple[str, ...] = ()
    skills: tuple[str, ...] = ()
    actions: tuple[dict[str, str], ...] = ()


class WorkCapsule(_Frozen):
    format: Literal["taw-py.work-capsule/1"] = "taw-py.work-capsule/1"
    task_id: str
    contract: TaskContract
    outcome: Outcome
    evidence: Evidence
    content_hash: str = ""


def _digest(capsule: WorkCapsule) -> str:
    body = capsule.model_dump(mode="json", exclude={"content_hash"})
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def sealed(capsule: WorkCapsule) -> WorkCapsule:
    return capsule.model_copy(update={"content_hash": _digest(capsule)})


def verified(raw: str | bytes | dict[str, Any]) -> WorkCapsule:
    """Parse a capsule and check both seals: the capsule's and its contract's."""
    try:
        capsule = (
            WorkCapsule.model_validate(raw)
            if isinstance(raw, dict)
            else WorkCapsule.model_validate_json(raw)
        )
    except ValueError as error:
        raise CapsuleRefused(f"Not a work capsule: {str(error)[:300]}") from error
    if capsule.content_hash != _digest(capsule):
        raise CapsuleRefused("Capsule was changed after it was packed (hash mismatch)")
    if reseal(capsule.contract).content_hash != capsule.contract.content_hash:
        raise CapsuleRefused("Capsule's task contract was changed (hash mismatch)")
    return capsule


def outcome_of(events: list[Event], answer: str | None) -> Outcome:
    started = next((e for e in events if e.type == "run.started"), None)
    ends = {"run.completed", "run.failed", "budget.exceeded"}
    last = next((e for e in reversed(events) if e.type in ends), None)
    model = next(
        (str(e.payload.get("model", "")) for e in reversed(events) if e.type == "model.requested"),
        "",
    )
    checked = [e for e in events if e.type == "answer.checked"]
    text = answer or ""
    return Outcome(
        status=str(last.payload.get("status", "failed")) if last else "unfinished",
        error=str(last.payload.get("error", "")) if last else "",
        model=model,
        answer=text[:ANSWER_CHARS],
        answer_truncated=len(text) > ANSWER_CHARS,
        counters=dict(last.payload.get("counters", {})) if last else {},
        duration_s=round(last.at - started.at, 3) if last and started and started.at else 0.0,
        check_failures=tuple(checked[-1].payload.get("output_failures", [])) if checked else (),
    )


def evidence_of(events: list[Event], file_hash: FileHash) -> Evidence:
    calls = [e.payload for e in events if e.type == "tool.called"]
    failed = {
        e.payload.get("tool_call_id")
        for e in events
        if e.type == "tool.completed" and e.payload.get("failed")
    }
    # A read that failed showed nothing: it is no evidence of what the answer rests on.
    paths = sorted(
        {
            str(c["input"]["path"])
            for c in calls
            if c.get("name") in READS
            and "path" in c.get("input", {})
            and c.get("tool_call_id") not in failed
        }
    )
    recalled = next((e.payload for e in events if e.type == "memory.recalled"), {})
    selected = next((e.payload for e in events if e.type == "skill.selected"), {})
    actions = tuple(
        {"path": str(e.payload.get("path", "")), "status": str(e.payload.get("status"))}
        for e in events
        if e.type == "action.resolved"
    )
    return Evidence(
        files_read=tuple(FileRead(path=p, sha256=file_hash(p)) for p in paths),
        tools_used=dict(Counter(str(c.get("name")) for c in calls)),
        memory_ids=tuple(recalled.get("memory_ids", [])),
        skills=tuple(str(s.get("name")) for s in selected.get("skills", []) if isinstance(s, dict)),
        actions=actions,
    )


def changed_files(capsule: WorkCapsule, file_hash: FileHash) -> list[str]:
    """Files the task read whose content is not what it was when the capsule was packed."""
    return [f.path for f in capsule.evidence.files_read if file_hash(f.path) != f.sha256]


def compared(original: Outcome, rerun: Outcome) -> list[tuple[str, str, str]]:
    """Rows (what, original, rerun) for the two runs, in a fixed order."""

    def count(outcome: Outcome, key: str) -> str:
        return f"{outcome.counters.get(key, 0):,}"

    def uncached(outcome: Outcome) -> str:
        c = outcome.counters
        return f"{max(0, c.get('input_tokens', 0) - c.get('cached_input_tokens', 0)):,}"

    def checks(outcome: Outcome) -> str:
        return "; ".join(outcome.check_failures) or "-"

    rows: list[tuple[str, Callable[[Outcome], str]]] = [
        ("model", lambda o: o.model),
        ("status", lambda o: o.status),
        ("input tokens", lambda o: count(o, "input_tokens")),
        ("uncached input", uncached),
        ("output tokens", lambda o: count(o, "output_tokens")),
        ("model calls", lambda o: count(o, "model_calls")),
        ("tool calls", lambda o: count(o, "tool_calls")),
        ("seconds", lambda o: f"{o.duration_s:.1f}"),
        ("answer chars", lambda o: f"{len(o.answer):,}"),
        ("output check failures", checks),
    ]
    return [(label, show(original), show(rerun)) for label, show in rows]


def rerun_contract(capsule: WorkCapsule, model: str) -> TaskContract:
    """The same task for `model`: read-only, so a rerun never proposes file changes again."""
    contract = capsule.contract.model_copy(update={"model": model, "autonomy": "observe"})
    return reseal(contract)
