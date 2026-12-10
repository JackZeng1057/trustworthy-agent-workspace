"""Shell subcommands that run a conversation command once (design.md 5.19).

Ported from TAW's shell layer (`agent doctor`, `agent tools list`, ...). Each one
runs the same code as its slash command in the conversation, so the two cannot
drift: `taw doctor` prints what `/doctor` prints. A red line means it failed,
and the exit code says so.
"""

from __future__ import annotations

import re
import shlex
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

from taw.adapters.config import DEFAULT_CONFIG, ProviderConfigError, setting
from taw.adapters.mcp_config import config_path
from taw.adapters.provider_file import overlay_path, overridden, read_overlay
from taw.chat import ChatSession
from taw.chat_agents import agents
from taw.chat_computer import computer
from taw.chat_provider import shell as provider_shell
from taw.chat_session import Session
from taw.chat_skills import show_rules, show_skills
from taw.chat_tools import doctor, edit_mcp, files, mcp, saved_servers, tools
from taw.cli_probe import probe
from taw.first_run import unconfigured_doctor
from taw.i18n import t
from taw.runtime import open_runtime
from taw.runtime_settings import home_dir

Handler = Callable[[list[str]], int]
SlashCommand = Callable[[Session, str], None]


# Hints the slash commands print, in the words the shell takes (`/mcp add` → `taw mcp add`).
# "/agents a | b [| c]" (either language) becomes `taw agents run "a | b [| c]"`.
_HELPER_RUN = re.compile(r"/agents ([^·\n]*?\|[^·\n]*?\])")
_SHELL_WORDS = {
    "agents": "taw agents",
    "mcp": "taw mcp",
    "skills": "taw skills",
    "files": "taw files",
    "rerun": "taw capsule rerun",
    "workspace": "--workspace",
}
# A slash word on its own, not part of a path such as ~/.taw/mcp.json or /browser/plans.
_SLASH = re.compile(rf"(?<![\w./~-])/({'|'.join(_SHELL_WORDS)})(?![\w./-])")


def in_shell_words(text: str) -> str:
    text = _HELPER_RUN.sub(r'taw agents run "\1"', text)
    return _SLASH.sub(lambda m: _SHELL_WORDS[m.group(1)], text)


@dataclass
class ShellSession(ChatSession):
    """A conversation session that only runs one command; remembers whether it failed."""

    failed: bool = False

    def say(self, text: str, tone: str | None = None) -> None:
        self.failed = self.failed or tone == "red"
        super().say(in_shell_words(text), tone)


def split_workspace(argv: list[str]) -> tuple[list[str], str | None]:
    """Take `--workspace PATH` (default: the current folder) or `--no-workspace` out of argv."""
    rest, root = list(argv), str(Path.cwd())
    if "--no-workspace" in rest:
        rest.remove("--no-workspace")
        root = ""
    if "--workspace" in rest:
        at = rest.index("--workspace")
        if at + 1 >= len(rest):
            raise SystemExit("--workspace needs a folder")
        root = str(Path(rest[at + 1]).expanduser().resolve())
        del rest[at : at + 2]
    return rest, root or None


@contextmanager
def shell_session(workspace: str | None) -> Iterator[ShellSession]:
    runtime = open_runtime()
    try:
        yield ShellSession(runtime, workspace)
    finally:
        runtime.close()


def slash(command: SlashCommand, *, drop: tuple[str, ...] = ()) -> Handler:
    """`taw NAME args` runs `/NAME args`; words in `drop` (like `list`, `status`) are optional."""

    def run(argv: list[str]) -> int:
        words, root = split_workspace(argv)
        if words[:1] and words[0] in drop:
            words = words[1:]
        with shell_session(root) as session:
            command(session, shlex.join(words) if command is mcp else " ".join(words))
            return 1 if session.failed else 0

    return run


def _agents(argv: list[str]) -> int:
    """`taw agents [status]`; `taw agents run "甲 | 乙"` runs read-only helpers (costs tokens)."""
    words, root = split_workspace(argv)
    if words[:1] == ["run"] and len(words) > 1:
        return slash(agents)([*words[1:], *_where(root)])
    if words and words != ["status"]:
        raise SystemExit(
            t(
                'usage: taw agents [status] | taw agents run "TASK A | TASK B"',
                'usage: taw agents [status] | taw agents run "任务甲 | 任务乙"',
            )
        )
    return slash(agents)(_where(root))


def _where(root: str | None) -> list[str]:
    return ["--workspace", root] if root else ["--no-workspace"]


