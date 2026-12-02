"""A model call broken by the network is tried again; other failures are not (design.md 9.63)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from taw.adapters.openai_compatible import ProviderTimeout
from taw.chat_view import step
from taw.domain.contract import make_contract
from taw.domain.messages import ModelRequest, ModelResponse
from taw.harness import model_step
from taw.harness.graph import run_contract
from taw.runtime import Runtime
from tests_public.scripted import ScriptedModel, answer


class APIConnectionError(Exception):
    """Stands in for openai/anthropic APIConnectionError: matched by name, as in the SDKs."""


def failing(error: Exception) -> Callable[[ModelRequest], ModelResponse]:
    def step(_request: ModelRequest) -> ModelResponse:
        raise error

    return step


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(model_step, "RETRY_WAITS_S", (0.0, 0.0))


def _run(rt: Runtime, workspace: Path) -> tuple[str, str, list[str]]:
    result = run_contract(make_contract("hello", workspace_root=str(workspace)), rt.deps, rt.saver)
    events: list[str] = [e.type for e in rt.deps.store.events(result.task_id)]
    return result.status, result.answer or result.error, events


def test_a_call_cut_by_the_network_is_tried_again(
    runtime: Callable[[ScriptedModel], Runtime], workspace: Path
) -> None:
    model = ScriptedModel([failing(APIConnectionError("Connection error.")),
                           failing(ConnectionResetError("reset by peer")),
                           answer("back online")])  # fmt: skip
    status, text, events = _run(runtime(model), workspace)
    assert (status, text) == ("completed", "back online")
    assert events.count("model.retrying") == 2 and "model.failed" not in events
    rt = runtime(ScriptedModel([failing(APIConnectionError("Connection error.")), answer("ok")]))
    result = run_contract(make_contract("hello", workspace_root=str(workspace)), rt.deps, rt.saver)
    shown = [s for s in map(step, rt.deps.store.events(result.task_id)) if s and s[0] == "retrying"]
    assert shown == [("retrying", "网络断了，0 秒后重试（第 1 次）")]  # noqa: RUF001  (the page's words)


def test_the_network_staying_down_still_fails_the_run(
    runtime: Callable[[ScriptedModel], Runtime], workspace: Path
) -> None:
    down = failing(APIConnectionError("Connection error."))
    status, text, events = _run(runtime(ScriptedModel([down, down, down])), workspace)
    assert status == "failed" and "Connection error" in text
    assert events.count("model.retrying") == 2 and "model.failed" in events


@pytest.mark.parametrize(
    "error", [ProviderTimeout("no complete reply within 600 s"), ValueError("401 bad key")]
)
def test_a_deadline_or_a_refusal_is_not_tried_again(
    runtime: Callable[[ScriptedModel], Runtime], workspace: Path, error: Exception
) -> None:
    status, _text, events = _run(runtime(ScriptedModel([failing(error)])), workspace)
    assert status == "failed" and "model.retrying" not in events
