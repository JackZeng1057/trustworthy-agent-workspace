"""Running a project's tests: what the person configures and what the model may add (agent.md 5.25).

The command is the person's (a setting, never a file in the repository, which is
untrusted); the model only names which tests to run. Where the run happens, on a copy
of the workspace in a container or the macOS sandbox, is `adapters/test_runner.py`.
"""

from __future__ import annotations

import re
import shlex

from pydantic import BaseModel, ConfigDict

from taw.domain.execution import ExecutionDenied

DEFAULT_TIMEOUT_S = 300.0
MAX_TIMEOUT_S = 1_800.0
MAX_TARGETS = 20
OUTPUT_KEEP_BYTES = 2_000_000  # past this only the end of the output is kept
HEAD_CHARS = 2_000
TAIL_CHARS = 8_000
MAX_SCRATCH_FILES = 3
MAX_SCRATCH_CHARS = 20_000
_ASSIGNMENT = re.compile(r"^[A-Z_][A-Z0-9_]*=")
_RESERVED = frozenset({"PATH", "HOME", "TMPDIR"})
_TARGET = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./:\[\]-]{0,199}$")


class TestSetup(BaseModel):
    """The person's test command, split without a shell; leading NAME=value words are
    environment variables for it (e.g. PYTHONPATH=. for a project that is not installed)."""

    model_config = ConfigDict(frozen=True)

    command: tuple[str, ...]
    env: tuple[tuple[str, str], ...] = ()
    timeout_s: float = DEFAULT_TIMEOUT_S


class TestRequest(BaseModel):
    """Which tests to run, and test files that exist only in this run's copy (5.26)."""

    model_config = ConfigDict(frozen=True)

    targets: tuple[str, ...] = ()
    scratch: tuple[tuple[str, str], ...] = ()


class TestRun(BaseModel):
    """What one run reports to the model."""

    model_config = ConfigDict(frozen=True)

    backend: str
    targets: tuple[str, ...]
    scratch_files: tuple[str, ...] = ()
    exit_code: int | None
    passed: bool
    timed_out: bool
    duration_ms: int
    output: str
    output_cut: bool


def setup_from(command: str, timeout: str = "") -> TestSetup | None:
    """The setup from its settings; None when no command is set. Bad values raise ValueError."""
    words = shlex.split(command.strip())
    env: list[tuple[str, str]] = []
    while words and _ASSIGNMENT.match(words[0]):
        name, value = words.pop(0).split("=", 1)
        if name in _RESERVED:
            raise ValueError(f"TAW_TEST_COMMAND may not set {name}")
        env.append((name, value))
    if not words:
        return None
    seconds = float(timeout) if timeout.strip() else DEFAULT_TIMEOUT_S
    if not 1 <= seconds <= MAX_TIMEOUT_S:
        raise ValueError(f"TAW_TEST_TIMEOUT_S must be 1-{int(MAX_TIMEOUT_S)} seconds")
    return TestSetup(command=tuple(words), env=tuple(env), timeout_s=seconds)


def checked_targets(targets: list[str]) -> tuple[str, ...]:
    """Test names or paths only: no options, absolute paths or parent folders."""
    if len(targets) > MAX_TARGETS:
        raise ExecutionDenied(f"At most {MAX_TARGETS} targets per run")
    for target in targets:
        if not _TARGET.match(target) or ".." in target:
            raise ExecutionDenied(
                f"Not a test target: {target!r} (letters, digits and _ . / : - [ ] only; "
                "no leading - or /, no ..)"
            )
    return tuple(targets)


def shown_output(stdout: str, stderr: str) -> tuple[str, bool]:
    """The output's start and end: failures and the summary are at the end."""
    text = stdout + ("\n" if stdout and stderr else "") + stderr
    if len(text) <= HEAD_CHARS + TAIL_CHARS:
        return text, False
    skipped = len(text) - HEAD_CHARS - TAIL_CHARS
    gap = f"\n[... {skipped} characters skipped ...]\n"
    return f"{text[:HEAD_CHARS]}{gap}{text[-TAIL_CHARS:]}", True


def run_request(targets: list[str], scratch: dict[str, str] | None = None) -> TestRequest:
    """Checked targets and scratch files: relative paths, text, a few small files."""
    files = scratch or {}
    if len(files) > MAX_SCRATCH_FILES:
        raise ExecutionDenied(f"At most {MAX_SCRATCH_FILES} scratch files per run")
    for path, text in files.items():
        parts = path.split("/")
        if not _TARGET.match(path) or ".." in path or ".git" in parts or "__pycache__" in parts:
            raise ExecutionDenied(f"Not a scratch file path: {path!r} (relative, inside the "
                                  "workspace, letters, digits and _ . / - only)")  # fmt: skip
        if len(text) > MAX_SCRATCH_CHARS or "\x00" in text:
            raise ExecutionDenied(f"Scratch file {path} must be text of at most "
                                  f"{MAX_SCRATCH_CHARS} characters")  # fmt: skip
    return TestRequest(targets=checked_targets(targets), scratch=tuple(sorted(files.items())))
