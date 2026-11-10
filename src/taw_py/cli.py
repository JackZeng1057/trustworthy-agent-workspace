"""`taw` (conversation), `taw -p "question"` and `taw --resume TASK_ID` (agent.md 5.5)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from taw_py.chat import chat
from taw_py.harness.graph import RunResult, resume_task, run_task
from taw_py.runtime import open_runtime


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="taw", description="TAW-Py agent runtime")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("-p", "--prompt", help="Run one task and print the answer")
    group.add_argument("--resume", metavar="TASK_ID", help="Continue an interrupted task")
    parser.add_argument("--workspace", default=".", help="Workspace root (default: cwd)")
    parser.add_argument("--no-workspace", action="store_true", help="Run without file tools")
    parser.add_argument("--json", action="store_true", help="Print the result as JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    runtime = open_runtime()
    root = None if args.no_workspace else str(Path(args.workspace).resolve())
    try:
        if not args.prompt and not args.resume:
            return chat(runtime, root)
        if args.resume:
            result = resume_task(args.resume, runtime.deps, runtime.saver)
        else:
            result = run_task(args.prompt, runtime.deps, runtime.saver, workspace_root=root)
    finally:
        runtime.close()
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
