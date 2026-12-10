"""Looking around in the terminal: `/files`, `/tools`, `/mcp`, `/doctor`, `/clear` (design.md 5.5).

Ported from TAW's interactive commands. Everything here reads local state only;
`/doctor` makes no network call, and `/mcp add|remove` changes the same
`~/.taw/mcp.json` the page does and reconnects at once.
"""

from __future__ import annotations

import shlex
from importlib.util import find_spec
from pathlib import Path
from typing import TYPE_CHECKING

from taw.adapters.mcp_config import (
    McpConfigRefused,
    config_path,
    put_server,
    read_servers,
    remove_server,
)
from taw.adapters.workspace import Workspace
from taw.chat_doctor import doctor
from taw.domain.tools import ToolFailure
from taw.i18n import t

if TYPE_CHECKING:
    from taw.chat_session import Session

__all__ = ["clear", "doctor", "edit_mcp", "files", "mcp", "saved_servers", "tools"]
FILES_SHOWN = 50


def _mcp_usage() -> str:
    return t(
        "Usage: /mcp · /mcp add NAME COMMAND [ARGS…] · /mcp add-readonly … · /mcp remove NAME",
        "用法：/mcp · /mcp add 名字 命令 [参数…] · /mcp add-readonly … · /mcp remove 名字",
    )


def _none_yet() -> str:
    return t(
        "  None yet. Add one with /mcp add NAME COMMAND [ARGS…].",
        "  还没有。用 /mcp add 名字 命令 [参数…] 添加。",
    )


def files(session: Session, arg: str) -> None:
    """`/files [WORD]`: the workspace's text files the tools can read."""
    if not session.workspace:
        session.say(
            t(
                "No workspace now. Pick one with /workspace PATH.",
                "现在不用工作区。用 /workspace 路径 选一个。",
            ),
            "dim",
        )
        return
    try:
        found = Workspace(session.workspace).list_files()
    except (OSError, ValueError, ToolFailure) as error:
        session.say(t(f"Cannot read the workspace: {error}", f"读不了工作区：{error}"), "red")
        return
    wanted = [f for f in found if arg.casefold() in str(f["path"]).casefold()]
    n, m = len(found), len(wanted)
    session.say(
        t(
            f"{session.workspace} · {n} readable files{f', {m} with “{arg}”' if arg else ''}:",
            f"{session.workspace} · 可读文件 {n} 个{f'，含「{arg}」的 {m} 个' if arg else ''}：",
        ),
        "dim",
    )
    for item in wanted[:FILES_SHOWN]:
        size = f"{int(str(item['bytes'])):,}"
        session.say(t(f"  {item['path']}  ({size} bytes)", f"  {item['path']}  ({size} 字节)"))
    if m > FILES_SHOWN:
        more = m - FILES_SHOWN
        session.say(
            t(
                f"  … {more} more; narrow it with /files WORD",
                f"  … 还有 {more} 个，用 /files 关键字 缩小范围",
            ),
            "dim",
        )


def tools(session: Session, _arg: str) -> None:
    """`/tools`: every registered tool, and whether it only reads."""
    catalog = session.runtime.deps.catalog
    session.say(
        t(
            "Tools (✓ read-only · ! may have side effects; given to the model only as a task"
            " needs them):",
            "工具目录（✓ 只读 · ! 可能有副作用；按任务需要才交给模型）：",
        ),
        "dim",
    )
    for name in catalog.names():
        manifest = catalog.manifest(name)
        if manifest is None:
            continue
        mark = "✓" if manifest.rereadable else "!"
        session.say(f"  {mark} {name:<28} {manifest.description[:70]}")


def mcp(session: Session, arg: str) -> None:
    """`/mcp` status; `/mcp add|add-readonly NAME COMMAND [ARGS…]`; `/mcp remove NAME`."""
    try:
        words = shlex.split(arg)
    except ValueError as error:
        session.say(t(f"Unmatched quotes: {error}", f"引号没配对：{error}"), "red")
        return
    if not words:
        _mcp_status(session)
        return
    problem = edit_mcp(words)
    if problem:
        session.say(problem, "red")
        return
    session.runtime.reload_mcp()
    _mcp_status(session)


def edit_mcp(words: list[str]) -> str | None:
    """Apply `add|add-readonly NAME COMMAND [ARGS…]` or `remove NAME` to mcp.json; why not, if not.

    Needs no model, so `taw mcp add` also works before a provider is set up.
    """
    try:
        if words[:1] in (["add"], ["add-readonly"]) and len(words) >= 3:
            put_server(words[1], words[2], words[3:], words[0] == "add-readonly")
        elif words[:1] == ["remove"] and len(words) == 2:
            remove_server(words[1])
        else:
            return _mcp_usage()
    except McpConfigRefused as error:
        return t(f"Not changed: {error}", f"没改成：{error}")
    return None


def _kind(read_only: object) -> str:
    return t("read-only", "只读") if read_only else t("may have side effects", "可能有副作用")


def saved_servers(reason: str | None = None) -> list[str]:
    """Servers written in mcp.json but not running, one line each with why."""
    if reason is None:
        reason = (
            t(
                'not started: the MCP package is not installed (pip install "taw[mcp]")',
                '没有启动：没装 MCP 组件（pip install "taw[mcp]"）',
            )
            if find_spec("mcp") is None
            else t("not started", "没有启动")
        )
    return [
        f"  {name}  {Path(str(spec.get('command', ''))).name} · {_kind(spec.get('read_only'))}"
        f" · {reason}"
        for name, spec in read_servers().items()
    ]


def _mcp_status(session: Session) -> None:
    servers = session.runtime.mcp.servers if session.runtime.mcp else {}
    path = config_path()
    session.say(t(f"MCP servers (settings file {path}):", f"MCP 服务（配置文件 {path}）："), "dim")
    idle = [] if servers else saved_servers()
    for line in idle:
        session.say(line, "amber")
    if not servers and not idle:
        session.say(_none_yet())
    for name, info in servers.items():
        error, n = info.get("error"), len(info.get("tools") or [])
        state = (
            t(f"cannot connect: {error}", f"连接失败：{error}")
            if error
            else t(f"{n} tools", f"{n} 个工具")
        )
        session.say(f"  {name}  {info['command']} · {_kind(info.get('read_only'))} · {state}")
    session.say(_mcp_usage(), "dim")


def clear(session: Session, _arg: str) -> None:
    """`/clear`: wipe the screen (the conversation itself is kept)."""
    if session.out.isatty():
        session.out.write("\033[2J\033[3J\033[H")
        session.out.flush()
    else:
        session.say(
            t(
                "(Not a terminal, so no screen to clear; the conversation is kept.)",
                "（不是终端，没有可清的屏幕；对话保留。）",
            ),
            "dim",
        )
