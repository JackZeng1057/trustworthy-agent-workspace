"""A provider out of balance hands the task to another saved provider (design.md 9.64)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from taw.adapters.provider_errors import out_of_credit
from taw.adapters.provider_profiles import save_profile
from taw.chat_view import step, step_line
from taw.domain.contract import make_contract
from taw.domain.messages import ModelRequest, ModelResponse
from taw.domain.models import ModelProfile, Requirements
from taw.harness.graph import run_contract
from taw.models.setup import from_config
from taw.runtime import Runtime
from tests_public.scripted import ScriptedModel, answer


class APIStatusError(Exception):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


@pytest.mark.parametrize(
    "error",
    [
        APIStatusError("Error code: 402 - Insufficient Balance", 402),  # DeepSeek, as received
        APIStatusError("You exceeded your current quota (insufficient_quota)", 429),  # OpenAI
        APIStatusError("Your credit balance is too low to access the API", 400),  # Anthropic
        APIStatusError(
            "Arrearage: Access denied, please make sure your account is in good standing", 400
        ),  # Bailian
        APIStatusError("余额不足或无可用资源包,请充值。", 429),  # GLM
    ],
)
def test_each_providers_way_of_saying_no_balance_is_recognised(error: Exception) -> None:
    assert out_of_credit(error)


@pytest.mark.parametrize(
    "error",
    [
        APIStatusError("Rate limit reached for requests", 429),
        APIStatusError("Bad gateway", 502),
        ConnectionError("Connection error."),
        ValueError("401 Invalid API key"),
    ],
)
def test_other_failures_are_not_taken_for_an_empty_balance(error: Exception) -> None:
    assert not out_of_credit(error)


def _named(model_id: str, steps: list[Callable[[ModelRequest], ModelResponse]]) -> ScriptedModel:
    model = ScriptedModel(steps)
    model.model_id = model_id
    return model


def broke(_request: ModelRequest) -> ModelResponse:
    raise APIStatusError("Error code: 402 - Insufficient Balance", 402)


def test_a_task_moves_to_another_provider_and_the_next_one_starts_there(
    runtime: Callable[[ScriptedModel], Runtime], workspace: Path
) -> None:
    deepseek = _named("deepseek-flash", [broke])
    qwen = _named("qwen-plus", [answer("from qwen"), answer("again from qwen")])
    rt = runtime(deepseek)
    assert rt.fabric is not None
    rt.fabric.add_standby(qwen, ModelProfile(id="qwen-plus", provider="qwen"))
    ask = make_contract("hello", workspace_root=str(workspace))
    first = run_contract(ask, rt.deps, rt.saver)
    assert (first.status, first.answer) == ("completed", "from qwen")
    events = rt.deps.store.events(first.task_id)
    (switched,) = [e.payload for e in events if e.type == "model.switched"]
    assert (switched["from"], switched["to"], switched["reason"]) == (
        "deepseek-flash",
        "qwen-plus",
        "out_of_credit",
    )
    assert (switched["from_provider"], switched["to_provider"]) == ("", "qwen")
    lines = [line for e in events if (line := step_line(e))]
    (said,) = [text for kind, text in filter(None, map(step, events)) if kind == "switched"]
    assert "已换到 qwen（qwen-plus）" in said  # noqa: RUF001  (as the page shows it)
    assert f"  ! {said}" in lines  # and the terminal
    asked = [e.payload["provider"] for e in events if e.type == "model.requested"]
    answered = [e.payload["provider"] for e in events if e.type == "model.completed"]
    assert asked[-1] == "qwen" and answered == ["qwen"]
    second = run_contract(ask, rt.deps, rt.saver)  # DeepSeek is not asked again for a while
    assert (second.status, second.answer) == ("completed", "again from qwen")
    assert len(deepseek.requests) == 1 and rt.fabric.model_ids() == ["deepseek-flash"]


def test_with_nowhere_to_go_the_task_fails_with_the_providers_words(
    runtime: Callable[[ScriptedModel], Runtime], workspace: Path
) -> None:
    rt = runtime(_named("deepseek-flash", [broke]))
    result = run_contract(make_contract("hello", workspace_root=str(workspace)), rt.deps, rt.saver)
    assert result.status == "failed" and "Insufficient Balance" in result.error


def test_saved_profiles_become_standbys_unless_turned_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from taw.adapters.config import load_provider_config  # noqa: PLC0415

    current = {
        "TAW_PROVIDER_BASE_URL": "https://api.deepseek.com",
        "TAW_API_KEY": "sk-test-1",
        "TAW_MODEL": "deepseek-flash",
    }
    save_profile("deepseek", current)  # the provider in force: not its own standby
    save_profile(
        "qwen",
        {
            "TAW_PROVIDER_BASE_URL": "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "TAW_API_KEY": "sk-test-2",
            "TAW_MODEL": "qwen-plus",
        },
    )
    config = load_provider_config(overlay=current, use_env=False)
    fabric = from_config(config, None)
    assert fabric.standby() == ["qwen-plus"] and fabric.model_ids() == ["deepseek-flash"]
    needs = Requirements(tool_calling=True)
    fabric.out_of_credit("deepseek-flash")
    assert fabric.fallback("deepseek-flash", needs) == "qwen-plus"
    assert fabric.choose(needs, "chat").selected == "qwen-plus"
    monkeypatch.setenv("TAW_PROVIDER_FALLBACK", "off")
    assert from_config(config, None).standby() == []
