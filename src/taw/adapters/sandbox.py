"""Where allowlisted commands run: a pinned container or the macOS sandbox (design.md 5.15).

Ported from TAW's executors. Both cut the network, refuse every write outside a
private temporary folder, and keep the person's home out of reach except for the
workspace. With neither available the sandbox reports why and the tool is not
offered: commands never fall back to an ordinary process.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from taw.adapters.bounded_process import Outcome, run_bounded
from taw.domain.execution import (
    MAX_OUTPUT_BYTES,
    RULES,
    TIMEOUT_S,
    Capabilities,
    Command,
    ExecutionDenied,
    ExecutionResult,
    Rule,
    checked,
)

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
PINNED_IMAGE = re.compile(r"^[^\s@]+@sha256:[0-9a-f]{64}$")
SAFE_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
Setting = Callable[[str], str]


class Sandbox(Protocol):
    def capabilities(self) -> Capabilities: ...

    def run(self, workspace_root: Path, command: Command) -> ExecutionResult: ...


def _env(tmp: str) -> dict[str, str]:
    """No inherited variables: keys and tokens in this process never reach the command."""
    return {
        "PATH": SAFE_PATH,
        "LANG": "en_US.UTF-8",
        "LC_ALL": "en_US.UTF-8",
        "TMPDIR": tmp,
        "HOME": tmp,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_OPTIONAL_LOCKS": "0",
    }


def docker_env() -> dict[str, str]:
    """What the docker client itself needs from this process: its DOCKER_* settings, and
    its config folder, which HOME pointed at (the context, e.g. colima's socket, lives
    there). Only the client on this machine reads them; nothing reaches the container."""
    found = {k: v for k, v in os.environ.items() if k.startswith("DOCKER_")}
    return {"DOCKER_CONFIG": str(Path.home() / ".docker"), **found}


def _cwd(root: Path, relative: str) -> Path:
    folder = (root / relative).resolve()
    if (folder != root and root not in folder.parents) or not folder.is_dir():
        raise ExecutionDenied(f"cwd is not a folder inside the workspace: {relative}")
    return folder


def _result(backend: str, command: Command, outcome: Outcome) -> ExecutionResult:
    return ExecutionResult(
        backend=backend,  # type: ignore[arg-type]
        executable=command.executable,
        args=command.args,
        **outcome.__dict__,
    )


def mac_profile(workspace: Path, tmp: str, executable: str) -> str:
    def text(value: str) -> str:
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

    return "\n".join(
        [
            "(version 1)",
            "(allow default)",
            "(deny network*)",
            "(deny file-write*)",
            '(deny file-read* (subpath "/Users"))',
            '(deny file-read* (subpath "/Volumes"))',
            '(deny file-read* (subpath "/Network"))',
            # Other processes' temporary files; the run's own folder is allowed again below.
            '(deny file-read* (subpath "/private/tmp"))',
            '(deny file-read* (subpath "/private/var/folders"))',
            f"(allow file-read* (subpath {text(str(workspace))}))",
            f"(allow file-read* (subpath {text(tmp)}))",
            f"(allow file-read* (literal {text(executable)}))",
            f"(allow file-write* (subpath {text(tmp)}))",
            '(allow file-write* (literal "/dev/null"))',  # git opens it for writing
            # The workspace's parent folders may be looked at, not listed or read (ls -la, find).
            *(f"(allow file-read-metadata (literal {text(str(up))}))" for up in workspace.parents),
        ]
    )


def _installed(rule: Rule) -> str | None:
    return next((path for path in rule.paths if os.access(path, os.X_OK)), None)


class MacSandbox:
    """`sandbox-exec`: deprecated by Apple, so used only when the person opts in, as in TAW."""

    def capabilities(self) -> Capabilities:
        probe = subprocess.run(  # noqa: S603
            [SANDBOX_EXEC, "-p", "(version 1)\n(allow default)", "/usr/bin/true"],
            capture_output=True,
            timeout=5,
            env={},
            check=False,
        )
        if probe.returncode != 0:
            return Capabilities(
                backend="unavailable",
                available=False,
                reason="sandbox-exec exists but refused a test run",
            )
        reason = (
            "macOS sandbox-exec: no network, no writes, home and temp folders hidden "
            "except the workspace (deprecated by Apple)"
        )
        found = tuple(name for name in sorted(RULES) if _installed(RULES[name]))
        return Capabilities(
            backend="macos-sandbox-exec", available=True, reason=reason, commands=found
        )

    def run(self, workspace_root: Path, command: Command) -> ExecutionResult:
        rule = checked(command)
        executable = _installed(rule)
        if executable is None:
            raise ExecutionDenied(f"{command.executable} is not installed on this machine")
        root = workspace_root.resolve()
        folder = _cwd(root, command.cwd)
        with tempfile.TemporaryDirectory(prefix="taw-run-") as raw:
            tmp = str(Path(raw).resolve())
            argv = [
                SANDBOX_EXEC,
                "-p",
                mac_profile(root, tmp, executable),
                executable,
                *rule.prefix,
                *command.args,
            ]
            outcome = run_bounded(argv, str(folder), _env(tmp), TIMEOUT_S, MAX_OUTPUT_BYTES)
        return _result("macos-sandbox-exec", command, outcome)


class OciSandbox:
    """A container from an image pinned by digest: no network, read-only root and workspace."""

    def __init__(self, image: str, docker: str) -> None:
        self.image, self.docker = image, docker

    def capabilities(self) -> Capabilities:
        try:
            info = subprocess.run(  # noqa: S603
                [self.docker, "info"],
                capture_output=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            info = None
        if info is None or info.returncode != 0:
            why = "container engine is not running (docker info failed)"
            return Capabilities(backend="unavailable", available=False, reason=why)
        return Capabilities(
            backend="oci-container",
            available=True,
            reason="pinned container: no network, read-only root and workspace, "
            "CPU, memory and process limits",
        )

    def argv(self, root: Path, command: Command) -> list[str]:
        rule = checked(command)
        inside = (Path("/workspace") / command.cwd).as_posix()
        return [
            self.docker,
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--memory",
            "256m",
            "--cpus",
            "1",
            "--pids-limit",
            "64",
            "--security-opt",
            "no-new-privileges",
            "--cap-drop",
            "ALL",
            "--tmpfs",
            "/tmp:size=16m",  # noqa: S108  (the container's own tmpfs)
            "--env",
            "HOME=/tmp",
            "--volume",
            f"{root}:/workspace:ro",
            "--workdir",
            inside,
            self.image,
            command.executable,
            *rule.prefix,
            *command.args,
        ]

    def run(self, workspace_root: Path, command: Command) -> ExecutionResult:
        root = workspace_root.resolve()
        _cwd(root, command.cwd)
        with tempfile.TemporaryDirectory(prefix="taw-run-") as tmp:
            env = {**_env(tmp), "PATH": f"{SAFE_PATH}:/opt/homebrew/bin:/usr/local/bin"}
            env |= docker_env()
            outcome = run_bounded(self.argv(root, command), tmp, env, TIMEOUT_S, MAX_OUTPUT_BYTES)
        return _result("oci-container", command, outcome)


class NoSandbox:
    def __init__(self, reason: str) -> None:
        self.reason = reason

    def capabilities(self) -> Capabilities:
        return Capabilities(backend="unavailable", available=False, reason=self.reason)

    def run(self, workspace_root: Path, command: Command) -> ExecutionResult:
        raise ExecutionDenied(self.reason)


def choose_sandbox(setting: Setting) -> Sandbox:
    """A pinned container when configured and running; else the macOS sandbox when opted in."""
    why = "no sandbox: set TAW_EXECUTOR_OCI_IMAGE (pinned container)"
    image = setting("TAW_EXECUTOR_OCI_IMAGE").strip()
    if image:
        docker = shutil.which("docker") or shutil.which("podman")
        if not PINNED_IMAGE.match(image):
            why = "TAW_EXECUTOR_OCI_IMAGE must be pinned by digest (name@sha256:…)"
        elif docker is None:
            why = "TAW_EXECUTOR_OCI_IMAGE is set but neither docker nor podman is installed"
        elif (found := OciSandbox(image, docker).capabilities()).available:
            return OciSandbox(image, docker)
        else:
            why = found.reason
    if sys.platform == "darwin" and Path(SANDBOX_EXEC).exists():
        if setting("TAW_ALLOW_DEPRECATED_SANDBOX_EXEC").strip() == "1":
            return MacSandbox()
        why += " or TAW_ALLOW_DEPRECATED_SANDBOX_EXEC=1 (macOS sandbox-exec)" if not image else ""
    return NoSandbox(why)
