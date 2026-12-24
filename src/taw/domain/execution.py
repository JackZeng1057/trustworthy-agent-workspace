"""Sandboxed commands: what may run, and what a run reports (design.md 5.15).

Ported from TAW's `command-policy`. Only read-only programs on an allowlist run,
each found at a fixed path (never through PATH), with arguments that cannot name
anything outside the workspace or make the program run another one or write.
Where they run (a container or the macOS sandbox) is the sandbox adapter's job;
without one the tool is not offered at all.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePosixPath, PureWindowsPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Backend = Literal["oci-container", "macos-sandbox-exec", "unavailable"]

TIMEOUT_S = 20.0
MAX_OUTPUT_BYTES = 65_536


class ExecutionDenied(Exception):
    """The command may not run; the message says why, for the model and for people."""


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    executable: str = Field(pattern=r"^[a-z][a-z0-9._+-]{0,63}$")
    args: tuple[str, ...] = Field(default=(), max_length=128)
    cwd: str = Field(default=".", min_length=1, max_length=4_096)


class Capabilities(BaseModel):
    model_config = ConfigDict(frozen=True)

    backend: Backend
    available: bool
    reason: str
    # Allowlisted commands present there; empty when it cannot be told (a container's image).
    commands: tuple[str, ...] = ()


class ExecutionResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    backend: Backend
    executable: str
    args: tuple[str, ...]
    exit_code: int | None
    stdout: str
    stderr: str
    truncated: bool
    timed_out: bool
    duration_ms: int


@dataclass(frozen=True)
class Rule:
    paths: tuple[str, ...]
    check: Callable[[tuple[str, ...]], None]
    # Fixed arguments placed before the model's, e.g. to switch off git's configurable hooks.
    prefix: tuple[str, ...] = ()


def _deny(message: str) -> None:
    raise ExecutionDenied(message)


def _common(args: tuple[str, ...]) -> None:
    for arg in args:
        if any(ch in arg for ch in "\0\r\n") or len(arg) > 8_192:
            _deny("Arguments cannot contain NUL or line breaks, or exceed 8,192 characters")
        values = [arg, arg.split("=", 1)[1]] if "=" in arg else [arg]
        for value in values:
            if _outside(value):
                _deny("Arguments cannot name paths outside the workspace (absolute, ~ or ..)")


def _outside(value: str) -> bool:
    if value.startswith(("/", "~", "\\")) or PureWindowsPath(value).drive:
        return True
    return ".." in PurePosixPath(value.replace("\\", "/")).parts


def _no_args(args: tuple[str, ...]) -> None:
    if args:
        _deny("pwd takes no arguments")


def _find(args: tuple[str, ...]) -> None:
    _common(args)
    acting = {
        "-delete",
        "-exec",
        "-execdir",
        "-ok",
        "-okdir",
        "-fprint",
        "-fprint0",
        "-fprintf",
        "-fls",
    }
    if acting & set(args):
        _deny("find actions that run a command or write a file are not allowed")


def _rg(args: tuple[str, ...]) -> None:
    _common(args)
    for arg in args:
        if any(
            arg == p or arg.startswith(f"{p}=") for p in ("--pre", "--hostname-bin", "--generate")
        ):
            _deny("rg options that run another program or write output are not allowed")


GIT_READS = frozenset({"diff", "log", "show", "status"})


def _git(args: tuple[str, ...]) -> None:
    _common(args)
    if any(
        a in {"-c", "--exec-path"} or a.startswith(("--config-env", "--exec-path=")) for a in args
    ):
        _deny("git options that change its configuration are not allowed")
    if next((a for a in args if not a.startswith("-")), None) not in GIT_READS:
        _deny("Only git status, log, diff and show are allowed")
    if any(a in {"--ext-diff", "--textconv"} or a.startswith("--output") for a in args):
        _deny("git options that run another program or write a file are not allowed")


_HOMEBREW = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin")
RULES: dict[str, Rule] = {
    "pwd": Rule(("/bin/pwd",), _no_args),
    "ls": Rule(("/bin/ls",), _common),
    "wc": Rule(("/usr/bin/wc",), _common),
    "find": Rule(("/usr/bin/find",), _find),
    "rg": Rule(tuple(f"{d}/rg" for d in _HOMEBREW), _rg),
    # Hooks a repository can configure (fsmonitor, pagers, external diff) are switched off.
    "git": Rule(
        tuple(f"{d}/git" for d in _HOMEBREW),
        _git,
        (
            "--no-pager",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "diff.external=",
        ),
    ),
}


def checked(command: Command) -> Rule:
    """The rule `command` runs under; ExecutionDenied when it may not run at all."""
    rule = RULES.get(command.executable)
    if rule is None:
        allowed = ", ".join(sorted(RULES))
        raise ExecutionDenied(f"{command.executable} is not allowed; allowed: {allowed}")
    rule.check(command.args)
    if _outside(command.cwd):
        raise ExecutionDenied("cwd must be a folder inside the workspace")
    return rule
