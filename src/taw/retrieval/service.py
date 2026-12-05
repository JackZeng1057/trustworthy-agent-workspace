"""Keyword + vector retrieval with fusion and optional reranking (design.md 5.2).

Keyword search always runs. Vector search runs only when an `Embedder` is
configured, reranking only when a `Reranker` is: without model weights the
service degrades to keyword search instead of failing.

Speed (design.md 9.39): embedding a workspace on the CPU takes tens of seconds, so
vectors are built in the background and a search does not wait for them: until they
are ready it answers by keyword. Reranking scores only a few short passages.
A large workspace stays keyword-only (design.md 9.40): django's 12,730 chunks took about
7.5 minutes to embed, longer than a task, and the busy CPU slowed every tool meanwhile.
"""

from __future__ import annotations

import contextlib
import hashlib
import threading
from collections.abc import Sequence
from pathlib import Path

from taw.adapters.keyword_index import KeywordIndex, SyncReport
from taw.adapters.vector_index import VectorIndex
from taw.adapters.workspace import Workspace
from taw.domain.retrieval import (
    Chunk,
    Embedder,
    Hit,
    Mode,
    Reranker,
    SearchResult,
    Source,
    reciprocal_rank_fusion,
)
from taw.i18n import t

CANDIDATES = 20
EMBED_BATCH = 16  # small batches: closing waits for at most one
# A cross-encoder on the CPU costs about 5 s for 8 passages of 300 characters (9.39).
RERANK_CANDIDATES = 8
RERANK_CHARS = 300
VECTOR_CHUNKS = 2_000  # about 70 s of embedding on this CPU; more stays keyword-only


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
        self._too_large = False  # vectors skipped until asked for by name
        self._state = threading.Lock()
        self._pending: list[Chunk] | None = None
        self._ready = threading.Event()
        # Set when indexing stops for any reason; `_failure` says why when it failed.
        self._settled = threading.Event()
        self._failure = ""
        self._stop = threading.Event()
        self._worker: threading.Thread | None = None

    @property
    def default_mode(self) -> Mode:
        return "hybrid" if self.vector else "keyword"

    @property
    def vectors_ready(self) -> bool:
        """Vectors match the files; never while the workspace is past VECTOR_CHUNKS, whose
        vectors (built when it was smaller) would be stale."""
        return self._ready.is_set() and not self._too_large

    def sync(self) -> SyncReport:
        report = self.keyword.sync(self.workspace)
        if self.vector and (report.changed_files or not self._vectors_checked):
            self._vectors_checked = True
            chunks = self.keyword.chunks()
            self._too_large = len(chunks) > VECTOR_CHUNKS
            if not self._too_large:
                self._index(chunks)
        return report

    def wait_for_vectors(self, timeout_s: float | None = None) -> bool:
        """Block until the vectors match the files (True), or the timeout passes; False
        at once when the workspace is too large to embed by default."""
        if self._too_large:
            return False
        if not self.vector:
            return True
        self._settled.wait(timeout_s)  # an indexing error ends the wait too (2026-12-01)
        return self._ready.is_set()

    def _index(self, chunks: list[Chunk]) -> None:
        with self._state:
            self._pending = chunks
            self._ready.clear()
            self._settled.clear()
            self._failure = ""
            if self._worker is not None:
                return  # the running worker picks up the newest chunks next
            self._worker = threading.Thread(target=self._work, name="taw-vectors", daemon=True)
            self._worker.start()

    def _work(self) -> None:
        try:
            while not self._stop.is_set():
                with self._state:
                    chunks, self._pending = self._pending, None
                    if chunks is None:
                        self._ready.set()
                        self._finish()
                        return
                self._sync_vectors(chunks)
        except Exception as error:  # search falls back to keywords; not a task failure
            with self._state:
                self._pending, self._failure = None, str(error)[:300] or type(error).__name__
                self._finish()
            return
        with self._state:  # stopped (closing)
            self._finish()

    def _finish(self) -> None:
        """The worker is done (the caller holds `_state`): the next `_index` starts another,
        and whoever waits stops waiting. Cleared under the lock, so chunks handed over while
        the worker was on its way out are never left without one."""
        self._worker = None
        self._settled.set()

    def _sync_vectors(self, chunks: list[Chunk]) -> None:
        assert self.vector and self.embedder  # only called when both exist
        wanted = {c.id for c in chunks}
        have = self.vector.ids()
        self.vector.delete(sorted(have - wanted))
        missing = [c for c in chunks if c.id not in have]
        for start in range(0, len(missing), EMBED_BATCH):
            if self._stop.is_set():
                return
            batch = missing[start : start + EMBED_BATCH]
            self.vector.upsert(batch, self.embedder.embed([c.text for c in batch], query=False))

    def search(self, query: str, top_k: int = 5, mode: Mode | None = None) -> SearchResult:
        report = self.sync()
        if mode is None:  # the default never waits: keywords until the vectors are ready
            mode = "hybrid" if self.vector and self.vectors_ready else "keyword"
        elif mode != "keyword":
            if not self.vector:
                raise ValueError(f"Mode {mode} needs an embedding model; none is configured")
            if self._too_large:  # asked for by name: embed even a large workspace
                self._too_large = False
                self._index(self.keyword.chunks())
            if not self.wait_for_vectors():  # asked for by name: the caller wants vectors
                raise ValueError(f"The vector index could not be built: {self._failure}")
        rankings: dict[Source, list[str]] = {}
        if mode in ("keyword", "hybrid"):
            rankings["keyword"] = self.keyword.search(query, CANDIDATES)
        if mode in ("vector", "hybrid") and self.vector and self.embedder:
            embedding = self.embedder.embed([query], query=True)[0]
            rankings["vector"] = self.vector.search(embedding, CANDIDATES)
        fused = reciprocal_rank_fusion(list(rankings.values()))[:CANDIDATES]
        chunks = self.keyword.chunks([item for item, _ in fused])
        scores = dict(fused)
        ranked = self._rerank(query, [(c, scores[c.id]) for c in chunks])
        hits = tuple(
            Hit(
                chunk=c,
                score=round(score, 6),
                reranked=self.reranker is not None,
                matched_by=tuple(s for s, ids in rankings.items() if c.id in ids),
            )
            for c, score in ranked[:top_k]
        )
        return SearchResult(
            mode=mode,
            hits=hits,
            files=report.files,
            chunks=report.chunks,
            changed_files=report.changed_files,
        )

    def _rerank(
        self, query: str, ranked: Sequence[tuple[Chunk, float]]
    ) -> list[tuple[Chunk, float]]:
        """The best few candidates rescored on their opening text; the rest keep their order."""
        ranked = sorted(ranked, key=lambda pair: -pair[1])
        if not self.reranker or not ranked:
            return ranked
        head, tail = ranked[:RERANK_CANDIDATES], ranked[RERANK_CANDIDATES:]
        scores = self.reranker.score(query, [c.text[:RERANK_CHARS] for c, _ in head])
        rescored = sorted(zip([c for c, _ in head], scores, strict=True), key=lambda p: -p[1])
        floor = min(scores) if scores else 0.0
        return [*rescored, *((c, floor - 1 - i) for i, (c, _) in enumerate(tail))]

    def close(self) -> None:
        self._stop.set()
        if worker := self._worker:  # read once: the worker clears it as it ends
            worker.join(timeout=30)
        self.keyword.close()
        if self.vector:
            self.vector.close()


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
            return t("keyword", "关键词")
        if self.reranker:
            return t("keyword + vector + rerank", "关键词 + 向量 + 重排")
        return t("keyword + vector", "关键词 + 向量")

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
                    workspace,
                    KeywordIndex(home / "keyword.sqlite"),
                    vector,
                    self.embedder,
                    self.reranker,
                )
            return self._open[key]

    def warm(self, root: str) -> None:
        """Bring a workspace's indexes up to date in the background, before any search."""

        def run() -> None:
            with contextlib.suppress(Exception):  # only a head start; the search syncs again
                self.for_workspace(root).sync()

        threading.Thread(target=run, name="taw-index-warm", daemon=True).start()

    def close(self) -> None:
        with self._lock:
            for retriever in self._open.values():
                retriever.close()
            self._open.clear()
