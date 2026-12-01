"""Where a project's tests run: a copy of the workspace, cut off from the network (design.md 5.25).

Tests execute the repository's code and write files, so they never run on the workspace
itself: a pinned container copies it into its own memory disk, the macOS sandbox into a
private temporary folder. With neither, or no test command set, the tool is not offered.
"""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from taw.adapters.bounded_process import Outcome, run_keeping_tail
from taw.adapters.sandbox import (
    PINNED_IMAGE,
    SAFE_PATH,
    SANDBOX_EXEC,
    OciSandbox,
    Setting,
    docker_env,
)
from taw.domain.execution import Capabilities, ExecutionDenied
from taw.domain.testing import (
    OUTPUT_KEEP_BYTES,
    TestRequest,
    TestRun,
    TestSetup,
    setup_from,
    shown_output,
)

MAX_COPY_BYTES = 1_000_000_000
NOT_COPIED = frozenset({".git", "__pycache__"})
COPY_STEP = ("tar -C /src --exclude=./.git --exclude=__pycache__ -cf - . "
             "| tar -C /work --no-same-owner -xf -")  # fmt: skip


class TestRunner(Protocol):
    def capabilities(self) -> Capabilities: ...

    def run(self, workspace_root: Path, request: TestRequest) -> TestRun: ...


def check_scratch(root: Path, request: TestRequest) -> None:
    """Scratch files are new files in folders the workspace has: an existing file is changed
    through an approved edit (5.6), and a mistyped folder would leave the test uncollected."""
    for path, _ in request.scratch:
        target = root / path
        if not target.parent.is_dir() or not target.parent.resolve().is_relative_to(root):
            raise ExecutionDenied(f"Scratch file {path}: its folder is not in the workspace")
        if target.exists() or target.is_symlink():
            raise ExecutionDenied(f"Scratch file {path} already exists: scratch files are new "
                                  "files; change existing ones with an approved edit")  # fmt: skip


def copy_size(root: Path) -> int:
    """Bytes a copy would take; refused past MAX_COPY_BYTES before anything is copied."""
    total = 0
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in NOT_COPIED]
        for name in files:
            path = Path(folder) / name
            total += path.lstat().st_size
            if total > MAX_COPY_BYTES:
                raise ExecutionDenied("The workspace is over 1 GB: too large to copy for tests")
    return total


def _left_out(root: Path) -> Callable[[str, list[str]], set[str]]:
    """What the copy leaves out: .git, caches, and links out of the workspace, which the
    sandbox refuses to follow anyway (pytest stops on the refusal while listing a folder)."""

    def ignore(folder: str, names: list[str]) -> set[str]:
        out = {n for n in names if n in NOT_COPIED}
        for name in names:
            path = Path(folder) / name
            if path.is_symlink() and not path.resolve().is_relative_to(root):
                out.add(name)
        return out

    return ignore


def _report(backend: str, request: TestRequest, outcome: Outcome) -> TestRun:
    output, trimmed = shown_output(outcome.stdout, outcome.stderr)
    return TestRun(backend=backend, targets=request.targets,
                   scratch_files=tuple(path for path, _ in request.scratch),
                   exit_code=outcome.exit_code,
                   passed=outcome.exit_code == 0, timed_out=outcome.timed_out,
                   duration_ms=outcome.duration_ms, output=output,
                   output_cut=trimmed or outcome.truncated)  # fmt: skip


