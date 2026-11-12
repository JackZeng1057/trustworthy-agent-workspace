"""TAW-Py's own provider settings, `~/.taw-py/provider.env`, written from the page (agent.md 5.13).

It sits between the process environment and TAW's shared `~/.taw/config.env`:
environment variables still win, and the TAW file is never written. The key is
stored here only when the person types it, the file is owner-only, and no
route ever returns it.
"""

from __future__ import annotations

import os
from pathlib import Path

FIELDS = (
    "TAW_PROVIDER_BASE_URL", "TAW_MODEL_PROTOCOL", "TAW_API_KEY", "TAW_MODELS", "TAW_MODEL",
    "TAW_HARNESS_MODEL", "TAW_MODEL_CONTEXT_LIMIT_TOKENS", "TAW_MODELS_WITHOUT_TOOLS",
    "TAW_MODELS_WITH_IMAGES", "TAW_MODELS_WITH_DOCUMENTS", "TAW_ANTHROPIC_CACHE_TTL",
)  # fmt: skip


def overlay_path() -> Path:
    home = Path(os.environ.get("TAW_PY_HOME", Path.home() / ".taw-py"))
    return Path(os.environ.get("TAW_PY_PROVIDER_FILE", home / "provider.env"))


def read_overlay(path: Path | None = None) -> dict[str, str]:
    path = path or overlay_path()
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = raw.strip().partition("=")
        if sep and key.strip() in FIELDS:
            values[key.strip()] = value.strip()
    return values


def write_overlay(values: dict[str, str], path: Path | None = None) -> None:
    path = path or overlay_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lines = [f"{key}={values[key]}" for key in FIELDS if values.get(key)]
    if any("\n" in line or "\r" in line for line in lines):
        raise ValueError("Provider settings cannot contain line breaks")
    temporary = path.with_suffix(".part")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write("# Written by the TAW-Py page; environment variables still win.\n")
        handle.write("\n".join(lines) + "\n")
    temporary.replace(path)


def overridden() -> list[str]:
    """Settings the process environment fixes, so the page cannot change them."""
    return [key for key in FIELDS if os.environ.get(key)]
