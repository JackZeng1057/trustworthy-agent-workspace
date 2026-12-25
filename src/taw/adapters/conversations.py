"""Saved conversations for the chat page: which tasks belong together, in order (design.md 5.5).

A conversation is only a list of task ids with a title and a workspace. Questions,
answers and steps stay in the event store; removing a conversation leaves them there.
"""

from __future__ import annotations

import threading
import time
import unicodedata
import uuid
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from taw.adapters.sqlite_db import open_sqlite

_SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  workspace TEXT,
  created REAL NOT NULL,
  updated REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS conversations_recent ON conversations(updated DESC, id DESC);
CREATE TABLE IF NOT EXISTS conversation_tasks (
  conversation_id TEXT NOT NULL,
  position INTEGER NOT NULL,
  task_id TEXT NOT NULL UNIQUE,
  PRIMARY KEY (conversation_id, position)
);
"""
LIST_LIMIT = 200
TITLE_CHARS = 40


def title_from(question: str) -> str:
    """The question on one line; a long one is cut between words and ends in "…"."""
    text = " ".join(question.split())
    if len(text) <= TITLE_CHARS:
        return text
    room = TITLE_CHARS - 1
    cut = room
    while cut and not (_ends_word(text[cut - 1]) or _ends_word(text[cut])):
        cut -= 1
    if cut < room // 2:  # one very long word, such as a path: cut inside it
        cut = room
    return text[:cut].rstrip(" ,.;:，。；：、") + "…"


def _ends_word(char: str) -> bool:
    """A space, or a character of a script written without spaces (Chinese, Japanese)."""
    return char == " " or unicodedata.east_asian_width(char) in "WF"


class Conversation(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    title: str
    workspace: str | None
    created: float
    updated: float
    task_ids: tuple[str, ...] = ()


class ConversationStore:
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.Lock()
        self._conn = open_sqlite(path)
        self._conn.executescript(_SCHEMA)

    def create(self, title: str, workspace: str | None) -> Conversation:
        now = time.time()
        conversation = Conversation(
            id=str(uuid.uuid4()), title=title, workspace=workspace, created=now, updated=now
        )
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO conversations VALUES (?, ?, ?, ?, ?)",
                (conversation.id, title, workspace, now, now),
            )
        return conversation

    def add_task(self, conversation_id: str, task_id: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO conversation_tasks SELECT ?, COALESCE(MAX(position), 0) + 1, ? "
                "FROM conversation_tasks WHERE conversation_id = ?",
                (conversation_id, task_id, conversation_id),
            )
            self._conn.execute(
                "UPDATE conversations SET updated = ? WHERE id = ?", (time.time(), conversation_id)
            )

    def get(self, conversation_id: str) -> Conversation | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, title, workspace, created, updated FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if row is None:
                return None
            tasks = self._conn.execute(
                "SELECT task_id FROM conversation_tasks WHERE conversation_id = ? "
                "ORDER BY position",
                (conversation_id,),
            ).fetchall()
        return _conversation(row, tuple(t[0] for t in tasks))

    def all(
        self, limit: int = LIST_LIMIT, before: tuple[float, str] | None = None
    ) -> list[Conversation]:
        """Newest first, each with its task ids."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, title, workspace, created, updated FROM conversations "
                "WHERE (updated, id) < (?, ?) ORDER BY updated DESC, id DESC LIMIT ?",
                (*(before or (float("inf"), "")), limit),
            ).fetchall()
            if not rows:
                return []
            ids = [row[0] for row in rows]
            marks = ", ".join("?" for _ in ids)
            links = self._conn.execute(
                "SELECT conversation_id, task_id FROM conversation_tasks "  # noqa: S608
                f"WHERE conversation_id IN ({marks}) ORDER BY conversation_id, position",
                ids,
            ).fetchall()
        tasks: dict[str, list[str]] = {}
        for conversation_id, task_id in links:
            tasks.setdefault(conversation_id, []).append(task_id)
        return [_conversation(row, tuple(tasks.get(row[0], ()))) for row in rows]

    def rename(self, conversation_id: str, title: str) -> bool:
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "UPDATE conversations SET title = ? WHERE id = ?", (title, conversation_id)
            )
        return cursor.rowcount > 0

    def delete(self, conversation_id: str) -> bool:
        with self._lock, self._conn:
            self._conn.execute(
                "DELETE FROM conversation_tasks WHERE conversation_id = ?", (conversation_id,)
            )
            cursor = self._conn.execute(
                "DELETE FROM conversations WHERE id = ?", (conversation_id,)
            )
        return cursor.rowcount > 0

    def close(self) -> None:
        self._conn.close()


def _conversation(row: tuple[object, ...], task_ids: tuple[str, ...]) -> Conversation:
    keys = ("id", "title", "workspace", "created", "updated")
    return Conversation.model_validate({**dict(zip(keys, row, strict=True)), "task_ids": task_ids})
