"""SQLite store for file actions and their audit trail (design.md 5.6).

Shares the event store's file. The record is kept as one JSON document; the
columns beside it exist only to look actions up.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from taw.adapters.sqlite_db import open_sqlite
from taw.domain.actions import ActionRecord, AuditEntry

_SCHEMA = """
CREATE TABLE IF NOT EXISTS actions (
  id TEXT PRIMARY KEY,
  task_id TEXT,
  workspace_root TEXT NOT NULL,
  idempotency_key TEXT NOT NULL,
  created REAL NOT NULL,
  record TEXT NOT NULL,
  UNIQUE (workspace_root, idempotency_key)
);
CREATE TABLE IF NOT EXISTS action_audit (
  action_id TEXT NOT NULL,
  sequence INTEGER NOT NULL,
  type TEXT NOT NULL,
  at REAL NOT NULL,
  payload TEXT NOT NULL,
  PRIMARY KEY (action_id, sequence)
);
"""


class SqliteActionStore:
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.RLock()
        self._conn = open_sqlite(path)
        self._conn.executescript(_SCHEMA)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Serialize read/decide/write across runtimes. Nested writes share the outer commit."""
        with self._lock:
            if self._conn.in_transaction:
                yield
                return
            with self._conn:
                self._conn.execute("BEGIN IMMEDIATE")
                yield

    def create(self, record: ActionRecord) -> None:
        action = record.action
        with self.transaction():
            self._conn.execute(
                "INSERT INTO actions VALUES (?, ?, ?, ?, ?, ?)",
                (
                    action.id,
                    action.task_id,
                    action.workspace_root,
                    action.idempotency_key,
                    action.created,
                    record.model_dump_json(),
                ),
            )

    def update(self, record: ActionRecord) -> None:
        with self.transaction():
            self._conn.execute(
                "UPDATE actions SET record = ? WHERE id = ?",
                (record.model_dump_json(), record.action.id),
            )

    def get(self, action_id: str) -> ActionRecord | None:
        return self._one("SELECT record FROM actions WHERE id = ?", (action_id,))

    def by_key(self, workspace_root: str, idempotency_key: str) -> ActionRecord | None:
        return self._one(
            "SELECT record FROM actions WHERE workspace_root = ? AND idempotency_key = ?",
            (workspace_root, idempotency_key),
        )

    def _one(self, query: str, values: tuple[Any, ...]) -> ActionRecord | None:
        with self._lock:
            row = self._conn.execute(query, values).fetchone()
        return None if row is None else ActionRecord.model_validate_json(row[0])

    def listing(
        self, *, task_id: str | None = None, workspace_root: str | None = None, limit: int = 100
    ) -> list[ActionRecord]:
        """Newest first, optionally only one task's or one workspace's."""
        clauses, values = [], []
        for column, value in (("task_id", task_id), ("workspace_root", workspace_root)):
            if value is not None:
                clauses.append(f"{column} = ?")
                values.append(value)
        where = f"WHERE {' AND '.join(clauses)} " if clauses else ""
        query = f"SELECT record FROM actions {where}ORDER BY created DESC, rowid DESC LIMIT ?"  # noqa: S608
        with self._lock:
            rows = self._conn.execute(query, (*values, limit)).fetchall()
        return [ActionRecord.model_validate_json(row[0]) for row in rows]

    def audit(self, action_id: str, type_: str, at: float, payload: dict[str, Any]) -> None:
        with self.transaction():
            self._conn.execute(
                "INSERT INTO action_audit SELECT ?, COALESCE(MAX(sequence), 0) + 1, ?, ?, ? "
                "FROM action_audit WHERE action_id = ?",
                (action_id, type_, at, json.dumps(payload, ensure_ascii=False), action_id),
            )

    def audit_trail(self, action_id: str) -> list[AuditEntry]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT sequence, type, at, payload FROM action_audit WHERE action_id = ? "
                "ORDER BY sequence",
                (action_id,),
            ).fetchall()
        return [
            AuditEntry(
                action_id=action_id, sequence=seq, type=type_, at=at, payload=json.loads(payload)
            )
            for seq, type_, at, payload in rows
        ]

    def close(self) -> None:
        self._conn.close()
