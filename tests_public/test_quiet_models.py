"""Models extra installed but nothing downloaded: keyword search, a note, and no ERROR lines."""

from __future__ import annotations

from pathlib import Path

import pytest

from taw.adapters.fastembed_models import load_local_models

pytest.importorskip("fastembed")


def test_missing_local_models_fall_back_quietly(tmp_path: Path) -> None:
    from loguru import logger  # noqa: PLC0415  (fastembed's logger; only with the extra)

    logged: list[str] = []
    sink = logger.add(logged.append, level="WARNING")  # where fastembed's lines would go
    try:
        embedder, reranker, note = load_local_models(tmp_path / "no-models")
    finally:
        logger.remove(sink)
    assert embedder is None and reranker is None
    assert "paraphrase-multilingual" in note  # the reason is kept, for `taw doctor`
    assert logged == []
