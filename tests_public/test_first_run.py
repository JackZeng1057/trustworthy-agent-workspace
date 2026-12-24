"""First run on a fresh machine: no model configured yet must give a hint, not a traceback."""

from __future__ import annotations

import platform
import sys
import types

import pytest

from taw import api
from taw.cli import main
from taw.i18n import set_lang


@pytest.mark.parametrize("argv", [["doctor"], ["init"], ["-p", "hi"]])
def test_cli_without_model_explains_setup(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(argv) == 2
    err = capsys.readouterr().err
    assert "TAW_MODEL" in err
    assert "taw provider add" in err
    assert "Traceback" not in err


def test_api_without_model_explains_setup(monkeypatch: pytest.MonkeyPatch) -> None:
    # No real server: the runtime must refuse before uvicorn is ever reached.
    monkeypatch.setitem(sys.modules, "uvicorn", types.ModuleType("uvicorn"))
    with pytest.raises(SystemExit) as stop:
        api.main()
    assert "TAW_MODEL" in str(stop.value.code)
    assert "taw provider add" in str(stop.value.code)


@pytest.mark.parametrize("language", ["en", "zh"])
@pytest.mark.parametrize(
    ("system", "shown", "hidden"),
    [
        (
            "Windows",
            ['  $env:TAW_MODEL="deepseek-flash"', "  set TAW_MODEL=deepseek-flash"],
            "export ",
        ),
        ("Darwin", ["  export TAW_PROVIDER_BASE_URL=https://api.deepseek.com \\"], "$env:"),
        ("Linux", ["  export TAW_PROVIDER_BASE_URL=https://api.deepseek.com \\"], "$env:"),
    ],
)
def test_the_variables_are_set_as_this_systems_shell_does(
    system: str,
    shown: list[str],
    hidden: str,
    language: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(platform, "system", lambda: system)
    monkeypatch.setenv("TAW_LANG", language)
    set_lang(None)  # drop the choice this process has already worked out
    assert main(["doctor"]) == 2
    err = capsys.readouterr().err
    assert set(shown) <= set(err.splitlines())
    assert hidden not in err
