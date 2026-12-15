"""The model-call ceiling of `completion` runs (design.md 9.81): a circling model is stopped,
and the call at the ceiling asks for the answer so the person still gets one."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from taw.domain.contract import Budget, make_contract
from taw.domain.messages import ModelRequest, ModelResponse, ToolCall, Usage
from taw.harness.call_ceiling import DEFAULT_CEILING, call_ceiling
from taw.harness.graph import run_contract
from taw.runtime import Runtime
from tests_public.scripted import ScriptedModel, answer

NOTE = "last model call this task may make"


def _search(call_id: str, text: str = "") -> Callable[[ModelRequest], ModelResponse]:
    tool_call: ToolCall = {
        "id": call_id,
        "name": "read_workspace_file",
        "arguments": {"path": "notes.md", "start_line": 1, "end_line": int(call_id[1:]) + 1},
    }
    usage = Usage(input_tokens=100, output_tokens=5)
    return lambda _r: ModelResponse(content=text, tool_calls=(tool_call,), usage=usage)


def _noted(request: ModelRequest) -> bool:
    last = request.messages[-1]
    return last["role"] == "user" and NOTE in str(last.get("content"))


def test_the_last_call_asks_for_the_answer(
    runtime: Callable[[ScriptedModel], Runtime],
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TAW_MAX_MODEL_CALLS", "3")
    model = ScriptedModel([_search("c1"), _search("c2"), answer("Kept for 180 days.")])
    rt = runtime(model)
    result = run_contract(
        make_contract("how long?", workspace_root=str(workspace)), rt.deps, rt.saver
    )
    assert result.status == "completed" and result.answer == "Kept for 180 days."
    assert [_noted(r) for r in model.requests] == [False, False, True]
    assert model.offered(2) == model.offered(1)  # tools stay: the cached prefix holds
    saved = rt.saver.get_tuple({"configurable": {"thread_id": result.task_id}})
    assert saved is not None
    stored = saved.checkpoint["channel_values"]["messages"]
    assert not any(NOTE in str(m.get("content")) for m in stored)  # sent once, never kept


def test_a_model_still_circling_is_stopped_with_what_it_said(
    runtime: Callable[[ScriptedModel], Runtime],
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TAW_MAX_MODEL_CALLS", "3")
    steps = [_search("c1"), _search("c2", "So far: 180 days."), _search("c3"), _search("c4")]
    model = ScriptedModel(steps)
    rt = runtime(model)
    result = run_contract(
        make_contract("how long?", workspace_root=str(workspace)), rt.deps, rt.saver
    )
    assert result.status == "budget_exceeded" and len(model.requests) == 3
    assert "TAW_MAX_MODEL_CALLS" in (result.error or "")
    assert result.answer == "So far: 180 days."


def test_the_ceiling_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    completion, bounded = Budget(), Budget(execution_mode="bounded")
    monkeypatch.delenv("TAW_MAX_MODEL_CALLS", raising=False)
    assert call_ceiling(completion) == DEFAULT_CEILING and call_ceiling(bounded) is None
    for raw, want in (("250", 250), ("off", None), ("0", None), ("lots", 100), ("-5", 100)):
        monkeypatch.setenv("TAW_MAX_MODEL_CALLS", raw)
        assert call_ceiling(completion) == want
