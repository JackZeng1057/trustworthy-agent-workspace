"""Vector index over workspace chunks: FAISS search over vectors kept in SQLite (agent.md 5.2).

SQLite is the only persistent copy (one file per embedding model, so vectors
from different models never mix); the FAISS index lives in memory and is
rebuilt from it on open. Writes are transactional, so the two cannot drift.
Vectors are L2-normalised, so inner product is cosine similarity.
"""

from __future__ import annotations

import hashlib
import sqlite3
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import faiss
import numpy as np
import numpy.typing as npt

from taw_py.domain.retrieval import Chunk

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vectors (
  num INTEGER PRIMARY KEY AUTOINCREMENT, chunk_id TEXT NOT NULL UNIQUE, vector BLOB NOT NULL
);
"""


def _normalise(rows: Sequence[Sequence[float]]) -> npt.NDArray[np.float32]:
    matrix = np.asarray(rows, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return (matrix / np.where(norms == 0, 1, norms)).astype(np.float32)


class VectorIndex:
    def __init__(self, directory: str | Path, model_id: str) -> None:
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        name = "vectors-" + hashlib.sha256(model_id.encode()).hexdigest()[:16] + ".sqlite"
        self._conn = sqlite3.connect(str(directory / name), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._conn:
            self._conn.executescript(_SCHEMA)
            self._conn.execute("INSERT OR IGNORE INTO meta VALUES ('model_id', ?)", (model_id,))
        self._index: Any = None
        self._rebuild()

    def _dimension(self) -> int | None:
        row = self._conn.execute("SELECT value FROM meta WHERE key = 'dimension'").fetchone()
        return int(row[0]) if row else None

    def _rebuild(self) -> None:
        dimension = self._dimension()
        self._index = faiss.IndexIDMap2(faiss.IndexFlatIP(dimension)) if dimension else None
        rows = self._conn.execute("SELECT num, vector FROM vectors").fetchall()
        if rows and self._index is not None:
            matrix = np.vstack([np.frombuffer(blob, dtype=np.float32) for _, blob in rows])
            self._index.add_with_ids(matrix, np.asarray([num for num, _ in rows], dtype=np.int64))

    def ids(self) -> set[str]:
        with self._lock:
            return {row[0] for row in self._conn.execute("SELECT chunk_id FROM vectors")}

    def upsert(self, chunks: Sequence[Chunk], embeddings: Sequence[Sequence[float]]) -> None:
        if not chunks:
            return
        matrix = _normalise(embeddings)
        with self._lock, self._conn:
            dimension = self._dimension()
            if dimension is None:
                self._conn.execute(
                    "INSERT INTO meta VALUES ('dimension', ?)", (str(matrix.shape[1]),)
                )
                self._index = faiss.IndexIDMap2(faiss.IndexFlatIP(matrix.shape[1]))
            elif dimension != matrix.shape[1]:
                raise ValueError(f"Embedding size {matrix.shape[1]} != index size {dimension}")
            self._apply(
                [c.id for c in chunks],
                lambda: self._conn.executemany(
                    "INSERT INTO vectors (chunk_id, vector) VALUES (?, ?)",
                    [(c.id, row.tobytes()) for c, row in zip(chunks, matrix, strict=True)],
                ),
                matrix,
            )

    def delete(self, ids: Sequence[str]) -> None:
        if ids:
            with self._lock, self._conn:
                self._apply(list(ids), lambda: None, None)

    def _apply(self, ids: list[str], insert: Any, matrix: npt.NDArray[np.float32] | None) -> None:
        """Replace or remove `ids` in SQLite and in memory; on any error rebuild from SQLite."""
        try:
            old = self._nums(ids)
            if old and self._index is not None:
                self._index.remove_ids(np.asarray(list(old.values()), dtype=np.int64))
            self._conn.executemany("DELETE FROM vectors WHERE chunk_id = ?", [(i,) for i in ids])
            insert()
            if matrix is not None:
                new = self._nums(ids)
                self._index.add_with_ids(matrix, np.asarray([new[i] for i in ids], dtype=np.int64))
        except BaseException:
            self._conn.rollback()
            self._rebuild()
            raise

    def _nums(self, ids: list[str]) -> dict[str, int]:
        found: dict[str, int] = {}
        for start in range(0, len(ids), 500):
            part = ids[start : start + 500]
            marks = ",".join("?" * len(part))
            rows = self._conn.execute(
                f"SELECT chunk_id, num FROM vectors WHERE chunk_id IN ({marks})",  # noqa: S608
                part,
            )
            found.update(rows.fetchall())
        return found

    def search(self, embedding: Sequence[float], limit: int) -> list[str]:
        """Chunk ids, most similar first."""
        with self._lock:
            if self._index is None or self._index.ntotal == 0:
                return []
            _, found = self._index.search(_normalise([embedding]), limit)
            nums = [int(n) for n in found[0] if n >= 0]
            if not nums:
                return []
            marks = ",".join("?" * len(nums))
            rows = self._conn.execute(
                f"SELECT num, chunk_id FROM vectors WHERE num IN ({marks})",  # noqa: S608
                nums,
            ).fetchall()
        by_num = dict(rows)
        return [by_num[n] for n in nums if n in by_num]

    def close(self) -> None:
        with self._lock:
            self._conn.close()
