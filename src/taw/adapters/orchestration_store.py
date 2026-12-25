"""SQLite ledger of multi-agent runs (design.md 5.17), as TAW's `orchestration_executions`.

Shares the event store's file. The plan is written before any worker starts;
the merged result replaces `running` when the run ends. Each worker is an
ordinary task, so its own events stay in the event store under its task id.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from contextlib import ExitStack
from pathlib import Path
from typing import Any

from taw.adapters.sqlite_db import open_sqlite
from taw.adapters.task_leases import TaskLeases
from taw.domain.orchestration import CoordinatorPlan, OrchestrationResult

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
CREATE INDEX IF NOT EXISTS orchestration_running ON orchestration_executions(status)
  WHERE status = 'running';
"""


class SqliteOrchestrationStore:
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.Lock()
        self._conn = open_sqlite(path)
        self._conn.executescript(_SCHEMA)
        self._leases = None if str(path) == ":memory:" else TaskLeases(path)
        self._active: dict[str, ExitStack] = {}
        self._recover()

    def _recover(self) -> None:
        """Also check on reads: a restart may precede expiry of a crashed owner's lease."""
        if self._leases is None:
            return
        now = time.time()
        # Keep ordinary polling read-only. Recheck after acquiring the write lock in
        # case the owner renewed its lease or recorded the result in the meantime.
        if not self._conn.execute(
            "SELECT 1 FROM orchestration_executions WHERE status='running' "
            "AND NOT EXISTS (SELECT 1 FROM task_leases "
            "WHERE task_id='orchestration:' || orchestration_executions.id AND expires>?)",
            (now,),
        ).fetchone():
            return
        with self._conn:
            self._conn.execute(
                "UPDATE orchestration_executions SET status='failed', result=?, updated=? "
                "WHERE status='running' AND NOT EXISTS (SELECT 1 FROM task_leases "
                "WHERE task_id='orchestration:' || orchestration_executions.id AND expires>?)",
                (json.dumps({"error": "Interrupted: execution lease expired"}), now, now),
            )

    def started(self, plan: CoordinatorPlan) -> str:
        execution_id, now = str(uuid.uuid4()), time.time()
        with self._lock, ExitStack() as lease:
            if self._leases is not None:
                lease.enter_context(self._leases.held(f"orchestration:{execution_id}"))
            with self._conn:
                self._conn.execute(
                    "INSERT INTO orchestration_executions VALUES (?, ?, 'running', ?, NULL, ?, ?)",
                    (execution_id, plan.plan_hash, plan.model_dump_json(), now, now),
                )
            self._active[execution_id] = lease.pop_all()
        return execution_id

    def finished(
        self, execution_id: str, status: str, result: OrchestrationResult | None, error: str = ""
    ) -> None:
        body = result.model_dump_json() if result else json.dumps({"error": error[:2_000]})
        with self._lock, self._active.pop(execution_id), self._conn:
            self._conn.execute(
                "UPDATE orchestration_executions SET status = ?, result = ?, updated = ? "
                "WHERE id = ? AND status = 'running'",
                (status, body, time.time(), execution_id),
            )

    def get(self, execution_id: str) -> dict[str, Any] | None:
        with self._lock:
            self._recover()
            row = self._conn.execute(
                "SELECT id, status, plan, result, created, updated FROM orchestration_executions "
                "WHERE id = ?",
                (execution_id,),
            ).fetchone()
        return _record(row) if row else None

    def listing(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            self._recover()
            rows = self._conn.execute(
                "SELECT id, status, plan, result, created, updated FROM orchestration_executions "
                "ORDER BY created DESC, id LIMIT ?",
                (limit,),
            ).fetchall()
        return [_record(row) for row in rows]

    def close(self) -> None:
        with self._lock:
            for lease in self._active.values():
                lease.close()
            self._active.clear()
            if self._leases is not None:
                self._leases.close()
            self._conn.close()


def _record(row: tuple[Any, ...]) -> dict[str, Any]:
    execution_id, status, plan, result, created, updated = row
    return {
        "id": execution_id,
        "status": status,
        "plan": json.loads(plan),
        "result": json.loads(result) if result else None,
        "created": created,
        "updated": updated,
    }
