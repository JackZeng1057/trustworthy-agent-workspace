"""Offline regression checks for SQLite busy_timeout, event listeners, and runtime cleanup."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest

from taw import runtime as runtime_mod
from taw.adapters.sqlite_db import BUSY_TIMEOUT_MS, open_sqlite
from taw.adapters.sqlite_store import SqliteStore
from taw.domain.events import Event
from taw.runtime import open_runtime
from tests_public.scripted import ScriptedModel


def test_open_sqlite_enables_wal_and_busy_timeout(tmp_path: Path) -> None:
    conn = open_sqlite(tmp_path / "taw.sqlite")
    try:
        mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
        timeout = int(conn.execute("PRAGMA busy_timeout").fetchone()[0])
    finally:
        conn.close()
    assert mode == "wal"
    assert timeout == BUSY_TIMEOUT_MS

    mem = open_sqlite(":memory:")
    try:
        mem_timeout = int(mem.execute("PRAGMA busy_timeout").fetchone()[0])
    finally:
        mem.close()
    assert mem_timeout == BUSY_TIMEOUT_MS


def test_sqlite_store_listen_is_idempotent_and_isolated(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "taw.sqlite")
    seen: list[str] = []

    def broken(_event: Event) -> None:
        raise RuntimeError("listener boom")

    def healthy(event: Event) -> None:
        seen.append(event.type)

    unsub_broken = store.listen(broken)
    unsub_healthy = store.listen(healthy)
    try:
        store.append("task-1", "run.started", {"k": "v"})
        assert seen == ["run.started"]
        # Repeated unsubscribe must be idempotent.
        unsub_broken()
        unsub_broken()
        store.append("task-1", "run.completed", {"status": "completed"})
        assert seen == ["run.started", "run.completed"]
    finally:
        unsub_healthy()
        store.close()


def test_sqlite_store_listen_is_thread_safe(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "taw.sqlite")
    errors: list[Exception] = []

    def churn() -> None:
        try:
            for _ in range(50):
                unsub = store.listen(lambda _e: None)
                unsub()
        except Exception as error:
            errors.append(error)

    def emit() -> None:
        try:
            for i in range(50):
                store.append("task-concurrent", "tool.called", {"i": i})
        except Exception as error:
            errors.append(error)

    threads = [threading.Thread(target=churn), threading.Thread(target=emit)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    store.close()
    assert errors == []


def test_runtime_close_continues_after_closer_error(tmp_path: Path) -> None:
    rt = open_runtime(home=tmp_path, model=ScriptedModel([]))
    closed: list[str] = []

    def bad_closer() -> None:
        closed.append("bad")
        raise RuntimeError("close failed")

    def good_closer() -> None:
        closed.append("good")

    rt._closers.extend([good_closer, bad_closer])
    rt.close()
    assert closed == ["bad", "good"]
    assert rt._closers == []


def test_reload_mcp_recovers_after_load_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rt = open_runtime(home=tmp_path, model=ScriptedModel([]))
    retired = threading.Event()

    class FakeMcp:
        names: tuple[str, ...] = ()

        def __init__(self) -> None:
            self.owners: dict[str, str] = {}

        def close(self, _timeout: float = 0.0) -> None:
            retired.set()

    fake = FakeMcp()
    rt.mcp = fake  # type: ignore[assignment]
    rt._closers.append(fake.close)

    def fail_load(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("mcp start failed")

    monkeypatch.setattr(runtime_mod, "load_mcp_tools", fail_load)
    try:
        with pytest.raises(RuntimeError, match="mcp start failed"):
            rt.reload_mcp()
        assert rt.mcp is None
        assert rt.deps.extra_tools == ()
        assert retired.wait(timeout=2.0)

        monkeypatch.setattr(runtime_mod, "load_mcp_tools", lambda *_a, **_k: None)
        rt.reload_mcp()
        assert rt.mcp is None
    finally:
        rt.close()


def test_open_runtime_cleans_up_on_mid_init_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed = 0
    real_close = SqliteStore.close

    def counted_close(self: SqliteStore) -> None:
        nonlocal closed
        closed += 1
        real_close(self)

    monkeypatch.setattr(SqliteStore, "close", counted_close)

    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("orchestration init failed")

    monkeypatch.setattr(runtime_mod, "_add_orchestration", boom)
    with pytest.raises(RuntimeError, match="orchestration init failed"):
        open_runtime(home=tmp_path, model=ScriptedModel([]))
    assert closed == 1


def test_sqlite_store_first_and_last_event_lookup(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "taw.sqlite")
    try:
        assert store.first_event("missing") is None
        assert store.last_event("missing") is None
        store.append("t1", "run.started", {"step": 1})
        store.append("t1", "tool.called", {"step": 2})
        store.append("t1", "run.completed", {"status": "completed"})
        store.append("t1", "tool.completed", {"late": True})

        first = store.first_event("t1")
        latest = store.last_event("t1")
        terminal = store.last_event("t1", ("run.completed", "run.failed", "budget.exceeded"))
        assert first is not None and first.sequence == 1 and first.type == "run.started"
        assert latest is not None and latest.sequence == 4 and latest.type == "tool.completed"
        assert terminal is not None and terminal.sequence == 3 and terminal.type == "run.completed"
    finally:
        store.close()
