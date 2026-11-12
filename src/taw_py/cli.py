"""`taw` (conversation), `taw -p "question"`, `taw --resume TASK_ID` and the subcommands.

See agent.md 5.5 for the conversation, 5.6 for file changes and 5.19 for the subcommands.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from taw_py import action_cli, memory_cli
from taw_py.adapters.enterprise_file import EnterpriseFileError
from taw_py.chat import chat
from taw_py.chat_actions import AUTONOMY, parse_autonomy
from taw_py.chat_models import table
from taw_py.check_view import checked
from taw_py.cli_enterprise import enterprise
from taw_py.cli_info import INFO, Handler
from taw_py.cli_tasks import TASKS
from taw_py.domain.attachments import Attachment, AttachmentRefused, check_set
from taw_py.domain.checks import OutputChecks
from taw_py.domain.contract import make_contract
from taw_py.enterprise.service import EnterpriseDenied
from taw_py.harness.graph import RunResult, resume_task, run_task
from taw_py.runtime import Runtime, open_runtime

MODES = ("general", "work", "research", "docs")
USAGE = """subcommands (task, artifact and change ids may be shortened):
  conversation  taw · taw -c (continue the latest chat) · taw -p 问题 · taw --resume 任务
  setup         taw init · taw doctor · taw config [show] · taw serve · taw version
  tasks         taw task list [数量] | show 任务 | run 问题… | resume 任务 · taw ask 问题…
                taw artifact show 存档
                taw capsule pack 任务 [路径] | verify 路径 | rerun 模型 路径
  file changes  taw action list | show | approve | reject | rollback 编号
  models, tools taw models [list] · taw tools [list]
                taw mcp [status] | add | add-readonly | remove
  memory        taw memory list | add | approve | reject | forget
  skills        taw skills [list] | yes | no | undo | on | off · taw packs [list]
                taw instructions · taw files [筛选]
  controlled    taw executor [status] · taw shell run [--workspace 路径] 命令 [参数…]
                taw browser [status] · taw browser check 网址 '[动作…]'
                taw agents [status] · taw agents run "任务甲 | 任务乙"
                taw media inspect 文件
  enterprise    taw enterprise status | decide 权限 [资源] | token
                taw enterprise audit export 绝对路径 [--since 日期] | verify 路径