class ContainerTests:
    """A container from an image pinned by digest, with the project's interpreter and packages."""

    def __init__(self, setup: TestSetup, image: str, docker: str) -> None:
        self.setup, self.image, self.docker = setup, image, docker

    def capabilities(self) -> Capabilities:
        found = OciSandbox(self.image, self.docker).capabilities()
        if not found.available:
            return found
        return Capabilities(backend="oci-container", available=True,
                            reason="pinned container on a copy of the workspace: no network, "
                                   "read-only root, memory, CPU and process limits")  # fmt: skip

    def argv(self, root: Path, name: str, request: TestRequest) -> list[str]:
        """The copy, then each scratch file (sent base64 in the environment: colima sees only
        the home folder, not this process's temporary one), then the command."""
        steps, scratch_env = [COPY_STEP], []
        for i, (path, text) in enumerate(request.scratch):
            scratch_env += [f"--env=TAW_SCRATCH_{i}={base64.b64encode(text.encode()).decode()}",
                            f"--env=TAW_SCRATCH_PATH_{i}={path}"]  # fmt: skip
            steps += [f'printf %s "$TAW_SCRATCH_{i}" | base64 -d > "/work/$TAW_SCRATCH_PATH_{i}"',
                      f"unset TAW_SCRATCH_{i} TAW_SCRATCH_PATH_{i}"]  # fmt: skip
        script = " && ".join([*steps, 'exec "$@"'])
        return [self.docker, "run", "--rm", "--name", name, "--network", "none", "--read-only",
                "--memory", "3g", "--cpus", "2", "--pids-limit", "256",
                "--security-opt", "no-new-privileges", "--cap-drop", "ALL",
                "--tmpfs", "/tmp:rw,exec,size=512m",  # noqa: S108  (the container's own tmpfs)
                "--tmpfs", "/work:rw,exec,size=2g", "--env", "HOME=/tmp",
                *(f"--env={name}={value}" for name, value in self.setup.env), *scratch_env,
                "--volume", f"{root}:/src:ro", "--workdir", "/work", self.image,
                "sh", "-c", script, "sh", *self.setup.command, *request.targets]  # fmt: skip

    def run(self, workspace_root: Path, request: TestRequest) -> TestRun:
        root = workspace_root.resolve()
        check_scratch(root, request)
        copy_size(root)
        name = f"taw-test-{uuid.uuid4().hex[:12]}"
        with tempfile.TemporaryDirectory(prefix="taw-test-") as tmp:
            env = {"PATH": f"{SAFE_PATH}:/opt/homebrew/bin:/usr/local/bin", "HOME": tmp,
                   **docker_env()}  # fmt: skip
            outcome = run_keeping_tail(self.argv(root, name, request), tmp, env,
                                       self.setup.timeout_s, OUTPUT_KEEP_BYTES)  # fmt: skip
            if outcome.timed_out:  # stopping the client leaves the container running
                subprocess.run([self.docker, "rm", "-f", name], capture_output=True, env=env,  # noqa: S603
                               timeout=30, check=False)  # fmt: skip
        return _report("oci-container", request, outcome)


def env_roots(first_word: str, home: Path) -> tuple[Path, ...]:
    """Folders the macOS sandbox must show for the command to start: for an interpreter
    in a virtual environment, the environment and the Python behind it. Refused when one
    of them would show the home folder or the model keys in ~/.taw."""
    if not first_word.startswith("/"):
        return ()
    hops = [Path(first_word)]  # each link on the way is looked up, so each must show
    while hops[-1].is_symlink() and len(hops) < 8:
        hops.append(hops[-1].parent / os.readlink(hops[-1]))
    roots = {p.parent.parent for p in hops} | {hops[0].resolve().parent.parent}
    keys = home / ".taw"
    for root in roots:
        if root in (keys, home, Path("/")) or root in keys.parents:
            raise ExecutionDenied(f"TAW_TEST_COMMAND would expose {root} to the tests: "
                                  "use an interpreter in its own environment folder")  # fmt: skip
    return tuple(sorted(r for r in roots if r.is_relative_to("/Users")))


def mac_test_profile(tmp: str, shown: tuple[Path, ...]) -> str:
    def text(value: str) -> str:
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

    return "\n".join([
        "(version 1)", "(allow default)", "(deny network*)", "(deny file-write*)",
        '(deny file-read* (subpath "/Users"))', '(deny file-read* (subpath "/Volumes"))',
        '(deny file-read* (subpath "/Network"))',
        '(deny file-read* (subpath "/private/tmp"))',
        '(deny file-read* (subpath "/private/var/folders"))',
        f"(allow file-read* (subpath {text(tmp)}))",
        f"(allow file-write* (subpath {text(tmp)}))",
        '(allow file-write* (literal "/dev/null"))',
        *(f"(allow file-read* (subpath {text(str(root))}))" for root in shown),
        # Their parent folders may be looked at (Python resolves its own path), not listed.
        *(f"(allow file-read-metadata (literal {text(str(up))}))"
          for up in sorted({up for root in shown for up in root.parents})),
    ])  # fmt: skip


