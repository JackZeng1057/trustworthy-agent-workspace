"""SQLite event log and artifact store (agent.md 4.2). One file, WAL mode."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from pathlib import Path
from typing import Any

from taw_py.domain.events import Artifact, Event, EventType

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  task_id TEXT NOT NULL,
  sequence INTEGER NOT NULL,
  type TEXT NOT NULL,
  payload TEXT NOT NULL,
  PRIMARY KEY (task_id, sequence)
);
CREATE TABLE IF NOT EXISTS artifacts (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL,
  media_type TEXT NOT NULL,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  content_hash TEXT NOT NULL
);
"""


class SqliteStore:
    """Implements EventStore and ArtifactStore over one connection."""

    def __init__(self, path: str | Path) -> None:
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(_SCHEMA)

    def append(self, task_id: str, type_: EventType, payload: dict[str, Any]) -> Event:
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(sequence), 0) + 1 FROM events WHERE task_id = ?", (task_id,)
            ).fetchone()
            sequence = int(row[0])
            self._conn.execute(
                "INSERT INTO events VALUES (?, ?, ?, ?)",
                (task_id, sequence, type_, json.dumps(payload, ensure_ascii=False)),
            )
        return Event(task_id=task_id, sequence=sequence, type=type_, payload=payload)

    def events(self, task_id: str) -> list[Event]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT sequence, type, payload FROM events WHERE task_id = ? ORDER BY sequence",
                (task_id,),
            ).fetchall()
        return [
            Event(task_id=task_id, sequence=seq, type=type_, payload=json.loads(payload))
            for seq, type_, payload in rows
        ]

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

    def answer(self, task_id: str) -> str | None:
        """The task's final answer, if it finished with one."""
        with self._lock:
            row = self._conn.execute(
                "SELECT content FROM artifacts WHERE task_id = ? AND role = 'answer' "
                "ORDER BY rowid DESC LIMIT 1",
                (task_id,),
            ).fetchone()
        return None if row is None else str(row[0])

    def close(self) -> None:
        self._conn.close()
