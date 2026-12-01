"""Which TAW process is running a task, shared through SQLite (design.md 9.61).

The terminal and the web page share one `~/.taw`, but each process only knew its own
running tasks: a task running in the terminal looked "interrupted" on the page, and
resuming it there ran it twice (two model bills, answers overwriting each other).

A run holds a lease on its task for as long as it runs, renewed in the background. A lease
that is not renewed expires, so a process that crashed frees its tasks within `TTL_S`.
"""

from __future__ import annotations

import logging
import os
import socket
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from taw.adapters.sqlite_db import open_sqlite

TTL_S = 30.0
RENEW_S = 10.0
_log = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS task_leases (
  task_id TEXT PRIMARY KEY,
  owner TEXT NOT NULL,
  expires REAL NOT NULL
);
"""


class TaskBusy(Exception):
    """The task is running in another TAW process; nothing was started here."""


class TaskLeases:
    def __init__(self, path: str | Path, ttl_s: float = TTL_S, renew_s: float = RENEW_S) -> None:
        self._conn = open_sqlite(path)
        self._lock = threading.Lock()
        self.ttl_s, self.renew_s = ttl_s, renew_s
        with self._lock, self._conn:
            self._conn.executescript(_SCHEMA)

    def claim(self, task_id: str, owner: str) -> str | None:
        """Take the task's lease; None when taken, else the live holder that has it."""
        now = time.time()
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")  # read and write as one, across processes
            row = self._conn.execute(
                "SELECT owner, expires FROM task_leases WHERE task_id = ?", (task_id,)
            ).fetchone()
            if row and row[0] != owner and row[1] > now:
                return str(row[0])
            self._conn.execute(
                "INSERT OR REPLACE INTO task_leases (task_id, owner, expires) VALUES (?, ?, ?)",
                (task_id, owner, now + self.ttl_s),
            )
        return None

    def renew(self, task_id: str, owner: str) -> bool:
        """Extend the lease; False when it is no longer this owner's."""
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "UPDATE task_leases SET expires = ? WHERE task_id = ? AND owner = ?",
                (time.time() + self.ttl_s, task_id, owner),
            )
        return cursor.rowcount == 1

    def release(self, task_id: str, owner: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "DELETE FROM task_leases WHERE task_id = ? AND owner = ?", (task_id, owner)
            )

    def holder(self, task_id: str) -> str | None:
        """Who runs the task right now, or None."""
        with self._lock:
            row = self._conn.execute(
                "SELECT owner FROM task_leases WHERE task_id = ? AND expires > ?",
                (task_id, time.time()),
            ).fetchone()
        return str(row[0]) if row else None

    @contextmanager
    def held(self, task_id: str) -> Iterator[None]:
        """Run the block holding the task's lease, or raise TaskBusy at once."""
        owner = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
        if holder := self.claim(task_id, owner):
            raise TaskBusy(f"Task {task_id} is running in another TAW process ({holder})")
        done = threading.Event()
        beat = threading.Thread(target=self._keep, args=(task_id, owner, done), daemon=True,
                                name="taw-lease")  # fmt: skip
        beat.start()
        try:
            yield
        finally:
            done.set()
            beat.join(timeout=5)
            self.release(task_id, owner)

    def _keep(self, task_id: str, owner: str, done: threading.Event) -> None:
        while not done.wait(self.renew_s):
            if not self.renew(task_id, owner):  # expired while this process was asleep
                _log.warning("Lost the lease on task %s; another process may run it", task_id)
                return

    def close(self) -> None:
        with self._lock:
            self._conn.close()
