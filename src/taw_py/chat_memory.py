"""Memory in the terminal: review what the agent wants to keep, add, list, forget (agent.md 5.7).

Only the person at the keyboard can make a note take effect. An approval
carries the hash of the text that was just shown, so nothing else gets published.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from taw_py.chat_actions import YES
from taw_py.domain.enterprise import recall_scopes
from taw_py.domain.memory import (
    USER_SCOPE,
    Memory,
    MemoryDraft,
    MemoryKind,
    MemoryProposal,
    MemoryRefused,
    is_personal,
    is_team,
    scopes_for,
)

if TYPE_CHECKING:
    from taw_py.chat import ChatSession

KINDS: dict[MemoryKind, str] = {"procedural": "做法", "semantic": "知识", "episodic": "经历"}
GLOBAL = "全局"
HOW = "做法每次都带上；知识和经历只在和问题相关时带上"


def default_memory() -> bool:
    """`TAW_PY_MEMORY=off` turns memory off for conversations; it is on otherwise."""
    return os.environ.get("TAW_PY_MEMORY", "").strip().lower() != "off"


def kind_of(word: str) -> MemoryKind | None:
    return next((k for k, label in KINDS.items() if word in {k, label}), None)


def _where(scope: str) -> str:
    if is_team(scope):
        return f"团队 {scope.rsplit('/', 1)[-1]}"
    return GLOBAL if is_personal(scope) else "本工作区"


def _scopes(session: ChatSession) -> tuple[str, ...]:
    """This workspace's and the person's own notes, and their teams' (agent.md 5.22.3)."""
    runtime = session.runtime
    config = runtime.enterprise.config if runtime.enterprise else None
    return recall_scopes(config, runtime.actor, session.workspace)


def _line(memory: Memory) -> str:
    return f"  {memory.id[:8]}  {KINDS[memory.kind]}·{_where(memory.scope)}  {memory.content}"


def _pending(proposal: MemoryProposal) -> str:
    draft = proposal.draft
    return f"（{KINDS[draft.kind]}·{_where(draft.scope)}）{draft.content}    来源：{draft.source}"


def review_memory(session: ChatSession, task_id: str) -> None:
    """Ask about each note the task proposed; unanswered ones wait under /memory."""
    memory = session.runtime.memory
    for proposal in reversed(memory.proposals(task_id=task_id, status="proposed")):
        session.say(f"\nAgent 想记住{_pending(proposal)}", "amber")
        session.say("以后的任务要带上它吗？输入 y 记住，n 不记（Ctrl+C 先不决定）", "amber")
        try:
            reply = session.read("› ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            session.say("先不决定。/memory 里能再看到它。", "dim")
            return
        if reply in YES:
            memory.approve(proposal.id, proposal.proposal_hash, session.runtime.actor)
            session.say("已记住。", "dim")
        else:
            memory.reject(proposal.id, session.runtime.actor)
            session.say("没有记。", "dim")


def remember(session: ChatSession, arg: str) -> None:
    """`/remember [全局] [做法|知识|经历] 文本`: a note the person writes takes effect at once."""
    words = arg.split()
    everywhere = bool(words) and words[0] == GLOBAL
    words = words[1:] if everywhere else words
    kind = kind_of(words[0]) if words else None
    text = " ".join(words[1:] if kind else words)
    if not text:
        session.say("用法：/remember [全局] [做法|知识|经历] 要记住的话", "red")
        return
    scope = USER_SCOPE if everywhere or not session.workspace else scopes_for(session.workspace)[1]
    draft = MemoryDraft(kind=kind or "procedural", scope=scope, content=text, source="user said")
    try:
        saved = session.runtime.memory.remember(draft, session.runtime.actor)
    except (MemoryRefused, ValueError) as error:
        session.say(f"没有记：{error}", "red")
        return
    session.say(f"已记住（{KINDS[saved.kind]}·{_where(saved.scope)}）。{HOW}。", "dim")


def forget(session: ChatSession, arg: str) -> None:
    memory = session.runtime.memory
    live = [m for m in memory.memories(_scopes(session)) if m.status == "active"]
    matches = [m for m in live if arg and m.id.startswith(arg)]
    if len(matches) != 1:
        session.say("没找到这个编号（或不唯一）。用 /memory 看编号。", "red")
        return
    memory.revoke(matches[0].id, session.runtime.actor)
    session.say(f"已忘掉：{matches[0].content}", "dim")


def _decide(session: ChatSession, approve: bool, prefix: str) -> None:
    memory = session.runtime.memory
    actor = session.runtime.actor
    matches = [p for p in memory.proposals(status="proposed") if prefix
               and p.id.startswith(prefix) and memory.visible(actor, p.draft.scope)]  # fmt: skip
    if len(matches) != 1:
        session.say("没找到这条待定的记忆（或编号不唯一）。", "red")
    elif approve:
        memory.approve(matches[0].id, matches[0].proposal_hash, session.runtime.actor)
        session.say("已记住。", "dim")
    else:
        memory.reject(matches[0].id, session.runtime.actor)
        session.say("没有记。", "dim")


def show_memory(session: ChatSession, arg: str) -> None:
    """`/memory`, `/memory on|off`, `/memory yes|no 编号`."""
    word, _, rest = arg.partition(" ")
    if word in {"on", "off"}:
        session.memory = word == "on"
    elif word in {"yes", "no"}:
        _decide(session, word == "yes", rest.strip())
        return
    memory, scopes = session.runtime.memory, _scopes(session)
    live = [m for m in memory.memories(scopes) if m.status == "active"]
    waiting = [p for p in memory.proposals(status="proposed") if p.draft.scope in scopes]
    session.say(f"记忆：{'开' if session.memory else '关'} · 已记住 {len(live)} 条（{HOW}）", "dim")
    for item in live:
        session.say(_line(item))
    for proposal in waiting:
        session.say(f"  {proposal.id[:8]}  待定 {_pending(proposal)}", "amber")
    if waiting:
        session.say("决定待定的：/memory yes 编号 或 /memory no 编号", "dim")
    if live:
        session.say("忘掉一条：/forget 编号", "dim")
