"""Provider configuration from the environment or `~/.taw/config.env` (agent.md 7).

Shares the TAW file so both editions use one locally stored key. The key is
returned to the caller only; it is never logged or written to events.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG = Path.home() / ".taw" / "config.env"


@dataclass(frozen=True)
class ProviderConfig:
    base_url: str
    api_key: str
    model: str
    context_limit_tokens: int

    def __repr__(self) -> str:  # keep the key out of tracebacks and logs
        return f"ProviderConfig(base_url={self.base_url!r}, model={self.model!r}, api_key=***)"


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("'\"")
    return values


def load_provider_config(path: Path | None = None) -> ProviderConfig:
    """Process environment wins over the file, key by key."""
    file_values = _read_env_file(path or Path(os.environ.get("TAW_CONFIG_PATH", DEFAULT_CONFIG)))

    def get(name: str, default: str | None = None) -> str:
        value = os.environ.get(name) or file_values.get(name) or default
        if not value:
            raise ValueError(f"Missing provider setting: {name}")
        return value

    return ProviderConfig(
        base_url=get("TAW_PROVIDER_BASE_URL"),
        api_key=get("TAW_API_KEY"),
        model=get("TAW_MODEL"),
        context_limit_tokens=int(get("TAW_MODEL_CONTEXT_LIMIT_TOKENS", "128000")),
    )
