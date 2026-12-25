"""Opt-in offline benchmark: python -m pytest -s tests_public/benchmark_history.py

Uses a disposable home, 100,000 conversations and a million synthetic events.
Set TAW_SOAK_SECONDS to extend the concurrent workload (default 300 seconds).
"""

from __future__ import annotations

import os
import sqlite3
import statistics
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from fastapi.testclient import TestClient

from taw.api import ApiSettings, create_app
from taw.domain.messages import ModelRequest, ModelResponse
from taw.runtime import Runtime, open_runtime
from tests_public.scripted import ScriptedModel, answer


class OfflineModel(ScriptedModel):
    def generate(self, request: ModelRequest) -> ModelResponse:
        # Do not retain requests during the soak.
        return answer("done")(request)


def _populate(db: Path) -> None:
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(
            "CREATE TEMP TABLE ids AS WITH RECURSIVE t(n) AS "
            "(VALUES(1) UNION ALL SELECT n+1 FROM t WHERE n<100000) "
            "SELECT n,printf('10000000-0000-0000-0000-%012d',n) id FROM t"
        )
        conn.execute("INSERT INTO conversations SELECT id,'example',null,n,n FROM ids")
        conn.execute("INSERT INTO conversation_tasks SELECT id,1,id FROM ids")
        conn.execute(
            "INSERT INTO artifacts SELECT id,id,'text/plain','answer',printf('%0500d',n),'x' "
            "FROM ids"
        )
        conn.execute("""
            INSERT INTO model_observations
            SELECT id,'chat',n,json_object('task_id',id,'category','chat','model_id',
              CASE WHEN n<1000 THEN 'other' ELSE 'scripted' END,'observed_at',n,'completed',1)
            FROM ids
        """)
        conn.execute("""
            INSERT INTO events SELECT id,s,
              CASE s WHEN 1 THEN 'run.started' WHEN 10 THEN 'run.completed'
                WHEN 9 THEN 'model.completed' ELSE 'model.requested' END,
              CASE s WHEN 10 THEN '{"status":"completed"}'
                WHEN 9 THEN '{"provider":"test","usage":{"input_tokens":150,"output_tokens":5}}'
                ELSE '{"model":"scripted"}' END,n
            FROM ids CROSS JOIN (WITH RECURSIVE t(s) AS
              (VALUES(1) UNION ALL SELECT s+1 FROM t WHERE s<10) SELECT s FROM t)
        """)


def _time(name: str, read: Callable[[], object]) -> None:
    samples = []
    for _ in range(7):
        start = time.perf_counter()
        result = read()
        samples.append((time.perf_counter() - start) * 1000)
        assert result
    print(f"{name} median {statistics.median(samples):.3f} ms, max {max(samples):.3f} ms")


def _page(client: TestClient, *, deep: bool) -> int:
    params = {"before_updated": "201", "before_id": "0" * 36} if deep else {}
    page = client.get("/ui/conversations", params=params)
    page.raise_for_status()
    assert len(page.json()) == 200
    return page.status_code


def _task(client: TestClient, index: int) -> None:
    response = client.post("/tasks", json={"objective": f"offline {index}"})
    response.raise_for_status()
    url = "/tasks/" + response.json()["task_id"]
    deadline = time.monotonic() + 30
    while True:
        time.sleep(0.02)
        view = client.get(url)
        view.raise_for_status()
        if view.json()["status"] != "running":
            break
        assert time.monotonic() < deadline, url
    assert view.json()["answer"] == "done", view.text
    if index % 4 == 0:
        events = client.get(url + "/events").json()
        assert [e["sequence"] for e in events] == list(range(1, len(events) + 1))
        assert events[-1]["type"] == "run.completed"
    if index % 10 == 0:
        assert "done" in client.get("/ui" + url + "/stream").text


def _exercise(rt: Runtime, client: TestClient, seconds: float) -> None:
    store = rt.deps.store
    old = "10000000-0000-0000-0000-000000000001"
    _time("latest tasks", store.tasks)
    _time("old answer", lambda: store.answer(old))
    _time("recent usage", lambda: store.provider_usage(99000))
    _time("routing evidence", lambda: rt.fabric.eval_profiles("chat"))
    _time("first page", lambda: _page(client, deep=False))
    _time("deep page", lambda: _page(client, deep=True))
    start = time.monotonic()
    count = 0

    def work(i: int) -> None:
        _task(client, i)
        if i % 20 == 0:
            _page(client, deep=True)
            _page(client, deep=False)
            assert store.provider_usage(99000)["test"]["calls"] == 1001
            assert len(store.tasks()) == 30

    with ThreadPoolExecutor(4) as pool:
        while time.monotonic() - start < seconds:
            list(pool.map(work, range(count, count + 20)))
            count += 20
            if count % 500 == 0:
                print(f"{count} tasks, {threading.active_count()} threads", flush=True)
            time.sleep(0.4)
    print(f"{count} tasks completed in {time.monotonic() - start:.1f}s")


def test_offline_history(monkeypatch: pytest.MonkeyPatch) -> None:
    seconds = float(os.getenv("TAW_SOAK_SECONDS", "300"))
    with TemporaryDirectory() as directory:
        home = Path(directory)
        monkeypatch.setenv("TAW_RETRIEVAL", "off")
        monkeypatch.setenv("TAW_MCP_CONFIG", str(home / "no-mcp.json"))
        monkeypatch.delenv("TAW_ENTERPRISE", raising=False)
        with closing(open_runtime(home, model=OfflineModel([]))) as rt:
            _populate(home / "taw.sqlite")
            with TestClient(create_app(rt, ApiSettings(workers=4))) as client:
                _exercise(rt, client, seconds)
