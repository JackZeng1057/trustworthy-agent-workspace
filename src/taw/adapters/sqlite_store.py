"""SQLite event log and artifact store (design.md 4.2). One file, WAL mode."""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
import uuid
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any

from taw.adapters.sqlite_db import open_sqlite
from taw.domain.events import Artifact, Event, EventType

_log = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  task_id TEXT NOT NULL,
  sequence INTEGER NOT NULL,
  type TEXT NOT NULL,
  payload TEXT NOT NULL,
  at REAL NOT NULL DEFAULT 0,
  PRIMARY KEY (task_id, sequence)
);
CREATE INDEX IF NOT EXISTS events_first ON events(sequence) WHERE sequence = 1;
CREATE TABLE IF NOT EXISTS artifacts (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL,
  media_type TEXT NOT NULL,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  content_hash TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS artifacts_task ON artifacts(task_id);
"""

# Only after upgrading databases that predate the timestamp column.
_USAGE_INDEXES = """
CREATE INDEX IF NOT EXISTS events_completed_time ON events(at) WHERE type='model.completed';
CREATE INDEX IF NOT EXISTS events_failed_time ON events(at) WHERE type='model.failed';
"""


class SqliteStore:
    """Implements EventStore and ArtifactStore over one connection."""

    def __init__(self, path: str | Path) -> None:
        self._lock = threading.Lock()
        self._conn = open_sqlite(path)
        self._conn.executescript(_SCHEMA)
        columns = {row[1] for row in self._conn.execute("PRAGMA table_info(events)")}
        if "at" not in columns:  # stores created before M6
            self._conn.execute("ALTER TABLE events ADD COLUMN at REAL NOT NULL DEFAULT 0")
        self._conn.executescript(_USAGE_INDEXES)
        self._listeners: list[Callable[[Event], None]] = []

    def listen(self, listener: Callable[[Event], None]) -> Callable[[], None]:
        """Call `listener` on every appended event; returns an idempotent unsubscribe."""
        with self._lock:
            self._listeners.append(listener)

        def unsubscribe() -> None:
            with self._lock:
                if listener in self._listeners:
                    self._listeners.remove(listener)

        return unsubscribe

    def append(self, task_id: str, type_: EventType, payload: dict[str, Any]) -> Event:
        encoded = json.dumps(payload, ensure_ascii=False)
        with self._lock:
            with self._conn:
                # Other runtimes can append to this task between the SELECT and INSERT.
                self._conn.execute("BEGIN IMMEDIATE")
                row = self._conn.execute(
                    "SELECT COALESCE(MAX(sequence), 0) + 1 FROM events WHERE task_id = ?",
                    (task_id,),
                ).fetchone()
                sequence, at = int(row[0]), time.time()
                self._conn.execute(
                    "INSERT INTO events (task_id, sequence, type, payload, at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (task_id, sequence, type_, encoded, at),
                )
            listeners = list(self._listeners)
        event = Event(task_id=task_id, sequence=sequence, type=type_, payload=payload, at=at)
        for listener in listeners:
            try:
                listener(event)
            except Exception:
                _log.exception("Event listener failed for %s (%s)", type_, task_id)
        return event

    def events(self, task_id: str, after: int = 0, *, limit: int | None = None) -> list[Event]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT sequence, type, payload, at FROM events WHERE task_id = ? AND sequence > ? "
                "ORDER BY sequence LIMIT ?",
                (task_id, after, limit if limit is not None else -1),
            ).fetchall()
        return [
            Event(task_id=task_id, sequence=seq, type=type_, payload=json.loads(payload), at=at)
            for seq, type_, payload, at in rows
        ]

    def progress_history(self, task_id: str, after: int, through: int, limit: int) -> list[Event]:
        """Only state needed on reconnect, never old tool results and artifact bodies."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT sequence, type, payload, at FROM events "
                "WHERE task_id = ? AND sequence > ? AND sequence <= ? AND type IN "
                "('model.requested','model.completed','helpers.started','helpers.finished',"
                "'answer.checked') ORDER BY sequence LIMIT ?",
                (task_id, after, through, limit),
            ).fetchall()
        return [
            Event(task_id=task_id, sequence=seq, type=type_, payload=json.loads(payload), at=at)
            for seq, type_, payload, at in rows
        ]

    def first_event(self, task_id: str) -> Event | None:
        """The earliest event for `task_id`, without loading the rest of the log."""
        with self._lock:
            row = self._conn.execute(
                "SELECT sequence, type, payload, at FROM events WHERE task_id = ? "
                "ORDER BY sequence ASC LIMIT 1",
                (task_id,),
            ).fetchone()
        if row is None:
            return None
        seq, type_, payload, at = row
        return Event(task_id=task_id, sequence=seq, type=type_, payload=json.loads(payload), at=at)

    def last_event(self, task_id: str, types: Collection[EventType] | None = None) -> Event | None:
        """The latest event for `task_id`, optionally filtered to `types`."""
        with self._lock:
            if types:
                placeholders = ", ".join("?" for _ in types)
                query = (
                    "SELECT sequence, type, payload, at FROM events "  # noqa: S608
                    f"WHERE task_id = ? AND type IN ({placeholders}) "
                    "ORDER BY sequence DESC LIMIT 1"
                )
                row = self._conn.execute(query, (task_id, *types)).fetchone()
            else:
                row = self._conn.execute(
                    "SELECT sequence, type, payload, at FROM events WHERE task_id = ? "
                    "ORDER BY sequence DESC LIMIT 1",
                    (task_id,),
                ).fetchone()
        if row is None:
            return None
        seq, type_, payload, at = row
        return Event(task_id=task_id, sequence=seq, type=type_, payload=json.loads(payload), at=at)

    def save_artifact(self, task_id: str, content: str, *, media_type: str, role: str) -> Artifact:
        artifact = Artifact.model_validate(
            {
                "id": str(uuid.uuid4()),
                "task_id": task_id,
                "media_type": media_type,
                "content": content,
                "content_hash": hashlib.sha256(content.encode()).hexdigest(),
                "role": role,
            }
        )
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO artifacts VALUES (?, ?, ?, ?, ?, ?)",
                (artifact.id, task_id, media_type, role, content, artifact.content_hash),
            )
        return artifact

    def get_artifact(self, artifact_id: str) -> Artifact | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, task_id, media_type, role, content, content_hash "
                "FROM artifacts WHERE id = ?",
                (artifact_id,),
            ).fetchone()
        if row is None:
            return None
        keys = ("id", "task_id", "media_type", "role", "content", "content_hash")
        return Artifact.model_validate(dict(zip(keys, row, strict=True)))

    def tasks(self, limit: int = 30) -> list[str]:
        """Task ids, newest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT task_id FROM events WHERE sequence = 1 ORDER BY rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [str(row[0]) for row in rows]

    def artifacts(self, task_id: str) -> list[tuple[str, str, int]]:
        """(id, role, characters) of a task's stored artifacts, oldest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, role, length(content) FROM artifacts WHERE task_id = ? ORDER BY rowid",
                (task_id,),
            ).fetchall()
        return [(str(i), str(r), int(n)) for i, r, n in rows]

    def answer(self, task_id: str) -> str | None:
        """The task's final answer, if it finished with one."""
        with self._lock:
            row = self._conn.execute(
                "SELECT content FROM artifacts WHERE task_id = ? AND role = 'answer' "
                "ORDER BY rowid DESC LIMIT 1",
                (task_id,),
            ).fetchone()
        return None if row is None else str(row[0])

    def provider_usage(self, since: float) -> dict[str, dict[str, Any]]:
        """Per provider profile since `since`: calls, tokens, failures and the latest of each."""
        done = (
            "SELECT json_extract(payload, '$.provider') AS p, count(*), "
            "sum(json_extract(payload, '$.usage.input_tokens')), "
            "sum(json_extract(payload, '$.usage.cached_input_tokens')), "
            "sum(json_extract(payload, '$.usage.output_tokens')), max(at) "
            "FROM events WHERE type = 'model.completed' AND at >= ? AND p != '' GROUP BY p"
        )
        failed = (  # SQLite takes the other columns from the row holding max(at)
            "SELECT json_extract(payload, '$.provider') AS p, count(*), max(at), "
            "json_extract(payload, '$.error') FROM events "
            "WHERE type = 'model.failed' AND at >= ? AND p != '' GROUP BY p"
        )
        with self._lock:
            ok, bad = (self._conn.execute(sql, (since,)).fetchall() for sql in (done, failed))
        found: dict[str, dict[str, Any]] = {}
        for name, calls, given, cached, wrote, last in ok:
            found[name] = {
                "calls": calls,
                "input_tokens": given or 0,
                "output_tokens": wrote or 0,
                "cached_input_tokens": cached or 0,
                "last_ok": last,
            }
        for name, count, last, error in bad:
            found.setdefault(name, {"calls": 0}).update(
                failures=count, last_failure=last, last_error=error
            )
        return found

    def close(self) -> None:
        self._conn.close()
