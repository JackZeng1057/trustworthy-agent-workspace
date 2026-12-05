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
from taw.i18n import t

if TYPE_CHECKING:
    from taw.chat_session import Session

DIFF_LINES = 80
YES = frozenset({"y", "yes", "是", "批准", "好"})
YES_NO = frozenset({"n", "no", "否", "拒绝"})
AUTONOMY: dict[Autonomy, tuple[str, str]] = {
    "observe": ("read-only", "只读"),
    "propose": ("changes need approval", "修改需批准"),
    "execute_safe": (
        "new documents automatic, code, config and overwrites need approval",
        "新文档自动，代码配置和覆盖需批准",
    ),
}
STATUS = {
    "proposed": ("awaiting approval", "等待批准"),
    "approved": ("approved", "已批准"),
    "rejected": ("rejected", "已拒绝"),
    "verified": ("written", "已写入"),
    "stale": ("file changed, not written", "文件已变，未写入"),
    "failed": ("write failed", "写入失败"),
    "rolled_back": ("undone", "已撤销"),
}


def autonomy_label(level: Autonomy) -> str:
    return t(*AUTONOMY[level])


def status_label(status: str) -> str:
    return t(*STATUS[status]) if status in STATUS else status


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
        more = len(lines) - limit
        shown.append(
            paint(
                t(f"  …… {more} more lines not shown", f"  …… 还有 {more} 行没显示"), "dim", color
            )
        )
    return "\n".join(shown)


def shown_in_full(record: ActionRecord) -> bool:
    """Only what was shown whole may be approved here, as on the web page."""
    return len(record.diff.splitlines()) <= DIFF_LINES


def describe(record: ActionRecord) -> str:
    action = record.action
    if action.operation == "call":  # an external tool call (design.md 5.3): its arguments follow
        return t(
            f"call external tool {action.path} (cannot be undone once run)",
            f"调用外部工具 {action.path}（执行后不能撤销）",
        )
    create = action.operation == "create"
    verb = t("create" if create else "edit", "新建" if create else "修改")
    count = f"+{action.added_lines} −{action.removed_lines}"
    return t(f"{verb} {action.path} ({count})", f"{verb} {action.path}（{count}）")


def review(session: Session, task_id: str) -> bool:
    """Ask about each undecided proposal of the task; False when the person walked away."""
    actions = session.runtime.actions
    waiting = [
        r for r in reversed(actions.listing(task_id=task_id)) if r.action.status == "proposed"
    ]
    for record in waiting:
        said = describe(record)
        session.say(t(f"\nThe agent proposes to {said}:", f"\nAgent 提议{said}："), "amber")
        session.say(render_diff(record.diff, session.color))
        call = record.action.operation == "call"  # an external tool call (design.md 5.3)
        whole = shown_in_full(record)
        try:
            # The full input box ignores the prompt text, so the question is printed first.
            session.say(_question(call, whole, record.action.id[:8]), "amber")
            reply = session.read("› ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return False
        if not whole and reply not in YES_NO:
            return False  # left undecided: the task waits, as after Ctrl+C
        if reply in YES:
            actions.approve(actions.challenge(record.action.id), session.runtime.actor)
            session.say(
                t("Approved, running it.", "已批准，正在执行。")
                if call
                else t("Approved, writing and checking.", "已批准，正在写入并核对。"),
                "dim",
            )
        else:
            actions.reject(record.action.id, session.runtime.actor)
            session.say(
                t("Rejected, not run.", "已拒绝，没有执行。")
                if call
                else t("Rejected, the file is unchanged.", "已拒绝，文件没有改动。"),
                "dim",
            )
    return True


def _question(call: bool, whole: bool, short_id: str) -> str:
    what = t("this call" if call else "this change", "这次调用" if call else "这处修改")
    if whole:
        return t(
            f"Approve {what}? Type y to approve, n to reject (Ctrl+C to decide later)",
            f"批准{what}吗？输入 y 批准，n 拒绝（Ctrl+C 先不决定）",
        )
    return t(
        f"{what.capitalize()} is too long to show in full here, so it cannot be approved here."
        f" To see all of it and approve: taw action approve {short_id};"
        " type n here to reject, anything else decides later",
        f"{what}太长，这里显示不全，不能在这里批准。看全并批准："
        f"taw action approve {short_id}；这里输入 n 拒绝，其他先不决定",
    )


def list_actions(session: Session, _arg: str) -> None:
    records = session.runtime.actions.listing(workspace_root=session.workspace, limit=10)
    if not session.workspace or not records:
        session.say(
            t("No file changes in this workspace yet.", "这个工作区还没有文件修改记录。"), "dim"
        )
        return
    for record in records:
        state = status_label(record.action.status)
        session.say(f"  {record.action.id[:8]}  {state}  {describe(record)}")
    session.say(t("Undo a written change: /rollback ID", "撤销已写入的修改：/rollback 编号"), "dim")


def rollback(session: Session, arg: str) -> None:
    actions = session.runtime.actions
    records = (
        actions.listing(workspace_root=session.workspace, limit=200) if session.workspace else []
    )
    matches = [r for r in records if arg and r.action.id.startswith(arg)]
    if len(matches) != 1:
        session.say(
            t(
                "No such ID (or more than one match). /actions shows the IDs.",
                "没找到这个编号（或不唯一）。用 /actions 看编号。",
            ),
            "red",
        )
        return
    try:
        actions.rollback(matches[0].action.id, session.runtime.actor)
    except ActionError as error:
        session.say(t(f"Could not undo: {error}", f"没能撤销：{error}"), "red")
        return
    path = matches[0].action.path
    session.say(
        t(f"Undone: {path} is back as it was.", f"已撤销，{path} 恢复成修改前的样子。"), "dim"
    )


def permissions(session: Session, arg: str) -> None:
    if arg:
        chosen = parse_autonomy(arg)
        if chosen is None:
            session.say(
                t(
                    "Choose: observe (read-only), propose (changes need approval), execute-safe",
                    "可选：observe（只读）、propose（修改需批准）、execute-safe",
                ),
                "red",
            )
            return
        session.autonomy = chosen
    level = autonomy_label(session.autonomy)
    session.say(t(f"File access: {level}", f"文件权限：{level}"), "dim")
