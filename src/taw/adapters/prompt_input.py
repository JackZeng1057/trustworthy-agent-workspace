"""A line typed at a prompt that gives up after a while (2026-12-01).

`getpass` and `input` wait forever: a `taw provider add` left at its key prompt (its
terminal hidden or closed) was still waiting the next day. Here the wait is bounded;
None means nobody answered in time (or the input ended), and nothing was taken.
"""

from __future__ import annotations

import select
import sys
from collections.abc import Iterator
from contextlib import contextmanager, suppress

WAIT_S = 300.0  # five minutes: long enough to fetch a key from the maker's page


def ask(prompt: str, *, hidden: bool = False, wait_s: float = WAIT_S) -> str | None:
    """The line typed (stripped), or None when `wait_s` passed or the input ended."""
    stream = sys.stdin
    try:
        fd = stream.fileno()
    except (AttributeError, OSError, ValueError):  # a test's StringIO: no waiting to bound
        fd = -1
    if fd < 0 or sys.platform == "win32":  # select() cannot wait on a Windows console
        return _unbounded(prompt, hidden)
    print(prompt, end="", flush=True)
    with _no_echo(fd, hidden and stream.isatty()):
        ready, _, _ = select.select([fd], [], [], wait_s)
        line = stream.readline() if ready else None
    if hidden and stream.isatty():
        print()  # the Enter was not echoed
    if not line:  # timed out, or the input ended (Ctrl-D, a closed pipe)
        return None
    return line.strip()


def _unbounded(prompt: str, hidden: bool) -> str | None:
    if hidden and sys.stdin.isatty():
        import getpass  # noqa: PLC0415  (Windows consoles only)

        try:
            return getpass.getpass(prompt).strip()
        except EOFError:
            return None
    if not sys.stdin.isatty():
        line = sys.stdin.readline()
        return line.strip() if line else None
    try:
        return input(prompt).strip()
    except EOFError:
        return None


@contextmanager
def _no_echo(fd: int, hide: bool) -> Iterator[None]:
    """Typing is not shown while the block runs (a key), and echo comes back after."""
    if not hide:
        yield
        return
    import termios  # noqa: PLC0415  (POSIX only; Windows never gets here)

    before = termios.tcgetattr(fd)
    quiet = list(before)
    quiet[3] &= ~termios.ECHO
    termios.tcsetattr(fd, termios.TCSADRAIN, quiet)
    try:
        yield
    finally:
        with suppress(termios.error):
            termios.tcsetattr(fd, termios.TCSADRAIN, before)
