"""SQLite store for memory proposals, published memories and which runs used them (design.md 5.7).

Shares the event store's file. Each row keeps its record as one JSON document;
the other columns exist only to look rows up.
"""

from __future__ import annotations

import threading
from pathlib import Path

from taw.adapters.sqlite_db import open_sqlite
from taw.domain.memory import Memory, MemoryProposal

_SCHEMA = """
CREATE TABLE IF NOT EXISTS memory_proposals (
  id TEXT PRIMARY KEY,
  task_id TEXT,
  status TEXT NOT NULL,
  created REAL NOT NULL,
  record TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS memories (
  id TEXT PRIMARY KEY,
  scope TEXT NOT NULL,
  created REAL NOT NULL,
  record TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS memory_uses (
  memory_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  at REAL NOT NULL,
  PRIMARY KEY (memory_id, task_id)
);
"""


class SqliteMemoryStore:
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.Lock()
        self._conn = open_sqlite(path)
        self._conn.executescript(_SCHEMA)

    def save_proposal(self, proposal: MemoryProposal) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO memory_proposals VALUES (?, ?, ?, ?, ?)",
                (
                    proposal.id,
                    proposal.draft.task_id,
                    proposal.status,
                    proposal.created,
                    proposal.model_dump_json(),
                ),
            )

    def get_proposal(self, proposal_id: str) -> MemoryProposal | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT record FROM memory_proposals WHERE id = ?", (proposal_id,)
            ).fetchone()
        return None if row is None else MemoryProposal.model_validate_json(row[0])

    def proposals(
        self, *, task_id: str | None = None, status: str | None = None, limit: int = 100
    ) -> list[MemoryProposal]:
        """Newest first, optionally one task's or one status."""
        clauses, values = [], []
        for column, value in (("task_id", task_id), ("status", status)):
            if value is not None:
                clauses.append(f"{column} = ?")
                values.append(value)
        where = f"WHERE {' AND '.join(clauses)} " if clauses else ""
        query = (
            f"SELECT record FROM memory_proposals {where}"  # noqa: S608
            "ORDER BY created DESC, rowid DESC LIMIT ?"
        )
        with self._lock:
            rows = self._conn.execute(query, (*values, limit)).fetchall()
        return [MemoryProposal.model_validate_json(row[0]) for row in rows]

    def save_memory(self, memory: Memory) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO memories VALUES (?, ?, ?, ?)",
                (memory.id, memory.scope, memory.created, memory.model_dump_json()),
            )

    def get_memory(self, memory_id: str) -> Memory | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT record FROM memories WHERE id = ?", (memory_id,)
            ).fetchone()
        return None if row is None else Memory.model_validate_json(row[0])

    def memories(self, scopes: tuple[str, ...] | None = None) -> list[Memory]:
        """Newest first; every status, so history stays visible."""
        where = ""
        if scopes is not None:
            where = f" WHERE scope IN ({', '.join('?' for _ in scopes)})"
        query = f"SELECT record FROM memories{where} ORDER BY created DESC, rowid DESC"  # noqa: S608
        with self._lock:
            found = self._conn.execute(query, scopes or ()).fetchall()
        return [Memory.model_validate_json(row[0]) for row in found]

    def record_use(self, memory_ids: list[str], task_id: str, at: float) -> None:
        with self._lock, self._conn:
            self._conn.executemany(
                "INSERT OR IGNORE INTO memory_uses VALUES (?, ?, ?)",
                [(memory_id, task_id, at) for memory_id in memory_ids],
            )

    def uses(self, memory_id: str) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) FROM memory_uses WHERE memory_id = ?", (memory_id,)
            ).fetchone()
        return int(row[0])

    def close(self) -> None:
        self._conn.close()
