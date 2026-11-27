"""Public offline checks: a scripted stand-in model, no network, no API key, no cost.

The private suite in `tests/` runs every model call against a real provider
(agent.md 11). These checks cover what must hold whatever a model says: the
approval rules, workspace boundaries, untrusted-text fences and the audit chain.
Here the "model" only replays a script, so each run gives the same result.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from scripted import ScriptedModel

from taw.runtime import Runtime, open_runtime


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
