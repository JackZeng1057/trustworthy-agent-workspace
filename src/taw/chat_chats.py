"""Saved conversations in the terminal: `/chats`, `/switch`, `/continue`, `/delete` (design.md 5.5).

Terminal conversations are saved in the same store as the page's, so one list
serves both: a conversation started here can be continued on the page and the
other way round. Deleting only takes it off the list; its runs stay recorded.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import TYPE_CHECKING

from taw.adapters.conversations import Conversation
from taw.domain.contract import TaskContract, next_history
from taw.domain.events import latest_end, tools_called
from taw.harness.carry_on import can_carry_on
from taw.i18n import t

if TYPE_CHECKING:
    from taw.chat_session import Session

TITLE_CHARS = 40
SHOWN = 20
FINISHED = {"run.completed": "done", "run.failed": "failed", "budget.exceeded": "over_budget"}
_SAID = {
    "done": ("done", "完成"),
    "failed": ("failed", "失败"),
    "over_budget": ("over budget", "超出预算"),
    "unfinished": ("unfinished", "未完成"),
    "none": ("no record", "无记录"),
}


def record(session: Session, task_id: str, question: str) -> None:
    """Save the question's task under the open conversation, starting one if needed."""
    store = session.runtime.conversations
    if session.conversation_id is None or store.get(session.conversation_id) is None:
        title = " ".join(question.split())[:TITLE_CHARS] or t("Untitled", "未命名")
        session.conversation_id = store.create(title, session.workspace).id
    store.add_task(session.conversation_id, task_id)


def _status(session: Session, task_id: str) -> str:
    """done, failed, over_budget, unfinished or none."""
    events = session.runtime.deps.store.events(task_id)
    end = latest_end(events)
    return FINISHED[end.type] if end else ("unfinished" if events else "none")


def _line(session: Session, index: int, item: Conversation) -> str:
    place = Path(item.workspace).name if item.workspace else t("no workspace", "不用工作区")
    last = t(*_SAID[_status(session, item.task_ids[-1])]) if item.task_ids else t("empty", "空")
    when = time.strftime("%m-%d %H:%M", time.localtime(item.updated))
    mark = t("  ← current", "  ← 当前") if item.id == session.conversation_id else ""
    n = len(item.task_ids)
    return t(
        f"  {index:>2}. {item.title}  ({n} questions · {last} · {place} · {when}){mark}",
        f"  {index:>2}. {item.title}  （{n} 问 · {last} · {place} · {when}）{mark}",
    )


def show_chats(session: Session, arg: str) -> None:
    """`/chats [N]` (also `/history`): saved conversations, newest first."""
    limit = int(arg) if arg.isdigit() and 0 < int(arg) <= 100 else SHOWN
    found = session.runtime.conversations.all()[:limit]
    session.listed = [item.id for item in found]
    if not found:
        session.say(
            t(
                "No saved conversations yet. Ask a question to start one.",
                "还没有保存的对话。直接提问就会开始一个。",
            ),
            "dim",
        )
        return
    session.say(
        t(
            "Saved conversations (terminal and page share them):",
            "已保存的对话（终端和网页共用）：",
        ),
        "dim",
    )
    for index, item in enumerate(found, start=1):
        session.say(_line(session, index, item))
    session.say(
        t(
            "/switch N loads · /continue N loads and shows the last question"
            " · /delete N removes from the list",
            "/switch 序号 载入 · /continue 序号 载入并显示上一问 · /delete 序号 从列表删除",
        ),
        "dim",
    )


def _find(session: Session, ref: str) -> Conversation | None:
    store = session.runtime.conversations
    if not session.listed:
        session.listed = [item.id for item in store.all()[:SHOWN]]
    if ref.isdigit() and 0 < int(ref) <= len(session.listed):
        return store.get(session.listed[int(ref) - 1])
    matches = [c for c in store.all() if len(ref) >= 4 and c.id.startswith(ref)]
    return matches[0] if len(matches) == 1 else None


def switch(session: Session, arg: str, *, show_last: bool = False) -> None:
    """`/switch N`; `/continue [N]` also shows the last question (default: newest)."""
    ref = arg or ("1" if show_last else "")
    if not ref:
        show_chats(session, "")
        session.say(
            t("Type /switch N to pick one above.", "输入 /switch 序号 选择上面的对话。"), "dim"
        )
        return
    if show_last and not arg:
        session.listed = []
    found = _find(session, ref)
    if found is None:
        session.say(_not_found(ref), "red")
        return
    _load(session, found, show_last)


def _not_found(ref: str) -> str:
    return t(
        f"No such conversation: {ref}. Type /chats to see the numbers.",
        f"找不到对话：{ref}。先输入 /chats 看序号。",
    )


def _load(session: Session, item: Conversation, show_last: bool) -> None:
    deps = session.runtime.deps
    session.conversation_id, session.workspace = item.id, item.workspace
    session.history, session.pending, session.files = (), None, []
    last_question = last_answer = ""
    for task_id in item.task_ids:
        events = deps.store.events(task_id)
        if not events or "contract" not in events[0].payload:
            continue
        contract = TaskContract.model_validate(events[0].payload["contract"])
        answer = deps.store.answer(task_id)
        if answer is not None and _status(session, task_id) == "done":
            session.history = next_history(contract, answer, tools_called(events))
            session.pending = None
            last_question, last_answer = contract.objective, answer
        elif _status(session, task_id) == "unfinished" or can_carry_on(deps.store, task_id):
            session.pending = (task_id, contract)
    turns = len(session.history)
    session.say(
        t(
            f"Switched to “{item.title}” ({turns} turns).",
            f"已切换到「{item.title}」（{turns} 轮问答）。",
        ),
        "dim",
    )
    if show_last and last_question:
        shortened = last_answer if len(last_answer) <= 600 else last_answer[:600] + "…"
        session.say(f"\n› {last_question}\n\n{shortened}\n")
    if session.pending:
        session.say(
            t(
                "The last question did not finish: type /resume to continue from there.",
                "最后一个问题没做完：输入 /resume 从断点继续。",
            ),
            "amber",
        )


def delete(session: Session, arg: str) -> None:
    """`/delete N --yes`: take a conversation off the list; its runs stay recorded."""
    words = arg.split()
    ref = next((w for w in words if w != "--yes"), "")
    if not ref:
        session.say(
            t(
                "Usage: /delete N --yes (type /chats to see the numbers)",
                "用法：/delete 序号 --yes（先输入 /chats 看序号）",
            ),
            "red",
        )
        return
    found = _find(session, ref)
    if found is None:
        session.say(_not_found(ref), "red")
        return
    if "--yes" not in words:
        session.say(
            t(
                f"This removes “{found.title}” from the list (its runs stay recorded)."
                f" Confirm: /delete {ref} --yes",
                f"将从列表删除「{found.title}」（运行记录保留）。确认：/delete {ref} --yes",
            ),
            "amber",
        )
        return
    session.runtime.conversations.delete(found.id)
    session.listed = []
    if found.id == session.conversation_id:
        session.conversation_id, session.history, session.pending = None, (), None
    session.say(
        t(f"Removed “{found.title}” from the list.", f"已从列表删除「{found.title}」。"), "dim"
    )
