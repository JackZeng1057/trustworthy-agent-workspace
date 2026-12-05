"""Public offline checks: a scripted stand-in model, no network, no API key, no cost.

The private suite in `tests/` runs every model call against a real provider
(design.md 11). These checks cover what must hold whatever a model says: the
approval rules, workspace boundaries, untrusted-text fences and the audit chain.
Here the "model" only replays a script, so each run gives the same result.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from taw.adapters.provider_file import FIELDS
from taw.i18n import set_lang
from taw.runtime import Runtime, open_runtime
from tests_public.scripted import ScriptedModel

_HOST_SETTINGS = (
    *FIELDS,
    "TAW_EXECUTOR_OCI_IMAGE",
    "TAW_TEST_COMMAND",
    "TAW_TEST_OCI_IMAGE",
    "TAW_BROWSER_DRIVER_URL",
    "TAW_BROWSER_ALLOWED_ORIGINS",
)


@pytest.fixture(autouse=True)
def isolate_host_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep host ~/.taw files and provider env vars out of every public offline test."""
    home = tmp_path / "taw_home"
    monkeypatch.setenv("TAW_HOME", str(home))
    monkeypatch.setenv("TAW_KEEP_AWAKE", "off")  # no real caffeinate per test run (9.62)
    # The checks read Chinese output; test_ui_language.py covers English (design.md 9.74).
    monkeypatch.setenv("TAW_LANG", "zh")
    set_lang(None)
    monkeypatch.setenv("TAW_CONFIG_PATH", str(tmp_path / "no-config.env"))
    monkeypatch.setenv("TAW_PROVIDER_FILE", str(home / "provider.env"))
    for key in _HOST_SETTINGS:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "ws"
    root.mkdir()
    (root / "notes.md").write_text("Ledger data is kept for 180 days.\nSecond line\n")
    (tmp_path / "secret.md").write_text("TOP-SECRET-VALUE")
    (root / "escape.md").symlink_to(tmp_path / "secret.md")
    return root


@pytest.fixture
def runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Callable[[ScriptedModel], Runtime]]:
    """A full runtime on a scripted model; MCP servers come from `tmp_path/mcp.json` if any."""
    monkeypatch.setenv("TAW_RETRIEVAL", "off")
    monkeypatch.setenv("TAW_MCP_CONFIG", str(tmp_path / "mcp.json"))
    opened: list[Runtime] = []

    def make(model: ScriptedModel) -> Runtime:
        opened.append(open_runtime(tmp_path / f"home{len(opened)}", model=model))
        return opened[-1]

    yield make
    for runtime in opened:
        runtime.close()
