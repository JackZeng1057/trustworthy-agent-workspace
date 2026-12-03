"""SQLite store for skill proposals, approved skill versions and pack switches (design.md 5.10).

Shares the event store's file. Each row keeps its record as one JSON document;
the other columns exist only to look rows up.
"""

from __future__ import annotations

import threading
from pathlib import Path

from taw.adapters.sqlite_db import open_sqlite
from taw.domain.skills import PublishedSkill, SkillProposal

_SCHEMA = """
CREATE TABLE IF NOT EXISTS skill_proposals (
  id TEXT PRIMARY KEY,
  task_id TEXT,
  status TEXT NOT NULL,
  created REAL NOT NULL,
  record TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS skills (
  name TEXT NOT NULL,
  version INTEGER NOT NULL,
  record TEXT NOT NULL,
  PRIMARY KEY (name, version)
);
CREATE TABLE IF NOT EXISTS skill_packs (
  pack TEXT PRIMARY KEY,
  enabled INTEGER NOT NULL,
  at REAL NOT NULL
);
"""


class SqliteSkillStore:
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.Lock()
        self._conn = open_sqlite(path)
        self._conn.executescript(_SCHEMA)

    def save_proposal(self, proposal: SkillProposal) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO skill_proposals VALUES (?, ?, ?, ?, ?)",
                (
                    proposal.id,
                    proposal.draft.task_id,
                    proposal.status,
                    proposal.created,
                    proposal.model_dump_json(),
                ),
            )

    def get_proposal(self, proposal_id: str) -> SkillProposal | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT record FROM skill_proposals WHERE id = ?", (proposal_id,)
            ).fetchone()
        return None if row is None else SkillProposal.model_validate_json(row[0])

    def proposals(
        self, *, task_id: str | None = None, status: str | None = None, limit: int = 100
    ) -> list[SkillProposal]:
        """Newest first, optionally one task's or one status."""
        clauses, values = [], []
        for column, value in (("task_id", task_id), ("status", status)):
            if value is not None:
                clauses.append(f"{column} = ?")
                values.append(value)
        where = f"WHERE {' AND '.join(clauses)} " if clauses else ""
        query = (
            f"SELECT record FROM skill_proposals {where}"  # noqa: S608
            "ORDER BY created DESC, rowid DESC LIMIT ?"
        )
        with self._lock:
            rows = self._conn.execute(query, (*values, limit)).fetchall()
        return [SkillProposal.model_validate_json(row[0]) for row in rows]

    def save_skill(self, skill: PublishedSkill) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO skills VALUES (?, ?, ?)",
                (skill.name, skill.version, skill.model_dump_json()),
            )

    def versions(self, name: str | None = None) -> list[PublishedSkill]:
        """Every version, by name then newest first; every status, so history stays visible."""
        where, values = ("WHERE name = ? ", (name,)) if name else ("", ())
        query = f"SELECT record FROM skills {where}ORDER BY name, version DESC"  # noqa: S608
        with self._lock:
            rows = self._conn.execute(query, values).fetchall()
        return [PublishedSkill.model_validate_json(row[0]) for row in rows]

    def pack_switches(self) -> dict[str, bool]:
        with self._lock:
            rows = self._conn.execute("SELECT pack, enabled FROM skill_packs").fetchall()
        return {str(pack): bool(enabled) for pack, enabled in rows}

    def set_pack(self, pack: str, enabled: bool, at: float) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO skill_packs VALUES (?, ?, ?)", (pack, int(enabled), at)
            )

    def close(self) -> None:
        self._conn.close()
