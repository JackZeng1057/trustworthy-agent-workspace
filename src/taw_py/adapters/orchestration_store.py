"""SQLite ledger of multi-agent runs (agent.md 5.17), as TAW's `orchestration_executions`.

Shares the event store's file. The plan is written before any worker starts;
the merged result replaces `running` when the run ends. Each worker is an
ordinary task, so its own events stay in the event store under its task id.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from taw_py.domain.orchestration import CoordinatorPlan, OrchestrationResult

_SCHEMA = """
CREATE TABLE IF NOT EXISTS orchestration_executions (
  id TEXT PRIMARY KEY,
  plan_hash TEXT NOT NULL,
  status TEXT NOT NULL,
  plan TEXT NOT NULL,
  result TEXT,
  created REAL NOT NULL,
  updated REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS orchestration_executions_created
  ON orchestration_executions(created DESC);
"""


class SqliteOrchestrationStore:
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(_SCHEMA)

    def started(self, plan: CoordinatorPlan) -> str:
        execution_id, now = str(uuid.uuid4()), time.time()
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO orchestration_executions VALUES (?, ?, 'running', ?, NULL, ?, ?)",
                (execution_id, plan.plan_hash, plan.model_dump_json(), now, now),
            )
        return execution_id

    def finished(self, execution_id: str, status: str, result: OrchestrationResult | None,
                 error: str = "") -> None:  # fmt: skip
        body = result.model_dump_json() if result else json.dumps({"error": error[:2_000]})
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE orchestration_executions SET status = ?, result = ?, updated = ? "
                "WHERE id = ?", (status, body, time.time(), execution_id),
            )  # fmt: skip

    def get(self, execution_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, status, plan, result, created, updated FROM orchestration_executions "
                "WHERE id = ?", (execution_id,),
            ).fetchone()  # fmt: skip
        return _record(row) if row else None

    def listing(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, status, plan, result, created, updated FROM orchestration_executions "
                "ORDER BY created DESC, id LIMIT ?", (limit,),
            ).fetchall()  # fmt: skip
        return [_record(row) for row in rows]

    def close(self) -> None:
        self._conn.close()


def _record(row: tuple[Any, ...]) -> dict[str, Any]:
    execution_id, status, plan, result, created, updated = row
    return {"id": execution_id, "status": status, "plan": json.loads(plan),
            "result": json.loads(result) if result else None,
            "created": created, "updated": updated}  # fmt: skip
