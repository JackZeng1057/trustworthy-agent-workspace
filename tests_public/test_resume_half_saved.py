"""Resuming a task whose last step ran but whose checkpoint was never saved (design.md 9.93).

Checkpoints are saved in the background, so a process can lose the task, or die, between a
step's result and the checkpoint after it. Each test loses exactly one chosen save.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from taw.adapters import task_leases
from taw.adapters.lease_checkpoint import LeaseCheckpointSaver
from taw.adapters.task_leases import TaskLeaseLost, TaskLeases
from taw.domain.contract import make_contract
from taw.domain.events import ENDS
from taw.domain.messages import ModelRequest, ModelResponse
from taw.harness.graph import resume_task, run_contract
from taw.runtime import Runtime, open_runtime
from tests_public.scripted import ScriptedModel, answer
from tests_public.test_failure_kinds import APIStatusError, _fails_with
from tests_public.test_task_leases import _paused, stopped_clock

Make = Callable[[ScriptedModel], Runtime]


@pytest.mark.parametrize("late", [1, 2], ids=["after-approval", "after-context"])
def test_a_task_taken_over_before_a_step_was_saved_still_finishes(
    tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch, late: int
) -> None:
    monkeypatch.setenv("TAW_RETRIEVAL", "off")
    monkeypatch.setenv("TAW_MCP_CONFIG", str(tmp_path / "no-mcp.json"))
    home = tmp_path / "home"
    task_id = _paused(home, workspace)
    clock = stopped_clock(monkeypatch)
    replacement = TaskLeases(home / "taw.sqlite")
    claimed, saves, save = threading.Event(), [0], LeaseCheckpointSaver.put

    def slow_save(self: LeaseCheckpointSaver, *args: Any) -> Any:
        saves[0] += 1
        if saves[0] == late:
            assert claimed.wait(5)
        return save(self, *args)

    def taken_over(request: ModelRequest) -> ModelResponse:
        clock.now += task_leases.TTL_S + 1
        assert replacement.claim(task_id, "replacement") is None
        claimed.set()
        return answer("discard this answer")(request)

    with monkeypatch.context() as patched:
        patched.setattr(LeaseCheckpointSaver, "put", slow_save)
        old = open_runtime(home, model=ScriptedModel([taken_over]))
        with closing(old), pytest.raises(TaskLeaseLost):
            resume_task(task_id, old.deps, old.saver)
    replacement.release(task_id, "replacement")
    replacement.close()

    model = ScriptedModel([answer("from the current run")])
    with closing(open_runtime(home, model=model)) as successor:
        result = resume_task(task_id, successor.deps, successor.saver)
    assert (result.status, result.answer) == ("completed", "from the current run")
    assert (workspace / "new.md").read_text() == "hi\n"


def _lose_the_last_save(rt: Runtime, monkeypatch: pytest.MonkeyPatch) -> str:
    """Run a task to its end event, losing the checkpoint after it; returns the task id."""
    save, lost = LeaseCheckpointSaver.put, []

    def put(self: LeaseCheckpointSaver, config: Any, *args: Any) -> Any:
        task_id = config["configurable"]["thread_id"]
        last = rt.deps.store.last_event(task_id)
        if last and last.type in ENDS:
            lost.append(task_id)
            raise TaskLeaseLost("the process died here")
        return save(self, config, *args)

    with monkeypatch.context() as patched:
        patched.setattr(LeaseCheckpointSaver, "put", put)
        with pytest.raises(TaskLeaseLost):
            run_contract(make_contract("q"), rt.deps, rt.saver)
    return str(lost[0])


def test_a_finished_task_whose_last_save_was_lost_is_not_started_again(
    runtime: Make, monkeypatch: pytest.MonkeyPatch
) -> None:
    rt = runtime(ScriptedModel([answer("the answer")]))
    task_id = _lose_the_last_save(rt, monkeypatch)
    before = rt.deps.store.events(task_id)
    result = resume_task(task_id, rt.deps, rt.saver)
    assert (result.status, result.answer) == ("completed", "the answer")
    assert rt.deps.store.events(task_id) == before  # the page still shows it finished


def test_a_failed_task_whose_last_save_was_lost_can_still_carry_on(
    runtime: Make, monkeypatch: pytest.MonkeyPatch
) -> None:
    broke = _fails_with(APIStatusError("Error code: 402 - Insufficient Balance", 402))
    rt = runtime(ScriptedModel([broke, answer("after topping up")]))
    task_id = _lose_the_last_save(rt, monkeypatch)
    result = resume_task(task_id, rt.deps, rt.saver)
    assert (result.status, result.answer) == ("completed", "after topping up")
