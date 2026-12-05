"""Editing `~/.taw/mcp.json` from the page (design.md 5.13).

Only the person's own entries change: name, command, arguments and read_only.
A command is stored as an absolute path to an executable file, resolved once
when saved, so what runs later is exactly what the person saw. Other keys of an
entry (`env`, `cwd`) are kept as they are and never shown.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

from taw.env import env, home_path
from taw.i18n import t

NAME = r"^[a-z0-9][a-z0-9_-]{0,31}$"
MAX_ARGS = 32
MAX_ARG_CHARS = 1_000


class McpConfigRefused(ValueError):
    """A server entry that cannot be saved; the message says why."""


def config_path() -> Path:
    default = home_path() / "mcp.json"
    return Path(env("MCP_CONFIG") or default)


def read_servers(path: Path | None = None) -> dict[str, dict[str, Any]]:
    path = path or config_path()
    if not path.is_file():
        return {}
    servers = json.loads(path.read_text(encoding="utf-8")).get("servers", {})
    return servers if isinstance(servers, dict) else {}


def resolve_command(command: str) -> str:
    """An absolute path to an executable file; a bare name is looked up on PATH once."""
    text = command.strip()
    found = text if os.path.isabs(text) else shutil.which(text)
    if not found or not os.path.isfile(found) or not os.access(found, os.X_OK):
        raise McpConfigRefused(
            t(f"No runnable command found: {text}", f"找不到可执行的命令：{text}")
        )
    return str(Path(found).absolute())  # not resolve(): a venv python is a symlink that matters


def put_server(
    name: str, command: str, args: list[str], read_only: bool, path: Path | None = None
) -> dict[str, Any]:
    if not re.match(NAME, name):
        raise McpConfigRefused(
            t(
                "A name uses lowercase letters, digits, - and _, at most 32 characters",
                "名字只能用小写字母、数字、- 和 _，最多 32 个字符",
            )
        )
    if len(args) > MAX_ARGS or any(len(a) > MAX_ARG_CHARS for a in args):
        raise McpConfigRefused(
            t(
                f"At most {MAX_ARGS} arguments, each up to {MAX_ARG_CHARS} characters",
                f"参数最多 {MAX_ARGS} 个，每个不超过 {MAX_ARG_CHARS} 个字符",
            )
        )
    servers = read_servers(path)
    entry = {
        **servers.get(name, {}),
        "command": resolve_command(command),
        "args": list(args),
        "read_only": read_only,
    }
    servers[name] = entry
    _write(servers, path)
    return entry


def remove_server(name: str, path: Path | None = None) -> None:
    servers = read_servers(path)
    if name not in servers:
        raise McpConfigRefused(t(f"No server named {name}", f"没有名为 {name} 的服务"))
    del servers[name]
    _write(servers, path)


def _write(servers: dict[str, Any], path: Path | None) -> None:
    path = path or config_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_suffix(".part")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump({"servers": servers}, handle, ensure_ascii=False, indent=2)
    temporary.replace(path)
