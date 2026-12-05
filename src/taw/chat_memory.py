"""Memory in the terminal: review what the agent wants to keep, add, list, forget (design.md 5.7).

Only the person at the keyboard can make a note take effect. An approval
carries the hash of the text that was just shown, so nothing else gets published.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from taw.chat_actions import YES
from taw.domain.enterprise import recall_scopes
from taw.domain.memory import (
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
from taw.env import env
from taw.i18n import t

if TYPE_CHECKING:
    from taw.chat_session import Session

KINDS: dict[MemoryKind, tuple[str, str]] = {
    "procedural": ("procedure", "做法"),
    "semantic": ("fact", "知识"),
    "episodic": ("episode", "经历"),
}
GLOBAL = frozenset({"全局", "global"})  # words, so either language works


def kind_label(kind: MemoryKind) -> str:
    return t(*KINDS[kind])


def how() -> str:
    return t(
        "procedures always go along; facts and episodes only when they fit the question",
        "做法每次都带上；知识和经历只在和问题相关时带上",
    )


def default_memory() -> bool:
    """`TAW_MEMORY=off` turns memory off for conversations; it is on otherwise."""
    return env("MEMORY", "").strip().lower() != "off"


def kind_of(word: str) -> MemoryKind | None:
    return next((k for k, labels in KINDS.items() if word in {k, *labels}), None)


def _where(scope: str) -> str:
    if is_team(scope):
        team = scope.rsplit("/", 1)[-1]
        return t(f"team {team}", f"团队 {team}")
    return t("global", "全局") if is_personal(scope) else t("this workspace", "本工作区")


def _scopes(session: Session) -> tuple[str, ...]:
    """This workspace's and the person's own notes, and their teams' (design.md 5.22.3)."""
    runtime = session.runtime
    config = runtime.enterprise.config if runtime.enterprise else None
    return recall_scopes(config, runtime.actor, session.workspace)


def _line(memory: Memory) -> str:
    return f"  {memory.id[:8]}  {kind_label(memory.kind)}·{_where(memory.scope)}  {memory.content}"


def _pending(proposal: MemoryProposal) -> str:
    draft = proposal.draft
    tag = f"{kind_label(draft.kind)}·{_where(draft.scope)}"
    return t(
        f"({tag}) {draft.content}    source: {draft.source}",
        f"（{tag}）{draft.content}    来源：{draft.source}",
    )


def review_memory(session: Session, task_id: str) -> None:
    """Ask about each note the task proposed; unanswered ones wait under /memory."""
    memory = session.runtime.memory
    for proposal in reversed(memory.proposals(task_id=task_id, status="proposed")):
        pending = _pending(proposal)
        session.say(
            t(f"\nThe agent wants to remember {pending}", f"\nAgent 想记住{pending}"), "amber"
        )
        session.say(
            t(
                "Bring it to later tasks? Type y to remember, n not to (Ctrl+C to decide later)",
                "以后的任务要带上它吗？输入 y 记住，n 不记（Ctrl+C 先不决定）",
            ),
            "amber",
        )
        try:
            reply = session.read("› ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            session.say(
                t("Left undecided. /memory shows it again.", "先不决定。/memory 里能再看到它。"),
                "dim",
            )
            return
        if reply in YES:
            memory.approve(proposal.id, proposal.proposal_hash, session.runtime.actor)
            session.say(t("Remembered.", "已记住。"), "dim")
        else:
            memory.reject(proposal.id, session.runtime.actor)
            session.say(t("Not remembered.", "没有记。"), "dim")


def remember(session: Session, arg: str) -> None:
    """`/remember [global] [procedure|fact|episode] TEXT`: the person's note takes effect at once.

    The Chinese words (全局, 做法, 知识, 经历) work too."""
    words = arg.split()
    everywhere = bool(words) and words[0] in GLOBAL
    words = words[1:] if everywhere else words
    kind = kind_of(words[0]) if words else None
    text = " ".join(words[1:] if kind else words)
    if not text:
        session.say(
            t(
                "Usage: /remember [global] [procedure|fact|episode] what to remember",
                "用法：/remember [全局] [做法|知识|经历] 要记住的话",
            ),
            "red",
        )
        return
    scope = USER_SCOPE if everywhere or not session.workspace else scopes_for(session.workspace)[1]
    draft = MemoryDraft(kind=kind or "procedural", scope=scope, content=text, source="user said")
    try:
        saved = session.runtime.memory.remember(draft, session.runtime.actor)
    except (MemoryRefused, ValueError) as error:
        session.say(t(f"Not remembered: {error}", f"没有记：{error}"), "red")
        return
    tag = f"{kind_label(saved.kind)}·{_where(saved.scope)}"
    session.say(t(f"Remembered ({tag}). {how()}.", f"已记住（{tag}）。{how()}。"), "dim")


def forget(session: Session, arg: str) -> None:
    memory = session.runtime.memory
    live = [m for m in memory.memories(_scopes(session)) if m.status == "active"]
    matches = [m for m in live if arg and m.id.startswith(arg)]
    if len(matches) != 1:
        session.say(
            t(
                "No such ID (or more than one match). /memory shows the IDs.",
                "没找到这个编号（或不唯一）。用 /memory 看编号。",
            ),
            "red",
        )
        return
    memory.revoke(matches[0].id, session.runtime.actor)
    content = matches[0].content
    session.say(t(f"Forgotten: {content}", f"已忘掉：{content}"), "dim")


def _decide(session: Session, approve: bool, prefix: str) -> None:
    memory = session.runtime.memory
    actor = session.runtime.actor
    matches = [
        p
        for p in memory.proposals(status="proposed")
        if prefix and p.id.startswith(prefix) and memory.visible(actor, p.draft.scope)
    ]
    if len(matches) != 1:
        session.say(
            t(
                "No such pending memory (or the ID matches more than one).",
                "没找到这条待定的记忆（或编号不唯一）。",
            ),
            "red",
        )
    elif approve:
        memory.approve(matches[0].id, matches[0].proposal_hash, session.runtime.actor)
        session.say(t("Remembered.", "已记住。"), "dim")
    else:
        memory.reject(matches[0].id, session.runtime.actor)
        session.say(t("Not remembered.", "没有记。"), "dim")


def show_memory(session: Session, arg: str) -> None:
    """`/memory`, `/memory on|off`, `/memory yes|no ID`."""
    word, _, rest = arg.partition(" ")
    if word in {"on", "off"}:
        session.memory = word == "on"
    elif word in {"yes", "no"}:
        _decide(session, word == "yes", rest.strip())
        return
    memory, scopes = session.runtime.memory, _scopes(session)
    live = [m for m in memory.memories(scopes) if m.status == "active"]
    waiting = [p for p in memory.proposals(status="proposed") if p.draft.scope in scopes]
    on, n = session.memory, len(live)
    session.say(
        t(
            f"Memory: {'on' if on else 'off'} · {n} remembered ({how()})",
            f"记忆：{'开' if on else '关'} · 已记住 {n} 条（{how()}）",
        ),
        "dim",
    )
    for item in live:
        session.say(_line(item))
    for proposal in waiting:
        pending = _pending(proposal)
        session.say(
            t(f"  {proposal.id[:8]}  pending {pending}", f"  {proposal.id[:8]}  待定 {pending}"),
            "amber",
        )
    if waiting:
        session.say(
            t(
                "Decide a pending one: /memory yes ID or /memory no ID",
                "决定待定的：/memory yes 编号 或 /memory no 编号",
            ),
            "dim",
        )
    if live:
        session.say(t("Forget one: /forget ID", "忘掉一条：/forget 编号"), "dim")
