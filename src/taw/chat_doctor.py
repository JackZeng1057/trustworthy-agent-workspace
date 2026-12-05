"""`/doctor` and `taw doctor`: what this terminal runs on, checked locally (design.md 5.5).

No network calls. Split from `chat_tools.py` once its words came in two languages (9.74).
"""

from __future__ import annotations

import os
import platform
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from taw.adapters import keep_awake
from taw.adapters.provider_file import overlay_path, overridden, read_overlay
from taw.chat_computer import browser_state
from taw.chat_view import pad
from taw.domain.execution import Capabilities
from taw.env import env, home_path
from taw.i18n import lang, t

if TYPE_CHECKING:
    from taw.chat_session import Session


def _awake_state() -> str:
    """Whether a running task keeps the computer from idle-sleeping (design.md 9.62)."""
    if not keep_awake.enabled():
        return t("off (TAW_KEEP_AWAKE=off)", "关闭（TAW_KEEP_AWAKE=off）")
    if not (how := keep_awake.method()):
        return t("not supported on this system", "这台系统不支持")
    mac = sys.platform == "darwin"
    lid = (
        t(
            "; closing the lid still sleeps unless on power with an external display",
            "；合盖仍会休眠，除非接着电源和外接显示器",
        )
        if mac
        else ""
    )
    return t(
        f"on while a task runs · {how} (keeps going with the screen off){lid}",
        f"任务运行时开启 · {how}（熄屏也继续）{lid}",
    )


def _sandbox_state(found: Capabilities | None) -> str:
    if found is None or not found.available:
        reason = found.reason if found else t("not checked", "没有检测")
        return t(f"off ({reason})", f"未启用（{reason}）")
    return t(f"available · {found.backend}", f"可用 · {found.backend}")


def _workspace_state(root: str | None) -> str:
    if not root:
        return t("none", "不使用")
    path = Path(root)
    readable = path.is_dir() and os.access(path, os.R_OK)
    return t(
        f"{root} ({'readable' if readable else 'not readable'})",
        f"{root}（{'可读' if readable else '读不了'}）",
    )


def _home_state() -> str:
    home = home_path()
    writable = home.is_dir() and os.access(home, os.W_OK)
    return t(
        f"{home} ({'writable' if writable else 'not writable'})",
        f"{home}（{'可写' if writable else '写不了'}）",
    )


def _model_rows(session: Session) -> list[tuple[str, str]]:
    runtime, deps = session.runtime, session.runtime.deps
    fabric = runtime.fabric
    key_here = (
        t("saved in provider.env", "已保存在 provider.env")
        if read_overlay().get("TAW_API_KEY")
        else t("from the environment or TAW's config", "来自环境变量或 TAW 配置")
    )
    n, default = len(fabric.model_ids()), fabric.default_model
    built_in = t("built-in model", "程序内置模型")
    return [
        ("Python", f"{platform.python_version()} · {platform.system()} {platform.machine()}"),
        (t("Models", "模型"), t(f"{n}, default {default}", f"{n} 个，默认 {default}")),
        (t("Address", "地址"), getattr(deps.model, "base_url", "") or built_in),
        (
            t("Key", "密钥"),
            key_here
            if runtime.configured
            else t("not needed (built-in model)", "不需要（程序内置模型）"),
        ),
        (t("Fixed by env", "被环境变量固定"), t(", ", "、").join(overridden()) or t("none", "无")),
        (
            t("Context limit", "上下文上限"),
            t(
                f"{deps.model.context_limit_tokens:,} tokens",
                f"{deps.model.context_limit_tokens:,} Token",
            ),
        ),
        (
            t("Search", "检索"),
            deps.retrieval.mode_label if deps.retrieval else t("off", "关闭"),
        ),
    ]


def _service_rows(session: Session) -> list[tuple[str, str]]:
    runtime, deps = session.runtime, session.runtime.deps
    servers = runtime.mcp.servers if runtime.mcp else {}
    broken = t(", ", "、").join(name for name, info in servers.items() if info.get("error"))
    n, tools = len(servers), len(deps.extra_tools)
    mcp = t(f"{n} servers, {tools} tools", f"{n} 个服务、{tools} 个工具")
    if broken:
        mcp += t(f"; cannot reach: {broken}", f"，连不上：{broken}")
    multi = runtime.orchestration and runtime.orchestration.coordinator.enabled
    web = (
        t("off", "关闭")
        if env("WEB_CONFIG") == "off"
        else t("on (this machine or with a token only)", "开启（仅本机或带口令）")
    )
    return [
        ("MCP", mcp),
        (t("Workspace", "工作区"), _workspace_state(session.workspace)),
        (t("Sandbox", "沙箱命令"), _sandbox_state(runtime.sandbox)),
        (t("Project tests", "项目测试"), _sandbox_state(runtime.tests)),
        (t("Browser", "受控浏览器"), browser_state(runtime.browser)),
        (t("Multi-agent", "多 Agent"), t("on", "开启") if multi else t("off", "关闭")),
        (t("Keep awake", "防休眠"), _awake_state()),
        (t("Data folder", "数据目录"), _home_state()),
        (t("Page settings", "网页改配置"), web),
    ]


def doctor(session: Session, _arg: str) -> None:
    """`/doctor`: what this terminal runs on, checked locally (no network calls)."""
    rows = _model_rows(session) + _service_rows(session)
    session.say(
        t("Environment check (this machine only, offline):", "环境诊断（只查本机，不联网）："),
        "dim",
    )
    if lang() == "zh":
        for label, value in rows:
            session.say(f"  {label:<10} {value}")
    else:
        for label, value in rows:
            session.say(f"  {pad(label, 15)}{value}")
    session.say(t(f"  Settings file  {overlay_path()}", f"  设置文件   {overlay_path()}"), "dim")
