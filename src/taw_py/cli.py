"""`taw` (conversation), `taw -p "question"`, `taw --resume TASK_ID` and `taw action ...`.

See agent.md 5.5 for the conversation and 5.6 for file changes.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from taw_py import action_cli, memory_cli
from taw_py.chat import chat
from taw_py.chat_actions import AUTONOMY, parse_autonomy
from taw_py.chat_models import table
from taw_py.domain.contract import make_contract
from taw_py.harness.graph import RunResult, resume_task, run_task
from taw_py.runtime import open_runtime

MODES = ("general", "work", "research", "docs")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="taw", description="TAW-Py agent runtime")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("-p", "--prompt", help="Run one task and print the answer")
    group.add_argument("--resume", metavar="TASK_ID", help="Continue an interrupted task")
    parser.add_argument("--workspace", default=".", help="Workspace root (default: cwd)")
    parser.add_argument("--no-workspace", action="store_true", help="Run without file tools")
    parser.add_argument("--json", action="store_true", help="Print the result as JSON")
    parser.add_argument("--model", help="With -p: use this model instead of routing")
    parser.add_argument("--memory", action="store_true",
                        help="With -p: recall approved notes, allow new proposals")  # fmt: skip
    parser.add_argument("--skills", action="store_true",
                        help="With -p: start with fitting skills, may propose")  # fmt: skip
    parser.add_argument("--mode", default="general", choices=MODES,
                        help="With -p: bring that work mode's pack")  # fmt: skip
    parser.add_argument("--autonomy", default="observe", metavar="LEVEL",
                        help="With -p: observe (default), propose or execute-safe")  # fmt: skip
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["action"]:
        return action_cli.main(argv[1:])
    if argv[:1] == ["memory"]:
        return memory_cli.main(argv[1:])
    if argv[:1] == ["models"]:
        return _models()
    args = _parser().parse_args(argv)
    autonomy = parse_autonomy(args.autonomy)
    if autonomy is None:
        raise SystemExit(f"--autonomy must be one of: {', '.join(AUTONOMY)}")
    runtime = open_runtime(stream=not args.prompt and not args.resume)  # only the chat shows it
    root = None if args.no_workspace else str(Path(args.workspace).resolve())
    try:
        if not args.prompt and not args.resume:
            return chat(runtime, root)
        if args.resume:
            result = resume_task(args.resume, runtime.deps, runtime.saver)
        else:
            contract = make_contract(args.prompt, workspace_root=root,
                                     autonomy=autonomy if root else "observe",
                                     memory=args.memory, model=args.model,
                                     skills=args.skills, mode=args.mode)  # fmt: skip
            result = run_task(args.prompt, runtime.deps, runtime.saver, contract=contract)
    finally:
        runtime.close()
    _print(result, as_json=args.json)
    return 0 if result.status == "completed" else 1


def _models() -> int:
    """`taw models`: every registered model with what runs have shown about it."""
    runtime = open_runtime()
    try:
        print("\n".join(table(runtime.fabric, None)))
    finally:
        runtime.close()
    return 0


def _print(result: RunResult, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result.__dict__, ensure_ascii=False, indent=2))
        return
    if result.status == "awaiting_approval":
        print(action_cli.awaiting_hint(result.task_id))
        return
    print(result.answer or result.error)
    print(f"\n[task {result.task_id} · {result.status} · {result.counters}]", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
