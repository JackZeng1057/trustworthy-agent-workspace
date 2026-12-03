"""A provider's failure is told apart by kind: a refused request or a lost network does not
bench the model, and each kind tells the person what to do (2026-12-02)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from taw.adapters.openai_compatible import ProviderTimeout
from taw.adapters.provider_errors import HINTS, failure_kind
from taw.domain.contract import make_contract
from taw.domain.messages import ModelRequest, ModelResponse
from taw.harness import model_step
from taw.harness.graph import run_contract
from taw.runtime import Runtime
from tests_public.scripted import ScriptedModel


class APIStatusError(Exception):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


class APIConnectionError(Exception):
    """Matched by name, as in the SDKs."""


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (APIStatusError("Error code: 402 - Insufficient Balance", 402), "credit"),
        (APIStatusError("Incorrect API key provided", 401), "auth"),
        (APIStatusError("Model Not Exist", 404), "model"),
        (APIStatusError("This model does not support images", 400), "request"),
        (APIStatusError("Rate limit reached", 429), "busy"),
        (APIStatusError("Bad gateway", 502), "busy"),
        (ProviderTimeout("no complete reply within 600 s"), "busy"),
        (APIConnectionError("Connection error."), "network"),
        (ValueError("something odd"), "other"),
    ],
)
def test_each_failure_has_its_kind(error: Exception, kind: str) -> None:
    assert failure_kind(error) == kind


def _fails_with(error: Exception) -> Callable[[ModelRequest], ModelResponse]:
    def step(_request: ModelRequest) -> ModelResponse:
        raise error

    return step


@pytest.mark.parametrize(
    ("error", "benched"),
    [
        (APIStatusError("Incorrect API key provided", 401), True),  # a relay may grant some models
        (APIStatusError("This model does not support images", 400), False),
        (APIStatusError("Bad gateway", 502), True),
    ],
)
def test_a_model_is_benched_only_for_its_own_failures_and_the_person_is_told_what_to_do(
    runtime: Callable[[ScriptedModel], Runtime],
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: APIStatusError,
    benched: bool,
) -> None:
    monkeypatch.setattr(model_step, "RETRY_WAITS_S", ())
    rt = runtime(ScriptedModel([_fails_with(error)]))
    assert rt.fabric is not None
    result = run_contract(make_contract("hello", workspace_root=str(workspace)), rt.deps, rt.saver)
    kind = failure_kind(error)
    assert result.status == "failed" and result.error.startswith("Provider error")
    assert HINTS[kind] in result.error
    events = rt.deps.store.events(result.task_id)
    (failed,) = [e.payload for e in events if e.type == "model.failed"]
    assert failed["kind"] == kind
    healthy = {p.id: p.healthy for p in rt.fabric.profiles()}
    assert healthy[rt.fabric.default_model] is not benched
