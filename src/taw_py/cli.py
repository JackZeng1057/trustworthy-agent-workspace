"""`taw -p "question"` and `taw --resume TASK_ID` (agent.md 10, M1)."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver

from taw_py.adapters.config import load_provider_config
from taw_py.adapters.fastembed_models import MODELS_DIR, load_local_models
from taw_py.adapters.openai_compatible import OpenAICompatibleModel
from taw_py.adapters.sqlite_store import SqliteStore
from taw_py.domain.context import DEFAULT_COMPACTION, EAGER_COMPACTION, CompactionSettings
from taw_py.harness.graph import RunResult, resume_task, run_task
from taw_py.harness.state import RunDeps
from taw_py.retrieval.service import Retrieval
from taw_py.tools.builtin import register_builtin_tools
from taw_py.tools.catalog import ToolCatalog


def _home() -> Path:
    home = Path(os.environ.get("TAW_PY_HOME", Path.home() / ".taw-py"))
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    return home


def _compaction() -> CompactionSettings | None:
    """`TAW_CONTEXT_COMPACTION=off|eager`; anything else keeps the safety net (agent.md 5.1)."""
    mode = os.environ.get("TAW_CONTEXT_COMPACTION", "").strip().lower()
    return {"off": None, "eager": EAGER_COMPACTION}.get(mode, DEFAULT_COMPACTION)


def _retrieval(home: Path) -> Retrieval | None:
    """`TAW_RETRIEVAL=off|keyword`; by default local models are used when present (agent.md 5.2).

    Models are read from `TAW_MODELS_DIR` (default ~/.taw-py/models) and never downloaded here.
    """
    mode = os.environ.get("TAW_RETRIEVAL", "").strip().lower()
    if mode == "off":
        return None
    if mode == "keyword":
        return Retrieval(home / "index")
    models_dir = Path(os.environ.get("TAW_MODELS_DIR", MODELS_DIR))
    embedder, reranker, note = load_local_models(models_dir)
    if embedder is None or reranker is None:
        print(f"[retrieval: keyword only; {note}]", file=sys.stderr)
    return Retrieval(home / "index", embedder, reranker)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="taw", description="TAW-Py agent runtime")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("-p", "--prompt", help="Run one task and print the answer")
    group.add_argument("--resume", metavar="TASK_ID", help="Continue an interrupted task")
    parser.add_argument("--workspace", default=".", help="Workspace root (default: cwd)")
    parser.add_argument("--no-workspace", action="store_true", help="Run without file tools")
    parser.add_argument("--json", action="store_true", help="Print the result as JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    config = load_provider_config()
    model = OpenAICompatibleModel(
        base_url=config.base_url,
        api_key=config.api_key,
        model=config.model,
        context_limit_tokens=config.context_limit_tokens,
    )
    catalog = ToolCatalog()
    register_builtin_tools(catalog)
    home = _home()
    store = SqliteStore(home / "taw.sqlite")
    checkpoints = sqlite3.connect(str(home / "checkpoints.sqlite"), check_same_thread=False)
    retrieval = _retrieval(home)
    deps = RunDeps(
        model=model, catalog=catalog, store=store, compaction=_compaction(), retrieval=retrieval
    )
    try:
        saver = SqliteSaver(checkpoints)
        if args.resume:
            result = resume_task(args.resume, deps, saver)
        else:
            root = None if args.no_workspace else str(Path(args.workspace).resolve())
            result = run_task(args.prompt, deps, saver, workspace_root=root)
    finally:
        if retrieval:
            retrieval.close()
        store.close()
        checkpoints.close()
    _print(result, as_json=args.json)
    return 0 if result.status == "completed" else 1


def _print(result: RunResult, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result.__dict__, ensure_ascii=False, indent=2))
        return
    print(result.answer or result.error)
    print(f"\n[task {result.task_id} · {result.status} · {result.counters}]", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
