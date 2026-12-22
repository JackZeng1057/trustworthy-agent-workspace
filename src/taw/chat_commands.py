"""The conversation's slash commands (design.md 5.5): one table, one small handler each."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from taw import cli_lang
from taw.chat_actions import list_actions, permissions
from taw.chat_actions import rollback as undo
from taw.chat_agents import agents
from taw.chat_attach import attach, attachments
from taw.chat_capsule import capsule, rerun
from taw.chat_chats import delete, show_chats, switch
from taw.chat_computer import computer
from taw.chat_memory import forget, remember, show_memory
from taw.chat_models import choose_model, verdict
from taw.chat_provider import provider
from taw.chat_session import Session
from taw.chat_skills import MODES, mode_command, show_rules, show_skills
from taw.chat_tools import clear, doctor, files, mcp, tools
from taw.chat_view import context_panel, tokens
from taw.chat_view_text import help_text
from taw.enterprise.service import EnterpriseDenied
from taw.i18n import t


def _new(session: Session, _arg: str) -> None:
    session.history, session.pending, session.conversation_id = (), None, None
    session.say(t("Started a new conversation.", "已开始新对话。"), "dim")


def _context(session: Session, _arg: str) -> None:
    panel = context_panel(session.last_input, session.limit, len(session.history), session.color)
    session.say(panel)


def _switch_workspace(session: Session, arg: str) -> None:
    session.conversation_id = None  # the next question starts a new saved conversation
    if arg in {"", "off"}:
        session.workspace = None
        session.say(
            t(
                "No workspace now (answers come from the model and external tools only).",
                "现在不使用工作区（只靠模型和外部工具回答）。",
            ),
            "dim",
        )
        return
    path = Path(arg).expanduser().resolve()
    if not path.is_dir():
        session.say(t(f"No such folder: {path}", f"找不到这个文件夹：{path}"), "red")
        return
    session.workspace = str(path)
    session.say(t(f"Workspace: {path}", f"工作区：{path}"), "dim")


def _status(session: Session) -> None:
    n = session.totals
    turns = len(session.history)
    calls, tools = n["model_calls"], n["tool_calls"]
    used, cached = tokens(n["input_tokens"]), tokens(n["cached_input_tokens"])
    out = tokens(n["output_tokens"])
    lent = tokens(n["helper_tokens"])
    session.say(
        t(
            f"This session: {session.tasks} questions · the conversation keeps {turns} turns"
            f" · model {calls} calls · tools {tools} calls"
            f" · input {used} (cached {cached}) · output {out} · helpers {lent}",
            f"本次会话：{session.tasks} 个问题 · 对话里记着 {turns} 轮问答"
            f" · 模型 {calls} 次 · 工具 {tools} 次"
            f" · 输入 {used}（缓存 {cached}）"
            f" · 输出 {out} · 助手 {lent}",
        ),
        "dim",
    )


_COMMANDS: dict[str, Callable[[Session, str], None]] = {
    "/new": _new,
    "/workspace": _switch_workspace,
    "/resume": lambda session, _arg: session.resume(),
    "/status": lambda session, _arg: _status(session),
    "/context": _context,
    "/permissions": permissions,
    "/actions": list_actions,
    "/rollback": undo,
    "/memory": show_memory,
    "/remember": remember,
    "/forget": forget,
    "/model": choose_model,
    "/models": choose_model,
    "/provider": provider,
    "/good": lambda session, _arg: verdict(session, True),
    "/bad": lambda session, _arg: verdict(session, False),
    "/chats": show_chats,
    "/history": show_chats,
    "/switch": switch,
    "/continue": lambda session, arg: switch(session, arg, show_last=True),
    "/delete": delete,
    "/files": files,
    "/tools": tools,
    "/mcp": mcp,
    "/doctor": doctor,
    "/computer": computer,
    "/agents": agents,
    "/capsule": capsule,
    "/rerun": rerun,
    "/clear": clear,
    "/attach": attach,
    "/attachments": attachments,
    "/skills": show_skills,
    "/instructions": show_rules,
    **{name: mode_command(name) for name in MODES},
    "/lang": cli_lang.command,
    "/help": lambda session, _arg: session.say(help_text()),
}


def command(session: Session, line: str) -> bool:
    """Handle a slash command; False means leave the conversation."""
    name, _, arg = line.partition(" ")
    if name in {"/exit", "/quit"}:
        return False
    handler = _COMMANDS.get(name)
    if handler is None:
        session.say(
            t(
                f"No such command: {name}. Type /help to see them.",
                f"没有这个命令：{name}。输入 /help 查看。",
            ),
            "red",
        )
    else:
        try:
            handler(session, arg.strip())
        except EnterpriseDenied as error:  # design.md 5.22.1
            session.say(t(f"Not allowed: {error}", f"没有权限：{error}"), "red")
    return True
