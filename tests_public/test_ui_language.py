"""The interface language (design.md 9.74): how it is chosen, saved and switched per request."""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from taw import cli_lang
from taw.i18n import lang, normalize, save_lang, set_lang, system_lang, t, using
from taw.web.lang import RequestLanguage


@pytest.fixture(autouse=True)
def fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TAW_LANG", raising=False)
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(name, raising=False)
    set_lang(None)


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("zh_CN.UTF-8", "zh"),
        ("zh-Hans", "zh"),
        ("中文", "zh"),
        ("en_US.UTF-8", "en"),
        ("English", "en"),
        ("fr_FR", None),
        ("", None),
        (None, None),
    ],
)
def test_normalize(given: str | None, expected: str | None) -> None:
    assert normalize(given) == expected


def test_system_locale_decides_when_nothing_else_does(monkeypatch: pytest.MonkeyPatch) -> None:
    assert system_lang() == "en"  # no locale at all
    monkeypatch.setenv("LANG", "zh_CN.UTF-8")
    assert lang() == "zh"
    assert t("Save", "保存") == "保存"
    monkeypatch.setenv("LC_ALL", "fr_FR.UTF-8")  # a language TAW does not speak: English
    set_lang(None)
    assert lang() == "en"


def test_saved_choice_beats_locale_and_env_beats_saved(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    path = save_lang("zh")
    assert json.loads(path.read_text(encoding="utf-8")) == {"lang": "zh"}
    set_lang(None)
    assert lang() == "zh"
    monkeypatch.setenv("TAW_LANG", "en")
    set_lang(None)
    assert lang() == "en"


def test_a_request_language_holds_inside_its_block_only() -> None:
    set_lang("zh")
    with using("en"):
        assert t("Save", "保存") == "Save"
    with using(None):
        assert lang() == "zh"
    assert lang() == "zh"


def test_lang_flag_is_taken_out_and_applies() -> None:
    assert cli_lang.take_flag(["doctor", "--lang", "zh"]) == ["doctor"]
    assert lang() == "zh"
    with pytest.raises(SystemExit):
        cli_lang.take_flag(["--lang", "fr"])


def test_taw_lang_saves_and_shows(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli_lang.main(["zh"]) == 0
    assert "简体中文" in capsys.readouterr().out
    set_lang(None)
    assert lang() == "zh"  # remembered for the next run
    assert cli_lang.main(["en"]) == 0
    assert "Language set to English" in capsys.readouterr().out
    assert cli_lang.main(["klingon"]) == 0
    assert "Unknown language" in capsys.readouterr().out
    assert cli_lang.main(["en", "zh"]) == 2


def test_the_page_language_reaches_server_text() -> None:
    app = FastAPI()
    app.add_middleware(RequestLanguage)

    @app.get("/say")
    def say() -> dict[str, str]:  # a sync route runs in a worker thread: the choice follows
        return {"text": t("Saved", "已保存")}

    set_lang("en")
    client = TestClient(app)
    assert client.get("/say").json()["text"] == "Saved"
    assert client.get("/say", headers={"X-TAW-Lang": "zh"}).json()["text"] == "已保存"
    assert client.get("/say?lang=zh-CN").json()["text"] == "已保存"
    assert client.get("/say", headers={"X-TAW-Lang": "fr"}).json()["text"] == "Saved"
