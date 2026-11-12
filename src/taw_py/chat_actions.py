"""File changes in the terminal: review a proposal, decide, list, undo (agent.md 5.6).

The person at the keyboard is the only one who can approve. Each approval goes
through the same challenge as the web page: a one-time nonce bound to the
proposal that was just shown.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from taw_py.chat_view import paint
from taw_py.domain.actions import ActionError, ActionRecord, Autonomy

if TYPE_CHECKING:
    from taw_py.chat import ChatSession

DIFF_LINES = 80
YES = frozenset({"y", "yes", "是", "批准", "好"})
AUTONOMY: dict[Autonomy, str] = {
    "observe": "只读",
    "propose": "修改需批准",
    "execute_safe": "新文件自动，覆盖需批准",
}
STATUS = {
    "proposed": "等待批准",
    "approved": "已批准",
    "rejected": "已拒绝",
    "verified": "已写入",
    "stale": "文件已变，未写入",
    "failed": "写入失败",
    "rolled_back": "已撤销",
}


def parse_autonomy(text: str) -> Autonomy | None:
    name = text.strip().lower().replace("-", "_")
    return next((level for level in AUTONOMY if level == name), None)


def default_autonomy() -> Autonomy:
    """`TAW_PY_AUTONOMY=observe|propose|execute-safe`; a conversation proposes by default."""
    return parse_autonomy(os.environ.get("TAW_PY_AUTONOMY", "")) or "propose"


def render_diff(diff: str, color: bool) -> str:
    lines = diff.splitlines()
    shown = []
    for line in lines[:DIFF_LINES]:
        tone = "green" if line.startswith("+") else "red" if line.startswith("-") else "dim"
        shown.append(paint(f"  {line}", tone, color))
    if len(lines) > DIFF_LINES:
        shown.append(paint(f"  …… 还有 {len(lines) - DIFF_LINES} 行没显示", "dim", color))
    return "\n".join(shown)


def describe(record: ActionRecord) -> str:
    action = record.action
    verb = "新建" if action.operation == "create" else "修改"
    return f"{verb} {action.path}（+{action.added_lines} −{action.removed_lines}）"


def review(session: ChatSession, task_id: str) -> bool:
    """Ask about each undecided proposal of the task; False when the person walked away."""
    actions = session.runtime.actions
    waiting = [
        r for r in reversed(actions.listing(task_id=task_id)) if r.action.status == "proposed"
    ]
    for record in waiting:
        session.say(f"\nAgent 提议{describe(record)}：", "amber")
        session.say(render_diff(record.diff, session.color))
        try:
            # The full input box ignores the prompt text, so the question is printed first.
            session.say("批准这处修改吗？输入 y 批准，n 拒绝（Ctrl+C 先不决定）", "amber")
            reply = session.read("› ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return False
        if reply in YES:
            actions.approve(actions.challenge(record.action.id), session.runtime.actor)
            session.say("已批准，正在写入并核对。", "dim")
        else:
            actions.reject(record.action.id, session.runtime.actor)
            session.say("已拒绝，文件没有改动。", "dim")
    return True


def list_actions(session: ChatSession, _arg: str) -> None:
    records = session.runtime.actions.listing(workspace_root=session.workspace, limit=10)
    if not session.workspace or not records:
        session.say("这个工作区还没有文件修改记录。", "dim")
        return
    for record in records:
        state = STATUS.get(record.action.status, record.action.status)
        session.say(f"  {record.action.id[:8]}  {state}  {describe(record)}")
    session.say("撤销已写入的修改：/rollback 编号", "dim")


def rollback(session: ChatSession, arg: str) -> None:
    actions = session.runtime.actions
    records = (
        actions.listing(workspace_root=session.workspace, limit=200) if session.workspace else []
    )
    matches = [r for r in records if arg and r.action.id.startswith(arg)]
    if len(matches) != 1:
        session.say("没找到这个编号（或不唯一）。用 /actions 看编号。", "red")
        return
    try:
        actions.rollback(matches[0].action.id, session.runtime.actor)
    except ActionError as error:
        session.say(f"没能撤销：{error}", "red")
        return
    session.say(f"已撤销，{matches[0].action.path} 恢复成修改前的样子。", "dim")


def permissions(session: ChatSession, arg: str) -> None:
    if arg:
        chosen = parse_autonomy(arg)
        if chosen is None:
            session.say("可选：observe（只读）、propose（修改需批准）、execute-safe", "red")
            return
        session.autonomy = chosen
    session.say(f"文件权限：{AUTONOMY[session.autonomy]}", "dim")
