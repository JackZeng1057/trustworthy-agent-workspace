"""Run a program with a time limit and an output cap (design.md 5.15).

Output past the cap is not kept: the program is stopped instead of being left to
fill memory, and the result says it was cut. With `tail` the program runs on and the
last bytes are kept instead (a test run's summary is at its end, design.md 5.25). The
program runs in its own process group so a timeout also ends anything it started
(on Windows: its own process tree, ended with `taskkill /T`).
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import IO, Any


@dataclass(frozen=True)
class Outcome:
    exit_code: int | None
    stdout: str
    stderr: str
    truncated: bool
    timed_out: bool
    duration_ms: int


class _Capped:
    """Collects one stream up to `limit` bytes; past it, asks for the program to stop."""

    def __init__(
        self, stream: IO[bytes], limit: int, overflow: threading.Event, tail: bool = False
    ) -> None:
        self.data, self.limit, self.overflow = bytearray(), limit, overflow
        self.tail, self.cut = tail, False
        self.thread = threading.Thread(target=self._drain, args=(stream,), daemon=True)
        self.thread.start()

    def _drain(self, stream: IO[bytes]) -> None:
        while chunk := stream.read(8_192):
            if self.tail:
                self.data += chunk
                if len(self.data) > self.limit:
                    del self.data[: len(self.data) - self.limit]
                    self.cut = True
                continue
            room = self.limit - len(self.data)
            self.data += chunk[: max(0, room)]
            if len(chunk) > room:
                self.overflow.set()
                return

    def text(self) -> str:
        return self.data.decode("utf-8", errors="replace")


def run_bounded(
    argv: list[str], cwd: str, env: dict[str, str], timeout_s: float, max_bytes: int
) -> Outcome:
    return _run(argv, cwd, env, _Limits(timeout_s, max_bytes, tail=False))


def run_keeping_tail(
    argv: list[str], cwd: str, env: dict[str, str], timeout_s: float, max_bytes: int
) -> Outcome:
    """Like `run_bounded`, but the program runs on past the cap and the end is kept."""
    return _run(argv, cwd, env, _Limits(timeout_s, max_bytes, tail=True))


# Its own process group, so stopping it also stops what it started.
_OWN_GROUP: dict[str, Any]
if sys.platform == "win32":
    _OWN_GROUP = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
else:
    _OWN_GROUP = {"start_new_session": True}


@dataclass(frozen=True)
class _Limits:
    timeout_s: float
    max_bytes: int
    tail: bool


def _run(argv: list[str], cwd: str, env: dict[str, str], limits: _Limits) -> Outcome:
    timeout_s, max_bytes, tail = limits.timeout_s, limits.max_bytes, limits.tail
    started = time.monotonic()
    process = subprocess.Popen(  # noqa: S603  (argv is fixed paths plus checked arguments)
        argv,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **_OWN_GROUP,
    )
    assert process.stdout is not None and process.stderr is not None
    overflow = threading.Event()
    out = _Capped(process.stdout, max_bytes, overflow, tail)
    err = _Capped(process.stderr, max_bytes if tail else max_bytes // 4, overflow, tail)
    timed_out = not _wait(process, overflow, started + timeout_s)
    if timed_out or overflow.is_set():
        _stop(process)
    for capped in (out, err):
        capped.thread.join(timeout=2)
    with contextlib.suppress(OSError):
        process.stdout.close()
        process.stderr.close()
    return Outcome(
        exit_code=None if timed_out else process.returncode,
        stdout=out.text(),
        stderr=err.text(),
        truncated=overflow.is_set() or out.cut or err.cut,
        timed_out=timed_out,
        duration_ms=round((time.monotonic() - started) * 1_000),
    )


def _wait(process: subprocess.Popen[bytes], overflow: threading.Event, deadline: float) -> bool:
    """True when the program ended (or overflowed) before the deadline."""
    while time.monotonic() < deadline:
        if process.poll() is not None or overflow.is_set():
            return True
        time.sleep(0.01)
    return process.poll() is not None


def _stop(process: subprocess.Popen[bytes]) -> None:
    if sys.platform == "win32":
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(  # noqa: S603  (fixed system tool, a pid we started)
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],  # noqa: S607
                capture_output=True, timeout=10, check=False,
            )  # fmt: skip
        with contextlib.suppress(OSError):
            process.kill()  # if taskkill could not run, at least the program itself
    else:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(timeout=5)
