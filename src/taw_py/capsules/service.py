"""Packing, saving, loading and rerunning work capsules (agent.md 5.18).

Packing reads only the event log, the stored answer and the hashes of the
files the task read. Saved capsules go to `~/.taw-py/capsules` (or a path the
person names) with owner-only permissions. A rerun runs the capsule's contract
again on another registered model, read-only, as a new task of its own.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from taw_py.adapters.sqlite_store import SqliteStore
from taw_py.domain.capsule import (
    CapsuleRefused,
    FileHash,
    WorkCapsule,
    changed_files,
    evidence_of,
    outcome_of,
    rerun_contract,
    sealed,
    verified,
)
from taw_py.domain.contract import TaskContract

MAX_CAPSULE_BYTES = 4_000_000


def file_hasher(root: str | None) -> FileHash:
    """SHA-256 of a workspace file by its relative path; None outside the workspace or gone."""

    def digest(relative: str) -> str | None:
        if root is None:
            return None
        base = Path(root).resolve()
        path = (base / relative).resolve()
        if base not in path.parents or not path.is_file():
            return None
        return hashlib.sha256(path.read_bytes()).hexdigest()

    return digest


def pack(store: SqliteStore, task_id: str) -> WorkCapsule:
    events = store.events(task_id)
    started = next((e for e in events if e.type == "run.started" and "contract" in e.payload), None)
    if started is None:
        raise CapsuleRefused(f"Unknown task: {task_id}")
    contract = TaskContract.model_validate(started.payload["contract"])
    evidence = evidence_of(events, file_hasher(contract.workspace_root))
    outcome = outcome_of(events, store.answer(task_id))
    capsule = WorkCapsule(task_id=task_id, contract=contract, outcome=outcome, evidence=evidence)
    return sealed(capsule)


def save(capsule: WorkCapsule, path: Path) -> Path:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(capsule.model_dump_json(indent=2))
    return path


def load(path: Path) -> WorkCapsule:
    try:
        if path.stat().st_size > MAX_CAPSULE_BYTES:
            raise CapsuleRefused("Capsule file is larger than 4 MB")
        raw = path.read_bytes()
    except OSError as error:
        raise CapsuleRefused(f"Cannot read the capsule: {error}") from error
    return verified(raw)


def prepare_rerun(capsule: WorkCapsule, model: str,
                  models: list[str]) -> tuple[TaskContract, list[str]]:  # fmt: skip
    """The contract to run on `model`, and the files that changed since packing."""
    if model not in models:
        raise CapsuleRefused(f"Unknown model: {model}; registered: {', '.join(models)}")
    root = capsule.contract.workspace_root
    if root is not None and not Path(root).is_dir():
        raise CapsuleRefused(f"The capsule's workspace is not on this machine: {root}")
    return rerun_contract(capsule, model), changed_files(capsule, file_hasher(root))
