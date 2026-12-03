"""Keep the computer from idle-sleeping while a task runs (design.md 9.62).

A task left to run with the screen off used to stop when the machine went to sleep.
While at least one task runs in this process, TAW asks the system not to sleep when idle;
the display may still turn off. The request ends with the last running task, and it dies
with the process, so a crash never leaves the machine awake.

Closing a laptop's lid is different: macOS sleeps regardless of such requests (unless an
external display and power are connected), as it does for every other app. `TAW_KEEP_AWAKE=off`
turns this off.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager

from taw.env import env

_log = logging.getLogger(__name__)


def enabled() -> bool:
    return env("KEEP_AWAKE", "on").strip().lower() not in {"off", "0", "false", "no"}


def method() -> str:
    """How this system is kept awake, '' when it cannot be (shown by `taw doctor`)."""
    if sys.platform == "darwin" and shutil.which("caffeinate"):
        return "caffeinate -i"
    if sys.platform.startswith("linux") and shutil.which("systemd-inhibit"):
        return "systemd-inhibit"
    if sys.platform == "win32":
        return "SetThreadExecutionState"
    return ""


class KeepAwake:
    """One request for the whole process, held while any of its tasks runs."""

    def __init__(self, hold: Callable[[threading.Event], None] | None = None) -> None:
        self._hold = hold or _hold
        self._lock = threading.Lock()
        self._running = 0
        self._stop: threading.Event | None = None

    @contextmanager
    def held(self) -> Iterator[None]:
        """Hold the request for as long as the block runs; parallel runs share one."""
        with self._lock:
            self._running += 1
            if self._running == 1 and enabled() and method():
                self._stop = threading.Event()
                threading.Thread(
                    target=self._hold, args=(self._stop,), daemon=True, name="taw-awake"
                ).start()
        try:
            yield
        finally:
            with self._lock:
                self._running -= 1
                if self._running == 0 and self._stop is not None:
                    self._stop.set()
                    self._stop = None


def _hold(stop: threading.Event) -> None:
    """Keep the request until `stop` is set; a failure only costs the request itself."""
    try:
        if sys.platform == "win32":
            _hold_windows(stop)
            return
        quiet = subprocess.DEVNULL
        process = subprocess.Popen(_command(), stdin=quiet, stdout=quiet, stderr=quiet)  # noqa: S603
        stop.wait()
        process.terminate()
        process.wait(timeout=5)
    except Exception:  # never a reason for a task to fail
        _log.warning("Could not keep the computer awake", exc_info=True)


def _command() -> list[str]:
    pid = str(os.getpid())
    if sys.platform == "darwin":  # -w: ends with this process, even if it crashes
        return ["caffeinate", "-i", "-w", pid]
    return [
        "systemd-inhibit",
        "--what=idle:sleep",
        "--who=TAW",
        "--why=A task is running",
        "--mode=block",
        "tail",
        f"--pid={pid}",
        "-f",
        "/dev/null",
    ]


def _hold_windows(stop: threading.Event) -> None:
    import ctypes  # noqa: PLC0415  (Windows only)

    continuous, system_required = 0x80000000, 0x00000001
    kernel = ctypes.windll.kernel32  # type: ignore[attr-defined]
    kernel.SetThreadExecutionState(continuous | system_required)  # held by this thread
    stop.wait()
    kernel.SetThreadExecutionState(continuous)


_PROCESS = KeepAwake()  # one request per process, however many tasks run in it


def awake() -> AbstractContextManager[None]:
    return _PROCESS.held()
