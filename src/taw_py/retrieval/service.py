"""Keyword + vector retrieval with fusion and optional reranking (agent.md 5.2).

Keyword search always runs. Vector search runs only when an `Embedder` is
configured, reranking only when a `Reranker` is: without model weights the
service degrades to keyword search instead of failing.
"""

from __future__ import annotations

import hashlib
import threading
from pathlib import Path

from taw_py.adapters.keyword_index import KeywordIndex, SyncReport
from taw_py.adapters.vector_index import VectorIndex
from taw_py.adapters.workspace import Workspace
from taw_py.domain.retrieval import (
    Embedder,
    Hit,
    Mode,
    Reranker,
    SearchResult,
    Source,
    reciprocal_rank_fusion,
)

CANDIDATES = 20
EMBED_BATCH = 32


class Retriever:
    def __init__(
        self,
        workspace: Workspace,
        keyword: KeywordIndex,
        vector: VectorIndex | None = None,
        embedder: Embedder | None = None,
        reranker: Reranker | None = None,
    ) -> None:
        if (vector is None) != (embedder is None):
            raise ValueError("A vector index needs an embedder, and the other way round")
        self.workspace, self.keyword, self.vector = workspace, keyword, vector
        self.embedder, self.reranker = embedder, reranker
        self._vectors_checked = False

    @property
    def default_mode(self) -> Mode:
        return "hybrid" if self.vector else "keyword"

    def sync(self) -> SyncReport:
        report = self.keyword.sync(self.workspace)
        if self.vector and self.embedder and (report.changed_files or not self._vectors_checked):
            self._sync_vectors(self.vector, self.embedder)
            self._vectors_checked = True
        return report

    def _sync_vectors(self, vector: VectorIndex, embedder: Embedder) -> None:
        chunks = self.keyword.chunks()
        wanted = {c.id for c in chunks}
        have = vector.ids()
        vector.delete(sorted(have - wanted))
        missing = [c for c in chunks if c.id not in have]
        for start in range(0, len(missing), EMBED_BATCH):
            batch = missing[start : start + EMBED_BATCH]
            vector.upsert(batch, embedder.embed([c.text for c in batch], query=False))

    def search(self, query: str, top_k: int = 5, mode: Mode | None = None) -> SearchResult:
        report = self.sync()
        mode = mode or self.default_mode
        if mode != "keyword" and not self.vector:
            raise ValueError(f"Mode {mode} needs an embedding model; none is configured")
        rankings: dict[Source, list[str]] = {}
        if mode in ("keyword", "hybrid"):
            rankings["keyword"] = self.keyword.search(query, CANDIDATES)
        if mode in ("vector", "hybrid") and self.vector and self.embedder:
            embedding = self.embedder.embed([query], query=True)[0]
            rankings["vector"] = self.vector.search(embedding, CANDIDATES)
        fused = reciprocal_rank_fusion(list(rankings.values()))[:CANDIDATES]
        chunks = self.keyword.chunks([item for item, _ in fused])
        scores = dict(fused)
        ranked = [(c, scores[c.id]) for c in chunks]
        if self.reranker and ranked:
            reranked = self.reranker.score(query, [c.text for c, _ in ranked])
            ranked = sorted(zip([c for c, _ in ranked], reranked, strict=True), key=lambda p: -p[1])
        hits = tuple(
            Hit(chunk=c, score=round(score, 6), reranked=self.reranker is not None,
                matched_by=tuple(s for s, ids in rankings.items() if c.id in ids))
            for c, score in ranked[:top_k]
        )  # fmt: skip
        return SearchResult(mode=mode, hits=hits, files=report.files, chunks=report.chunks,
                            changed_files=report.changed_files)  # fmt: skip


class Retrieval:
    """One `Retriever` per workspace, with indexes under `index_dir`, reused across tasks."""

    def __init__(
        self,
        index_dir: str | Path,
        embedder: Embedder | None = None,
        reranker: Reranker | None = None,
    ) -> None:
        self.index_dir, self.embedder, self.reranker = Path(index_dir), embedder, reranker
        self._open: dict[str, Retriever] = {}
        self._lock = threading.Lock()

    @property
    def mode_label(self) -> str:
        """For people: which kinds of search are available."""
        if self.embedder is None:
            return "关键词"
        return "关键词 + 向量 + 重排" if self.reranker else "关键词 + 向量"

    def for_workspace(self, root: str) -> Retriever:
        workspace = Workspace(root)
        key = str(workspace.root)
        with self._lock:
            if key not in self._open:
                home = self.index_dir / hashlib.sha256(key.encode()).hexdigest()[:16]
                vector = (
                    VectorIndex(home / "vectors", self.embedder.model_id) if self.embedder else None
                )
                self._open[key] = Retriever(
                    workspace, KeywordIndex(home / "keyword.sqlite"), vector,
                    self.embedder, self.reranker,
                )  # fmt: skip
            return self._open[key]

    def close(self) -> None:
        with self._lock:
            for retriever in self._open.values():
                retriever.keyword.close()
                if retriever.vector:
                    retriever.vector.close()
            self._open.clear()
