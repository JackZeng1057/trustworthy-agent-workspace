"""What both test runners share: checks on the request, the copy's size and contents,
and the report (split from test_runner.py, 2026-12-02)."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from taw.adapters.bounded_process import Outcome
from taw.domain.execution import ExecutionDenied
from taw.domain.testing import TestRequest, TestRun, shown_output

MAX_COPY_BYTES = 1_000_000_000
NOT_COPIED = frozenset({".git", "__pycache__"})


def check_scratch(root: Path, request: TestRequest) -> None:
    """Scratch files are new files in folders the workspace has: an existing file is changed
    through an approved edit (5.6), and a mistyped folder would leave the test uncollected."""
    for path, _ in request.scratch:
        target = root / path
        if not target.parent.is_dir() or not target.parent.resolve().is_relative_to(root):
            raise ExecutionDenied(f"Scratch file {path}: its folder is not in the workspace")
        if target.exists() or target.is_symlink():
            raise ExecutionDenied(
                f"Scratch file {path} already exists: scratch files are new "
                "files; change existing ones with an approved edit"
            )


def copy_size(root: Path) -> int:
    """Bytes a copy would take; refused past MAX_COPY_BYTES before anything is copied."""
    total = 0
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in NOT_COPIED]
        for name in files:
            path = Path(folder) / name
            total += path.lstat().st_size
            if total > MAX_COPY_BYTES:
                raise ExecutionDenied("The workspace is over 1 GB: too large to copy for tests")
    return total


def left_out(root: Path) -> Callable[[str, list[str]], set[str]]:
    """What the copy leaves out: .git, caches, and links out of the workspace, which the
    sandbox refuses to follow anyway (pytest stops on the refusal while listing a folder)."""

    def ignore(folder: str, names: list[str]) -> set[str]:
        out = {n for n in names if n in NOT_COPIED}
        for name in names:
            path = Path(folder) / name
            if path.is_symlink() and not path.resolve().is_relative_to(root):
                out.add(name)
        return out

    return ignore


def report(backend: str, request: TestRequest, outcome: Outcome) -> TestRun:
    output, trimmed = shown_output(outcome.stdout, outcome.stderr)
    return TestRun(
        backend=backend,
        targets=request.targets,
        scratch_files=tuple(path for path, _ in request.scratch),
        exit_code=outcome.exit_code,
        passed=outcome.exit_code == 0,
        timed_out=outcome.timed_out,
        duration_ms=outcome.duration_ms,
        output=output,
        output_cut=trimmed or outcome.truncated,
    )
