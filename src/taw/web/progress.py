"""Incremental progress for both server-sent events and polling."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from taw.domain.events import Event
from taw.web.conversation_routes import latest_check, steps_of
from taw.web.helper_view import HelperWatch
from taw.web.usage_view import UsageWatch

if TYPE_CHECKING:
    from taw.web.runner import TaskRunner

_BATCH = 512


class Progress:
    def __init__(self, runner: TaskRunner, task_id: str, after: int) -> None:
        self.store = runner.runtime.deps.store
        self.task_id = task_id
        self.last = after
        self.usage = UsageWatch(runner.runtime.fabric, [])
        self.helpers = HelperWatch(self.store, [])
        self.check: dict[str, str] | None = None
        cursor = 0
        while cursor < after:
            past = self.store.progress_history(task_id, cursor, after, _BATCH)
            self._consume(past)
            if len(past) < _BATCH:
                break
            cursor = past[-1].sequence

    def _consume(self, events: list[Event]) -> None:
        self.usage.add(events)
        self.helpers.add(events)
        self.check = latest_check(events) or self.check

    def read(self) -> list[dict[str, Any]]:
        """Keep only rendered steps, releasing raw event payloads between batches."""
        steps = []
        end = None
        while True:
            events = self.store.events(self.task_id, self.last, limit=_BATCH)
            if events:
                self.last = events[-1].sequence
                self._consume(events)
                steps.extend(steps_of(events))
            if len(events) < _BATCH:
                return steps
            # A busy producer must not keep a reader catching up forever.
            if end is None:
                end = self.store.last_event(self.task_id)
            if end is None or self.last >= end.sequence:
                return steps
