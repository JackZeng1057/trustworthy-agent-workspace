"""The page's context and cache figures (design.md 5.24)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from taw.domain.events import Event
from taw.web.usage_view import UsageWatch

WINDOWS = {"small": 1_000, "large": 10_000}
FABRIC: Any = SimpleNamespace(
    default_model="small",
    knows=WINDOWS.__contains__,
    adapter=lambda name: SimpleNamespace(context_limit_tokens=WINDOWS[name]),
)


def _call(sequence: int, model: str, given: int, cached: int) -> list[Event]:
    usage = {"input_tokens": given, "cached_input_tokens": cached}
    return [
        Event(task_id="t", sequence=sequence, type="model.requested", payload={"model": model}),
        Event(task_id="t", sequence=sequence + 1, type="model.completed", payload={"usage": usage}),
    ]


def test_context_is_the_newest_call_and_cache_covers_them_all() -> None:
    watch = UsageWatch(FABRIC, [])
    assert watch.view() is None  # nothing to show before the first call is back
    watch.add(_call(1, "large", 400, 0))
    watch.add(_call(3, "large", 600, 400))
    assert watch.view() == {"context": 600, "limit": 10_000, "input": 1_000, "cached": 400}


def test_a_model_no_longer_registered_falls_back_to_the_default_window() -> None:
    assert UsageWatch(FABRIC, _call(1, "gone", 10, 0)).limit == 1_000
