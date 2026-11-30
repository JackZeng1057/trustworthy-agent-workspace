"""Shared SQLite connection opener: WAL mode and a busy timeout on every store."""

from __future__ import annotations

import sqlite3
from pathlib import Path

BUSY_TIMEOUT_MS = 10_000


def open_sqlite(
    path: str | Path, *, wal: bool = True, busy_timeout_ms: int = BUSY_TIMEOUT_MS
) -> sqlite3.Connection:
    """Open a thread-safe SQLite connection configured for concurrent local readers/writers."""
    target = str(path)
    conn = sqlite3.connect(target, timeout=busy_timeout_ms / 1000.0, check_same_thread=False)
    conn.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
    if wal and target != ":memory:":
        conn.execute("PRAGMA journal_mode=WAL")
    return conn
