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
import sqlite3
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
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


class TaskLeaseLost(TaskBusy):
    """This run can no longer act on the task."""


@dataclass(frozen=True)
class TaskLease:
    leases: TaskLeases
    task_id: str
    owner: str

    def check(self) -> None:
        if not self.leases.owns(self.task_id, self.owner):
            raise TaskLeaseLost(f"Lost execution ownership of task {self.task_id}")

    @contextmanager
    def protect(self) -> Iterator[None]:
        """Keep ownership stable during a short operation outside the lease database."""
        with self.leases._transaction():
            if not self.leases._owns(self.task_id, self.owner):
                raise TaskLeaseLost(f"Lost execution ownership of task {self.task_id}")
            yield


class TaskLeases:
    def __init__(self, path: str | Path, ttl_s: float = TTL_S, renew_s: float = RENEW_S) -> None:
        self._conn = open_sqlite(path)
        self._lock = threading.RLock()
        self.ttl_s, self.renew_s = ttl_s, renew_s
        with self._lock, self._conn:
            self._conn.executescript(_SCHEMA)

    def claim(self, task_id: str, owner: str) -> str | None:
        """Take the task's lease; None when taken, else the live holder that has it."""
        with self._transaction():
            now = time.time()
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
        """Extend this owner's lease; False once another process has claimed the task."""
        with self._transaction():
            return self._owns(task_id, owner)

    def owns(self, task_id: str, owner: str) -> bool:
        """Whether the task is still this owner's to run (extending the lease when it is)."""
        with self._transaction():
            return self._owns(task_id, owner)

    def _owns(self, task_id: str, owner: str) -> bool:
        """Inside a transaction. A lease that expired while this process slept (a closed lid)
        is still this owner's unless another process claimed the task meanwhile: a claim
        replaces the row, so the sleeper finds another owner and stops, and otherwise the
        task simply carries on after the wake (2026-12-01)."""
        cursor = self._conn.execute(
            "UPDATE task_leases SET expires = ? WHERE task_id = ? AND owner = ?",
            (time.time() + self.ttl_s, task_id, owner),
        )
        return cursor.rowcount == 1

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            yield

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
    def held(self, task_id: str) -> Iterator[TaskLease]:
        """Run the block holding the task's lease, or raise TaskBusy at once."""
        owner = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
        if holder := self.claim(task_id, owner):
            raise TaskBusy(f"Task {task_id} is running in another TAW process ({holder})")
        done = threading.Event()
        beat = threading.Thread(target=self._keep, args=(task_id, owner, done), daemon=True,
                                name="taw-lease")  # fmt: skip
        beat.start()
        try:
            yield TaskLease(self, task_id, owner)
        finally:
            done.set()
            beat.join(timeout=5)
            self.release(task_id, owner)

    def _keep(self, task_id: str, owner: str, done: threading.Event) -> None:
        while not done.wait(self.renew_s):
            try:
                if self.renew(task_id, owner):
                    continue
            except sqlite3.OperationalError:
                _log.warning("Could not renew the lease on task %s", task_id, exc_info=True)
                continue
            _log.warning("Lost the lease on task %s; stopping at the next check", task_id)
            return

    def close(self) -> None:
        with self._lock:
            self._conn.close()