"""


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="taw", description="TAW-Py agent runtime", epilog=USAGE,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )  # fmt: skip
    group = parser.add_mutually_exclusive_group()
    group.add_argument("-p", "--prompt", help="Run one task and print the answer")
    group.add_argument("--resume", metavar="TASK_ID", help="Continue an interrupted task")
    group.add_argument("-c", "--continue", dest="again", action="store_true",
                       help="Open the conversation on the latest saved chat")  # fmt: skip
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
    parser.add_argument("--check-citations", action="store_true",
                        help="With -p: send wrong citations back once")  # fmt: skip
    parser.add_argument("--expect", action="append", default=[], metavar="TEXT",
                        help="With -p: the answer must contain TEXT (repeatable)")  # fmt: skip
    parser.add_argument("--min-chars", type=int, help="With -p: the answer's minimum length")
    parser.add_argument("--json-keys", metavar="A,B",
                        help="With -p: the answer is a JSON object with these keys")  # fmt: skip
    parser.add_argument("--attach", action="append", default=[], metavar="FILE",
                        help="With -p: attach a text or image file (repeatable)")  # fmt: skip
    parser.add_argument("--autonomy", default="observe", metavar="LEVEL",
                        help="With -p: observe (default), propose or execute-safe")  # fmt: skip
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(sys.argv[1:] if argv is None else argv)
    except EnterpriseFileError as error:  # fail closed, never single-person mode (5.22.1)
        print(f"企业设置文件有问题，没有启动：{error}", file=sys.stderr)
        return 2
    except EnterpriseDenied as error:
        print(f"没有权限：{error}", file=sys.stderr)
        return 1


def _main(argv: list[str]) -> int:
    routed = _route(argv)
    if not isinstance(routed, list):
        handler, rest = routed
        return handler(rest)
    args = _parser().parse_args(routed)
    autonomy = parse_autonomy(args.autonomy)
    if autonomy is None:
        raise SystemExit(f"--autonomy must be one of: {', '.join(AUTONOMY)}")
    runtime = open_runtime(stream=not args.prompt and not args.resume)  # only the chat shows it
    root = None if args.no_workspace else str(Path(args.workspace).resolve())
    try:
        if not args.prompt and not args.resume:
            return chat(runtime, root, first="/continue" if args.again else None)
        if args.resume:
            result = resume_task(args.resume, runtime.deps, runtime.saver)
        else:
            contract = make_contract(args.prompt, workspace_root=root,
                                     autonomy=autonomy if root else "observe",
                                     memory=args.memory, model=args.model,
                                     skills=args.skills, mode=args.mode,
                                     output_checks=_output_checks(args),
                                     check_citations=args.check_citations,
                                     attachments=_attached(runtime, args.attach),
                                     principal=runtime.principal)  # fmt: skip
            result = run_task(args.prompt, runtime.deps, runtime.saver, contract=contract)
        note = _check_line(result.task_id, runtime)
    finally:
        runtime.close()
    _print(result, as_json=args.json)
    if note and not args.json:
        print(f"[{note}]", file=sys.stderr)
    return 0 if result.status == "completed" else 1


def _route(argv: list[str]) -> tuple[Handler, list[str]] | list[str]:
    """A subcommand's handler and its arguments, or the argv for the main parser."""
    head, rest = (argv[0], argv[1:]) if argv else ("", [])
    if head == "ask" or (head == "task" and rest[:1] == ["run"]):  # the words up to a flag
        words = rest if head == "ask" else rest[1:]
        flags_at = next((i for i, w in enumerate(words) if w.startswith("-")), len(words))
        if not flags_at:
            raise SystemExit("usage: taw ask 问题… [--model 模型] [--json] …")
        return ["-p", " ".join(words[:flags_at]), *words[flags_at:]]
    if head == "task" and rest[:1] == ["resume"]:
        return ["--resume", *rest[1:]]
    if head == "browser" and rest[:1] == ["check"]:
        return TASKS["browser check"], rest[1:]
    simple: dict[str, Handler] = {
        **INFO, **TASKS, "action": action_cli.main, "memory": memory_cli.main,
        "enterprise": enterprise,
        "models": lambda more: _models() if more in ([], ["list"]) else _bad("taw models [list]"),
        "help": lambda _more: _bad(""),
    }  # fmt: skip
    if head in simple:
        return simple[head], rest
    return argv


def _bad(usage: str) -> int:
    print(f"usage: {usage}\n" if usage else "", file=sys.stderr)
    _parser().print_help(sys.stderr if usage else sys.stdout)
    return 2 if usage else 0


def _models() -> int:
    """`taw models`: every registered model with what runs have shown about it."""
    runtime = open_runtime()
    try:
        print("\n".join(table(runtime.fabric, None)))
    finally:
        runtime.close()
    return 0


def _output_checks(args: argparse.Namespace) -> OutputChecks | None:
    if not (args.expect or args.min_chars or args.json_keys is not None):
        return None
    keys = None if args.json_keys is None else tuple(k for k in args.json_keys.split(",") if k)
    return OutputChecks(contains=tuple(args.expect), min_chars=args.min_chars, json_keys=keys)


def _attached(runtime: Runtime, paths: list[str]) -> tuple[Attachment, ...]:
    store = runtime.deps.attachments
    if not paths or store is None:
        return ()
    try:
        found = tuple(store.add(Path(p).name, Path(p).expanduser().read_bytes()) for p in paths)
        check_set(found)
    except (AttachmentRefused, OSError) as error:
        raise SystemExit(f"--attach: {error}") from error
    return found


def _check_line(task_id: str, runtime: Runtime) -> str | None:
    found = [e for e in runtime.deps.store.events(task_id) if e.type == "answer.checked"]
    return checked(found[-1].payload)[1] if found else None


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
