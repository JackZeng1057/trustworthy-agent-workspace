"""A task the provider's failure ended carries on from there (design.md 9.84).

Seen on 2026-12-23: the lid was closed during a long task, the call failed with "Connection
error" and the page said to continue from where it stopped. A resume was accepted and did
nothing: the run had already reached its end.
"""

from __future__ import annotations

import io
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from taw.chat import ChatSession
from taw.domain.contract import make_contract
from taw.domain.events import latest_end
from taw.domain.messages import ModelRequest, ModelResponse
from taw.harness import model_step
from taw.harness.graph import RunResult, resume_task, run_contract
from taw.runtime import Runtime
from tests_public.scripted import ScriptedModel, answer, call

Make = Callable[[ScriptedModel], Runtime]


class APIConnectionError(Exception):
    """Stands in for the SDKs' own, which is matched by name."""


class APIStatusError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"Error code: {status_code}")
        self.status_code = status_code


def down(_request: ModelRequest) -> ModelResponse:
    raise APIConnectionError("Connection error.")


def refused(status: int) -> Callable[[ModelRequest], ModelResponse]:
    def step(_request: ModelRequest) -> ModelResponse:
        raise APIStatusError(status)

    return step


@pytest.fixture(autouse=True)
def one_try(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(model_step, "RETRY_WAITS_S", ())


def _run(rt: Runtime, workspace: Path, request: str = "How long is data kept?") -> RunResult:
    contract = make_contract(request, workspace_root=str(workspace), autonomy="propose")
    return run_contract(contract, rt.deps, rt.saver)


READ = call("read_workspace_file", path="notes.md")


def test_the_failed_call_is_made_again_with_nothing_lost(runtime: Make, workspace: Path) -> None:
    model = ScriptedModel([READ, down, answer("180 days.")])
    rt = runtime(model)
    failed = _run(rt, workspace)
    assert failed.status == "failed"
    done = resume_task(failed.task_id, rt.deps, rt.saver)
    assert (done.status, done.answer, done.error) == ("completed", "180 days.", "")
    assert model.requests[2].messages == model.requests[1].messages  # the read was not repeated
    assert done.counters["tool_calls"] == 1


def test_it_can_be_taken_up_as_often_as_the_network_goes(runtime: Make, workspace: Path) -> None:
    rt = runtime(ScriptedModel([down, down, answer("ok")]))
    task_id = _run(rt, workspace).task_id
    assert resume_task(task_id, rt.deps, rt.saver).status == "failed"
    assert resume_task(task_id, rt.deps, rt.saver).status == "completed"
    assert resume_task(task_id, rt.deps, rt.saver).answer == "ok"  # over: no fourth call


@pytest.mark.parametrize(("status", "again"), [(503, True), (402, True), (401, True), (400, False)])
def test_only_a_failure_that_can_pass_is_taken_up(
    runtime: Make, workspace: Path, status: int, again: bool
) -> None:
    model = ScriptedModel([refused(status), answer("ok")])
    rt = runtime(model)
    task_id = _run(rt, workspace).task_id
    assert resume_task(task_id, rt.deps, rt.saver).status == ("completed" if again else "failed")
    assert len(model.requests) == (2 if again else 1)


def _client(rt: Runtime, workspace: Path) -> Any:
    from fastapi.testclient import TestClient  # noqa: PLC0415  (api extra)

    from taw.api import ApiSettings, create_app  # noqa: PLC0415

    rt.configured = True
    settings = ApiSettings(token="t", workspaces=(workspace.resolve(),))
    return TestClient(create_app(rt, settings), headers={"Authorization": "Bearer t"})


def _settled(client: Any, task_id: str) -> dict[str, Any]:
    until = time.monotonic() + 10
    while (view := client.get(f"/tasks/{task_id}").json())["status"] == "running":
        assert time.monotonic() < until
        time.sleep(0.02)
    return dict(view)


def test_the_page_offers_it_and_shows_the_change_it_then_proposes(
    runtime: Make, workspace: Path
) -> None:
    edit = call("propose_file_edit", path="notes.md", old_text="180", new_text="90")
    rt = runtime(ScriptedModel([down, edit, answer("Done.")]))
    with _client(rt, workspace) as client:
        asked = client.post(
            "/ui/conversations/ask",
            json={"objective": "Change 180 to 90 in notes.md", "workspace": str(workspace)},
        ).json()
        task_id = asked["task_id"]
        failed = _settled(client, task_id)
        assert failed["status"] == "failed" and failed["resumable"] is True
        assert client.post(f"/tasks/{task_id}/resume").status_code == 202
        # Not "failed" any more, though the log still holds the earlier end.
        assert _settled(client, task_id)["status"] == "awaiting_approval"
        record = rt.actions.listing(task_id=task_id)[0]
        rt.actions.approve(rt.actions.challenge(record.action.id), "user:test")
        assert client.post(f"/tasks/{task_id}/resume").status_code == 202
        done = _settled(client, task_id)
        assert done["status"] == "completed" and done["resumable"] is False
        assert client.post(f"/tasks/{task_id}/resume").status_code == 409  # says so, not "ok"


def test_a_task_cut_off_after_it_was_taken_up_is_not_an_ended_one(
    runtime: Make, workspace: Path
) -> None:
    rt = runtime(ScriptedModel([down]))
    task_id = _run(rt, workspace).task_id
    assert latest_end(rt.deps.store.events(task_id)) is not None
    rt.deps.store.append(task_id, "run.started", {"resumed": True})  # then the service stopped
    assert latest_end(rt.deps.store.events(task_id)) is None
    with _client(rt, workspace) as client:
        assert client.get(f"/tasks/{task_id}").json()["status"] == "interrupted"


def test_the_terminal_keeps_it_for_resume(runtime: Make, workspace: Path) -> None:
    rt, out = runtime(ScriptedModel([down, answer("180 days.")])), io.StringIO()
    session = ChatSession(rt, str(workspace), out=out)
    session.ask("How long is data kept?")
    assert session.pending is not None and "输入 /resume 从断点继续" in out.getvalue()
    session.resume()
    assert session.pending is None and "180 days." in out.getvalue()
    assert session.tasks == 1 and len(session.history) == 1
