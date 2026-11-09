"""Keyword index over workspace chunks: SQLite FTS5 with the trigram tokenizer (agent.md 5.2).

Trigrams index every three-character run, so Chinese and Japanese (no spaces)
and Hindi match without a word segmenter. Terms shorter than three characters
cannot use the index and fall back to a substring scan.
"""

from __future__ import annotations

import hashlib
import sqlite3
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from taw_py.adapters.workspace import Workspace
from taw_py.domain.retrieval import Chunk, chunk_file

MAX_QUERY_TERMS = 64

_SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
  path TEXT PRIMARY KEY, size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, sha TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chunks (
  id TEXT PRIMARY KEY, path TEXT NOT NULL, start_line INTEGER NOT NULL,
  end_line INTEGER NOT NULL, text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS chunks_path ON chunks(path);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
  text, id UNINDEXED, tokenize = 'trigram'
);
"""


@dataclass(frozen=True)
class SyncReport:
    files: int
    chunks: int
    changed_files: int


def query_terms(query: str) -> tuple[list[str], list[str]]:
    """(index terms, short terms). ASCII words stay whole; other runs become trigrams."""
    long: list[str] = []
    short: list[str] = []
    # Punctuation, symbols and separators split terms; letters and combining marks
    # (Devanagari vowel signs, Japanese length marks) stay inside them.
    spaced = "".join(" " if unicodedata.category(ch)[0] in "PSZ" else ch for ch in query.lower())
    for token in spaced.split():
        if len(token) < 3:
            short.append(token)
        elif token.isascii():
            long.append(token)
        else:
            long.extend(token[i : i + 3] for i in range(len(token) - 2))
    return list(dict.fromkeys(long))[:MAX_QUERY_TERMS], list(dict.fromkeys(short))


def _quote(term: str) -> str:
    return '"' + term.replace('"', '""') + '"'


class KeywordIndex:
    def __init__(self, path: str | Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._conn:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(_SCHEMA)

    def sync(self, workspace: Workspace) -> SyncReport:
        """Bring the index in line with the workspace; unchanged files are only stat-ed."""
        listed = {str(item["path"]) for item in workspace.list_files()}
        changed = 0
        with self._lock, self._conn:
            known = {row[0]: row[1:] for row in self._conn.execute("SELECT * FROM files")}
            for gone in set(known) - listed:
                self._drop(gone)
                changed += 1  # a removal is a change: the vector index must drop it too
            for path in sorted(listed):
                changed += self._refresh(workspace, path, known.get(path))
            files, chunks = self._conn.execute(
                "SELECT (SELECT COUNT(*) FROM files), (SELECT COUNT(*) FROM chunks)"
            ).fetchone()
        return SyncReport(files=files, chunks=chunks, changed_files=changed)

    def _refresh(self, workspace: Workspace, path: str, known: tuple[int, int, str] | None) -> int:
        real = workspace.resolve(path)
        stat = real.stat()
        if known and known[0] == stat.st_size and known[1] == stat.st_mtime_ns:
            return 0
        text = real.read_text(encoding="utf-8", errors="replace")
        sha = hashlib.sha256(text.encode()).hexdigest()
        if not known or known[2] != sha:
            self._drop(path)
            self._insert(chunk_file(path, text))
        self._conn.execute(
            "INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?)",
            (path, stat.st_size, stat.st_mtime_ns, sha),
        )
        return 0 if known and known[2] == sha else 1

    def _drop(self, path: str) -> None:
        self._conn.execute(
            "DELETE FROM chunks_fts WHERE id IN (SELECT id FROM chunks WHERE path = ?)", (path,)
        )
        self._conn.execute("DELETE FROM chunks WHERE path = ?", (path,))
        self._conn.execute("DELETE FROM files WHERE path = ?", (path,))

    def _insert(self, chunks: list[Chunk]) -> None:
        self._conn.executemany(
            "INSERT OR REPLACE INTO chunks VALUES (?, ?, ?, ?, ?)",
            [(c.id, c.path, c.start_line, c.end_line, c.text) for c in chunks],
        )
        self._conn.executemany(
            "INSERT INTO chunks_fts (text, id) VALUES (?, ?)", [(c.text, c.id) for c in chunks]
        )

    def search(self, query: str, limit: int) -> list[str]:
        """Chunk ids, best first: BM25 over trigram terms, else a substring scan."""
        long, short = query_terms(query)
        with self._lock:
            if long:
                match = " OR ".join(_quote(term) for term in long)
                rows = self._conn.execute(
                    "SELECT id FROM chunks_fts WHERE chunks_fts MATCH ? "
                    "ORDER BY bm25(chunks_fts) LIMIT ?",
                    (match, limit),
                ).fetchall()
            elif short:
                where = " OR ".join("instr(lower(text), ?) > 0" for _ in short)
                rows = self._conn.execute(
                    f"SELECT id FROM chunks WHERE {where} ORDER BY path, start_line LIMIT ?",  # noqa: S608
                    (*short, limit),
                ).fetchall()
            else:
                rows = []
        return [row[0] for row in rows]

    def chunks(self, ids: list[str] | None = None) -> list[Chunk]:
        """The given chunks in the given order, or every chunk when ids is None."""
        with self._lock:
            if ids is None:
                rows = self._conn.execute("SELECT * FROM chunks ORDER BY path, start_line")
                return [_chunk(row) for row in rows.fetchall()]
            marks = ",".join("?" * len(ids))
            rows = self._conn.execute(f"SELECT * FROM chunks WHERE id IN ({marks})", ids)  # noqa: S608
            found = {row[0]: _chunk(row) for row in rows.fetchall()}
        return [found[i] for i in ids if i in found]

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def _chunk(row: tuple[str, str, int, int, str]) -> Chunk:
    return Chunk(id=row[0], path=row[1], start_line=row[2], end_line=row[3], text=row[4])
