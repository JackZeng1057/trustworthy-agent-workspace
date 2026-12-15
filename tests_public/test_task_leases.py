"""One task runs in one TAW process at a time, whichever opened it (design.md 9.61)."""

from __future__ import annotations

import os
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from taw.actions.service import ActionService, Proposal
from taw.adapters import task_leases
from taw.adapters.action_store import SqliteActionStore
from taw.adapters.task_leases import TaskBusy, TaskLeaseLost, TaskLeases
from taw.domain.contract import make_contract
from taw.domain.messages import ModelRequest, ModelResponse
from taw.harness.graph import resume_task, run_contract
from taw.runtime import open_runtime
from tests_public.scripted import ScriptedModel, answer, call


def stopped_clock(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """The leases' clock, moved by hand: with the real one a busy CI runner once let a
    0.2 s lease run out between two lines of a test."""
    clock = SimpleNamespace(now=time.time())
    monkeypatch.setattr(task_leases, "time", SimpleNamespace(time=lambda: clock.now))
    return clock


def test_a_lease_is_held_until_released_or_expired(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = stopped_clock(monkeypatch)
    leases = TaskLeases(tmp_path / "db.sqlite", ttl_s=60)
    assert leases.claim("t", "terminal") is None
    assert leases.claim("t", "page") == "terminal" and leases.holder("t") == "terminal"
    clock.now += 61  # the terminal stopped renewing (crashed, or asleep)
    assert leases.holder("t") is None and leases.claim("t", "page") is None
    assert not leases.renew("t", "terminal")  # the page took it over: the sleeper stops
    leases.release("t", "terminal")  # not its lease any more: nothing happens
    assert leases.holder("t") == "page"
    leases.release("t", "page")
    assert leases.holder("t") is None
    leases.close()


def test_a_run_that_slept_carries_on_when_nobody_took_its_task(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = stopped_clock(monkeypatch)
    leases = TaskLeases(tmp_path / "db.sqlite", ttl_s=60)
    assert leases.claim("t", "terminal") is None
    clock.now += 61  # the lid was closed: no renewal while the machine slept
    assert leases.holder("t") is None  # the page shows it stopped meanwhile
    assert leases.owns("t", "terminal")  # woken, nobody claimed it: still the terminal's
    assert leases.holder("t") == "terminal" and leases.claim("t", "page") == "terminal"
    leases.close()


def test_a_running_task_keeps_its_lease_and_frees_it_at_the_end(tmp_path: Path) -> None:
    # Wide margins: a busy CI runner once let 0.3 s pass between renewals (2026-12-02).
    leases = TaskLeases(tmp_path / "db.sqlite", ttl_s=1.0, renew_s=0.05)
    with leases.held("t"):
        time.sleep(1.5)  # longer than the lease: the background renewal keeps it
        assert leases.holder("t") is not None
        with pytest.raises(TaskBusy), leases.held("t"):
            pass
    assert leases.holder("t") is None
    leases.close()


def _paused(home: Path, workspace: Path) -> str:
    first = open_runtime(
        home, model=ScriptedModel([call("propose_file_write", path="new.md", content="hi\n")])
    )
    contract = make_contract("write new.md", workspace_root=str(workspace), autonomy="propose")
    paused = run_contract(contract, first.deps, first.saver)
    (record,) = first.actions.listing(task_id=paused.task_id)
    first.actions.approve(first.actions.challenge(record.action.id), "user:test")
    first.close()
    return paused.task_id


def test_a_task_running_in_the_terminal_is_not_run_again_from_the_page(
    tmp_path: Path, workspace: Path
) -> None:
    from fastapi import HTTPException  # noqa: PLC0415  (api extra)

    from taw.web.runner import TaskRunner  # noqa: PLC0415

    home = tmp_path / "home"  # one ~/.taw, shared by the terminal and the page
    task_id = _paused(home, workspace)
    page = open_runtime(home, model=ScriptedModel([answer("never")]))
    runner = TaskRunner(page, workers=1)
    seen: dict[str, Any] = {}

    def while_the_terminal_runs(request: ModelRequest) -> ModelResponse:
        seen["status"] = runner.view(task_id).status  # type: ignore[union-attr]
        with pytest.raises(HTTPException) as refused:
            runner.resume(task_id)
        seen["code"] = refused.value.status_code
        with pytest.raises(TaskBusy):
            resume_task(task_id, page.deps, page.saver)
        return answer("written")(request)

    terminal = open_runtime(home, model=ScriptedModel([while_the_terminal_runs]))
    try:
        assert resume_task(task_id, terminal.deps, terminal.saver).status == "completed"
    finally:
        runner.close()
        terminal.close()
        page.close()
    assert seen == {"status": "running", "code": 409}  # shown as running, never run twice
    assert (workspace / "new.md").read_text() == "hi\n"


def test_a_resumed_run_discards_its_model_result_after_another_process_claims_the_task(
    tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TAW_RETRIEVAL", "off")
    monkeypatch.setenv("TAW_MCP_CONFIG", str(tmp_path / "no-mcp.json"))
    home = tmp_path / "home"
    task_id = _paused(home, workspace)
    clock = stopped_clock(monkeypatch)
    replacement = TaskLeases(home / "taw.sqlite")

    def pause_during_model_call(request: ModelRequest) -> ModelResponse:
        clock.now += task_leases.TTL_S + 1
        assert replacement.claim(task_id, "replacement") is None
        return answer("discard this answer")(request)

    old = open_runtime(home, model=ScriptedModel([pause_during_model_call]))
    try:
        with pytest.raises(TaskLeaseLost):
            resume_task(task_id, old.deps, old.saver)
        assert replacement.holder(task_id) == "replacement"
        assert old.deps.store.answer(task_id) is None
        assert old.deps.store.last_event(task_id).type == "model.requested"  # type: ignore[union-attr]
    finally:
        old.close()
        replacement.release(task_id, "replacement")
        replacement.close()

    successor = open_runtime(home, model=ScriptedModel([answer("from the current run")]))
    try:
        result = resume_task(task_id, successor.deps, successor.saver)
        assert result.status == "completed" and result.answer == "from the current run"
    finally:
        successor.close()


def test_a_file_write_cannot_finish_after_the_run_loses_its_lease(
    tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = stopped_clock(monkeypatch)
    leases = TaskLeases(tmp_path / "taw.sqlite")
    replacement = TaskLeases(tmp_path / "taw.sqlite")
    store = SqliteActionStore(tmp_path / "taw.sqlite")
    actions = ActionService(store)
    record = actions.propose(Proposal(str(workspace), "new.md", "new content\n", "propose"))
    action_id = record.action.id
    actions.approve(actions.challenge(action_id), "user:test")
    sync = os.fsync

    def hand_over(fd: int) -> None:
        sync(fd)
        clock.now += task_leases.TTL_S + 1
        assert replacement.claim("task", "replacement") is None

    monkeypatch.setattr(os, "fsync", hand_over)
    try:
        with leases.held("task") as lease, pytest.raises(TaskLeaseLost):
            actions.commit(action_id, lease=lease)
        assert not (workspace / "new.md").exists()
        assert not list(workspace.glob(".new.md.taw-*.tmp"))
        saved = actions.get(action_id)
        assert saved is not None and saved.action.status == "approved"
    finally:
        store.close()
        replacement.close()
        leases.close()


def test_taw_resume_explains_a_task_running_elsewhere(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from taw.chat_run import BUSY  # noqa: PLC0415
    from taw.cli import main  # noqa: PLC0415

    monkeypatch.setenv("TAW_PROVIDER_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("TAW_API_KEY", "sk-test-local")
    monkeypatch.setenv("TAW_MODEL", "fake-model")
    page = open_runtime()  # the same ~/.taw the command opens
    assert page.deps.leases is not None
    try:
        with page.deps.leases.held("busy-task"):
            assert main(["--resume", "busy-task"]) == 1
    finally:
        page.close()
    assert BUSY in capsys.readouterr().err


def test_a_run_finishes_after_the_machine_slept_when_nobody_took_its_task(
    tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TAW_RETRIEVAL", "off")
    monkeypatch.setenv("TAW_MCP_CONFIG", str(tmp_path / "no-mcp.json"))
    home = tmp_path / "home"
    task_id = _paused(home, workspace)
    clock = stopped_clock(monkeypatch)

    def lid_closed_during_the_model_call(request: ModelRequest) -> ModelResponse:
        clock.now += task_leases.TTL_S + 60  # asleep a minute: the lease expired meanwhile
        return answer("finished after the wake")(request)

    woken = open_runtime(home, model=ScriptedModel([lid_closed_during_the_model_call]))
    try:
        result = resume_task(task_id, woken.deps, woken.saver)
    finally:
        woken.close()
    assert result.status == "completed" and result.answer == "finished after the wake"
    assert (workspace / "new.md").read_text() == "hi\n"
