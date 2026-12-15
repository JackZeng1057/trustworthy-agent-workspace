"""`taw provider add` gives up when nobody answers, checks a hand-given address, lets the
person pick the maker, and can put the new profile in force at once (2026-12-01)."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Iterator
from contextlib import suppress

import pytest

from taw import provider_add
from taw.adapters import prompt_input, provider_keys
from taw.adapters.provider_presets import PRESETS
from taw.adapters.provider_profiles import ProfileError, active, read_profile
from taw.provider_add import add
from tests_public.test_provider_keys import Recorder

QWEN = "https://dashscope.aliyuncs.com/compatible-mode/v1"
ODD_KEY = "abc-not-a-known-shape-0123456789"


class _Terminal:
    """A stdin that says it is a terminal (the answers come from `typed`)."""

    def isatty(self) -> bool:
        return True


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[str]]:
    """Answers to the prompts in turn; None stands for nobody answering in time."""

    def setup(*answers: str | None, fake: Recorder, terminal: bool = True) -> list[str]:
        queue, prompts = list(answers), []

        def ask(prompt: str, **_: object) -> str | None:
            prompts.append(prompt)
            return queue.pop(0)

        monkeypatch.setattr(provider_add, "ask", ask)
        monkeypatch.setattr(provider_keys, "_fetch", fake)
        if terminal:
            monkeypatch.setattr(sys, "stdin", _Terminal())
        return prompts

    return setup


def _missing(name: str) -> bool:
    try:
        read_profile(name)
    except ProfileError:
        return True
    return False


@pytest.fixture
def pipe() -> Iterator[tuple[int, int]]:
    read, write = os.pipe()
    yield read, write
    for fd in (read, write):
        with suppress(OSError):
            os.close(fd)


@pytest.mark.skipif(
    sys.platform == "win32", reason="select() cannot wait on a Windows console: no time limit there"
)
def test_a_prompt_nobody_answers_gives_up(
    pipe: tuple[int, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    with os.fdopen(pipe[0], closefd=False) as stdin:
        monkeypatch.setattr(sys, "stdin", stdin)
        assert prompt_input.ask("key: ", wait_s=0.2) is None  # it used to wait for days
        os.write(pipe[1], b"  typed  \n")
        assert prompt_input.ask("key: ", wait_s=1) == "typed"


def test_no_key_in_time_saves_nothing(
    typed: Callable[..., list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    typed(None, fake=Recorder("dashscope", ["qwen-plus"]))
    assert add(["qwen", "--base-url", QWEN, "--model", "qwen-plus"]) == 1
    assert _missing("qwen") and "什么都没保存" in capsys.readouterr().err


def test_a_key_the_given_address_refuses_is_not_saved(typed: Callable[..., list[str]]) -> None:
    fake = Recorder("not-this-address", [])
    typed("sk-wrong", fake=fake)
    assert add(["qwen", "--base-url", QWEN, "--model", "qwen-plus", "--no-use"]) == 1
    assert _missing("qwen") and [url for url, _ in fake.sent] == [f"{QWEN}/models"]


def test_after_the_key_it_asks_and_switches(
    typed: Callable[..., list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    prompts = typed("sk-good", "", fake=Recorder("dashscope", ["qwen-plus", "qwen-max"]))
    assert add(["qwen", "--base-url", QWEN, "--model", "qwen-plus"]) == 0
    assert active() == "qwen" and "切换到 qwen" in prompts[-1]
    out = capsys.readouterr().out
    assert "核对通过" in out and "已切换到 qwen" in out and "sk-good" not in out


def test_saying_no_or_not_answering_keeps_the_provider_in_force(
    typed: Callable[..., list[str]],
) -> None:
    typed("sk-good", "n", fake=Recorder("dashscope", ["qwen-plus"]))
    assert add(["qwen", "--base-url", QWEN, "--model", "qwen-plus"]) == 0
    typed("sk-good", None, fake=Recorder("dashscope", ["qwen-plus"]))
    assert add(["qwen2", "--base-url", QWEN, "--model", "qwen-plus"]) == 0
    assert active() == "" and read_profile("qwen2")["TAW_MODEL"] == "qwen-plus"


def test_a_key_of_unknown_shape_is_matched_from_the_list(
    typed: Callable[..., list[str]],
) -> None:
    labels = [p for p in PRESETS if p["kind"] != "local" and p["base_url"]]
    number = 1 + next(i for i, p in enumerate(labels) if p["id"] == "dashscope")
    fake = Recorder("dashscope.aliyuncs.com/compatible", ["qwen-plus"])
    typed(ODD_KEY, str(number), "", fake=fake)
    assert add(["qwen"]) == 0
    assert len(fake.sent) == 1  # only the maker picked saw the key
    assert read_profile("qwen")["TAW_PROVIDER_BASE_URL"] == QWEN and active() == "qwen"


def test_a_script_is_never_asked_and_switches_only_with_use(
    typed: Callable[..., list[str]],
) -> None:
    prompts = typed("sk-good", fake=Recorder("dashscope", ["qwen-plus"]), terminal=False)
    assert add(["qwen", "--base-url", QWEN, "--model", "qwen-plus"]) == 0
    assert active() == "" and len(prompts) == 1  # the key only
    typed("sk-good", fake=Recorder("dashscope", ["qwen-plus"]), terminal=False)
    assert add(["qwen", "--base-url", QWEN, "--model", "qwen-plus", "--use"]) == 0
    assert active() == "qwen"
