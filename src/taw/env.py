"""Settings read from the environment, and where TAW keeps its data (design.md 5.13).

TAW's settings are named `TAW_<NAME>`. Until 2026-11-13 this project was called
TAW-Py and used `TAW_PY_<NAME>`; those old names are still read, so existing
shells and service files keep working, but the new name wins when both are set.
"""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_HOME = Path.home() / ".taw"


def env(name: str, default: str = "") -> str:
    """`TAW_<name>`, else the old `TAW_PY_<name>`, else `default`."""
    return os.environ.get(f"TAW_{name}") or os.environ.get(f"TAW_PY_{name}") or default


def home_path() -> Path:
    """The data folder: `TAW_HOME`, default `~/.taw` (not created here)."""
    return Path(env("HOME") or DEFAULT_HOME)
