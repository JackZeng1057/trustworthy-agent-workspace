"""SQLite ledger of browser plans that were run (design.md 5.16), as TAW's `browser_executions`.

Shares the event store's file. Fill values are never stored: only the plan's
redacted actions, its hash and what came of it.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from taw.adapters.sqlite_db import open_sqlite
from taw.domain.browser import EvaluatedPlan

_SCHEMA = """
CREATE TABLE IF NOT EXISTS browser_executions (
  id TEXT PRIMARY KEY,
  plan_hash TEXT NOT NULL,
  start_origin TEXT NOT NULL,
  risk TEXT NOT NULL,
  actions TEXT NOT NULL,
  actor TEXT NOT NULL,
  status TEXT NOT NULL,
  final_url TEXT NOT NULL DEFAULT '',
  error TEXT NOT NULL DEFAULT '',
  created REAL NOT NULL,
  updated REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS browser_executions_created ON browser_executions(created DESC);
"""
_COLUMNS = (
    "id",
    "plan_hash",
    "start_origin",
    "risk",
    "actions",
    "actor",
    "status",
    "final_url",
    "error",
    "created",
    "updated",
)


class SqliteBrowserStore:
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.Lock()
        self._conn = open_sqlite(path)
        self._conn.executescript(_SCHEMA)

    def started(self, plan: EvaluatedPlan, actor: str) -> str:
        execution_id, now = str(uuid.uuid4()), time.time()
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO browser_executions VALUES (?, ?, ?, ?, ?, ?, 'running', '', '', ?, ?)",
                (
                    execution_id,
                    plan.plan_hash,
                    plan.start_origin,
                    plan.risk,
                    json.dumps(plan.actions, ensure_ascii=False),
                    actor,
                    now,
                    now,
                ),
            )
        return execution_id

    def finished(self, execution_id: str, final_url: str = "", error: str = "") -> None:
        status = "failed" if error else "succeeded"
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE browser_executions SET status = ?, final_url = ?, error = ?, updated = ? "
                "WHERE id = ?",
                (status, final_url, error[:2_000], time.time(), execution_id),
            )

    def get(self, execution_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM browser_executions WHERE id = ?", (execution_id,)
            ).fetchone()
        return _record(row) if row else None

    def listing(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM browser_executions ORDER BY created DESC, id LIMIT ?", (limit,)
            ).fetchall()
        return [_record(row) for row in rows]

    def close(self) -> None:
        self._conn.close()


def _record(row: tuple[Any, ...]) -> dict[str, Any]:
    record = dict(zip(_COLUMNS, row, strict=True))
    record["actions"] = json.loads(record["actions"])
    return record
