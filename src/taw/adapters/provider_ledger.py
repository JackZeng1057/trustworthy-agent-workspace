"""What happened to provider profiles: switches, and each profile's last check (design.md 5.13).

Kept beside the profiles in `~/.taw/providers/`, owner-only like them. Neither file
ever holds a key: a switch names two profiles, a check holds verdicts and token counts.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from taw.env import home_path

HISTORY_KEPT = 200  # lines; older switches are dropped when the file is rewritten
SHOWN = 8


def _folder() -> Path:
    folder = home_path() / "providers"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def _write(path: Path, text: str) -> None:
    temporary = path.with_suffix(".part")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    temporary.replace(path)


def record_switch(before: str, after: str, via: str) -> None:
    """One line per switch: from which profile ('' = settings saved by hand), to which, how."""
    path = _folder() / "history.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    entry = {"at": time.time(), "from": before, "to": after, "via": via}
    lines = [*lines, json.dumps(entry, ensure_ascii=False)][-HISTORY_KEPT:]
    _write(path, "\n".join(lines) + "\n")


def recent_switches(limit: int = SHOWN) -> list[dict[str, Any]]:
    """The latest switches, newest first; a damaged line is skipped, not fatal."""
    path = home_path() / "providers" / "history.jsonl"
    if not path.is_file():
        return []
    found: list[dict[str, Any]] = []
    for line in reversed(path.read_text(encoding="utf-8").splitlines()):
        try:
            found.append(json.loads(line))
        except ValueError:
            continue
        if len(found) == limit:
            break
    return found


def save_check(name: str, result: dict[str, Any]) -> None:
    _write(_folder() / f"{name}.check.json", json.dumps(result, ensure_ascii=False))


def last_check(name: str) -> dict[str, Any] | None:
    path = home_path() / "providers" / f"{name}.check.json"
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def forget(name: str) -> None:
    """A removed profile's check goes with it; its switches stay in the history."""
    (home_path() / "providers" / f"{name}.check.json").unlink(missing_ok=True)