class MacTests:
    """`sandbox-exec` on a copy in a private temporary folder (deprecated by Apple: opt-in)."""

    def __init__(self, setup: TestSetup) -> None:
        self.setup = setup
        self.shown = env_roots(setup.command[0], Path.home())

    def capabilities(self) -> Capabilities:
        return Capabilities(backend="macos-sandbox-exec", available=True,
                            reason="macOS sandbox-exec on a copy of the workspace: no network, "
                                   "writes only to the copy (deprecated by Apple)")  # fmt: skip

    def run(self, workspace_root: Path, request: TestRequest) -> TestRun:
        root = workspace_root.resolve()
        check_scratch(root, request)
        copy_size(root)
        with tempfile.TemporaryDirectory(prefix="taw-test-") as raw:
            tmp = Path(raw).resolve()
            work = tmp / "work"
            shutil.copytree(root, work, ignore=_left_out(root))  # links inside: copied
            for path, text in request.scratch:
                (work / path).write_text(text, encoding="utf-8")
            first = self.setup.command[0]
            bins = str(Path(first).parent) if first.startswith("/") else ""
            env = {"PATH": f"{bins}:{SAFE_PATH}" if bins else SAFE_PATH, "HOME": str(tmp),
                   "TMPDIR": str(tmp), "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8",
                   **dict(self.setup.env)}  # fmt: skip
            argv = [SANDBOX_EXEC, "-p", mac_test_profile(str(tmp), self.shown),
                    *self.setup.command, *request.targets]  # fmt: skip
            outcome = run_keeping_tail(argv, str(work), env, self.setup.timeout_s,
                                       OUTPUT_KEEP_BYTES)  # fmt: skip
        return _report("macos-sandbox-exec", request, outcome)


class NoTests:
    def __init__(self, reason: str) -> None:
        self.reason = reason

    def capabilities(self) -> Capabilities:
        return Capabilities(backend="unavailable", available=False, reason=self.reason)

    def run(self, workspace_root: Path, request: TestRequest) -> TestRun:
        raise ExecutionDenied(self.reason)


def choose_test_runner(setting: Setting) -> TestRunner:
    """A pinned container when configured and running; else the macOS sandbox when opted in."""
    try:
        setup = setup_from(setting("TAW_TEST_COMMAND"), setting("TAW_TEST_TIMEOUT_S"))
    except ValueError as error:
        return NoTests(f"test command not usable: {error}")
    if setup is None:
        return NoTests("no test command: set TAW_TEST_COMMAND")
    why = "no place to run tests: set TAW_TEST_OCI_IMAGE (pinned container)"
    image = setting("TAW_TEST_OCI_IMAGE").strip()
    if image:
        docker = shutil.which("docker") or shutil.which("podman")
        if not PINNED_IMAGE.match(image):
            why = "TAW_TEST_OCI_IMAGE must be pinned by digest (name@sha256:…)"
        elif docker is None:
            why = "TAW_TEST_OCI_IMAGE is set but neither docker nor podman is installed"
        elif (found := ContainerTests(setup, image, docker).capabilities()).available:
            return ContainerTests(setup, image, docker)
        else:
            why = found.reason
    if sys.platform == "darwin" and Path(SANDBOX_EXEC).exists():
        if setting("TAW_ALLOW_DEPRECATED_SANDBOX_EXEC").strip() == "1":
            try:
                return MacTests(setup)
            except ExecutionDenied as error:
                return NoTests(str(error))
        why += " or TAW_ALLOW_DEPRECATED_SANDBOX_EXEC=1 (macOS sandbox-exec)" if not image else ""
    return NoTests(why)
