"""First run on a fresh machine: no model configured yet must give a hint, not a traceback."""

from __future__ import annotations

import sys
import types

import pytest

from taw import api
from taw.cli import main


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
