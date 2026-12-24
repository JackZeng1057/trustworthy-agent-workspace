"""How full the context is and how much input the cache served, live (design.md 5.24).

Read from a task's own events, so a running task shows it too; its helpers are tasks of their
own and are not counted. `UsageWatch` is fed only new events, like `HelperWatch`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from taw.domain.events import Event

if TYPE_CHECKING:
    from taw.models.fabric import ModelFabric


class UsageWatch:
    def __init__(self, fabric: ModelFabric, events: list[Event]) -> None:
        self._fabric = fabric
        self._model = ""
        self._calls = self._latest = self._input = self._cached = 0
        self.add(events)

    def add(self, events: list[Event]) -> None:
        for event in events:
            if event.type == "model.requested":
                self._model = str(event.payload.get("model", ""))
            elif event.type == "model.completed":
                usage = event.payload.get("usage", {})
                self._calls += 1
                self._latest = int(usage.get("input_tokens", 0))
                self._input += self._latest
                self._cached += int(usage.get("cached_input_tokens", 0))

    @property
    def limit(self) -> int:
        """The window of the model the task used; the default model's when it is gone."""
        known = self._model if self._fabric.knows(self._model) else self._fabric.default_model
        return self._fabric.adapter(known).context_limit_tokens

    def view(self) -> dict[str, int] | None:
        """`context`: the newest call's input. `input` / `cached`: all calls. None before one."""
        if not self._calls:
            return None
        return {
            "context": self._latest,
            "limit": self.limit,
            "input": self._input,
            "cached": self._cached,
        }
