"""Skills in the terminal: review, list, switch packs, roll back; work modes (agent.md 5.10).

Only the person at the keyboard can make a skill take effect. An approval
carries the hash of the text that was just shown, so nothing else gets published.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import TYPE_CHECKING

from taw_py.chat_actions import YES
from taw_py.domain.skills import Mode, SkillProposal, SkillRefused
from taw_py.skills.project import project_rules, project_skills

if TYPE_CHECKING:
    from taw_py.chat import ChatSession

MODES: dict[str, Mode] = {"/work": "work", "/research": "research", "/docs": "docs"}
_USAGE = "用法：/skills on|off [包名] · /skills yes|no 编号 · /skills undo 名字"


def default_citation_check() -> bool:
    """`TAW_PY_CHECK_CITATIONS=off`: citations are still checked, but never sent back."""
    return os.environ.get("TAW_PY_CHECK_CITATIONS", "").strip().lower() != "off"


def default_skills() -> bool:
    """`TAW_PY_SKILLS=off` turns skills off for conversations; they are on otherwise."""
    return os.environ.get("TAW_PY_SKILLS", "").strip().lower() != "off"


def _proposal_text(proposal: SkillProposal) -> str:
    draft = proposal.draft
    change = f"改成第 {proposal.replaces + 1} 版" if proposal.replaces else "新技能"
    return (f"「{draft.name}」{draft.title}（{change}）\n  什么时候用：{draft.description}\n"
            f"  做法：{draft.instructions}\n  起因：{draft.reason}")  # fmt: skip


def review_skills(session: ChatSession, task_id: str) -> None:
    """Ask about each skill the task proposed; unanswered ones wait under /skills."""
    skills = session.runtime.skills
    for proposal in reversed(skills.proposals(task_id=task_id, status="proposed")):
        session.say(f"\nAgent 想加一个技能 {_proposal_text(proposal)}", "amber")
        session.say("以后合适的任务要用它吗？输入 y 采用，n 不要（Ctrl+C 先不决定）", "amber")
        try:
            reply = session.read("› ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            session.say("先不决定。/skills 里能再看到它。", "dim")
            return
        _settle(session, proposal, reply in YES)


def _settle(session: ChatSession, proposal: SkillProposal, approve: bool) -> None:
    skills = session.runtime.skills
    try:
        if approve:
            saved = skills.approve(proposal.id, proposal.proposal_hash, session.runtime.actor)
            session.say(f"已采用「{saved.name}」第 {saved.version} 版。", "dim")
        else:
            skills.reject(proposal.id, session.runtime.actor)
            session.say("没有采用。", "dim")
    except SkillRefused as error:
        session.say(f"没办成：{error}", "red")


def _decide(session: ChatSession, approve: bool, prefix: str) -> None:
    waiting = session.runtime.skills.proposals(status="proposed")
    matches = [p for p in waiting if prefix and p.id.startswith(prefix)]
    if len(matches) != 1:
        session.say("没找到这条待定的技能（或编号不唯一）。", "red")
        return
    _settle(session, matches[0], approve)


def _undo(session: ChatSession, name: str) -> None:
    try:
        restored = session.runtime.skills.revoke(name, session.runtime.actor)
    except SkillRefused as error:
        session.say(f"没办成：{error}", "red")
        return
    back = f"，回到第 {restored.version} 版" if restored else "，这个技能已停用"
    session.say(f"已撤销「{name}」当前版本{back}。", "dim")


def _switch(session: ChatSession, word: str, pack: str) -> None:
    if not pack:
        session.skills = word == "on"
        return
    try:
        session.runtime.skills.set_pack(pack, word == "on", session.runtime.actor)
    except SkillRefused as error:
        session.say(f"没办成：{error}", "red")


def show_skills(session: ChatSession, arg: str) -> None:
    """`/skills`, `/skills on|off [包名]`, `/skills yes|no 编号`, `/skills undo 名字`."""
    word, _, rest = arg.partition(" ")
    rest = rest.strip()
    if word in {"yes", "no"}:
        _decide(session, word == "yes", rest)
        return
    if word == "undo":
        _undo(session, rest)
        return
    if word in {"on", "off"}:
        _switch(session, word, rest)
    elif word:
        session.say(_USAGE, "red")
        return
    _listing(session)


def _listing(session: ChatSession) -> None:
    skills = session.runtime.skills
    session.say(
        f"技能：{'开' if session.skills else '关'}（每个任务按问题挑最合适的，最多 3 个）", "dim"
    )
    for pack, on in skills.packs():
        names = "、".join(s.title for s in pack.skills)
        session.say(
            f"  {'●' if on else '○'} {pack.id:<9} {pack.title}：{names}", None if on else "dim"
        )
    for item in skills.active():
        session.say(f"  ★ {item.name}  第 {item.version} 版  {item.title}：{item.description}")
    for skill in project_skills(session.workspace):
        session.say(f"  ◇ {skill.name}  项目自带（{skill.origin}）  {skill.description}")
    waiting = skills.proposals(status="proposed")
    for proposal in waiting:
        session.say(f"  {proposal.id[:8]}  待定 {_proposal_text(proposal)}", "amber")
    session.say(_USAGE, "dim")


def show_rules(session: ChatSession, _arg: str) -> None:
    """`/instructions`: which project rule files every task in this workspace follows."""
    rules = project_rules(session.workspace)
    if not rules.sources:
        session.say("项目规则：没有找到 AGENT.md、AGENTS.md 或 .agent/rules/*.md。", "dim")
        return
    cut = "（太长，只带了前 8000 字）" if rules.truncated else ""
    session.say(f"项目规则（每个任务都会带上）{cut}：", "dim")
    for source in rules.sources:
        session.say(f"  {source}")


def mode_command(name: str) -> Callable[[ChatSession, str], None]:
    return lambda session, arg: ask_in_mode(session, name, arg)


def ask_in_mode(session: ChatSession, name: str, arg: str) -> None:
    """`/work 任务`, `/research 任务`, `/docs 任务`: ask with that mode's pack."""
    if not arg:
        session.say(f"用法：{name} 任务描述", "red")
        return
    session.ask(arg, MODES[name])
