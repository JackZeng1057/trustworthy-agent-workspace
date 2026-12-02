"""The keyword index stays exact while it skips unchanged files and drops by rowid
(2026-12-02): an edit, a removal and an index from the older layout all come out right."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from taw.adapters.keyword_index import KeywordIndex
from taw.adapters.workspace import Workspace


def _hits(index: KeywordIndex, query: str) -> list[str]:
    return sorted({c.path for c in index.chunks(index.search(query, 20))})


def test_edits_and_removals_reach_the_index_and_nothing_else_is_reread(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    root.mkdir()
    (root / "a.py").write_text("def apricot():\n    return 1\n")
    (root / "b.py").write_text("def banana():\n    return 2\n")
    index, ws = KeywordIndex(tmp_path / "k.sqlite"), Workspace(str(root))
    assert index.sync(ws).changed_files == 2
    assert index.sync(ws).changed_files == 0  # nothing changed: nothing is opened again
    (root / "a.py").write_text("def avocado():\n    return 1\n")
    os.utime(root / "a.py", ns=(1, 1))  # a new time, whatever the clock's resolution
    (root / "b.py").unlink()
    assert index.sync(ws).changed_files == 2
    assert _hits(index, "avocado") == ["a.py"] and _hits(index, "apricot") == []
    assert _hits(index, "banana") == []
    count = index._conn.execute("SELECT COUNT(*) FROM chunks_fts").fetchone()[0]
    assert count == len(index.chunks())  # no full-text row left behind
    index.close()


def test_an_index_in_the_older_layout_is_rebuilt(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    root.mkdir()
    (root / "a.py").write_text("def apricot():\n    return 1\n")
    old = sqlite3.connect(tmp_path / "k.sqlite")  # before 2026-12-02: user_version 0
    old.executescript(
        "CREATE TABLE files (path TEXT PRIMARY KEY, size INTEGER, mtime_ns INTEGER, sha TEXT);"
        "INSERT INTO files VALUES ('a.py', 0, 0, 'x');"
    )
    old.close()
    index = KeywordIndex(tmp_path / "k.sqlite")
    assert index.sync(Workspace(str(root))).changed_files == 1
    assert _hits(index, "apricot") == ["a.py"]
    index.close()
