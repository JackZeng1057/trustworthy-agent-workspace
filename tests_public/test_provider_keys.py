"""Telling a key's maker, and each maker's own request options (design.md 9.58).

No real key and no network: fake keys of each shape, and a recorder in place of the
HTTP call, so the tests also show where a key would be sent.
"""

from __future__ import annotations

import io
import sys
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from taw.adapters import provider_keys
from taw.adapters.config import ProviderConfigError, load_provider_config
from taw.adapters.openai_compatible import OpenAICompatibleModel
from taw.adapters.provider_keys import Found, addresses, confirm, guess
from taw.adapters.provider_profiles import read_profile
from taw.adapters.provider_quirks import maker_of, output_limit_key, thinking_options
from taw.domain.messages import ModelRequest, user
from taw.provider_add import add
from taw.runtime import Runtime
from tests_public.scripted import ScriptedModel, answer

HEX32 = "0123456789abcdef" * 2
KEYS = {
    "anthropic": "sk-ant-api03-" + "A" * 93 + "AA",
    "openrouter": "sk-or-v1-" + "ab" * 32,
    "openai": "sk-proj-" + "x" * 40,
    "openai_legacy": "sk-" + "a" * 20 + "T3BlbkFJ" + "b" * 20,
    "dashscope_new": "sk-ws-x.ABCDEFG.AB12." + "Ab9_-" * 19 + "z",
    "hex32": "sk-" + HEX32,
    "zhipu": HEX32 + ".AbCdEfGh12345678",
    "lower48": "sk-" + "q" * 48,
    "mixed48": "sk-" + "aB3" * 16,
}


@pytest.mark.parametrize(
    ("key", "first", "certain"),
    [
        (KEYS["anthropic"], "anthropic", True),
        (KEYS["openrouter"], "openrouter", True),
        (KEYS["openai"], "openai", True),
        (KEYS["openai_legacy"], "openai", True),
        (KEYS["dashscope_new"], "dashscope", False),
        (KEYS["hex32"], "deepseek", False),
        (KEYS["zhipu"], "zhipu", False),
        (KEYS["lower48"], "siliconflow", False),
        (KEYS["mixed48"], "moonshot", False),
    ],
)
def test_a_keys_shape_names_its_likely_maker(key: str, first: str, certain: bool) -> None:
    found = guess(key)
    assert found.candidates[0] == first and found.certain is certain


def test_a_hex_key_may_be_deepseek_or_bailian_and_an_unknown_one_is_nobodys() -> None:
    assert guess(KEYS["hex32"]).candidates == ("deepseek", "dashscope", "dashscope-intl")
    assert guess("not-a-key").candidates == ()


class Recorder:
    """Stands in for the HTTP call: which URL got which key, and what it answers."""

    def __init__(self, accepts: str, models: list[str]) -> None:
        self.accepts, self.models = accepts, models
        self.sent: list[tuple[str, dict[str, str]]] = []

    def __call__(self, url: str, headers: dict[str, str]) -> tuple[int, bytes]:
        self.sent.append((url, headers))
        if self.accepts not in url:
            return 401, b""
        body = '{"data": [%s]}' % ", ".join(f'{{"id": "{m}"}}' for m in self.models)  # noqa: UP031
        return 200, body.encode()


def test_confirm_stops_at_the_first_maker_that_accepts_and_lists_its_models() -> None:
    fake = Recorder("dashscope.aliyuncs.com", ["qwen-plus", "qwen-max"])
    found = confirm(KEYS["hex32"], guess(KEYS["hex32"]).candidates, fake)
    assert found == Found(
        "dashscope",
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
        ("qwen-plus", "qwen-max"),
        ("deepseek", "dashscope"),
    )
    assert [url for url, _ in fake.sent] == addresses(("deepseek", "dashscope"))  # never past it
    assert all(h == {"Authorization": f"Bearer {KEYS['hex32']}"} for _, h in fake.sent)


def test_anthropic_is_asked_its_own_way_and_a_refused_key_finds_nobody() -> None:
    fake = Recorder("api.anthropic.com", ["claude-sonnet-5-5"])
    found = confirm(KEYS["anthropic"], ("anthropic",), fake)
    assert found and found.models == ("claude-sonnet-5-5",)
    asked = {"x-api-key": KEYS["anthropic"], "anthropic-version": "2023-06-01"}
    assert fake.sent == [("https://api.anthropic.com/v1/models", asked)]
    assert confirm(KEYS["hex32"], ("deepseek",), Recorder("nowhere", [])) is None


@pytest.mark.parametrize(
    ("url", "maker", "limit"),
    [
        ("https://api.openai.com/v1", "openai", "max_completion_tokens"),
        ("https://api.deepseek.com", "deepseek", "max_tokens"),
        ("https://api.z.ai/api/paas/v4", "zhipu", "max_tokens"),
        ("https://relay.example.test/v1", "", "max_tokens"),
    ],
)
def test_each_maker_gets_its_own_output_limit_name(url: str, maker: str, limit: str) -> None:
    assert (maker_of(url), output_limit_key(url)) == (maker, limit)


