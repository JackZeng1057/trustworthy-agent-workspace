"""Offline checks across independent connections to one runtime home."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from taw.actions.service import ActionService
from taw.adapters.action_store import SqliteActionStore
from taw.adapters.enterprise_file import hash_token
from taw.adapters.orchestration_store import SqliteOrchestrationStore
from taw.api import ApiSettings, create_app
from taw.domain.actions import ActionError, ActionRecord
from taw.domain.messages import ModelRequest, ModelResponse
from taw.domain.orchestration import Coordinator
from taw.runtime import Runtime
from tests_public.scripted import ScriptedModel, answer
from tests_public.test_file_actions import propose
from tests_public.test_multi_agent import _plan

Make = Callable[[ScriptedModel], Runtime]


def test_two_connections_cannot_accept_conflicting_decisions(workspace: Path) -> None:
    db = workspace / "actions.sqlite"
    with closing(SqliteActionStore(db)) as first, closing(SqliteActionStore(db)) as second:
        a, b = ActionService(first), ActionService(second)
        key = propose(a, workspace, "notes.md", "new").action.id
        challenge = a.challenge(key)
        ready = threading.Barrier(2)

        def decide(fn: Callable[[], ActionRecord]) -> str:
            ready.wait(timeout=5)
            try:
                return fn().action.status
            except ActionError:
                return "conflict"

        with ThreadPoolExecutor(2) as pool:
            yes = pool.submit(decide, lambda: a.approve(challenge, "user:a"))
            no = pool.submit(decide, lambda: b.reject(key, "user:b"))
        stored = b.get(key)
        assert stored and stored.action.status in {"approved", "rejected"}
        assert {yes.result(), no.result()} == {"conflict", stored.action.status}
        assert [e.type for e in a.audit_trail(key)] == [
            "action.proposed",
            f"action.{stored.action.status}",
        ]


def test_audit_failure_rolls_back_decision_and_nonce(workspace: Path) -> None:
    db = workspace / "actions.sqlite"
    with closing(SqliteActionStore(db)) as store, closing(sqlite3.connect(db)) as conn:
        actions = ActionService(store)
        key = propose(actions, workspace, "notes.md", "new").action.id
        challenge = actions.challenge(key)
        conn.execute(
            "CREATE TRIGGER fail BEFORE INSERT ON action_audit "
            "BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END"
        )
        with pytest.raises(sqlite3.IntegrityError, match="audit unavailable"):
            actions.approve(challenge, "user:a")
        conn.execute("DROP TRIGGER fail")
        assert actions.approve(challenge, "user:a").action.status == "approved"


def test_recovery_preserves_other_runtimes_and_detects_lost_owner(workspace: Path) -> None:
    db = workspace / "ledger.sqlite"
    plan = Coordinator(True).plan(_plan(workspace))
    with closing(SqliteOrchestrationStore(db)) as owner:
        key = owner.started(plan)
        with closing(SqliteOrchestrationStore(db)) as other:
            assert other.listing()[0]["status"] == "running"
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute("UPDATE task_leases SET expires=0")
            row = other.get(key)
            assert row and row["status"] == "failed"
    with closing(SqliteOrchestrationStore(db)) as reopened:
        assert reopened.listing()[0]["status"] == "failed"


def test_shutdown_waits_for_worker_and_saves_cancellation(
    runtime: Make, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TAW_MULTI_AGENT_ENABLED", "true")
    entered, release = threading.Event(), threading.Event()

    def blocked(request: ModelRequest) -> ModelResponse:
        entered.set()
        assert release.wait(5)
        return answer("done")(request)

    rt = runtime(ScriptedModel([blocked]))
    service = rt.orchestration
    assert service
    key = service.start(_plan(workspace))
    assert entered.wait(5)
    with ThreadPoolExecutor(1) as pool:
        closing_runtime = pool.submit(rt.close)
        try:
            with pytest.raises(TimeoutError):
                closing_runtime.result(timeout=0.1)
        finally:
            release.set()
        closing_runtime.result(timeout=5)
    assert rt.home is not None
    with closing(SqliteOrchestrationStore(rt.home / "taw.sqlite")) as reopened:
        row = reopened.get(key)
        assert row and row["status"] == "cancelled"


def test_auditor_cannot_change_conversations_or_cancel_runs(
    runtime: Make, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "enterprise.json"
    members = [
        {"id": role, "roles": [role], "token_sha256": hash_token(role)}
        for role in ("owner", "auditor")
    ]
    config.write_text(
        json.dumps({"organization": "org:test", "local_member": "owner", "members": members})
    )
    config.chmod(0o600)
    monkeypatch.setenv("TAW_ENTERPRISE", str(config))
    rt = runtime(ScriptedModel([]))
    conversation = rt.conversations.create("original", None)
    url = f"/ui/conversations/{conversation.id}"
    with TestClient(create_app(rt, ApiSettings())) as client:
        client.headers["Authorization"] = "Bearer auditor"
        assert client.get(url).status_code == 200
        assert client.patch(url, json={"title": "new"}).status_code == 403
        assert client.delete(url).status_code == 403
        assert client.post("/ui/conversations/ask", json={"objective": "x"}).status_code == 403
        cancel = f"/orchestration/executions/{uuid.uuid4()}/cancel"
        assert client.post(cancel).status_code == 403
        assert rt.conversations.all() == [conversation]
        client.headers["Authorization"] = "Bearer owner"
        assert client.post(cancel).status_code == 409
        assert client.patch(url, json={"title": "new"}).status_code == 200
        assert client.delete(url).status_code == 200


def test_pages_preserve_ties_and_event_order(runtime: Make) -> None:
    rt = runtime(ScriptedModel([]))
    key = str(uuid.uuid4())
    for _ in range(3):
        rt.deps.store.append(key, "run.started", {})
        rt.conversations.create("test", None)
    assert rt.home is not None
    with closing(sqlite3.connect(rt.home / "taw.sqlite")) as conn, conn:
        conn.execute("UPDATE conversations SET updated=1")
    with TestClient(create_app(rt, ApiSettings())) as client:
        url = f"/tasks/{key}/events"
        rows = client.get(url, params={"limit": 2}).json()
        assert [row["sequence"] for row in rows] == [1, 2]
        assert client.get(url, params={"after": 2}).json()[0]["sequence"] == 3
        assert client.get(url, params={"limit": 1001}).status_code == 422
        chats = "/ui/conversations"
        first = client.get(chats, params={"limit": 2}).json()
        second = client.get(
            chats, params={"before_updated": 1, "before_id": first[-1]["id"]}
        ).json()
        assert len(first) == 2 and len(second) == 1
        assert [item["id"] for item in first + second] == [c.id for c in rt.conversations.all()]
        assert client.get(chats, params={"before_updated": 1}).status_code == 422
