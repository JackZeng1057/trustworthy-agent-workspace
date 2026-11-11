"""Looking around from the terminal: `/files`, `/tools`, `/mcp`, `/doctor`, `/clear` (agent.md 5.5).

Ported from TAW's interactive commands. Everything here reads local state only;
`/doctor` makes no network call, and `/mcp add|remove` changes the same
`~/.taw-py/mcp.json` the page does and reconnects at once.
"""

from __future__ import annotations

import os
import platform
import shlex
from pathlib import Path
from typing import TYPE_CHECKING

from taw_py.adapters.mcp_config import McpConfigRefused, config_path, put_server, remove_server
from taw_py.adapters.provider_file import overlay_path, overridden, read_overlay
from taw_py.adapters.workspace import Workspace
from taw_py.chat_computer import browser_state
from taw_py.domain.execution import Capabilities
from taw_py.domain.tools import ToolFailure

if TYPE_CHECKING:
    from taw_py.chat import ChatSession

FILES_SHOWN = 50
_MCP_USAGE = "用法：/mcp · /mcp add 名字 命令 [参数…] · /mcp add-readonly … · /mcp remove 名字"


def files(session: ChatSession, arg: str) -> None:
    """`/files [筛选]`: the workspace's text files the tools can read."""
    if not session.workspace:
        session.say("现在不用工作区。用 /workspace 路径 选一个。", "dim")
        return
    try:
        found = Workspace(session.workspace).list_files()
    except (OSError, ValueError, ToolFailure) as error:
        session.say(f"读不了工作区：{error}", "red")
        return
    wanted = [f for f in found if arg.casefold() in str(f["path"]).casefold()]
    session.say(f"{session.workspace} · 可读文件 {len(found)} 个"
                f"{f'，含「{arg}」的 {len(wanted)} 个' if arg else ''}：", "dim")  # fmt: skip
    for item in wanted[:FILES_SHOWN]:
        session.say(f"  {item['path']}  ({int(str(item['bytes'])):,} 字节)")
    if len(wanted) > FILES_SHOWN:
        session.say(f"  … 还有 {len(wanted) - FILES_SHOWN} 个，用 /files 关键字 缩小范围", "dim")


def tools(session: ChatSession, _arg: str) -> None:
    """`/tools`: every registered tool, and whether it only reads."""
    catalog = session.runtime.deps.catalog
    session.say("工具目录（✓ 只读 · ! 可能有副作用；按任务需要才交给模型）：", "dim")
    for name in catalog.names():
        manifest = catalog.manifest(name)
        if manifest is None:
            continue
        mark = "✓" if manifest.rereadable else "!"
        session.say(f"  {mark} {name:<28} {manifest.description[:70]}")


def mcp(session: ChatSession, arg: str) -> None:
    """`/mcp` status; `/mcp add|add-readonly 名字 命令 [参数…]`; `/mcp remove 名字`."""
    try:
        words = shlex.split(arg)
    except ValueError as error:
        session.say(f"引号没配对：{error}", "red")
        return
    if not words:
        _mcp_status(session)
        return
    try:
        if words[0] in {"add", "add-readonly"} and len(words) >= 3:
            put_server(words[1], words[2], words[3:], words[0] == "add-readonly")
        elif words[0] == "remove" and len(words) == 2:
            remove_server(words[1])
        else:
            session.say(_MCP_USAGE, "red")
            return
    except McpConfigRefused as error:
        session.say(f"没改成：{error}", "red")
        return
    session.runtime.reload_mcp()
    _mcp_status(session)


def _mcp_status(session: ChatSession) -> None:
    servers = session.runtime.mcp.servers if session.runtime.mcp else {}
    session.say(f"MCP 服务（配置文件 {config_path()}）：", "dim")
    if not servers:
        session.say("  还没有。用 /mcp add 名字 命令 [参数…] 添加。")
    for name, info in servers.items():
        state = (
            f"连接失败：{info['error']}" if info.get("error") else f"{len(info['tools'])} 个工具"
        )
        kind = "只读" if info.get("read_only") else "可能有副作用"
        session.say(f"  {name}  {info['command']} · {kind} · {state}")
    session.say(_MCP_USAGE, "dim")


def doctor(session: ChatSession, _arg: str) -> None:
    """`/doctor`: what this terminal runs on, checked locally (no network calls)."""
    runtime, deps = session.runtime, session.runtime.deps
    fabric = runtime.fabric
    key_here = (
        "已保存在 provider.env" if read_overlay().get("TAW_API_KEY") else "来自环境变量或 TAW 配置"
    )
    servers = runtime.mcp.servers if runtime.mcp else {}
    broken = [name for name, info in servers.items() if info.get("error")]
    rows = [
        ("Python", f"{platform.python_version()} · {platform.system()} {platform.machine()}"),
        ("模型", f"{len(fabric.model_ids())} 个，默认 {fabric.default_model}"),
        ("地址", getattr(deps.model, "base_url", "") or "程序内置模型"),
        ("密钥", key_here if runtime.configured else "不需要（程序内置模型）"),
        ("被环境变量固定", "、".join(overridden()) or "无"),
        ("上下文上限", f"{deps.model.context_limit_tokens:,} Token"),
        ("检索", deps.retrieval.mode_label if deps.retrieval else "关闭"),
        (
            "MCP",
            f"{len(servers)} 个服务、{len(deps.extra_tools)} 个工具"
            + (f"，连不上：{'、'.join(broken)}" if broken else ""),
        ),
        ("工作区", _workspace_state(session.workspace)),
        ("沙箱命令", _sandbox_state(runtime.sandbox)),
        ("受控浏览器", browser_state(runtime.browser)),
        (
            "多 Agent",
            "开启"
            if runtime.orchestration and runtime.orchestration.coordinator.enabled
            else "关闭",
        ),
        ("数据目录", _home_state()),
        (
            "网页改配置",
            "关闭" if os.environ.get("TAW_PY_WEB_CONFIG") == "off" else "开启（仅本机或带口令）",
        ),
    ]
    session.say("环境诊断（只查本机，不联网）：", "dim")
    for label, value in rows:
        session.say(f"  {label:<10} {value}")
    session.say(f"  设置文件   {overlay_path()}", "dim")


def _sandbox_state(found: Capabilities | None) -> str:
    if found is None or not found.available:
        return f"未启用（{found.reason if found else '没有检测'}）"
    return f"可用 · {found.backend}"


def _workspace_state(root: str | None) -> str:
    if not root:
        return "不使用"
    path = Path(root)
    readable = path.is_dir() and os.access(path, os.R_OK)
    return f"{root}（{'可读' if readable else '读不了'}）"


def _home_state() -> str:
    home = Path(os.environ.get("TAW_PY_HOME", Path.home() / ".taw-py"))
    writable = home.is_dir() and os.access(home, os.W_OK)
    return f"{home}（{'可写' if writable else '写不了'}）"


def clear(session: ChatSession, _arg: str) -> None:
    """`/clear`: wipe the screen (the conversation itself is kept)."""
    if session.out.isatty():
        session.out.write("\033[2J\033[3J\033[H")
        session.out.flush()
    else:
        session.say("（不是终端，没有可清的屏幕；对话保留。）", "dim")
