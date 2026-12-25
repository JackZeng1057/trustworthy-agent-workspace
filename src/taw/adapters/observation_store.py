"""SQLite store for what each finished task says about its model (design.md 5.8)."""

from __future__ import annotations

import threading
from pathlib import Path

from taw.adapters.sqlite_db import open_sqlite
from taw.domain.models import Observation

_SCHEMA = """
CREATE TABLE IF NOT EXISTS model_observations (
  task_id TEXT PRIMARY KEY,
  category TEXT NOT NULL,
  observed_at REAL NOT NULL,
  record TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS observation_recent ON model_observations(
  category, json_extract(record,'$.model_id'), observed_at DESC, task_id DESC
);
"""


class SqliteObservationStore:
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.Lock()
        self._conn = open_sqlite(path)
        self._conn.executescript(_SCHEMA)

    def record(self, observation: Observation) -> None:
        """One row per task; a resumed task replaces its earlier row, keeping any verdict."""
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            row = self._conn.execute(
                "SELECT record FROM model_observations WHERE task_id = ?", (observation.task_id,)
            ).fetchone()
            if row is not None and observation.quality is None:
                earlier = Observation.model_validate_json(row[0])
                observation = observation.model_copy(
                    update={"quality": earlier.quality, "source": earlier.source}
                )
            self._conn.execute(
                "INSERT OR REPLACE INTO model_observations VALUES (?, ?, ?, ?)",
                (
                    observation.task_id,
                    observation.category,
                    observation.observed_at,
                    observation.model_dump_json(),
                ),
            )

    def judge(self, task_id: str, quality: float) -> bool:
        """Attach a person's verdict to a task's observation; False when there is none."""
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            row = self._conn.execute(
                "SELECT record FROM model_observations WHERE task_id = ?", (task_id,)
            ).fetchone()
            if row is None:
                return False
            judged = Observation.model_validate_json(row[0]).model_copy(
                update={"quality": quality, "source": "feedback"}
            )
            self._conn.execute(
                "UPDATE model_observations SET record = ? WHERE task_id = ?",
                (judged.model_dump_json(), task_id),
            )
        return True

    def observations(self, category: str | None = None) -> list[Observation]:
        query = "SELECT record FROM model_observations"
        values: tuple[str, ...] = ()
        if category is not None:
            query, values = f"{query} WHERE category = ?", (category,)
        with self._lock:
            rows = self._conn.execute(f"{query} ORDER BY observed_at", values).fetchall()
        return [Observation.model_validate_json(row[0]) for row in rows]

    def recent(self, category: str | None, limit: int) -> list[Observation]:
        """One consistent snapshot. Limit each model/category separately, including ties."""
        with self._lock, self._conn:
            self._conn.execute("BEGIN")
            groups = self._conn.execute(
                "SELECT DISTINCT category, json_extract(record,'$.model_id') "
                "FROM model_observations WHERE ? IS NULL OR category = ?",
                (category, category),
            ).fetchall()
            rows = [
                row
                for kind, model in groups
                for row in self._conn.execute(
                    "SELECT record FROM model_observations WHERE category = ? "
                    "AND json_extract(record,'$.model_id') = ? "
                    "ORDER BY observed_at DESC, task_id DESC LIMIT ?",
                    (kind, model, limit),
                )
            ]
        return [Observation.model_validate_json(row[0]) for row in rows]

    def close(self) -> None:
        self._conn.close()
