"""TAW's own provider settings, `~/.taw/provider.env`, written from the page (design.md 5.13).

It sits between the process environment and TAW's shared `~/.taw/config.env`:
environment variables still win, and the TAW file is never written. The key is
stored here only when the person types it, the file is owner-only, and no
route ever returns it.
"""

from __future__ import annotations

import os
from pathlib import Path

from taw.env import env, home_path

# Names the provider profile in use (adapters/provider_profiles.py). While it is set, these
# settings come from this file alone: the shared config.env cannot fill a gap the profile left.
PROFILE = "TAW_PROVIDER_PROFILE"
FIELDS = (
    "TAW_PROVIDER_BASE_URL",
    "TAW_MODEL_PROTOCOL",
    "TAW_API_KEY",
    "TAW_MODELS",
    "TAW_MODEL",
    "TAW_HARNESS_MODEL",
    "TAW_MODEL_CONTEXT_LIMIT_TOKENS",
    "TAW_MODELS_WITHOUT_TOOLS",
    "TAW_MODELS_WITH_IMAGES",
    "TAW_MODELS_WITH_DOCUMENTS",
    "TAW_ANTHROPIC_CACHE_TTL",
    "TAW_ESCALATION_MODEL",
    "TAW_THINKING",
    PROFILE,
)


def overlay_path() -> Path:
    home = home_path()
    return Path(env("PROVIDER_FILE") or home / "provider.env")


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
        handle.write("# Written by the TAW page; environment variables still win.\n")
        handle.write("\n".join(lines) + "\n")
    temporary.replace(path)


def snapshot_overlay(path: Path | None = None) -> bytes | None:
    """Raw bytes of the overlay file, or None when absent (for atomic rollback)."""
    target = path or overlay_path()
    return target.read_bytes() if target.is_file() else None


def restore_overlay(saved: bytes | None, path: Path | None = None) -> None:
    """Put the overlay file back as `snapshot_overlay` saw it."""
    target = path or overlay_path()
    if saved is None:
        target.unlink(missing_ok=True)
        return
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = target.with_suffix(".part")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(saved)
    temporary.replace(target)


def overridden() -> list[str]:
    """Settings the process environment fixes, so the page cannot change them."""
    return [key for key in FIELDS if os.environ.get(key)]
