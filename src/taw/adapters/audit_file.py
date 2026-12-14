"""The audit file: append-only JSONL with a hash chain (design.md 5.22.2, TAW `audit-export.ts`).

The path must be absolute and not a symbolic link. A new file is created
owner-only; an existing one that others can read or write is refused. Before
anything is appended the whole chain is checked, and only records after its
last line are added, so exporting again never repeats a line.
"""

from __future__ import annotations

import os
import stat
import sys
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from taw.domain.audit import AuditBroken, AuditItem, Tail, chain, verify

if sys.platform == "win32":
    import msvcrt

    def _hold(fd: int) -> None:
        while True:  # LK_LOCK gives up after about ten seconds: keep waiting, like flock
            try:
                msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            except OSError:
                continue
            return

    def _release(fd: int) -> None:
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _hold(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX)

    def _release(fd: int) -> None:
        pass  # closing the file releases flock


_OPEN = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)


class AuditFileError(ValueError):
    """The file cannot be written safely; the message says why."""


@dataclass(frozen=True)
class Exported:
    appended: int
    tail: Tail


def verify_file(path: Path) -> Tail:
    """The intact chain's end; raises AuditBroken naming the first bad line."""
    with path.open(encoding="utf-8") as handle:
        return verify(line for line in handle if line.strip())


def _checked(path: Path) -> Tail:
    if not path.is_absolute():
        raise AuditFileError("The audit file needs an absolute path")
    if path.is_symlink():
        raise AuditFileError(f"{path} is a symbolic link; give the real file")
    if not path.exists():
        if not path.parent.is_dir():
            raise AuditFileError(f"Folder does not exist: {path.parent}")
        return Tail()
    # Windows keeps who may read a file in ACLs, not in these bits, which say 0o666 there.
    if sys.platform != "win32" and path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise AuditFileError(f"{path} is open to others; run: chmod 600 {path}")
    try:
        return verify_file(path)
    except AuditBroken as error:
        raise AuditFileError(f"Not appending to a broken chain: {error}") from error


def export(path: Path, items: Iterable[AuditItem], organization: str) -> Exported:
    """Append what is new since the file's last line; returns how many and the new end.

    Reading the end and appending after it hold one lock: two exports at once each chained
    onto the same end, and the file failed its own check from the second new line on."""
    with _locked(path):
        return _export(path, items, organization)


@contextmanager
def _locked(path: Path) -> Iterator[None]:
    """An exclusive lock beside the file, across processes (`flock`; `msvcrt` on Windows)."""
    if not path.is_absolute():
        raise AuditFileError("The audit file needs an absolute path")
    if not path.parent.is_dir():
        raise AuditFileError(f"Folder does not exist: {path.parent}")
    fd = os.open(path.with_name(path.name + ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        _hold(fd)
        try:
            yield
        finally:
            _release(fd)
    finally:
        os.close(fd)


def _export(path: Path, items: Iterable[AuditItem], organization: str) -> Exported:
    tail = _checked(path)
    lines = list(chain(items, organization, tail))
    if lines:
        fd = os.open(path, _OPEN, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
    return Exported(len(lines), verify_file(path) if lines else tail)
