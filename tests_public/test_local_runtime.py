"""A local runtime may take minutes before its first byte (design.md 9.54)."""

from __future__ import annotations

import pytest

from taw.adapters.config import LOCAL_KEY, ProviderConfig
from taw.adapters.openai_compatible import CALL_DEADLINE_S
from taw.models.setup import from_config


@pytest.mark.parametrize(
    ("protocol", "base_url", "key", "wait"),
    [("ollama", "http://127.0.0.1:11434/v1", LOCAL_KEY, CALL_DEADLINE_S),
     ("lmstudio", "http://127.0.0.1:1234/v1", LOCAL_KEY, CALL_DEADLINE_S),
     ("openai-compatible", "https://api.example.com/v1", "k", 120.0)],
)  # fmt: skip
def test_only_local_runtimes_wait_past_two_minutes(
    protocol: str, base_url: str, key: str, wait: float
) -> None:
    config = ProviderConfig(base_url=base_url, api_key=key, model="m", protocol=protocol,
                            models=("m",))  # fmt: skip
    adapter = from_config(config, None).adapter("m")
    assert adapter._client.timeout == wait  # type: ignore[attr-defined]
    assert adapter.deadline_s == CALL_DEADLINE_S  # type: ignore[attr-defined]
