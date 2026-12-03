"""File changes in the terminal: review a proposal, decide, list, undo (design.md 5.6).

The person at the keyboard is the only one who can approve. Each approval goes
through the same challenge as the web page: a one-time nonce bound to the
proposal that was just shown.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from taw.chat_view import paint
from taw.domain.actions import ActionError, ActionRecord, Autonomy
from taw.env import env

if TYPE_CHECKING:
    from taw.chat_session import Session

DIFF_LINES = 80
YES = frozenset({"y", "yes", "是", "批准", "好"})
AUTONOMY: dict[Autonomy, str] = {
    "observe": "只读",
    "propose": "修改需批准",
    "execute_safe": "新文档自动，代码配置和覆盖需批准",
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
    """`TAW_AUTONOMY=observe|propose|execute-safe`; a conversation proposes by default."""
    return parse_autonomy(env("AUTONOMY", "")) or "propose"


def render_diff(diff: str, color: bool, limit: int | None = DIFF_LINES) -> str:
    """The diff for a person; `limit` None shows all of it (`taw action show|approve`)."""
    lines = diff.splitlines()
    shown = []
    for line in lines[:limit]:
        tone = "green" if line.startswith("+") else "red" if line.startswith("-") else "dim"
        shown.append(paint(f"  {line}", tone, color))
    if limit is not None and len(lines) > limit:
        shown.append(paint(f"  …… 还有 {len(lines) - limit} 行没显示", "dim", color))
    return "\n".join(shown)


def shown_in_full(record: ActionRecord) -> bool:
    """Only what was shown whole may be approved here, as on the web page."""
    return len(record.diff.splitlines()) <= DIFF_LINES


def describe(record: ActionRecord) -> str:
    action = record.action
    if action.operation == "call":  # an external tool call (design.md 5.3): its arguments follow
        return f"调用外部工具 {action.path}（执行后不能撤销）"
    verb = "新建" if action.operation == "create" else "修改"
    return f"{verb} {action.path}（+{action.added_lines} −{action.removed_lines}）"


def review(session: Session, task_id: str) -> bool:
    """Ask about each undecided proposal of the task; False when the person walked away."""
    actions = session.runtime.actions
    waiting = [
        r for r in reversed(actions.listing(task_id=task_id)) if r.action.status == "proposed"
    ]
    for record in waiting:
        session.say(f"\nAgent 提议{describe(record)}：", "amber")
        session.say(render_diff(record.diff, session.color))
        call = record.action.operation == "call"  # an external tool call (design.md 5.3)
        what = "这次调用" if call else "这处修改"
        whole = shown_in_full(record)
        try:
            # The full input box ignores the prompt text, so the question is printed first.
            session.say(
                f"批准{what}吗？输入 y 批准，n 拒绝（Ctrl+C 先不决定）"
                if whole
                else f"{what}太长，这里显示不全，不能在这里批准。看全并批准："
                f"taw action approve {record.action.id[:8]}；这里输入 n 拒绝，其他先不决定",
                "amber",
            )
            reply = session.read("› ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return False
        if not whole and reply not in {"n", "no", "否", "拒绝"}:
            return False  # left undecided: the task waits, as after Ctrl+C
        if reply in YES:
            actions.approve(actions.challenge(record.action.id), session.runtime.actor)
            session.say("已批准，正在执行。" if call else "已批准，正在写入并核对。", "dim")
        else:
            actions.reject(record.action.id, session.runtime.actor)
            session.say("已拒绝，没有执行。" if call else "已拒绝，文件没有改动。", "dim")
    return True


def list_actions(session: Session, _arg: str) -> None:
    records = session.runtime.actions.listing(workspace_root=session.workspace, limit=10)
    if not session.workspace or not records:
        session.say("这个工作区还没有文件修改记录。", "dim")
        return
    for record in records:
        state = STATUS.get(record.action.status, record.action.status)
        session.say(f"  {record.action.id[:8]}  {state}  {describe(record)}")
    session.say("撤销已写入的修改：/rollback 编号", "dim")


def rollback(session: Session, arg: str) -> None:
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


def permissions(session: Session, arg: str) -> None:
    if arg:
        chosen = parse_autonomy(arg)
        if chosen is None:
            session.say("可选：observe（只读）、propose（修改需批准）、execute-safe", "red")
            return
        session.autonomy = chosen
    session.say(f"文件权限：{AUTONOMY[session.autonomy]}", "dim")
