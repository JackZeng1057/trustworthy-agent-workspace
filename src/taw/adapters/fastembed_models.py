"""Local embedding and reranking models through fastembed (ONNX, no PyTorch), design.md 5.2.

Optional: needs the `models` extra and weights already in the models directory.
Loading never downloads (`local_files_only`); a missing model leaves retrieval in
keyword mode instead of reaching the network mid-task. Sessions load on first use.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

EMBED_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
RERANK_MODEL = "BAAI/bge-reranker-v2-m3-int8"
MODELS_DIR = Path.home() / ".taw" / "models"


class FastEmbedEmbedder:
    def __init__(self, model_name: str = EMBED_MODEL, cache_dir: Path = MODELS_DIR) -> None:
        from fastembed import TextEmbedding  # noqa: PLC0415  (optional extra)

        self._name = model_name
        self._model: Any = TextEmbedding(
            model_name, cache_dir=str(cache_dir), local_files_only=True, lazy_load=True
        )

    @property
    def model_id(self) -> str:
        return f"fastembed:{self._name}"

    def embed(self, texts: Sequence[str], *, query: bool) -> list[list[float]]:
        batch = list(texts)
        vectors = self._model.query_embed(batch) if query else self._model.embed(batch)
        return [[float(x) for x in vector] for vector in vectors]


class FastEmbedReranker:
    def __init__(self, model_name: str = RERANK_MODEL, cache_dir: Path = MODELS_DIR) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder  # noqa: PLC0415

        self._name = model_name
        self._model: Any = TextCrossEncoder(
            model_name, cache_dir=str(cache_dir), local_files_only=True, lazy_load=True
        )

    @property
    def model_id(self) -> str:
        return f"fastembed:{self._name}"

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        return [float(s) for s in self._model.rerank(query, list(texts))]


def load_local_models(
    cache_dir: Path = MODELS_DIR, *, rerank: bool = True
) -> tuple[FastEmbedEmbedder | None, FastEmbedReranker | None, str]:
    """(embedder, reranker, note). Anything missing is None and the note says why.

    `rerank=False` leaves the reranker unloaded (it is not wanted, so it is not missing)."""
    try:
        import fastembed  # noqa: F401, PLC0415  (probe for the optional extra)
    except ImportError:
        return None, None, "fastembed not installed (install the `models` extra)"
    found: list[Any] = []
    missing: list[str] = []
    wanted: list[tuple[Any, str]] = [(FastEmbedEmbedder, EMBED_MODEL)]
    wanted += [(FastEmbedReranker, RERANK_MODEL)] if rerank else []
    with _quiet_fastembed():
        for factory, name in wanted:
            try:
                found.append(factory(name, cache_dir))
            except (ValueError, OSError) as error:  # not downloaded, or unreadable
                found.append(None)
                missing.append(f"{name}: {str(error)[:120]}")
    note = "; ".join(missing) if missing else f"models from {cache_dir}"
    return found[0], (found[1] if rerank else None), note


@contextmanager
def _quiet_fastembed() -> Iterator[None]:
    """Hide fastembed's own ERROR lines while probing: a missing model is expected and the
    note already says why. Its logging comes back for the models' real work afterwards."""
    from loguru import logger  # noqa: PLC0415  (fastembed's dependency)

    logger.disable("fastembed")
    try:
        yield
    finally:
        logger.enable("fastembed")
