"""Skills in the terminal: review, list, switch packs, roll back; work modes (design.md 5.10).

Only the person at the keyboard can make a skill take effect. An approval
carries the hash of the text that was just shown, so nothing else gets published.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from taw.chat_actions import YES
from taw.domain.skills import Mode, SkillProposal, SkillRefused
from taw.env import env
from taw.i18n import t
from taw.skills.project import project_rules, project_skills

if TYPE_CHECKING:
    from taw.chat_session import Session

MODES: dict[str, Mode] = {"/work": "work", "/research": "research", "/docs": "docs"}


def _usage() -> str:
    return t(
        "Usage: /skills on|off [pack] · /skills yes|no ID · /skills undo NAME",
        "用法：/skills on|off [包名] · /skills yes|no 编号 · /skills undo 名字",
    )


def default_citation_check() -> bool:
    """`TAW_CHECK_CITATIONS=off`: citations are still checked, but never sent back."""
    return env("CHECK_CITATIONS", "").strip().lower() != "off"


def default_skills() -> bool:
    """`TAW_SKILLS=off` turns skills off for conversations; they are on otherwise."""
    return env("SKILLS", "").strip().lower() != "off"


def _proposal_text(proposal: SkillProposal) -> str:
    draft = proposal.draft
    version = proposal.replaces + 1 if proposal.replaces else 0
    change = (
        t(f"becomes version {version}", f"改成第 {version} 版")
        if version
        else t("new skill", "新技能")
    )
    return t(
        f"“{draft.name}” {draft.title} ({change})\n  When to use: {draft.description}\n"
        f"  How: {draft.instructions}\n  Why: {draft.reason}",
        f"「{draft.name}」{draft.title}（{change}）\n  什么时候用：{draft.description}\n"
        f"  做法：{draft.instructions}\n  起因：{draft.reason}",
    )


def review_skills(session: Session, task_id: str) -> None:
    """Ask about each skill the task proposed; unanswered ones wait under /skills."""
    skills = session.runtime.skills
    for proposal in reversed(skills.proposals(task_id=task_id, status="proposed")):
        text = _proposal_text(proposal)
        session.say(
            t(f"\nThe agent wants to add a skill {text}", f"\nAgent 想加一个技能 {text}"), "amber"
        )
        session.say(
            t(
                "Use it for fitting tasks from now on? Type y to adopt, n not to"
                " (Ctrl+C to decide later)",
                "以后合适的任务要用它吗？输入 y 采用，n 不要（Ctrl+C 先不决定）",
            ),
            "amber",
        )
        try:
            reply = session.read("› ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            session.say(
                t("Left undecided. /skills shows it again.", "先不决定。/skills 里能再看到它。"),
                "dim",
            )
            return
        _settle(session, proposal, reply in YES)


def _settle(session: Session, proposal: SkillProposal, approve: bool) -> None:
    skills = session.runtime.skills
    try:
        if approve:
            saved = skills.approve(proposal.id, proposal.proposal_hash, session.runtime.actor)
            session.say(
                t(
                    f"Adopted “{saved.name}” version {saved.version}.",
                    f"已采用「{saved.name}」第 {saved.version} 版。",
                ),
                "dim",
            )
        else:
            skills.reject(proposal.id, session.runtime.actor)
            session.say(t("Not adopted.", "没有采用。"), "dim")
    except SkillRefused as error:
        session.say(_not_done(error), "red")


def _not_done(error: Exception) -> str:
    return t(f"Not done: {error}", f"没办成：{error}")


def _decide(session: Session, approve: bool, prefix: str) -> None:
    waiting = session.runtime.skills.proposals(status="proposed")
    matches = [p for p in waiting if prefix and p.id.startswith(prefix)]
    if len(matches) != 1:
        session.say(
            t(
                "No such pending skill (or the ID matches more than one).",
                "没找到这条待定的技能（或编号不唯一）。",
            ),
            "red",
        )
        return
    _settle(session, matches[0], approve)


def _undo(session: Session, name: str) -> None:
    try:
        restored = session.runtime.skills.revoke(name, session.runtime.actor)
    except SkillRefused as error:
        session.say(_not_done(error), "red")
        return
    back = (
        t(f"; back to version {restored.version}", f"，回到第 {restored.version} 版")
        if restored
        else t("; the skill is now off", "，这个技能已停用")
    )
    session.say(
        t(f"Undid the current version of “{name}”{back}.", f"已撤销「{name}」当前版本{back}。"),
        "dim",
    )


def _switch(session: Session, word: str, pack: str) -> None:
    if not pack:
        session.skills = word == "on"
        return
    try:
        session.runtime.skills.set_pack(pack, word == "on", session.runtime.actor)
    except SkillRefused as error:
        session.say(_not_done(error), "red")


def show_skills(session: Session, arg: str) -> None:
    """`/skills`, `/skills on|off [pack]`, `/skills yes|no ID`, `/skills undo NAME`."""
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
        session.say(_usage(), "red")
        return
    _listing(session)


def _listing(session: Session) -> None:
    skills = session.runtime.skills
    on = session.skills
    session.say(
        t(
            f"Skills: {'on' if on else 'off'} (each task picks the best fits for its question,"
            " at most 3)",
            f"技能：{'开' if on else '关'}（每个任务按问题挑最合适的，最多 3 个）",
        ),
        "dim",
    )
    for pack, enabled in skills.packs():
        names = t(", ", "、").join(s.title for s in pack.skills)
        head = f"  {'●' if enabled else '○'} {pack.id:<9} {pack.title}"
        session.say(t(f"{head}: {names}", f"{head}：{names}"), None if enabled else "dim")
    for item in skills.active():
        session.say(
            t(
                f"  ★ {item.name}  version {item.version}  {item.title}: {item.description}",
                f"  ★ {item.name}  第 {item.version} 版  {item.title}：{item.description}",
            )
        )
    for skill in project_skills(session.workspace):
        session.say(
            t(
                f"  ◇ {skill.name}  from the project ({skill.origin})  {skill.description}",
                f"  ◇ {skill.name}  项目自带（{skill.origin}）  {skill.description}",
            )
        )
    for proposal in skills.proposals(status="proposed"):
        text = _proposal_text(proposal)
        session.say(
            t(f"  {proposal.id[:8]}  pending {text}", f"  {proposal.id[:8]}  待定 {text}"), "amber"
        )
    session.say(_usage(), "dim")


def show_rules(session: Session, _arg: str) -> None:
    """`/instructions`: which project rule files every task in this workspace follows."""
    rules = project_rules(session.workspace)
    if not rules.sources:
        session.say(
            t(
                "Project rules: no AGENT.md, AGENTS.md or .agent/rules/*.md found.",
                "项目规则：没有找到 AGENT.md、AGENTS.md 或 .agent/rules/*.md。",
            ),
            "dim",
        )
        return
    n = len(rules.text)
    session.say(
        t(
            f"Project rules (every task carries them whole, {n} characters):",
            f"项目规则（每个任务都会完整带上，共 {n} 字）：",
        ),
        "dim",
    )
    for source in rules.sources:
        session.say(f"  {source}")


def mode_command(name: str) -> Callable[[Session, str], None]:
    return lambda session, arg: ask_in_mode(session, name, arg)


def ask_in_mode(session: Session, name: str, arg: str) -> None:
    """`/work TASK`, `/research TASK`, `/docs TASK`: ask with that mode's pack."""
    if not arg:
        session.say(t(f"Usage: {name} what to do", f"用法：{name} 任务描述"), "red")
        return
    session.ask(arg, MODES[name])
