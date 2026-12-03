"""Which provider an API key belongs to (design.md 9.58).

Two steps:
1. `guess(key)` reads the key's shape, offline. Some makers' keys say who they are:
   OpenAI `sk-proj-` / `sk-svcacct-` / `sk-admin-` (or a legacy `sk-` key with the
   `T3BlbkFJ` marker), Anthropic `sk-ant-api03-`, OpenRouter `sk-or-v1-` and 64 hex
   (OpenRouter's secret-format reference). Others are only `sk-` and letters: DeepSeek
   `sk-` and 32 lowercase hex; 百炼 either the same shape or (newer keys) four
   dot-separated parts; Kimi and 硅基流动 longer `sk-` keys. Those are *possible*, not
   certain: the makers do not document their shapes.
2. `confirm(key, candidates)` asks each candidate's free model list (`GET /models`) until
   one accepts the key: no tokens are used, and the answer also gives the models the key
   can call. It sends the key to every candidate it tries, so the person agrees to that
   list of official addresses first (the caller asks; nothing here sends on its own).
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field

from taw.adapters.provider_presets import PRESET_BY_ID

TIMEOUT_S = 10.0
ANTHROPIC_VERSION = "2023-06-01"

# (pattern, preset ids, certain): first match wins.
_RULES: tuple[tuple[re.Pattern[str], tuple[str, ...], bool], ...] = (
    (re.compile(r"^sk-ant-(api|admin)\d\d-"), ("anthropic",), True),
    (re.compile(r"^sk-or-v1-[0-9a-f]{64}$"), ("openrouter",), True),
    (re.compile(r"^sk-(proj|svcacct|admin)-"), ("openai",), True),
    (re.compile(r"^sk-.*T3BlbkFJ"), ("openai",), True),
    (
        re.compile(r"^sk-[A-Za-z0-9-]{1,16}\.[A-Za-z0-9]+\.[A-Za-z0-9]+\.[A-Za-z0-9_-]{40,}$"),
        ("dashscope", "dashscope-intl"),
        False,
    ),
    (re.compile(r"^sk-[0-9a-f]{32}$"), ("deepseek", "dashscope", "dashscope-intl"), False),
    (re.compile(r"^[0-9a-f]{32}\.[A-Za-z0-9]{16}$"), ("zhipu", "zhipu-intl"), False),
    (
        re.compile(r"^sk-[a-z]{40,}$"),
        ("siliconflow", "siliconflow-intl", "moonshot", "moonshot-intl"),
        False,
    ),
    (
        re.compile(r"^sk-[A-Za-z0-9]{40,}$"),
        ("moonshot", "moonshot-intl", "siliconflow", "siliconflow-intl", "deepseek"),
        False,
    ),
    (
        re.compile(r"^sk-"),
        (
            "deepseek",
            "dashscope",
            "dashscope-intl",
            "moonshot",
            "moonshot-intl",
            "siliconflow",
            "siliconflow-intl",
        ),
        False,
    ),
)


@dataclass(frozen=True)
class Guess:
    candidates: tuple[str, ...]  # preset ids, most likely first
    certain: bool  # the key's own prefix says who made it


@dataclass(frozen=True)
class Found:
    preset: str
    base_url: str
    models: tuple[str, ...] = ()
    tried: tuple[str, ...] = field(default_factory=tuple)  # preset ids the key was sent to


Fetch = Callable[[str, dict[str, str]], tuple[int, bytes]]


def guess(key: str) -> Guess:
    """Who the key probably belongs to, from its shape alone (nothing is sent)."""
    text = key.strip()
    for pattern, ids, certain in _RULES:
        if pattern.search(text):
            return Guess(ids, certain)
    return Guess((), False)


def addresses(candidates: tuple[str, ...]) -> list[str]:
    """Where `confirm` would send the key: shown to the person before they agree."""
    return [_models_url(PRESET_BY_ID[c]) for c in candidates]


def confirm(key: str, candidates: tuple[str, ...], fetch: Fetch | None = None) -> Found | None:
    """The first candidate whose model list accepts the key, with that list; None if none."""
    get = fetch or _fetch
    tried: list[str] = []
    for preset_id in candidates:
        preset = PRESET_BY_ID[preset_id]
        tried.append(preset_id)
        status, body = get(_models_url(preset), _headers(preset, key.strip()))
        if status == 200:
            return Found(preset_id, str(preset["base_url"]), _model_ids(body), tuple(tried))
    return None


def check_at(
    key: str, base_url: str, protocol: str, fetch: Fetch | None = None
) -> tuple[int, tuple[str, ...]]:
    """Ask the address the person gave for its free model list: the reply's status (0 when
    it could not be reached) and the models the key can see."""
    where: dict[str, object] = {"base_url": base_url, "protocol": protocol}
    status, body = (fetch or _fetch)(_models_url(where), _headers(where, key.strip()))
    return status, _model_ids(body) if status == 200 else ()


def _models_url(preset: dict[str, object]) -> str:
    base = str(preset["base_url"]).rstrip("/")
    return f"{base}/v1/models" if preset["protocol"] == "anthropic-native" else f"{base}/models"


def _headers(preset: dict[str, object], key: str) -> dict[str, str]:
    if preset["protocol"] == "anthropic-native":
        return {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION}
    return {"Authorization": f"Bearer {key}"}


def _fetch(url: str, headers: dict[str, str]) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers=headers)  # noqa: S310  (https preset URLs)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as reply:  # noqa: S310
            return reply.status, reply.read(1_000_000)
    except urllib.error.HTTPError as error:
        return error.code, b""
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0, b""


def _model_ids(body: bytes) -> tuple[str, ...]:
    """Model ids from an OpenAI- or Anthropic-style list (`{"data": [{"id": ...}]}`)."""
    try:
        data = json.loads(body or b"{}").get("data", [])
    except (json.JSONDecodeError, AttributeError):
        return ()
    ids = [str(item["id"]) for item in data if isinstance(item, dict) and item.get("id")]
    return tuple(dict.fromkeys(ids))
