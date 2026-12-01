"""Where a file action may write, and the atomic write itself (design.md 5.6, 7).

Kept apart from the read-only `Workspace`: a task that only reads never loads a
code path that can change a file.
"""

from __future__ import annotations

import contextlib
import os
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path

from taw.adapters.workspace import SKIPPED_DIRS, TEXT_EXTENSIONS
from taw.domain.actions import MAX_TEXT_BYTES, ActionError

# Compared case-folded: on macOS `.VENV` is `.venv`. A Python environment is refused
# under any name (it holds `pyvenv.cfg`): a file there runs whenever that Python starts.
BLOCKED_DIRS = frozenset(
    {*(name.casefold() for name in SKIPPED_DIRS), "venv", "site-packages", "dist-packages"}
)


def workspace_dir(workspace_root: str) -> Path:
    """The workspace an action belongs to, resolved; it must be an existing directory."""
    try:
        root = Path(workspace_root).resolve(strict=True)
    except OSError as error:
        raise ActionError("invalid", "Workspace does not exist") from error
    if not root.is_dir():
        raise ActionError("invalid", "Workspace is not a directory")
    return root


def resolve_target(root: Path, relative_path: str, *, undoing: bool = False) -> Path:
    """The file a proposal names, only when writing it cannot leave or harm the workspace.

    `undoing` puts back what a recorded action replaced, so the folders closed to new
    writes stay open to it: a change made before they were closed can still be undone.
    """
    parts = Path(relative_path).parts
    if not parts or "\x00" in relative_path or Path(relative_path).is_absolute() or ".." in parts:
        raise ActionError("invalid", f"Path must be relative to the workspace: {relative_path}")
    if not undoing and any(part.casefold() in BLOCKED_DIRS for part in parts):
        raise ActionError("invalid", f"Writes under {parts[0]} are not allowed: {relative_path}")
    candidate = root / relative_path
    if candidate.suffix.lower() not in TEXT_EXTENSIONS:
        raise ActionError("invalid", f"Not a supported text file type: {relative_path}")
    existing = candidate.parent
    while not existing.exists():
        existing = existing.parent
    resolved = existing.resolve()
    if resolved != root and root not in resolved.parents:
        raise ActionError("invalid", f"Path is outside the workspace: {relative_path}")
    inside = (resolved, *(p for p in resolved.parents if p == root or root in p.parents))
    if not undoing and any((folder / "pyvenv.cfg").exists() for folder in inside):
        raise ActionError("invalid", f"Writes inside a Python environment: {relative_path}")
    if candidate.is_symlink() or (candidate.exists() and not candidate.is_file()):
        raise ActionError("invalid", f"Not a regular file: {relative_path}")
    return candidate


def read_optional_text(path: Path) -> str | None:
    """The file's exact text, or None when it does not exist yet."""
    if not path.exists():
        return None
    data = path.read_bytes()
    if len(data) > MAX_TEXT_BYTES:
        raise ActionError("invalid", f"File is larger than {MAX_TEXT_BYTES} bytes")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ActionError(
            "invalid", "File is not UTF-8 text; it cannot be edited safely"
        ) from error


def atomic_write_text(
    path: Path,
    text: str,
    *,
    replace_guard: Callable[[], AbstractContextManager[None]] = nullcontext,
) -> None:
    """Write beside the target and rename over it, so a crash leaves old or new, never half."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.taw-{uuid.uuid4().hex}.tmp")
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(text.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        with replace_guard():
            os.replace(temporary, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            temporary.unlink()
