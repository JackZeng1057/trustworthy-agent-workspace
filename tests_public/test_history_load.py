"""Concurrency and history regression checks. No machine-specific timing assertions."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from pathlib import Path

from fastapi.testclient import TestClient

from taw.adapters.observation_store import SqliteObservationStore
from taw.adapters.sqlite_store import SqliteStore
from taw.api import ApiSettings, create_app
from taw.domain.model_stats import MAX_OBSERVATIONS, aggregate
from taw.domain.models import Observation
from taw.runtime import Runtime
from tests_public.scripted import ScriptedModel


def test_event_sequences_are_shared_across_connections(tmp_path: Path) -> None:
    ready = threading.Barrier(4)

    def append(store: SqliteStore) -> list[int]:
        ready.wait(timeout=5)
        return [store.append("shared", "tool.called", {}).sequence for _ in range(100)]

    with ExitStack() as stack:
        stores = [
            stack.enter_context(closing(SqliteStore(tmp_path / "taw.sqlite"))) for _ in range(4)
        ]
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(append, stores))
        expected = list(range(1, 401))
        assert sorted(seq for batch in results for seq in batch) == expected
        assert [e.sequence for e in stores[0].events("shared")] == expected


def test_first_event_order_and_usage_after_legacy_upgrade(tmp_path: Path) -> None:
    db = tmp_path / "old.sqlite"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(
            "CREATE TABLE events(task_id TEXT, sequence INTEGER, type TEXT, payload TEXT,"
            " PRIMARY KEY(task_id, sequence))"
        )
        conn.execute("INSERT INTO events VALUES('old',1,'run.started','{}')")
    with closing(SqliteStore(db)) as store:
        store.append("new", "run.started", {})
        store.append("old", "run.started", {})
        event = store.append("old", "model.completed", {"provider": "p", "usage": {}})
        store.append("old", "model.failed", {"provider": "p", "error": "offline"})
        assert store.tasks(1) == ["new"]
        assert store.tasks() == ["new", "old"]
        assert store.provider_usage(event.at)["p"]["calls"] == 1
        assert store.provider_usage(event.at)["p"]["last_error"] == "offline"


def test_progress_reconnect_across_batches(
    runtime: Callable[[ScriptedModel], Runtime],
) -> None:
    rt = runtime(ScriptedModel([]))
    store = rt.deps.store
    key = str(uuid.uuid4())
    for _ in range(513):
        store.append(key, "model.completed", {"usage": {"input_tokens": 2}})
    store.append(key, "helpers.started", {"helpers": [{"id": "a", "task_id": "child"}]})
    store.append("child", "run.completed", {"status": "completed"})
    cursor = store.append(key, "answer.checked", {"output_failures": ["is empty"]})
    for _ in range(512):
        store.append(key, "artifact.created", {})
    store.append(key, "model.completed", {"usage": {"input_tokens": 3}})
    store.append(key, "tool.completed", {"failed": True, "error": "visible"})
    end = store.append(key, "run.completed", {"status": "completed"})
    with TestClient(create_app(rt, ApiSettings())) as client:
        url = f"/ui/tasks/{key}"
        params = {"after": cursor.sequence}
        poll = client.get(url + "/steps", params=params).json()
        stream = client.get(url + "/stream", params=params)
        message = json.loads(stream.text.removeprefix("data: "))
        assert {k: message[k] for k in poll} == poll
        assert poll["last"] == end.sequence
        assert poll["task"]["check"]["kind"] == "failed"
        assert poll["usage"]["input"] == 1029
        assert poll["helpers"][0]["status"] == "completed"
        assert sum("visible" in s["text"] for s in poll["steps"]) == 1
        assert all(s["text"] != poll["task"]["check"]["text"] for s in poll["steps"])
        caught_up = client.get(url + "/steps", params={"after": end.sequence}).json()
        assert caught_up["steps"] == [] and caught_up["usage"] == poll["usage"]


def test_routing_window_matches_full_history_including_ties(tmp_path: Path) -> None:
    with closing(SqliteObservationStore(tmp_path / "scores.sqlite")) as store:
        base = Observation(
            task_id="sparse", model_id="rare", category="chat", observed_at=1, completed=True
        )
        store.record(base)
        store.record(base.model_copy(update={"task_id": "file", "category": "workspace_read"}))
        for i in reversed(range(MAX_OBSERVATIONS + 7)):
            store.record(
                base.model_copy(
                    update={
                        "task_id": f"task{i:04}",
                        "model_id": "popular",
                        "observed_at": 2.0,
                        "completed": i % 2 == 0,
                        "latency_ms": float(i),
                    }
                )
            )
        assert store.judge("task0012", 1.0)
        full = store.observations()
        recent = store.recent(None, MAX_OBSERVATIONS)
        assert len(recent) == MAX_OBSERVATIONS + 2
        assert {o.task_id for o in recent if o.model_id == "rare"} == {"file", "sparse"}
        assert all(o.category == "chat" for o in store.recent("chat", MAX_OBSERVATIONS))
        assert aggregate(full, "popular", "chat", 100) == aggregate(recent, "popular", "chat", 100)
