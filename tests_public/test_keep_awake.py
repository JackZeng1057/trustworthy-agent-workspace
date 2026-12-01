"""A running task keeps the computer from idle-sleeping, and only while it runs (9.62)."""

from __future__ import annotations

import threading
import time

import pytest

from taw.adapters import keep_awake
from taw.adapters.keep_awake import KeepAwake


def _recorder() -> tuple[KeepAwake, list[str]]:
    seen: list[str] = []

    def hold(stop: threading.Event) -> None:
        seen.append("start")
        stop.wait()
        seen.append("stop")

    return KeepAwake(hold), seen


def _settle(seen: list[str], count: int) -> None:
    deadline = time.monotonic() + 5
    while len(seen) < count and time.monotonic() < deadline:
        time.sleep(0.01)


def test_parallel_tasks_share_one_request_that_ends_with_the_last(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TAW_KEEP_AWAKE", "on")
    monkeypatch.setattr(keep_awake, "method", lambda: "test")
    awake, seen = _recorder()
    with awake.held():
        with awake.held():  # a second task starts while the first runs
            _settle(seen, 1)
        assert seen == ["start"]  # one task still runs: still awake
    _settle(seen, 2)
    assert seen == ["start", "stop"]


def test_turned_off_it_asks_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TAW_KEEP_AWAKE", "off")
    monkeypatch.setattr(keep_awake, "method", lambda: "test")
    awake, seen = _recorder()
    with awake.held():
        time.sleep(0.05)
    assert seen == []
