"""SQLite ledger of permission decisions at the choke points (design.md 5.22.1).

Shares the event store's file. Holds who, what permission, which resource and
the outcome, never arguments or results; the audit export (5.22 ⑮b) reads it.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from taw.adapters.sqlite_db import open_sqlite
from taw.domain.enterprise import Decision

_SCHEMA = """
CREATE TABLE IF NOT EXISTS enterprise_decisions (
  at REAL NOT NULL,
  organization TEXT NOT NULL,
  principal TEXT NOT NULL,
  permission TEXT NOT NULL,
  resource TEXT NOT NULL,
  allowed INTEGER NOT NULL,
  code TEXT NOT NULL,
  reason TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS enterprise_decisions_at ON enterprise_decisions(at DESC);
"""
_COLUMNS = (
    "at",
    "organization",
    "principal",
    "permission",
    "resource",
    "allowed",
    "code",
    "reason",
)


class SqliteDecisionStore:
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.Lock()
        self._conn = open_sqlite(path)
        self._conn.executescript(_SCHEMA)

    def record(self, organization: str, decision: Decision) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO enterprise_decisions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    time.time(),
                    organization,
                    decision.principal,
                    decision.permission,
                    decision.resource,
                    int(decision.allowed),
                    decision.code,
                    decision.reason,
                ),
            )

    def recent(self, limit: int = 50, principal: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM enterprise_decisions"
        params: tuple[Any, ...] = ()
        if principal:
            query, params = query + " WHERE principal = ?", (principal,)
        with self._lock:
            rows = self._conn.execute(f"{query} ORDER BY at DESC LIMIT ?", (*params, limit))
            found = [dict(zip(_COLUMNS, row, strict=True)) for row in rows]
        return [{**row, "allowed": bool(row["allowed"])} for row in found]

    def counts(self) -> dict[str, int]:
        with self._lock:
            total, denied = self._conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(1 - allowed), 0) FROM enterprise_decisions"
            ).fetchone()
        return {"total": int(total), "denied": int(denied)}

    def close(self) -> None:
        self._conn.close()
