"""Registered industry packs as files: `<home>/packs/<id>.json` (agent.md 5.22.4).

Every read checks each file again (format, hash, eval templates), so a file
someone edited or dropped in by hand is shown with its problem, never used.
Reads are cached until a file in the folder changes.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from taw_py.domain.industry import IndustryPack, parse

MAX_FILE_BYTES = 262_144


@dataclass(frozen=True)
class Entry:
    name: str  # the file name
    pack: IndustryPack | None
    problem: str = ""


def packs_dir(home: Path) -> Path:
    return home / "packs"


def read_manifest(path: Path) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{path.name} is not a regular file")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"{path.name} is larger than {MAX_FILE_BYTES} bytes")
    found = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(found, dict):
        raise ValueError(f"{path.name} is not a JSON object")
    return found


def _entry(path: Path) -> Entry:
    try:
        pack = parse(read_manifest(path))
    except ValidationError as error:
        return Entry(path.name, None, f"invalid manifest: {error.errors()[0]['msg']}")
    except (ValueError, OSError) as error:
        return Entry(path.name, None, str(error))
    if path.name != f"{pack.id}.json":
        return Entry(path.name, None, f"the file of pack {pack.id} must be named {pack.id}.json")
    return Entry(path.name, pack)


class IndustryStore:
    def __init__(self, home: Path) -> None:
        self.folder = packs_dir(home)
        self._seen: tuple[tuple[str, int, int], ...] | None = None
        self._entries: tuple[Entry, ...] = ()

    def entries(self) -> tuple[Entry, ...]:
        files = sorted(self.folder.glob("*.json")) if self.folder.is_dir() else []
        shape = tuple((f.name, *_stamp(f)) for f in files)
        if shape != self._seen:
            self._entries, self._seen = tuple(_entry(f) for f in files), shape
        return self._entries

    def save(self, pack: IndustryPack, manifest: dict[str, Any]) -> Path:
        """Write the manifest as given (its hash covers that text), replacing any older one."""
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        target = self.folder / f"{pack.id}.json"
        handle, temporary = tempfile.mkstemp(dir=self.folder, prefix=".pack-", suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                json.dump(manifest, out, ensure_ascii=False, indent=2)
            os.replace(temporary, target)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
        return target

    def remove(self, pack_id: str) -> bool:
        target = self.folder / f"{pack_id}.json"
        if not target.is_file() or target.is_symlink():
            return False
        target.unlink()
        return True


def _stamp(path: Path) -> tuple[int, int]:
    try:
        found = path.lstat()
    except OSError:
        return (0, -1)
    return (found.st_mtime_ns, found.st_size)
