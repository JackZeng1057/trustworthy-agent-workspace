"""Settings the runtime reads from the environment: home, compaction, streaming, retrieval.

Kept apart from the assembly in `runtime.py` (design.md 8.1); the CLI reads `home_dir`
before any runtime exists.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from taw.adapters.fastembed_models import MODELS_DIR, load_local_models
from taw.domain.context import DEFAULT_COMPACTION, EAGER_COMPACTION, CompactionSettings
from taw.env import env, home_path
from taw.i18n import t
from taw.retrieval.service import Retrieval


def home_dir() -> Path:
    home = home_path()
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    return home


def compaction_setting() -> CompactionSettings | None:
    """`TAW_CONTEXT_COMPACTION=off|eager`; anything else keeps the safety net (design.md 5.1)."""
    mode = os.environ.get("TAW_CONTEXT_COMPACTION", "").strip().lower()
    return {"off": None, "eager": EAGER_COMPACTION}.get(mode, DEFAULT_COMPACTION)


def streaming_setting() -> bool:
    """`TAW_STREAM=off` makes the conversation and the page wait for whole answers."""
    return env("STREAM", "").strip().lower() != "off"


def retrieval_setting(home: Path) -> Retrieval | None:
    """`TAW_RETRIEVAL=off|keyword`; by default local models are used when present (design.md 5.2).

    Models are read from `TAW_MODELS_DIR` (default ~/.taw/models) and never downloaded here.
    `TAW_RERANK=on` adds the reranker: off by default, as it costs seconds per search on a
    CPU for little gain once the model reads the hits itself (design.md 9.39).
    """
    mode = os.environ.get("TAW_RETRIEVAL", "").strip().lower()
    if mode == "off":
        return None
    if mode == "keyword":
        return Retrieval(home / "index")
    models_dir = Path(os.environ.get("TAW_MODELS_DIR", MODELS_DIR))
    rerank = env("RERANK", "off").strip().lower() == "on"
    embedder, reranker, note = load_local_models(models_dir, rerank=rerank)
    # Keyword search is the default install (no `models` extra): nothing to say then, and
    # `taw doctor` shows the mode. Models installed but not found are worth a line.
    if (embedder is None and "not installed" not in note) or (rerank and reranker is None):
        print(t(f"[keyword search only - {note}]", f"[检索只用关键词 - {note}]"), file=sys.stderr)
    return Retrieval(home / "index", embedder, reranker)
