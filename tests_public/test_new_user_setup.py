"""What a new user meets first (2026-12-03 walkthrough from a fresh clone): a health check
before any model is set, `--version`, a profile name left out, and a model list that
starts with the maker's own models."""

from __future__ import annotations

import sys
from collections.abc import Callable

import pytest

from taw import provider_add
from taw.adapters import provider_keys
from taw.adapters.provider_presets import PRESETS
from taw.adapters.provider_profiles import active, names, read_profile
from taw.cli import main
from taw.provider_add import add
from tests_public.test_provider_keys import Recorder

QWEN = "https://dashscope.aliyuncs.com/compatible-mode/v1"
ODD_KEY = "abc-not-a-known-shape-0123456789"
LISTED = [p for p in PRESETS if p["kind"] != "local" and p["base_url"]]
DASHSCOPE = str(1 + next(i for i, p in enumerate(LISTED) if p["id"] == "dashscope"))


class _Terminal:
    def isatty(self) -> bool:
        return True


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    def setup(*answers: str | None, fake: Recorder) -> None:
        queue = list(answers)
        monkeypatch.setattr(provider_add, "ask", lambda _prompt, **_: queue.pop(0))
        monkeypatch.setattr(provider_keys, "_fetch", fake)
        monkeypatch.setattr(sys, "stdin", _Terminal())

    return setup


def test_doctor_answers_before_a_model_is_set(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["doctor"]) == 2
    err = capsys.readouterr().err
    assert "环境诊断" in err and "服务商档案" in err and "还没有" in err
    assert "还没配置模型。" in err and "taw provider add\n" in err


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--version"]) == 0
    assert capsys.readouterr().out.startswith("taw ")


def test_a_profile_left_unnamed_takes_its_makers_name(typed: Callable[..., None]) -> None:
    number = DASHSCOPE
    typed(ODD_KEY, number, "", fake=Recorder("dashscope.aliyuncs.com/compatible", ["qwen-plus"]))
    assert add([]) == 0
    assert active() == "dashscope" and read_profile("dashscope")["TAW_PROVIDER_BASE_URL"] == QWEN
    typed(ODD_KEY, number, "n", fake=Recorder("dashscope.aliyuncs.com/compatible", ["qwen-plus"]))
    assert add([]) == 0
    assert set(names()) == {"dashscope", "dashscope-2"}  # a taken name is never overwritten


def test_the_makers_own_models_are_listed_first(
    typed: Callable[..., None], capsys: pytest.CaptureFixture[str]
) -> None:
    resold = ["ZHIPU/GLM-5.4", "stepfun/step-5", "kimi-k3.1-pro", "qwen3.6-plus", "qwen-plus"]
    typed(ODD_KEY, DASHSCOPE, "n", fake=Recorder("dashscope.aliyuncs.com/compatible", resold))
    assert add(["qwen"]) == 0
    listed = next(line for line in capsys.readouterr().out.splitlines() if "能用的模型" in line)
    assert listed.index("qwen-plus") < listed.index("qwen3.6-plus") < listed.index("kimi")
    assert listed.index("kimi") < listed.index("ZHIPU/GLM-5.4")


def test_one_shot_questions_check_citations_unless_told_not_to() -> None:
    from taw.cli import _parser  # noqa: PLC0415  (the parser only)

    assert _parser().parse_args(["-p", "q"]).check_citations is True  # design.md 9.72
    assert _parser().parse_args(["-p", "q", "--no-check-citations"]).check_citations is False
