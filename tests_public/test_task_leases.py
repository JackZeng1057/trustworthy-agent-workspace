"""One task runs in one TAW process at a time, whichever opened it (design.md 9.61)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

from taw.adapters.task_leases import TaskBusy, TaskLeases
from taw.domain.contract import make_contract
from taw.domain.messages import ModelRequest, ModelResponse
from taw.harness.graph import resume_task, run_contract
from taw.runtime import open_runtime
from tests_public.scripted import ScriptedModel, answer, call


def test_a_lease_is_held_until_released_or_expired(tmp_path: Path) -> None:
    leases = TaskLeases(tmp_path / "db.sqlite", ttl_s=0.2)
    assert leases.claim("t", "terminal") is None
    assert leases.claim("t", "page") == "terminal" and leases.holder("t") == "terminal"
    time.sleep(0.25)  # the terminal crashed and stopped renewing
    assert leases.holder("t") is None and leases.claim("t", "page") is None
    leases.release("t", "terminal")  # not its lease any more: nothing happens
    assert leases.holder("t") == "page"
    leases.release("t", "page")
    assert leases.holder("t") is None
    leases.close()


def test_a_running_task_keeps_its_lease_and_frees_it_at_the_end(tmp_path: Path) -> None:
    leases = TaskLeases(tmp_path / "db.sqlite", ttl_s=0.3, renew_s=0.05)
    with leases.held("t"):
        time.sleep(0.5)  # longer than the lease: the background renewal keeps it
        assert leases.holder("t") is not None
        with pytest.raises(TaskBusy), leases.held("t"):
            pass
    assert leases.holder("t") is None
    leases.close()


def _paused(home: Path, workspace: Path) -> str:
    first = open_runtime(home, model=ScriptedModel([
        call("propose_file_write", path="new.md", content="hi\n")]))  # fmt: skip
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