def _executor(argv: list[str]) -> int:
    """`taw executor [status]`: where allowlisted commands would run (design.md 5.15)."""
    with shell_session(None) as session:
        found = session.runtime.sandbox
        if found is None or not found.available:
            why = found.reason if found else t("not checked", "没有检测")
            print(t(f"Sandbox: off ({why})", f"沙箱：未启用（{why}）"))
            print(
                t(
                    "  Set TAW_EXECUTOR_OCI_IMAGE (an image pinned by digest), or on macOS set "
                    "TAW_ALLOW_DEPRECATED_SANDBOX_EXEC=1.",
                    "  设 TAW_EXECUTOR_OCI_IMAGE（固定 digest 的镜像）或在 macOS 上设 "
                    "TAW_ALLOW_DEPRECATED_SANDBOX_EXEC=1。",
                )
            )
            return 1
        print(t("Sandbox: available · ", "沙箱：可用 · ") + f"{found.backend}\n  {found.reason}")
    return 0


def _config(argv: list[str]) -> int:
    """`taw config [show]`: where each provider setting comes from. Never prints the key."""
    if argv not in ([], ["show"]):
        raise SystemExit(
            t(
                "usage: taw config [show]  (to set a key or model: taw provider add)",
                "用法：taw config [show]（设置密钥或模型：taw provider add）",
            )
        )
    saved = read_overlay()
    fixed = set(overridden())
    there = t("exists", "有") if saved else t("not yet", "还没有")
    print(t(f"Settings file: {overlay_path()} ({there})", f"设置文件：{overlay_path()}（{there}）"))
    print(
        t(
            f"Key file: {DEFAULT_CONFIG} (read only, never rewritten)",
            f"密钥文件：{DEFAULT_CONFIG}（只读，从不改写）",
        )
    )
    names = (
        "TAW_PROVIDER_BASE_URL",
        "TAW_MODEL",
        "TAW_MODELS",
        "TAW_ESCALATION_MODEL",
        "TAW_API_KEY",
    )
    for name in names:
        where = (
            t("environment", "环境变量")
            if name in fixed
            else "provider.env"
            if name in saved
            else "config.env"
        )
        value = setting(name)
        if name == "TAW_API_KEY":  # never shown, only whether it is there
            value = t("set (hidden)", "已设置（不显示）") if value else ""
        print(f"  {name:<21} {value or '-'}  ← {where if value else t('not set', '没有设置')}")
    print(t("MCP settings: ", "MCP 配置：") + str(config_path()))
    return 0


def _init(argv: list[str]) -> int:
    """`taw init`: create the data folder and say what is still missing."""
    home = home_dir()
    for name in ("attachments", "capsules"):
        (home / name).mkdir(mode=0o700, exist_ok=True)
    print(
        t(
            f"Data folder: {home} (only you can read and write it)",
            f"数据目录：{home}（只有你能读写）",
        )
    )
    with shell_session(None) as session:
        models = session.runtime.fabric.model_ids()
    listed = t(", ", "、").join(models)
    print(t(f"Models: {len(models)} ({listed})", f"模型：{len(models)} 个（{listed}）"))
    print(
        t(
            "Next: taw doctor checks the setup · taw starts a chat · taw serve opens the page",
            "下一步：taw doctor 检查环境 · taw 进入对话 · taw serve 打开网页",
        )
    )
    return 0


def _doctor(argv: list[str]) -> int:
    """`taw doctor`, which also answers before a model is set up: that is when it helps most."""
    try:
        return slash(doctor)(argv)
    except ProviderConfigError as error:
        print(unconfigured_doctor(error), file=sys.stderr)
        return 2


def _mcp(argv: list[str]) -> int:
    """`taw mcp …`; before a model is set up it still edits mcp.json, and starts nothing."""
    try:
        return slash(mcp, drop=("status",))(argv)
    except ProviderConfigError:
        pass
    words = split_workspace(argv)[0]
    words = words[1:] if words[:1] == ["status"] else words
    problem = edit_mcp(words) if words else None
    if problem:
        print(in_shell_words(problem), file=sys.stderr)
        return 2
    idle = t(
        "not started: no model set up yet (taw provider add)",
        "没有启动：还没配置模型（taw provider add）",
    )
    lines = saved_servers(idle) or [t("  None yet.", "  还没有。")]
    print(
        t(
            f"MCP servers (settings file {config_path()}):",
            f"MCP 服务（配置文件 {config_path()}）：",
        )
    )
    print("\n".join(lines))
    return 0


def _version(argv: list[str]) -> int:
    print(f"taw {metadata.version('taw')}")
    return 0


def _serve(argv: list[str]) -> int:
    """`taw serve`: the task API and web page (same as `taw-api`)."""
    from taw.serve import main as serve  # noqa: PLC0415  (only when serving)

    serve()
    return 0


INFO: dict[str, Handler] = {
    "doctor": _doctor,
    "probe": probe,
    "provider": provider_shell,
    "tools": slash(tools, drop=("list",)),
    "mcp": _mcp,
    "skills": slash(show_skills, drop=("list",)),
    "packs": slash(show_skills, drop=("list",)),
    "instructions": slash(show_rules),
    "files": slash(files, drop=("list",)),
    "browser": slash(computer, drop=("status",)),
    "agents": _agents,
    "executor": _executor,
    "config": _config,
    "init": _init,
    "serve": _serve,
    "version": _version,
}
