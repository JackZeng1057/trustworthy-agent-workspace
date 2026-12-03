"""Workspace retrieval: chunks, hits, fusion and the model ports (design.md 5.2).

Pure Python. Index engines (SQLite FTS5, Chroma) and embedding / reranking
models are adapters behind the protocols here; nothing in this module knows them.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict

MAX_CHUNK_CHARS = 1_200
RRF_K = 60  # the usual constant for reciprocal rank fusion

Source = Literal["keyword", "vector"]
Mode = Literal["keyword", "vector", "hybrid"]


class Chunk(BaseModel):
    """A run of whole lines from one file; the id changes when the text does."""

    model_config = ConfigDict(frozen=True)

    id: str
    path: str
    start_line: int
    end_line: int
    text: str


class Hit(BaseModel):
    model_config = ConfigDict(frozen=True)

    chunk: Chunk
    score: float
    matched_by: tuple[Source, ...]
    reranked: bool = False


class SearchResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    mode: Mode
    hits: tuple[Hit, ...]
    files: int
    chunks: int
    changed_files: int


class Embedder(Protocol):
    @property
    def model_id(self) -> str: ...

    def embed(self, texts: Sequence[str], *, query: bool) -> list[list[float]]: ...


class Reranker(Protocol):
    @property
    def model_id(self) -> str: ...

    def score(self, query: str, texts: Sequence[str]) -> list[float]: ...


class Searcher(Protocol):
    """What the `search_workspace` tool needs; the harness provides one per workspace."""

    def search(self, query: str, top_k: int) -> SearchResult: ...


def chunk_id(path: str, start_line: int, text: str) -> str:
    return hashlib.sha256(f"{path}\0{start_line}\0{text}".encode()).hexdigest()[:24]


def chunk_file(path: str, text: str, max_chars: int = MAX_CHUNK_CHARS) -> list[Chunk]:
    """Group whole lines up to `max_chars`; a longer single line is split in place."""
    pieces = [
        (number, line[i : i + max_chars])
        for number, line in enumerate(text.splitlines(), start=1)
        for i in range(0, max(len(line), 1), max_chars)
    ]
    groups: list[list[tuple[int, str]]] = []
    size = 0
    for number, piece in pieces:
        if not groups or size + len(piece) + 1 > max_chars:
            groups.append([])
            size = 0
        groups[-1].append((number, piece))
        size += len(piece) + 1
    chunks = []
    for group in groups:
        body = "\n".join(piece for _, piece in group)
        if body.strip():
            start, end = group[0][0], group[-1][0]
            chunks.append(
                Chunk(
                    id=chunk_id(path, start, body),
                    path=path,
                    start_line=start,
                    end_line=end,
                    text=body,
                )
            )
    return chunks


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[str]], k: int = RRF_K
) -> list[tuple[str, float]]:
    """Merge ranked id lists by the sum of 1 / (k + rank); ties keep first-seen order."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda pair: -pair[1])