@pytest.mark.parametrize(
    ("url", "thinking", "sent"),
    [
        ("https://api.deepseek.com", "off", {"thinking": {"type": "disabled"}}),
        ("https://open.bigmodel.cn/api/paas/v4", "on", {"thinking": {"type": "enabled"}}),
        ("https://api.moonshot.cn/v1", "off", {"thinking": {"type": "disabled"}}),
        ("https://dashscope.aliyuncs.com/compatible-mode/v1", "off", {"enable_thinking": False}),
        ("https://api.siliconflow.cn/v1", "on", {"enable_thinking": True}),
        ("https://openrouter.ai/api/v1", "off", {"reasoning": {"enabled": False}}),
        ("https://api.openai.com/v1", "off", {}),
        ("https://api.deepseek.com", "", {}),
    ],
)
def test_thinking_is_switched_in_each_makers_words(url: str, thinking: str, sent: Any) -> None:
    assert thinking_options(url, thinking) == sent


def test_the_adapter_sends_them() -> None:
    model = OpenAICompatibleModel(base_url="https://api.openai.com/v1", api_key="k", model="m")
    sent = model._arguments(ModelRequest(messages=(user("hi"),), max_output_tokens=99))
    assert sent["max_completion_tokens"] == 99 and "max_tokens" not in sent
    quiet = OpenAICompatibleModel(
        base_url="https://api.deepseek.com", api_key="k", model="m", thinking="off"
    )
    sent = quiet._arguments(ModelRequest(messages=(user("hi"),)))
    assert sent["extra_body"] == {"thinking": {"type": "disabled"}} and "max_tokens" in sent


def test_taw_thinking_takes_only_on_off_or_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    base = {
        "TAW_PROVIDER_BASE_URL": "https://api.deepseek.com",
        "TAW_API_KEY": "k",
        "TAW_MODEL": "m",
    }
    for key, value in base.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("TAW_THINKING", "OFF")
    assert load_provider_config().thinking == "off"
    monkeypatch.setenv("TAW_THINKING", "maybe")
    with pytest.raises(ProviderConfigError, match="TAW_THINKING"):
        load_provider_config()


@pytest.fixture
def answers(monkeypatch: pytest.MonkeyPatch) -> Callable[[str, Recorder], Recorder]:
    """`taw provider add` reads the key from stdin (not a terminal) and sends through a fake."""

    def setup(key: str, fake: Recorder) -> Recorder:
        monkeypatch.setattr(sys, "stdin", io.StringIO(key + "\n"))
        monkeypatch.setattr(provider_keys, "_fetch", fake)
        return fake

    return setup


def test_add_with_only_a_key_finds_the_maker_and_a_model(
    answers: Callable[[str, Recorder], Recorder], capsys: pytest.CaptureFixture[str]
) -> None:
    fake = answers(KEYS["hex32"], Recorder("api.deepseek.com", ["deepseek-flash", "other"]))
    assert add(["ds", "--yes"]) == 0
    saved = read_profile("ds")
    assert saved["TAW_PROVIDER_BASE_URL"] == "https://api.deepseek.com"
    assert saved["TAW_MODEL"] == "deepseek-flash" and len(fake.sent) == 1
    assert KEYS["hex32"] not in capsys.readouterr().out


def test_an_uncertain_key_is_never_sent_without_a_yes(
    answers: Callable[[str, Recorder], Recorder], capsys: pytest.CaptureFixture[str]
) -> None:
    fake = answers(KEYS["hex32"], Recorder("api.deepseek.com", ["deepseek-flash"]))
    assert add(["ds"]) == 1 and fake.sent == []
    assert "api.deepseek.com/models" in capsys.readouterr().out  # shown before any yes


def test_a_certain_key_goes_to_its_maker_only(answers: Callable[[str, Recorder], Recorder]) -> None:
    fake = answers(KEYS["openai"], Recorder("api.openai.com", ["gpt-x"]))
    assert add(["oa"]) == 0  # its own prefix names OpenAI: no yes needed to ask OpenAI alone
    assert [url for url, _ in fake.sent] == ["https://api.openai.com/v1/models"]
    assert read_profile("oa")["TAW_MODEL"] == "gpt-x"


@pytest.fixture
def page(runtime: Callable[[ScriptedModel], Runtime]) -> Iterator[Any]:
    from fastapi.testclient import TestClient  # noqa: PLC0415  (api extra)

    from taw.api import ApiSettings, create_app  # noqa: PLC0415

    rt = runtime(ScriptedModel([answer("ok")]))
    with TestClient(create_app(rt, ApiSettings(token="t"))) as client:
        yield client


def test_the_page_identifies_without_sending_until_asked(
    page: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = Recorder("dashscope.aliyuncs.com", ["qwen-plus"])
    monkeypatch.setattr(provider_keys, "_fetch", fake)
    headers = {"Authorization": "Bearer t"}
    shape = page.post(
        "/ui/config/provider-identify", json={"api_key": KEYS["hex32"]}, headers=headers
    )
    assert shape.status_code == 200 and fake.sent == [] and not shape.json()["found"]
    assert shape.json()["addresses"][0] == "https://api.deepseek.com/models"
    body = {"api_key": KEYS["hex32"], "check": True}
    checked = page.post("/ui/config/provider-identify", json=body, headers=headers)
    assert checked.json()["found"]["preset"] == "dashscope"
    assert KEYS["hex32"] not in shape.text + checked.text
