"""Multi-agent helpers (design.md 5.17): citations checked, late workers counted (9.80).

Seen with qwen3.6-plus on 2026-12-15: a worker's wrong citation was never sent back
(its contract left the check off, so it was not even told how to cite), and a worker
still in a call when an 8-second plan ran out was reported as failed with 0 tokens
while it went on for 11 s, used 4,747 tokens and saved its task as completed.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from taw.domain.messages import ModelRequest, ModelResponse
from taw.domain.orchestration import Coordinator, PlanInput, SharedBudget, WorkerSpec
from taw.harness.policy import CITE
from taw.runtime import Runtime
from tests_public.scripted import ScriptedModel, answer, call

Make = Callable[[ScriptedModel], Runtime]


@pytest.fixture(autouse=True)
def multi_agent_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TAW_MULTI_AGENT_ENABLED", "true")


def _plan(workspace: Path, seconds: int = 60, *, cite: bool = True) -> PlanInput:
    return PlanInput(
        objective="notes",
        workspace=str(workspace),
        budget=SharedBudget(max_tokens=50_000, max_tool_calls=10, max_duration_s=seconds),
        workers=(WorkerSpec(id="w1", objective="notes.md 说保留多久？"),),
        check_citations=cite,
    )


def _wrong_then_right() -> ScriptedModel:
    return ScriptedModel(
        [
            call("read_workspace_file", path="notes.md"),
            answer("保留 180 天 (notes.md:9)"),  # the file has two lines
            answer("保留 180 天 (notes.md:1)"),
        ]
    )


def test_a_workers_wrong_citation_is_sent_back_once(runtime: Make, workspace: Path) -> None:
    model = _wrong_then_right()
    rt = runtime(model)
    assert rt.orchestration is not None
    _, result = rt.orchestration.run(_plan(workspace), threading.Event())
    assert result.status == "completed"
    assert result.results[0].summary == "保留 180 天 (notes.md:1)"
    assert CITE in model.requests[0].messages[0]["content"]  # told how to cite
    assert "notes.md:9" in model.requests[2].messages[-1]["content"]  # and why it went back


def test_the_check_can_be_left_off_and_is_part_of_the_seal(runtime: Make, workspace: Path) -> None:
    model = _wrong_then_right()
    rt = runtime(model)
    assert rt.orchestration is not None
    _, result = rt.orchestration.run(_plan(workspace, cite=False), threading.Event())
    assert result.results[0].summary == "保留 180 天 (notes.md:9)" and len(model.requests) == 2
    on = Coordinator(enabled=True)
    sealed = on.plan(_plan(workspace))
    assert on.plan(_plan(workspace, cite=False)).plan_hash != sealed.plan_hash
    flipped = sealed.model_copy(update={"check_citations": False})
    with pytest.raises(Exception, match="integrity"):
        on.verify(flipped)


def _slow(seconds: float) -> Callable[[ModelRequest], ModelResponse]:
    def step(request: ModelRequest) -> ModelResponse:
        time.sleep(seconds)
        return answer("保留 180 天")(request)

    return step


def _workers_alive() -> list[str]:
    return [t.name for t in threading.enumerate() if t.name.startswith("worker")]


def test_a_call_that_outlasts_the_time_is_waited_for_and_counted(
    runtime: Make, workspace: Path
) -> None:
    rt = runtime(ScriptedModel([_slow(1.5)]))
    assert rt.orchestration is not None
    started = time.monotonic()
    _, result = rt.orchestration.run(_plan(workspace, seconds=1), threading.Event())
    assert time.monotonic() - started >= 1.5 and not _workers_alive()
    late = result.results[0]
    assert result.status == "failed" and late.error == "Time budget exceeded"
    assert late.tokens_used == 105 == result.tokens_used  # what the late call used
    assert late.task_id and late.summary == "保留 180 天"  # its answer is still shown
    assert rt.deps.store.events(late.task_id)[-1].type == "run.completed"


def test_cancelling_waits_for_the_call_under_way(runtime: Make, workspace: Path) -> None:
    rt = runtime(ScriptedModel([_slow(1.0)]))
    assert rt.orchestration is not None
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    _, result = rt.orchestration.run(_plan(workspace), cancel)
    assert not _workers_alive()
    assert result.status == "cancelled" and result.results[0].error == "Cancelled by a person"
    assert result.tokens_used == 105
