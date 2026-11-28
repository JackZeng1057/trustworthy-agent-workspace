"""The conversation's slash commands (agent.md 5.5): one table, one small handler each."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from taw.chat import ChatSession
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
from taw.chat_skills import MODES, mode_command, show_rules, show_skills
from taw.chat_tools import clear, doctor, files, mcp, tools
from taw.chat_view import HELP, context_panel, tokens
from taw.enterprise.service import EnterpriseDenied


def _new(session: ChatSession, _arg: str) -> None:
    session.history, session.pending, session.conversation_id = (), None, None
    session.say("已开始新对话。", "dim")


def _context(session: ChatSession, _arg: str) -> None:
    panel = context_panel(session.last_input, session.limit, len(session.history), session.color)
    session.say(panel)


def _switch_workspace(session: ChatSession, arg: str) -> None:
    session.conversation_id = None  # the next question starts a new saved conversation
    if arg in {"", "off"}:
        session.workspace = None
        session.say("现在不使用工作区（只靠模型和外部工具回答）。", "dim")
        return
    path = Path(arg).expanduser().resolve()
    if not path.is_dir():
        session.say(f"找不到这个文件夹：{path}", "red")
        return
    session.workspace = str(path)
    session.say(f"工作区：{path}", "dim")


def _status(session: ChatSession) -> None:
    t = session.totals
    session.say(
        f"本次会话：{session.tasks} 个问题 · 对话里记着 {len(session.history)} 轮问答"
        f" · 模型 {t['model_calls']} 次 · 工具 {t['tool_calls']} 次"
        f" · 输入 {tokens(t['input_tokens'])}（缓存 {tokens(t['cached_input_tokens'])}）"
        f" · 输出 {tokens(t['output_tokens'])}",
        "dim",
    )


_COMMANDS: dict[str, Callable[[ChatSession, str], None]] = {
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
    "/help": lambda session, _arg: session.say(HELP),
}


def command(session: ChatSession, line: str) -> bool:
    """Handle a slash command; False means leave the conversation."""
    name, _, arg = line.partition(" ")
    if name in {"/exit", "/quit"}:
        return False
    handler = _COMMANDS.get(name)
    if handler is None:
        session.say(f"没有这个命令：{name}。输入 /help 查看。", "red")
    else:
        try:
            handler(session, arg.strip())
        except EnterpriseDenied as error:  # agent.md 5.22.1
            session.say(f"没有权限：{error}", "red")
    return True
