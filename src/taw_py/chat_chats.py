"""Saved conversations in the terminal: `/chats`, `/switch`, `/continue`, `/delete` (agent.md 5.5).

Terminal conversations are saved in the same store as the page's, so one list
serves both: a conversation started here can be continued on the page and the
other way round. Deleting only takes it off the list; its runs stay recorded.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import TYPE_CHECKING

from taw_py.adapters.conversations import Conversation
from taw_py.domain.contract import TaskContract, next_history
from taw_py.harness.policy import sent_notes

if TYPE_CHECKING:
    from taw_py.chat import ChatSession

TITLE_CHARS = 40
SHOWN = 20
FINISHED = {"run.completed": "完成", "run.failed": "失败", "budget.exceeded": "超出预算"}


def record(session: ChatSession, task_id: str, question: str) -> None:
    """Save the question's task under the open conversation, starting one if needed."""
    store = session.runtime.conversations
    if session.conversation_id is None or store.get(session.conversation_id) is None:
        title = " ".join(question.split())[:TITLE_CHARS] or "未命名"
        session.conversation_id = store.create(title, session.workspace).id
    store.add_task(session.conversation_id, task_id)


def _status(session: ChatSession, task_id: str) -> str:
    events = session.runtime.deps.store.events(task_id)
    finished = [FINISHED[e.type] for e in events if e.type in FINISHED]
    return finished[-1] if finished else ("未完成" if events else "无记录")


def _line(session: ChatSession, index: int, item: Conversation) -> str:
    place = Path(item.workspace).name if item.workspace else "不用工作区"
    last = _status(session, item.task_ids[-1]) if item.task_ids else "空"
    when = time.strftime("%m-%d %H:%M", time.localtime(item.updated))
    mark = "  ← 当前" if item.id == session.conversation_id else ""
    return (
        f"  {index:>2}. {item.title}  （{len(item.task_ids)} 问 · {last} · {place} · {when}）{mark}"
    )


def show_chats(session: ChatSession, arg: str) -> None:
    """`/chats [数量]` (also `/history`): saved conversations, newest first."""
    limit = int(arg) if arg.isdigit() and 0 < int(arg) <= 100 else SHOWN
    found = session.runtime.conversations.all()[:limit]
    session.listed = [item.id for item in found]
    if not found:
        session.say("还没有保存的对话。直接提问就会开始一个。", "dim")
        return
    session.say("已保存的对话（终端和网页共用）：", "dim")
    for index, item in enumerate(found, start=1):
        session.say(_line(session, index, item))
    session.say(
        "/switch 序号 载入 · /continue 序号 载入并显示上一问 · /delete 序号 从列表删除", "dim"
    )


def _find(session: ChatSession, ref: str) -> Conversation | None:
    store = session.runtime.conversations
    if not session.listed:
        session.listed = [item.id for item in store.all()[:SHOWN]]
    if ref.isdigit() and 0 < int(ref) <= len(session.listed):
        return store.get(session.listed[int(ref) - 1])
    matches = [c for c in store.all() if len(ref) >= 4 and c.id.startswith(ref)]
    return matches[0] if len(matches) == 1 else None


def switch(session: ChatSession, arg: str, *, show_last: bool = False) -> None:
    """`/switch 序号`; `/continue [序号]` also shows the last question (default: newest)."""
    ref = arg or ("1" if show_last else "")
    if not ref:
        show_chats(session, "")
        session.say("输入 /switch 序号 选择上面的对话。", "dim")
        return
    if show_last and not arg:
        session.listed = []
    found = _find(session, ref)
    if found is None:
        session.say(f"找不到对话：{ref}。先输入 /chats 看序号。", "red")
        return
    _load(session, found, show_last)


def _load(session: ChatSession, item: Conversation, show_last: bool) -> None:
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
        if answer is not None and _status(session, task_id) == "完成":
            session.history = next_history(contract, answer, sent_notes(events))
            session.pending = None
            last_question, last_answer = contract.objective, answer
        elif _status(session, task_id) == "未完成":
            session.pending = (task_id, contract)
    session.say(f"已切换到「{item.title}」（{len(session.history)} 轮问答）。", "dim")
    if show_last and last_question:
        shortened = last_answer if len(last_answer) <= 600 else last_answer[:600] + "…"
        session.say(f"\n› {last_question}\n\n{shortened}\n")
    if session.pending:
        session.say("最后一个问题没做完：输入 /resume 从断点继续。", "amber")


def delete(session: ChatSession, arg: str) -> None:
    """`/delete 序号 --yes`: take a conversation off the list; its runs stay recorded."""
    words = arg.split()
    ref = next((w for w in words if w != "--yes"), "")
    if not ref:
        session.say("用法：/delete 序号 --yes（先输入 /chats 看序号）", "red")
        return
    found = _find(session, ref)
    if found is None:
        session.say(f"找不到对话：{ref}。先输入 /chats 看序号。", "red")
        return
    if "--yes" not in words:
        session.say(
            f"将从列表删除「{found.title}」（运行记录保留）。确认：/delete {ref} --yes", "amber"
        )
        return
    session.runtime.conversations.delete(found.id)
    session.listed = []
    if found.id == session.conversation_id:
        session.conversation_id, session.history, session.pending = None, (), None
    session.say(f"已从列表删除「{found.title}」。", "dim")
