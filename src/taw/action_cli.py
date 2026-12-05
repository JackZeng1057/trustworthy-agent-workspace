"""`taw action ...`: review and decide file changes and external tool calls (design.md 5.6, 5.3).

For tasks started with `taw -p --autonomy propose`: the run stops at a proposal,
these commands decide it, and `taw --resume TASK_ID` carries on.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable

from taw.actions.service import ActionService
from taw.chat_actions import describe, render_diff, status_label
from taw.domain.actions import ActionError, ActionRecord
from taw.i18n import t
from taw.runtime import open_runtime

YES = frozenset({"y", "yes"})


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="taw action", description="Review file changes")
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="Recent file changes")
    listing.add_argument("--task", help="Only this task's")
    for name, text in (
        ("show", "Show a change and its diff"),
        ("reject", "Reject a proposal"),
        ("rollback", "Undo an applied change"),
    ):
        commands.add_parser(name, help=text).add_argument("action_id")
    approve = commands.add_parser("approve", help="Approve a proposal after showing its diff")
    approve.add_argument("action_id")
    approve.add_argument("--yes", action="store_true", help="Do not ask for confirmation")
    return parser


def _find(actions: ActionService, prefix: str) -> ActionRecord:
    matches = [r for r in actions.listing(limit=500) if r.action.id.startswith(prefix)]
    if len(matches) != 1:
        raise ActionError("invalid", f"No single action starts with {prefix!r}")
    return matches[0]


def _show(record: ActionRecord) -> None:
    action = record.action
    print(f"{action.id}  {status_label(action.status)}  {describe(record)}")
    task = action.task_id or t("none", "无")
    print(
        t(
            f"  workspace {action.workspace_root} · task {task}",
            f"  工作区 {action.workspace_root} · 任务 {task}",
        )
    )
    print(render_diff(record.diff, sys.stdout.isatty(), limit=None))  # all of it, before a yes


def _approve(actions: ActionService, record: ActionRecord, assume_yes: bool, actor: str) -> None:
    _show(record)
    call = record.action.operation == "call"  # an external tool call (design.md 5.3): runs once
    question = (
        t(
            "Approve this call (it cannot be undone once run)? ",
            "批准这次调用吗（执行后不能撤销）？",
        )
        if call
        else t("Approve this change? ", "批准这处修改吗？")
    )
    asked = question + t("y approves / anything else cancels › ", "y 批准 / 其他取消 › ")
    if not assume_yes and input(asked).strip().lower() not in YES:
        print(t("Not approved.", "没有批准。"))
        return
    actions.approve(actions.challenge(record.action.id), actor)
    task = record.action.task_id
    then = t("run the call" if call else "write it", "执行这次调用" if call else "写入")
    follow = t(
        f" Run taw --resume {task} to {then} and carry on with the task.",
        f"运行 taw --resume {task} {then}并继续任务。",
    )
    print(t("Approved.", "已批准。") + (follow if task else ""))


def awaiting_hint(task_id: str) -> str:
    """What `taw -p` prints when the run stopped at a proposal."""
    return t(
        "The task stopped for your approval (a file change or an external tool call).\n"
        f"  See the proposals: taw action list --task {task_id}\n"
        f"  Approve: taw action approve ID\n  Then continue: taw --resume {task_id}",
        "任务停下来等你批准（文件修改或外部工具调用）。\n"
        f"  看提议：taw action list --task {task_id}\n"
        f"  批准：taw action approve 编号\n  然后继续：taw --resume {task_id}",
    )


def main(argv: list[str]) -> int:
    args = _parser().parse_args(argv)
    runtime = open_runtime()
    actions = runtime.actions
    try:
        if args.command == "list":
            for record in actions.listing(task_id=args.task, limit=30):
                action = record.action
                state = status_label(action.status)
                print(f"{action.id[:8]}  {state}  {describe(record)}")
            return 0
        record = _find(actions, args.action_id)
        steps: dict[str, Callable[[], object]] = {
            "show": lambda: _show(record),
            "approve": lambda: _approve(actions, record, args.yes, runtime.actor),
            "reject": lambda: print(
                t("Rejected.", "已拒绝。"),
                actions.reject(record.action.id, runtime.actor).action.path,
            ),
            "rollback": lambda: print(
                t("Undone.", "已撤销。"),
                actions.rollback(record.action.id, runtime.actor).action.path,
            ),
        }
        steps[args.command]()
    except ActionError as error:
        print(t(f"Not done: {error}", f"没有执行：{error}"), file=sys.stderr)
        return 1
    finally:
        runtime.close()
    return 0
